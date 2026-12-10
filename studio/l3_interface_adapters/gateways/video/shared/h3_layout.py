"""The H3 sequence layout that both runtimes pack, counted without an engine.

MiniMax H3's video VAE turns 17n + 5 frames into 5n + 2 latent frames, and its transformer reads
each latent frame as (W / 32) x (H / 32) rows. A still, a keyframe or a first frame, adds one latent
frame of conditioning rows. The MLX and CUDA memory estimates read their peaks off these rows, so
one copy of the arithmetic serves both. The frame grid and the reference row counter live in
`studio.l1_entities.reference_rows`, so the controller counts with the same arithmetic.
"""

from studio.l1_entities.reference_rows import (
    CELL,
    FRAMES_PER_CHUNK,
    LATENTS_PER_CHUNK,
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
    "ReferenceRows",
    "clip_cells",
    "h3_latent_frames",
    "h3_rows",
    "picture_cells",
    "trimmed_frames",
    "widest_clip_cells",
]


def h3_rows(width: int, height: int, frames: int, stills: int = 0) -> int:
    """The packed video rows of one H3 run. A side off the 32-pixel grid counts its partial cell:
    a memory estimate can read a request before the controller refuses its size, and a rounded-up
    count keeps that estimate high rather than low. A track fills the target audio rows, so it adds
    none."""
    return (h3_latent_frames(frames) + stills) * -(-width // CELL) * -(-height // CELL)
