"""Calibrated memory estimate for ltx25_cuda. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, through the studio API, one job at a time.
A cold 384-square 25-frame run moved MemAvailable by 82.46 GiB, which includes the weight load
and the prompt enhancer; the model then idled 78.59 GiB below the baseline. Warm runs moved it
by 8.31 GiB at 768 square and 121 frames, and 15.31 GiB at 1920 by 1088 and 121 frames. The
declared idle footprint is 80 GiB, so the peaks are 84, 89.5 and 97 GiB: the measurements plus
1.5, 1.2 and 1.7 GiB. The line between two points is straight in latent tokens, which is how
the video attention grows, and the top segment continues past the largest measured clip.
"""

from collections.abc import Mapping

from studio.l1_entities.video_estimate import tokens
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer

LTX_CUDA_RESIDENT_GIB = 80.0
LTX_CUDA_SMALL_TOKENS = tokens(384, 384, 25)
LTX_CUDA_MID_TOKENS = tokens(768, 768, 121)
LTX_CUDA_LARGE_TOKENS = tokens(1920, 1088, 121)
LTX_CUDA_SMALL_PEAK_GIB = 84.0
LTX_CUDA_MID_PEAK_GIB = 89.5
LTX_CUDA_LARGE_PEAK_GIB = 97.0
LTX_CUDA_MAX_WIDTH = 1920
LTX_CUDA_MAX_HEIGHT = 1088
LTX_CUDA_MAX_FRAMES = 361

# An Edit peak is the generate peak of its output shape plus a margin of its own effect: the
# in-context pipeline adds the reference clip's tokens, and Layout to Render adds its upsampler.
# Isolated Studio runs on Spark, 2026-12-02, cold model load included. Each margin is the most
# a measured peak of that effect rose above the generate curve, plus at least 3.2 GiB, rounded
# up to the half GiB. Upscale 2x reads its reference at half the output size, so its peak sits
# under the curve of its output.
#
#   effect            output          measured   generate curve   above it
#   day-to-night      768x448x97      87.73      86.4             +1.33
#   water-simulation  1280x704x97     91.37      90.2             +1.17
#   clean-plate       1024x576x49     87.21      86.2             +1.01
#   deblur            960x544x121     92.07      88.8             +3.27
#   decompression     960x544x121     90.90      88.8             +2.10
#   restore           960x544x97      91.83      87.9             +3.93
#   upscale-2x        768x768x49      84.60      86.2             -1.60
#   layout-to-render  1920x1088x65    97.92      92.4             +5.52
#
# Portrait twins and longer clips, the same day, through the same path. An H3-Image download
# ran beside them, so they may read high; each margin covers them as measured.
#
#   day-to-night      448x768x97      87.48      86.4             +1.08
#   water-simulation  704x1280x97     92.02      90.2             +1.82
#   clean-plate       576x1024x49     87.54      86.2             +1.34
#   deblur            544x960x121     89.15      88.8             +0.35
#   decompression     544x960x121     91.11      88.8             +2.31
#   restore           544x960x97      90.43      87.9             +2.53
#   upscale-2x        768x1280x121    93.15      91.5             +1.65
EDIT_MARGINS = {
    "day-to-night": 5.0,
    "water-simulation": 5.5,
    "clean-plate": 5.0,
    "deblur": 6.5,
    "decompression": 6.0,
    "restore": 7.5,
    "upscale-2x": 5.0,
    "layout-to-render": 9.0,
}


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode == "edit":
        margin = EDIT_MARGINS.get(str(payload.get("adapter") or ""))
        size = tuple(_positive_integer(payload.get(name)) for name in ("width", "height", "num_frames"))
        if margin is None or None in size:
            return None
        peak = _generate_peak(*size)
        return None if peak is None else round(peak + margin, 1)
    if mode != "generate":
        return None
    return _generate_peak(
        _positive_integer(payload.get("width", 384)),
        _positive_integer(payload.get("height", 384)),
        _positive_integer(payload.get("num_frames", 25)),
    )


def _generate_peak(width: int | None, height: int | None, frames: int | None) -> float | None:
    if width is None or height is None or frames is None:
        return None
    if max(width, height) > LTX_CUDA_MAX_WIDTH or width * height > LTX_CUDA_MAX_WIDTH * LTX_CUDA_MAX_HEIGHT:
        return None
    if not 9 <= frames <= LTX_CUDA_MAX_FRAMES:
        return None
    token_count = tokens(width, height, frames)
    if token_count <= LTX_CUDA_SMALL_TOKENS:
        return LTX_CUDA_SMALL_PEAK_GIB
    if token_count <= LTX_CUDA_MID_TOKENS:
        fraction = (token_count - LTX_CUDA_SMALL_TOKENS) / (LTX_CUDA_MID_TOKENS - LTX_CUDA_SMALL_TOKENS)
        return round(LTX_CUDA_SMALL_PEAK_GIB + (LTX_CUDA_MID_PEAK_GIB - LTX_CUDA_SMALL_PEAK_GIB) * fraction, 1)
    fraction = (token_count - LTX_CUDA_MID_TOKENS) / (LTX_CUDA_LARGE_TOKENS - LTX_CUDA_MID_TOKENS)
    return round(LTX_CUDA_MID_PEAK_GIB + (LTX_CUDA_LARGE_PEAK_GIB - LTX_CUDA_MID_PEAK_GIB) * fraction, 1)
