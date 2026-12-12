"""Calibrated memory estimate for minimax_h3_image on CUDA. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, fp8, six steps, through the studio API,
one job at a time, on 2026-12-05. Free memory is MemAvailable, sampled five times a second.
A cold 1024-square generate moved it by 61.99 GiB, which includes the load; the model then
idled 60.4 GiB below the baseline. Warm generates moved it by 0.01 GiB at 1024 square, 0.03
at 1024 by 576, 2.35 at 2048 square, 0.00 at 2560 by 1440 and 0.06 at 2304 by 1728. The peak
is the drop from the fresh baseline, so the 2048-square run peaked at 64.3 GiB. A warm edit
at 2048 square with one 2048-square reference peeked at 67.3 GiB, and with four at 75.1.
The line between 1024 and 2048 follows the output token count of 16-pixel patches.

The reference cost was refit on 2026-12-06 from edits that each started on a freshly loaded
model, with real pictures and the output matching the first reference. Above the output's
own peak, one reference at 1024 added 1.60 GiB, two 3.90 and four 6.27; at 2048 one added
2.98, two 6.48 and four 12.1. Four at 1024 hold the tokens of one at 2048 yet cost 3.3 GiB
more, so each reference costs a fixed 1.1 GiB beside 2.0 GiB per 2048-square of tokens,
after the engine clamps its short edge to 1024 to 2048. The earlier fit charged tokens only
and read four references at 1024 1.8 GiB below the measured 68.28. The constants below are
whole-machine peaks, and the estimate adds one 1.5 GiB margin.

The fp8-encoder build keeps the transformer at bf16. Measured the same way on 2026-12-06, two
fresh-load repeats per case, it peaked at 92.92 GiB generating at 1024 square and 93.84 at 2048.
In a sequence the studio keeps the pool that earlier requests grew, so later requests peaked
higher: generates at 94.33 to 94.41 GiB at every size, and a cold reload right after a cancel
at 93.6. One flat line at 94.5 covers them all. Its edits follow the fp8 reference cost on that
line with a base of 0.7 instead of 0.4: two references at 2048 peaked at 101.31 in a sequence
and four at 1024 at 100.65, so every measured row sits under its estimate by the full margin.
"""

from collections.abc import Mapping
from math import ceil

from studio.l3_interface_adapters.gateways.memory.inputs import (
    _has_loras,
    _image_size,
    _reference_sizes,
)

MINIMAX_H3_IMAGE_CUDA_SMALL_TOKENS = (1024 // 16) * (1024 // 16)
MINIMAX_H3_IMAGE_CUDA_LARGE_TOKENS = (2048 // 16) * (2048 // 16)
# For each measured build: the generate peak at 1024 and at 2048 square, and the edit base.
MINIMAX_H3_IMAGE_CUDA_BUILDS_GIB = {"fp8": (62.0, 64.3, 0.4), "fp8-encoder": (94.5, 94.5, 0.7)}
MINIMAX_H3_IMAGE_CUDA_PEAK_MARGIN_GIB = 1.5
MINIMAX_H3_IMAGE_CUDA_REFERENCE_TOKENS = (2048 // 16) * (2048 // 16)
MINIMAX_H3_IMAGE_CUDA_REFERENCE_PEAK_GIB = 2.0
MINIMAX_H3_IMAGE_CUDA_REFERENCE_FIXED_GIB = 1.1
MINIMAX_H3_IMAGE_CUDA_MAX_SIDE = 4096
MINIMAX_H3_IMAGE_CUDA_MAX_PIXELS = 2048 * 2048
MINIMAX_H3_IMAGE_CUDA_MAX_REFERENCES = 4


def estimate_peak_gib(payload: Mapping[str, object], *, quantize: str | None = None) -> float | None:
    build = MINIMAX_H3_IMAGE_CUDA_BUILDS_GIB.get(quantize or "")
    if build is None or _has_loras(payload.get("loras")):
        return None
    small, large, base = build
    line = (small, large)
    mode = str(payload.get("mode") or "generate")
    references = _reference_sizes(payload.get("references"), payload.get("reference_sizes"))
    if references is None:
        return None
    if mode == "generate":
        peak = _generate(payload, references, line)
    elif mode == "edit":
        peak = _edit(payload, references, line, base)
    else:
        return None
    return None if peak is None else round(peak + MINIMAX_H3_IMAGE_CUDA_PEAK_MARGIN_GIB, 1)


def _tokens(width: int, height: int) -> int:
    """The transformer rows of one image: 16-pixel patches on each side."""
    return ceil(width / 16) * ceil(height / 16)


def _generate_peak(tokens: int, line: tuple[float, float]) -> float:
    small, large = line
    if tokens <= MINIMAX_H3_IMAGE_CUDA_SMALL_TOKENS:
        return small
    fraction = (tokens - MINIMAX_H3_IMAGE_CUDA_SMALL_TOKENS) / (
        MINIMAX_H3_IMAGE_CUDA_LARGE_TOKENS - MINIMAX_H3_IMAGE_CUDA_SMALL_TOKENS
    )
    return small + (large - small) * fraction


def _generate(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...], line: tuple[float, float]
) -> float | None:
    if references or payload.get("mask") or payload.get("each_reference"):
        return None
    width, height = _image_size(payload.get("size", "1024x1024"))
    if width is None or height is None or not _allowed(width, height):
        return None
    return _generate_peak(_tokens(width, height), line)


def _allowed(width: int, height: int) -> bool:
    if not 256 <= width <= MINIMAX_H3_IMAGE_CUDA_MAX_SIDE or not 256 <= height <= MINIMAX_H3_IMAGE_CUDA_MAX_SIDE:
        return False
    return width * height <= MINIMAX_H3_IMAGE_CUDA_MAX_PIXELS


def _edit(
    payload: Mapping[str, object],
    references: tuple[tuple[int, int], ...],
    line: tuple[float, float],
    base: float,
) -> float | None:
    if not references or len(references) > MINIMAX_H3_IMAGE_CUDA_MAX_REFERENCES:
        return None
    width, height = _output_size(payload, references)
    if width is None or height is None or not _allowed(width, height):
        return None
    peak = _generate_peak(_tokens(width, height), line)
    counts = []
    for size in references:
        tokens = _reference_tokens(*size)
        if tokens is None or tokens > MINIMAX_H3_IMAGE_CUDA_REFERENCE_TOKENS:
            return None
        counts.append(tokens)
    reference_peak = (
        MINIMAX_H3_IMAGE_CUDA_REFERENCE_FIXED_GIB * len(counts)
        + MINIMAX_H3_IMAGE_CUDA_REFERENCE_PEAK_GIB * sum(counts) / MINIMAX_H3_IMAGE_CUDA_REFERENCE_TOKENS
    )
    return peak + base + reference_peak


def _output_size(
    payload: Mapping[str, object], references: tuple[tuple[int, int], ...]
) -> tuple[int | None, int | None]:
    """The canvas the engine renders: the named size, or the first reference for Match."""
    size = payload.get("size", "match")
    if size == "match":
        return references[0]
    return _image_size(size)


def _reference_tokens(width: int, height: int) -> int | None:
    """The rows one reference costs after the engine clamps its short edge to 1024..2048."""
    short = min(width, height)
    target = min(max(short, 1024), 2048)
    scale = target / short
    if max(width * scale, height * scale) > MINIMAX_H3_IMAGE_CUDA_MAX_SIDE:
        return None
    return _tokens(round(width * scale), round(height * scale))
