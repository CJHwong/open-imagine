"""Qwen-Image-2.1 text-to-image and image-to-image, through mflux, in this process.

mflux memory-maps the weights, so a resident model is not measurably faster than
a fresh CLI run: the same 8-step 1024 image took 30.2s through the CLI and 31s
here. The model stays resident for the text encoder cache, not for speed.
"""

from collections.abc import Callable
from typing import Any

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.image_job import ImageJob, ImageResult
from studio.l3_interface_adapters.gateways.image.shared.image_sizes import match_reference_size
from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import (
    StepHook,
    base_download,
    compile_off,
    lora_kwargs,
    release_mlx_buffers,
)
from studio.l3_interface_adapters.gateways.image.shared.qwen_image_controls import MATCH
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.png_images import to_pil, to_png
from studio.l3_interface_adapters.gateways.preparation import fetch_repository


def generate_kwargs(job: ImageJob, scheduler: str = "linear") -> dict:
    """The job as generate_image keyword arguments.

    mflux's generate_image takes a single image_path, so only the first
    reference is used. It is passed as a PIL image, never as a file.
    """
    options = job.options
    reference = job.references[0] if job.references else None
    if options["size"] != MATCH:
        width, height = (int(side) for side in str(options["size"]).split("x"))
    elif reference is not None:
        width, height = match_reference_size(reference.width, reference.height)
    else:
        width, height = 1024, 1024
    kwargs = {
        "seed": job.seed,
        "prompt": job.prompt,
        # A mode does not have to declare these. One distilled to run without
        # guidance offers neither a scale nor a negative prompt, so `parse_options`
        # leaves both out, and the engine's own default is what that means.
        "negative_prompt": options.get("negative") or None,
        "width": width,
        "height": height,
        "num_inference_steps": options["steps"],
        "guidance": options.get("guidance", 1.0),
        "scheduler": scheduler,
    }
    if reference is not None:
        kwargs["image_path"] = to_pil(reference.png)
        kwargs["image_strength"] = options["strength"]
    return kwargs


def build_model(
    quantize,
    hook: StepHook,
    lora_path: str | None = None,
    model_path: str | None = None,
    loras=(),
    *,
    model_config: Callable | None = None,
    callbacks: tuple = (),
):
    """Build the model and register mflux's MemorySaver, any `callbacks`, and the step hook.

    A local folder gets the official Turbo card's model config, unless `model_config`
    names another one. A checkpoint record passes the base model's config, because its
    weights come from the base model and its linear schedule needs the base shift.

    MemorySaver drops the 17.5 GB Qwen3-VL text encoder before the denoising
    loop. The encoder is dead weight once the prompt is encoded. Measured at
    1024, four generations each:

        without   peak 45.01 GB   active 30.39 GB   cache 22.42 GB
        with      peak 30.68 GB   active 15.25 GB   cache  0.00 GB

    30.68 GB is exactly what the CLI reports for the same image.
    """
    from mflux.callbacks.instances.memory_saver import MemorySaver
    from mflux.models.qwen21.variants.txt2img.qwen_image_21 import QwenImage21

    if model_path is None:
        model = QwenImage21(quantize=quantize, **lora_kwargs(lora_path, loras=loras))
    else:
        from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import official_turbo_model_config

        model = QwenImage21(
            quantize=quantize,
            model_path=model_path,
            model_config=(model_config or official_turbo_model_config)(),
            **lora_kwargs(lora_path, loras=loras),
        )
    model.callbacks.register(MemorySaver(model=model, keep_transformer=True, cache_limit_bytes=None, num_seeds=1))
    for callback in callbacks:
        model.callbacks.register(callback)
    model.callbacks.register(hook)
    return model


