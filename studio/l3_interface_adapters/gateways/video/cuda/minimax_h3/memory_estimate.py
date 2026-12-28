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
of the run (`h3_layout.H3Cost`): measured at a measured run's rows, Bounded between and under
them, None past them. Until a run sets a line, it is None and the run is unmeasured.
"""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import KEYFRAME, PICTURE, REFERENCE, VIDEO
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    MAX_FRAMES,
    MAX_STILLS,
    MIN_FRAMES,
    MOST_PIXELS,
    PICTURE_EDGE,
    REFERENCE_EDGE,
    SCORE_SOURCE_SECONDS,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import (
    CELL,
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


def _largest_source_canvas() -> tuple[int, int]:
    """The source canvas with the most cells that the child takes: each side on the grid and at
    most the longest side, and at most MOST_PIXELS (`source_canvas` in the child). It is 1152 x
    896, 1,008 cells, over 1280 x 800's 1,000 and 1280 x 704's 880."""
    step = CAPABILITIES.dimension_step
    sides = range(CAPABILITIES.min_dimension, CAPABILITIES.max_dimension + 1, step)
    fitting = ((wide, tall) for wide in sides for tall in sides if wide >= tall and wide * tall <= MOST_PIXELS)
    return max(fitting, key=lambda canvas: (canvas[0] // CELL) * (canvas[1] // CELL))


# The largest canvas a source run of unknown size can take, so a plan never reads under the run.
LARGEST = _largest_source_canvas()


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
# Calibration covered at most two keyframes. The third adds rows on the same canvas.
MEASURED_KEYFRAMES = 2
MINIMAX_H3_CUDA_MAX_DIMENSION = MAX_DIMENSION
# Extend and video to audio on base H3: the Spark calibration through the studio API on
# 2026-12-10, DGX Spark GB10, 121.7 GiB unified, NVFP4, seed 42, one job at a time. The reading is
# how far MemAvailable fell below the baseline the studio started from, so it holds the resident
# weights. Only the first run was cold; its 70.73 holds the load, which the warm transients never
# overlap, so each point takes the larger of 70.73 and its own reading, keeps 1.5 GiB above it as
# the Generate figures do, and rounds up to the next 0.1 GiB. Rows are `H3Cost.rows`: an extend
# runs a window of its new frames plus one, with its history; video to audio runs the source.
#
#   mode     canvas       source  new   rows    reading   point
#   extend   512 x 288       49   124    7442    70.73 *   72.3
#   extend   512 x 288      145   124    7442    65.88     72.3
#   extend   1280 x 704      49   124   42770    75.93     78.3
#   extend   1280 x 704     145   124   42770    76.74     78.3
#   extend   1280 x 704     145   328   96250   100.71    102.3
#   V2A      512 x 288      124     -    5886    68.20     72.3
#   V2A      512 x 288      345     -   15982    69.61     72.3
#   V2A      1280 x 704     124     -   33854    73.31 **  74.9
#
# * cold, the load inside the run. ** its last minute ran beside a disk walk on the same machine,
# which can only lower MemAvailable, so the reading may sit high: kept, as the safe side.
# An extend's source length adds no rows, and the two lengths read within 0.9 GiB of each other.
#
# The est rows of 2026-12-11 on main b660e3ef (ledger-spark-ops.md) add the edit and the long
# video to audio, by the same rule, warm, seed 0, against a baseline of 118.99 GiB. The sources
# are testsrc2 at 24 fps with an AAC sound; an edit's pictures are 1280 x 704. Its source rides
# as a clip, and its rows include the target, the pictures and the source.
#
#   mode     canvas       source  target / pictures      rows    reading   point
#   V2A      512 x 288      124     -                     5886    70.77 *   72.3
#   V2A      1280 x 704     345     -                    91790    90.43     92.0
#   V2A      1152 x 896     345     -                   104974    95.63     97.2
#   edit     1280 x 704     124   1280 x 704 x 124, 1    40508    75.66     77.2
#   edit     1280 x 704     124   1280 x 704 x 124, 9    47932    81.92     83.5
#
# * cold, the first run of that studio. The V2A of 1152 x 896 is the largest canvas the child
# reads a source on, for the longest source, so a video to audio of unknown size reads its point.
BASE_EDIT_LINE = PeakLine(((40508, 77.2), (47932, 83.5)))
BASE_EXTEND_LINE = PeakLine(((7442, 72.3), (42770, 78.3), (96250, 102.3)))
BASE_SCORE_LINE = PeakLine(((5886, 72.3), (15982, 72.3), (33854, 74.9), (91790, 92.0), (104974, 97.2)))
# A Generate with a reference clip or a sound on base H3: the Spark est rows of 2026-12-11
# (ledger-spark-ops.md), the studio API on h3c/cuda 1e03b4e7, NVFP4, seed 42, the full schedule,
# reference_edge 288, warm, one job at a time. The reading is how far MemAvailable fell below the
# idle baseline, 118.96 GiB. Each point takes the larger of the cold load's 70.73 (the extend
# calibration above) and its reading, keeps 1.5 GiB above it, and rounds up to the next 0.1 GiB.
# The C rows' clip is 1920 x 1080 at 24 fps with its sound; a picture is 1024 x 576; the sound is
# 5.0 s. Block B ran the same day on a measurement build of 1e03b4e7 that takes 3 clips and 3
# sounds: 3.0 s clips of 512 x 288, a 512 x 512 picture, sounds of 6.0 s (speech, drum) and 5.0 s.
#
#   row  target            references                          rows    reading   point
#   B1   512 x 288 x 73    1 clip 3.0 s                         6292    65.97     72.3
#   C4   512 x 288 x 124   1 picture, 1 sound 5.0 s             7038    63.40     72.3
#   B4   512 x 288 x 124   1 picture, 2 sounds 6.0 s            7082    63.28 *   72.3
#   B5   512 x 288 x 124   1 picture, 3 sounds 6, 6, 5 s        7482    63.33     72.3
#   C1   512 x 288 x 124   1 clip 3.0 s with sound              8862    66.81     72.3
#   B2   512 x 288 x 73    2 clips 3.0 s                        9172    66.05     72.3
#   B6   512 x 288 x 124   1 clip with sound, 2 sounds, 1 pic  10188    66.27     72.3
#   B3   512 x 288 x 73    3 clips 3.0 s                       12052    67.31     72.3
#   L1   512 x 288 x 345   1 clip 1320 x 400, 14.375 s, silent 33856    70.93     72.5
#   C2   1280 x 704 x 124  1 clip 5.17 s with sound            39580    75.21     76.8
#   C5   1280 x 704 x 124  C2's clip and 9 pictures            47644    82.60     84.1
#   C3   1280 x 704 x 345  1 clip 14.40 s with sound          108908   105.90    107.4
#
# * the larger of the two sound orders; the other read 63.27. L1 ran on h3c/cuda 1e03b4e7 itself,
# with no row budget, its clip on the 288 edge.
# C3 ran on h3c/cuda 1e03b4e7, its clip of the C rows at 14.40 s, its sound included. Past
# 108908 rows no run measured anything, so a larger Generate with media names no figure.
BASE_MEDIA_LINE = PeakLine(
    (
        (6292, 72.3),
        (7038, 72.3),
        (7082, 72.3),
        (7482, 72.3),
        (8862, 72.3),
        (9172, 72.3),
        (10188, 72.3),
        (12052, 72.3),
        (33856, 72.5),
        (39580, 76.8),
        (47644, 84.1),
        (108908, 107.4),
    )
)

BASE_FIT = CudaFit(
    MINIMAX_H3_CUDA_SMALL_PEAK_GIB,
    MINIMAX_H3_CUDA_LARGE_PEAK_GIB,
    MINIMAX_H3_CUDA_PICTURE_GIB,
    MINIMAX_H3_CUDA_AUDIO_GIB,
    MINIMAX_H3_CUDA_MEASURED_PICTURES,
    MINIMAX_H3_CUDA_MAX_PICTURES,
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
    return _generate_figure(fit, width, height, frames, media, reference_edge)


def _generate_figure(
    fit: CudaFit, width: int, height: int, frames: int, media: RequestMedia, reference_edge: int
) -> float | None:
    """A Generate: on the media line with a clip or a sound, on the text line otherwise."""
    if media.pictures > fit.max_pictures or media.keyframes > MAX_STILLS:
        return None
    if not (media.clips or media.sounds):
        return _generate_peak(fit, width, height, frames, media)
    figure = _on_line(fit.media, generate_cost(width, height, frames, media, reference_edge))
    if figure is not None and media.keyframes > MEASURED_KEYFRAMES:
        # The Flash media line dips between 8,862 and 9,172 rows. A third keyframe
        # must not reduce the headroom required for the first two.
        pair = replace(media, keyframes=MEASURED_KEYFRAMES)
        pair_cost = generate_cost(width, height, frames, pair, reference_edge)
        figure = _at_least(Bounded(figure), _on_line(fit.media, pair_cost))
    # The text line's picture term is a cold-case allowance, so a small run with pictures can
    # read above the measured media line. Admission never reads less for a request that holds
    # more, so the figure is at least that of the same request without its clips and sounds and
    # its track: its pictures and keyframes alone. The one exception: an inferred text figure,
    # such as nine pictures past the large text run, never overrides a measured media row.
    pictures = tuple(facts for facts in media.references if facts.kind == PICTURE)
    stills = replace(media, references=pictures, sound_track=None)
    return _at_least(figure, _generate_peak(fit, width, height, frames, stills))


def _at_least(figure: float | None, floor: float | None) -> float | None:
    """`figure`, or `floor` when the figure reads under it, except that an inferred (Bounded)
    floor never overrides a measured figure. A floor that wins stays Bounded when either side was:
    it is a measurement only when both were. None stays None."""
    if figure is None or floor is None or figure >= floor:
        return figure
    if isinstance(floor, Bounded) and not isinstance(figure, Bounded):
        return figure
    return Bounded(floor) if isinstance(figure, Bounded) else floor


def _generate_peak(fit: CudaFit, width: int, height: int, frames: int, media: RequestMedia) -> float:
    """A Generate from text, keyframes, pictures and a track, on the measured text line."""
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
    if rows > MINIMAX_H3_CUDA_LARGE_ROWS or effective > fit.measured_pictures or media.keyframes > MEASURED_KEYFRAMES:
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
    # The edit line was measured at 1280 x 704, where nine pictures cost 6.3 GiB over one. A small
    # edit with many pictures reads the line's first point, under what those pictures cost a
    # Generate, so an edit reads at least the Generate of the same request without its source,
    # by the rule a Generate with media keeps.
    return _at_least(_on_line(fit.edit, cost), _generate_figure(fit, width, height, frames, media, reference_edge))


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
    canvas, known = _source_canvas(payload)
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


def _source_canvas(payload: Mapping[str, object]) -> tuple[tuple[int, int], bool]:
    """The canvas the child reads the source on, and whether the source's size was known. The
    plan and the decoded facts carry the source's own size; the child scales a large one down onto
    the grid first, so a 1920 x 1080 source runs on 1280 x 720. The declared rule never reads a
    canvas smaller than the child's. A source too small for the run keeps its own size: the run
    refuses it anyway."""
    width = _positive_integer(payload.get("source_width"))
    height = _positive_integer(payload.get("source_height"))
    if width is None or height is None:
        return LARGEST, False
    try:
        return CAPABILITIES.source_canvas(width, height), True
    except InvalidJob:
        return (width, height), True


def _on_line(line: PeakLine | None, cost: H3Cost) -> float | None:
    if line is None:
        return None
    figure = line.at(cost.rows)
    if figure is None:
        return None
    return figure if cost.exact else Bounded(figure)


# A Remake swaps both NVFP4 transformers for FL2VA in bf16, and frees the encoder once it has
# encoded. Measured on the same DGX Spark through the studio on 2026-12-09: a cold 832 by 480,
# 226-frame Remake with two painted frames held 92.1 GiB while it encoded, 109.9 GiB through its
# six forwards and its decode, and idled 87.2 GiB below the baseline afterwards. The peak is the
# forwards' 109.9, about 1.5 GiB above what was read as the other figures are.
#
# R14, the same Spark on 2026-12-11: a cold 1280 by 704, 124-frame Remake with one painted frame
# fell 115.57 GiB below its 118.95 GiB baseline at the end of its forwards and completed, with
# 3.38 GiB free at its lowest. Its point is 115.57 plus 1.5, rounded up: 117.1. That is past
# what an idle Spark admits with its 8 GiB reserve, 110.95, so a cold Remake of that size is
# refused; the run took 4.6 GiB of the reserve. Between the two runs the figure is a bound on
# the line through them, and past R14 the line goes on, a bound as well. Rows are every row the
# child packs (`remake_cost`). Both runs remade the same 832 by 480, 226-frame source: R12 with
# painted frames at 12 and 184, R14 with one at 12, each painted frame 832 by 480.
MINIMAX_H3_CUDA_REMAKE_RESIDENT_GIB = 87.2
R12_REMAKE_ROWS = 59254
R14_REMAKE_ROWS = 71474
MINIMAX_H3_CUDA_REMAKE_POINTS = ((R12_REMAKE_ROWS, 111.4), (R14_REMAKE_ROWS, 117.1))


def picked_lora_ids(raw: object) -> set[str] | None:
    """The ids of the request's LoRA picks, or None for a value this cannot read."""
    if raw in (None, "", [], ()):
        return set()
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, list) or not all(isinstance(pick, Mapping) for pick in raw):
        return None
    return {str(pick.get("id")) for pick in raw}


