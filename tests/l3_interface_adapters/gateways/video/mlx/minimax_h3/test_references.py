"""The ordered references of H3's ref2va task, against what diffusers e502c0c5 makes of them.

`ref2va_golden.json` holds diffusers' own output for each case, written by
`make_ref2va_golden.py`. The engine's own modules are not in Studio's environment, so `install`
runs against a stand-in for the runner module.
"""

import base64
import json
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import ClassVar

import numpy as np
import pytest
from PIL import Image

from studio.l1_entities.reference import AUDIO, PICTURE, VIDEO, reference_labels
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import GENERATE as CUDA_GENERATE
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import references
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import GENERATE as MLX_GENERATE
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.references import Clip, Sound

GOLDEN = json.loads((Path(__file__).with_name("ref2va_golden.json")).read_text())


class Picture:
    """A prepared picture: the layout reads only its size."""

    def __init__(self, width, height):
        self.size = (width, height)


def entry(spec):
    """The entry of a golden case. Latent sizes are in 16-pixel cells, as the VAE makes them."""
    if spec[0] == "picture":
        return Picture(spec[2] * 16, spec[1] * 16)
    if spec[0] == "sound":
        return Sound(np.zeros((2, spec[1] * references.AUDIO_HOP), np.float32))
    _, latents, height, width, sound = spec
    frames = (latents - 2) // 5 * 17 + 5
    wave = np.zeros((2, sound * references.AUDIO_HOP), np.float32) if sound else None
    return Clip(np.zeros((frames, height * 16, width * 16, 3), np.uint8), wave)


@pytest.mark.parametrize("case", GOLDEN["layouts"], ids=lambda case: "+".join(e[0] for e in case["entries"]))
def test_the_layout_is_the_one_diffusers_builds(case):
    layout = references.build_layout(
        case["tags_in"], [entry(spec) for spec in case["entries"]], tuple(case["target"]), (1, 2, 2)
    )
    np.testing.assert_array_equal(layout["positions"], np.array(case["positions"], dtype=np.float64))
    assert layout["tags"].tolist() == case["tags"]
    assert layout["video_indices"].tolist() == case["video_indices"]
    assert layout["audio_indices"].tolist() == case["audio_indices"]
    assert layout["condition_video_rows"] == case["condition_video_rows"]
    assert layout["condition_audio_rows"] == case["condition_audio_rows"]


def test_keyframes_follow_the_references_on_the_target_clock():
    # A first and a last frame after one picture: the engine's own keyframe rule, from the time
    # the references leave behind. 7 latent frames span 5/3 x (1 + 4 x 4 + 1 + 4) = 36.67.
    layout = references.build_layout(
        [1] * 4, [Picture(64, 64)], (7, 4, 4, 10), (1, 2, 2), ("first", "frame:12", "last")
    )
    origin = 4 + 1
    rows = layout["video_indices"][4:16]
    times = layout["positions"][rows, 0].reshape(3, 4)[:, 0]
    np.testing.assert_allclose(times, [origin, origin + 12 * 5 / 3, origin + 110 / 3 - 5 / 3])
    assert layout["condition_video_rows"] == 4 + 12
    target = layout["video_indices"][16]
    assert layout["positions"][target, 0] == origin


def test_a_keyframe_outside_the_clip_is_refused():
    with pytest.raises(ValueError, match="outside"):
        references.build_layout([1], [Picture(64, 64)], (7, 4, 4, 10), (1, 2, 2), ("frame:22",))


@pytest.mark.parametrize("case", GOLDEN["vision_frames"], ids=lambda case: str(case["count"]))
def test_the_conditioner_reads_the_frames_diffusers_reads(case):
    frames = np.arange(case["count"])
    picked, times = references.sample_vision_frames(frames)
    assert [int(frame) for frame in picked] == case["picked"]
    assert times == case["times"]


def test_a_clip_too_short_for_one_pair_is_refused():
    with pytest.raises(ValueError, match="13 frames"):
        references.sample_vision_frames(np.arange(12))


@pytest.mark.parametrize("case", GOLDEN["presentations"], ids=lambda case: "+".join(case["kinds"]))
def test_the_presentation_is_the_one_diffusers_tokenizes(case):
    class Spell:
        SPECIAL: ClassVar = {
            "<|vision_start|>": 151652,
            "<|vision_end|>": 151653,
            "<|image_pad|>": 151655,
            "<|video_pad|>": 151656,
        }

        def __call__(self, value, add_special_tokens=False):
            return {"input_ids": [ord(c) for c in value]}

        def convert_tokens_to_ids(self, token):
            return self.SPECIAL[token]

    built = {
        "picture": lambda: Picture(32, 32),
        "sound": lambda: Sound(np.zeros((2, 10), np.float32)),
        "clip": lambda: Clip(np.zeros((22, 32, 32, 3), np.uint8), None),
        "clip+sound": lambda: Clip(np.zeros((22, 32, 32, 3), np.uint8), np.zeros((2, 10), np.float32)),
    }
    entries = [built[kind]() for kind in case["kinds"]]
    clips = sum(isinstance(e, Clip) for e in entries)
    pictures = sum(isinstance(e, Picture) for e in entries)
    ids, tags = references.presentation(
        Spell(), "a cat runs", 0, entries, [4] * pictures, [[3] * 3] * clips, [[0.2, 1.2, 2.2]] * clips
    )
    assert ids == case["ids"]
    assert tags == case["tags"]


def test_keyframes_are_pictures_before_the_references():
    class Words:
        def __call__(self, value, add_special_tokens=False):
            return {"input_ids": [value]}

        def convert_tokens_to_ids(self, token):
            return token

    ids, _ = references.presentation(Words(), "go", 1, [Picture(32, 32)], [1, 1], [], [])
    labels = [token for token in ids if token.startswith("<Picture")]
    assert labels == ["<Picture 1>: ", "<Picture 2>: "]


