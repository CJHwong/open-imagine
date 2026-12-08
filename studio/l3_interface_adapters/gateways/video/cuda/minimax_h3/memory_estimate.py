"""Calibrated memory estimate for base MiniMax H3 on CUDA. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, Fast mode over 20 steps, through the studio
API, one job at a time, on 2026-11-28. A cold 512 by 288, 124-frame run moved MemAvailable by
70.34 GiB, which includes the load; the studio then idled 62.28 GiB below the baseline. Warm
runs moved it by 2.77 GiB at 345 frames, 4.31 at 1024 by 576, 9.81 at 1280 by 704 and 124
frames, 7.59 with two pictures, and 3.13 with one picture and a 5 s track. The declared idle
footprint is 62.3 GiB. The peaks are 71.8 and 74.0 GiB: the cold measurement of 70.34 and the
largest warm one of 72.48, each about 1.5 GiB above what was read. The load spike and a warm
transient do not overlap, so they are taken apart. The line between the two sizes is straight in
H3 rows, the latent tokens the transformer sees, and the top segment continues past the largest
measured clip. Each picture adds 3.5 GiB, round up from the 3.3 that the two-picture run shows
above a text run of its size, and a track adds 1.0.
"""

from collections.abc import Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer


def _h3_rows(width: int, height: int, frames: int, stills: int) -> int:
    """The packed video rows of one H3 run. 17n + 5 frames make 5n + 2 latent frames of
    (W / 32) x (H / 32) rows each. A still adds one latent frame of conditioning rows. A
    track fills the target audio rows, so it adds none."""
    latent_frames = (frames - 5) // 17 * 5 + 2
    return (latent_frames + stills) * -(-width // 32) * -(-height // 32)


MINIMAX_H3_CUDA_RESIDENT_GIB = 62.3
MINIMAX_H3_CUDA_SMALL_ROWS = _h3_rows(512, 288, 124, 0)
MINIMAX_H3_CUDA_LARGE_ROWS = _h3_rows(1280, 704, 124, 0)
MINIMAX_H3_CUDA_SMALL_PEAK_GIB = 71.8
MINIMAX_H3_CUDA_LARGE_PEAK_GIB = 74.0
MINIMAX_H3_CUDA_PICTURE_GIB = 3.5
MINIMAX_H3_CUDA_AUDIO_GIB = 1.0
MINIMAX_H3_CUDA_MAX_PICTURES = 9
MINIMAX_H3_CUDA_MEASURED_PICTURES = 2
MINIMAX_H3_CUDA_MAX_STILLS = 2
MINIMAX_H3_CUDA_MAX_DIMENSION = 1280


def reference_track(payload: Mapping[str, object]) -> bool:
    """Whether the request carries a track the model reads as a reference. A drive track takes
    the target audio rows and holds them, so it costs nothing a text clip does not."""
    track = payload.get("audio")
    if isinstance(track, Mapping) and track.get("role") == "drive":
        return False
    if payload.get("has_audio") is True:
        return payload.get("audio_role") != "drive"
    return bool(track)


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode != "generate":
        return None
    width = _positive_integer(payload.get("width", 512))
    height = _positive_integer(payload.get("height", 288))
    frames = _positive_integer(payload.get("num_frames", 124))
    if width is None or height is None or frames is None or frames < 5:
        return None
    if max(width, height) > MINIMAX_H3_CUDA_MAX_DIMENSION:
        return None
    pictures = payload.get("pictures") or []
    references = payload.get("references") or []
    if not isinstance(pictures, list) or not isinstance(references, list):
        return None
    if len(pictures) > MINIMAX_H3_CUDA_MAX_PICTURES or len(references) > MINIMAX_H3_CUDA_MAX_STILLS:
        return None
    has_audio = reference_track(payload)
    # With a reference track the child runs the reference workflow, and a keyframe stands as a
    # picture. A drive track fills rows the clip has anyway, so it adds neither.
    effective = len(pictures) or (len(references) if has_audio else 0)
    stills = len(pictures) + len(references)
    rows = _h3_rows(width, height, frames, stills)
    if rows <= MINIMAX_H3_CUDA_SMALL_ROWS:
        peak = MINIMAX_H3_CUDA_SMALL_PEAK_GIB
    else:
        fraction = (rows - MINIMAX_H3_CUDA_SMALL_ROWS) / (MINIMAX_H3_CUDA_LARGE_ROWS - MINIMAX_H3_CUDA_SMALL_ROWS)
        peak = (
            MINIMAX_H3_CUDA_SMALL_PEAK_GIB
            + (MINIMAX_H3_CUDA_LARGE_PEAK_GIB - MINIMAX_H3_CUDA_SMALL_PEAK_GIB) * fraction
        )
    peak += effective * MINIMAX_H3_CUDA_PICTURE_GIB
    if has_audio:
        peak += MINIMAX_H3_CUDA_AUDIO_GIB
    figure = round(peak, 1)
    # No run measured more rows than the large clip or more than two pictures, so a figure
    # past either is a bound the line and the picture term infer.
    if rows > MINIMAX_H3_CUDA_LARGE_ROWS or effective > MINIMAX_H3_CUDA_MEASURED_PICTURES:
        return Bounded(figure)
    return figure