def remake_peak_gib(payload: Mapping[str, object]) -> float | None:
    width = _positive_integer(payload.get("width", 832))
    height = _positive_integer(payload.get("height", 480))
    frames = _positive_integer(payload.get("num_frames", 124))
    if width is None or height is None or frames is None or frames < 5:
        return None
    if max(width, height) > MINIMAX_H3_CUDA_MAX_DIMENSION:
        return None
    cost = remake_cost(payload, width, height, frames)
    if cost is None:
        return None
    figure = _on_remake_line(cost.rows)
    return figure if cost.exact or isinstance(figure, Bounded) else Bounded(figure)


def _on_remake_line(rows: int) -> float:
    """The figure at `rows`: a run's own at its rows, and a bound under, between and past them."""
    (small_rows, small_peak), (large_rows, large_peak) = MINIMAX_H3_CUDA_REMAKE_POINTS
    if rows == small_rows:
        return small_peak
    if rows == large_rows:
        return large_peak
    if rows < small_rows:
        return Bounded(small_peak)
    slope = (large_peak - small_peak) / (large_rows - small_rows)
    # Rounded up, so a bound never reads under the line it stands on.
    return Bounded(math.ceil(round((small_peak + slope * (rows - small_rows)) * 10, 6)) / 10)


def remake_cost(payload: Mapping[str, object], width: int, height: int, frames: int) -> H3Cost | None:
    """Every row of a Remake on the child, as `remake_payload` lays it out: the target with a
    keyframe for each painted frame, the source without its sound on the target's short edge and
    area, and each painted frame again as a picture on that edge. A size or a length the payload
    does not name takes the most it can be, and the cost is then a bound. None for references
    this cannot read."""
    if request_media(payload, REFERENCE) is None:
        return None
    references = payload.get("references") or []
    assert isinstance(references, list)  # request_media read it
    painted = [entry for entry in references if entry.get("kind") in (None, KEYFRAME)]
    edge = min(width, height)
    cost = target_cost(width, height, frames, len(painted))
    cost += reference_cost(_remake_source(payload), frames, edge, edge, clip_area=width * height)
    for entry in painted:
        size = (_positive_integer(entry.get("width")), _positive_integer(entry.get("height")))
        known = None not in size
        cost += reference_cost(ReferenceFacts(PICTURE, *(size if known else (None, None))), frames, edge, edge)
    return cost


