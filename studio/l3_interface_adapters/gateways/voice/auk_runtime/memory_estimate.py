"""Calibrated memory bound for AuK on MLX. Flash and Base share it. No engine is loaded.

Measured on the office M5 Pro, macOS, 64 GiB, 8-bit pack, 2026-12-03, through the studio's own
API. Each case started with every model released, so its peak includes the load. The figure is
the summed `phys_footprint` of the studio's process tree, sampled once a second, less the tree
before the case (13 GiB that the idle studio process held). Some long runs swapped. The footprint
charges compressed and swapped pages at their full size, so swap does not make it low; a peak
shorter than the one-second sample can still be missed. Each line below covers them as measured.

AuK splits a script into calls and runs them in turn. The rows below split at 25 seconds; the
Mac now splits at 12 (see chunks.py). The longest call sets the peak: a five-call script peaked
at the level of one 24-second call. A requested length is one call and still reaches 25 seconds.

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

Design is a line through the rows above. Clone and edit were refitted on 2026-12-06 at the
headroom drop, and on 2026-12-07 the reference term was raised to cover the process tree's
footprint, which does not fall as the reference grows: see the constants below. Without the
margin, both stay above every clean row.

Measured again on the clean host on 2026-12-05, as the free-memory drop from the headroom probe:
AuK Base design 4.4 s took 18.4 GiB, a 71-word two-call design took 24.0, and clone 4.5 s took
15.2. AuK Flash took 15.6 for a 4.4-second edit with a 4.5-second reference, 17.2 for a clone
with a 115-second reference, and 32.9 for a 97-word two-call design. All stay below the bound
above. AuK Base uses the same estimator. A clone reference runs to the adapter's 120 seconds.
Clone and design split a script into calls of at most 12 seconds on the Mac. A seconds value
makes one call of up to 25 seconds, and the adapter refuses it for a longer script.

Edit is not split. The engine runs one call, with the requested seconds or the reference length.
The 4.4-second edit with a 4.5-second reference measured 15.6 GiB, and a 4-second edit 16.68 to
16.95 at the headroom drop. A longer edit or instruction has no estimate until it is measured.
"""

import math
from collections.abc import Mapping

import numpy

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import (
    MLX_CHUNK_SECONDS,
    REQUESTED_CALL_SECONDS,
    chunk_text,
    estimate_seconds,
)

SHORTEST_CALL_SECONDS = 4.4
SHORTEST_REFERENCE_SECONDS = 4.5
LONGEST_REFERENCE_SECONDS = 120.0
# The rows stop at a 104.5-second reference, past a 4.4-second call at 115 seconds. A clone past
# them takes the held reference term as a bound.
LONGEST_MEASURED_REFERENCE_SECONDS = 104.5
LONGEST_SHORT_CALL_REFERENCE_SECONDS = 115.0
# Clone and edit, refitted on 2026-12-06 at the figure admission reads: the drop in macOS
# headroom, `vm_stat` free plus inactive pages, from the submit to the end of the case. The fit
# without the margin stays above every clean row. The base covers a 13-word clone on a 4-second
# reference (19.01 GiB). The 24-second calls swapped or compressed memory, so their drops read
# low. Their footprints (41 to 48 GiB) count the swapped pages, and no refit lowers their bound.
#
# The call slope rose from 1.45 on 2026-12-06, when a 9.63-second call measured, as the higher
# of two fresh-studio runs at about 51 GiB free: 26.60, 31.69, 33.78 and 30.81 GiB at references
# of 4.5, 24.5, 44.5 and 104.5 seconds. At 1.45 the fit read 26.08, 31.28 and 30.38 at three
# of them, below the drop. 1.56 is the lowest slope that covers all four after the rounding.
CLONE_BASE_GIB = 18.5
CLONE_GIB_PER_CALL_SECOND = 1.56
# Past a 9.63-second call the reference stops adding memory: a 14.82-second call measured 29.91,
# 30.23 and 28.47 GiB at references of 4.5, 44.5 and 104.5 seconds, run at 45 to 48 GiB free,
# where the same cases read 2 to 4 GiB lower than at 51. So a call up to 15 seconds pays the
# larger of the 9.63-second bound at its reference and the call slope alone. That keeps the bound
# from falling as the call grows. A longer call pays the sum. The 15 seconds is the Mac chunk
# these rows were measured at, not the chunk now: a requested call of 12 to 15 s keeps its bound.
REFERENCE_TERM_LAST_CALL_SECONDS = 9.63
FLAT_LAST_CALL_SECONDS = 15.0
# The reference term, in (reference seconds, GiB), interpolated between and held flat past either
# end. A 4.4-second call dropped at most 17.62, 23.78, 27.88, 25.12, 22.2 and 22.81 GiB at 4.5,
# 24.5, 44.5, 64.5, 84.5 and 104.5 seconds, so the drop falls past 64.5. The footprint does not:
# an 11.85-second call peaked at 22.95, 32.09, 33.65 and 35.83 GiB at 4.5, 24.5, 44.5 and 104.5
# seconds on 2026-12-07. The footprint does not depend on free memory, as for LTX-2.5, so the term
# never falls with the reference. 5.5 at 24.5 is the lowest knot that covers 32.09 with the margin.
CLONE_REFERENCE_KNOTS = (
    (SHORTEST_REFERENCE_SECONDS, 0.0),
    (24.5, 5.5),
    (44.5, 9.4),
)
DESIGN_BASE_GIB = 24.0
DESIGN_GIB_PER_CALL_SECOND = 0.85
MARGIN_GIB = 1.5
EDIT_CALL_SECONDS = 4.4
EDIT_REFERENCE_SECONDS = 4.5
EDIT_INSTRUCTION_SECONDS = 4.1
"""The measured edit instruction is 11 words; a longer one has no bound."""


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "design")
    if mode == "edit":
        return _edit_estimate(payload)
    call = _longest_call(payload)
    if call is None or mode not in ("clone", "design"):
        return None
    if mode == "design":
        extra_call = max(call, SHORTEST_CALL_SECONDS) - SHORTEST_CALL_SECONDS
        return round(DESIGN_BASE_GIB + DESIGN_GIB_PER_CALL_SECOND * extra_call + MARGIN_GIB, 1)
    reference = _reference_seconds(payload.get("reference"))
    if reference is None or reference > LONGEST_REFERENCE_SECONDS:
        return None
    figure = _clone_peak(call, reference)
    return Bounded(figure) if _past_the_clone_rows(call, reference) else figure