def test_the_video_input_is_the_one_the_released_processor_makes():
    golden = GOLDEN["video_processor"]
    frames = np.frombuffer(base64.b64decode(golden["frames"]), np.uint8).reshape(golden["shape"])
    flat, grid = references.video_patches(list(frames))
    assert [list(grid)] == golden["grid"]
    np.testing.assert_allclose(flat, np.array(golden["pixels"]), atol=1e-6)


def test_the_picture_input_is_the_one_the_released_processor_makes():
    golden = GOLDEN["picture_processor"]
    height, width = golden["shape"]
    y, x, c = np.meshgrid(np.arange(height), np.arange(width), np.arange(3), indexing="ij")
    picture = Image.fromarray(((x * 7 + y * 13 + c * 50) % 256).astype(np.uint8))
    flat, grid = references.picture_patches(picture)
    assert [list(grid)] == golden["grid"]
    projection = np.random.default_rng(0).standard_normal((1536, 4))
    np.testing.assert_allclose(flat.astype(np.float64) @ projection, np.array(golden["projection"]), atol=1e-3)


@pytest.mark.parametrize(("width", "height"), [(256, 240), (240, 256), (128, 256), (4096, 4128)])
def test_a_picture_the_processor_would_resize_is_refused(width, height):
    with pytest.raises(ValueError, match=r"picture"):
        references.picture_patches(Image.new("RGB", (width, height)))


def test_an_odd_count_of_frames_repeats_the_last_one():
    frames = [np.full((32, 64, 3), value, np.uint8) for value in (0, 255, 51)]
    flat, grid = references.video_patches(frames)
    assert grid == (2, 2, 4)
    last = flat[8:].reshape(8, 3, 2, 16, 16)
    np.testing.assert_array_equal(last[:, :, 0], last[:, :, 1])


@pytest.mark.parametrize(("height", "width", "count"), [(48, 64, 2), (32, 48, 2), (32, 32, 2), (1344, 1344, 16)])
def test_a_frame_the_processor_would_resize_is_refused(height, width, count):
    with pytest.raises(ValueError, match=r"grid|budget"):
        references.video_patches([np.zeros((height, width, 3), np.uint8)] * count)


@pytest.mark.parametrize("case", GOLDEN["canvas"], ids=lambda case: "x".join(map(str, case["size"])))
def test_at_768_a_clip_is_read_on_the_canvas_diffusers_puts_it_on(case):
    width, height = case["size"]
    assert references.clip_canvas(width, height, 768) == tuple(case["canvas"])


@pytest.mark.parametrize(
    ("size", "short_edge", "canvas"),
    [((1920, 1080), 448, (800, 448)), ((1080, 1920), 288, (288, 512)), ((1000, 1000), 288, (288, 288))],
)
def test_a_smaller_short_edge_keeps_the_ratio_on_the_32_pixel_grid(size, short_edge, canvas):
    width, height = size
    assert references.clip_canvas(width, height, short_edge) == canvas


def test_a_clip_wider_than_four_to_one_is_refused():
    with pytest.raises(ValueError, match="4:1"):
        references.clip_canvas(4100, 1000, 768)


@pytest.mark.parametrize(("count", "kept"), [(1, 22), (21, 22), (22, 22), (38, 22), (39, 39), (73, 73), (100, 90)])
def test_a_clip_is_cut_to_the_lengths_the_vae_encodes(count, kept):
    assert references.trim_frames(count) == kept


@pytest.mark.parametrize("count", [1, 13, 21])
def test_a_clip_under_22_frames_is_refused(count):
    with pytest.raises(ValueError, match="22 frames"):
        references.prepare_clip(np.zeros((count, 32, 32, 3), np.uint8), None, 73)


def test_a_clip_and_its_sound_are_cut_to_the_target():
    clip = references.prepare_clip(np.zeros((100, 32, 32, 3), np.uint8), np.ones((2, 200000)), 73)
    assert len(clip.frames) == 73
    assert clip.sound.shape == (2, 97333)
    assert clip.sound.dtype == np.float32
    assert references.prepare_clip(np.zeros((30, 32, 32, 3), np.uint8), None, 73).frames.shape[0] == 22
    assert references.prepare_sound(np.ones((2, 400000)), 124).wave.shape == (2, 165333)


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([Sound(np.zeros((2, 1)))], "beside"),
        ([None] * 10, "up to 9"),
        ([Clip(np.zeros((22, 32, 32, 3)), None)] * 4, "up to 9"),
        ([Sound(np.zeros((2, 1)))] * 4 + [None], "up to 9"),
        ([None] * 9 + [Clip(np.zeros((22, 32, 32, 3)), None)] * 3 + [Sound(np.zeros((2, 1)))], "up to 12"),
    ],
)
def test_an_order_the_model_was_not_released_for_is_refused(entries, message):
    with pytest.raises(ValueError, match=message):
        references.check_entries(entries)


def test_a_sound_takes_whole_hops():
    assert references.audio_latents(800) == 1
    assert references.audio_latents(801) == 2


# -- install, against a stand-in runner --------------------------------------------------------

mx = pytest.importorskip("mlx.core")


class Conditioning:
    def __init__(self, keyframes=None):
        self.keyframes = keyframes or []
        self.history_audio = None


@pytest.fixture
def runner(monkeypatch):
    reference = ModuleType("minimax_h3_mlx.reference")
    monkeypatch.setattr(
        reference,
        "prepare_reference_image",
        lambda path, short_edge=2048: Picture(short_edge, short_edge),
        raising=False,
    )
    packing = ModuleType("minimax_h3_mlx.packing")
    monkeypatch.setattr(packing, "PackedSequence", lambda **fields: SimpleNamespace(**fields), raising=False)
    text_encoder = ModuleType("minimax_h3_mlx.text_encoder")
    monkeypatch.setattr(text_encoder, "_masked_scatter", None, raising=False)
    for module in (ModuleType("minimax_h3_mlx"), reference, packing, text_encoder):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    calls = []
    engine = SimpleNamespace(
        encode_video_rows=lambda vae, frames, patch, sample: (
            calls.append(("video", len(frames), sample)) or "video rows"
        ),
        encode_keyframe_rows=lambda vae, images, h, w, patch: calls.append(("picture", h, w)) or "picture rows",
        encode_audio_rows=lambda vae, wave, count: (
            calls.append(("audio", wave.shape[1], count)) or mx.ones((2 * count, 1))
        ),
        build_packed_sequence=None,
        WindowConditioning=Conditioning,
        MiniMaxH3TextEncoder=type("Encoder", (), {}),
    )
    return engine, reference, calls


