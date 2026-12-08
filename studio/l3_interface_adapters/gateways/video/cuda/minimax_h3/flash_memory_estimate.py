"""Calibrated memory estimate for HyperFlow H3 Flash on CUDA. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, six steps, through the studio API, one job
at a time. A cold 512 by 288, 124-frame run moved MemAvailable by 48.96 GiB, which includes the
load; the model then idled 43.81 GiB below the baseline. Warm runs moved it by 4.79 GiB at 345
frames, 13.03 at 1280 by 704 and 124 frames, 9.20 with two pictures, and 5.75 with one picture
and a 5 s track. The declared idle footprint is 43.1 GiB. The peaks are 50.5 and 58.5 GiB, the
measurements plus 1.5 and 2.4 GiB. The line between the two sizes is straight in H3 rows, the
latent tokens the transformer sees, and the top segment continues past the largest measured
clip. Each picture adds 3.5 GiB and a track adds 1.0 for the cold case the peak must cover.
"""

from collections.abc import Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import reference_track


def _h3_rows(width: int, height: int, frames: int, stills: int) -> int:
    """The packed video rows of one H3 run. 17n + 5 frames make 5n + 2 latent frames of
    (W / 32) x (H / 32) rows each. A still adds one latent frame of conditioning rows. A
    track fills the target audio rows, so it adds none."""
    latent_frames = (frames - 5) // 17 * 5 + 2
    return (latent_frames + stills) * -(-width // 32) * -(-height // 32)


FLASH_CUDA_RESIDENT_GIB = 43.1
FLASH_CUDA_SMALL_ROWS = _h3_rows(512, 288, 124, 0)
FLASH_CUDA_LARGE_ROWS = _h3_rows(1280, 704, 124, 0)
FLASH_CUDA_SMALL_PEAK_GIB = 50.5
FLASH_CUDA_LARGE_PEAK_GIB = 58.5
FLASH_CUDA_PICTURE_GIB = 3.5
FLASH_CUDA_AUDIO_GIB = 1.0
FLASH_CUDA_MAX_PICTURES = 9
FLASH_CUDA_MEASURED_PICTURES = 2
FLASH_CUDA_MAX_STILLS = 2
FLASH_CUDA_MAX_DIMENSION = 1280


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode != "generate":
        return None
    width = _positive_integer(payload.get("width", 512))
    height = _positive_integer(payload.get("height", 288))
    frames = _positive_integer(payload.get("num_frames", 124))
    if width is None or height is None or frames is None or frames < 5:
        return None
    if max(width, height) > FLASH_CUDA_MAX_DIMENSION:
        return None
    pictures = payload.get("pictures") or []
    references = payload.get("references") or []
    if not isinstance(pictures, list) or not isinstance(references, list):
        return None
    if len(pictures) > FLASH_CUDA_MAX_PICTURES or len(references) > FLASH_CUDA_MAX_STILLS:
        return None
    has_audio = reference_track(payload)
    # With a reference track the child runs the reference workflow, and a keyframe stands as a
    # picture. A drive track fills rows the clip has anyway, so it adds neither.
    effective = len(pictures) or (len(references) if has_audio else 0)
    stills = len(pictures) + len(references)
    rows = _h3_rows(width, height, frames, stills)
    if rows <= FLASH_CUDA_SMALL_ROWS:
        peak = FLASH_CUDA_SMALL_PEAK_GIB
    else:
        fraction = (rows - FLASH_CUDA_SMALL_ROWS) / (FLASH_CUDA_LARGE_ROWS - FLASH_CUDA_SMALL_ROWS)
        peak = FLASH_CUDA_SMALL_PEAK_GIB + (FLASH_CUDA_LARGE_PEAK_GIB - FLASH_CUDA_SMALL_PEAK_GIB) * fraction
    peak += effective * FLASH_CUDA_PICTURE_GIB
    if has_audio:
        peak += FLASH_CUDA_AUDIO_GIB
    figure = round(peak, 1)
    # No run measured more rows than the large clip or more than two pictures, so a figure
    # past either is a bound the line and the picture term infer.
    if rows > FLASH_CUDA_LARGE_ROWS or effective > FLASH_CUDA_MEASURED_PICTURES:
        return Bounded(figure)
    return figure