def _remake_source(payload: Mapping[str, object]) -> ReferenceFacts:
    """The source as `_source_facts` reads it, without the sound Remake holds as its drive."""
    return replace(_source_facts(payload), sound=False)


def estimator_with_remake(remake_ids: frozenset[str], reference_edge: int = REFERENCE_EDGE):
    """The base figure on `reference_edge`, and the Remake figure for an edit that picks a LoRA on
    bf16 FL2VA."""

    def estimate(payload: Mapping[str, object]) -> float | None:
        if not remake_ids or payload.get("mode") != "edit":
            return estimate_peak_gib(payload, reference_edge)
        picked = picked_lora_ids(payload.get("loras"))
        if picked is None:
            return None
        return remake_peak_gib(payload) if picked & remake_ids else estimate_peak_gib(payload, reference_edge)

    return estimate


def remake_ceiling(remake_ids: frozenset[str]):
    """The fewest-rows Remake figure for an edit that picks a LoRA on bf16 FL2VA, and None for every
    other run. Admission refuses a Remake whose figure and the reserve pass the machine, with the
    check on or off. R14 (1280 x 704 x 124) completed with 3.38 GiB free, inside the 8 GiB reserve;
    main runs that size on NVFP4 FL2VA, unchecked."""

    def ceiling(payload: Mapping[str, object]) -> float | None:
        if payload.get("mode") != "edit":
            return None
        picked = picked_lora_ids(payload.get("loras"))
        return remake_floor_gib(payload) if picked and picked & remake_ids else None

    return ceiling