def vae(channels=24, hop=800, rate=32000):
    return SimpleNamespace(config=SimpleNamespace(latent_channels=channels, hop_length=hop, sampling_rate=rate))


def mixed():
    clip = Clip(np.zeros((22, 64, 96, 3), np.uint8), np.zeros((2, 2400), np.float32))
    sound = Sound(np.zeros((2, 1700), np.float32))
    return [None, clip, sound], {"/m/0": 0, "/m/1": 1, "/m/2": 2}


def test_install_hands_the_runner_each_reference_in_order(runner):
    engine, reference, calls = runner
    entries, paths = mixed()
    references.install(engine, entries, paths)
    got = [reference.prepare_reference_image(path, 512) for path in paths]
    assert got[1:] == entries[1:]
    assert got[0].size == (512, 512)
    assert entries[0] is got[0]
    assert engine.encode_keyframe_rows(vae(), [entries[1]], 64, 96, (1, 2, 2)) == "video rows"
    assert engine.encode_keyframe_rows(vae(), [entries[0]], 512, 512, (1, 2, 2)) == "picture rows"
    assert engine.encode_keyframe_rows(vae(), [entries[2]], 0, 0, (1, 2, 2)).shape == (0, 96)
    assert calls == [("video", 22, True), ("picture", 512, 512)]


def test_install_encodes_each_sound_alone_in_place_of_carried_sound(runner):
    engine, _, calls = runner
    entries, paths = mixed()
    references.install(engine, entries, paths)
    cond = engine.WindowConditioning()
    # 2,400 samples are 3 latents and 1,700 are 3: the runner sees 6 latents of carried sound.
    assert cond.history_audio.shape == (2, 6 * 800)
    rows = engine.encode_audio_rows(vae(), cond.history_audio[:, -6 * 800 :], 6)
    assert rows.shape == (12, 1)
    assert calls == [("audio", 2400, 3), ("audio", 1700, 3)]
    other = np.zeros((2, 800), np.float32)
    engine.encode_audio_rows(vae(), other, 1)
    assert calls[-1] == ("audio", 800, 1)


@pytest.mark.parametrize(("count", "config"), [(5, vae()), (6, vae(hop=400)), (6, vae(rate=48000))])
def test_install_refuses_a_count_or_a_vae_it_does_not_expect(runner, count, config):
    engine, _, _ = runner
    entries, paths = mixed()
    references.install(engine, entries, paths)
    carrier = engine.WindowConditioning().history_audio
    with pytest.raises(RuntimeError):
        engine.encode_audio_rows(config, carrier, count)


def test_install_adds_no_carried_sound_without_a_sound(runner):
    engine, _, _ = runner
    references.install(engine, [Clip(np.zeros((22, 64, 96, 3), np.uint8), None)], {"/m/0": 0})
    assert engine.WindowConditioning().history_audio is None


def test_install_lays_out_the_runner_rows_in_request_order(runner):
    engine, reference, _ = runner
    entries, paths = mixed()
    references.install(engine, entries, paths)
    for path in paths:
        reference.prepare_reference_image(path, 512)
    grids = [(32, 32), (4, 6), (0, 0)]
    layout = engine.build_packed_sequence(
        np.ones(5, np.int64),
        7,
        6,
        10,
        120,
        (1, 2, 2),
        ("first",),
        history_latent_frames=0,
        history_audio_latents=6,
        history_audio_offset=0.0,
        reference_grids=grids,
    )
    expected = references.build_layout(np.ones(5), entries, (7, 6, 10, 120), (1, 2, 2), ("first",))
    np.testing.assert_array_equal(np.array(layout.position_ids), expected["positions"].astype(np.float32))
    assert np.array(layout.video_indices).tolist() == expected["video_indices"].tolist()
    assert layout.num_condition_audio_rows == 12
    assert layout.num_condition_video_rows == 256 + 7 * 6 + 15


@pytest.mark.parametrize(
    "extra",
    [
        {"history_latent_frames": 5},
        {"history_audio_offset": 0.5},
        {"history_audio_latents": 5},
        {"reference_grids": [(4, 6), (32, 32), (0, 0)]},
    ],
)
def test_install_refuses_rows_the_request_did_not_order(runner, extra):
    engine, reference, _ = runner
    entries, paths = mixed()
    references.install(engine, entries, paths)
    for path in paths:
        reference.prepare_reference_image(path, 512)
    kwargs = {
        "history_latent_frames": 0,
        "history_audio_latents": 6,
        "history_audio_offset": 0.0,
        "reference_grids": [(32, 32), (4, 6), (0, 0)],
        **extra,
    }
    with pytest.raises(RuntimeError, match="ordered"):
        engine.build_packed_sequence(np.ones(5, np.int64), 7, 6, 10, 120, (1, 2, 2), (), **kwargs)


def test_install_refuses_a_sound_alone(runner):
    engine, _, _ = runner
    with pytest.raises(ValueError, match="beside"):
        references.install(engine, [Sound(np.zeros((2, 800), np.float32))], {"/m/0": 0})


# -- the text encoder, against a stand-in conditioner -------------------------------------------

IMAGE_PAD, VIDEO_PAD = 900, 901


class Tokens:
    """Each character is its code point, and the four vision tokens have ids of their own."""

    SPECIAL: ClassVar = {
        "<|vision_start|>": 902,
        "<|vision_end|>": 903,
        "<|image_pad|>": IMAGE_PAD,
        "<|video_pad|>": VIDEO_PAD,
    }

    def __call__(self, value, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in value]}

    def convert_tokens_to_ids(self, token):
        return self.SPECIAL[token]


