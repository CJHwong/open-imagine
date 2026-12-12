"""Calibrated MiniMax H3 peaks; inference uses the built-in staged runtime."""

import json
from collections.abc import Mapping

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import VIDEO
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    CAPABILITIES,
    PICTURE_ROWS,
    PICTURE_SIZE,
    SCORE_SOURCE_SECONDS,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.references import REFERENCE_EDGE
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
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import (
    RequestMedia,
    request_media,
    track_default,
)

# Staged Q8 MiniMax H3. Two page runs of 175 frames were sampled once a second. From an idle
# 87%, macOS free memory fell to 33% at 1024 by 576 (34.6 GiB) and to 11% at 1280 by 704
# (48.6 GiB). The smaller run was sampled only in its last denoise steps, but the larger run
# held its low through every step. Keep 1 GiB above each drop, because memory_pressure
# reports whole percents. The text encoder alone used about 31.4 GiB, so a smaller clip
# keeps the smaller run's figure. The runs did not record their stills or track.
H3_SMALL_CLIP_PEAK_GIB = 35.6
H3_LARGE_CLIP_PEAK_GIB = 49.6
H3_MEASURED_FRAMES = 175
# One LoRA on H3: a run of 1024 by 576 and 175 frames through the model's gateway, sampled
# about once a second from start to end. The LoRA was rank 16 on mlp.fc1 and mlp.fc2, 86 MB, at
# strength 0.7. From an idle 88%, macOS free memory fell to 30% in the first denoise step and
# stayed at 31 to 33% after it. That is 37.1 GiB, so keep 38.1 GiB: 2.5 GiB over the run without
# a LoRA. The worker footprint rose only 0.7 GiB over that run, and at 512 by 288 the denoise peak
# rose 0.14 GiB. Much of the 2.5 GiB may be the first step, which the earlier sampling missed, but
# count all of it, and let it grow with the rows. Two LoRAs at once were not measured.
H3_LORA_GIB = 2.5
H3_MEASURED_SIDE = 1280

# Extend, video to audio and edit on Base: M5 Pro 64 GiB, Q8, seed 42, one run at a time, through
# the Studio API. The reading is the peak phys_footprint of the studio's process tree, sampled once
# a second. Each point keeps 1 GiB above its reading, as the figures above keep, rounded up to the
# next 0.1 GiB; where two runs share a point's rows, the higher reading sets it. An extend by 73
# runs a 90-frame window with the source's last frame as its first and the source's tail carried
# before it; video to audio runs a window of the source's own length; an edit carries its source
# with its sound on the target's short edge, and its pictures at 1024 x 576. Rows are
# `H3Cost.rows`. The runs of 2026-12-08 are marked a; the office calibration of 2026-12-10
# (mac-ref, group 1, tree 269f72e1) is marked c.
#
#   mode             canvas        source  pictures   rows   reading      point
#   extend by 73     512 x 288        73       -       5112  38.48 a       40.7
#   extend by 73     512 x 288        73       -       5112  39.61 c
#   extend by 73     512 x 288       145       -       5112  39.65 c
#   extend by 73     768 x 448        73       -      11448  39.82 a       40.9
#   extend by 73     1280 x 704       73       -      29400  40.44 a       41.6
#   extend by 73     1280 x 704       73       -      29400  40.40 c
#   extend by 73     1280 x 704      145       -      29400  40.59 c
#   extend by 73     704 x 1280       73       -      29400  40.40 c
#   video to audio   512 x 288        73       -       3556  40.12 a, c    41.2
#   video to audio   512 x 288       124       -       5886  40.57 c       41.6
#   video to audio   768 x 448        73       -       7972  41.48 a *     42.5
#   video to audio   1280 x 704       73       -      20484  43.52 a, 43.53 c   44.6
#   video to audio   1280 x 704      124       -      33854  46.20 c       47.2
#   edit, 73         512 x 288        73       0       7400  40.15 c       41.2
#   edit, 73         512 x 288        73       1       8296  45.34 c       46.4
#   edit, 73         512 x 288        73       9      15464  45.85 c       46.9
#
# * through the worker's own protocol, with two windows of 73 frames, not the studio's path. It
# stays a point: a line from 512 x 288 to 1280 x 704 alone reads 42.1 there, under it, because the
# peak grows slower than the rows.
# The first picture costs 5.2 GiB and the next eight 0.5 GiB together, far more than its rows, so
# an edit with pictures reads its own line: a line from the bare edit would price a small edit with
# one picture under that step. A bare edit has one point, so only edits at or under its rows have
# a figure, a bound under it.
#
# The 1280 x 704 runs of 2026-12-08 took 1,272.7 s for the extend and 894.2 s for video to audio.
EXTEND_LINE = PeakLine(
    (
        (target_cost(512, 288, 90, keyframes=1, history=True).rows, 40.7),
        (target_cost(768, 448, 90, keyframes=1, history=True).rows, 40.9),
        (target_cost(1280, 704, 90, keyframes=1, history=True).rows, 41.6),
    )
)
SCORE_LINE = PeakLine(
    (
        (target_cost(512, 288, 73, keyframes=1).rows, 41.2),
        (target_cost(512, 288, 124, keyframes=1).rows, 41.6),
        (target_cost(768, 448, 73, keyframes=1).rows, 42.5),
        (target_cost(1280, 704, 73, keyframes=1).rows, 44.6),
        (target_cost(1280, 704, 124, keyframes=1).rows, 47.2),
    )
)
EDIT_LINE: PeakLine | None = PeakLine(((7400, 41.2),))
EDIT_PICTURES_LINE: PeakLine | None = PeakLine(((8296, 46.4), (15464, 46.9)))
# A Generate with a reference clip or a sound. The gateway refuses both until the MLX lane lands
# them, so no run exists; gpu-requests-est.md names the rows that would set this line.
MEDIA_LINE: PeakLine | None = None
# The largest canvas H3 makes, which a source run of unknown size takes.
LARGEST = max(CAPABILITIES.shapes, key=lambda shape: shape.width * shape.height)