# The child refuses a source of fewer than two frames.
SHORTEST_SOURCE_FRAMES = 2


def remake_floor_gib(payload: Mapping[str, object]) -> float | None:
    """The Remake figure with each size and length the payload does not name at its fewest rows: a
    square source on the short edge, two frames long, and square painted frames. A request names
    neither before its run, so the ceiling refuses it then only when no source and no painted
    frame could fit. At Run the decoded sizes are named, and the ceiling reads the full figure."""
    width = _positive_integer(payload.get("width", 832))
    height = _positive_integer(payload.get("height", 480))
    if width is None or height is None:
        return None
    edge = min(width, height)
    filled = dict(payload)
    if (
        _positive_integer(payload.get("source_width")) is None
        or _positive_integer(payload.get("source_height")) is None
    ):
        filled.update(source_width=edge, source_height=edge)
    if _positive_integer(payload.get("source_frames")) is None:
        filled["source_frames"] = SHORTEST_SOURCE_FRAMES
    references = payload.get("references")
    if isinstance(references, list):
        filled["references"] = [_sized_keyframe(entry, edge) for entry in references]
    return remake_peak_gib(filled)


def _sized_keyframe(entry: object, edge: int) -> object:
    """A keyframe without a size as a square on `edge`; any other entry as it is."""
    if not isinstance(entry, Mapping) or entry.get("kind") not in (None, KEYFRAME):
        return entry
    if _positive_integer(entry.get("width")) is not None and _positive_integer(entry.get("height")) is not None:
        return entry
    return {**entry, "width": edge, "height": edge}