class Vision:
    """A vision tower that writes, for each patch row, the first value of that row plus 1000 for
    each deepstack layer, so a test can see which row lands where."""

    def __init__(self):
        self.calls = []

    def __call__(self, pixels, grid, output_hidden_states=True):
        self.calls.append(np.array(grid).tolist())
        rows = np.array(pixels).mean(axis=1).reshape(-1, 4).mean(axis=1)
        hidden = mx.array(np.repeat(rows[:, None], 3, axis=1))
        return hidden, [hidden + 1000, hidden + 2000]


class Conditioner:
    def __init__(self, video_pad=VIDEO_PAD, vision=True):
        self.merge_size = 2
        self.image_token_id = IMAGE_PAD
        self.config = SimpleNamespace(video_token_id=video_pad)
        self.tokenizer = Tokens()
        self.vision = Vision() if vision else None
        self.dtype = mx.float32
        self.language = SimpleNamespace(embed_tokens=lambda ids: mx.zeros((*ids.shape, 3)))
        self.seen = {}

    def _hidden_states(self, input_ids, position_ids, inputs_embeds, visual_pos_masks, deepstack_visual_embeds):
        self.seen = {
            "embeds": np.array(inputs_embeds),
            "mask": np.array(visual_pos_masks),
            "deepstack": [np.array(layer) for layer in deepstack_visual_embeds],
            "position": position_ids,
        }
        return inputs_embeds


@pytest.fixture
def conditioner(monkeypatch):
    text_encoder = ModuleType("minimax_h3_mlx.text_encoder")

    def scatter(target, mask, values):
        flat = np.array(target).reshape(-1)
        flat[np.where(np.array(mask).reshape(-1))[0]] = np.array(values).reshape(-1)
        return mx.array(flat.reshape(target.shape))

    monkeypatch.setattr(text_encoder, "_masked_scatter", scatter, raising=False)
    language = ModuleType("mlx_vlm.models.qwen3_vl.language")
    rope = []
    language_model = SimpleNamespace(
        get_rope_index=lambda self, ids, image_grid_thw, video_grid_thw, attention_mask: (
            rope.append(
                (
                    None if image_grid_thw is None else np.array(image_grid_thw).tolist(),
                    None if video_grid_thw is None else np.array(video_grid_thw).tolist(),
                )
            )
            or ("positions", None)
        )
    )
    monkeypatch.setattr(language, "LanguageModel", language_model, raising=False)
    for name in ("mlx_vlm", "mlx_vlm.models", "mlx_vlm.models.qwen3_vl"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, language.__name__, language)
    monkeypatch.setitem(sys.modules, text_encoder.__name__, text_encoder)
    return rope


def clip_frames(count=13, height=32, width=64):
    """Frames whose value is the index of the frame, so the video rows name the frames read."""
    return np.repeat(np.arange(count, dtype=np.uint8)[:, None, None, None], height * width * 3, 1).reshape(
        count, height, width, 3
    )


def still(value):
    """A 256 x 256 picture of one value: the smallest square the released image processor keeps
    as it is, and 64 merged tokens."""
    return Image.new("RGB", (256, 256), (value, value, value))


def normal(value):
    return (value / 255 - 0.5) / 0.5


def test_the_encoder_scatters_each_kind_into_its_own_pads_in_sequence_order(conditioner):
    clip = Clip(clip_frames(), None)
    picture = still(20)
    entries = [clip, picture]
    keyframe = still(10)
    encoder = references.text_encoder(Conditioner, entries)()
    hidden, tags = encoder.encode("go", [keyframe, clip, picture])
    expected = references.presentation(Tokens(), "go", 1, entries, [64, 64], [[2]], [[0.2]])
    ids = np.array(expected[0])
    assert tags.tolist() == expected[1]
    embeds = encoder.seen["embeds"][0, :, 0]
    # The keyframe reads 10 and the picture 20, both with the released statistics. The clip's one
    # block holds frames 0 and 12, so each of its two merged tokens reads their normalized mean.
    assert embeds[ids == IMAGE_PAD].tolist() == pytest.approx([normal(10)] * 64 + [normal(20)] * 64)
    assert embeds[ids == VIDEO_PAD].tolist() == pytest.approx([12 / 255 - 1] * 2)
    visual = np.where(np.isin(ids, [IMAGE_PAD, VIDEO_PAD]))[0]
    assert np.where(encoder.seen["mask"][0])[0].tolist() == visual.tolist()
    assert encoder.seen["deepstack"][0][:, 0].tolist() == pytest.approx((embeds[visual] + 1000).tolist())
    assert encoder.vision.calls == [[[1, 16, 16], [1, 16, 16]], [[1, 2, 4]]]
    assert conditioner == [([[1, 16, 16], [1, 16, 16]], [[1, 2, 4]])]
    np.testing.assert_array_equal(np.array(hidden), encoder.seen["embeds"])


def test_the_encoder_shows_a_sound_alone_as_its_label(conditioner):
    entries = [Clip(clip_frames(), None), Sound(np.zeros((2, 10), np.float32))]
    encoder = references.text_encoder(Conditioner, entries)()
    _, tags = encoder.encode("go", entries)
    assert conditioner == [(None, [[1, 2, 4]])]
    assert tags.tolist() == references.presentation(Tokens(), "go", 0, entries, [], [[2]], [[0.2]])[1]


class Blind(Conditioner):
    def __init__(self):
        super().__init__(vision=False)


class OtherPad(Conditioner):
    def __init__(self):
        super().__init__(video_pad=1)


