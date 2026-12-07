import base64
import contextlib
import io
import json
import pathlib
import sys
import tracemalloc
import types
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5 import ltx25_cuda_child as child
from studio.l3_interface_adapters.gateways.video.shared.capabilities import SHAPES


class EmptyModule:
    def __init__(self):
        self.compiled = []

    def parameters(self):
        return []

    def compile_repeated_blocks(self, **options):
        self.compiled.append(options)

    def enable_tiling(self):
        self.tiled = True

    def buffers(self):
        return []


class FakePipe:
    def __init__(self):
        self.transformer: object = EmptyModule()
        self.text_encoder = EmptyModule()
        self.connectors = EmptyModule()
        self.vae = EmptyModule()
        self.vocoder = SimpleNamespace(config=SimpleNamespace(output_sampling_rate=48000))
        self.audio_vae = SimpleNamespace(config=SimpleNamespace(sample_rate=16000), device=None, dtype=None)
        self.device = None
        self.calls = []
        self.components = {
            "transformer": self.transformer,
            "text_encoder": self.text_encoder,
            "connectors": self.connectors,
            "vae": self.vae,
            "scheduler": SimpleNamespace(),
        }

    def to(self, device):
        self.device = device
        return self

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        callback = kwargs.get("callback_on_step_end")
        if callback is not None:
            for index in range(child.DISTILLED_STEPS):
                callback(self, index, None, {})
        return ([[np.zeros((2, 2, 3), dtype=np.uint8)]], np.zeros((1, 2, 2000)), None, None)


def fake_world(monkeypatch, pipe, available=True):
    torch = types.ModuleType("torch")
    monkeypatch.setattr(torch, "bfloat16", "bfloat16", raising=False)
    monkeypatch.setattr(
        torch,
        "cuda",
        SimpleNamespace(is_available=lambda: available, synchronize=Mock(), empty_cache=Mock()),
        raising=False,
    )
    monkeypatch.setattr(
        torch, "Generator", lambda device=None: SimpleNamespace(manual_seed=lambda seed: seed), raising=False
    )
    monkeypatch.setattr(torch, "from_numpy", lambda array: array, raising=False)
    monkeypatch.setattr(torch, "_dynamo", SimpleNamespace(config=SimpleNamespace(recompile_limit=8)), raising=False)
    monkeypatch.setitem(sys.modules, "torch", torch)

    diffusers = types.ModuleType("diffusers")

    class Condition:
        def __init__(self, frames, index, strength):
            self.frames, self.index, self.strength = frames, index, strength

    ltx2 = types.ModuleType("diffusers.pipelines.ltx2")
    monkeypatch.setattr(ltx2, "LTX2VideoCondition", Condition, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.pipelines", types.ModuleType("diffusers.pipelines"))
    monkeypatch.setitem(sys.modules, "diffusers.pipelines.ltx2", ltx2)
    monkeypatch.setattr(
        diffusers, "LTX2DFRPipeline", SimpleNamespace(from_pretrained=lambda model, **kwargs: pipe), raising=False
    )
    monkeypatch.setitem(sys.modules, "diffusers", diffusers)

    encoder = types.ModuleType("diffusers.utils.export_utils")

    def encode_video(frames, rate, output_path, *, audio, audio_sample_rate):
        pathlib.Path(output_path).write_bytes(b"mp4-bytes")

    monkeypatch.setattr(encoder, "encode_video", encode_video, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.utils", types.ModuleType("diffusers.utils"))
    monkeypatch.setitem(sys.modules, "diffusers.utils.export_utils", encoder)


def test_prepare_environment_sets_ptxas_only_when_present(monkeypatch, tmp_path):
    ptxas = tmp_path / "ptxas"
    ptxas.write_text("")
    monkeypatch.setattr(child, "PTXAS", ptxas)
    monkeypatch.delenv("TRITON_PTXAS_PATH", raising=False)
    monkeypatch.delenv("HF_HUB_DISABLE_XET", raising=False)
    child.prepare_environment()
    assert child.os.environ["TRITON_PTXAS_PATH"] == str(ptxas)
    assert child.os.environ["HF_HUB_DISABLE_XET"] == "1"

    monkeypatch.setattr(child, "PTXAS", tmp_path / "absent")
    monkeypatch.delenv("TRITON_PTXAS_PATH", raising=False)
    child.prepare_environment()
    assert "TRITON_PTXAS_PATH" not in child.os.environ


def test_move_by_way_of_memory_clones_a_group_once_and_lands_it():
    """One round trip per group of aliased weights, and the aliases keep sharing it."""

    class Tensor:
        def __init__(self):
            self.clones = 0
            self.device = None

        def clone(self):
            self.clones += 1
            return Tensor()

        def to(self, device):
            self.device = device
            return self

        def data_ptr(self):
            return id(self)

    shared = Tensor()
    a, b = SimpleNamespace(data=shared), SimpleNamespace(data=shared)

    child.move_by_way_of_memory(SimpleNamespace(parameters=lambda: [a, b], buffers=lambda: []))

    assert shared.clones == 1
    assert a.data is b.data
    assert a.data.device == "cuda"


def test_install_adapter_reads_the_file_through_memory_and_installs_the_state_dict(monkeypatch, tmp_path):
    weight = tmp_path / "adapter.safetensors"
    weight.write_bytes(b"tensor bytes")
    read = []
    torch_stub = SimpleNamespace(load=lambda data: read.append(data) or {"transformer.lora_A": "tensor"})
    monkeypatch.setitem(sys.modules, "safetensors", types.ModuleType("safetensors"))
    monkeypatch.setitem(sys.modules, "safetensors.torch", torch_stub)
    editor = Mock()

    child.install_adapter(editor, weight, "edit")

    assert read == [b"tensor bytes"]
    editor.load_lora_weights.assert_called_once_with({"transformer.lora_A": "tensor"}, adapter_name="edit")


def test_load_materializes_and_moves_to_the_device(monkeypatch, capsys):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    assert child.load("me/pack") is pipe
    assert pipe.device == "cuda"
    assert "loaded me/pack" in capsys.readouterr().err


def test_load_compiles_the_repeated_transformer_block_once(monkeypatch):
    """Eager, the transformer took 60.4 s of a 768 x 768, 97-frame clip; compiled, 43.0 s."""
    pipe = FakePipe()
    transformer = EmptyModule()
    pipe.transformer = transformer
    fake_world(monkeypatch, pipe)

    child.load("me/pack")

    assert transformer.compiled == [{"fullgraph": False, "dynamic": False}]


def test_load_lets_every_canvas_and_length_the_page_offers_stay_compiled(monkeypatch):
    """Dynamo's default of 8 graphs ran the tenth canvas and length of a session eager."""
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)

    child.load("me/pack")

    pixel_counts = {shape.width * shape.height for shape in SHAPES}
    lengths = 3  # 5, 10 and 15 seconds
    assert sys.modules["torch"]._dynamo.config.recompile_limit >= len(pixel_counts) * lengths


def test_load_decodes_the_clip_in_tiles(monkeypatch):
    """Whole, the decode of a 768 x 768, 361-frame clip took the DGX Spark to 5 GiB free; in
    tiles it finished with 14 GiB free, and a 121-frame clip decoded in 4.4 s against 5.1 s.
    The frames differ by 45.3 dB PSNR, only where the tiles overlap."""
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)

    child.load("me/pack")

    assert pipe.vae.tiled is True


