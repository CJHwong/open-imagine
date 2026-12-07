"""Calibrated memory estimate for auk_cuda. No engine is loaded.

On a device that shares the host's memory the child keeps the weights autocast casts at bf16
from the load, and skips upstream's upcast of the thinker to f32. Measured on the DGX Spark
GB10, 121.7 GiB unified, through the studio API, on 2026-12-07, as the MemAvailable drop from
the released baseline at 20 Hz. The child empties the allocator's cache after each answer.

    mode     reference   call     peak GiB         run
    design        -      25   s    20.06 (cold)     71 s
    design        -      60   s    21.92           184 s
    design        -     120   s    40.73           582 s
    clone      24.5 s    24.8 s    20.85           134 s

Base runs 32 steps a call against Flash's 4. Above the resident model it took 2.2 to 2.4 times
Flash's memory for the same work. The bound has Flash's shape with the rates fitted to these rows, the lowest on a 0.0002
grid that stay above them. A clone from a 120 s reference at a 24.8 s call passed 74.90 GiB
and had not finished after 900 s, so a reference past the measured 24.5 s has no bound. A
clone call past the measured 24.8 s has none either.

A device with its own memory keeps the f32 weights and the f32 figures measured on Spark: a
30.0 GiB peak and a 29.4 GiB idle. A discrete card's own memory is not calibrated, and its
peak has no reference term; the provider footprint follows the same choice.
"""

import math
from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.cuda_memory_estimate import (
    SharedMemoryBound,
    shared_memory_peak_gib,
)

AUK_CUDA_DISCRETE_PEAK_GIB = 30.0
AUK_CUDA_SECONDS_GIB = 0.02
AUK_CUDA_EDIT_MEASURED_SECONDS = 4.0
"""The measured edit uses a 4-second call and reference; a longer one has no bound."""
AUK_CUDA_MODES = ("clone", "design", "edit")


SHARED_MEMORY_BOUND = SharedMemoryBound(
    cold_gib=20.06,
    reference_rate=0.0462,
    call_rate=0.0414,
    longest_reference=24.5,
    longest_call=120.0,
    longest_clone_call=24.8,
)


def estimate_peak_gib(payload: Mapping[str, object], *, integrated: bool) -> float | None:
    if integrated:
        return shared_memory_peak_gib(payload, SHARED_MEMORY_BOUND)
    return _discrete_peak_gib(payload)


def _discrete_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "design")
    if mode not in AUK_CUDA_MODES:
        return None
    seconds = payload.get("seconds", 0)
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        return None
    if mode == "edit":
        reference = _reference_seconds(payload.get("reference"))
        if reference is None or reference > AUK_CUDA_EDIT_MEASURED_SECONDS:
            return None
        seconds = seconds or reference
        if seconds > AUK_CUDA_EDIT_MEASURED_SECONDS:
            return None
    return round(AUK_CUDA_DISCRETE_PEAK_GIB + AUK_CUDA_SECONDS_GIB * seconds, 1)