def test_the_encoder_shows_pictures_and_a_sound_with_no_clip(conditioner):
    entries = [still(30), Sound(np.zeros((2, 10), np.float32))]
    encoder = references.text_encoder(Conditioner, entries)()
    _, tags = encoder.encode("go", entries)
    assert conditioner == [([[1, 16, 16]], None)]
    assert encoder.vision.calls == [[[1, 16, 16]]]
    assert tags.tolist() == references.presentation(Tokens(), "go", 0, entries, [64], [], [])[1]


@pytest.mark.parametrize(
    ("base", "images", "error", "message"),
    [
        (Conditioner, lambda entries: entries[::-1], RuntimeError, "order"),
        (Conditioner, lambda entries: entries[:1], RuntimeError, "order"),
        (Blind, lambda entries: entries, ValueError, "vision tower"),
        (OtherPad, lambda entries: entries, RuntimeError, "video pad"),
    ],
)
def test_the_encoder_refuses_what_it_cannot_show(conditioner, base, images, error, message):
    entries = [Clip(clip_frames(), None), still(40)]
    encoder = references.text_encoder(base, entries)()
    with pytest.raises(error, match=message):
        encoder.encode("go", images(entries))


def test_the_encoder_refuses_a_count_of_rows_the_request_did_not_reserve(conditioner):
    class ShortVision(Vision):
        """A tower that returns one row fewer than the request reserved."""

        def __call__(self, pixels, grid, output_hidden_states=True):
            hidden, deepstack = super().__call__(pixels, grid, output_hidden_states)
            return hidden[:-1], [layer[:-1] for layer in deepstack]

    class Short(Conditioner):
        def __init__(self):
            super().__init__()
            self.vision = ShortVision()

    entries = [still(50), Clip(clip_frames(), None)]
    encoder = references.text_encoder(Short, entries)()
    with pytest.raises(ValueError, match="count of vision rows"):
        encoder.encode("go", entries)


# -- Viggle Remake ---------------------------------------------------------------------------

# Digests of what Phosphene's overlay (`scripts/h3_remake_overlay/packing.py`, MIT, at 2923645)
# packs for a source clip, its pictures and keyframes: the row count, the conditioning rows, and
# the first 16 hex digits of the sha256 of `position_ids` (float32), `video_indices`,
# `audio_indices` and `token_tags` (int32). The last case is run B's own geometry.
REMAKE_LAYOUTS = [
    (
        (5, 22, [(64, 48), (48, 64)], ("frame:3", "frame:30"), (12, 6, 8, 30)),
        (321, 112, "ccf33632037f4acb", "a5fe8c09750a24fa", "dc6e33092db88f5a", "1bfca49daf2670b5"),
    ),
    (
        (3, 73, [(64, 64)], ("frame:0",), (22, 4, 4, 100)),
        (387, 96, "04be9eb82fbf3bcc", "75d7ae4dc6ebadcc", "1aa5e7cc85880030", "8a30237ee0898c8b"),
    ),
    (
        (9, 226, [(832, 480), (832, 480)], ("frame:12", "frame:184"), (67, 30, 52, 377)),
        (54583, 27690, "7aad9271c8b938cd", "2d2db3b5ec9f937e", "bfa19d7df9cd2f5b", "0af977cc51e19135"),
    ),
]


def digest(values, dtype):
    import hashlib

    return hashlib.sha256(np.ascontiguousarray(np.asarray(values).astype(dtype)).tobytes()).hexdigest()[:16]


def remake_layout(text, clip, pictures, anchors, target):
    _, latent_h, latent_w, _ = target
    source = Clip(np.zeros((clip, latent_h * 16, latent_w * 16, 3), np.uint8), None)
    entries = [source, *(Picture(width, height) for width, height in pictures)]
    tags = np.ones(text, np.int64)
    return references.build_layout(tags, entries, target, (1, 2, 2), anchors, references._pairwise_span), entries


@pytest.mark.parametrize(("case", "expected"), REMAKE_LAYOUTS, ids=["small", "first-frame", "run-b"])
def test_the_remake_layout_is_the_one_the_overlay_packs(case, expected):
    layout, _ = remake_layout(*case)
    found = (
        len(layout["positions"]),
        layout["condition_video_rows"],
        digest(layout["positions"], np.float32),
        digest(layout["video_indices"], np.int32),
        digest(layout["audio_indices"], np.int32),
        digest(layout["tags"], np.int32),
    )
    assert found == expected


