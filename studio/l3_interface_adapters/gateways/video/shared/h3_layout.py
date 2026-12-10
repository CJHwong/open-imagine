"""The H3 sequence layout that both runtimes pack, counted without an engine.

MiniMax H3's video VAE turns 17n + 5 frames into 5n + 2 latent frames, and its transformer reads
each latent frame as (W / 32) x (H / 32) rows. A still, a keyframe or a first frame, adds one latent
frame of conditioning rows. The MLX and CUDA memory estimates read their peaks off these rows, so
one copy of the arithmetic serves both.
"""

FRAMES_PER_CHUNK = 17
LATENTS_PER_CHUNK = 5
CELL = 32


def h3_latent_frames(frames: int) -> int:
    """The latent frames of a clip of `frames` on the 17n + 5 grid: 5n + 2."""
    return (frames - 5) // FRAMES_PER_CHUNK * LATENTS_PER_CHUNK + 2


def h3_rows(width: int, height: int, frames: int, stills: int = 0) -> int:
    """The packed video rows of one H3 run. A side off the 32-pixel grid counts its partial cell:
    a memory estimate can read a request before the controller refuses its size, and a rounded-up
    count keeps that estimate high rather than low. A track fills the target audio rows, so it adds
    none."""
    return (h3_latent_frames(frames) + stills) * -(-width // CELL) * -(-height // CELL)
