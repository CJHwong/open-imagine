"""Calibrated memory estimate for auk_flash_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the bf16 release and its Qwen encoder,
through the studio API. A cold 4 s design loaded the model and moved MemAvailable by
30.29 GiB; the model then idled at that figure. A warm 12 s design moved it by 0.26 GiB, and
a 4 s clone or edit by 0.01. An edit with a reference or a call longer than 4 seconds is
not measured and has no estimate.

On a device that shares the host's memory the child now keeps the weights autocast casts at
bf16 from the load, and skips upstream's upcast of the thinker to f32. Measured again on
2026-12-05, a cold 4 s design moved MemAvailable by 19.85 GiB at its lowest and left the
model idling 13.8 GiB below the start in a direct child run, and 15.3 to 15.6 GiB through
the studio, which holds the child and its pipes. The 20.5 GiB peak keeps about 0.6 GiB
above the cold run.

A device with its own memory keeps the f32 weights and the f32 figures measured on Spark: a
31.0 GiB peak and a 30.3 GiB idle. A discrete card's own memory is not calibrated; the
provider footprint follows the same choice.
"""

import math
from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds

AUK_FLASH_CUDA_PEAK_GIB = 20.5
AUK_FLASH_CUDA_DISCRETE_PEAK_GIB = 31.0
AUK_FLASH_CUDA_SECONDS_GIB = 0.02
AUK_FLASH_CUDA_EDIT_MEASURED_SECONDS = 4.0
"""The measured edit uses a 4-second call and reference; a longer one has no bound."""
AUK_FLASH_CUDA_MODES = ("clone", "design", "edit")


def peak_gib(integrated: bool) -> float:
    """The measured cold peak for the strategy this device runs."""
    return AUK_FLASH_CUDA_PEAK_GIB if integrated else AUK_FLASH_CUDA_DISCRETE_PEAK_GIB


def estimate_peak_gib(payload: Mapping[str, object], *, integrated: bool) -> float | None:
    mode = str(payload.get("mode") or "design")
    if mode not in AUK_FLASH_CUDA_MODES:
        return None
    seconds = payload.get("seconds", 0)
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        return None
    if mode == "edit":
        reference = _reference_seconds(payload.get("reference"))
        if reference is None or reference > AUK_FLASH_CUDA_EDIT_MEASURED_SECONDS:
            return None
        seconds = seconds or reference
        if seconds > AUK_FLASH_CUDA_EDIT_MEASURED_SECONDS:
            return None
    return round(peak_gib(integrated) + AUK_FLASH_CUDA_SECONDS_GIB * seconds, 1)
