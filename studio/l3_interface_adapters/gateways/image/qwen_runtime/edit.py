"""Qwen-Image-2.1 instruction editing, through mflux in this process.

mflux 0.21.0 ported the Qwen3-VL vision tower, so editing runs on the same MLX
engine as generation and needs no child process. What that replaced: a diffusers
pipeline in a stdio child, a 20 to 36 second build that had to stay up between
edits, and 38.7 GiB held on MPS, which did not fit beside the mflux model. The
two engines had to free each other. PORTABILITY.md records what the change buys.

This is the only path in the server that writes a reference to disk. mflux's
edit call takes image_paths, not images, so a reference cannot stay in memory
here the way it does on the generate side. The directory lives for one run.
"""

import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.image_job import ImageJob, ImageResult
from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import StepHook, lora_kwargs, release_mlx_buffers
from studio.l3_interface_adapters.gateways.image.shared.qwen_image_controls import MATCH
from studio.l3_interface_adapters.gateways.image.shared.qwen_image_sizes import EDIT_MATCH_CAP
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.png_images import to_png

# mflux holds the area budget to a multiple of 32. The page's "match" figure is
# the square root of the reference's pixel count, which is almost never one.
GRID = 32


def on_the_grid(resolution: float) -> int:
    """The nearest area budget mflux accepts, never below one tile."""
    return max(GRID, GRID * round(resolution / GRID))


def edit_resolution(job: ImageJob) -> int:
    """The pixel area this run aims at.

    "Match" follows the last reference. That is the picture, or the marked region
    the page appends after it, which the page writes at the picture's own size,
    so both give the same area. mflux sizes the output from the last reference
    and this number only sets how many pixels go into it.
    """
    if job.options["resolution"] != MATCH:
        return int(str(job.options["resolution"]))
    last = job.references[-1]
    return min(on_the_grid((last.width * last.height) ** 0.5), EDIT_MATCH_CAP)


def edit_kwargs(job: ImageJob, image_paths: list[str]) -> dict:
    """The job as QwenImage21Edit.generate_image keyword arguments.

    Every reference goes in, the marked region included. That region is an
    opaque image whose colours name the areas, and the sentence the page sends
    names the area by its colour, so it is a reading aid rather than a latent
    mask. mflux's own mask_image is a hard inpaint over the first reference, and
    it is not what the page asks for.
    """
    options = job.options
    # A mode does not have to declare these. One distilled to run without guidance
    # offers neither a scale nor a negative prompt, so `parse_options` leaves both
    # out, and the engine's own defaults are what that means.
    guidance = float(options.get("cfg", 1.0))
    negative = str(options.get("negative", ""))
    if guidance > 1 and not negative:
        # mflux refuses this pair, and the page can reach it: the scale is a field
        # the user may raise by hand. Refuse here, so the message names the control
        # instead of arriving as an engine error after the model has loaded.
        raise InvalidJob("guidance above 1 needs a negative prompt. Type one, or set guidance back to 1.")
    return {
        "seed": job.seed,
        "prompt": job.prompt,
        "negative_prompt": negative or None,
        "guidance": guidance,
        "num_inference_steps": int(options["steps"]),
        "image_paths": image_paths,
        "output_resolution": edit_resolution(job),
    }


@contextmanager
def written(references):
    """The references as paths, for the length of one call.

    mflux's edit call takes image_paths, not images, so this is the only place in
    the server that puts a reference on disk. The directory goes on the way out,
    whether the run answered or raised.
    """
    with tempfile.TemporaryDirectory(prefix="studio-edit-") as directory:
        paths = [str(Path(directory) / f"{index}.png") for index in range(len(references))]
        for reference, path in zip(references, paths, strict=True):
            Path(path).write_bytes(reference.png)
        yield paths


