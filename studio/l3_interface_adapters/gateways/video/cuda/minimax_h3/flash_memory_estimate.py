"""Calibrated memory estimate for HyperFlow H3 Flash on CUDA. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, six steps, through the studio API, one job
at a time. A cold 512 by 288, 124-frame run moved MemAvailable by 48.96 GiB, which includes the
load; the model then idled 43.81 GiB below the baseline. Warm runs moved it by 4.79 GiB at 345
frames, 13.03 at 1280 by 704 and 124 frames, 9.20 with two pictures, and 5.75 with one picture
and a 5 s track. The declared idle footprint is 43.1 GiB. The MemAvailable peaks were 50.5 and
58.5 GiB. A free-page run on 2026-12-14 read 67.3 GiB cold; the constants below are the
free-page peaks, because admission now measures free pages. The line between the two sizes is straight in H3 rows, the
latent tokens the transformer sees, and the top segment continues past the largest measured
clip. Each picture adds 3.5 GiB and a track adds 1.0 for the cold case the peak must cover.

Edit, extend, video to audio and a Generate with a clip or a sound read their own measured lines,
as on base H3 (`memory_estimate.CudaFit`).
"""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import REFERENCE_EDGE
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import CudaFit, estimate_with
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import h3_rows
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine

FLASH_CUDA_RESIDENT_GIB = 43.1
FLASH_CUDA_SMALL_ROWS = h3_rows(512, 288, 124, 0)
FLASH_CUDA_LARGE_ROWS = h3_rows(1280, 704, 124, 0)
# Free-page peaks, measured on 2026-12-14 after the cache fix. A cold 512 by 288, 73-frame
# run began with 68.4 GiB of MemFree beside the language model and the image model and left
# 1.11 GiB, so it took 67.3 GiB of free pages. The MemAvailable figure of 48.96 undercounts
# it by about 18 GiB because the kernel reclaims clean file pages during the run. The small
# peak is that 67.3 plus 1.2. The large peak applies the same 18 GiB cold-load correction to
# its 58.5 GiB MemAvailable figure; no free-page run at that size exists yet. A warm model
# still credits its 43.1 GiB idle, so the correction only reaches a cold load.
FLASH_CUDA_SMALL_PEAK_GIB = 68.5
FLASH_CUDA_LARGE_PEAK_GIB = 76.5
FLASH_CUDA_PICTURE_GIB = 3.5
FLASH_CUDA_AUDIO_GIB = 1.0
FLASH_CUDA_MAX_PICTURES = 9
FLASH_CUDA_MEASURED_PICTURES = 2
FLASH_CUDA_MAX_STILLS = 2
FLASH_CUDA_MAX_DIMENSION = 1280
# Edit, extend and video to audio on Flash: the Spark est rows of 2026-12-11 on main b660e3ef
# (ledger-spark-ops.md), the studio API, warm, seed 0, six steps, against a baseline of
# 118.99 GiB. Each point takes the larger of the cold load's 48.96 and its reading, keeps 1.5 GiB
# above it, and rounds up to the next 0.1 GiB. Two source lengths share an extend's rows; the
# point takes the larger reading. The rows count as on base H3 (`memory_estimate`).
#
#   mode     canvas       source  new / pictures   rows    reading   point
#   extend   512 x 288       49   124               7442    48.40     50.5
#   extend   512 x 288      145   124               7442    48.65     50.5
#   extend   1280 x 704      49   124              42770    60.28     62.5
#   extend   1280 x 704     145   124              42770    60.93     62.5
#   extend   1280 x 704     145   328              96250    81.58     83.1
#   V2A      512 x 288      124     -               5886    51.56     53.1
#   V2A      512 x 288      345     -              15982    52.55     54.1
#   V2A      1280 x 704     124     -              33854    53.08     54.6
#   V2A      1280 x 704     345     -              91790    62.45     64.0
#   edit     1280 x 704     124   1 picture        40508    60.67     62.2
#   edit     1280 x 704     124   9 pictures       47932    65.58     67.1
#
# The Flash warmup, a V2A of 512 x 288 from 124 frames, read 65.68 and sets no point: base H3 was
# still resident when it began, and Flash's own load in it was 47.9 GiB from the baseline.
# No video to audio of 1152 x 896 ran on Flash, so past 91790 rows, which includes a source of
# unknown size at the longest length, a video to audio names no figure.
# Each point below is its MemAvailable reading plus the measured 18 GiB cold-load
# correction, because a free-page run pays for cache the old reading reclaimed. See the
# comment above FLASH_CUDA_SMALL_PEAK_GIB.
FLASH_EDIT_LINE = PeakLine(((40508, 80.2), (47932, 85.1)))
FLASH_EXTEND_LINE = PeakLine(((7442, 68.5), (42770, 80.5), (96250, 101.1)))
FLASH_SCORE_LINE = PeakLine(((5886, 71.1), (15982, 72.1), (33854, 72.6), (91790, 82.0)))
# A Generate with a reference clip or a sound on Flash: the same Spark est rows as base H3's
# media line, six steps. Each point takes the larger of the cold load's 48.96 and its reading,
# keeps 1.5 GiB above it, and rounds up to the next 0.1 GiB.
#
#   row  rows    reading   point
#   B1    6292    48.62     50.5
#   C4    7038    46.09     50.5
#   B4    7082    46.44 *   50.5
#   B5    7482    46.40     50.5
#   C1    8862    49.15     50.7
#   B2    9172    48.66     50.5
#   B6   10188    49.14     50.7
#   B3   12052    50.48     52.0
#   L1   33856    55.12     56.7
#   C2   39580    59.01     60.6
#   C5   47644    67.10     68.6
#   C3  108908    87.02     88.6
#
# * the larger of the two sound orders; the other read 46.03. The line dips from C1 to B2. Both are
# measured runs, and each point keeps its own figure.
FLASH_MEDIA_LINE = PeakLine(
    (
        (6292, 68.5),
        (7038, 68.5),
        (7082, 68.5),
        (7482, 68.5),
        (8862, 68.7),
        (9172, 68.5),
        (10188, 68.7),
        (12052, 70.0),
        (33856, 74.7),
        (39580, 78.6),
        (47644, 86.6),
        (108908, 106.6),
    )
)

FLASH_FIT = CudaFit(
    FLASH_CUDA_SMALL_PEAK_GIB,
    FLASH_CUDA_LARGE_PEAK_GIB,
    FLASH_CUDA_PICTURE_GIB,
    FLASH_CUDA_AUDIO_GIB,
    FLASH_CUDA_MEASURED_PICTURES,
    FLASH_CUDA_MAX_PICTURES,
    FLASH_CUDA_MAX_STILLS,
    edit=FLASH_EDIT_LINE,
    extend=FLASH_EXTEND_LINE,
    score=FLASH_SCORE_LINE,
    media=FLASH_MEDIA_LINE,
)


def estimate_peak_gib(payload: Mapping[str, object], reference_edge: int = REFERENCE_EDGE) -> float | None:
    return estimate_with(FLASH_FIT, payload, reference_edge)
