"""The packed rows the listed references of an H3 run take, counted without an engine.

MiniMax H3 packs each reference as rows before the rows it generates. Its video VAE turns 17n + 5
frames into 5n + 2 latent frames, and its transformer reads each latent frame as one row per 32 x 32
cell. The controller counts these rows against a mode's `max_reference_rows`, and the H3 gateways
and estimates read the same arithmetic through `h3_layout`, so one copy serves every layer.

The rules follow the runtimes:

1. A clip is cut to the target's length and then to the longest 17n + 5 frames within it, and read
   on its own ratio at `clip_edge` on its short side, within `clip_edge` x 1.75 `clip_edge` pixels.
   This is `references.clip_canvas` and `trim_frames` on MLX, and diffusers' canvas rule on CUDA.
2. A picture keeps its own shape, `picture_edge` on its short side, each side rounded to 32 pixels,
   as diffusers' `MiniMaxH3Ref2VAReferenceEncoderStep` sizes it. It is one latent frame.
3. A sound is cut to the target's length and takes `sound_rows_per_second` rows a second: the
   audio VAE makes 40 latents a second, one row per channel, two channels.
"""

import math
from dataclasses import dataclass
from functools import cache

from studio.l1_entities.errors import InvalidJob

FRAMES_PER_CHUNK = 17
LATENTS_PER_CHUNK = 5
CELL = 32
# diffusers' canvas_max_pixels over its canvas_short_edge squared: 768 x 1344 over 768 x 768.
CLIP_AREA = 1.75
# The widest picture or clip H3 takes, either way.
MOST_RATIO = 4
SOUND_ROWS_PER_SECOND = 80
# The audio VAE rounds each channel up to a whole latent, so rows come in steps of the channels.
SOUND_CHANNELS = 2


@dataclass(frozen=True)
class ReferenceRows:
    """The rows a run's references may take together: its clips, its pictures, its sounds and a
    track in the reference role, each counted as the runtime packs it. A reference track is a
    sound the model reads, whichever field it came in.

    It is not the whole conditioning. The source clip of an edit, the keyframes and a drive
    track keep their own limits, and the memory estimate charges them, so this budget leaves them
    out: a drive track fills the target's own audio rows rather than adding rows. `clip_edge` is the short edge a reference clip is read at, `picture_edge` a picture's."""

    rows: int
    clip_edge: int
    picture_edge: int
    sound_rows_per_second: int = SOUND_ROWS_PER_SECOND

    def check(self, total: int) -> None:
        if total > self.rows:
            raise InvalidJob(
                f"These references take {total} rows, and this model takes at most {self.rows}. "
                "Remove a reference, or use a shorter or smaller one."
            )

    def clip(self, frames: int, target_frames: int, size: tuple[int, int] | None = None) -> int:
        """A clip's rows: its `frames` cut to the target's, on its canvas, or on the largest
        canvas any ratio rounds to when the size is not known."""
        cells = clip_cells(*size, self.clip_edge) if size else widest_clip_cells(self.clip_edge)
        return h3_latent_frames(trimmed_frames(min(frames, target_frames))) * cells

    def picture(self, size: tuple[int, int] | None = None) -> int:
        """A picture's rows, or the rows of a 4:1 picture when the size is not known."""
        width, height = size or (MOST_RATIO * self.picture_edge, self.picture_edge)
        return picture_cells(width, height, self.picture_edge)

    def sound(self, seconds: float, target_seconds: float) -> int:
        """A sound's rows, cut to the target's length, each channel rounded up to a whole latent."""
        per_channel = self.sound_rows_per_second / SOUND_CHANNELS
        return math.ceil(min(seconds, target_seconds) * per_channel) * SOUND_CHANNELS


@dataclass(frozen=True)
class ReferenceRowCount:
    """The rows a plan's listed references take, and the cap it counts them against. The plan
    reads both from the budget it checks, so a caller sees the rows without a new estimate."""

    used: int
    limit: int


def h3_latent_frames(frames: int) -> int:
    """The latent frames of a clip of `frames` on the 17n + 5 grid: 5n + 2."""
    return (frames - 5) // FRAMES_PER_CHUNK * LATENTS_PER_CHUNK + 2


def trimmed_frames(frames: int) -> int:
    """The longest 17n + 5 frames within `frames`, and never fewer than 22: a shorter clip is
    refused by the runtime, so it counts as the shortest one it takes."""
    chunks = max(1, (frames - LATENTS_PER_CHUNK) // FRAMES_PER_CHUNK)
    return chunks * FRAMES_PER_CHUNK + LATENTS_PER_CHUNK


def clip_cells(width: int, height: int, edge: int, area: int | None = None) -> int:
    """The 32-pixel cells of one frame of a clip read on its own ratio at `edge`, within `area`
    pixels: diffusers' cap for that edge unless the run names its own."""
    ratio = width / height
    wide, tall = (edge * ratio, float(edge)) if ratio >= 1 else (float(edge), edge / ratio)
    budget = edge * edge * CLIP_AREA if area is None else area
    if wide * tall > budget:
        scale = (budget / (wide * tall)) ** 0.5
        wide, tall = wide * scale, tall * scale
    return max(1, round(wide / CELL)) * max(1, round(tall / CELL))


@cache
def widest_clip_cells(edge: int, area: int | None = None) -> int:
    """The most cells a clip frame takes at `edge`, over every ratio H3 takes. Rounding each side
    to the grid makes some ratios past 16:9 take more than 16:9 does: 154 cells at 288, not 144."""
    steps = 1000
    return max(clip_cells(steps + step, steps, edge, area) for step in range((MOST_RATIO - 1) * steps + 1))


def picture_cells(width: int, height: int, edge: int) -> int:
    """The 32-pixel cells of a picture scaled to `edge` on its short side."""
    scale = edge / min(width, height)
    return max(1, round(width * scale / CELL)) * max(1, round(height * scale / CELL))
