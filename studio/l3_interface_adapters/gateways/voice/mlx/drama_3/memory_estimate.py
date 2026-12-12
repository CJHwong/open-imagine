"""Calibrated memory estimate for drama3. No engine is loaded."""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds

GIB = 1024**3

# Calibrated only on the office M5 Pro, macOS, 64 GiB, with the pinned 8-bit
# MLX checkpoint. Re-measure after any setup change.
#
# Measured on 2026-11-12, one seed per case, through the studio's own API, as the
# drop in free memory:
#
#   case                      drop GiB   seconds
#   clone, 5 s reference       40.96       4.1
#   clone, 15 s reference      42.24       5.1
#   generate, 50 characters    41.60      25.2
#   generate, 700 characters   41.60      29.2
#
# Measured again on 2026-12-08, main 71b3bbab, a fresh studio per case, the check off, two runs
# each. Every run had 27 to 37 GiB of its own memory compressed or swapped, so the drop reads low
# and the footprint ledger, which counts those pages at full size, is the figure beside it:
#
#   case                       drop GiB        ledger GiB      seconds
#   generate, 50 characters    40.85, 40.66    40.69, 41.28    14.3, 14.6
#   generate, 700 characters   40.68, 40.59    41.35, 41.28    45.3, 45.4
#   generate, 2,000 characters 40.28, 35.66    41.52, 41.37    107.0, 132.7
#   clone, 5 s reference       41.17, 40.50    41.17, 41.42    14.0, 15.7
#   clone, 15 s reference      37.24, 38.12    42.02, 42.11    24.9, 29.6
#
# The model runs in a child process, so these rows carry no MLX high-water mark.
#
# Every row with a method reads 42.24 GiB or lower. The peak is that 42.24 plus the 1.5 GiB
# margin of the image and video estimates, so with the 8 GiB reserve a run needs 51.8 GiB free.
# The earlier figure, 47.0, was a coarse drop of 44.8 plus 2.2; that 44.8, and the 43.5 named
# below, have no rows. The length term stays, although no row grew with the script.
DRAMA_CALIBRATED_PEAK_GIB = 43.8
DRAMA_TEXT_GIB_PER_CHARACTER = 0.00015
# The pinned eight-bit pack holds about 42 GB of weights, which is 39.1 GiB. The
# child holds them while it stays loaded, so admission subtracts this from the peak
# of a second run. The measured drop of 41.6 to 43.5 GiB keeps the decode buffers,
# so the subtraction charges those and stays conservative.
DRAMA_WEIGHTS_GIB = 39.1


# A clone was measured with 5 and 15 second references, both under the generate peak. A
# longer reference has no measurement, so it has no estimate.
DRAMA_LONGEST_REFERENCE_SECONDS = 15.0


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode == "clone":
        reference = _reference_seconds(payload.get("reference"))
        if reference is None or reference > DRAMA_LONGEST_REFERENCE_SECONDS:
            return None
    elif mode != "generate" or payload.get("reference"):
        return None
    text = payload.get("text", payload.get("prompt", ""))
    if not isinstance(text, str):
        return None
    return DRAMA_CALIBRATED_PEAK_GIB + len(text) * DRAMA_TEXT_GIB_PER_CHARACTER
