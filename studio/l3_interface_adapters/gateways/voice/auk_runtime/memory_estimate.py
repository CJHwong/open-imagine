"""Calibrated memory bound for AuK on MLX. Flash and Base share it. No engine is loaded.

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
the steeper of the two slopes each way; design is a line. Both stay at or above every row.

Measured again on the clean host on 2026-12-05, as the free-memory drop from the headroom probe:
AuK Base design 4.4 s took 18.4 GiB, a 71-word two-call design took 24.0, and clone 4.5 s took
15.2. AuK Flash took 15.6 for a 4.4-second edit with a 4.5-second reference, 17.2 for a clone
with a 115-second reference, and 32.9 for a 97-word two-call design. All stay below the bound
above. AuK Base uses the same estimator. A clone reference runs to the adapter's 120 seconds.
Clone and design split a script into calls of at most 25 seconds, and the adapter refuses a
seconds value that would span more than one call.

Edit is not split. The engine runs one call, with the requested seconds or the reference length.
Only the 4.4-second edit with a 4.5-second reference and a short instruction is measured, at
15.6 GiB. A longer edit or instruction has no estimate until it is measured.
"""

import math
from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import CHUNK_SECONDS, chunk_text, estimate_seconds

SHORTEST_CALL_SECONDS = 4.4
SHORTEST_REFERENCE_SECONDS = 4.5
LONGEST_REFERENCE_SECONDS = 120.0
CLONE_BASE_GIB = 15.0
CLONE_GIB_PER_CALL_SECOND = 1.45
CLONE_GIB_PER_REFERENCE_SECOND = 0.07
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
    extra_call = max(call, SHORTEST_CALL_SECONDS) - SHORTEST_CALL_SECONDS
    extra_reference = max(reference, SHORTEST_REFERENCE_SECONDS) - SHORTEST_REFERENCE_SECONDS
    peak = CLONE_BASE_GIB + CLONE_GIB_PER_CALL_SECOND * extra_call + CLONE_GIB_PER_REFERENCE_SECOND * extra_reference
    return round(peak + MARGIN_GIB, 1)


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
    extra_call = max(output, SHORTEST_CALL_SECONDS) - SHORTEST_CALL_SECONDS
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
