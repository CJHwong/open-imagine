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

# Isolated Studio runs on Spark, 2026-12-02. Peaks include the cold model load.
# Each bound adds at least 3.2 GiB to the measured peak. Other shapes remain unmeasured.
EDIT_PEAKS = {
    ("day-to-night", 768, 448, 97): 91.0,  # 87.73 GiB
    ("water-simulation", 1280, 704, 97): 95.0,  # 91.37 GiB
    ("clean-plate", 1024, 576, 49): 91.0,  # 87.21 GiB
    ("deblur", 960, 544, 121): 96.0,  # 92.07 GiB
    ("decompression", 960, 544, 121): 94.5,  # 90.90 GiB
    ("restore", 960, 544, 97): 95.5,  # 91.83 GiB
    ("upscale-2x", 768, 768, 49): 88.0,  # 84.60 GiB
    ("layout-to-render", 1920, 1088, 65): 101.5,  # 97.92 GiB
}


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode == "edit":
        size = tuple(_positive_integer(payload.get(name)) for name in ("width", "height", "num_frames"))
        return EDIT_PEAKS.get((str(payload.get("adapter") or ""), *size))
    if mode != "generate":
        return None
    width = _positive_integer(payload.get("width", 384))
    height = _positive_integer(payload.get("height", 384))
    frames = _positive_integer(payload.get("num_frames", 25))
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
