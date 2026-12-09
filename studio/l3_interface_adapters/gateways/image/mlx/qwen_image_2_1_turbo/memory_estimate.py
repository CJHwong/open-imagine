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
edit takes the lower tiers measured after that; see the constants below. The generate loop has
run with compile off since the same day; the tiers below were measured that way.

A drop reads about 1 GiB higher when more memory is free at the submit, so each tier is fitted to
its higher row.
"""

from collections.abc import Mapping
from typing import cast

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import (
    _edit_megapixels,
    _has_loras,
    _image_size,
    _reference_sizes,
)

GIB = 1024**3
# The weight bytes that stay resident while the model is loaded: the boundary budget of every
# build but the 8-bit one, which takes QWEN_TURBO_Q8_RESIDENT_GIB below.
QWEN_TURBO_WEIGHTS_GIB = 30_000_000_000 / GIB
# The 8-bit model holds far less than its weight files between runs. The fall in free memory
# from an empty studio to the idle model, office M5 Pro, 64 GiB, after each warm run: at most
# 8.06 GiB on 2026-12-06, the memory check off (measured-memory-and-time.md, "Qwen Turbo warm
# admission"), and 7.11 to 8.35 on 2026-12-08, the check on, where an edit with six references
# held 8.35 and 8.31 and its release gave back 8.22. The budget is the 8.35 plus 0.15. A budget
# bounds what a release returns, so admission refuses at once a run that the release could not fit.
QWEN_TURBO_Q8_RESIDENT_GIB = 8.5
QWEN_TURBO_CALIBRATED_QUANTIZE = None
QWEN_TURBO_GENERATE_SMALL_GIB = 32.5
# bf16 generate on a fresh studio, 2026-12-06, compile off, at the drop in `vm_stat` free plus
# inactive pages, with the free memory at the submit in brackets: 512 x 512 read 29.77 (50.3) and
# 30.95 (53.4) GiB, 768 x 768 38.13 and 38.26, and 960 x 640, the largest size of the 0.6 MP
# tier, 40.04 and 40.13 (50.2 to 51.1). 1024 x 1024 read 45.52 and 46.35 with 4 GiB left. Up to
# that area a generate takes the middle stair, just above the highest row before a 1.5 GiB
# margin; above it, the large step.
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
# headroom above 7 GiB. The last two columns are the remeasure with compile off, with 50 to 53 GiB
# free at the submit:
#
#   case                          drop GiB              compile off
#   edit 512, 1 reference         25.79, 27.12, 26.34   28.06, 25.94
#   edit 512, 3 references        27.50, 27.07, 26.94   27.11, 28.04
#   edit 512, 6 references        28.15, 28.75, 28.98   28.77, 29.24
#   edit 768, 1 reference         33.65, 34.02, 33.63   33.63, 33.87
#
# The references were 1024 x 1024. The engine resizes each one to the output area before the
# text encoder and the VAE read it, so a larger input changes only the decode on the CPU.
# Edit 1024 with one reference read 44.57 with 3.96 GiB left and memory compressed, so it reads
# low; 1024 with three references read 49.05 with 2.80 GiB left, and the grid stopped there.
# Larger edits, a mask, or more than six images keep the line above, which was fitted before
# the change and stays above every row.
# Each figure below sits just above its highest clean row, before the margin.
QWEN_TURBO_EDIT_MARGIN_AFTER_ENCODER_GIB = 1.5
QWEN_TURBO_EDIT_512_BASE_GIB = 28.1
QWEN_TURBO_EDIT_512_PER_EXTRA_REFERENCE_GIB = 0.23
QWEN_TURBO_EDIT_512_MAX_REFERENCES = 6
QWEN_TURBO_EDIT_768_ONE_REFERENCE_GIB = 34.1

# 8-bit weights, measured on the office M5 Pro, 64 GiB, 2026-12-06, with the generate loop's compile
# off and the edit's text encoder dropped before the loop, at the figure admission reads: the drop
# in macOS headroom, `vm_stat` free plus inactive pages, from the submit to the end of the case, on
# a fresh studio, two runs per case:
#
#   case                          drop GiB         least headroom GiB
#   generate 512                  23.24, 24.62     21.7
#   generate 768                  31.63, 32.03     13.8
#   generate 960 x 640            33.09, 33.55     12.45
#   generate 1024                 38.86, 41.16     6.6
#   edit 512, 1 reference         22.44, 20.19     27.75
#   edit 512, 3 references        21.09, 21.37     26.56
#   edit 512, 6 references        22.79, 22.85     24.84
#   edit 768, 1 reference         27.40, 27.11,    20.3
#                                 27.49
#   edit 1024, 1 reference        43.18, 42.32     10.2
#
# Edit 768 with three references read 47.31 with 0.36 GiB left and memory compressed, so it reads
# low, and the grid stopped there. Generate 1024 left 6.6 GiB, under the 7 GiB of a clean row, and
# an earlier 8-bit run read 45.50 there. Any other request keeps the bf16 bound, which stays above
# each of them.
#
# Remeasured on 2026-12-08 on main 71b3bbab, the same way, each edit cold after a release, with 43
# to 48 GiB free at the submit:
#
#   case                          drop GiB         least headroom GiB
#   edit 768, 2 references        27.76, 28.41     14.76
#   edit 768, 3 references        29.62, 28.77     15.23
#   edit 1024, 1 reference        36.03            7.02
#   generate 1024                 41.16, 42.99     5.41
#
# Edit 768 now has a tier up to three images, from two clean rows. The 47.31 of 2026-12-06 does
# not match the studio's own memory: its MLX high-water mark was 14.18 GB, against 15.04 and 15.30 today, and its
# process footprint peaked at 20.13 GiB. In the same 34 seconds the machine's compressed memory
# rose by 31.5 GiB and swap by 13.2 GB, which the studio's own figures do not account for.
# That run had the text-encoder drop, 8-bit weights, 8 steps, a 768 output, no model loaded and
# 47.7 GiB free. Its references were 1024 square, as in its sibling cases (its own case file is
# gone), against 512 today; the engine resizes each to the output before any model reads it. The 1024 edit stays on its tier. Generate 1024
# again left under 7 GiB, so it keeps the bf16 bound.
# Each figure below sits just above its highest row, before the margin.
QWEN_TURBO_Q8 = 8
QWEN_TURBO_Q8_MARGIN_GIB = 1.5
QWEN_TURBO_Q8_GENERATE_GIB = ((512 * 512, 24.8), (960 * 640, 33.7))
# Output side, the most images, and the peak of each measured edit tier.
QWEN_TURBO_Q8_EDIT_GIB = ((512, 6, 23.0), (768, 1, 27.6), (768, 3, 29.7), (1024, 1, 43.3))
# A mask edit, the picture and its mask, measured on 2026-12-09 on main 06fef5d8, the same way:
# office M5 Pro, 64 GiB, a fresh studio per run, the check off, 8 steps, seed 7, a 512 or 768
# square picture and a mask of the same size, 47.5 to 48.0 GiB free at the submit:
#
#   case                          drop GiB                least headroom GiB   seconds
#   mask edit 512, 2 images       20.03, 20.59, 20.80     27.04                12.7 to 13.8
#   mask edit 768, 2 images       28.91, 28.58, 28.64     19.07                24.8 to 27.0
#
# Each sits under the tier of an edit without a mask at its size, so a mask edit of the picture
# and its mask takes that tier. A mask edit above 768, or with any other image count, keeps the
# bf16 bound.
QWEN_TURBO_Q8_MASK_EDIT_IMAGES = 2
QWEN_TURBO_Q8_MASK_EDIT_LARGEST_SIDE = 768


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
    """The measured 8-bit step up to the 0.6 MP tier, or the bf16 step above it, which no 8-bit
    row covers, so it is a bound."""
    if bf16_peak is None:
        return None
    width, height = _image_size(payload.get("size", "512x512"))
    area = cast(int, width) * cast(int, height)
    for measured_area, peak in QWEN_TURBO_Q8_GENERATE_GIB:
        if area <= measured_area:
            return round(peak + QWEN_TURBO_Q8_MARGIN_GIB, 2)
    return Bounded(bf16_peak)


def _q8_edit(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...], bf16_peak: float | None
) -> float | None:
    """The measured 8-bit tier of an edit, or the bf16 figure, which no 8-bit row covers, so it
    is a bound. A mask edit has rows only for the picture and its mask, up to 768."""
    if bf16_peak is None:
        return None
    count = 1 if payload.get("each_reference") else len(references)
    megapixels = cast(float, _largest_edit_megapixels(payload, references))
    # The rows had exactly one picture and its mask, so the images sent count here, also when
    # each picture is edited on its own.
    if payload.get("mask") and (
        len(references) != QWEN_TURBO_Q8_MASK_EDIT_IMAGES
        or megapixels > QWEN_TURBO_Q8_MASK_EDIT_LARGEST_SIDE**2 / 1_000_000
    ):
        return Bounded(bf16_peak)
    for side, most_images, peak in QWEN_TURBO_Q8_EDIT_GIB:
        if megapixels <= side**2 / 1_000_000 and count <= most_images:
            return round(peak + QWEN_TURBO_Q8_MARGIN_GIB, 2)
    return Bounded(bf16_peak)


def _bf16_small_edit(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...], line_peak: float | None
) -> float | None:
    """The measured bf16 tiers: a 512 output with up to six images, or a 768 output with one.

    Anything else keeps the line, and so does a mask.
    """
    if line_peak is None or payload.get("mask"):
        return line_peak
    count = 1 if payload.get("each_reference") else len(references)
    megapixels = cast(float, _largest_edit_megapixels(payload, references))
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
    megapixels = _largest_edit_megapixels(payload, references)
    if megapixels is None:
        return None
    peak = (
        QWEN_TURBO_EDIT_BASE_GIB
        + QWEN_TURBO_EDIT_PER_MP_GIB * megapixels
        + QWEN_TURBO_EDIT_PER_REFERENCE_GIB * count
        + QWEN_TURBO_EDIT_MARGIN_GIB
    )
    if megapixels > QWEN_TURBO_EDIT_LARGE_MP:
        # No edit above 1.2 MP finished, so the floor is a bound from the run that failed.
        return Bounded(round(max(peak, QWEN_TURBO_EDIT_LARGE_FLOOR_GIB), 2))
    return round(peak, 2)


def _largest_edit_megapixels(payload: Mapping[str, object], references: tuple[tuple[int, int], ...]) -> float | None:
    """The output area of the largest run of an edit.

    With one image per reference and a matched size, each run takes its own reference's area,
    and the first run edits the first reference, so the last one alone can under-size it.
    """
    resolution = payload.get("resolution")
    if not payload.get("each_reference") or resolution not in (None, "match"):
        return _edit_megapixels(resolution, references, QWEN_TURBO_EDIT_MATCH_CAP)
    areas = [_edit_megapixels(resolution, (reference,), QWEN_TURBO_EDIT_MATCH_CAP) for reference in references]
    return max(cast(list[float], areas), default=None)
