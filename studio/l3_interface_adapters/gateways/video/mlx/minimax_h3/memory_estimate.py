"""Calibrated MiniMax H3 peaks; inference uses the built-in staged runtime."""

import json
from collections.abc import Mapping

from studio.l1_entities.reference import PICTURE
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import _positive_integer
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import PICTURE_ROWS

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


# Extend and video to audio on Base, through the Studio API on 2026-12-08: M5 Pro 64 GiB, Q8, seed
# 42, 73-frame sources, one run at a time. The peak is the phys_footprint of the studio's process
# tree, sampled once a second. A request names no size, because the studio reads it from the
# source clip, so each mode keeps one figure: its reading at 1280 x 704, the largest canvas H3
# makes, and 1 GiB above it, as the figures above keep. It charges a small clip more than it
# needs and never less than the largest clip needs.
#
#   mode             512 x 288   768 x 448   1280 x 704
#   extend by 73      38.48       39.82       40.44
#   video to audio    40.12       41.48 *     43.52
#
# * through the worker's own protocol, with two windows of 73 frames.
#
# The 1280 x 704 runs took 1,272.7 s for the extend and 894.2 s for video to audio.
SOURCE_PEAK_GIB = {"extend": 41.5, "video_to_audio": 44.6}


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


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = payload.get("mode") or "generate"
    source_peak = SOURCE_PEAK_GIB.get(mode) if isinstance(mode, str) else None
    if source_peak is not None:
        # The gateway refuses pictures, a track and LoRAs on these modes, so nothing adds to it.
        return Bounded(source_peak)
    loras = _lora_count(payload.get("loras"))
    if mode != "generate" or loras is None or loras > 1:
        return None
    references = payload.get("references") or []
    pictures = payload.get("pictures") or []
    if not isinstance(references, list) or not isinstance(pictures, list):
        return None
    width = _positive_integer(payload.get("width"))
    height = _positive_integer(payload.get("height"))
    frames = _positive_integer(payload.get("num_frames"))
    if width is None or height is None or frames is None:
        return None
    # The audio rows grow with the frame count and are not counted below, so a longer clip
    # is unmeasured at any size.
    if max(width, height) > H3_MEASURED_SIDE or frames > H3_MEASURED_FRAMES or (frames - 5) % 17:
        return None
    # A picture adds its rows twice: once from the VAE, and once as vision tokens in the text,
    # one token for each 32 x 32 block. One square picture at 1024 measured 1,024 video rows and
    # 1,072 text tokens. The gate reads no image, so it counts each picture at the most rows
    # that its shape can take.
    typed_pictures = sum(reference.get("kind") == PICTURE for reference in references if isinstance(reference, Mapping))
    keyframes = len(references) - typed_pictures
    picture_count = len(pictures) + typed_pictures
    rows = _h3_rows(width, height, frames, keyframes) + picture_count * 2 * PICTURE_ROWS
    if rows > H3_LARGE_ROWS:
        return None
    # A straight line between the two runs stays above any need that grows linearly or
    # faster with the rows.
    fraction = max(0.0, rows - H3_SMALL_ROWS) / (H3_LARGE_ROWS - H3_SMALL_ROWS)
    peak = H3_SMALL_CLIP_PEAK_GIB + (H3_LARGE_CLIP_PEAK_GIB - H3_SMALL_CLIP_PEAK_GIB) * fraction
    # A smaller clip keeps the measured LoRA figure, as it keeps the run's own.
    return peak + loras * H3_LORA_GIB * max(1.0, rows / H3_SMALL_ROWS)


def _h3_rows(width: int, height: int, frames: int, stills: int) -> int:
    """The packed video rows of one H3 run. 17n + 5 frames make 5n + 2 latent frames of
    (W / 32) x (H / 32) rows each. A still adds one latent frame of conditioning rows. A
    track fills the target audio rows, so it adds none."""
    latent_frames = (frames - 5) // 17 * 5 + 2
    return (latent_frames + stills) * -(-width // 32) * -(-height // 32)


H3_SMALL_ROWS = _h3_rows(1024, 576, H3_MEASURED_FRAMES, 0)
H3_LARGE_ROWS = _h3_rows(1280, 704, H3_MEASURED_FRAMES, 0)
