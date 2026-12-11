"""Give the pinned H3 engine its ordered references: pictures, clips and sounds.

MiniMax-H3's reference task, ref2va, reads a list of references in the order of the request and
packs one block per reference before the rows it generates:

    [ text | reference 1 | reference 2 | ... | keyframes | target audio | target video ]

A picture is one latent frame on its own grid and takes one slot of the rotary clock. A clip is
its own frames on its own grid, and its soundtrack, when it has one, goes just before them on the
same origin. A sound is audio rows alone. Each block moves the clock on by the time it takes, so
the order is part of the meaning, and the prompt names each one: `<Picture i>`, `<Audio j>` and
`<Video k>`, each numbered in its own kind.

The engine at its pinned commit knows pictures only. The worker loads this file by path, and
`install` changes six names of the loaded runner module in memory, so the engine tree stays as it
is. Studio sends a clip or a sound only to a reference transformer, and a request without one
never calls `install`.

The packing follows diffusers at e502c0c5 (Apache-2.0),
`modular_pipelines/minimax_h3/before_denoise.py` `build_ref2va_packed_sequence`, `encoders.py`
`MiniMaxH3Ref2VATextEncoderStep` and `MiniMaxH3Ref2VAReferenceEncoderStep`. The tests compare the
layout, the presentation and the frame choice against values that code produced.
"""

import importlib
import math
from dataclasses import dataclass

import numpy as np

FPS = 24
AUDIO_RATE = 32000
AUDIO_HOP = 800
AUDIO_CHANNELS = 2
FRAMES_PER_CHUNK = 17
LATENTS_PER_CHUNK = 5
# The conditioner reads a clip at 2 fps and merges its frames in pairs.
SAMPLE_FPS = 2
TEMPORAL_PATCH = 2
# Qwen3-VL's geometry and statistics in the released `Ref2VA/processor/video_preprocessor_config.json`
# and `preprocessor_config.json`. The engine's own fallback reads pictures with CLIP statistics;
# the released processor, the model's contract, reads both kinds with 0.5 and 0.5.
VISION_PATCH = 16
VISION_MERGE = 2
VISION_MIN_PIXELS = 4096
VISION_MAX_PIXELS = 25165824
PICTURE_MIN_PIXELS = 65536
PICTURE_MAX_PIXELS = 16777216
VISION_MEAN = 0.5
VISION_STD = 0.5
ROPE_FRAME_RESCALE = 5.0 / 3.0
ROPE_FRAMES_PER_LATENT = (1, 4, 4, 4, 4)
ROPE_SPATIAL_SCALE = 32
TAG_VIDEO, TAG_TEXT, TAG_AUDIO = 0, 1, 2
MAX_PICTURES, MAX_CLIPS, MAX_SOUNDS, MAX_REFERENCES = 9, 3, 3, 12
# The shortest clip with a `17 n + 5` length within it.
MIN_CLIP_FRAMES = FRAMES_PER_CHUNK + LATENTS_PER_CHUNK
# The short edge a reference clip is read at, the same on every platform. On 2026-12-09 a 73-frame
# clip into a 512x288 Flash target took 153 s at 288, 270 s at 448 and 951 s at 768 on an M-series
# Mac with 64 GB, and held its subject at each; on the CUDA machine, 288 followed the reference's
# motion within 2 pixels and 768 cost seven times as much per step.
REFERENCE_EDGE = 288
# Viggle Remake, as h3-upstream measured it on 2026-12-09 through Phosphene's overlay (MIT,
# `scripts/h3_remake_overlay/generate_staged.py` and `packing.py`, on engine 26010372): its LoRA
# on the FL2VA transformer, the source clip on the target canvas as `<Video 1>`, labelled by text
# alone, and the painted frames as pictures and as keyframes, which leave the sequence once the
# video sigma falls under 0.9.
REMAKE_RELEASE_SIGMA = 0.9
# The MLX buffer cache a Remake run may keep. Uncapped, at 832x480 and 226 frames, it held 14 GiB
# over 34 GiB of live tensors in the denoise and 26 GiB in the reference encode, and left 2.95 GiB
# of a 64 GB Mac free.
REMAKE_CACHE_BYTES = 4 * 2**30