def test_load_sends_each_weight_through_memory_first(monkeypatch):
    log = []

    class Tensor:
        def clone(self):
            log.append("clone")
            return self

        def to(self, device):
            log.append(f"to {device}")
            return self

        def data_ptr(self):
            return 1

    pipe = FakePipe()
    moved = SimpleNamespace(
        parameters=lambda: [SimpleNamespace(data=Tensor())],
        buffers=lambda: [],
        compile_repeated_blocks=lambda **options: None,
    )
    pipe.transformer = moved
    pipe.components["transformer"] = moved
    fake_world(monkeypatch, pipe)

    child.load("me/pack")

    assert log == ["clone", "to cuda"]


def test_a_run_reports_steps_and_returns_an_mp4(monkeypatch, capsys):
    fake_world(monkeypatch, FakePipe())
    reply = child.run(
        FakePipe(), {"prompt": "a fox", "width": 768, "height": 512, "frames": 97, "frame_rate": 24, "seed": 1}
    )
    assert reply["mp4"] == "bXA0LWJ5dGVz"
    assert (reply["width"], reply["height"], reply["frames"]) == (768, 512, 1)
    assert reply["steps"] == child.DISTILLED_STEPS


def test_main_refuses_a_host_without_cuda(monkeypatch, capsys):
    fake_world(monkeypatch, FakePipe(), available=False)
    monkeypatch.setattr(sys, "argv", ["child"])
    assert child.main() == 2
    assert "CUDA is not available" in capsys.readouterr().err


def test_main_answers_each_line_and_survives_a_failed_job(monkeypatch, capsys):
    fake_world(monkeypatch, FakePipe())
    monkeypatch.setattr(sys, "argv", ["child"])
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            "\n".join(
                [
                    json.dumps({"prompt": "a fox", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "seed": 1}),
                    "",
                    json.dumps({"seed": 1}),
                ]
            )
        ),
    )
    assert child.main() == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert "mp4" in lines[0]
    assert lines[1]["error"].startswith("KeyError")
    # Each job hands its cached memory back, the failed one too: a long clip keeps about
    # 21 GiB in PyTorch's cache, and the next clip starts that much closer to the limit.
    assert sys.modules["torch"].cuda.empty_cache.call_count == 2