@pytest.mark.parametrize(("case", "_"), REMAKE_LAYOUTS, ids=["small", "first-frame", "run-b"])
def test_the_released_layout_is_the_full_one_without_its_keyframes(case, _):
    text, _, _, anchors, target = case
    layout, entries = remake_layout(*case)
    released = references.build_layout(
        np.ones(text, np.int64), entries, target, (1, 2, 2), (), references._pairwise_span
    )
    keep, (start, stop) = references.released_rows(layout, text)
    np.testing.assert_array_equal(released["positions"], layout["positions"][keep])
    assert released["tags"].tolist() == layout["tags"][keep].tolist()
    per_frame = (target[1] // 2) * (target[2] // 2)
    assert stop - start == len(anchors) * per_frame == (~keep).sum()
    # The rows taken out are the keyframes, the last of the conditioning video rows.
    assert stop == layout["condition_video_rows"]
    assert set(layout["video_indices"][start:stop]) == set(np.flatnonzero(~keep))


def test_remake_shows_the_source_by_its_stamps_and_the_pictures_by_their_labels():
    _, times = references.sample_vision_frames(np.zeros((226, 32, 32, 3), np.uint8))
    stamps = [f"<{time:.1f} seconds>" for time in (0.25, 1.25, 2.25, 3.25, 4.25, 5.25, 6.25, 7.25, 8.25, 9.0)]
    assert references.remake_segments(times, 2, "swap her coat") == [
        "<Video 1>: ",
        *stamps,
        "<Picture 1>: ",
        "<Picture 2>: ",
        "swap her coat",
    ]
    assert stamps[0] == "<0.2 seconds>" and stamps[-1] == "<9.0 seconds>"


class Forward:
    """The DiT's own call: it records what it got and predicts one row per video row it got."""

    def __init__(self):
        self.calls = []

    def __call__(self, model, video, audio, text, table, plan, tags, positions, *indices, **extra):
        self.calls.append({"video": video, "plan": plan, "tags": tags, "positions": positions, "extra": extra})
        return video + 1, audio + 1


@pytest.fixture
def remake_engine(runner, monkeypatch):
    engine, reference, _ = runner
    forward = Forward()
    dit = ModuleType("minimax_h3_mlx.dit")
    monkeypatch.setattr(dit, "MiniMaxH3DiT", type("DiT", (), {"__call__": forward}), raising=False)
    lora = ModuleType("minimax_h3_mlx.lora")
    monkeypatch.setattr(lora, "_iter_targets", lambda model: {"blocks.0.attn.qkv_proj": (model, "qkv")}, raising=False)
    limits = []
    monkeypatch.setattr(mx, "set_cache_limit", limits.append)
    for module in (dit, lora):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return engine, reference, dit, lora, forward, limits


def test_remake_takes_the_keyframes_out_under_its_release_sigma(remake_engine):
    engine, reference, dit, lora, forward, limits = remake_engine
    clip = Clip(np.zeros((22, 96, 128, 3), np.uint8), None)
    entries, paths = [clip, None], {"/m/0": 0, "/m/1": 1}
    references.install(engine, entries, paths, remake=True)
    reference.prepare_reference_image("/m/1", 96)
    text = 5
    full = engine.build_packed_sequence(
        np.ones(text, np.int64),
        7,
        6,
        8,
        30,
        (1, 2, 2),
        ("frame:3",),
        history_latent_frames=0,
        history_audio_latents=0,
        history_audio_offset=0.0,
        reference_grids=[(6, 8), (6, 6)],
    )
    layout = references.build_layout(
        np.ones(text), entries, (7, 6, 8, 30), (1, 2, 2), ("frame:3",), references._pairwise_span
    )
    keep, (start, stop) = references.released_rows(layout, text)
    video = mx.arange(full.num_condition_video_rows + 7 * 12)[None, :, None].astype(mx.float32)
    audio = mx.zeros((1, 60, 1))
    # Each row names its own entry in the timestep table, and the last row, a target row, names 0.
    # Read from any other row, the sigma below would flip the release.
    plan_np = (np.arange(full.sequence_length) + 1) % 3
    plan_np[-1] = 0
    plan = mx.array(plan_np, dtype=mx.int32)
    model = dit.MiniMaxH3DiT()
    rest = (full.video_indices, full.audio_indices, full.text_indices)

    # Sigma 0.95: the keyframes stay.
    held = model(video, audio, "text", mx.array([0.05, 0.2, 0.2]), plan, full.token_tags, full.position_ids, *rest)
    assert forward.calls[-1]["video"] is video and forward.calls[-1]["positions"] is full.position_ids
    np.testing.assert_array_equal(np.array(held[0]), np.array(video) + 1)

    # Sigma 0.8: the released sequence, and the keyframes' places come back without a prediction.
    table = mx.array([0.2, 0.05, 0.05])
    out, _ = model(video, audio, "text", table, plan, full.token_tags, full.position_ids, *rest, mask=None)
    call = forward.calls[-1]
    np.testing.assert_array_equal(np.array(call["positions"]), layout["positions"][keep].astype(np.float32))
    assert np.array(call["video"])[0, :, 0].tolist() == [i for i in range(video.shape[1]) if not start <= i < stop]
    np.testing.assert_array_equal(np.array(call["plan"]), plan_np[keep])
    assert call["extra"] == {"mask": None}
    expected = np.array(video)[0, :, 0] + 1
    expected[start:stop] = 0
    np.testing.assert_array_equal(np.array(out)[0, :, 0], expected)

    # Another sequence than the one packed here passes through.
    other = mx.zeros_like(full.position_ids)
    model(video, audio, "text", mx.array([0.2]), plan, full.token_tags, other, *rest)
    assert forward.calls[-1]["positions"] is other

    model.final_layer = SimpleNamespace()
    found = lora._iter_targets(model)
    assert set(found) == {"blocks.0.attn.qkv_proj", "video_patch_proj", "final_layer.video_out"}
    assert limits == [references.REMAKE_CACHE_BYTES]


def test_a_reference_run_changes_neither_the_dit_nor_the_lora(remake_engine):
    engine, _, dit, lora, _, limits = remake_engine
    call, targets = dit.MiniMaxH3DiT.__call__, lora._iter_targets
    references.install(engine, [Clip(np.zeros((22, 32, 32, 3), np.uint8), None)], {"/m/0": 0})
    assert dit.MiniMaxH3DiT.__call__ is call and lora._iter_targets is targets and limits == []


def test_remake_encodes_its_segments_as_text_alone(conditioner):
    class TextOnly(Conditioner):
        def _hidden_states(
            self, input_ids, position_ids, inputs_embeds=None, visual_pos_masks=None, deepstack_visual_embeds=None
        ):
            self.seen = {"ids": np.array(input_ids)[0].tolist(), "embeds": inputs_embeds}
            return mx.zeros((1, input_ids.shape[1], 3))

    clip = Clip(clip_frames(26), None)
    picture = still(30)
    encoder = references.text_encoder(TextOnly, [clip, picture], remake=True)()
    hidden, tags = encoder.encode("go", [still(10), clip, picture])

    words = references.remake_segments([0.25, 1.0], 1, "go")
    assert encoder.seen["ids"] == [ord(c) for c in "".join(words)]
    assert encoder.seen["embeds"] is None
    assert tags.tolist() == [references.TAG_TEXT] * len("".join(words)) and hidden.shape[1] == len(tags)
    assert conditioner == [(None, None)]
    assert encoder.vision.calls == []


# -- the prompt's names, as the plan gives them and as the runtime writes them -------------------
#
# `reference_labels` feeds the plan. The worker writes its own labels in `presentation`, which the
# golden test above checks against the presentation diffusers tokenizes for the CUDA child. So one
# comparison with `presentation` covers both runtimes for one order of references; the CUDA cases
# take the CUDA mode's own keyframe rule.

LABEL = re.compile(r"<(Picture|Video|Audio) \d+>")


class Words:
    """A tokenizer that keeps each piece whole, so the labels read back as written."""

    def __call__(self, value, add_special_tokens=False):
        return {"input_ids": [value]}

    def convert_tokens_to_ids(self, token):
        return token


def clip(sound):
    return Clip(np.zeros((22, 32, 32, 3), np.uint8), np.zeros((2, 10), np.float32) if sound else None)


ENTRIES = {
    "picture": lambda: object(),
    "clip": lambda: clip(False),
    "clip+sound": lambda: clip(True),
    "sound": lambda: Sound(np.zeros((2, 10), np.float32)),
}
MEDIA = {"picture": (PICTURE, False), "clip": (VIDEO, False), "clip+sound": (VIDEO, True), "sound": (AUDIO, False)}


def written(keyframes, entries):
    """The labels the runtime writes, in the order of its text."""
    clips = sum(isinstance(entry, Clip) for entry in entries)
    ids, _ = references.presentation(
        Words(), "prompt", keyframes, entries, [1] * (keyframes + len(entries)), [[1]] * clips, [[0.25]] * clips
    )
    return [piece.rstrip(": ") for piece in ids if isinstance(piece, str) and LABEL.fullmatch(piece.rstrip(": "))]


def planned(kinds, keyframes, mode, reference_track=False, source=False):
    media = tuple(MEDIA[kind] for kind in kinds)
    pictures = sum(kind == PICTURE for kind, _ in media)
    labelled = reference_labels(media, keyframes, mode.numbers_keyframes(pictures), reference_track, source)
    return [label for item in labelled for label in item.labels]


@pytest.mark.parametrize(
    ("kinds", "keyframes"),
    [
        (["picture", "picture"], 0),
        (["picture"], 2),
        (["clip"], 0),
        (["clip+sound"], 0),
        (["sound"], 0),
        (["picture", "clip+sound", "sound", "clip", "picture"], 0),
        (["picture", "clip+sound", "sound", "clip", "picture"], 2),
        (["sound", "clip+sound", "sound", "clip+sound"], 1),
    ],
)
def test_the_mlx_plan_names_each_reference_as_the_runtime_writes_it(kinds, keyframes):
    assert planned(kinds, keyframes, MLX_GENERATE) == written(keyframes, [ENTRIES[kind]() for kind in kinds])


def test_a_clip_with_its_own_sound_takes_the_audio_label_before_the_video_label():
    assert written(0, [clip(True), clip(True)]) == ["<Audio 1>", "<Video 1>", "<Audio 2>", "<Video 2>"]


@pytest.mark.parametrize(
    ("kinds", "keyframes", "track", "shown"),
    [
        # Keyframes alone run diffusers' keyframe workflow, which names each as <Picture i>.
        ([], 2, False, 2),
        # Beside pictures they ride the video rows, and only the pictures reach the text, the
        # reference track last.
        (["picture", "picture"], 2, True, 0),
        (["picture", "clip+sound", "sound"], 0, True, 0),
    ],
)
def test_the_cuda_plan_names_each_reference_as_the_runtime_writes_it(kinds, keyframes, track, shown):
    entries = [ENTRIES[kind]() for kind in kinds] + ([Sound(np.zeros((2, 10), np.float32))] if track else [])

    assert planned(kinds, keyframes, CUDA_GENERATE, reference_track=track) == written(shown, entries)


# An edit and a Remake run through the controller's plan on each runtime's own record, so the
# labels come from the declared fields the plan reads.

EDIT_BODY = {"mode": "edit", "prompt": "p", "width": 512, "height": 288, "num_frames": 73, "frame_rate": 24}
PICTURE_ENTRY = {"kind": "picture", "name": "cast.png", "image": "unused"}


# An MLX edit bounds its reference rows, so a plan with `picture_count` says it counted each
# picture at 4:1.
def budget_note():
    from studio.l3_interface_adapters.controllers.video_controller import BUDGET_NOTE

    return BUDGET_NOTE


def plan_labels(record, **fields):
    from studio.l3_interface_adapters.controllers.video_controller import plan_request

    planned = plan_request({**EDIT_BODY, "picture_count": 1, **fields}, record.backend_id, record)
    return [label for item in planned.reference_labels for label in item.labels], planned.notes


@pytest.mark.parametrize("sound", [True, False])
def test_an_mlx_edit_names_its_source_sound_as_the_worker_does_when_the_plan_knows_it(sound):
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    # The gateway sends the source with its sound exactly when the probe finds one.
    assert plan_labels(CAPABILITIES, source_has_audio=sound) == (written(0, [clip(sound), object()]), (budget_note(),))


def test_an_mlx_edit_planned_without_the_source_sound_assumes_it_and_says_so():
    from studio.l3_interface_adapters.controllers.video_controller import SOURCE_SOUND_NOTE
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    assert plan_labels(CAPABILITIES) == (written(0, [clip(True), object()]), (SOURCE_SOUND_NOTE, budget_note()))


@pytest.mark.parametrize("sound", [True, False, None])
def test_a_cuda_edit_names_its_source_sound_as_the_gateway_sends_it(sound):
    """The CUDA gateway sends the source's sound only when its probe finds a stream. A plan
    without source_has_audio assumes the sound, as the run of a source with sound does, and
    says so in a note."""
    from unittest.mock import Mock

    from studio.l1_entities.video_job import VideoJob, VideoPicture, VideoSource
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        MinimaxH3CudaBackendGateway,
        edit_references,
    )

    job = VideoJob(
        "p", 512, 288, 73, 24, 7, source=VideoSource("s.mp4", b"clip"), pictures=(VideoPicture("c", b"png"),)
    )
    payload = edit_references({}, job, 288)
    found = {0: {"has_audio": sound is not False}}
    MinimaxH3CudaBackendGateway(Mock())._sound_as_found(payload, found, "edit")
    # The child's references in the order sent; diffusers labels them as `presentation` does.
    entries = [clip(entry["sound"]) if entry["kind"] == "video" else object() for entry in payload["references"]]
    fields = {} if sound is None else {"source_has_audio": sound}

    labels, notes = plan_labels(CAPABILITIES, **fields)
    assert labels == written(0, entries)
    assert bool(notes) is (sound is None)


