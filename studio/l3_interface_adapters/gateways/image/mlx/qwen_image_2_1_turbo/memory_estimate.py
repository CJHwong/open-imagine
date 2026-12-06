"""Calibrated memory estimate for qwen21_turbo. No engine is loaded.

Measured on the office M5 Pro, 64 GiB, bf16, one seed per case, 2026-11-12.
The peak is the process footprint from `footprint -p`, sampled once a second.

Generate is a step, not a curve: 29 to 30 GiB up to 768, then 49 to 51 GiB from
1024. At the headroom drop on 2026-12-06 the 0.6 MP sizes read up to 40.11 GiB, so the step
has a middle stair: see the constants below. Edit is linear in output megapixels and reference count:
`48.22 + 0.65 * MP + 1.92 * refs`, plus the 1.2 GiB largest residual. The 1344
edit did not finish: Metal ran out of memory at a 52.48 GiB drop, so every edit
above 1.2 MP takes a 56 GiB floor. Input size does not move the peak: a 512 and a
4032 by 3024 reference measured 51 and 52 GiB.

The edit has dropped its text encoder before the loop since 2026-12-06, so a 512 or 768
edit takes the lower tiers measured after that; see the constants below.
"""

from collections.abc import Mapping
from typing import cast

from studio.l3_interface_adapters.gateways.memory.inputs import (
    _edit_megapixels,
    _has_loras,
    _image_size,
    _reference_sizes,
)

GIB = 1024**3
# The weight bytes that stay resident while the model is loaded, for a boundary policy.
QWEN_TURBO_WEIGHTS_GIB = 30_000_000_000 / GIB
QWEN_TURBO_CALIBRATED_QUANTIZE = None
QWEN_TURBO_GENERATE_SMALL_GIB = 31.2
# bf16 generate on a fresh studio, 2026-12-06, at the drop in `vm_stat` free plus inactive
# pages: 512 x 512 read 29.60 and 29.63 GiB (the small step rises from 31.0 to keep its margin), 768 x 768 37.06 and 37.55, and 960 x 640, the
# largest size of the 0.6 MP tier, 38.83 and 40.11. Up to that area a generate takes the
# middle stair, just above the highest row before a 1.5 GiB margin; above it, the large step.
QWEN_TURBO_GENERATE_MEDIUM_AREA = 960 * 640
QWEN_TURBO_GENERATE_MEDIUM_GIB = 41.7
QWEN_TURBO_GENERATE_SMALL_AREA = 512 * 512
QWEN_TURBO_GENERATE_LARGE_GIB = 52.0
QWEN_TURBO_EDIT_BASE_GIB = 48.22
QWEN_TURBO_EDIT_PER_MP_GIB = 0.65
QWEN_TURBO_EDIT_PER_REFERENCE_GIB = 1.92
QWEN_TURBO_EDIT_MARGIN_GIB = 1.20
QWEN_TURBO_EDIT_LARGE_MP = 1.2
QWEN_TURBO_EDIT_MATCH_CAP = 1344
QWEN_TURBO_EDIT_LARGE_FLOOR_GIB = 56.0
QWEN_TURBO_MAX_REFERENCES = 10

# bf16 edit since the edit drops its text encoder before the loop, measured at the headroom drop
# on a fresh studio, 2026-12-06, two runs per case and a third with the check on. Clean rows,
# headroom above 7 GiB:
#
#   case                          drop GiB
#   edit 512, 1 reference         25.79, 27.12, 26.34
#   edit 512, 3 references        27.50, 27.07, 26.94
#   edit 512, 6 references        28.15, 28.75, 28.98
#   edit 768, 1 reference         33.65, 34.02, 33.63
#
# The references were 1024 x 1024. The engine resizes each one to the output area before the
# text encoder and the VAE read it, so a larger input changes only the decode on the CPU.
# Edit 1024 with one reference read 44.57 with 3.96 GiB left and memory compressed, so it reads
# low; 1024 with three references read 49.05 with 2.80 GiB left, and the grid stopped there.
# Larger edits, a mask, or more than six images keep the line above, which was fitted before
# the change and stays above every row.
# Each figure below sits just above its highest clean row, before the margin.
QWEN_TURBO_EDIT_MARGIN_AFTER_ENCODER_GIB = 1.5
QWEN_TURBO_EDIT_512_BASE_GIB = 27.2
QWEN_TURBO_EDIT_512_PER_EXTRA_REFERENCE_GIB = 0.36
QWEN_TURBO_EDIT_512_MAX_REFERENCES = 6
QWEN_TURBO_EDIT_768_ONE_REFERENCE_GIB = 34.1

# 8-bit weights, measured on the office M5 Pro, 64 GiB, 2026-12-06, at the figure admission reads:
# the drop in macOS headroom, `vm_stat` free plus inactive pages, from the submit to the end of
# the case, on a fresh studio, two runs per case. Clean rows, headroom above 7 GiB:
#
#   case                          drop GiB
#   generate 512                  21.81, 24.17
#   generate 768                  29.84, 32.40
#   generate 960 x 640            34.46, 34.62, 34.84 (memory check on)
#   edit 512, 1 reference         36.58, 36.15
#   edit 512, 3 references        40.21, 39.60
#   edit 512, 6 references        43.24, 43.79
#
# Larger requests filled the machine: generate 1024 and 1328 read 37.26 to 48.55 and every edit
# from 768 read 46.81 to 51.05, with the headroom down to 1.6 to 5.5 GiB and memory compressed.
# Those rows read low, so a larger request keeps the bf16 bound, which stays above each of them.
# Each figure below sits just above its highest clean row, before the margin.
QWEN_TURBO_Q8 = 8
QWEN_TURBO_Q8_MARGIN_GIB = 1.5
QWEN_TURBO_Q8_GENERATE_GIB = ((512 * 512, 24.4), (960 * 640, 35.0))
QWEN_TURBO_Q8_EDIT_SIDE = 512
QWEN_TURBO_Q8_EDIT_BASE_GIB = 36.8
QWEN_TURBO_Q8_EDIT_PER_EXTRA_REFERENCE_GIB = 1.82
QWEN_TURBO_Q8_EDIT_MAX_REFERENCES = 6