def test_the_script_enters_through_its_main_guard(monkeypatch):
    import runpy

    monkeypatch.setattr(sys, "argv", ["child", "--help"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(child.__file__, run_name="__main__")
    assert exited.value.code == 0


def test_an_enhanced_run_passes_the_flag_and_a_flat_frame_list(monkeypatch):
    class Enhanced(FakePipe):
        def __call__(self, **kwargs):
            self.calls.append(kwargs)
            kwargs["callback_on_step_end"](self, 1, None, {})
            return ([np.zeros((2, 2, 3), dtype=np.uint8)], np.zeros((1, 2, 2000)), None, None)

    pipe = Enhanced()
    fake_world(monkeypatch, pipe)
    reply = child.run(
        pipe, {"prompt": "a fox", "width": 8, "height": 8, "frames": 1, "frame_rate": 24, "seed": 1, "enhance": True}
    )
    assert pipe.calls[0]["enable_prompt_enhancement"] is True
    assert reply["frames"] == 1


def test_load_skips_a_component_the_pipeline_does_not_carry(monkeypatch):
    pipe = FakePipe()
    del pipe.connectors
    fake_world(monkeypatch, pipe)
    assert child.load("me/pack") is pipe
    assert pipe.device == "cuda"


def test_unpack_handles_an_array_and_a_nested_list():
    import numpy as np

    array = np.zeros((1, 3, 4, 4, 3), dtype=np.uint8)
    assert child.unpack(array).shape == (3, 4, 4, 3)
    assert len(child.unpack([np.zeros((2, 2, 3))])) == 1
    nested = [[np.zeros((2, 2, 3)), np.zeros((2, 2, 3))]]
    assert len(child.unpack(nested)) == 2
    assert len(child.unpack(np.zeros((3, 4, 4, 3), dtype=np.uint8))) == 3


def test_local_snapshot_prefers_the_cached_directory(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    root = tmp_path / "models--me--pack"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("abc123")
    (root / "snapshots" / "abc123").mkdir(parents=True)

    assert child.local_snapshot("me/pack") == str(root / "snapshots" / "abc123")


def test_local_snapshot_keeps_an_id_that_is_not_cached(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    assert child.local_snapshot("me/pack") == "me/pack"


def test_local_snapshot_keeps_an_id_whose_snapshot_is_gone(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    root = tmp_path / "models--me--pack"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("abc123")

    assert child.local_snapshot("me/pack") == "me/pack"


def png():
    import base64

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_a_keyframe_becomes_a_pipeline_condition(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)

    child.run(
        pipe,
        {
            "prompt": "a fox",
            "width": 768,
            "height": 512,
            "frames": 97,
            "frame_rate": 24,
            "seed": 1,
            "references": [{"png_base64": png(), "frame_index": 0, "strength": 0.8}],
        },
    )

    condition = pipe.calls[-1]["conditions"][0]
    assert (condition.index, condition.strength) == (0, 0.8)
    assert (condition.frames.size, condition.frames.mode) == ((4, 3), "RGB")


def test_a_run_without_keyframes_sends_no_conditions(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)

    child.run(pipe, {"prompt": "a fox", "width": 768, "height": 512, "frames": 97, "frame_rate": 24, "seed": 1})

    assert "conditions" not in pipe.calls[-1]


def test_a_track_is_frozen_audio_conditioning_and_keeps_its_own_sound(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    latents = object()
    decoded = []

    def decode(encoded, rate, limit):
        decoded.append((rate, limit))
        return np.full((2, limit), 0.25, dtype=np.float32)

    monkeypatch.setattr(child, "decode_track", decode)
    monkeypatch.setattr(child, "encode_track", lambda pipe, waveform: latents)
    encoder = Mock(return_value=b"mp4")
    monkeypatch.setattr(child, "encode", encoder)

    child.run(
        pipe,
        {
            "prompt": "a fox",
            "width": 8,
            "height": 8,
            "frames": 121,
            "frame_rate": 24,
            "seed": 1,
            "audio": "d2F2",
        },
    )

    assert pipe.calls[-1]["audio_latents"] is latents
    assert pipe.calls[-1]["freeze_audio"] is True
    assert [rate for rate, _ in decoded] == [16000, 48000]
    _, rate, audio, sample_rate = encoder.call_args.args
    assert (rate, sample_rate) == (24, 48000)
    assert audio.shape == (2, 242000)


def test_decode_track_trims_at_the_limit(monkeypatch):
    class Resampler:
        def __init__(self, **options):
            self.options = options

        def resample(self, frame):
            if frame is None:
                return []
            return [SimpleNamespace(to_ndarray=lambda: np.full((2, 4000), 0.5, dtype=np.float32))]

    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def decode(self, audio):
            return iter([object(), object(), object()])

    av = SimpleNamespace(open=lambda buffer: Container(), AudioResampler=Resampler)
    monkeypatch.setitem(sys.modules, "av", av)

    samples = child.decode_track(base64.b64encode(b"wav").decode(), 16000, 6000)

    assert samples.shape == (2, 6000)
    assert samples.dtype == np.float32


def test_decode_track_flushes_the_resampler_at_the_end(monkeypatch):
    flushed = []

    class Resampler:
        def __init__(self, **options):
            self.options = options

        def resample(self, frame):
            if frame is None:
                flushed.append(True)
                return []
            return [SimpleNamespace(to_ndarray=lambda: np.full((2, 100), 0.5, dtype=np.float32))]

    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def decode(self, audio):
            return iter([object()])

    av = SimpleNamespace(open=lambda buffer: Container(), AudioResampler=Resampler)
    monkeypatch.setitem(sys.modules, "av", av)

    samples = child.decode_track(base64.b64encode(b"wav").decode(), 16000, 6000)

    assert samples.shape == (2, 100)
    assert flushed == [True]


def test_decode_track_refuses_a_source_with_no_sound(monkeypatch):
    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def decode(self, audio):
            return iter([])

    class Resampler:
        def __init__(self, **options):
            pass

        def resample(self, frame):
            return []

    av = SimpleNamespace(open=lambda buffer: Container(), AudioResampler=Resampler)
    monkeypatch.setitem(sys.modules, "av", av)

    with pytest.raises(ValueError, match="no sound"):
        child.decode_track(base64.b64encode(b"wav").decode(), 16000, 6000)


def test_a_source_whose_audio_stream_holds_no_sound_has_no_track(monkeypatch):
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(open=lambda buffer: clip_container(["stereo"])))
    monkeypatch.setattr(child, "decoded_samples", Mock(return_value=None))

    assert child.source_track("bXA0", 48000, 100) is None


@pytest.mark.parametrize("samples", [320, 512])
def test_waveform_to_mel_rejects_short_tracks_before_reflection_padding(monkeypatch, samples):
    class Config(dict):
        __getattr__ = dict.__getitem__

    transform = Mock(side_effect=RuntimeError("Reflection padding exceeds the track length"))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(hann_window="hann"))
    monkeypatch.setitem(
        sys.modules, "torchaudio", SimpleNamespace(transforms=SimpleNamespace(MelSpectrogram=transform))
    )
    config = Config(sample_rate=16000, mel_hop_length=160, mel_bins=64)
    pipe = SimpleNamespace(audio_vae=SimpleNamespace(config=config, device="cpu"))

    with pytest.raises(ValueError, match=r"LTX-2\.5 on CUDA needs at least 513 audio samples at 16000 Hz"):
        child.waveform_to_mel(pipe, np.zeros((2, samples), dtype=np.float32))

    transform.assert_not_called()


def test_waveform_to_mel_uses_the_audio_vaes_settings_at_the_minimum_length(monkeypatch):
    captured = {}
    result = type("Mel", (), {"permute": lambda self, *order: self, "contiguous": lambda self: "log-mel"})()

    class Signal:
        def __getitem__(self, item):
            return self

        def to(self, device=None):
            captured["signal_device"] = device
            return self

    class Transform:
        def __init__(self, **options):
            captured.update(options)

        def to(self, device):
            captured["device"] = device
            return self

        def __call__(self, signal):
            return result

    class Config(dict):
        __getattr__ = dict.__getitem__

    torch = SimpleNamespace(
        from_numpy=lambda array: Signal(),
        clamp=lambda value, min: value,
        log=lambda value: value,
        hann_window="hann",
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    torchaudio = SimpleNamespace(transforms=SimpleNamespace(MelSpectrogram=Transform))
    monkeypatch.setitem(sys.modules, "torchaudio", torchaudio)

    config = Config(sample_rate=16000, mel_hop_length=160, mel_bins=64)
    pipe = SimpleNamespace(audio_vae=SimpleNamespace(config=config, device="cuda"))

    assert child.waveform_to_mel(pipe, np.zeros((2, 513), dtype=np.float32)) == "log-mel"
    assert (captured["sample_rate"], captured["n_fft"], captured["hop_length"]) == (16000, 1024, 160)
    assert (captured["n_mels"], captured["f_max"], captured["device"], captured["signal_device"]) == (
        64,
        8000.0,
        "cuda",
        "cuda",
    )


def test_encode_track_returns_the_latent_mean(monkeypatch):
    class Mel:
        def to(self, dtype=None):
            self.dtype = dtype
            return self

    class VAE:
        dtype = "bfloat16"

        def encode(self, mel):
            assert mel.dtype == "bfloat16"
            return SimpleNamespace(latent_dist=SimpleNamespace(mean="latents"))

    torch = SimpleNamespace(no_grad=contextlib.nullcontext)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(child, "waveform_to_mel", lambda pipe, waveform: Mel())

    assert child.encode_track(SimpleNamespace(audio_vae=VAE()), np.zeros((2, 10), dtype=np.float32)) == "latents"


@pytest.mark.parametrize("include_audio", [True, False])
def test_a_controller_job_preserves_audio_through_serialization_and_encoding(monkeypatch, include_audio):
    from studio.l3_interface_adapters.controllers.video_controller import video_job
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.capabilities import ltx25_cuda_capabilities
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_backend_gateway import clip_payload

    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    encoder = Mock(return_value=b"mp4")
    monkeypatch.setattr(child, "encode", encoder)
    request = video_job(
        {
            "prompt": "The river is quiet.",
            "width": 768,
            "height": 512,
            "num_frames": 97,
            "frame_rate": 24,
            "seed": 19,
            "include_audio": include_audio,
        },
        ltx25_cuda_capabilities(),
    )

    child.run(pipe, json.loads(json.dumps(clip_payload(request))))

    _, rate, audio, sample_rate = encoder.call_args.args
    assert rate == 24
    if include_audio:
        np.testing.assert_array_equal(audio, np.zeros((2, 2000)))
        assert sample_rate == 48000
    else:
        assert audio is None
        assert sample_rate is None


def test_missing_generated_audio_fails_instead_of_returning_a_silent_clip(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    monkeypatch.setattr(FakePipe, "__call__", lambda *args, **kwargs: ([np.zeros((2, 2, 3))], None, None, None))

    with pytest.raises(ValueError, match="returned no audio"):
        child.run(pipe, {"prompt": "a fox", "width": 8, "height": 8, "seed": 1})


@pytest.mark.parametrize("failure", [False, True])
def test_encode_forwards_both_streams_and_removes_scratch_files(monkeypatch, tmp_path, failure):
    module = types.ModuleType("diffusers.utils.export_utils")
    calls = []

    def encode_video(frames, rate, output_path, *, audio, audio_sample_rate):
        calls.append((np.concatenate(list(frames)), rate, pathlib.Path(output_path), audio, audio_sample_rate))
        pathlib.Path(output_path).write_bytes(b"encoded")
        if failure:
            raise RuntimeError("encoder failed")

    monkeypatch.setattr(module, "encode_video", encode_video, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.utils", types.ModuleType("diffusers.utils"))
    monkeypatch.setitem(sys.modules, "diffusers.utils.export_utils", module)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda frame: frame))
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    frames = np.zeros((3, 8, 8, 3), dtype=np.float32)
    audio = np.zeros((2, 6000), dtype=np.float32)

    if failure:
        with pytest.raises(RuntimeError, match="encoder failed"):
            child.encode(frames, 24, audio, 48000)
    else:
        assert child.encode(frames, 24, audio, 48000) == b"encoded"

    actual_frames, rate, target, actual_audio, audio_sample_rate = calls[0]
    np.testing.assert_array_equal(actual_frames, frames)
    assert (rate, audio_sample_rate) == (24, 48000)
    assert actual_audio is audio
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("values", [[0.0, 0.5, 1.0], [0, 1, 0]])
def test_video_chunks_keep_exporter_rounding_without_clip_sized_copies(monkeypatch, values):
    frames = np.tile(np.asarray(values), (97, 64, 64, 1))
    expected = (frames * 255).round().astype("uint8")
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda frame: frame))
    tracemalloc.start()
    chunks = child.video_chunks(frames)
    assert not isinstance(chunks, np.ndarray)
    for index, frame in enumerate(chunks):
        np.testing.assert_array_equal(frame, expected[index : index + 1])
        assert frame.nbytes == expected[0].nbytes
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < frames.nbytes // 2


@pytest.mark.parametrize("value", [-0.1, 1.1, float("nan")])
def test_video_chunks_leave_exporter_fallback_unchanged(value):
    frames = np.array([[[[value, 0.0, 1.0]]]])
    assert child.video_chunks(frames) is frames


def test_video_chunks_leave_empty_input_to_exporter():
    frames = np.empty((0, 8, 8, 3))
    assert child.video_chunks(frames) is frames


class FakeEnhancer(EmptyModule):
    def __init__(self):
        super().__init__()
        self.generation_config = SimpleNamespace(cache_implementation=None)


class EnhancingPipe(FakePipe):
    """A pipeline that carries the checkpoint's prompt enhancer."""

    def __init__(self, answer="Longer."):
        super().__init__()
        self.prompt_enhancer = FakeEnhancer()
        self.components["prompt_enhancer"] = self.prompt_enhancer
        self.enhance_prompt = Mock(return_value=[answer])


def fake_quantizer(monkeypatch):
    """torchao's NVFP4 entry points, recording what each call quantizes."""
    quantized = []
    quantization = types.ModuleType("torchao.quantization")
    monkeypatch.setattr(
        quantization,
        "quantize_",
        lambda module, config, filter_fn: quantized.append((module, config, filter_fn)),
        raising=False,
    )
    formats = types.ModuleType("torchao.prototype.mx_formats")
    monkeypatch.setattr(formats, "NVFP4DynamicActivationNVFP4WeightConfig", lambda: "nvfp4", raising=False)
    monkeypatch.setitem(sys.modules, "torchao", types.ModuleType("torchao"))
    monkeypatch.setitem(sys.modules, "torchao.quantization", quantization)
    monkeypatch.setitem(sys.modules, "torchao.prototype", types.ModuleType("torchao.prototype"))
    monkeypatch.setitem(sys.modules, "torchao.prototype.mx_formats", formats)
    return quantized


def test_load_holds_the_enhancer_in_nvfp4_with_a_static_cache(monkeypatch):
    """Measured on the DGX Spark: 23.8 tokens/s eager, 60.0 with a static cache, 33.7 at bf16."""
    pipe = EnhancingPipe()
    fake_world(monkeypatch, pipe)
    quantized = fake_quantizer(monkeypatch)

    child.load("me/pack")

    assert [(module, config) for module, config, _ in quantized] == [(pipe.prompt_enhancer, "nvfp4")]
    assert pipe.prompt_enhancer.generation_config.cache_implementation == "static"


def test_only_the_enhancers_language_layers_take_nvfp4(monkeypatch):
    class Linear:
        pass

    torch = types.ModuleType("torch")
    monkeypatch.setattr(torch, "nn", SimpleNamespace(Linear=Linear), raising=False)
    monkeypatch.setitem(sys.modules, "torch", torch)

    assert child.enhancer_linear(Linear(), "model.language_model.layers.0.self_attn.q_proj")
    assert not child.enhancer_linear(Linear(), "model.vision_tower.encoder.layers.0.mlp")
    assert not child.enhancer_linear(Linear(), "model.audio_tower.layers.0.mlp")
    assert not child.enhancer_linear(Linear(), "lm_head")
    assert not child.enhancer_linear(object(), "model.language_model.norm")


def test_load_leaves_a_pipeline_without_an_enhancer_alone(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    quantized = fake_quantizer(monkeypatch)

    child.load("me/pack")

    assert quantized == []


def fake_prompts(monkeypatch):
    utils = types.ModuleType("diffusers.pipelines.ltx2.utils")
    monkeypatch.setattr(utils, "LTX2_5_T2V_DEFAULT_SYSTEM_PROMPT", "t2v", raising=False)
    monkeypatch.setattr(utils, "LTX2_5_I2V_DEFAULT_SYSTEM_PROMPT", "i2v", raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.pipelines.ltx2.utils", utils)


def test_a_rewrite_asks_the_enhancer_with_the_text_to_video_instructions(monkeypatch):
    pipe = EnhancingPipe("A fox runs through snow.")
    fake_world(monkeypatch, pipe)
    fake_prompts(monkeypatch)

    assert child.rewrite(pipe, {"task": "rewrite", "prompt": "a fox"}) == {"text": "A fox runs through snow."}
    pipe.enhance_prompt.assert_called_once_with("a fox", "t2v", image=None)


def test_a_rewrite_with_a_keyframe_reads_the_first_one_with_the_image_instructions(monkeypatch):
    from PIL import Image

    def png(colour):
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), colour).save(buffer, format="PNG")
        import base64

        return base64.b64encode(buffer.getvalue()).decode("ascii")

    pipe = EnhancingPipe("A red frame.")
    fake_world(monkeypatch, pipe)
    fake_prompts(monkeypatch)

    child.rewrite(pipe, {"task": "rewrite", "prompt": "go", "references": [png("red"), png("blue")]})

    (prompt, system), options = pipe.enhance_prompt.call_args
    assert (prompt, system) == ("go", "i2v")
    assert options["image"].getpixel((0, 0)) == (255, 0, 0)


def test_main_sends_a_rewrite_to_the_enhancer_and_a_clip_to_the_pipeline(monkeypatch, capsys):
    pipe = EnhancingPipe("Longer.")
    fake_world(monkeypatch, pipe)
    fake_quantizer(monkeypatch)
    fake_prompts(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["child"])
    clip = {"prompt": "a fox", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "seed": 1}
    lines = [{"task": "rewrite", "prompt": "a fox", "request_id": "r1"}, clip]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(json.dumps(line) for line in lines)))

    assert child.main() == 0

    answers = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert answers[0] == {"text": "Longer.", "request_id": "r1"}
    assert "mp4" in answers[1]


def edit_source(monkeypatch, timestamps, *, duration=1, rate=24, has_video=True):
    from fractions import Fraction

    from PIL import Image

    time_base = Fraction(1, rate)
    seen = []

    def decode(video):
        assert video == 0
        for index, timestamp in enumerate(timestamps):
            seen.append(index)
            yield SimpleNamespace(
                pts=timestamp,
                duration=duration,
                time_base=time_base,
                to_image=lambda index=index: Image.new("RGB", (8, 6), (index, 0, 0)),
            )

    def open_clip(buffer, **options):
        assert buffer.read() == b"mp4"
        streams = SimpleNamespace(video=[SimpleNamespace(average_rate=rate)] if has_video else [])
        return contextlib.nullcontext(SimpleNamespace(streams=streams, decode=decode))

    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(open=open_clip))
    return seen


