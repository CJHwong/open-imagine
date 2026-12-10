"""Calibrated memory estimate for HyperFlow H3 Flash on CUDA. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, six steps, through the studio API, one job
at a time. A cold 512 by 288, 124-frame run moved MemAvailable by 48.96 GiB, which includes the
load; the model then idled 43.81 GiB below the baseline. Warm runs moved it by 4.79 GiB at 345
frames, 13.03 at 1280 by 704 and 124 frames, 9.20 with two pictures, and 5.75 with one picture
and a 5 s track. The declared idle footprint is 43.1 GiB. The peaks are 50.5 and 58.5 GiB, the
measurements plus 1.5 and 2.4 GiB. The line between the two sizes is straight in H3 rows, the
latent tokens the transformer sees, and the top segment continues past the largest measured
clip. Each picture adds 3.5 GiB and a track adds 1.0 for the cold case the peak must cover.

The other modes and a Generate with a clip or a sound read their own lines, as on base H3
(`memory_estimate.CudaFit`).
"""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import REFERENCE_EDGE
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import CudaFit, estimate_with
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import h3_rows
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine

FLASH_CUDA_RESIDENT_GIB = 43.1
FLASH_CUDA_SMALL_ROWS = h3_rows(512, 288, 124, 0)
FLASH_CUDA_LARGE_ROWS = h3_rows(1280, 704, 124, 0)
FLASH_CUDA_SMALL_PEAK_GIB = 50.5
FLASH_CUDA_LARGE_PEAK_GIB = 58.5
FLASH_CUDA_PICTURE_GIB = 3.5
FLASH_CUDA_AUDIO_GIB = 1.0
FLASH_CUDA_MAX_PICTURES = 9
FLASH_CUDA_MEASURED_PICTURES = 2
FLASH_CUDA_MAX_STILLS = 2
FLASH_CUDA_MAX_DIMENSION = 1280
# Edit, extend and video to audio on Flash: the Spark calibration of 2026-12-10
# (ledger-spark-ops.md) sets these. Until then each mode is unmeasured.
FLASH_EDIT_LINE: PeakLine | None = None
FLASH_EXTEND_LINE: PeakLine | None = None
FLASH_SCORE_LINE: PeakLine | None = None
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
#
# * the larger of the two sound orders; the other read 46.03. The line dips from C1 to B2. Both are
# measured runs, and each point keeps its own figure.
FLASH_MEDIA_LINE = PeakLine(
    (
        (6292, 50.5),
        (7038, 50.5),
        (7082, 50.5),
        (7482, 50.5),
        (8862, 50.7),
        (9172, 50.5),
        (10188, 50.7),
        (12052, 52.0),
        (33856, 56.7),
        (39580, 60.6),
        (47644, 68.6),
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
