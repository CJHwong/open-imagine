"""Calibrated memory estimate for drama3_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, the official FP8 checkpoint, through the
studio API. A cold 50-character run loaded the weights and moved MemAvailable by 46.85 GiB;
the model then idled at 45.16 GiB less than the baseline. A warm 4,000-character script moved
it by 4.21 GiB, which is 49.37 GiB from the baseline, and a 12 s clone by 0.44. The 51 GiB peak
keeps 1.6 GiB above the largest total. A clone carries a reference of at most 15 seconds and
measured less than a generate. Clones were measured with 5 and 12 second references, so a
longer or unreadable reference takes the same figure as a bound.
"""

from collections.abc import Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds

DRAMA3_CUDA_PEAK_GIB = 51.0
DRAMA3_CUDA_TEXT_GIB_PER_CHARACTER = 0.00015
DRAMA3_CUDA_LONGEST_MEASURED_REFERENCE = 12.0


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode not in ("generate", "clone"):
        return None
    if mode == "generate" and payload.get("reference"):
        return None
    text = payload.get("text", payload.get("prompt", ""))
    if not isinstance(text, str):
        return None
    figure = round(DRAMA3_CUDA_PEAK_GIB + len(text) * DRAMA3_CUDA_TEXT_GIB_PER_CHARACTER, 2)
    if mode != "clone":
        return figure
    reference = _reference_seconds(payload.get("reference"))
    return figure if reference is not None and reference <= DRAMA3_CUDA_LONGEST_MEASURED_REFERENCE else Bounded(figure)
