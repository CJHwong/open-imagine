"""Calibrated memory estimate for auk_flash_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the bf16 release and its Qwen encoder,
through the studio API. A cold 4 s design loaded the model and moved MemAvailable by
30.29 GiB; the model then idled at that figure. A warm 12 s design moved it by 0.26 GiB, and a
4 s clone or edit by 0.01. The 31 GiB peak keeps 0.7 GiB above the cold run. The provider's
declared footprint is 21.5 GiB of device memory, so admission subtracts that and charges the
host overhead of the load only when the model is not loaded yet.
"""

from collections.abc import Mapping

AUK_FLASH_CUDA_PEAK_GIB = 31.0
AUK_FLASH_CUDA_SECONDS_GIB = 0.02
AUK_FLASH_CUDA_MODES = ("clone", "design", "edit")


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "design")
    if mode not in AUK_FLASH_CUDA_MODES:
        return None
    seconds = payload.get("seconds", 0)
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
        return None
    return round(AUK_FLASH_CUDA_PEAK_GIB + AUK_FLASH_CUDA_SECONDS_GIB * seconds, 1)