@pytest.mark.parametrize(
    ("timestamps", "source_rate", "expected"),
    [
        (range(10, 60), 48, [0, 2, 4, 6, 8, 10, 12, 14, 16]),
        (range(10, 60), 12, [0, 0, 1, 1, 2, 2, 3, 3, 4]),
        ([10, 11, 12, 16, 17, 18, 19], 24, [0, 1, 2, 2, 2, 2, 3, 4, 5]),
        ([None] * 12, 24, list(range(9))),
    ],
)
def test_edit_frames_samples_source_time_on_the_target_grid(monkeypatch, timestamps, source_rate, expected):
    seen = edit_source(monkeypatch, timestamps, rate=source_rate)
    frames = child.edit_frames("bXA0", 4, 4, 9, 24)
    assert [picture.getpixel((0, 0))[0] for picture in frames] == expected
    assert all(picture.size == (4, 4) for picture in frames)
    assert seen[-1] <= expected[-1] + 1


@pytest.mark.parametrize("has_video", [True, False])
def test_edit_frames_rejects_a_source_without_frames(monkeypatch, has_video):
    edit_source(monkeypatch, [], has_video=has_video)
    with pytest.raises(ValueError, match="no video frames"):
        child.edit_frames("bXA0", 4, 4, 17, 24)