def estimate_peak_gib(payload: Mapping[str, object], *, quantize: int | None = None) -> float | None:
    if quantize not in (QWEN_TURBO_CALIBRATED_QUANTIZE, QWEN_TURBO_Q8) or _has_loras(payload.get("loras")):
        return None
    mode = str(payload.get("mode") or "generate")
    references = _reference_sizes(payload.get("references"), payload.get("reference_sizes"))
    if references is None:
        return None
    if mode == "generate":
        peak = _generate(payload, references)
        return _q8_generate(payload, peak) if quantize == QWEN_TURBO_Q8 else peak
    if mode == "edit":
        peak = _edit(payload, references)
        if quantize == QWEN_TURBO_Q8:
            return _q8_edit(payload, references, peak)
        return _bf16_small_edit(payload, references, peak)
    return None


def _q8_generate(payload: Mapping[str, object], bf16_peak: float | None) -> float | None:
    """The measured 8-bit step up to the 0.6 MP tier, or the bf16 step above it."""
    if bf16_peak is None:
        return None
    width, height = _image_size(payload.get("size", "512x512"))
    area = cast(int, width) * cast(int, height)
    for measured_area, peak in QWEN_TURBO_Q8_GENERATE_GIB:
        if area <= measured_area:
            return round(peak + QWEN_TURBO_Q8_MARGIN_GIB, 2)
    return bf16_peak


def _q8_edit(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...], bf16_peak: float | None
) -> float | None:
    """The measured 8-bit line for a 512 output with up to six images and no mask, or the bf16
    bound."""
    if bf16_peak is None:
        return None
    count = 1 if payload.get("each_reference") else len(references)
    megapixels = cast(float, _edit_megapixels(payload.get("resolution"), references, QWEN_TURBO_EDIT_MATCH_CAP))
    if payload.get("mask") or count > QWEN_TURBO_Q8_EDIT_MAX_REFERENCES:
        return bf16_peak
    if megapixels > QWEN_TURBO_Q8_EDIT_SIDE**2 / 1_000_000:
        return bf16_peak
    peak = QWEN_TURBO_Q8_EDIT_BASE_GIB + QWEN_TURBO_Q8_EDIT_PER_EXTRA_REFERENCE_GIB * (count - 1)
    return round(peak + QWEN_TURBO_Q8_MARGIN_GIB, 2)


def _bf16_small_edit(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...], line_peak: float | None
) -> float | None:
    """The measured bf16 tiers: a 512 output with up to six images, or a 768 output with one.

    Anything else keeps the line, and so does a mask.
    """
    if line_peak is None or payload.get("mask"):
        return line_peak
    count = 1 if payload.get("each_reference") else len(references)
    megapixels = cast(float, _edit_megapixels(payload.get("resolution"), references, QWEN_TURBO_EDIT_MATCH_CAP))
    if megapixels <= 512**2 / 1_000_000 and count <= QWEN_TURBO_EDIT_512_MAX_REFERENCES:
        peak = QWEN_TURBO_EDIT_512_BASE_GIB + QWEN_TURBO_EDIT_512_PER_EXTRA_REFERENCE_GIB * (count - 1)
    elif megapixels <= 768**2 / 1_000_000 and count == 1:
        peak = QWEN_TURBO_EDIT_768_ONE_REFERENCE_GIB
    else:
        return line_peak
    return round(peak + QWEN_TURBO_EDIT_MARGIN_AFTER_ENCODER_GIB, 2)


def _generate(payload: Mapping[str, object], references: tuple[tuple[int, int], ...]) -> float | None:
    if references or payload.get("mask") or payload.get("each_reference"):
        return None
    width, height = _image_size(payload.get("size", "512x512"))
    if width is None or height is None:
        return None
    megapixels = width * height / 1_000_000
    if megapixels > 1328 * 1328 / 1_000_000:
        return None
    if width * height <= QWEN_TURBO_GENERATE_SMALL_AREA:
        return QWEN_TURBO_GENERATE_SMALL_GIB
    if width * height <= QWEN_TURBO_GENERATE_MEDIUM_AREA:
        return QWEN_TURBO_GENERATE_MEDIUM_GIB
    return QWEN_TURBO_GENERATE_LARGE_GIB


def _edit(payload: Mapping[str, object], references: tuple[tuple[int, int], ...]) -> float | None:
    if not references or len(references) > QWEN_TURBO_MAX_REFERENCES:
        return None
    if payload.get("mask") and len(references) < 2:
        return None
    # One image per reference edits each on its own, so only one is in memory.
    count = 1 if payload.get("each_reference") else len(references)
    megapixels = _edit_megapixels(payload.get("resolution"), references, QWEN_TURBO_EDIT_MATCH_CAP)
    if megapixels is None:
        return None
    peak = (
        QWEN_TURBO_EDIT_BASE_GIB
        + QWEN_TURBO_EDIT_PER_MP_GIB * megapixels
        + QWEN_TURBO_EDIT_PER_REFERENCE_GIB * count
        + QWEN_TURBO_EDIT_MARGIN_GIB
    )
    if megapixels > QWEN_TURBO_EDIT_LARGE_MP:
        peak = max(peak, QWEN_TURBO_EDIT_LARGE_FLOOR_GIB)
    return round(peak, 2)