@pytest.mark.parametrize("painted", [1, 3])
def test_a_remake_plan_names_its_painted_frames_as_the_worker_does(painted):
    from studio.l1_entities.lora import Lora
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import offer

    remake = Lora("remake", "Remake", modes=("edit",), keyframes=(1, 4), pictures=False)
    tables = LoraFiles((LoraFile(remake, "remake.safetensors", transformer="fl2va"),), max_loras=1)

    record = offer(tables, CAPABILITIES)
    labels, notes = plan_labels(
        record, picture_count=0, reference_count=painted, loras=[{"id": "remake", "strength": 1.0}]
    )
    shown = references.remake_segments([0.25], painted, "p")

    assert (labels, notes) == ([piece.rstrip(": ") for piece in shown if LABEL.fullmatch(piece.rstrip(": "))], ())


def test_a_remake_plan_checks_the_source_sound_it_is_sent_though_its_runtime_drops_the_sound():
    from studio.l1_entities.errors import InvalidJob
    from studio.l1_entities.lora import Lora
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import offer

    remake = Lora("remake", "Remake", modes=("edit",), keyframes=(1, 4), pictures=False)
    record = offer(LoraFiles((LoraFile(remake, "remake.safetensors", transformer="fl2va"),), max_loras=1), CAPABILITIES)
    picks = {"picture_count": 0, "reference_count": 1, "loras": [{"id": "remake", "strength": 1.0}]}

    with pytest.raises(InvalidJob, match="source_has_audio must be a boolean"):
        plan_labels(record, source_has_audio="yes", **picks)
    assert plan_labels(record, source_has_audio=True, **picks) == (["<Video 1>", "<Picture 1>"], ())


