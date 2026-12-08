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
    clone      44.5 s    24.8 s    27.03 (cold)    305 s
    clone      64.5 s    24.8 s    35.92 (cold)    505 s
    clone      24.5 s    60   s    27.14 (cold)    325 s
    clone      64.5 s    60   s    48.05 (cold)    796 s
    edit       24.5 s    60   s    27.87 (cold)    326 s

Base runs 32 steps a call against Flash's 4. Above the resident model it took 2.2 to 2.4 times
Flash's memory for the same work. The bound has Flash's shape with the rates fitted to these rows,
the lowest on a 0.0001 grid that stay above them. A clone from a 120 s reference at a 24.8 s call
passed 74.90 GiB and had not finished after 900 s, so the capabilities refuse a reference past
64.5 s and a requested clone or edit past 60 s. An edit at a 120 s call from a 24.5 s reference
reached 49.22 GiB and had not finished after 600 s. An edit takes the clone bound at its call:
the requested seconds, or the reference length when it asks for none.

A device with its own memory keeps the f32 weights and the f32 figures measured on Spark: a
30.0 GiB peak and a 29.4 GiB idle. A discrete card's own memory is not calibrated, and its
peak has no reference term; the provider footprint follows the same choice.
"""

import math
from collections.abc import Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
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
AUK_CUDA_EDIT_LONGEST_REFERENCE = 24.5
"""The one Base edit measured read a 24.5 s reference. A longer one takes the clone bound on
Flash's evidence that an edit stays under it, so its figure is a bound."""


SHARED_MEMORY_BOUND = SharedMemoryBound(
    cold_gib=20.06,
    reference_rate=0.053,
    call_rate=0.0413,
    longest_reference=64.5,
    longest_call=120.0,
    longest_clone_call=60.0,
)


def estimate_peak_gib(payload: Mapping[str, object], *, integrated: bool) -> float | None:
    if not integrated:
        return _discrete_peak_gib(payload)
    figure = shared_memory_peak_gib(payload, SHARED_MEMORY_BOUND)
    if figure is None or payload.get("mode") != "edit":
        return figure
    reference = _reference_seconds(payload.get("reference"))
    # An edit with a figure has a readable reference: the shared bound needs its length.
    return Bounded(figure) if (reference or 0.0) > AUK_CUDA_EDIT_LONGEST_REFERENCE else figure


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
