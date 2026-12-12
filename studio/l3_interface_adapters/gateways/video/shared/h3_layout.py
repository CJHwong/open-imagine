"""The H3 sequence layout that both runtimes pack, counted without an engine.

MiniMax H3's video VAE turns 17n + 5 frames into 5n + 2 latent frames, and its transformer reads
each latent frame as (W / 32) x (H / 32) rows. A still, a keyframe or a first frame, adds one latent
frame of conditioning rows. The MLX and CUDA memory estimates read their peaks off these rows, so
one copy of the arithmetic serves both. The frame grid and the reference row counter live in
`studio.l1_entities.reference_rows`, so the controller counts with the same arithmetic.

`H3Cost` counts the rows of one run by what puts them in the sequence: the target's picture and
sound, the keyframes, and each reference. The arithmetic follows the MLX packer
(`mlx/minimax_h3/references.py` `build_layout`) and the CUDA child's carried layout, which both
follow the released packing; the tests compare the counts with that code.
"""

import math
from dataclasses import dataclass, fields
from functools import cache

from studio.l1_entities.reference import AUDIO, PICTURE, VIDEO
from studio.l1_entities.reference_rows import (
    CELL,
    FRAMES_PER_CHUNK,
    LATENTS_PER_CHUNK,
    MOST_RATIO,
    ReferenceRows,
    clip_cells,
    h3_latent_frames,
    picture_cells,
    trimmed_frames,
    widest_clip_cells,
)

# The reference row counter lives in l1, where the controller can reach it; it is named here too,
# beside the layout, for the gateways and the estimates.
__all__ = [
    "CELL",
    "FRAMES_PER_CHUNK",
    "LATENTS_PER_CHUNK",
    "H3Cost",
    "ReferenceFacts",
    "ReferenceRows",
    "clip_cells",
    "h3_latent_frames",
    "h3_rows",
    "picture_cells",
    "reference_cost",
    "source_window",
    "target_cost",
    "trimmed_frames",
    "widest_clip_cells",
]

FPS = 24
# The audio VAE hops 800 samples at 32 kHz: 40 latents a second, and the packer carries stereo as
# two channel-major blocks of rows. minimax-h3-mlx 2fc633c, `minimax_h3_mlx/packing.py:57-59`.
AUDIO_RATE = 32000
AUDIO_HOP = 800
AUDIO_LATENTS_PER_SECOND = AUDIO_RATE // AUDIO_HOP
AUDIO_CHANNELS = 2
# The conditioner reads every 12th frame of a clip, 2 a second, and merges them in pairs; each
# merged pair is one vision token per 32-pixel cell of the clip's canvas.
VISION_FRAME_STEP = 12
VISION_PAIR = 2
# An extend carries the 17 frames before the source's last one as one whole VAE clip, 5 latents,
# and the sound of 18 frames as whole 1/40 s latents: floor(18 / 24 x 40) = 30.
HISTORY_FRAMES = 17
HISTORY_LATENTS = 5
HISTORY_AUDIO_LATENTS = (HISTORY_FRAMES + 1) * AUDIO_LATENTS_PER_SECOND // FPS


def h3_rows(width: int, height: int, frames: int, stills: int = 0) -> int:
    """The packed video rows of one H3 run. A side off the 32-pixel grid counts its partial cell:
    a memory estimate can read a request before the controller refuses its size, and a rounded-up
    count keeps that estimate high rather than low. A track fills the target audio rows, so it adds
    none."""
    return (h3_latent_frames(frames) + stills) * _cells(width, height)