def test_short_edit_reference_uses_the_longest_vae_compatible_prefix(monkeypatch):
    edit_source(monkeypatch, range(16))
    frames = child.edit_frames("bXA0", 4, 4, 25, 24)
    assert [frame.getpixel((0, 0))[0] for frame in frames] == list(range(9))


def test_edit_reference_under_nine_target_frames_fails_before_encoding(monkeypatch):
    edit_source(monkeypatch, range(8))
    with pytest.raises(ValueError, match="at least 9"):
        child.edit_frames("bXA0", 4, 4, 25, 24)


def test_edit_resolves_only_the_cached_pinned_day_to_night_weights(monkeypatch):
    from huggingface_hub.errors import LocalEntryNotFoundError

    download = Mock(return_value="/weights/night.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "day-to-night",
        "card": "Day-To-Night",
        "lora_file": "ltx-2.5-22b-ic-lora-day-to-night-0.9.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/night.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Day-To-Night",
        filename=edit["lora_file"],
        revision="efacd584eb2275c1cbf82c3d80093c428d4382cd",
        local_files_only=True,
    )
    download.side_effect = LocalEntryNotFoundError("unavailable")
    with pytest.raises(ValueError, match="Day to night weights"):
        child.edit_weights(edit)
    with pytest.raises(ValueError, match="unsupported"):
        child.edit_weights({**edit, "lora_file": "not-selected-by-studio"})
    with pytest.raises(ValueError, match="unsupported"):
        child.edit_weights({**edit, "adapter": "not-a-real-effect"})
    assert download.call_count == 2