def _lora_count(raw: object) -> int | None:
    """The number of LoRA picks, or None for a value that this cannot read."""
    if raw in (None, "", [], ()):
        return 0
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    return len(raw) if isinstance(raw, list) else None


def estimate_peak_gib(payload: Mapping[str, object], capabilities: VideoCapabilities = CAPABILITIES) -> float | None:
    """The peak of `payload` on `capabilities`, the record the run serves: its mode and LoRAs decide
    what a track sent without a role does, as they decide it at run."""
    mode = payload.get("mode") or "generate"
    if mode in ("extend", "video_to_audio"):
        # The gateway refuses pictures, a track and LoRAs on these modes, so nothing adds to them.
        return _source_peak(payload, str(mode))
    loras = _lora_count(payload.get("loras"))
    media = request_media(payload, track_default(capabilities, payload))
    if loras is None or loras > 1 or media is None:
        return None
    if mode == "edit":
        return _edit_peak(payload, media, loras)
    if mode != "generate":
        return None
    width = _positive_integer(payload.get("width"))
    height = _positive_integer(payload.get("height"))
    frames = _positive_integer(payload.get("num_frames"))
    if width is None or height is None or frames is None:
        return None
    if media.clips or media.sounds or media.sound_track:
        return _media_peak(width, height, frames, media, loras)
    return _generate_peak(width, height, frames, media, loras)


def _generate_peak(width: int, height: int, frames: int, media: RequestMedia, loras: int) -> float | None:
    """A Generate from text, keyframes and pictures, on the two measured runs."""
    # The audio rows grow with the frame count and are not counted below, so a longer clip
    # is unmeasured at any size.
    if max(width, height) > H3_MEASURED_SIDE or frames > H3_MEASURED_FRAMES or (frames - 5) % 17:
        return None
    # A picture adds its rows twice: once from the VAE, and once as vision tokens in the text,
    # one token for each 32 x 32 block. One square picture at 1024 measured 1,024 video rows and
    # 1,072 text tokens. The gate reads no image, so it counts each picture at the most rows
    # that its shape can take.
    rows = h3_rows(width, height, frames, media.keyframes) + media.pictures * 2 * PICTURE_ROWS
    if rows > H3_LARGE_ROWS:
        return None
    # A straight line between the two runs stays above any need that grows linearly or
    # faster with the rows.
    fraction = max(0.0, rows - H3_SMALL_ROWS) / (H3_LARGE_ROWS - H3_SMALL_ROWS)
    peak = H3_SMALL_CLIP_PEAK_GIB + (H3_LARGE_CLIP_PEAK_GIB - H3_SMALL_CLIP_PEAK_GIB) * fraction
    # A smaller clip keeps the measured LoRA figure, as it keeps the run's own.
    return peak + loras * H3_LORA_GIB * max(1.0, rows / H3_SMALL_ROWS)


def generate_cost(width: int, height: int, frames: int, media: RequestMedia) -> H3Cost:
    """Every row of a Generate: the target, its keyframes, and each reference in order. A clip sits
    on the fixed reference edge and a picture on PICTURE_SIZE, as the gateway sends them."""
    cost = target_cost(width, height, frames, media.keyframes)
    for facts in (*media.references, *((media.sound_track,) if media.sound_track else ())):
        cost += reference_cost(facts, frames, REFERENCE_EDGE, PICTURE_SIZE)
    return cost