def _cells(width: int, height: int) -> int:
    return -(-width // CELL) * -(-height // CELL)


def source_window(frames: int, shortest: int, longest: int) -> int:
    """The window a source run makes: the shortest clip H3 makes that holds `frames`, and no longer
    than its longest. A longer run takes more windows of that length, one after another, so its
    peak is one window's."""
    steps = -(-max(0, frames - shortest) // FRAMES_PER_CHUNK)
    return min(longest, shortest + steps * FRAMES_PER_CHUNK)


def audio_latents(samples: int) -> int:
    """The latents the audio VAE makes of `samples`: it pads to a whole hop."""
    return math.ceil(samples / AUDIO_HOP)


def target_audio_rows(frames: int) -> int:
    """The rows of the sound H3 makes beside `frames`, on the 40 Hz latent grid. A drive track
    fills these same rows, so it adds none."""
    return round(frames / FPS * AUDIO_LATENTS_PER_SECOND) * AUDIO_CHANNELS


@cache
def widest_picture_cells(edge: int) -> int:
    """The most cells a picture takes at `edge`, over every ratio H3 takes. Whole-pixel steps of the
    long side cover every rounding."""
    return max(picture_cells(long, edge, edge) for long in range(edge, MOST_RATIO * edge + 1))


@dataclass(frozen=True)
class ReferenceFacts:
    """What the cost of one reference rests on. `width`, `height` and `seconds` are None when the
    request does not say them; the cost then takes the most the run can make of it: the widest
    ratio, and as long as the clip being made, since both runtimes cut a reference to that length.
    `sound` is whether a clip's sound rides with it."""

    kind: str
    width: int | None = None
    height: int | None = None
    seconds: float | None = None
    sound: bool = False


@dataclass(frozen=True)
class H3Cost:
    """The packed rows of one run by where they come from. `picture_vision` and `clip_vision` count
    the tokens a picture or a clip adds to the text. `exact` is False when a reference's shape or
    length was taken at its most, so the rows are a bound rather than a count."""

    target_video: int = 0
    target_audio: int = 0
    keyframes: int = 0
    pictures: int = 0
    picture_vision: int = 0
    clips: int = 0
    clip_vision: int = 0
    reference_audio: int = 0
    history: int = 0
    exact: bool = True

    @property
    def rows(self) -> int:
        return sum(getattr(self, field.name) for field in fields(self) if field.name != "exact")

    @property
    def media_rows(self) -> int:
        """The rows a clip or a sound adds, which no text or picture run measured."""
        return self.clips + self.clip_vision + self.reference_audio

    def __add__(self, other: "H3Cost") -> "H3Cost":
        counts = {field.name: getattr(self, field.name) + getattr(other, field.name) for field in fields(self)}
        return H3Cost(**{**counts, "exact": self.exact and other.exact})


def target_cost(width: int, height: int, frames: int, keyframes: int = 0, history: bool = False) -> H3Cost:
    """The rows of the clip H3 makes: its picture, its sound, its keyframes, and for an extend
    the source's carried tail."""
    cells = _cells(width, height)
    carried = HISTORY_LATENTS * cells + HISTORY_AUDIO_LATENTS * AUDIO_CHANNELS if history else 0
    return H3Cost(
        target_video=h3_latent_frames(frames) * cells,
        target_audio=target_audio_rows(frames),
        keyframes=keyframes * cells,
        history=carried,
    )


def reference_cost(
    facts: ReferenceFacts, frames: int, edge: int, picture_edge: int, clip_area: int | None = None
) -> H3Cost:
    """The rows one reference adds to a run that makes `frames`. A clip sits on `edge`, within
    `clip_area` pixels when the run names them, and a picture on `picture_edge`."""
    if facts.kind == PICTURE:
        return _picture_cost(facts, picture_edge)
    if facts.kind == VIDEO:
        return _clip_cost(facts, frames, edge, clip_area)
    if facts.kind == AUDIO:
        return H3Cost(reference_audio=_sound_rows(facts.seconds, frames), exact=facts.seconds is not None)
    raise ValueError(f"H3 counts no reference of kind {facts.kind!r}.")


def _known_shape(facts: ReferenceFacts) -> bool:
    return facts.width is not None and facts.height is not None


def _picture_cost(facts: ReferenceFacts, edge: int) -> H3Cost:
    if facts.width is None or facts.height is None:
        cells = widest_picture_cells(edge)
    else:
        cells = picture_cells(facts.width, facts.height, edge)
    # The VAE rows and the vision tokens: one of each per 32-pixel cell.
    return H3Cost(pictures=cells, picture_vision=cells, exact=_known_shape(facts))


def _clip_cost(facts: ReferenceFacts, frames: int, edge: int, area: int | None) -> H3Cost:
    if facts.width is None or facts.height is None:
        cells = widest_clip_cells(edge, area)
    else:
        cells = clip_cells(facts.width, facts.height, edge, area)
    own = frames if facts.seconds is None else int(facts.seconds * FPS)
    kept = trimmed_frames(min(own, frames))
    blocks = math.ceil(math.ceil(kept / VISION_FRAME_STEP) / VISION_PAIR)
    sound = _sound_rows(facts.seconds, frames) if facts.sound else 0
    return H3Cost(
        clips=h3_latent_frames(kept) * cells,
        clip_vision=blocks * cells,
        reference_audio=sound,
        exact=_known_shape(facts) and facts.seconds is not None,
    )


def _sound_rows(seconds: float | None, frames: int) -> int:
    """A sound cut to the clip being made, as both runtimes cut it."""
    limit = int(frames / FPS * AUDIO_RATE)
    samples = limit if seconds is None else min(int(seconds * AUDIO_RATE), limit)
    return audio_latents(samples) * AUDIO_CHANNELS