def test_edit_resolves_the_cached_pinned_deblur_weights(monkeypatch):
    download = Mock(return_value="/weights/deblur.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "deblur",
        "card": "Deblur",
        "lora_file": "ltx-2.5-22b-ic-lora-deblur-0.9.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/deblur.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Deblur",
        filename=edit["lora_file"],
        revision="3cb83280c7559fbfd85a499a888f16728f548090",
        local_files_only=True,
    )


def test_edit_resolves_the_cached_pinned_decompression_weights(monkeypatch):
    download = Mock(return_value="/weights/decompression.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "decompression",
        "card": "Decompression",
        "lora_file": "ltx-2.5-22b-ic-lora-decompression-0.9.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/decompression.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Decompression",
        filename=edit["lora_file"],
        revision="34d894589c9ae0e4e62646c8d3e24fe95862a033",
        local_files_only=True,
    )


def test_edit_resolves_the_cached_pinned_restore_weights(monkeypatch):
    download = Mock(return_value="/weights/restore.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "restore",
        "card": "Restore",
        "lora_file": "ltx-2.5-22b-ic-lora-restore-1.0.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/restore.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Restore",
        filename=edit["lora_file"],
        revision="edcc59233ba034620962fd0fd554a37abaf64c23",
        local_files_only=True,
    )


def test_edit_resolves_the_cached_pinned_water_weights(monkeypatch):
    download = Mock(return_value="/weights/water.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "water-simulation",
        "card": "Water-Simulation",
        "lora_file": "ltx-2.5-22b-ic-lora-water-simulation-0.9.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/water.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Water-Simulation",
        filename=edit["lora_file"],
        revision="9e390ae5224c8416dc5e627e445c10fa9fca3ab6",
        local_files_only=True,
    )


