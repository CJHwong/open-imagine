"""Calibrated memory estimate for qwen21_turbo_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, bf16, through the studio API, one job at a
time, on 2026-11-28, with a fresh studio for the model. Free memory is MemAvailable, sampled
five times a second. A cold 512-square run moved it by 37.01 GiB, which includes the load, and
the studio then idled 34.0 GiB below the baseline. Warm runs moved it by 2.46 at 512 square,
9.94 at 1024, 16.65 at 1328, 17.88 and 18.90 for one edit at 1344, 29.92 for four edits there,
and 38.71 for an edit with ten references at 1024. The first request of a fresh studio with ten
references at 1344, load included, moved it by 97.28 GiB and left 21.36 GiB free. The
whole-machine peaks, read from the baseline before the load, are 43.37 at 1024, 50.78 at 1328,
67.64 for the four-reference edit at 1344, 72.81 for the ten-reference edit at 1024 and 97.28
for the ten-reference edit at 1344. The constants below are those peaks plus 1.5 GiB; the small
generate uses the 1024 peak, the top of its size step. The 17 November campaign read smaller
drops because its cases shared one studio and a retained pool; those figures did not cover a
fresh run and are replaced.
"""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import (
    _edit_megapixels,
    _has_loras,
    _image_size,
    _reference_sizes,
)

QWEN_TURBO_CUDA_RESIDENT_GIB = 34.0
QWEN_TURBO_CUDA_GENERATE_SMALL_GIB = 44.9
QWEN_TURBO_CUDA_GENERATE_LARGE_GIB = 52.3
QWEN_TURBO_CUDA_EDIT_GIB = 69.2
QWEN_TURBO_CUDA_EDIT_MANY_REFERENCES_GIB = 74.3
QWEN_TURBO_CUDA_EDIT_MANY_LARGE_GIB = 98.8
QWEN_TURBO_CUDA_EDIT_MANY_REFERENCES = 4
QWEN_TURBO_CUDA_EDIT_MATCH_CAP = 1344
QWEN_TURBO_CUDA_MAX_REFERENCES = 10
QWEN_TURBO_CUDA_LARGE_MEGAPIXELS = 1.2
QWEN_TURBO_CUDA_CALIBRATED_QUANTIZE = "bf16"


def estimate_peak_gib(payload: Mapping[str, object], *, quantize: str | None = None) -> float | None:
    if quantize != QWEN_TURBO_CUDA_CALIBRATED_QUANTIZE or _has_loras(payload.get("loras")):
        return None
    mode = str(payload.get("mode") or "generate")
    references = _reference_sizes(payload.get("references"), payload.get("reference_sizes"))
    if references is None:
        return None
    if mode == "generate":
        return _generate(payload, references)
    if mode == "edit":
        return _edit(payload, references)
    return None


def _generate(payload: Mapping[str, object], references: tuple[tuple[int, int], ...]) -> float | None:
    if references or payload.get("mask") or payload.get("each_reference"):
        return None
    width, height = _image_size(payload.get("size", "512x512"))
    if width is None or height is None or width * height > 1328 * 1328:
        return None
    if width * height / 1_000_000 >= QWEN_TURBO_CUDA_LARGE_MEGAPIXELS:
        return QWEN_TURBO_CUDA_GENERATE_LARGE_GIB
    return QWEN_TURBO_CUDA_GENERATE_SMALL_GIB


def _edit(payload: Mapping[str, object], references: tuple[tuple[int, int], ...]) -> float | None:
    if not references or len(references) > QWEN_TURBO_CUDA_MAX_REFERENCES:
        return None
    # A mask is the last reference, so a marked run carries the picture and the mask.
    if payload.get("mask") and len(references) < 2:
        return None
    # One image per reference edits each on its own, so only one is in memory. A mask wins over
    # it, as in the use case: a marked run edits every reference together.
    count = 1 if payload.get("each_reference") and not payload.get("mask") else len(references)
    megapixels = _edit_megapixels(payload.get("resolution"), references, QWEN_TURBO_CUDA_EDIT_MATCH_CAP)
    if megapixels is None:
        return None
    if count > QWEN_TURBO_CUDA_EDIT_MANY_REFERENCES:
        if megapixels >= QWEN_TURBO_CUDA_LARGE_MEGAPIXELS:
            return QWEN_TURBO_CUDA_EDIT_MANY_LARGE_GIB
        return QWEN_TURBO_CUDA_EDIT_MANY_REFERENCES_GIB
    return QWEN_TURBO_CUDA_EDIT_GIB
