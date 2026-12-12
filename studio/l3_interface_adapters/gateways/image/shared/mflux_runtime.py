"""What every mflux model in this server shares: the step hook and the buffer release."""

import gc
import os
from collections.abc import Callable
from contextlib import contextmanager
from copy import copy

from studio.l1_entities.errors import Cancelled


class StepHook:
    """mflux's per-step hook: the only way into a generation already running.

    Register it once on the model, not once per generation, because
    CallbackRegistry.register appends and never dedups. `watch` points it at
    the run in flight.

    Cancel raises from here. mflux's loop catches only KeyboardInterrupt, so a
    different exception propagates straight out of generate_image: it stops at
    the current step rather than at the end of the image.

    This hook could also decode the half-finished latents and show a live
    preview. It does not, and that is deliberate. For Qwen-Image-2.1 a preview
    is a full decode of a 64-channel VAE at 16x compression: 1.40s at 512, 7.42s
    at 768 and 8.05s at 1024. The wall clock pays more than that, because the
    decode's allocations disturb the steps that follow. At 1024, 40 steps, two
    runs each:

        no previews      157.4s  154.9s
        every 20 steps   187.1s  176.0s
        every  5 steps   248.3s  295.6s

    One preview at 1024 costs about 25s. That is a tax, not a feature.

    Cancel lands here, at the top of a step. This engine runs inside the server's own
    process, so there is nothing to kill and the only place it can look is a step: a
    cancel during the load or the encode waits for the first one. A child engine's
    cancel kills the child at once, because that engine can be killed. The page says
    when the stop lands rather than that it has already landed.
    """

    def __init__(self):
        self._on_step = None
        self._should_stop = None
        self._total = 0

    @contextmanager
    def watch(self, on_step: Callable[[int, int], None], should_stop: Callable[[], bool], total: int):
        self._on_step, self._should_stop, self._total = on_step, should_stop, total
        try:
            yield
        finally:
            self._on_step = self._should_stop = None

    def call_in_loop(self, t, seed, prompt, latents, config, time_steps):
        on_step, should_stop = self._on_step, self._should_stop
        if on_step is None or should_stop is None:
            return
        # With a starting image, mflux runs only range(init_time_step, steps):
        # the strength skips the start of the schedule. Count the steps that
        # run, or the first one shows as 42% at strength 0.4.
        start = config.init_time_step if config is not None else 0
        total = config.num_inference_steps if config is not None else self._total
        if should_stop():
            raise Cancelled(f"stopped at step {t + 1 - start}")
        on_step(t + 1 - start, total - start)


def release_mlx_buffers() -> None:
    """Hand MLX's reuse pool back after each generation.

    MLX keeps freed buffers to reuse. A CLI run exits and the OS takes them
    back; a resident server just holds them. Measured at 1024: 22.42 GB held
    between generations without this, 0.00 GB with it. Nothing accumulates
    either way, so it is not a leak. It is headroom given back.
    """
    import mlx.core as mx

    gc.collect()
    mx.clear_cache()


@contextmanager
def compile_off():
    """Run the Qwen generate loop eager, because its compiled transformer holds memory.

    With mflux aebe2615 and mlx 0.32.2, repeated 512 generates kept more MLX memory
    active: 14.7 GB after the first, 24.2 GB after the second, 40.1 GB after the tenth, and
    29.7 GB after a release with no array left in Python. Eager, ten runs stayed at 14.75 GB and each
    release ended at 0.00 GB. The pixels moved by a PSNR of 46 to 48 dB, and a first 1024
    run took 5.6% longer.

    The switch is process-wide, but every model call runs on the one GPU thread, so no
    other engine's call sees it. MLX disables compile when MLX_DISABLE_COMPILE exists with
    any value, so an operator who set it keeps it.
    """
    import mlx.core as mx

    mx.disable_compile()
    try:
        yield
    finally:
        if "MLX_DISABLE_COMPILE" not in os.environ:
            mx.enable_compile()


@contextmanager
def active_mlx_memory():
    """Keep active Turbo work resident, then give the prior memory budget back.

    The office 1104x1472 three-image control took 199.3s, versus 169.0s with
    this scope; every decoded pixel matched. Retained weights alone did not
    prevent paging. This changes residency, not precision or sampling.
    """
    import mlx.core as mx

    info = mx.device_info()
    budget = min(int(info["max_recommended_working_set_size"]), int(int(info["memory_size"]) * 0.75))
    previous = mx.set_wired_limit(budget)
    try:
        yield
    finally:
        try:
            mx.synchronize()
        finally:
            mx.set_wired_limit(previous)


def lora_kwargs(path: str | None, scale: float = 1.0, loras: tuple[tuple[str, float], ...] = ()) -> dict:
    """The adapter arguments: the backend's own adapter first, then the picked LoRAs.
    Nothing when there is none.

    `bake_lora=False` is not a preference. mflux merges an adapter into the base
    weights by default, and Viggle's card for the one this server loads says
    merging into bf16 drops about 30 percent of the update and adds noise at
    int8. A runtime adapter keeps it whole, which is what the card measured.
    """
    files = ([(path, scale)] if path is not None else []) + list(loras)
    if not files:
        return {}
    return {
        "lora_paths": [file for file, _ in files],
        "lora_scales": [strength for _, strength in files],
        "bake_lora": False,
    }


def official_turbo_model_config():
    """Use the official Turbo card's identity sigma shift without changing base Qwen."""
    from mflux.models.common.config.model_config import ModelConfig

    model_config = copy(ModelConfig.qwen_image_21())
    model_config.requires_sigma_shift = False
    model_config.sigma_shift_terminal = None
    return model_config


def base_download() -> tuple[str, list[str], str | None]:
    """The repository, the files and the revision mflux fetches for base Qwen-Image-2.1.

    Asked of mflux, so a fetch ahead of its load takes exactly what the load would take.
    """
    from mflux.models.common.resolution.model_revisions import ModelRevisions
    from mflux.models.qwen21.weights.qwen21_weight_definition import Qwen21WeightDefinition

    repository = base_model_config().model_name
    patterns = list(Qwen21WeightDefinition.get_download_patterns())
    for tokenizer in Qwen21WeightDefinition.get_tokenizers():
        patterns.extend(tokenizer.download_patterns or ())
    return repository, patterns, ModelRevisions.get(repository)


def base_model_config():
    """The base Qwen-Image-2.1 config, which mflux uses when it is given no folder.

    A checkpoint record's weights come from the base model, so its folder gets the
    same config: the resolution shift and the terminal rescale stay on.
    """
    from mflux.models.common.config.model_config import ModelConfig

    return ModelConfig.qwen_image_21()