def _media_peak(width: int, height: int, frames: int, media: RequestMedia, loras: int) -> float | None:
    """A Generate with a clip or a sound: never the text figure, because a clip adds more rows than
    any text run held. No run measured one, so this names no figure until MEDIA_LINE is set."""
    if MEDIA_LINE is None or loras:
        return None
    return _on_line(MEDIA_LINE, generate_cost(width, height, frames, media))


def _edit_peak(payload: Mapping[str, object], media: RequestMedia, loras: int) -> float | None:
    """An edit: its source rides as a clip on the target's own short edge."""
    width = _positive_integer(payload.get("width"))
    height = _positive_integer(payload.get("height"))
    frames = _positive_integer(payload.get("num_frames"))
    line = EDIT_PICTURES_LINE if media.pictures else EDIT_LINE
    if line is None or loras or width is None or height is None or frames is None:
        return None
    source = _source_facts(payload)
    cost = generate_cost(width, height, frames, media) + reference_cost(
        source, frames, min(width, height), PICTURE_SIZE
    )
    return _on_line(line, cost)


def _source_facts(payload: Mapping[str, object]) -> ReferenceFacts:
    """The source clip as the request knows it. A plan sends its size and length; a run's request
    carries only the bytes, so the cost takes the most the clip can be, with its sound."""
    width = _positive_integer(payload.get("source_width"))
    height = _positive_integer(payload.get("source_height"))
    frames = _positive_integer(payload.get("source_frames"))
    sound = payload.get("source_has_audio") is not False
    known = width is not None and height is not None
    return ReferenceFacts(
        VIDEO,
        width if known else None,
        height if known else None,
        seconds=frames / FPS if frames is not None else None,
        sound=sound,
    )


def _source_peak(payload: Mapping[str, object], mode: str) -> float | None:
    """An extend or a video to audio, on the line through the runs above. The run's request names
    no size, because the studio reads it from the source clip; without it the cost takes the
    largest canvas H3 makes, a bound. A video to audio's window is the source's own length, so an
    unknown source takes the longest the mode accepts."""
    canvas, known = _source_canvas(payload)
    if mode == "extend":
        added = _positive_integer(payload.get("num_frames"))
        if added is None:
            return None
        window = source_window(added + 1, CAPABILITIES.min_frames, CAPABILITIES.max_frames)
        cost = target_cost(*canvas, window, 1, history=True)
        line = EXTEND_LINE
    else:
        frames = _positive_integer(payload.get("source_frames")) or round(SCORE_SOURCE_SECONDS * FPS)
        window = source_window(frames, CAPABILITIES.min_frames, CAPABILITIES.max_frames)
        cost = target_cost(*canvas, window, 1)
        line = SCORE_LINE
    figure = _on_line(line, cost)
    return Bounded(figure) if figure is not None and not known else figure


def _source_canvas(payload: Mapping[str, object]) -> tuple[tuple[int, int], bool]:
    """The canvas the engine reads the source on, and whether the source's size was known. The
    plan and the decoded facts carry the source's own size; the engine scales a large one down
    onto the grid first, so a 1920 x 1080 source runs on 1280 x 720. A source too small for the
    run keeps its own size: the run refuses it anyway."""
    width = _positive_integer(payload.get("source_width"))
    height = _positive_integer(payload.get("source_height"))
    if width is None or height is None:
        return (LARGEST.width, LARGEST.height), False
    try:
        return CAPABILITIES.source_canvas(width, height), True
    except InvalidJob:
        return (width, height), True


def _on_line(line: PeakLine, cost: H3Cost) -> float | None:
    """The line's figure for `cost`, marked a bound when a reference's shape or length was taken
    at its most."""
    figure = line.at(cost.rows)
    if figure is None:
        return None
    return figure if cost.exact else Bounded(figure)


def flash_estimate_peak_gib(payload: Mapping[str, object], capabilities: VideoCapabilities) -> float | None:
    """H3 Flash borrows Base's figure as a bound. Flash peaks lower, because it runs no guidance and
    drops three blocks: a spike on 2026-11-11 saw 26.9 GiB in the text encoder and 22.8 GiB in the
    denoise at 768 x 448 and 124 frames, and on 2026-12-01 nine runs with one picture at 768 x 448
    and 73 frames took 26.4 to 27.8 GiB of macOS free memory. No run sampled a large Flash clip."""
    figure = estimate_peak_gib(payload, capabilities)
    return None if figure is None else Bounded(figure)


H3_SMALL_ROWS = h3_rows(1024, 576, H3_MEASURED_FRAMES, 0)
H3_LARGE_ROWS = h3_rows(1280, 704, H3_MEASURED_FRAMES, 0)
