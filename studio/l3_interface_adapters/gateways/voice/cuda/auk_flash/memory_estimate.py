"""Calibrated memory estimate for auk_flash_cuda. No engine is loaded.

On a device that shares the host's memory the child keeps the weights autocast casts at bf16
from the load, and skips upstream's upcast of the thinker to f32. Measured on the DGX Spark
GB10, 121.7 GiB unified, through the studio API, on 2026-12-07, as the MemAvailable drop from
the released baseline at 20 Hz. The child empties the allocator's cache after each answer.

    mode     reference   call     peak GiB  (warm unless marked)
    clone       4.5 s     4.4 s    15.92
    clone      24.5 s     4.4 s    17.28
    clone      44.5 s     4.4 s    19.77
    clone      64.5 s     4.4 s    23.59
    clone      84.5 s     4.4 s    28.30
    clone     104.5 s     4.4 s    35.04
    clone     120   s     4.4 s    41.27, cold 40.68
    clone       4.5 s    24.8 s    16.01
    clone      24.5 s    24.8 s    18.61
    clone      44.5 s    24.8 s    21.97
    clone      64.5 s    24.8 s    27.31
    clone      84.5 s    24.8 s    32.01
    clone     104.5 s    24.8 s    39.45
    clone     120   s    24.8 s    46.38
    clone      24.5 s    60   s    22.11
    clone      24.5 s   120   s    31.68
    clone     120   s    60   s    58.22
    clone     120   s   120   s    78.40 (188 s)
    design        -      25   s    16.18
    design        -      60   s    18.72
    design        -     120   s    26.60
    edit       24.5 s   120   s    31.62 (cold)
    edit       64.5 s   120   s    46.10 (cold)
    edit      120   s   120   s    78.46 (cold, 205 s)

A cold short design peaked at 19.71 to 20.31 GiB, the load before the work. The rates below
are the lowest on a 0.0002 grid that keep the warm work above every row; the bound adds the
0.6 GiB margin to the higher of that and the cold peak. A clone from a 120 s reference at a
120 s call needs 84.2 GiB. An edit is one call with the same two terms and takes the same bound.

A device with its own memory keeps the f32 weights and the f32 figures measured on Spark: a
31.0 GiB peak and a 30.3 GiB idle. A discrete card's own memory is not calibrated, and its
peak has no reference term; the provider footprint follows the same choice.
"""

import math
from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.cuda_memory_estimate import (
    SharedMemoryBound,
    shared_memory_peak_gib,
)

AUK_FLASH_CUDA_DISCRETE_PEAK_GIB = 31.0
AUK_FLASH_CUDA_SECONDS_GIB = 0.02
AUK_FLASH_CUDA_EDIT_MEASURED_SECONDS = 4.0
"""The measured edit uses a 4-second call and reference; a longer one has no bound."""
AUK_FLASH_CUDA_MODES = ("clone", "design", "edit")


SHARED_MEMORY_BOUND = SharedMemoryBound(
    cold_gib=20.31,
    reference_rate=0.0414,
    call_rate=0.027,
    longest_reference=120.0,
    longest_call=120.0,
    longest_clone_call=120.0,
)


def estimate_peak_gib(payload: Mapping[str, object], *, integrated: bool) -> float | None:
    if integrated:
        return shared_memory_peak_gib(payload, SHARED_MEMORY_BOUND)
    return _discrete_peak_gib(payload)


def _discrete_peak_gib(payload: Mapping[str, object]) -> float | None:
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
    return round(AUK_FLASH_CUDA_DISCRETE_PEAK_GIB + AUK_FLASH_CUDA_SECONDS_GIB * seconds, 1)