def _past_the_clone_rows(call: float, reference: float) -> bool:
    if call <= SHORTEST_CALL_SECONDS:
        return reference > LONGEST_SHORT_CALL_REFERENCE_SECONDS
    return reference > LONGEST_MEASURED_REFERENCE_SECONDS


def _edit_estimate(payload: Mapping[str, object]) -> float | None:
    """Edit is one call: the requested seconds, or the reference length. Only the measured
    4.4-second edit with a 4.5-second reference has a bound; a longer edit does not."""
    reference = _reference_seconds(payload.get("reference"))
    if reference is None or reference > EDIT_REFERENCE_SECONDS:
        return None
    text = payload.get("text")
    if not isinstance(text, str) or estimate_seconds(text) > EDIT_INSTRUCTION_SECONDS:
        return None
    seconds = payload.get("seconds", 0)
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        return None
    output = seconds or reference
    if output > EDIT_CALL_SECONDS:
        return None
    return _clone_peak(output, reference)


def _longest_call(payload: Mapping[str, object]) -> float | None:
    """The seconds of the longest call: the requested length, or the longest chunk of the text."""
    text = payload.get("text")
    seconds = payload.get("seconds", 0)
    if not isinstance(text, str) or not text.strip():
        return None
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
        return None
    longest = seconds or max(estimate_seconds(chunk) for chunk in chunk_text(text, MLX_CHUNK_SECONDS))
    return longest if longest <= REQUESTED_CALL_SECONDS else None


def _clone_peak(call: float, reference: float) -> float:
    """Clone and edit share one bound. See REFERENCE_TERM_LAST_CALL_SECONDS for the flat part."""
    if REFERENCE_TERM_LAST_CALL_SECONDS < call <= FLAT_LAST_CALL_SECONDS:
        peak = max(_call_and_reference(REFERENCE_TERM_LAST_CALL_SECONDS, reference), _call_term(call))
    else:
        peak = _call_and_reference(call, reference)
    return round(peak + MARGIN_GIB, 1)


def _call_and_reference(call: float, reference: float) -> float:
    return _call_term(call) + _reference_term(reference)


def _call_term(call: float) -> float:
    """The base, plus the call above the shortest one."""
    return CLONE_BASE_GIB + CLONE_GIB_PER_CALL_SECOND * (max(call, SHORTEST_CALL_SECONDS) - SHORTEST_CALL_SECONDS)


def _reference_term(reference: float) -> float:
    """The knot table, interpolated and held flat past either end."""
    seconds, gib = zip(*CLONE_REFERENCE_KNOTS, strict=True)
    return float(numpy.interp(reference, seconds, gib))