@dataclass(eq=False)
class Clip:
    """A clip to follow: `(frames, height, width, 3)` uint8 at 24 fps on the clip's own canvas, with
    `17 n + 5` frames, and its soundtrack as `(2, samples)` float32 at 32 kHz, or `None`."""

    frames: np.ndarray
    sound: np.ndarray | None

    @property
    def size(self):
        return (int(self.frames.shape[2]), int(self.frames.shape[1]))


@dataclass(eq=False)
class Sound:
    """A sound to take after: `(2, samples)` float32 at 32 kHz. It adds no picture."""

    wave: np.ndarray

    @property
    def size(self):
        return (0, 0)


def trim_frames(count):
    """The longest `17 n + 5` frames within `count`, the only lengths the video VAE encodes whole."""
    chunks = max(1, (count - LATENTS_PER_CHUNK) // FRAMES_PER_CHUNK)
    return chunks * FRAMES_PER_CHUNK + LATENTS_PER_CHUNK


def latent_frames(count):
    """Latent frames of `17 n + 5` pixel frames: `5 n + 2`."""
    return (count - LATENTS_PER_CHUNK) // FRAMES_PER_CHUNK * LATENTS_PER_CHUNK + 2


def audio_latents(samples):
    """Latents the audio VAE makes of `samples`: it pads to a whole 800-sample hop."""
    return math.ceil(samples / AUDIO_HOP)


def clip_canvas(width, height, short_edge):
    """The canvas a clip is read on: its own ratio, `short_edge` on its short side, no more than
    `short_edge` x `1.75 short_edge` pixels, both sides on the 32-pixel grid. With 768 this is
    H3's own canvas rule, which diffusers puts a clip on."""
    ratio = width / height
    if not 0.25 <= ratio <= 4:
        raise ValueError("A clip must be within 4:1.")
    wide, tall = (short_edge * ratio, float(short_edge)) if ratio >= 1 else (float(short_edge), short_edge / ratio)
    budget = short_edge * short_edge * 1.75
    if wide * tall > budget:
        scale = (budget / (wide * tall)) ** 0.5
        wide, tall = wide * scale, tall * scale
    return max(32, round(wide / 32) * 32), max(32, round(tall / 32) * 32)


def prepare_clip(frames, sound, target_frames):
    """Cut a clip and its sound to the clip H3 makes, then to `17 n + 5` frames. The sound keeps the
    target's length: diffusers cuts a reference soundtrack at `num_frames / 24` seconds.

    A clip under 22 frames has no `17 n + 5` length within it. diffusers hands such a clip to the
    VAE as it is, which its own comment says encodes without padding, so no reference shows what
    the model makes of it. It is refused here."""
    frames = frames[: trim_frames(min(len(frames), target_frames))]
    if len(frames) < MIN_CLIP_FRAMES:
        raise ValueError("A reference clip needs at least 22 frames, about 0.9 seconds.")
    if sound is not None:
        sound = np.asarray(sound, dtype=np.float32)[:, : int(target_frames / FPS * AUDIO_RATE)]
    return Clip(frames, sound)


def prepare_sound(wave, target_frames):
    """Cut a sound to the length of the clip H3 makes."""
    return Sound(np.asarray(wave, dtype=np.float32)[:, : int(target_frames / FPS * AUDIO_RATE)])


def check_entries(entries):
    """Refuse an order the model was not released for."""
    kinds = [type(entry) for entry in entries]
    pictures = len(kinds) - kinds.count(Clip) - kinds.count(Sound)
    if pictures > MAX_PICTURES or kinds.count(Clip) > MAX_CLIPS or kinds.count(Sound) > MAX_SOUNDS:
        raise ValueError("H3 takes up to 9 pictures, 3 clips and 3 sounds.")
    if len(entries) > MAX_REFERENCES:
        raise ValueError("H3 takes up to 12 references.")
    if entries and all(kind is Sound for kind in kinds):
        raise ValueError("A sound needs a picture or a clip beside it.")


# -- what the conditioner sees --------------------------------------------------------------


def sample_vision_frames(frames):
    """The frames the conditioner reads, and the time of each vision block. It reads every 12th
    frame, merges them in pairs, repeats the last when the count is odd, and labels a pair with the
    mean of its two times."""
    indices = range(0, len(frames), FPS // SAMPLE_FPS)
    if len(indices) < TEMPORAL_PATCH:
        raise ValueError("A clip must run at least 13 frames.")
    times = [index / SAMPLE_FPS for index in range(len(indices))]
    times += [times[-1]] * (-len(times) % TEMPORAL_PATCH)
    blocks = [(times[i] + times[i + TEMPORAL_PATCH - 1]) / 2 for i in range(0, len(times), TEMPORAL_PATCH)]
    return [frames[index] for index in indices], blocks


def video_patches(sampled):
    """Qwen3-VL's video input for one clip: `(patches, 3 * 2 * 16 * 16)` float32 and its `(t, h, w)`
    grid, as the released video processor makes them.

    That processor needs torchvision, which the engine's environment does not hold, so this is
    its arithmetic in NumPy. Its resize leaves a frame alone when both sides are on the 32-pixel
    grid and the frames hold no more than its pixel budget. A clip is always read on such a canvas,
    so the resize is refused here rather than copied."""
    stack = np.stack(sampled)
    count = len(stack)
    padded = count + (-count % TEMPORAL_PATCH)
    return _patches(stack, padded * stack.shape[1] * stack.shape[2], VISION_MIN_PIXELS, VISION_MAX_PIXELS, "clip")


def picture_patches(picture):
    """Qwen3-VL's input for one picture, as the released image processor makes it: the picture
    twice over the temporal patch, and a `(1, h, w)` grid. The engine puts every picture and
    keyframe on the 32-pixel grid, so the processor's resize is again refused rather than copied."""
    stack = np.asarray(picture.convert("RGB"))[None]
    return _patches(stack, stack.shape[1] * stack.shape[2], PICTURE_MIN_PIXELS, PICTURE_MAX_PIXELS, "picture")


def _patches(stack, pixels_counted, low, high, kind):
    count, height, width, _ = stack.shape
    factor = VISION_PATCH * VISION_MERGE
    if height % factor or width % factor:
        raise ValueError(f"A {kind} must be read on the 32-pixel grid.")
    padded = count + (-count % TEMPORAL_PATCH)
    if not low <= pixels_counted <= high:
        raise ValueError(f"A {kind} is outside the conditioner's pixel budget.")
    if padded > count:
        stack = np.concatenate([stack, np.repeat(stack[-1:], padded - count, axis=0)])
    pixels = (stack.astype(np.float32) / 255.0 - VISION_MEAN) / VISION_STD
    grid_t, grid_h, grid_w = padded // TEMPORAL_PATCH, height // VISION_PATCH, width // VISION_PATCH
    patches = pixels.transpose(0, 3, 1, 2).reshape(
        grid_t,
        TEMPORAL_PATCH,
        3,
        grid_h // VISION_MERGE,
        VISION_MERGE,
        VISION_PATCH,
        grid_w // VISION_MERGE,
        VISION_MERGE,
        VISION_PATCH,
    )
    patches = patches.transpose(0, 3, 6, 4, 7, 2, 1, 5, 8)
    flat = patches.reshape(grid_t * grid_h * grid_w, 3 * TEMPORAL_PATCH * VISION_PATCH * VISION_PATCH)
    return flat, (grid_t, grid_h, grid_w)


def remake_segments(times, pictures, prompt):
    """The text a Remake run shows the encoder, with no vision block: the source as `<Video 1>` and
    one `<t seconds>` stamp per merged pair of its frames, then a label per picture, then the
    prompt. The keyframes carry no label."""
    stamps = [f"<{time:.1f} seconds>" for time in times]
    return ["<Video 1>: ", *stamps, *[f"<Picture {index + 1}>: " for index in range(pictures)], prompt]


def presentation(tokenizer, prompt, keyframes, entries, picture_tokens, block_tokens, block_times):
    """Token ids and tags of the request: each keyframe and picture as `<Picture i>` and its vision
    block, then each reference in order, then the prompt.

    `picture_tokens` holds the vision tokens of the keyframes and then of the pictures. A clip's
    sound is `<Audio j>` before its `<Video k>`, and a clip shows one `<t seconds>` vision block per
    merged pair of frames. Each label is tokenized alone, as diffusers and the engine do."""
    start = tokenizer.convert_tokens_to_ids("<|vision_start|>")
    end = tokenizer.convert_tokens_to_ids("<|vision_end|>")
    pads = {
        "image": tokenizer.convert_tokens_to_ids("<|image_pad|>"),
        "video": tokenizer.convert_tokens_to_ids("<|video_pad|>"),
    }
    ids, tags = [], []

    def text(value):
        found = tokenizer(value, add_special_tokens=False)["input_ids"]
        ids.extend(found)
        tags.extend([TAG_TEXT] * len(found))

    def vision(kind, count):
        found = [start] + [pads[kind]] * count + [end]
        ids.extend(found)
        tags.extend([TAG_VIDEO] * len(found))

    counts = {"picture": 0, "clip": 0, "sound": 0}

    def picture():
        counts["picture"] += 1
        text(f"<Picture {counts['picture']}>: ")
        vision("image", picture_tokens[counts["picture"] - 1])

    for _ in range(keyframes):
        picture()
    for entry in entries:
        if isinstance(entry, Sound) or (isinstance(entry, Clip) and entry.sound is not None):
            counts["sound"] += 1
            text(f"<Audio {counts['sound']}>: ")
        if isinstance(entry, Clip):
            counts["clip"] += 1
            text(f"<Video {counts['clip']}>: ")
            for time, tokens in zip(block_times[counts["clip"] - 1], block_tokens[counts["clip"] - 1], strict=True):
                text(f"<{time:.1f} seconds>")
                vision("video", tokens)
        elif not isinstance(entry, Sound):
            picture()
    text(prompt)
    return ids, tags


# -- the packed layout ----------------------------------------------------------------------


def _spatial_grid(dim, patch, sqrt_area):
    ratio = dim / sqrt_area
    left = (1.0 - ratio) / 2.0
    return np.linspace(left, left + ratio, dim // patch, endpoint=False) * ROPE_SPATIAL_SCALE


def _frame_grid(latent_height, latent_width, patch_h, patch_w):
    """The `(h, w)` coordinates of one latent frame, and the width axis they come from."""
    sqrt_area = np.sqrt(latent_height * latent_width)
    heights = _spatial_grid(latent_height, patch_h, sqrt_area)
    widths = _spatial_grid(latent_width, patch_w, sqrt_area)
    rows, columns = np.meshgrid(heights, widths, indexing="ij")
    return np.stack([rows.reshape(-1), columns.reshape(-1)], axis=-1), widths


def _frame_times(count, origin):
    """The time of each latent frame from `origin`: `5/3 x (1, 4, 4, 4, 4)` apart, summed by NumPy."""
    spans = np.array([ROPE_FRAME_RESCALE * ROPE_FRAMES_PER_LATENT[i % 5] for i in range(count)], dtype=np.float64)
    return origin + np.concatenate([np.zeros(1, dtype=np.float64), np.cumsum(spans[:-1])])


def _pairwise_span(count):
    """The time `count` latent frames take, summed pairwise: the engine's keyframe rule."""
    spans = np.ones(count, dtype=np.float64) * ROPE_FRAME_RESCALE
    for i, factor in enumerate(ROPE_FRAMES_PER_LATENT):
        spans[i::5] *= factor
    return float(spans.sum())


def _sequential_span(count):
    """The time a clip moves the clock on, summed in order: diffusers' rule for a reference."""
    return sum(ROPE_FRAME_RESCALE * ROPE_FRAMES_PER_LATENT[i % 5] for i in range(count))


def _place_audio(positions, start, latents, origin, widths):
    """One channel-major audio block on the two ends of `widths`, one latent per clock unit."""
    stop = start + latents * AUDIO_CHANNELS
    positions[start:stop, 0] = np.tile(origin + np.arange(latents, dtype=np.float64), AUDIO_CHANNELS)
    positions[start:stop, 2] = np.concatenate([np.full(latents, widths[0]), np.full(latents, widths[-1])])
    return stop


def _anchor_time(anchor, origin, frames):
    """The clock time of a keyframe on the target, as the engine places it."""
    if anchor == "first":
        return origin
    if anchor == "last":
        return origin + _pairwise_span(frames) - ROPE_FRAME_RESCALE
    return origin + int(anchor.split(":")[1]) * ROPE_FRAME_RESCALE


def build_layout(text_tags, entries, target, patch, anchors=(), span=_sequential_span):
    """The packed layout of a request with ordered references.

    `target` is `(latent_frames, latent_height, latent_width, audio_latents)`. Returns a dict with
    `positions` (float64), `tags`, `video_indices`, `audio_indices`, `text_indices` and the counts of
    the leading conditioning rows. Video conditioning rows are the pictures and clips in order, then
    the keyframes. Audio conditioning rows are the sounds and clip soundtracks in order. `span` is
    the time a clip moves the clock on.
    """
    frames, latent_h, latent_w, target_audio = target
    _, patch_h, patch_w = patch
    per_frame = (latent_h // patch_h) * (latent_w // patch_w)
    text_tags = np.asarray(text_tags, dtype=np.int64)
    blocks = []
    for entry in entries:
        if isinstance(entry, Sound):
            blocks.append(("sound", 0, 0, 0, audio_latents(entry.wave.shape[1])))
        elif isinstance(entry, Clip):
            width, height = entry.size
            sound = 0 if entry.sound is None else audio_latents(entry.sound.shape[1])
            blocks.append(("clip", latent_frames(len(entry.frames)), height // 16, width // 16, sound))
        else:
            width, height = entry.size
            blocks.append(("picture", 1, height // 16, width // 16, 0))
    reference_video = sum(count * (h // patch_h) * (w // patch_w) for _, count, h, w, _ in blocks)
    reference_audio = sum(latents * AUDIO_CHANNELS for *_, latents in blocks)
    keyframe_rows = len(anchors) * per_frame
    length = len(text_tags) + reference_video + reference_audio + keyframe_rows
    length += target_audio * AUDIO_CHANNELS + frames * per_frame

    positions = np.zeros((length, 3), dtype=np.float64)
    positions[: len(text_tags), 0] = np.arange(len(text_tags), dtype=np.float64)
    target_grid, target_widths = _frame_grid(latent_h, latent_w, patch_h, patch_w)
    video, audio = [], []
    cursor, clock = len(text_tags), float(len(text_tags))
    for kind, count, h, w, sound in blocks:
        if kind == "sound":
            audio.append(np.arange(cursor, cursor + sound * AUDIO_CHANNELS))
            cursor = _place_audio(positions, cursor, sound, clock, target_widths)
            clock += float(sound)
            continue
        grid, widths = _frame_grid(h, w, patch_h, patch_w)
        if sound:
            audio.append(np.arange(cursor, cursor + sound * AUDIO_CHANNELS))
            cursor = _place_audio(positions, cursor, sound, clock, widths)
        rows = count * len(grid)
        video.append(np.arange(cursor, cursor + rows))
        times = _frame_times(count, clock) if kind == "clip" else np.full(1, clock)
        positions[cursor : cursor + rows, 0] = np.repeat(times, len(grid))
        positions[cursor : cursor + rows, 1:] = np.tile(grid, (count, 1))
        cursor += rows
        clock += max(float(sound), span(count)) if kind == "clip" else 1.0

    target_frames = (frames - 2) // LATENTS_PER_CHUNK * FRAMES_PER_CHUNK + LATENTS_PER_CHUNK
    for anchor in anchors:
        if anchor.startswith("frame:") and not 0 <= int(anchor.split(":")[1]) < target_frames:
            raise ValueError("A keyframe is outside the clip.")
        video.append(np.arange(cursor, cursor + per_frame))
        positions[cursor : cursor + per_frame, 0] = _anchor_time(anchor, clock, frames)
        positions[cursor : cursor + per_frame, 1:] = target_grid
        cursor += per_frame

    audio_start = cursor
    video_start = _place_audio(positions, audio_start, target_audio, clock, target_widths)
    positions[video_start:, 0] = np.repeat(_frame_times(frames, clock), per_frame)
    positions[video_start:, 1:] = np.tile(target_grid, (frames, 1))

    video_indices = np.concatenate([*video, np.arange(video_start, length)])
    audio_indices = np.concatenate([*audio, np.arange(audio_start, video_start)])
    text_indices = np.arange(len(text_tags))
    tags = np.empty(length, dtype=np.int64)
    tags[text_indices] = text_tags
    tags[audio_indices] = TAG_AUDIO
    tags[video_indices] = TAG_VIDEO
    return {
        "positions": positions,
        "tags": tags,
        "video_indices": video_indices,
        "audio_indices": audio_indices,
        "text_indices": text_indices,
        "condition_video_rows": reference_video + keyframe_rows,
        "condition_audio_rows": reference_audio,
        "keyframe_rows": keyframe_rows,
    }


# -- the changes to the loaded engine -------------------------------------------------------


def released_rows(layout, text_rows):
    """The packed rows and the video rows of the keyframes in `layout`, which come right after the
    references. Returns a mask over packed rows that keeps every other row, and the keyframes'
    `(start, stop)` among the video rows."""
    reference_video = layout["condition_video_rows"] - layout["keyframe_rows"]
    start = text_rows + reference_video + layout["condition_audio_rows"]
    keep = np.ones(len(layout["positions"]), dtype=bool)
    keep[start : start + layout["keyframe_rows"]] = False
    return keep, (reference_video, reference_video + layout["keyframe_rows"])


def install(engine, entries, paths, remake=False):
    """Change the loaded runner module so it reads `entries` in order.

    `entries` holds each clip and sound in request order, and `None` where a picture goes. `paths`
    maps the path of each `--reference` flag to its index, so the runner's own reference list holds
    every entry in that order. The runner reads a picture itself, and that picture takes its slot
    here. It then encodes, labels and lays out the entries through the six names changed here.

    With `remake`, the first entry is the source clip on the target canvas. The clip moves the clock
    on by the engine's keyframe rule, the encoder sees text alone, the keyframes leave the sequence
    under `REMAKE_RELEASE_SIGMA`, and the LoRA also takes the two layers Remake trained."""
    import mlx.core as mx

    # The engine's package lives in its checkout, which only the worker puts on the path.
    reference_module = importlib.import_module("minimax_h3_mlx.reference")
    PackedSequence = importlib.import_module("minimax_h3_mlx.packing").PackedSequence

    check_entries(entries)
    voiced = [entry for entry in entries if isinstance(entry, Sound) or getattr(entry, "sound", None) is not None]
    latents = [audio_latents((entry.wave if isinstance(entry, Sound) else entry.sound).shape[1]) for entry in voiced]
    # The runner encodes carried sound when a window holds some. This array stands in for it: its
    # length gives the runner the count of reference audio latents, and `encode_audio` encodes each
    # sound on its own in its place.
    carrier = np.zeros((AUDIO_CHANNELS, sum(latents) * AUDIO_HOP), dtype=np.float32) if voiced else None
    prepare_image = reference_module.prepare_reference_image

    def prepare_reference(path, short_edge=2048):
        index = paths[str(path)]
        if entries[index] is None:
            entries[index] = prepare_image(path, short_edge)
        return entries[index]

    def encode_visual(vae, images, height, width, patch):
        entry = images[0]
        if isinstance(entry, Clip):
            return engine.encode_video_rows(vae, entry.frames, patch, sample=True)
        if isinstance(entry, Sound):
            return mx.zeros((0, vae.config.latent_channels * math.prod(patch)), dtype=mx.float32)
        return encode_keyframes(vae, images, height, width, patch)

    def encode_audio(vae, waveform, count):
        if carrier is None or not np.shares_memory(waveform, carrier):
            return encode_audio_rows(vae, waveform, count)
        if count != sum(latents):
            raise RuntimeError("H3 counted its reference sound wrongly.")
        if vae.config.hop_length != AUDIO_HOP or vae.config.sampling_rate != AUDIO_RATE:
            raise RuntimeError("The audio VAE does not hop 800 samples at 32 kHz.")
        waves = [entry.wave if isinstance(entry, Sound) else entry.sound for entry in voiced]
        return mx.concatenate([encode_audio_rows(vae, wave, n) for wave, n in zip(waves, latents, strict=True)])

    def pack(text_tags, frames, height, width, audio, patch, anchors=(), **extra):
        expected = [(entry.size[1] // 16, entry.size[0] // 16) for entry in entries]
        if (
            extra.get("history_latent_frames")
            or extra.get("history_audio_offset")
            or extra.get("history_audio_latents", 0) != sum(latents)
            or list(extra.get("reference_grids", ())) != expected
        ):
            raise RuntimeError("H3 did not pass its references as this request ordered them.")
        target = (frames, height, width, audio)
        span = _pairwise_span if remake else _sequential_span
        layout = build_layout(text_tags, entries, target, patch, anchors, span)
        packed = packed_sequence(layout)
        if remake and anchors:
            keep, rows = released_rows(layout, len(text_tags))
            state.update(
                full=packed,
                released=packed_sequence(build_layout(text_tags, entries, target, patch, (), span)),
                keep=mx.array(np.flatnonzero(keep).astype(np.int32)),
                keyframe_video_rows=rows,
            )
        return packed

    def packed_sequence(layout):
        return PackedSequence(
            sequence_length=len(layout["positions"]),
            position_ids=mx.array(layout["positions"].astype(np.float32)),
            token_tags=mx.array(layout["tags"].astype(np.int32)),
            video_indices=mx.array(layout["video_indices"].astype(np.int32)),
            audio_indices=mx.array(layout["audio_indices"].astype(np.int32)),
            text_indices=mx.array(layout["text_indices"].astype(np.int32)),
            num_condition_video_rows=layout["condition_video_rows"],
            num_condition_audio_rows=layout["condition_audio_rows"],
        )

    state = {}

    class Conditioning(engine.WindowConditioning):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            if carrier is not None:
                self.history_audio = carrier

    encode_keyframes = engine.encode_keyframe_rows
    encode_audio_rows = engine.encode_audio_rows
    setattr(reference_module, "prepare_reference_image", prepare_reference)  # noqa: B010
    engine.encode_keyframe_rows = encode_visual
    engine.encode_audio_rows = encode_audio
    engine.build_packed_sequence = pack
    engine.WindowConditioning = Conditioning
    engine.MiniMaxH3TextEncoder = text_encoder(engine.MiniMaxH3TextEncoder, entries, remake)
    if remake:
        install_remake(state)


def install_remake(state):
    """The two engine changes only Remake needs: the keyframes leave the sequence under
    `REMAKE_RELEASE_SIGMA`, and the LoRA reaches the patch projection and the output layer."""
    import mlx.core as mx

    dit_class = importlib.import_module("minimax_h3_mlx.dit").MiniMaxH3DiT
    lora_module = importlib.import_module("minimax_h3_mlx.lora")
    forward = dit_class.__call__
    targets = lora_module._iter_targets

    def released_forward(model, video, audio, text, table, plan, tags, positions, video_at, audio_at, text_at, **extra):
        full = state.get("full")
        # The target's last row carries this step's timestep, which is one minus its sigma.
        if (
            full is None
            or positions is not full.position_ids
            or 1.0 - float(table[plan[-1]].item()) >= REMAKE_RELEASE_SIGMA
        ):
            return forward(
                model, video, audio, text, table, plan, tags, positions, video_at, audio_at, text_at, **extra
            )
        released, (start, stop) = state["released"], state["keyframe_video_rows"]
        # Without the keyframes the rows keep their places and their timesteps, so the released
        # sequence is the full one with those rows taken out.
        video = mx.concatenate([video[:, :start], video[:, stop:]], axis=1)
        video_out, audio_out = forward(
            model,
            video,
            audio,
            text,
            table,
            plan[state["keep"]],
            released.token_tags,
            released.position_ids,
            released.video_indices,
            released.audio_indices,
            released.text_indices,
            **extra,
        )
        # The engine steps only the target rows, so the keyframes' places need no prediction.
        held = mx.zeros((video_out.shape[0], stop - start, video_out.shape[2]), dtype=video_out.dtype)
        return mx.concatenate([video_out[:, :start], held, video_out[:, start:]], axis=1), audio_out

    def remake_targets(model):
        found = targets(model)
        found["video_patch_proj"] = (model, "video_patch_proj")
        found["final_layer.video_out"] = (model.final_layer, "video_out")
        return found

    dit_class.__call__ = released_forward
    setattr(lora_module, "_iter_targets", remake_targets)  # noqa: B010
    mx.set_cache_limit(REMAKE_CACHE_BYTES)


def text_encoder(base, entries, remake=False):
    """The engine's text encoder, with a presentation that shows clips and names sounds. With
    `remake` it shows the text of `remake_segments` alone."""
    import mlx.core as mx

    _masked_scatter = importlib.import_module("minimax_h3_mlx.text_encoder")._masked_scatter

    class ReferenceTextEncoder(base):
        def encode(self, prompt, images=None):
            from mlx_vlm.models.qwen3_vl.language import LanguageModel

            images = list(images or ())
            keyframes = len(images) - len(entries)
            if keyframes < 0 or any(a is not b for a, b in zip(images[keyframes:], entries, strict=True)):
                raise RuntimeError("H3 did not show its references in the order of the request.")
            if remake:
                return self.encode_text(prompt)
            pictures = images[:keyframes] + [e for e in entries if not isinstance(e, (Clip, Sound))]
            clips = [entry for entry in entries if isinstance(entry, Clip)]
            merge = self.merge_size**2
            vision = {}
            picture_tokens = []
            if pictures:
                flats, grids = zip(*(picture_patches(picture) for picture in pictures), strict=True)
                vision["image"] = (np.concatenate(flats), np.array(grids, dtype=np.int64))
                picture_tokens = [int(np.prod(grid)) // merge for grid in grids]
            block_tokens, block_times = [], []
            if clips:
                patches, grids = [], []
                for clip in clips:
                    sampled, times = sample_vision_frames(clip.frames)
                    flat, grid = video_patches(sampled)
                    patches.append(flat)
                    grids.append(grid)
                    block_tokens.append([grid[1] * grid[2] // merge] * grid[0])
                    block_times.append(times)
                vision["video"] = (np.concatenate(patches), np.array(grids, dtype=np.int64))
            ids, tags = presentation(
                self.tokenizer, prompt, keyframes, entries, picture_tokens, block_tokens, block_times
            )
            input_ids = mx.array(np.array([ids], dtype=np.int32))
            embeds, mask, deepstack = self._merge_vision(input_ids, vision)
            grids = {kind: mx.array(grid.astype(np.int32)) for kind, (_, grid) in vision.items()}
            position_ids, _ = LanguageModel.get_rope_index(
                self,
                input_ids,
                image_grid_thw=grids.get("image"),
                video_grid_thw=grids.get("video"),
                attention_mask=None,
            )
            hidden = self._hidden_states(
                input_ids,
                position_ids,
                inputs_embeds=embeds,
                visual_pos_masks=mask,
                deepstack_visual_embeds=deepstack,
            )
            mx.eval(hidden)
            return hidden, np.array(tags, dtype=np.int64)

        def encode_text(self, prompt):
            from mlx_vlm.models.qwen3_vl.language import LanguageModel

            _, times = sample_vision_frames(entries[0].frames)
            pictures = sum(1 for entry in entries if not isinstance(entry, (Clip, Sound)))
            ids = []
            for segment in remake_segments(times, pictures, prompt):
                ids.extend(self.tokenizer(segment, add_special_tokens=False)["input_ids"])
            input_ids = mx.array(np.array([ids], dtype=np.int32))
            position_ids, _ = LanguageModel.get_rope_index(
                self, input_ids, image_grid_thw=None, video_grid_thw=None, attention_mask=None
            )
            hidden = self._hidden_states(input_ids, position_ids)
            mx.eval(hidden)
            return hidden, np.full(len(ids), TAG_TEXT, dtype=np.int64)

        def _merge_vision(self, input_ids, vision):
            """Put each kind's vision rows into its pad tokens, and join the deepstack rows of both
            kinds in the order of the sequence, as Qwen3-VL does."""
            if self.vision is None:
                raise ValueError("This encoder was built without its vision tower.")
            embeds = self.language.embed_tokens(input_ids)
            ids = np.array(input_ids)[0]
            pads = {"image": self.image_token_id, "video": self.config.video_token_id}
            if pads["video"] != self.tokenizer.convert_tokens_to_ids("<|video_pad|>"):
                raise RuntimeError("The text config and the tokenizer disagree on the video pad.")
            where, layers = [], []
            for kind, (pixels, grid) in vision.items():
                hidden, deepstack = self.vision(
                    mx.array(pixels).astype(self.dtype), mx.array(grid.astype(np.int32)), output_hidden_states=True
                )
                rows = ids == pads[kind]
                mask = mx.array(rows)[None]
                if int(rows.sum()) != hidden.shape[0]:
                    raise ValueError("The request and the vision tower disagree on the count of vision rows.")
                expanded = mx.broadcast_to(mask[..., None], embeds.shape)
                embeds = _masked_scatter(embeds, expanded, hidden.astype(embeds.dtype))
                where.append(np.where(ids == pads[kind])[0])
                layers.append(deepstack)
            order = np.argsort(np.concatenate(where), kind="stable")
            joined = [
                mx.concatenate(list(parts))[mx.array(order.astype(np.int32))] for parts in zip(*layers, strict=True)
            ]
            visual = np.isin(ids, [pads[kind] for kind in vision])
            return embeds, mx.array(visual.astype(np.int32)).astype(mx.bool_)[None], joined

    return ReferenceTextEncoder