class Qwen21Generator:
    def __init__(
        self,
        quantize: int | None,
        build: Callable = build_model,
        lora_path: str | None = None,
        scheduler: str = "linear",
        model_path: str | None = None,
        restore_encoder: Callable | None = None,
        lora_files: LoraFiles | None = None,
        fetch: Callable = fetch_repository,
        download: Callable = base_download,
    ):
        self._fetch = fetch
        self._download = download
        self._quantize = quantize
        self._build = build
        self._lora_path = lora_path
        self._scheduler = scheduler
        self._model_path = model_path
        self._restore_encoder = restore_encoder
        self._lora_files = lora_files or LoraFiles()
        # The picked LoRAs the resident model was built with. mflux applies them at build
        # time, so another set is another build.
        self._built_with: tuple[tuple[str, float], ...] = ()
        self._hook = StepHook()
        self._model = None

    def load(self) -> None:
        self._loaded()

    def fetch(self) -> None:
        """Fetch the base weights ahead of a load, in a child a Cancel can kill.

        mflux downloads inside its load, on the studio's own thread, where a Cancel cannot
        reach it. A model in a folder of its own has nothing to fetch.
        """
        if self._model_path is not None:
            return
        repository, patterns, revision = self._download()
        self._fetch(repository, revision=revision, allow_patterns=patterns)

    def _loaded(self, loras: tuple[tuple[str, float], ...] | None = None):
        wanted = self._built_with if loras is None else loras
        if self._model is not None and wanted != self._built_with:
            # Release the old reference before a rebuild allocates another transformer.
            self.release()
        if self._model is None:
            extra: dict[str, Any] = {"loras": wanted} if wanted else {}
            if self._model_path is not None:
                extra["model_path"] = self._model_path
            with self._lora_files.hidden():  # an engine error may name a LoRA file
                self._model = self._build(self._quantize, self._hook, self._lora_path, **extra)
            self._built_with = wanted
        return self._model

    def release(self) -> None:
        self._model = None
        release_mlx_buffers()

    def prepare_batch(self, jobs: list[ImageJob], should_stop: Callable[[], bool]) -> None:
        if not jobs:
            return
        _check_cancel(should_stop)
        prompts = _batch_prompts(jobs, self._scheduler)
        model = self._loaded(self._lora_files.paths(jobs[0].loras))
        if model.text_encoder is None and not all(prompt in model.prompt_cache for prompt in prompts):
            if self._restore_encoder is not None:
                self._restore_encoder(model)
            else:
                # Release the old reference before a rebuild allocates another transformer.
                model = None
                self.release()
                model = self._loaded()
        try:
            for prompt in prompts:
                _check_cancel(should_stop)
                if prompt not in model.prompt_cache:
                    _cache_prompt(model, prompt)
        finally:
            release_mlx_buffers()

    def run(self, job: ImageJob, on_step, should_stop) -> ImageResult:
        kwargs = generate_kwargs(job, self._scheduler)
        model = self._with_encoder(self._loaded(self._lora_files.paths(job.loras)), kwargs)
        steps = kwargs["num_inference_steps"]
        on_step(0, steps)
        try:
            with self._hook.watch(on_step, should_stop, steps), compile_off():
                image = model.generate_image(**kwargs).image
        finally:
            release_mlx_buffers()
        return ImageResult(png=to_png(image), width=image.width, height=image.height, seed=job.seed, steps=steps)

    def _with_encoder(self, model, kwargs: dict):
        """Put the text encoder back when this prompt needs it.

        MemorySaver drops the encoder before every denoising loop, so after the
        first image it is gone. A prompt already in model.prompt_cache does not
        need it. The measured Turbo restore loads only the encoder. Other
        backends keep the full rebuild. Batch preparation encodes its known
        prompts before the first denoising loop.
        """
        if model.text_encoder is not None:
            return model
        needed = [kwargs["prompt"]]
        # mflux encodes the negative prompt only when true CFG is on
        if kwargs["negative_prompt"] and kwargs["guidance"] > 1.0:
            needed.append(kwargs["negative_prompt"])
        if all(text in model.prompt_cache for text in needed):
            return model
        if self._restore_encoder is not None:
            self._restore_encoder(model)
            return model
        # The frame names the old model, so the rebuild below would allocate a second
        # copy of the weights while the first is still live. Dropping the name lets the
        # release collect it before the new one is built. Measured 2026-10-06 on three
        # prompts at 768 x 768 in one process: the peak read 16.9 + 30.7 = 47.6 GB with
        # the name held, and 30.7 GB, the weights alone, without it. The active memory
        # also held at 16.9 GB across the three instead of climbing to 32.2 GB, and the
        # same growth reached 64.4 GB over a 35 image sample on a 64 GB machine.
        #
        # It is also the faster arm, and by more than the copy costs. Alternating the
        # two in one process over twelve images, with the order reversed in half the
        # pairs so the machine's own drift lands on both, this side averaged 14.8s an
        # image against 21.5s, and all six pairs read the same way.
        model = None
        self.release()
        return self._loaded()


def _batch_prompts(jobs: list[ImageJob], scheduler: str) -> list[str]:
    prompts = {}
    for job in jobs:
        kwargs = generate_kwargs(job, scheduler)
        prompts[kwargs["prompt"]] = None
        if kwargs["negative_prompt"] and kwargs["guidance"] > 1.0:
            prompts[kwargs["negative_prompt"]] = None
    return list(prompts)


TOKENIZER = "qwen21"
"""The name mflux gives the Qwen 2.1 tokenizer (`QwenImage21WeightDefinition.get_tokenizers`).
It is the library's key, not one of this repo's model ids, so a rename of our ids leaves it be.
A package rename once turned it into "qwen_image_2_1", and every batch of two or more failed."""


def _cache_prompt(model, prompt: str) -> None:
    import mlx.core as mx
    from mflux.models.qwen21.model.qwen21_text_encoder.qwen21_prompt_encoder import Qwen21PromptEncoder

    embeddings = Qwen21PromptEncoder.encode_prompt(
        prompt, model.prompt_cache, model.tokenizers[TOKENIZER], model.text_encoder
    )
    mx.eval(*embeddings)


def _check_cancel(should_stop: Callable[[], bool]) -> None:
    if should_stop():
        raise Cancelled("The image batch was cancelled during prompt encoding.")
