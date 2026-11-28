"""Calibrated memory estimate for auk_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the bf16 base release and its Qwen
encoder, through the studio API. A cold 4 s design loaded the model and moved MemAvailable
by 29.45 GiB; the model then idled 29.39 GiB below the baseline before the load. A warm 4 s
design moved it by 0.02 GiB, a clone by 0.01 and an edit by 0.0. The 30 GiB peak keeps
0.5 GiB above the cold run. The provider's declared footprint is 29.4 GiB, so admission
subtracts that and charges the host overhead of the load only when the model is not loaded
yet.
"""

from collections.abc import Mapping

AUK_CUDA_PEAK_GIB = 30.0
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