def one_request_body():
    """A picture, a clip with its sound and a reference track: one body for the plan and the run."""
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (32, 24)).save(buffer, format="PNG")
    picture = {"kind": "picture", "name": "cast.png", "image": base64.b64encode(buffer.getvalue()).decode()}
    mp4 = base64.b64encode(b"\x00\x00\x00\x18ftypmp42").decode()
    wav = base64.b64encode(b"RIFF\x24\x00\x00\x00WAVEfmt ").decode()
    return {
        "prompt": "p",
        "width": 512,
        "height": 288,
        "num_frames": 73,
        "frame_rate": 24,
        "seed": 1,
        "references": [picture, {"kind": "video", "name": "walk.mp4", "data": mp4, "with_sound": True}],
        "audio": {"name": "voice.wav", "data": wav, "role": "reference"},
    }


def test_one_request_gets_the_same_labels_from_the_plan_and_from_the_runtime_writer():
    # The same body goes to the plan and to the run. The run's references reach the child in the
    # order clip_payload sends them, and the MLX writer labels that list; the CUDA child's writer
    # labels it in test_child_remake.
    from studio.l3_interface_adapters.controllers.video_controller import plan_request, video_job
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        clip_payload,
    )

    body = one_request_body()
    sent = clip_payload(video_job(body, CAPABILITIES))["references"]
    shown = [
        clip(entry["sound"])
        if entry["kind"] == "video"
        else Sound(np.zeros((2, 10), np.float32))
        if entry["kind"] == "audio"
        else object()
        for entry in sent
    ]
    plan = plan_request(body, CAPABILITIES.backend_id, CAPABILITIES)
    labels = [label for item in plan.reference_labels for label in item.labels]

    assert labels == written(0, shown)
    assert labels == ["<Picture 1>", "<Audio 1>", "<Video 1>", "<Audio 2>"]


@pytest.mark.parametrize("keyframes", [0, 2])
def test_an_mlx_edit_with_keyframes_clips_and_sounds_names_each_as_the_worker_does(keyframes):
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    listed = [{"kind": "video", "name": "c.mp4", "with_sound": True}, {"kind": "audio", "name": "s.wav"}]
    labels, notes = plan_labels(CAPABILITIES, source_has_audio=True, reference_count=keyframes, references=listed)
    # The worker sends the source first, then the picture, the clip and the sound, and the encoder
    # shows the keyframes before them all. Each kind counts on its own, so every input keeps its label.
    shown = written(keyframes, [clip(True), object(), clip(True), Sound(np.zeros((2, 10), np.float32))])

    assert sorted(labels) == sorted(shown) and notes == (budget_note(),)
    # Each input keeps the label the encoder gives it: the source first, the keyframes from
    # <Picture 1>, the picture after them, then the clip and the sound.
    assert labels == [
        "<Audio 1>",
        "<Video 1>",
        *[f"<Picture {n + 1}>" for n in range(keyframes)],
        f"<Picture {keyframes + 1}>",
        "<Audio 2>",
        "<Video 2>",
        "<Audio 3>",
    ]


def test_a_lora_without_pictures_makes_a_roleless_track_the_soundtrack():
    # Generate names a reference as its default (decision D3), and a reference needs a picture.
    # A LoRA that takes the pictures away leaves only the drive a track can serve.
    from studio.l1_entities.lora import Lora, LoraUse
    from studio.l1_entities.video_capabilities import DRIVE
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import offer

    style = Lora("style", "Style", modes=("generate",), pictures=False)
    record = offer(LoraFiles((LoraFile(style, "style.safetensors", transformer="fl2va"),), max_loras=1), CAPABILITIES)

    mode = record.with_loras(record.mode("generate"), (LoraUse("style", 1.0),))

    assert (mode.default_audio_role, mode.reference_audio) == (DRIVE, False)
