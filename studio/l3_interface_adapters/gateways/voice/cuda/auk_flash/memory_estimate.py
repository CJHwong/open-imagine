"""Calibrated memory estimate for auk_flash_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the bf16 release and its Qwen encoder,
through the studio API. A cold 4 s design loaded the model and moved MemAvailable by
30.29 GiB; the model then idled at that figure. A warm 12 s design moved it by 0.26 GiB, and a
4 s clone or edit by 0.01.

The child now stores the Linear and Conv1d weights at bf16 on this machine. Measured again on
2026-12-05, a cold 4 s design moved MemAvailable by 27.51 GiB at its lowest and left the
model idling 16.12 GiB below the start. The load still passes through the f32 weights, so the
peak stays near the old figure while the idle falls. The 28 GiB peak keeps about 0.5 GiB above
the cold run. A loaded model is charged the difference, which is the load transient.
"""

from collections.abc import Mapping

AUK_FLASH_CUDA_PEAK_GIB = 28.0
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
