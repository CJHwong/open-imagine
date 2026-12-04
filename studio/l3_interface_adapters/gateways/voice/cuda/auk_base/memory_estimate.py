"""Calibrated memory estimate for auk_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the bf16 base release and its Qwen
encoder, through the studio API. A cold 4 s design loaded the model and moved MemAvailable
by 29.45 GiB; the model then idled 29.39 GiB below the baseline before the load. A warm 4 s
design moved it by 0.02 GiB, a clone by 0.01 and an edit by 0.0.

The child now stores the Linear and Conv1d weights at bf16 on this machine. Measured again on
2026-12-05, the same cold design moved MemAvailable by 25.88 GiB at its lowest and left the
model idling 16.01 GiB below the start. The load still passes through the f32 weights, so the
peak stays above the idle figure. The 26.5 GiB peak keeps about 0.6 GiB above the cold run. A
loaded model is charged the difference, which is the load transient.
"""

from collections.abc import Mapping

AUK_CUDA_PEAK_GIB = 26.5
AUK_CUDA_SECONDS_GIB = 0.02
AUK_CUDA_MODES = ("clone", "design", "edit")


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "design")
    if mode not in AUK_CUDA_MODES:
        return None
    seconds = payload.get("seconds", 0)
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
        return None
    return round(AUK_CUDA_PEAK_GIB + AUK_CUDA_SECONDS_GIB * seconds, 1)
