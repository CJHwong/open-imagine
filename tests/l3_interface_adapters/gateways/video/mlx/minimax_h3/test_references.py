"""The ordered references of H3's ref2va task, against what diffusers e502c0c5 makes of them.

`ref2va_golden.json` holds diffusers' own output for each case, written by
`make_ref2va_golden.py`. The engine's own modules are not in Studio's environment, so `install`
runs against a stand-in for the runner module.
"""

import base64
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import ClassVar

import numpy as np
import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import references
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
