"""Calibrated memory estimate for auk_flash on MLX. No engine is loaded.

Measured on the office M5 Pro, macOS, 64 GiB, 8-bit pack, 2026-12-03, through the studio's own
API. Each case started with every model released, so its peak includes the load. The figure is
the summed `phys_footprint` of the studio's process tree, sampled once a second, less the tree
before the case (13 GiB that the idle studio process held). Some long runs swapped, so they may
read low; each line below covers them as measured.

AuK splits a script into calls of at most 25 seconds and runs them in turn. The longest call
sets the peak: a five-call script peaked at the level of one 24-second call.

    mode     longest call   reference   peak GiB
    clone       4.4 s          4.5 s     13, 15, 13
    clone       4.4 s         24.5 s     16
    clone       4.4 s        104.5 s     19
    clone      24.4 s          4.5 s     41
    clone      24.4 s         24.5 s     44
    clone      24.4 s        104.5 s     48
    clone      23.3 s x 4    104.5 s     47
    design      4.4 s            -       24, 24, 20, 19
    design     24.4 s            -       41, 39, 39
    design     23.3 s x 4        -       39

Clone is a plane in call and reference seconds through the 4.4-second, 4.5-second corner, with
the steeper of the two slopes each way; design is a line. Both stay at or above every row. A
call or a reference longer than measured, an edit, and AuK Base have no estimate.
"""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import CHUNK_SECONDS, chunk_text, estimate_seconds

SHORTEST_CALL_SECONDS = 4.4
SHORTEST_REFERENCE_SECONDS = 4.5
LONGEST_REFERENCE_SECONDS = 105.0
CLONE_BASE_GIB = 15.0
CLONE_GIB_PER_CALL_SECOND = 1.45
CLONE_GIB_PER_REFERENCE_SECOND = 0.07
DESIGN_BASE_GIB = 24.0
DESIGN_GIB_PER_CALL_SECOND = 0.85
MARGIN_GIB = 1.5


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "design")
    call = _longest_call(payload)
    if call is None or mode not in ("clone", "design"):
        return None
    extra_call = max(call, SHORTEST_CALL_SECONDS) - SHORTEST_CALL_SECONDS
    if mode == "design":
        return round(DESIGN_BASE_GIB + DESIGN_GIB_PER_CALL_SECOND * extra_call + MARGIN_GIB, 1)
    reference = _reference_seconds(payload.get("reference"))
    if reference is None or reference > LONGEST_REFERENCE_SECONDS:
        return None
    extra_reference = max(reference, SHORTEST_REFERENCE_SECONDS) - SHORTEST_REFERENCE_SECONDS
    peak = CLONE_BASE_GIB + CLONE_GIB_PER_CALL_SECOND * extra_call + CLONE_GIB_PER_REFERENCE_SECOND * extra_reference
    return round(peak + MARGIN_GIB, 1)


def _longest_call(payload: Mapping[str, object]) -> float | None:
    """The seconds of the longest call: the requested length, or the longest chunk of the text."""
    text = payload.get("text")
    seconds = payload.get("seconds", 0)
    if not isinstance(text, str) or not text.strip():
        return None
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
        return None
    longest = seconds or max(estimate_seconds(chunk) for chunk in chunk_text(text))
    return longest if longest <= CHUNK_SECONDS else None