@pytest.mark.parametrize("failure", [None, "load", "denoise"])
@pytest.mark.parametrize("adapter,factor", [("day-to-night", 1), ("upscale-2x", 2)])
def test_run_uses_shared_edit_weights_and_unloads_after_success_or_failure(monkeypatch, failure, adapter, factor):
    pipe = FakePipe()
    pipe.components["duration_head"] = EmptyModule()
    fake_world(monkeypatch, pipe)
    night = FakePipe()
    view = Mock(wraps=night, side_effect=RuntimeError("denoise") if failure == "denoise" else None)
    view.load_lora_weights = Mock(side_effect=RuntimeError("load") if failure == "load" else None)
    view.set_adapters = Mock()
    view.unload_lora_weights = Mock()
    factory = Mock(return_value=view)
    monkeypatch.setattr(sys.modules["diffusers"], "LTX2InContextPipeline", factory, raising=False)
    monkeypatch.setitem(
        sys.modules,
        "diffusers.pipelines.ltx2.pipeline_ltx2_ic_lora",
        SimpleNamespace(LTX2ReferenceCondition=lambda **kwargs: SimpleNamespace(**kwargs)),
    )
    monkeypatch.setitem(
        sys.modules, "diffusers.pipelines.ltx2.utils", SimpleNamespace(DISTILLED_SIGMA_VALUES=list(range(8)))
    )
    monkeypatch.setattr(child, "edit_weights", lambda edit: pathlib.Path("/weights/effect.safetensors"))

    def install(editor, weight, name):
        editor.load_lora_weights({"staged": True}, adapter_name=name)

    monkeypatch.setattr(child, "install_adapter", install)
    frames = Mock(return_value=["frame"])
    monkeypatch.setattr(child, "edit_frames", frames)
    job = {"prompt": "a street at night", "width": 768, "height": 448, "frames": 97, "seed": 7}
    edit = {
        "adapter": adapter,
        "card": "Day-To-Night",
        "lora_file": "effect.safetensors",
        "strength": 0.75,
        "clip": "bXA0",
    }
    if failure:
        with pytest.raises(RuntimeError, match=failure):
            child.run(pipe, {**job, "edit": edit})
    else:
        mux = Mock(return_value=b"mp4")
        monkeypatch.setattr(child, "encode", mux)
        result = child.run(pipe, {**job, "edit": edit, "include_audio": False})
        assert mux.call_args.args[2:] == (None, None)
        assert result["steps"] == 8 and result["mp4"]
        args = night.calls[0]
        assert args["reference_conditions"][0].frames == ["frame"]
        assert args["reference_conditions"][0].strength == 1.0
        assert args["sigmas"] == list(range(8))
        assert args["reference_downscale_factor"] == factor
        assert args["guidance_scale"] == args["modality_scale"] == 1.0
        assert args["stg_scale"] == args["audio_stg_scale"] == 0.0
        view.set_adapters.assert_called_once_with("edit", 0.75)
    # The constructor takes the resident tensors as they are: from_pipe would cast them.
    shared = {name: component for name, component in pipe.components.items() if name != "duration_head"}
    factory.assert_called_once_with(**shared)
    view.to.assert_not_called()
    frames.assert_called_once_with("bXA0", 768 // factor, 448 // factor, 97, 24.0)
    view.load_lora_weights.assert_called_once_with({"staged": True}, adapter_name="edit")
    view.unload_lora_weights.assert_called_once_with()
    child.run(pipe, job)
    assert len(pipe.calls) == 1 and "reference_conditions" not in pipe.calls[0]


def test_edit_resolves_the_cached_pinned_upscale_weights(monkeypatch):
    download = Mock(return_value="/weights/upscale.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "upscale-2x",
        "card": "Pixel-Spatial-Upscaler",
        "lora_file": "ltx-2.5-22b-ic-lora-pixel-spatial-upscaler-x2-1.0.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/upscale.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler",
        filename=edit["lora_file"],
        revision="0d85601add8298d431507144d370c9aa00ac7863",
        local_files_only=True,
    )


def test_edit_resolves_the_cached_pinned_clean_plate_weights(monkeypatch):
    download = Mock(return_value="/weights/clean.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "clean-plate",
        "card": "Clean-Plate",
        "lora_file": "ltx-2.5-22b-ic-lora-clean-plate-1.0.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/clean.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Clean-Plate",
        filename=edit["lora_file"],
        revision="87056fa96550168c92f69a4df911a83d8b2e003a",
        local_files_only=True,
    )


def test_edit_resolves_the_cached_pinned_layout_weights(monkeypatch):
    download = Mock(return_value="/weights/layout.safetensors")
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    edit = {
        "adapter": "layout-to-render",
        "card": "Layout-To-Render",
        "lora_file": "ltx-2.5-22b-ic-lora-layout-to-render-1.0.safetensors",
    }
    assert child.edit_weights(edit) == pathlib.Path("/weights/layout.safetensors")
    download.assert_called_once_with(
        repo_id="Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render",
        filename=edit["lora_file"],
        revision="892901ee494ccc0b19b0928c68c12c230fa3a06b",
        local_files_only=True,
    )


def test_layout_receives_the_look_and_clip_without_a_single_stage_editor(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    layout = Mock(return_value=("video", "audio"))
    monkeypatch.setitem(sys.modules, "layout", SimpleNamespace(layout_edit=layout))
    monkeypatch.setattr(child, "edit_weights", lambda edit: pathlib.Path("/weights/layout.safetensors"))
    monkeypatch.setattr(child, "edit_frames", lambda *args: ["frame"])
    edit = {"adapter": "layout-to-render", "clip": "bXA0"}
    arguments = {"width": 1920, "height": 1088, "num_frames": 65, "frame_rate": 24, "conditions": ["look"]}

    assert child.run_edit(pipe, edit, arguments) == ("video", "audio")
    layout.assert_called_once_with(
        pipe,
        edit,
        arguments,
        pathlib.Path("/weights/layout.safetensors"),
        ["frame"],
        child.install_adapter,
        child.move_by_way_of_memory,
    )


def test_layout_progress_includes_the_refinement_steps(monkeypatch):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    messages = Mock()
    monkeypatch.setattr(child, "say", messages)
    monkeypatch.setattr(child, "edit_weights", lambda edit: pathlib.Path("/weights/layout.safetensors"))
    monkeypatch.setattr(child, "edit_frames", lambda *args: ["frame"])
    monkeypatch.setattr(child, "encode", lambda *args: b"mp4")

    def run_layout(pipe, edit, arguments, weight, frames, install, move):
        arguments["callback_on_step_end"](pipe, 10, None, {})
        return ([[np.zeros((2, 2, 3), dtype=np.uint8)]], np.zeros((1, 2, 2000)))

    monkeypatch.setitem(sys.modules, "layout", SimpleNamespace(layout_edit=run_layout))
    monkeypatch.setattr(child, "source_track", lambda *args: None)
    edit = {"adapter": "layout-to-render", "clip": "bXA0"}
    job = {"prompt": "forest", "width": 768, "height": 448, "frames": 97, "seed": 7, "edit": edit}
    assert child.run(pipe, job)["steps"] == 11
    messages.assert_called_once_with("step 11/11")


def test_a_fetch_downloads_every_edit_adapter_and_the_upsampler_at_their_pins(monkeypatch):
    files, snapshots = [], []
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "hf_hub_download", lambda **options: files.append(options), raising=False)
    monkeypatch.setattr(
        hub, "snapshot_download", lambda model, **options: snapshots.append((model, options)), raising=False
    )
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setitem(
        sys.modules,
        "layout",
        SimpleNamespace(UPSAMPLER_REPOSITORY="Lightricks/LTX-2.5-Diffusers", UPSAMPLER_REVISION="upsampler-pin"),
    )

    child.fetch_edit_weights()

    assert len(files) == 8
    assert files[0] == {
        "repo_id": "Lightricks/LTX-2.5-22b-IC-LoRA-Day-To-Night",
        "filename": "ltx-2.5-22b-ic-lora-day-to-night-0.9.safetensors",
        "revision": child.EDIT_EFFECTS["day-to-night"][2],
    }
    assert [options["revision"] for options in files] == [effect[2] for effect in child.EDIT_EFFECTS.values()]
    assert {
        "repo_id": "Lightricks/LTX-2.5-22b-IC-LoRA-Pixel-Spatial-Upscaler",
        "filename": "ltx-2.5-22b-ic-lora-pixel-spatial-upscaler-x2-1.0.safetensors",
        "revision": child.EDIT_EFFECTS["upscale-2x"][2],
    } in files
    # The upsampler comes from the official repository even when another model is configured.
    assert snapshots == [
        ("Lightricks/LTX-2.5-Diffusers", {"revision": "upsampler-pin", "allow_patterns": ["latent_upsampler/*"]})
    ]


def test_main_fetches_the_edit_weights_and_exits_before_loading_a_model(monkeypatch):
    fetched = []
    monkeypatch.setattr(child, "fetch_edit_weights", lambda: fetched.append("fetched"))
    monkeypatch.setattr(child, "load", lambda model: pytest.fail("a fetch loads no model"))
    monkeypatch.setattr(sys, "argv", ["child", "--model", "org/ltx", "--fetch-edit"])

    assert child.main() == 0
    assert fetched == ["fetched"]


def test_the_compile_cache_lives_in_the_users_cache(monkeypatch):
    import importlib

    monkeypatch.delenv("TORCHINDUCTOR_CACHE_DIR", raising=False)

    reloaded = importlib.reload(child)

    assert reloaded.os.environ["TORCHINDUCTOR_CACHE_DIR"] == str(
        pathlib.Path.home() / ".cache" / "open-imagine" / "torchinductor"
    )


def test_a_caller_chosen_compile_cache_is_kept(monkeypatch, tmp_path):
    import importlib

    monkeypatch.setenv("TORCHINDUCTOR_CACHE_DIR", str(tmp_path))

    reloaded = importlib.reload(child)

    assert reloaded.os.environ["TORCHINDUCTOR_CACHE_DIR"] == str(tmp_path)


def test_local_snapshot_takes_the_pinned_snapshot_without_the_hub(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    root = tmp_path / "models--Lightricks--LTX-2.5-Diffusers"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("newer")
    (root / "snapshots" / "newer").mkdir(parents=True)
    (root / "snapshots" / "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3").mkdir(parents=True)

    assert child.local_snapshot("Lightricks/LTX-2.5-Diffusers", "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3") == str(
        root / "snapshots" / "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"
    )


def test_load_downloads_at_the_pin_when_its_snapshot_is_missing(monkeypatch, tmp_path):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    calls = []

    def from_pretrained(model, **kwargs):
        calls.append((model, kwargs.get("revision")))
        return pipe

    monkeypatch.setattr(sys.modules["diffusers"], "LTX2DFRPipeline", SimpleNamespace(from_pretrained=from_pretrained))

    child.load("Lightricks/LTX-2.5-Diffusers", "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3")

    assert calls == [("Lightricks/LTX-2.5-Diffusers", "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3")]


@pytest.mark.parametrize(
    ("arguments", "revision"),
    [
        ([], "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"),
        (["--model", "me/pack"], None),
        (["--model", "me/pack", "--revision", "abc"], "abc"),
    ],
)
def test_main_pins_only_the_released_model(monkeypatch, arguments, revision):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    loaded = []
    monkeypatch.setattr(child, "load", lambda model, *rest: loaded.append((model, rest[-1])) or pipe)
    monkeypatch.setattr(sys, "argv", ["child", *arguments])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    assert child.main() == 0
    assert loaded[0][1] == revision


def clip_container(audio_streams):
    class Container:
        streams = SimpleNamespace(audio=audio_streams)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return Container()


def test_a_source_without_an_audio_stream_has_no_track(monkeypatch):
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(open=lambda buffer: clip_container([])))
    decode = Mock()
    monkeypatch.setattr(child, "decoded_samples", decode)

    assert child.source_track("bXA0", 48000, 100) is None
    decode.assert_not_called()


def test_a_source_with_an_audio_stream_gives_its_first_track(monkeypatch):
    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(open=lambda buffer: clip_container(["stereo"])))
    samples = np.ones((2, 100), dtype=np.float32)
    decode = Mock(return_value=samples)
    monkeypatch.setattr(child, "decoded_samples", decode)

    assert child.source_track("bXA0", 48000, 100) is samples
    decode.assert_called_once_with("bXA0", 48000, 100)