def build_model(
    quantize,
    hook: StepHook,
    lora_path: str | None = None,
    model_path: str | None = None,
    loras=(),
    *,
    model_config: Callable | None = None,
):
    """Build the edit model and register the step hook.

    The edit variant loads the vision tower the text-to-image variant does not,
    so the two models do not both fit on a 64 GB machine and the gateway frees
    one for the other. A local folder gets the Turbo card's model config, unless
    `model_config` names another one, as the generator does.
    """
    from mflux.models.qwen21.variants.edit.qwen_image_21_edit import QwenImage21Edit

    if model_path is None:
        model = QwenImage21Edit(quantize=quantize, **lora_kwargs(lora_path, loras=loras))
    else:
        from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import official_turbo_model_config

        model = QwenImage21Edit(
            quantize=quantize,
            model_path=model_path,
            model_config=(model_config or official_turbo_model_config)(),
            **lora_kwargs(lora_path, loras=loras),
        )
    model.callbacks.register(hook)
    return model


def drop_encoder_before_loop(model) -> None:
    """Register mflux's MemorySaver, which drops the text encoder before the denoising loop.

    The encoder and its vision tower are dead weight once the prompt and references are
    encoded, and without this they stay through the loop and the decode. Measured on the
    office M5 Pro, Turbo bf16, a 512 edit with one reference: peak MLX active 31.92 GB
    without, 17.19 GB with, the same image bytes and the same 11.6 s.
    """
    from mflux.callbacks.instances.memory_saver import MemorySaver

    model.callbacks.register(MemorySaver(model=model, keep_transformer=True, cache_limit_bytes=None, num_seeds=1))


class Qwen21Edit:
    def __init__(
        self,
        quantize: int | None,
        build: Callable = build_model,
        lora_path: str | None = None,
        model_path: str | None = None,
        prepare_model: Callable | None = None,
        lora_files: LoraFiles | None = None,
        scheduler: str | None = None,
        restore_encoder: Callable | None = None,
    ):
        self._quantize = quantize
        self._restore_encoder = restore_encoder
        self._scheduler = scheduler
        self._build = build
        self._lora_path = lora_path
        self._model_path = model_path
        self._prepare_model = prepare_model
        self._lora_files = lora_files or LoraFiles()
        # As the generator: the picked LoRAs are applied at build time.
        self._built_with: tuple[tuple[str, float], ...] = ()
        self._hook = StepHook()
        self._model = None

    def load(self) -> None:
        self._loaded()

    def _loaded(self, loras: tuple[tuple[str, float], ...] | None = None):
        wanted = self._built_with if loras is None else loras
        if self._model is not None and wanted != self._built_with:
            self.release()
        if self._model is None:
            extra: dict[str, Any] = {"loras": wanted} if wanted else {}
            if self._model_path is not None:
                extra["model_path"] = self._model_path
            with self._lora_files.hidden():  # an engine error may name a LoRA file
                self._model = self._build(self._quantize, self._hook, self._lora_path, **extra)
            self._built_with = wanted
            if self._restore_encoder is not None:
                drop_encoder_before_loop(self._model)
            if self._prepare_model is not None:
                self._prepare_model(self._model)
        return self._model

    def release(self) -> None:
        self._model = None
        release_mlx_buffers()

    def run(self, job: ImageJob, on_step, should_stop) -> ImageResult:
        steps = int(job.options["steps"])
        with written(job.references) as paths:
            # The form is checked before the model loads, so a bad value does not
            # cost a 33 GB build first.
            kwargs = edit_kwargs(job, paths)
            if self._scheduler is not None:
                kwargs["scheduler"] = self._scheduler
            model = self._with_encoder(self._loaded(self._lora_files.paths(job.loras)))
            on_step(0, steps)
            image = self._render(model, kwargs, on_step, should_stop, steps)
        return ImageResult(png=to_png(image), width=image.width, height=image.height, seed=job.seed, steps=steps)

    def _with_encoder(self, model):
        """Put the text encoder back after MemorySaver dropped it at the last loop.

        Every run that finds it dropped restores it. A repeated prompt and reference hit the
        edit input cache and never read it; the restore is lazy, so those weights stay on disk.
        """
        if self._restore_encoder is not None and model.text_encoder is None:
            self._restore_encoder(model)
        return model

    def _render(self, model, kwargs: dict, on_step, should_stop, steps: int):
        """One pass through the engine, with the buffers handed back either way."""
        try:
            with self._hook.watch(on_step, should_stop, steps):
                return model.generate_image(**kwargs).image
        finally:
            release_mlx_buffers()
