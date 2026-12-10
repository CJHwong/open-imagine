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

The Generate figure counts a picture as a still on the target's canvas, as the runs above were
fitted. The other modes and a Generate with a clip or a sound read their own lines over every row
of the run (`h3_layout.H3Cost`); until a run sets one, the line is None and the run is unmeasured.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.reference import REFERENCE, VIDEO
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    MAX_FRAMES,
    MIN_FRAMES,
    PICTURE_EDGE,
    REFERENCE_EDGE,
    SCORE_SOURCE_SECONDS,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import (
    FPS,
    H3Cost,
    ReferenceFacts,
    h3_rows,
    reference_cost,
    source_window,
    target_cost,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import RequestMedia, request_media

MAX_DIMENSION = 1280
# The largest canvas a source run of unknown size can take.
LARGEST = (1280, 704)


@dataclass(frozen=True)
class CudaFit:
    """One model's measured figures on the Spark. `small_rows` and `large_rows` are the text runs'
    rows; the lines are None until a run of that kind sets them."""

    small_peak: float
    large_peak: float
    picture_gib: float
    audio_gib: float
    measured_pictures: int
    max_pictures: int
    max_stills: int
    edit: PeakLine | None = None
    extend: PeakLine | None = None
    score: PeakLine | None = None
    media: PeakLine | None = None


MINIMAX_H3_CUDA_RESIDENT_GIB = 62.3
MINIMAX_H3_CUDA_SMALL_ROWS = h3_rows(512, 288, 124, 0)
MINIMAX_H3_CUDA_LARGE_ROWS = h3_rows(1280, 704, 124, 0)
MINIMAX_H3_CUDA_SMALL_PEAK_GIB = 71.8
MINIMAX_H3_CUDA_LARGE_PEAK_GIB = 74.0
MINIMAX_H3_CUDA_PICTURE_GIB = 3.5
MINIMAX_H3_CUDA_AUDIO_GIB = 1.0
MINIMAX_H3_CUDA_MAX_PICTURES = 9
MINIMAX_H3_CUDA_MEASURED_PICTURES = 2
MINIMAX_H3_CUDA_MAX_STILLS = 2
MINIMAX_H3_CUDA_MAX_DIMENSION = MAX_DIMENSION
# Edit, extend and video to audio on base H3: the Spark calibration of 2026-12-10
# (ledger-spark-ops.md) sets these. Until then each mode is unmeasured.
BASE_EDIT_LINE: PeakLine | None = None
BASE_EXTEND_LINE: PeakLine | None = None
BASE_SCORE_LINE: PeakLine | None = None
# A Generate with a reference clip or a sound: no run yet; gpu-requests-est.md names the rows.
BASE_MEDIA_LINE: PeakLine | None = None

BASE_FIT = CudaFit(
    MINIMAX_H3_CUDA_SMALL_PEAK_GIB,
    MINIMAX_H3_CUDA_LARGE_PEAK_GIB,
    MINIMAX_H3_CUDA_PICTURE_GIB,
    MINIMAX_H3_CUDA_AUDIO_GIB,
    MINIMAX_H3_CUDA_MEASURED_PICTURES,
    MINIMAX_H3_CUDA_MAX_PICTURES,
    MINIMAX_H3_CUDA_MAX_STILLS,
    edit=BASE_EDIT_LINE,
    extend=BASE_EXTEND_LINE,
    score=BASE_SCORE_LINE,
    media=BASE_MEDIA_LINE,
)


def estimate_peak_gib(payload: Mapping[str, object], reference_edge: int = REFERENCE_EDGE) -> float | None:
    return estimate_with(BASE_FIT, payload, reference_edge)


def estimate_with(fit: CudaFit, payload: Mapping[str, object], reference_edge: int) -> float | None:
    """The peak of `payload` on `fit`'s model, or None for a setup no run measured."""
    mode = str(payload.get("mode") or "generate")
    media = request_media(payload, REFERENCE)
    if media is None:
        return None
    if mode in ("extend", "video_to_audio"):
        return _source_peak(fit, payload, mode)
    width = _positive_integer(payload.get("width", 512))
    height = _positive_integer(payload.get("height", 288))
    frames = _positive_integer(payload.get("num_frames", 124))
    if width is None or height is None or frames is None or frames < 5:
        return None
    if max(width, height) > MAX_DIMENSION:
        return None
    if mode == "edit":
        return _edit_peak(fit, payload, width, height, frames, media, reference_edge)
    if mode != "generate":
        return None
    if media.clips or media.sounds:
        return _on_line(fit.media, generate_cost(width, height, frames, media, reference_edge))
    return _generate_peak(fit, width, height, frames, media)


def _generate_peak(fit: CudaFit, width: int, height: int, frames: int, media: RequestMedia) -> float | None:
    """A Generate from text, keyframes, pictures and a track, on the measured text line."""
    if media.pictures > fit.max_pictures or media.keyframes > fit.max_stills:
        return None
    has_audio = media.sound_track is not None
    # With a reference track the child runs the reference workflow, and a keyframe stands as a
    # picture. A drive track fills rows the clip has anyway, so it adds neither.
    effective = media.pictures or (media.keyframes if has_audio else 0)
    rows = h3_rows(width, height, frames, media.pictures + media.keyframes)
    if rows <= MINIMAX_H3_CUDA_SMALL_ROWS:
        peak = fit.small_peak
    else:
        fraction = (rows - MINIMAX_H3_CUDA_SMALL_ROWS) / (MINIMAX_H3_CUDA_LARGE_ROWS - MINIMAX_H3_CUDA_SMALL_ROWS)
        peak = fit.small_peak + (fit.large_peak - fit.small_peak) * fraction
    peak += effective * fit.picture_gib
    if has_audio:
        peak += fit.audio_gib
    figure = round(peak, 1)
    # No run measured more rows than the large clip or more than two pictures, so a figure
    # past either is a bound the line and the picture term infer.
    if rows > MINIMAX_H3_CUDA_LARGE_ROWS or effective > fit.measured_pictures:
        return Bounded(figure)
    return figure


def generate_cost(width: int, height: int, frames: int, media: RequestMedia, reference_edge: int) -> H3Cost:
    """Every row of a Generate on the child: the target, its keyframes, and each reference in
    order, a clip on `reference_edge` and a picture on PICTURE_EDGE."""
    cost = target_cost(width, height, frames, media.keyframes)
    for facts in (*media.references, *((media.sound_track,) if media.sound_track else ())):
        cost += reference_cost(facts, frames, reference_edge, PICTURE_EDGE)
    return cost


def _edit_peak(
    fit: CudaFit,
    payload: Mapping[str, object],
    width: int,
    height: int,
    frames: int,
    media: RequestMedia,
    reference_edge: int,
) -> float | None:
    """An edit: the source rides as a clip on `reference_edge`, never above the clip's own short
    edge, and the child always hands over its sound."""
    if fit.edit is None or payload.get("loras"):
        return None
    edge = min(reference_edge, width, height)
    source = _source_facts(payload)
    cost = generate_cost(width, height, frames, media, reference_edge) + reference_cost(
        source, frames, edge, PICTURE_EDGE
    )
    return _on_line(fit.edit, cost)


def _source_facts(payload: Mapping[str, object]) -> ReferenceFacts:
    """The source clip as the request knows it: its size and length from a plan, or the most it
    can be."""
    width = _positive_integer(payload.get("source_width"))
    height = _positive_integer(payload.get("source_height"))
    frames = _positive_integer(payload.get("source_frames"))
    known = width is not None and height is not None
    return ReferenceFacts(
        VIDEO,
        width if known else None,
        height if known else None,
        seconds=frames / FPS if frames is not None else None,
        sound=True,
    )


def _source_peak(fit: CudaFit, payload: Mapping[str, object], mode: str) -> float | None:
    """An extend or a video to audio. The run's request names no size, so without the plan's
    source size the cost takes the largest canvas, and the figure is a bound."""
    width = _positive_integer(payload.get("source_width"))
    height = _positive_integer(payload.get("source_height"))
    known = width is not None and height is not None
    canvas = (width, height) if width is not None and height is not None else LARGEST
    if mode == "extend":
        added = _positive_integer(payload.get("num_frames"))
        if added is None:
            return None
        window = source_window(added + 1, MIN_FRAMES, MAX_FRAMES)
        cost = target_cost(*canvas, window, 1, history=True)
        line = fit.extend
    else:
        frames = _positive_integer(payload.get("source_frames")) or round(SCORE_SOURCE_SECONDS * FPS)
        cost = target_cost(*canvas, source_window(frames, MIN_FRAMES, MAX_FRAMES), 1)
        line = fit.score
    figure = _on_line(line, cost)
    return Bounded(figure) if figure is not None and not known else figure


def _on_line(line: PeakLine | None, cost: H3Cost) -> float | None:
    if line is None:
        return None
    figure = line.at(cost.rows)
    if figure is None:
        return None
    return figure if cost.exact else Bounded(figure)