@pytest.mark.parametrize(("available", "length"), [(50, 80), (120, 80), (80, 80)])
def test_a_source_track_is_padded_with_silence_or_cut_to_the_clip(monkeypatch, available, length):
    fake_world(monkeypatch, FakePipe())
    samples = np.full((2, available), 0.5, dtype=np.float32)

    fitted = child.fitted_track(samples, length)

    assert fitted.shape == (2, length)
    kept = min(available, length)
    assert (fitted[:, :kept] == 0.5).all() and (fitted[:, kept:] == 0).all()


def layout_run(monkeypatch, source, include_audio=True, frames=2):
    pipe = FakePipe()
    fake_world(monkeypatch, pipe)
    monkeypatch.setattr(child, "edit_weights", lambda edit: pathlib.Path("/weights/layout.safetensors"))
    monkeypatch.setattr(child, "edit_frames", lambda *args: ["frame"])
    encoder = Mock(return_value=b"mp4")
    monkeypatch.setattr(child, "encode", encoder)
    reads = Mock(return_value=source)
    monkeypatch.setattr(child, "source_track", reads)
    generated = np.full((1, 2, 2000), 0.9)

    def run_layout(pipe, edit, arguments, weight, frames_in, install, move):
        return ([[np.zeros((2, 2, 3), dtype=np.uint8)] * frames], generated)

    monkeypatch.setitem(sys.modules, "layout", SimpleNamespace(layout_edit=run_layout))
    edit = {"adapter": "layout-to-render", "clip": "bXA0"}
    job = {"prompt": "forest", "width": 8, "height": 8, "frames": 97, "frame_rate": 24, "seed": 7, "edit": edit}
    child.run(pipe, {**job, "include_audio": include_audio})
    return reads, encoder


def test_layout_keeps_the_source_track_cut_to_the_frames_it_returned(monkeypatch):
    source = np.full((2, 4 * 48000), 0.25, dtype=np.float32)

    reads, encoder = layout_run(monkeypatch, source, frames=48)

    reads.assert_called_once_with("bXA0", 48000, round(97 / 24 * 48000))
    _, rate, audio, sample_rate = encoder.call_args.args
    assert (rate, sample_rate) == (24, 48000)
    assert audio.shape == (2, 96000)
    assert (audio == 0.25).all()


def test_layout_of_a_silent_source_writes_no_track(monkeypatch):
    _, encoder = layout_run(monkeypatch, None)

    assert encoder.call_args.args[2:] == (None, None)


def test_layout_without_audio_reads_no_source_track(monkeypatch):
    reads, encoder = layout_run(monkeypatch, np.ones((2, 10), dtype=np.float32), include_audio=False)

    reads.assert_not_called()
    assert encoder.call_args.args[2:] == (None, None)
