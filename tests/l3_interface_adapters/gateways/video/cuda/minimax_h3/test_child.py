import base64
import io
import json
import sys
import types
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child


def fake_module(name: str, **attributes) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    return module


def png(color=(255, 0, 0), size=(8, 8)) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class Linear:
    def __init__(self, dtype="bfloat16"):
        self.weight = SimpleNamespace(dtype=dtype)


class Module:
    """A component: named submodules, no weights, and a record of the hooks it was given."""

    def __init__(self, layers=None):
        self.layers = layers or {}
        self.hooks = []
        self.lm_head = "head"
        self.model = SimpleNamespace(language_model=SimpleNamespace(layers=list(range(64))))

    def named_modules(self):
        return list(self.layers.items())

    def parameters(self):
        return []

    def buffers(self):
        return []

    def register_forward_pre_hook(self, hook):
        self.hooks.append(hook)


class FakePipe:
    text_encoder_layer = 50
    audio_sampling_rate = 32000
    component_names = (
        "image_processor",
        "text_encoder",
        "tokenizer",
        "vae",
        "audio_vae",
        "transformer_ref",
        "transformer",
    )

    @property
    def min_duration(self):
        return 5.0

    @property
    def max_duration(self):
        return 15.0

    def __init__(self):
        self.components = {}
        self.loads = []
        self.calls = []
        self.sound = "generated sound"

    def load_components(self, names, dtype, device_map):
        self.loads.append(tuple(names))
        for name in names:
            linears = {"block.linear": Linear(), "visual.proj": Linear(), "norm": Linear("float32")}
            self.components[name] = Module(linears if name in child.QUANTIZED else None)

    def update_components(self, **components):
        self.components.update(components)

    def register_components(self, **components):
        self.components.update(components)

    def __getattr__(self, name):
        if name in self.__dict__.get("components", {}):
            return self.components[name]
        raise AttributeError(name)

    def __call__(self, **arguments):
        self.calls.append(arguments)
        for _ in range(arguments["num_inference_steps"] - 1):
            for hook in self.components["transformer"].hooks:
                hook()
        frames = [Image.new("RGB", (arguments["width"], arguments["height"])) for _ in range(arguments["num_frames"])]
        sound = self.sound if hasattr(self.sound, "cpu") else OnDevice(self.sound)
        return {"videos": [frames], "audio": [sound], "sampling_rate": 32000}


class OnDevice:
    """A decoded output left on the device, as diffusers leaves the audio. `cpu` hands back the
    value and records that it was moved."""

    moves: ClassVar[list] = []

    def __init__(self, value):
        self.value = value

    def cpu(self):
        OnDevice.moves.append(self.value)
        return self.value


class Steps(dict):
    """diffusers' `InsertableDict`: a mapping that keeps an order and takes an insert at an index."""

    def insert(self, key, value, index):
        items = list(self.items())
        items.insert(index, (key, value))
        self.clear()
        self.update(items)


class Sequence:
    def __init__(self, *names, **blocks):
        self.sub_blocks = Steps((name, blocks.get(name, object())) for name in names)


class MiniMaxH3ResizeStep:
    """diffusers' `fl2va` resize step: it resolves the keyframes and their anchors from `image`
    and `last_image`."""

    @property
    def inputs(self):
        return [("input", "image"), ("input", "last_image")]

    def __call__(self, components, state):
        pairs = [("first", state.get("image")), ("last", state.get("last_image"))]
        state.set("keyframe_anchors", tuple(anchor for anchor, image in pairs if image is not None))
        state.set("keyframes", [image for _, image in pairs if image is not None])
        return components, state


class BlockBase:
    """`ModularPipelineBlocks`: a block reads and writes its state through these two calls."""

    def get_block_state(self, state):
        return state

    def set_block_state(self, state, block_state):
        state.saved = True


class MiniMaxH3PrepareLayoutStep(BlockBase):
    """diffusers' `t2va` and `fl2va` layout step: one rotary time per row, keyframe blocks after
    the text, each at the text length."""

    @staticmethod
    def build_packed_sequence(tags, frames, height, width, audio, patch, channels, audio_tag, video_tag, anchors=()):
        rows = (height // patch[1]) * (width // patch[2])
        times = np.zeros((len(tags) + len(anchors) * rows, 3))
        for index, anchor in enumerate(anchors):
            if anchor not in ("first", "last"):
                raise ValueError(f"A keyframe anchor must be 'first' or 'last', got {anchor!r}.")
            times[len(tags) + index * rows : len(tags) + (index + 1) * rows, 0] = len(tags) + (
                999 if anchor == "last" else 0
            )
        return times, "tags", "video", "audio", "text", len(anchors) * rows, 0

    @property
    def inputs(self):
        return [("input", "keyframe_anchors")]

    def __call__(self, components, state):
        state.layout = self.build_packed_sequence(*state.layout_arguments)
        return components, state


class Switch:
    """diffusers' `ConditionalPipelineBlocks`: a branch per workflow, picked from the inputs."""

    def __init__(self, keyframe_branch, **branches):
        self.block_trigger_inputs = ["references", "image", "last_image"]
        self.sub_blocks = Steps(branches)
        self.keyframe_branch = keyframe_branch

    def select_block(self, **inputs):
        if inputs.get("references") is not None:
            return "ref2va"
        if inputs.get("image") is not None or inputs.get("last_image") is not None:
            return self.keyframe_branch
        return None


class MiniMaxH3Ref2VAReferenceEncoderStep:
    """diffusers' `ref2va` encoder: one latent per visual reference."""

    @property
    def inputs(self):
        return [("input", "references")]

    def __call__(self, components, state):
        state.set("condition_latents", [f"ref {index}" for index, _ in enumerate(state.get("references") or ())])
        return components, state


class MiniMaxH3Ref2VAPrepareLayoutStep:
    """diffusers' `ref2va` layout step. Its builder names what it was given, so a test reads it."""

    @staticmethod
    def build_ref2va_packed_sequence(tags, references, latents, *rest):
        return ("built", tuple(latents))

    def __call__(self, components, state):
        geometry = (22, 4, 6, 122, (1, 2, 2), 2, 2, 0)
        state.set(
            "packed", self.build_ref2va_packed_sequence(state["tags"], [], state["condition_latents"], [], *geometry)
        )
        return components, state


class Arrays(np.ndarray):
    """A tensor's `.numpy()`, on numpy."""

    def numpy(self):
        return np.asarray(self)


def workflow_blocks():
    """`MiniMaxH3Blocks`' shape: four workflow switches, the last of which holds the three denoise
    sequences, beside steps that hold none."""
    denoise = Switch(
        "fl2va",
        t2va=Sequence(
            "prepare_layout",
            "prepare_latents",
            "set_timesteps",
            "denoise",
            "after_denoise",
            prepare_layout=MiniMaxH3PrepareLayoutStep(),
        ),
        fl2va=Sequence(
            "prepare_layout",
            "prepare_condition_latents",
            "prepare_latents",
            "prepare_latents_fl2va",
            "set_timesteps",
            "denoise",
            "after_denoise",
            prepare_layout=MiniMaxH3PrepareLayoutStep(),
        ),
        ref2va=Sequence(
            "prepare_layout",
            "prepare_latents_ref2va",
            "set_timesteps",
            "denoise",
            "after_denoise",
            prepare_layout=MiniMaxH3Ref2VAPrepareLayoutStep(),
        ),
    )
    return SimpleNamespace(
        sub_blocks=Steps(
            before_encode=Switch("keyframes", ref2va=object(), keyframes=MiniMaxH3ResizeStep()),
            text_encoder=Sequence("encode"),
            text_switch=Switch("fl2va", ref2va=object(), fl2va=object(), t2va=object()),
            vae_encoder=Switch("keyframes", ref2va=MiniMaxH3Ref2VAReferenceEncoderStep(), keyframes=object()),
            denoise=denoise,
            decode=Sequence("video", "audio"),
        )
    )


class NoGrad:
    def __call__(self, function):
        return function

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class VideoDecode(BlockBase):
    """diffusers' video decode step, as far as the skip subclasses it."""

    @property
    def inputs(self):
        return [("input", "latents")]

    def __call__(self, components, state):
        state.decoded = True
        return components, state


def patchify(latents, patch_size):
    return ("rows of", latents, patch_size)


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Every engine package the child imports, faked, and a record of what each was asked."""
    record = SimpleNamespace(quantized=[], encoded=[], downloads=[], pipe=FakePipe(), hub=tmp_path / "hub")

    torch = fake_module(
        "torch",
        bfloat16="bfloat16",
        nn=SimpleNamespace(Linear=Linear, Identity=lambda: "identity"),
        cuda=SimpleNamespace(is_available=lambda: True, synchronize=Mock(), empty_cache=Mock()),
        Generator=lambda: SimpleNamespace(manual_seed=lambda seed: ("generator", seed)),
        from_numpy=lambda array: ("tensor", array.shape),
        no_grad=NoGrad,
    )
    monkeypatch.setitem(sys.modules, "torch", torch)

    mx = fake_module("torchao.prototype.mx_formats", NVFP4DynamicActivationNVFP4WeightConfig=lambda: "nvfp4")
    quantization = fake_module(
        "torchao.quantization", quantize_=lambda layer, config: record.quantized.append((layer, config))
    )
    for name, module in (
        ("torchao", types.ModuleType("torchao")),
        ("torchao.prototype", types.ModuleType("torchao.prototype")),
        ("torchao.prototype.mx_formats", mx),
        ("torchao.quantization", quantization),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    class Blocks:
        def __init__(self):
            self.sub_blocks = workflow_blocks().sub_blocks
            record.blocks = self

        def init_pipeline(self, path):
            record.built = path
            return record.pipe

    diffusers = fake_module("diffusers")
    modular = fake_module(
        "diffusers.modular_pipelines",
        ComponentSpec=lambda name: ("component", name),
        InputParam=lambda name, **settings: ("input", name),
        OutputParam=lambda name: ("output", name),
        ModularPipelineBlocks=BlockBase,
    )
    references = fake_module(
        "diffusers.modular_pipelines.minimax_h3",
        MiniMaxH3Blocks=Blocks,
        MiniMaxH3ImageReference=lambda image: ("picture", image.size),
        MiniMaxH3AudioReference=lambda audio, sample_rate: ("track", audio, sample_rate),
        MiniMaxH3VideoReference=lambda frames, fps, audio, sample_rate: ("clip", frames.shape, fps, audio, sample_rate),
    )

    def encode_video(frames, fps, output_path, audio, audio_sample_rate):
        record.encoded.append((len(frames), fps, audio, audio_sample_rate))
        Path(output_path).write_bytes(b"mp4")

    exporter = fake_module("diffusers.utils.export_utils", encode_video=encode_video)
    # The fake exporter writes no real clip to label; test_clip_colour.py labels real ones.
    monkeypatch.setattr(child, "labelled", lambda data: data)
    layout = fake_module(
        "diffusers.modular_pipelines.minimax_h3.before_denoise",
        _ROPE_FRAME_RESCALE=5.0 / 3.0,
        MiniMaxH3PrepareLayoutStep=MiniMaxH3PrepareLayoutStep,
        patchify_video_latents=patchify,
    )
    encoders = fake_module(
        "diffusers.modular_pipelines.minimax_h3.encoders",
        encode_vae_condition=lambda vae, pixels, mean, std, seed: ("keyframe latent", seed),
    )
    for name, module in (
        ("diffusers.modular_pipelines.minimax_h3.encoders", encoders),
        ("diffusers", diffusers),
        ("diffusers.modular_pipelines", modular),
        ("diffusers.modular_pipelines.minimax_h3", references),
        ("diffusers.modular_pipelines.minimax_h3.before_denoise", layout),
        (
            "diffusers.modular_pipelines.minimax_h3.decoders",
            fake_module("diffusers.modular_pipelines.minimax_h3.decoders", MiniMaxH3VideoDecodeStep=VideoDecode),
        ),
        ("diffusers.utils", types.ModuleType("diffusers.utils")),
        ("diffusers.utils.export_utils", exporter),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    def snapshot_download(model, revision, allow_patterns):
        record.downloads.append((model, revision, tuple(allow_patterns)))
        return "/downloaded"

    hub = fake_module(
        "huggingface_hub",
        constants=SimpleNamespace(HF_HUB_CACHE=str(record.hub)),
        snapshot_download=snapshot_download,
    )
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setattr(child, "move_by_way_of_memory", lambda module, device="cuda": None)
    record.split = []
    monkeypatch.setattr(child, "split_decoder_bias", record.split.append)
    record.amax = []
    monkeypatch.setattr(child, "read_amax_once", lambda: record.amax.append(len(record.quantized)))
    return record


def stream(kind="audio", start=None, codec="pcm_s16le", padding=0):
    """A PyAV stream that starts at `start` seconds, or records no start."""
    context = SimpleNamespace(name=codec, initial_padding=padding, frame_size=1024, sample_rate=32000)
    stamp = None if start is None else round(start * 32000)
    return SimpleNamespace(type=kind, codec_context=context, start_time=stamp, time_base=Fraction(1, 32000))


def fake_av(monkeypatch, planes, frames=1, times=(), streams=None):
    """PyAV with `frames` decoded frames, each resampled to `planes`, then the flush. The first
    frames sit at `times`, in seconds, and the rest carry none. The file holds `streams`, the
    first audio one decoded; by default one PCM track that records no start."""
    found = list(streams or [stream()])

    class Streams(list):
        def __init__(self):
            super().__init__(found)
            self.audio = [item for item in found if item.type == "audio"]

    class Container:
        def __init__(self, source):
            self.source = source
            self.streams = Streams()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, audio):
            stamps = [*times, *[None] * frames][:frames]
            return [SimpleNamespace(time=stamp) for stamp in stamps] if planes is not None else []

    class Resampler:
        def __init__(self, format, layout, rate):
            self.settings = (format, layout, rate)

        def resample(self, frame):
            if planes is None:
                return []
            if frame is None:
                return [SimpleNamespace(to_ndarray=lambda: planes[:, :1] * 0)]
            return [SimpleNamespace(to_ndarray=lambda: planes)]

    monkeypatch.setitem(
        sys.modules,
        "av",
        fake_module("av", open=Container, AudioResampler=Resampler, FFmpegError=FFmpegError),
    )


class FFmpegError(Exception):
    """PyAV's base error. Most of its subclasses are also ValueErrors; this one is not."""


def test_prepare_environment_sets_ptxas_only_when_present(monkeypatch, tmp_path):
    monkeypatch.delenv("TRITON_PTXAS_PATH", raising=False)
    monkeypatch.delenv("HF_HUB_DISABLE_XET", raising=False)
    monkeypatch.setattr(child, "PTXAS", tmp_path / "absent")
    child.prepare_environment()
    assert "TRITON_PTXAS_PATH" not in child.os.environ
    assert child.os.environ["HF_HUB_DISABLE_XET"] == "1"
    (tmp_path / "ptxas").write_text("")
    monkeypatch.setattr(child, "PTXAS", tmp_path / "ptxas")
    child.prepare_environment()
    assert child.os.environ["TRITON_PTXAS_PATH"] == str(tmp_path / "ptxas")


def test_the_pinned_snapshot_is_used_from_the_cache_without_the_hub(world):
    cached = world.hub / "models--MiniMaxAI--MiniMax-H3" / "snapshots" / "abc"
    transformer = cached / "transformer"
    transformer.mkdir(parents=True)
    (transformer / "config.json").write_text("{}")
    # Configs without weights are the interrupted cache that failed inside the pipeline.
    assert child.snapshot("MiniMaxAI/MiniMax-H3", "abc") == "/downloaded"
    assert world.downloads[0][:2] == ("MiniMaxAI/MiniMax-H3", "abc")
    assert "transformer_ref/*" in world.downloads[0][2]
    (transformer / "model.safetensors").write_text("")
    transformer_ref = cached / "transformer_ref"
    transformer_ref.mkdir()
    (transformer_ref / "model.safetensors").write_text("")
    assert child.snapshot("MiniMaxAI/MiniMax-H3", "abc") == str(cached)
    assert len(world.downloads) == 1


def test_a_local_folder_is_read_as_it_is(world, tmp_path):
    assert child.snapshot(str(tmp_path), "abc") == str(tmp_path)
    assert world.downloads == []


def test_component_reads_an_attribute_then_the_mapping():
    assert child.component(SimpleNamespace(vae="vae", components={}), "vae") == "vae"
    assert child.component(SimpleNamespace(components={"vae": "mapped"}), "vae") == "mapped"


def test_move_by_way_of_memory_lands_a_group_once_and_skips_what_is_there():
    class Tensor:
        def __init__(self, device="cpu"):
            self.device = SimpleNamespace(type=device)
            self.clones = 0

        def clone(self):
            self.clones += 1
            return self

        def to(self, device):
            return Tensor(device)

        def data_ptr(self):
            return id(self)

    shared, landed = Tensor(), Tensor("cuda")
    first, second, third = (SimpleNamespace(data=shared), SimpleNamespace(data=shared), SimpleNamespace(data=landed))
    module = SimpleNamespace(parameters=lambda: [first, second], buffers=lambda: [third])

    child.move_by_way_of_memory(module)

    assert shared.clones == 1
    assert first.data is second.data and first.data.device.type == "cuda"
    assert third.data is landed


class Projection:
    """A linear layer as `split_decoder_bias` reads it: a weight, a bias and a forward."""

    def __init__(self, name):
        self.weight, self.bias = f"{name}.weight", f"{name}.bias"
        self.forward = None


class Product:
    def __init__(self, terms):
        self.terms = terms

    def add_(self, bias):
        return (*self.terms, "+", bias)


def decoder_vae(names, layers=2):
    found = {name: Projection(name) for name in names}
    decoder = SimpleNamespace(named_modules=lambda: list(found.items()))
    return SimpleNamespace(decoder=decoder, config=SimpleNamespace(decoder_num_layers=layers)), found


def split_world(monkeypatch):
    functional = fake_module("torch.nn.functional", linear=lambda hidden, weight: Product((hidden, "@", weight)))
    monkeypatch.setitem(sys.modules, "torch", fake_module("torch", nn=fake_module("torch.nn", functional=functional)))
    monkeypatch.setitem(sys.modules, "torch.nn", sys.modules["torch"].nn)
    monkeypatch.setitem(sys.modules, "torch.nn.functional", functional)


def test_each_decoder_down_projection_adds_its_bias_after_the_multiply(monkeypatch):
    split_world(monkeypatch)
    vae, found = decoder_vae(["blocks.0.ff.net.2", "blocks.1.ff.net.2", "blocks.0.ff.net.0.proj", "proj_out"])

    child.split_decoder_bias(vae)

    assert found["blocks.0.ff.net.2"].forward("x") == (
        "x",
        "@",
        "blocks.0.ff.net.2.weight",
        "+",
        "blocks.0.ff.net.2.bias",
    )
    assert found["blocks.1.ff.net.2"].forward("y") == (
        "y",
        "@",
        "blocks.1.ff.net.2.weight",
        "+",
        "blocks.1.ff.net.2.bias",
    )
    # The other projections already run on a fast kernel, so they keep their own forward.
    assert found["blocks.0.ff.net.0.proj"].forward is None and found["proj_out"].forward is None


def test_the_split_reads_the_weight_at_call_time(monkeypatch):
    """`move_by_way_of_memory` replaces a weight's storage, so a captured tensor would be stale."""
    split_world(monkeypatch)
    vae, found = decoder_vae(["blocks.0.ff.net.2"], layers=1)
    child.split_decoder_bias(vae)

    found["blocks.0.ff.net.2"].weight = "landed"

    assert found["blocks.0.ff.net.2"].forward("x")[2] == "landed"


def test_a_decoder_without_a_bias_is_refused_at_load(monkeypatch):
    split_world(monkeypatch)
    vae, found = decoder_vae(["blocks.0.ff.net.2"], layers=1)
    found["blocks.0.ff.net.2"].bias = None

    with pytest.raises(RuntimeError, match="no bias"):
        child.split_decoder_bias(vae)


def test_a_decoder_with_another_layout_is_refused(monkeypatch):
    split_world(monkeypatch)
    vae, _ = decoder_vae(["blocks.0.ff.net.2"], layers=36)

    with pytest.raises(RuntimeError, match="found 1 of 36"):
        child.split_decoder_bias(vae)


def test_land_in_nvfp4_quantizes_bf16_linears_and_keeps_the_named_ones(world):
    module = Module({"block.linear": Linear(), "visual.proj": Linear(), "norm": Linear("float32"), "act": object()})
    child.land_in_nvfp4(module, kept=("visual",))
    assert world.quantized == [(module.layers["block.linear"], "nvfp4")]


def test_load_takes_one_large_component_at_a_time_and_hooks_both_transformers(world, capsys):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "/local")

    assert pipe is world.pipe
    assert pipe.loads == [
        ("image_processor", "tokenizer", "vae", "audio_vae"),
        ("text_encoder",),
        ("transformer",),
        ("transformer_ref",),
    ]
    encoder = pipe.components["text_encoder"]
    assert len(encoder.model.language_model.layers) == 51 and encoder.lm_head == "identity"
    assert all(len(pipe.components[name].hooks) == 1 for name in child.TRANSFORMERS)
    # The encoder keeps its vision tower in bf16; the transformers have none to keep.
    quantized = [layer for layer, _ in world.quantized]
    assert encoder.layers["visual.proj"] not in quantized and encoder.layers["block.linear"] in quantized
    assert all(pipe.components[name].layers["visual.proj"] in quantized for name in child.TRANSFORMERS)
    assert {config for _, config in world.quantized} == {"nvfp4"}
    assert "loaded MiniMaxAI/MiniMax-H3" in capsys.readouterr().err
    assert (pipe.min_duration, pipe.max_duration) == (3.0, 15.0)
    assert world.split == [pipe.components["vae"]]
    # The one-pass amax is in place before the first linear lands.
    assert world.amax == [0]
    # The floor moves on this pipeline only, not on the class every pipeline shares.
    assert FakePipe().min_duration == 5.0


def test_a_bf16_job_frees_both_nvfp4_transformers_and_lands_fl2va_alone_in_bf16(world, monkeypatch):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "/local")
    monkeypatch.setitem(child.RESIDENT, "weights", "nvfp4")
    handle = Mock()
    monkeypatch.setitem(child.ADAPTERS, "handles", [handle])
    pipe.loads.clear()
    world.quantized.clear()

    child.reside(pipe, "bf16")

    assert pipe.loads == [("transformer",)] and world.quantized == []
    assert pipe.components["transformer_ref"] is None and len(pipe.components["transformer"].hooks) == 1
    assert child.RESIDENT["weights"] == "bf16"
    # The hooks sat on the freed transformers.
    handle.remove.assert_called_once_with()
    assert child.ADAPTERS["handles"] == []
    # A second bf16 job keeps what it holds.
    child.reside(pipe, "bf16")
    assert pipe.loads == [("transformer",)]


def test_the_next_nvfp4_job_frees_fl2va_and_lands_both_transformers_in_nvfp4(world, monkeypatch):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "/local")
    monkeypatch.setitem(child.RESIDENT, "weights", "nvfp4")
    child.reside(pipe, "bf16")
    pipe.loads.clear()
    world.quantized.clear()

    child.reside(pipe, "nvfp4")

    assert pipe.loads == [("transformer",), ("transformer_ref",)]
    assert {layer for layer, _ in world.quantized} >= {
        pipe.components[name].layers["block.linear"] for name in child.TRANSFORMERS
    }
    assert all(len(pipe.components[name].hooks) == 1 for name in child.TRANSFORMERS)
    assert child.RESIDENT["weights"] == "nvfp4"


@pytest.mark.parametrize(("held", "wanted", "failing"), (("bf16", "nvfp4", 2), ("nvfp4", "bf16", 1)))
def test_a_switch_whose_land_fails_lands_again_on_the_next_job(world, monkeypatch, held, wanted, failing):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "/local")
    monkeypatch.setitem(child.RESIDENT, "weights", "nvfp4")
    child.reside(pipe, held)
    lands = []
    real_land = child.land_transformer

    def land(pipe, name, nvfp4=True):
        lands.append(name)
        if len(lands) == failing:
            raise MemoryError("out of memory")
        real_land(pipe, name, nvfp4=nvfp4)

    monkeypatch.setattr(child, "land_transformer", land)
    with pytest.raises(MemoryError):
        child.reside(pipe, wanted)
    assert child.RESIDENT["weights"] is None

    for weights in (held, wanted):
        pipe.loads.clear()
        child.reside(pipe, weights)
        assert pipe.loads == ([("transformer",)] if weights == "bf16" else [("transformer",), ("transformer_ref",)])
        assert child.RESIDENT["weights"] == weights


def test_a_job_after_the_encoder_left_lands_it_again(world, monkeypatch):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "/local")
    monkeypatch.setitem(child.RESIDENT, "weights", "nvfp4")
    child.free(pipe, "text_encoder")
    pipe.loads.clear()

    child.reside(pipe, "nvfp4")

    assert pipe.loads == [("text_encoder",)]
    assert len(pipe.components["text_encoder"].model.language_model.layers) == 51


class Resided(Exception):
    pass


def test_a_base_run_holds_the_weights_its_job_names_and_flash_holds_its_own(world, monkeypatch):
    held = []

    def reside(pipe, weights):
        held.append(weights)
        raise Resided

    monkeypatch.setattr(child, "reside", reside)
    with pytest.raises(Resided):
        child.run(FakePipe(), {"weights": "bf16"})
    with pytest.raises(Resided):
        child.run(FakePipe(), {})
    with pytest.raises(KeyError):
        child.run(FakePipe(), {}, flash=True)
    assert held == ["bf16", "nvfp4"]


def test_flash_reads_everything_but_the_base_transformers_and_its_own_pinned_pair(world):
    """Flash never loads the 124 GB of base transformers, so it neither fetches them nor waits
    for them in the cache."""
    assert not {pattern.split("/")[0] for pattern in child.SHARED} & set(child.TRANSFORMERS)
    assert "text_encoder/*" in child.SHARED and "vae/*" in child.SHARED
    cached = world.hub / "models--MiniMaxAI--MiniMax-H3" / "snapshots" / "abc"
    text_encoder = cached / "text_encoder"
    text_encoder.mkdir(parents=True)
    # An interrupted download that left only the encoder folder is fetched again.
    assert child.snapshot("MiniMaxAI/MiniMax-H3", "abc", child.SHARED, child.SHARED_FOLDERS) == "/downloaded"
    (text_encoder / "model.safetensors").write_text("")
    for folder in ("vae", "audio_vae"):
        (cached / folder).mkdir()
        (cached / folder / "model.safetensors").write_text("")
    assert child.snapshot("MiniMaxAI/MiniMax-H3", "abc", child.SHARED, child.SHARED_FOLDERS) == str(cached)
    assert (
        child.snapshot(child.FLASH_MODEL, child.FLASH_REVISION, child.FLASH_WEIGHTS, ("fl2va_bf16",)) == "/downloaded"
    )
    assert world.downloads == [
        ("MiniMaxAI/MiniMax-H3", "abc", child.SHARED),
        (child.FLASH_MODEL, child.FLASH_REVISION, child.FLASH_WEIGHTS),
    ]


@pytest.fixture
def flash(world, monkeypatch):
    """Flash's package, faked: its block swap, its transformer and a record of what it loaded."""

    world.swaps = dict(child.FLASH_SWAPS)

    def swap(blocks, counts):
        counts.update(world.swaps)

    class LowRankLinear:
        pass

    class Transformer(Module):
        source: tuple = ()

        @classmethod
        def from_pretrained(cls, path, subfolder, torch_dtype):
            pair = LowRankLinear()
            model = cls(
                {
                    "blocks.0.attn.to_q": pair,
                    "blocks.0.attn.to_q.down": Linear(),
                    "blocks.0.attn.to_q.up": Linear(),
                    "blocks.0.attn.to_k": Linear(),
                    "blocks.0.adaln_proj.linear": Linear(),
                    "norm_out.linear": Linear(),
                }
            )
            model.source = path, subfolder, torch_dtype
            return model

    def pad(model, multiple):
        model.padded = multiple

    for name, module in (
        ("hyperflow_h3_flash", types.ModuleType("hyperflow_h3_flash")),
        ("hyperflow_h3_flash.blocks", fake_module("hyperflow_h3_flash.blocks", _swap=swap)),
        (
            "hyperflow_h3_flash.transformer",
            fake_module(
                "hyperflow_h3_flash.transformer",
                HyperFlowH3FlashTransformer3DModel=Transformer,
                LowRankLinear=LowRankLinear,
                set_lowrank_rank_multiple=pad,
            ),
        ),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    asked = []
    monkeypatch.setattr(
        child, "snapshot", lambda model, revision, patterns, needed: asked.append((model, needed)) or f"/{model}"
    )
    world.asked = asked
    return world


def test_flash_loads_its_own_transformers_and_keeps_its_small_layers_in_bf16(flash, capsys):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)

    assert flash.built == "/MiniMaxAI/MiniMax-H3"
    assert flash.asked == [
        ("MiniMaxAI/MiniMax-H3", child.SHARED_FOLDERS),
        (child.FLASH_MODEL, ("fl2va_bf16", "ref2va_bf16")),
    ]
    # The base transformers are never loaded; Flash's land in their place, from its pinned pair.
    assert pipe.loads == [("image_processor", "tokenizer", "vae", "audio_vae"), ("text_encoder",)]
    for name, folder in child.FLASH_FOLDERS.items():
        model = pipe.components[name]
        assert model.source == ("/" + child.FLASH_MODEL, folder, "bfloat16") and model.padded == 8
        assert len(model.hooks) == 1
        quantized = [layer for layer, _ in flash.quantized]
        assert model.layers["blocks.0.attn.to_k"] in quantized
        kept = ("blocks.0.attn.to_q.down", "blocks.0.attn.to_q.up", "blocks.0.adaln_proj.linear", "norm_out.linear")
        assert not [part for part in kept if model.layers[part] in quantized]
    assert f"loaded {child.FLASH_MODEL}" in capsys.readouterr().err
    assert (pipe.min_duration, pipe.max_duration) == (3.0, 15.0)


def test_flash_splits_the_decoder_bias_too(flash, world):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)

    assert world.split == [pipe.components["vae"]]


def test_flash_refuses_to_load_when_its_swap_no_longer_matches(flash):
    """`_swap` is Flash's private code: a release that swaps other blocks would sample wrongly."""
    flash.swaps = {"set_timesteps": 3, "denoiser": 2}
    with pytest.raises(RuntimeError, match=r"replaced .* blocks, where this child expects"):
        child.load("m", "abc", flash=True)


def test_flash_lifts_only_its_text_clip_sound_to_the_base_level(flash):
    """The Flash text clips measured 6.8 dB quieter than base H3 at seed 7; the pictures were level."""
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)
    flash.pipe.sound = np.ones((2, 10), dtype=np.float32)
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}
    child.run(pipe, job, flash=True)
    assert np.allclose(flash.encoded[-1][2], np.ones((2, 10), dtype=np.float32) * child.TEXT_GAIN)


def test_flash_leaves_its_picture_clip_sound_alone(flash):
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)
    flash.pipe.sound = np.ones((2, 10), dtype=np.float32)
    job = {
        "prompt": "p",
        "width": 8,
        "height": 8,
        "frames": 124,
        "steps": 6,
        "forwards": 6,
        "seed": 0,
        "picture_edge": 512,
    }
    child.run(pipe, {**job, "pictures": [png()]}, flash=True)
    assert np.allclose(flash.encoded[-1][2], np.ones((2, 10), dtype=np.float32))


@pytest.mark.parametrize(
    "references",
    [
        [{"kind": "video", "data": "c291cmNl", "sound": True}],
        [{"kind": "image", "data": "cGljdHVyZQ=="}, {"kind": "audio", "data": "c291bmQ="}],
    ],
    ids=("edit-source", "listed-media"),
)
def test_flash_leaves_the_sound_of_a_run_with_listed_references_alone(flash, monkeypatch, references):
    """On Spark on 2026-12-11 a Flash edit read -22.1 LUFS without the gain against -41.5 on
    Base, and -15.3 with it, peaking at -2.7 dBFS. A run with a source or listed media is already
    louder than Base, so the gain measured on text clips does not apply to it."""
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)
    flash.pipe.sound = np.ones((2, 10), dtype=np.float32)
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: ["listed", len(listed)])
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}
    child.run(pipe, {**job, "references": references, "reference_edge": 288, "picture_edge": 512}, flash=True)
    assert np.allclose(flash.encoded[-1][2], np.ones((2, 10), dtype=np.float32))


def test_flash_leaves_the_sound_of_a_clip_with_an_inside_keyframe_alone(flash):
    """The gain was measured on text clips alone. A keyframe on frame 62 makes a keyframe clip,
    which keeps the model's level as a first or last frame does."""
    pipe = child.load("MiniMaxAI/MiniMax-H3", "abc", flash=True)
    flash.pipe.sound = np.ones((2, 10), dtype=np.float32)
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}
    child.run(pipe, {**job, "keyframes": [{"png": png(size=(20, 20)), "frame": 62}]}, flash=True)
    assert np.allclose(flash.encoded[-1][2], np.ones((2, 10), dtype=np.float32))


def test_the_base_text_sound_keeps_the_model_level(world):
    pipe = child.load("m", "/local")
    world.pipe.sound = np.ones((2, 10), dtype=np.float32)
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}
    child.run(pipe, job)
    assert np.allclose(world.encoded[-1][2], np.ones((2, 10), dtype=np.float32))


def test_a_run_counts_the_calls_its_job_names(world, capsys):
    """Flash takes six steps as six calls, where base diffusers takes six as five. The fake pipe
    makes base diffusers' five calls; the total it reports against is the job's."""
    pipe = child.load("m", "/local")
    child.run(pipe, {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0})
    assert "step 5/6" in capsys.readouterr().err


def test_a_run_releases_its_result_and_its_arguments_before_it_makes_the_mp4(world, monkeypatch):
    pipe = child.load("m", "/local")
    released = []
    monkeypatch.setattr(OnDevice, "moves", [])
    monkeypatch.setattr(
        child,
        "release_run",
        lambda *held: released.append(([sorted(one) for one in held], len(world.encoded), len(OnDevice.moves))),
    )
    child.run(pipe, {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0})
    ((held, encoded_then, moved_then),) = released
    # The audio came off the device before the release, so no live block pins the cache.
    assert moved_then == 1
    assert held[0] == ["audio", "sampling_rate", "videos"]
    assert {"prompt", "num_frames", "generator"} <= set(held[1])
    assert encoded_then == 0 and len(world.encoded) == 1


def test_releasing_a_run_empties_what_it_held_then_collects_then_hands_the_cache_back(world, monkeypatch):
    order = []
    monkeypatch.setattr("gc.collect", lambda: order.append("collect"))
    sys.modules["torch"].cuda.empty_cache = lambda: order.append("empty")
    result, arguments = {"videos": [1]}, {"prompt": "p"}
    child.release_run(result, arguments)
    assert result == {} and arguments == {} and order == ["collect", "empty"]


def test_main_passes_the_flash_flag_to_the_loader(world, monkeypatch):
    seen = []
    monkeypatch.setattr(sys, "argv", ["child", "--flash"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr(child, "load", lambda model, revision, flash: seen.append(flash))
    assert child.main() == 0
    assert seen == [True]


def test_text_runs_the_pipeline_and_reports_each_transformer_call_as_a_step(world, capsys):
    pipe = child.load("m", "/local")
    reply = child.run(
        pipe, {"prompt": "a fox", "width": 64, "height": 32, "frames": 124, "steps": 5, "forwards": 4, "seed": 3}
    )

    call = pipe.calls[-1]
    assert (call["num_inference_steps"], call["num_frames"], call["generator"]) == (5, 124, ("generator", 3))
    assert "image" not in call and "references" not in call
    assert (reply["width"], reply["height"], reply["frames"], reply["steps"]) == (64, 32, 124, 4)
    assert base64.b64decode(reply["mp4"]) == b"mp4"
    assert world.encoded[-1] == (124, 24, "generated sound", 32000)
    err = capsys.readouterr().err
    assert "step 0/0" in err and "step 4/4" in err


def test_a_silent_clip_writes_no_sound(world):
    pipe = child.load("m", "/local")
    child.run(
        pipe,
        {
            "prompt": "p",
            "width": 8,
            "height": 8,
            "frames": 124,
            "steps": 2,
            "forwards": 1,
            "seed": 0,
            "include_audio": False,
        },
    )
    assert world.encoded[-1][2:] == (None, None)


def test_the_still_that_sets_the_canvas_is_cover_cropped_and_its_follower_is_not(world):
    """The pipeline stretches the anchor still: a 4:3 photo on a 16:9 clip came out a third wider."""
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 124, "steps": 2, "forwards": 1, "seed": 0}
    wide, square = png(size=(40, 30)), png(size=(20, 20))
    child.run(pipe, {**job, "first": wide})
    assert pipe.calls[-1]["image"].size == (32, 18) and "last_image" not in pipe.calls[-1]
    child.run(pipe, {**job, "last": wide})
    assert pipe.calls[-1]["last_image"].size == (32, 18) and "image" not in pipe.calls[-1]
    child.run(pipe, {**job, "first": wide, "last": square})
    assert pipe.calls[-1]["image"].size == (32, 18) and pipe.calls[-1]["last_image"].size == (20, 20)


def test_a_track_runs_the_reference_workflow_and_the_clip_carries_the_generated_sound(world, monkeypatch):
    """The pipeline puts a reference before the clip on its own clock, so the picture is not timed
    to the track; the sound generated with the frames is the one that matches them."""
    fake_av(monkeypatch, np.ones((2, 32000 * 10), dtype=np.float32))
    pipe = child.load("m", "/local")
    job = {
        "prompt": "p",
        "width": 8,
        "height": 8,
        "frames": 124,
        "steps": 2,
        "forwards": 1,
        "seed": 0,
        "picture_edge": 512,
    }
    child.run(pipe, {**job, "pictures": [png(), png((0, 0, 255))], "audio": base64.b64encode(b"wav").decode()})

    references = pipe.calls[-1]["references"]
    assert references[:2] == [("picture", (8, 8)), ("picture", (8, 8))]
    # The track is decoded only as far as the clip: 124 frames at 24 fps.
    assert references[2] == ("track", ("tensor", (2, round(124 / 24 * 32000))), 32000)
    assert world.encoded[-1][2:] == ("generated sound", 32000)


def test_pictures_without_a_track_run_the_reference_workflow_with_pictures_only(world):
    pipe = child.load("m", "/local")
    job = {
        "prompt": "p",
        "width": 8,
        "height": 8,
        "frames": 124,
        "steps": 2,
        "forwards": 1,
        "seed": 0,
        "picture_edge": 512,
    }
    child.run(pipe, {**job, "pictures": [png(), png((0, 0, 255))]})

    assert pipe.calls[-1]["references"] == [("picture", (8, 8)), ("picture", (8, 8))]
    assert "image" not in pipe.calls[-1] and "last_image" not in pipe.calls[-1]


def test_decoding_stops_at_the_clip_and_a_short_track_is_flushed_whole(world, monkeypatch):
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=50)
    assert child.decode_track(base64.b64encode(b"wav").decode(), 32000, 2500).shape == (2, 2500)
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=2)
    # Two frames and the resampler's flush, short of the limit.
    assert child.decode_track(base64.b64encode(b"wav").decode(), 32000, 9000).shape == (2, 2001)


def test_a_track_with_no_sound_is_refused(world, monkeypatch):
    fake_av(monkeypatch, None)
    with pytest.raises(child.Rejected, match=r"^drive_silent$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100)


def test_main_answers_each_job_and_turns_a_failure_into_an_error_reply(world, monkeypatch, capsys):
    jobs = [
        json.dumps(
            {
                "prompt": "p",
                "width": 8,
                "height": 8,
                "frames": 124,
                "steps": 2,
                "forwards": 1,
                "seed": 0,
                "request_id": "a",
            }
        ),
        "",
        json.dumps({"request_id": "b"}),
    ]
    monkeypatch.setattr(sys, "argv", ["child", "--model", "m", "--revision", "r"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(jobs) + "\n"))
    monkeypatch.setattr(child, "snapshot", lambda model, revision: "/local")

    assert child.main() == 0

    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies[0]["request_id"] == "a" and "mp4" in replies[0]
    assert replies[1]["request_id"] == "b" and replies[1]["error"].startswith("KeyError")


def test_main_marks_an_undecodable_track_rejected_and_answers_the_next_job(world, monkeypatch, capsys):
    """A refused track never reached the GPU, so the reply tells the studio to keep the model.
    A failure past the decode stays a plain error, which frees it."""

    class InvalidDataError(ValueError):
        pass

    def unreadable(source):
        raise InvalidDataError("[Errno 1094995529] Invalid data found when processing input: '<none>'")

    monkeypatch.setitem(
        sys.modules, "av", fake_module("av", open=unreadable, AudioResampler=object, FFmpegError=FFmpegError)
    )
    clip = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 2, "forwards": 1, "seed": 0}
    track = base64.b64encode(b"wav").decode()
    jobs = [
        {**clip, "audio_drive": track, "audio_drive_offset": 0.0, "request_id": "a"},
        {**clip, "request_id": "b"},
        {"request_id": "c"},
    ]
    monkeypatch.setattr(sys, "argv", ["child", "--model", "m", "--revision", "r"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(job) + "\n" for job in jobs)))
    monkeypatch.setattr(child, "snapshot", lambda model, revision: "/local")

    assert child.main() == 0

    said = capsys.readouterr()
    replies = [json.loads(line) for line in said.out.splitlines()]
    # The person reads one fixed sentence the gateway words; FFmpeg's own words go to the log.
    assert replies[0] == {"error": "drive_unreadable", "kind": "rejected", "request_id": "a"}
    assert "InvalidDataError: [Errno 1094995529] Invalid data found when processing input" in said.err
    assert "mp4" in replies[1]
    assert replies[2]["error"].startswith("KeyError") and "kind" not in replies[2]


def test_a_track_with_no_sound_from_its_start_is_rejected(world, monkeypatch):
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=2)
    with pytest.raises(child.Rejected, match=r"^drive_past_end$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100, start=5000)
    fake_av(monkeypatch, None)
    with pytest.raises(child.Rejected, match=r"^drive_silent$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100)


def test_main_refuses_a_host_without_cuda(world, monkeypatch):
    sys.modules["torch"].cuda.is_available = lambda: False
    monkeypatch.setattr(sys, "argv", ["child"])
    assert child.main() == 2


def test_the_script_enters_through_its_main_guard(monkeypatch):
    import runpy

    monkeypatch.setattr(sys, "argv", ["child", "--help"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(child.__file__, run_name="__main__")
    assert exited.value.code == 0


class Rows:
    """An activation, or a product, as the amax handlers read it: a shape, a view and a reshape."""

    def __init__(self, shape, name="hidden"):
        self.shape = shape
        self.name = name

    def view(self, *shape):
        rows = 1
        for size in self.shape[:-1]:
            rows *= size
        return Rows((rows, shape[-1]), f"{self.name} flat")

    def reshape(self, *shape):
        return Rows(shape, self.name)


def amax_world(monkeypatch, upstream=child.UPSTREAM_AMAX):
    """torchao's NVFP4 tensor with three handlers whose source carries `upstream`, faked."""
    record = SimpleNamespace(calls=[], quantized=[], table={}, sources={})

    class NVFP4Tensor:
        def __init__(self, settings=None):
            self.act_quant_kwargs = settings

        @classmethod
        def implements(cls, ops):
            def register(function):
                record.table.update(dict.fromkeys(ops, function))
                return function

            return register

        @staticmethod
        def to_nvfp4(hidden, **settings):
            record.quantized.append((hidden.name, settings))
            return NVFP4Tensor()

    def handler(name):
        def run(func, types, args, kwargs):
            record.calls.append((name, args))
            return Rows((args[0].shape[0] if isinstance(args[0], Rows) else 7, 9))

        record.sources[run] = upstream
        return run

    module = fake_module(
        "torchao.prototype.mx_formats.nvfp4_tensor",
        NVFP4Tensor=NVFP4Tensor,
        nvfp4_linear=handler("linear"),
        nvfp4_mm=handler("mm"),
        nvfp4_addmm=handler("addmm"),
        per_tensor_amax_to_scale=lambda amax: ("scale", amax),
    )
    monkeypatch.setitem(sys.modules, "torchao", types.ModuleType("torchao"))
    monkeypatch.setitem(sys.modules, "torchao.prototype", types.ModuleType("torchao.prototype"))
    monkeypatch.setitem(
        sys.modules, "torchao.prototype.mx_formats", fake_module("torchao.prototype.mx_formats", nvfp4_tensor=module)
    )
    monkeypatch.setitem(sys.modules, "torchao.prototype.mx_formats.nvfp4_tensor", module)
    aten = SimpleNamespace(
        linear=SimpleNamespace(default="aten.linear"),
        mm=SimpleNamespace(default="aten.mm"),
        matmul=SimpleNamespace(default="aten.matmul"),
        addmm=SimpleNamespace(default="aten.addmm"),
    )
    norm = lambda hidden, ord: ("norm", hidden.name, ord)  # noqa: E731
    torch = fake_module(
        "torch",
        linalg=SimpleNamespace(vector_norm=norm),
        nn=SimpleNamespace(functional=SimpleNamespace(linear="F.linear")),
        ops=SimpleNamespace(aten=aten),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    # The handlers are fakes, so their source is the text each one carries.
    monkeypatch.setattr("inspect.getsource", record.sources.__getitem__)
    record.tensor = NVFP4Tensor
    return record


def dynamic_weight(record, dynamic=True):
    settings = SimpleNamespace(
        block_size=16, is_swizzled_scales=True, use_triton_kernel=True, use_dynamic_per_tensor_scale=dynamic
    )
    return record.tensor(settings)


def test_the_one_pass_amax_takes_every_nvfp4_matmul_handler(monkeypatch):
    record = amax_world(monkeypatch)
    child.read_amax_once()
    assert set(record.table) == {"F.linear", "aten.linear", "aten.mm", "aten.matmul", "aten.addmm"}


def test_a_linear_quantizes_its_flat_rows_with_the_infinity_norm_and_keeps_its_leading_shape(monkeypatch):
    record = amax_world(monkeypatch)
    child.read_amax_once()
    weight = dynamic_weight(record)

    result = record.table["aten.linear"]("func", (), (Rows((2, 5, 8)), weight, "bias"), {})

    assert result.shape == (2, 5, 9)
    [(name, settings)] = record.quantized
    assert name == "hidden flat"
    assert settings == {
        "block_size": 16,
        "per_tensor_scale": ("scale", ("norm", "hidden flat", float("inf"))),
        "is_swizzled_scales": True,
        "use_triton_kernel": True,
    }
    [(handler, args)] = record.calls
    assert handler == "linear" and isinstance(args[0], record.tensor) and args[1:] == (weight, "bias")


def test_a_two_dimensional_linear_without_a_bias_keeps_its_rows(monkeypatch):
    record = amax_world(monkeypatch)
    child.read_amax_once()
    weight = dynamic_weight(record)

    result = record.table["aten.linear"]("func", (), (Rows((6, 8)), weight), {})

    assert result.shape == (6, 9)
    [(handler, args)] = record.calls
    assert handler == "linear" and len(args) == 2 and args[1] is weight


def test_mm_and_addmm_hand_torchao_an_input_it_already_quantized(monkeypatch):
    record = amax_world(monkeypatch)
    child.read_amax_once()
    weight = dynamic_weight(record)

    record.table["aten.mm"]("func", (), (Rows((4, 8)), weight), {})
    record.table["aten.addmm"]("func", (), ("bias", Rows((4, 8)), weight), {})

    assert [name for name, _ in record.quantized] == ["hidden", "hidden"]
    (mm, mm_args), (addmm, addmm_args) = record.calls
    assert (mm, addmm) == ("mm", "addmm")
    assert isinstance(mm_args[0], record.tensor) and mm_args[1] is weight
    assert addmm_args[0] == "bias" and isinstance(addmm_args[1], record.tensor) and addmm_args[2] is weight


def test_an_input_the_amax_does_not_concern_goes_to_torchao_as_it_is(monkeypatch):
    """Weight-only, a static scale, an input already in NVFP4 and a plain weight all stay
    torchao's own path, untouched."""
    record = amax_world(monkeypatch)
    child.read_amax_once()
    hidden = Rows((4, 8))
    cases = [
        (hidden, record.tensor(None)),
        (hidden, dynamic_weight(record, dynamic=False)),
        (record.tensor(), dynamic_weight(record)),
        (hidden, "plain weight"),
    ]
    for first, weight in cases:
        record.table["aten.linear"]("func", (), (first, weight), {})
        record.table["aten.mm"]("func", (), (first, weight), {})
        record.table["aten.addmm"]("func", (), ("bias", first, weight), {})

    assert record.quantized == []
    assert len(record.calls) == 12
    assert [args[-1] for _, args in record.calls] == [weight for _, weight in cases for _ in range(3)]


def test_a_torchao_whose_handlers_changed_refuses_to_start(monkeypatch):
    record = amax_world(monkeypatch, upstream="tensor_amax = torch.amax(input_tensor.abs())")
    with pytest.raises(RuntimeError, match="NVFP4 handlers changed"):
        child.read_amax_once()
    assert record.table == {}


def test_each_workflow_holds_the_drive_and_the_source_before_its_plan_and_releases_them_before_unpacking(world):
    """The pin rewrites the plan, so it runs right after the plan is made and before the loop."""
    child.load("m", "/local")

    assert world.built == "/downloaded"
    for name in ("t2va", "fl2va", "ref2va"):
        steps = list(world.blocks.sub_blocks["denoise"].sub_blocks[name].sub_blocks)
        planned = steps.index("set_timesteps")
        assert steps[planned - 2 : planned + 2] == ["hold_drive", "hold_source", "set_timesteps", "pin_source"]
        assert steps[-3:] == ["release_drive", "release_source", "after_denoise"]
        assert steps.index("release_drive") > steps.index("denoise")
    assert list(world.blocks.sub_blocks["text_encoder"].sub_blocks) == ["encode"]
    decode = world.blocks.sub_blocks["decode"].sub_blocks
    assert list(decode) == ["video", "audio"] and isinstance(decode["video"], VideoDecode)


def test_flash_takes_the_drive_steps_beside_its_own_blocks(flash):
    child.load("m", "abc", flash=True)

    assert flash.built == "/m"
    assert "hold_drive" in flash.blocks.sub_blocks["denoise"].sub_blocks["ref2va"].sub_blocks


def test_a_pipeline_with_another_count_of_denoise_sequences_is_refused(world):
    blocks = SimpleNamespace(sub_blocks=Steps(denoise=Sequence("set_timesteps", "denoise", "after_denoise")))
    with pytest.raises(RuntimeError, match="1 denoise sequences, where this child expects 3"):
        child.insert_drive_steps(blocks, object, object)


def drive_state(**fields):
    state = {"drive_audio": None, "num_audio_latents": 3, "num_condition_audio_rows": 2, **fields}
    return SimpleNamespace(**state)


class AudioRows:
    """The audio rows of the packed sequence, as far as the hold step writes them."""

    def __init__(self, count):
        self.shape = (count, 4)
        self.written = None

    def __setitem__(self, index, rows):
        self.written = (index, rows)


def test_without_a_drive_the_held_rows_are_the_references_own(world):
    hold, _ = child.drive_steps()
    rows = AudioRows(8)
    state = drive_state(audio_latents=rows)

    hold()(SimpleNamespace(audio_vae="vae"), state)

    assert (state.num_reference_audio_rows, state.num_condition_audio_rows, rows.written) == (2, 2, None)
    assert state.saved


def test_a_drive_fills_the_clips_audio_rows_and_is_held_until_the_rows_are_unpacked(world, monkeypatch):
    class Encoded:
        def to(self, rows):
            return ("encoded for", rows)

    seen = []
    monkeypatch.setattr(child, "drive_rows", lambda vae, wave, latents: seen.append((vae, wave, latents)) or Encoded())
    hold, release = child.drive_steps()
    rows = AudioRows(8)
    state = drive_state(audio_latents=rows, drive_audio="wave")

    hold()(SimpleNamespace(audio_vae="vae"), state)

    assert seen == [("vae", "wave", 3)]
    assert rows.written == (slice(2, None), ("encoded for", rows))
    assert (state.num_reference_audio_rows, state.num_condition_audio_rows) == (2, 8)
    release()(None, state)
    assert state.num_condition_audio_rows == 2


def test_the_drive_steps_declare_what_they_read_and_write(world):
    hold, release = child.drive_steps()
    assert hold().expected_components == [("component", "audio_vae")]
    assert ("input", "drive_audio") in hold().inputs and (
        "output",
        "num_reference_audio_rows",
    ) in hold().intermediate_outputs
    assert release().inputs == [("input", "num_reference_audio_rows")]
    assert release().intermediate_outputs == [("output", "num_condition_audio_rows")]


class Held:
    """A tensor that only carries an array through the calls `drive_rows` makes on it."""

    def __init__(self, array):
        self.array = array

    def to(self, device):
        self.device = device
        return self

    def float(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self.array


def test_a_drive_is_padded_cut_and_clipped_to_whole_latents_then_normalized_channel_major(world, monkeypatch):
    monkeypatch.setattr(sys.modules["torch"], "from_numpy", Held, raising=False)
    given = []

    class Vae:
        hop_length = 2
        config = SimpleNamespace(latents_mean=[1.0, 2.0], latents_std=[2.0, 4.0], latent_channels=2)

        def parameters(self):
            return iter([SimpleNamespace(device="cuda")])

        def encode(self, wave, return_dict):
            given.append(wave)
            # Two channels, two latent channels, one latent more than asked for.
            mean = np.arange(2 * 2 * 4, dtype=np.float32).reshape(2, 2, 4)
            return [SimpleNamespace(mode=lambda: Held(mean))]

    short = np.array([[0.5, 2.0, -3.0], [0.1, 0.2, 0.3]], dtype=np.float32)
    rows = child.drive_rows(Vae(), short, 3)

    wave = given[0].array
    assert wave.shape == (2, 1, 6) and wave.dtype == np.float32 and given[0].device == "cuda"
    assert wave[0, 0].tolist() == [0.5, 1.0, -1.0, 0.0, 0.0, 0.0]
    # Each channel's three latents, latent-major, normalized per latent channel; then the next channel.
    assert rows.array.tolist() == [
        [-0.5, 0.5],
        [0.0, 0.75],
        [0.5, 1.0],
        [3.5, 2.5],
        [4.0, 2.75],
        [4.5, 3.0],
    ]
    long = np.ones((2, 20), dtype=np.float32)
    child.drive_rows(Vae(), long, 3)
    assert given[1].array.shape == (2, 1, 6)


def test_a_drive_is_read_from_its_offset_and_padded_with_silence_to_the_clip(world, monkeypatch):
    seen = []
    monkeypatch.setattr(
        child,
        "decode_track",
        lambda encoded, rate, limit, start=0: (
            seen.append((encoded, rate, limit, start)) or np.ones((2, 1000), dtype=np.float32)
        ),
    )
    track = child.drive_track(FakePipe(), {"audio_drive": "a", "audio_drive_offset": 1.5}, 24)

    assert seen == [("a", 32000, 32000, 48000)]
    assert track.shape == (2, 32000) and track[:, :1000].min() == 1.0 and track[:, 1000:].max() == 0.0
    child.drive_track(FakePipe(), {"audio_drive": "a"}, 24)
    assert seen[-1][3] == 0


def test_a_negative_drive_offset_is_refused(world):
    with pytest.raises(ValueError, match="must not be negative"):
        child.drive_track(FakePipe(), {"audio_drive": "a", "audio_drive_offset": -0.5}, 24)


def test_decoding_a_drive_skips_to_its_start_and_stops_after_its_length(world, monkeypatch):
    planes = np.arange(2 * 1000, dtype=np.float32).reshape(2, 1000)
    fake_av(monkeypatch, planes, frames=50)
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 1500, start=1200)
    assert track.shape == (2, 1500) and track[0, 0] == planes[0, 200]


def test_a_late_sound_keeps_its_silence_in_front_on_the_file_clock(world, monkeypatch):
    """The picture starts at 0 and the sound 0.25 s later, so an offset of 0.125 s still opens on
    silence."""
    planes = np.arange(1, 2 * 1000 + 1, dtype=np.float32).reshape(2, 1000)
    fake_av(monkeypatch, planes, frames=3, times=(0.25,), streams=[stream("video", 0.0), stream("audio", 0.25)])
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 6000, start=4000)
    assert track.shape == (2, 6000)
    assert not track[:, :4000].any() and track[0, 4000] == planes[0, 0]


def test_the_file_starts_at_its_earliest_stream(world, monkeypatch):
    planes = np.arange(1, 2 * 1000 + 1, dtype=np.float32).reshape(2, 1000)
    fake_av(monkeypatch, planes, frames=3, times=(0.0,), streams=[stream("video", 0.5), stream("audio", 0.0)])
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 1000)
    # The file starts at the earliest stream: the sound, so nothing is cut.
    assert track[0, 0] == planes[0, 0]


def test_an_aac_lead_in_the_decoder_keeps_is_trimmed(world, monkeypatch):
    """Both streams start at 1.4 s, and FFmpeg stamps the kept lead-in 32 ms before that."""
    planes = np.arange(1, 2 * 1000 + 1, dtype=np.float32).reshape(2, 1000)
    streams = [stream("video", 1.4), stream("audio", 1.368, codec="aac")]
    fake_av(monkeypatch, planes, frames=3, times=(1.368,), streams=streams)
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 1000)
    assert track[0, 0] == planes[0, 24]


def test_an_aac_lead_in_the_decoder_drops_itself_is_kept_as_sound(world, monkeypatch):
    planes = np.arange(1, 2 * 1000 + 1, dtype=np.float32).reshape(2, 1000)
    fake_av(monkeypatch, planes, frames=2, times=(0.0,), streams=[stream("audio", 0.0, codec="aac", padding=1024)])
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 1000)
    assert track[0, 0] == planes[0, 0]


@pytest.mark.parametrize("times", [(0.0,), ()])
def test_a_track_that_records_no_start_opens_on_its_first_sound(world, monkeypatch, times):
    """A bare ADTS track records no start, and its frames may carry no time either."""
    planes = np.arange(1, 2 * 1000 + 1, dtype=np.float32).reshape(2, 1000)
    fake_av(monkeypatch, planes, frames=3, times=times, streams=[stream("audio", None, codec="aac")])
    track = child.decode_track(base64.b64encode(b"wav").decode(), 32000, 1000)
    assert track[0, 0] == planes[0, 24]


def test_a_track_whose_sound_all_falls_before_the_file_start_is_refused(world, monkeypatch):
    planes = np.ones((2, 1000), dtype=np.float32)
    fake_av(monkeypatch, planes, frames=1, times=(0.0,), streams=[stream("audio", 0.0), stream("video", None)])
    monkeypatch.setattr(child, "file_origin", lambda container: 1.0)
    with pytest.raises(child.Rejected, match=r"^drive_silent$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100)


def test_a_drive_past_the_end_of_its_track_is_refused(world, monkeypatch):
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=2)
    with pytest.raises(child.Rejected, match=r"^drive_past_end$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100, start=5000)


def test_a_driven_clip_carries_its_soundtrack_and_hands_it_to_the_pipeline(flash, monkeypatch):
    """Flash's text gain is for the sound it generates; a driven clip carries the input."""
    drive = np.full((2, 4), 0.25, dtype=np.float32)
    monkeypatch.setattr(child, "drive_track", lambda pipe, job, frames: drive)
    pipe = child.load("m", "abc", flash=True)
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}

    child.run(pipe, {**job, "audio_drive": "a"}, flash=True)

    assert pipe.calls[-1]["drive_audio"] is drive
    assert flash.encoded[-1][2:] == (("tensor", (2, 4)), 32000)


def test_a_silent_driven_clip_stays_silent(flash, monkeypatch):
    monkeypatch.setattr(child, "drive_track", lambda pipe, job, frames: np.zeros((2, 4), dtype=np.float32))
    pipe = child.load("m", "abc", flash=True)
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}

    child.run(pipe, {**job, "audio_drive": "a", "include_audio": False}, flash=True)

    assert flash.encoded[-1][2] is None


def test_a_drive_with_pictures_runs_the_reference_workflow(world, monkeypatch):
    monkeypatch.setattr(child, "drive_track", lambda pipe, job, frames: np.zeros((2, 4), dtype=np.float32))
    pipe = child.load("m", "/local")
    job = {
        "prompt": "p",
        "width": 8,
        "height": 8,
        "frames": 124,
        "steps": 2,
        "forwards": 1,
        "seed": 0,
        "picture_edge": 512,
    }
    child.run(pipe, {**job, "pictures": [png()], "audio_drive": "a"})

    assert pipe.calls[-1]["references"] == [("picture", (8, 8))]
    assert pipe.calls[-1]["drive_audio"].shape == (2, 4)


@pytest.mark.parametrize(
    ("failure", "rejected"),
    [(FFmpegError("Operation not permitted"), True), (RuntimeError("decoder crashed"), False), (MemoryError(), False)],
)
def test_only_a_decode_error_rejects_a_track(world, monkeypatch, failure, rejected):
    """A failure that is not about the track, such as a broken library or no memory, stays an
    engine failure, so the studio frees the model rather than keeping a sick one."""

    def failing(source):
        raise failure

    monkeypatch.setitem(
        sys.modules, "av", fake_module("av", open=failing, AudioResampler=object, FFmpegError=FFmpegError)
    )
    with pytest.raises(child.Rejected if rejected else type(failure)):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100)


class State(dict):
    """diffusers' `PipelineState`: values read and written by name."""

    def set(self, key, value):
        self[key] = value


def keyframe_steps(world):
    child.load("m", "/local")
    tree = world.blocks.sub_blocks
    return (
        tree,
        tree["before_encode"].sub_blocks["keyframes"],
        tree["denoise"].sub_blocks["fl2va"].sub_blocks["prepare_layout"],
    )


def test_every_switch_picks_the_keyframe_branch_for_a_timed_keyframe_alone(world):
    tree, _, _ = keyframe_steps(world)
    switches = [tree[name] for name in ("before_encode", "text_switch", "vae_encoder", "denoise")]

    assert [switch.select_block(timed_keyframes=[("image", 36)]) for switch in switches] == [
        "keyframes",
        "fl2va",
        "keyframes",
        "fl2va",
    ]
    assert all(switch.select_block() is None for switch in switches)
    assert all(switch.select_block(references=[1], timed_keyframes=[("image", 36)]) == "ref2va" for switch in switches)
    assert all("timed_keyframes" in switch.block_trigger_inputs for switch in switches)


def test_only_the_resize_step_is_replaced_and_the_keyframe_encoder_is_kept(world):
    """The VAE encoder's switch names its keyframe branch "keyframes" as well."""
    encoder = workflow_blocks().sub_blocks["vae_encoder"].sub_blocks["keyframes"]
    tree, resize, _ = keyframe_steps(world)

    assert isinstance(resize, MiniMaxH3ResizeStep) and type(resize) is not MiniMaxH3ResizeStep
    assert type(tree["vae_encoder"].sub_blocks["keyframes"]) is type(encoder)
    assert ("input", "timed_keyframes") in resize.inputs


def test_a_pipeline_with_another_count_of_switches_is_refused(world):
    blocks = workflow_blocks()
    del blocks.sub_blocks["text_switch"]
    with pytest.raises(RuntimeError, match="3 workflow switches, 1 keyframe resize steps and 2 keyframe layouts"):
        child.insert_keyframe_steps(blocks)


def test_timed_keyframes_join_the_ends_in_the_order_of_their_frames(world):
    _, resize, _ = keyframe_steps(world)
    state = State(image="a", last_image="d", timed_keyframes=[("c", 90), ("b", 30)])

    resize(SimpleNamespace(vae_spatial_compression_ratio=16), state)

    assert state["keyframe_anchors"] == ("first", "frame:30", "frame:90", "last")
    assert state["keyframes"] == ["a", "b", "c", "d"]


def test_a_clip_without_a_timed_keyframe_keeps_the_resize_steps_own_result(world):
    _, resize, _ = keyframe_steps(world)
    state = State(image="a", last_image="d", timed_keyframes=None)

    resize(None, state)

    assert (state["keyframe_anchors"], state["keyframes"]) == (("first", "last"), ["a", "d"])


def test_a_timed_keyframe_sits_on_its_frames_rotary_time_and_the_ends_stay_diffusers_own(world):
    """Frame i sits at the text length plus i times 5/3, the clock each generated frame is on."""
    _, _, layout = keyframe_steps(world)
    tags, geometry = np.ones(10), (22, 4, 4, 122, (1, 2, 2), 2, 2, 0)

    timed = layout.build_packed_sequence(tags, *geometry, ("first", "frame:36", "last"))
    ends = MiniMaxH3PrepareLayoutStep.build_packed_sequence(tags, *geometry, ("first", "first", "last"))

    assert list(timed[0][10::4, 0]) == [10, 10 + 36 * 5 / 3, 10 + 999]
    assert np.array_equal(np.delete(timed[0], range(14, 18), 0), np.delete(ends[0], range(14, 18), 0))
    assert timed[5] == 12
    plain = MiniMaxH3PrepareLayoutStep.build_packed_sequence(tags, *geometry, ("first", "last"))
    assert np.array_equal(layout.build_packed_sequence(tags, *geometry, ("first", "last"))[0], plain[0])


def test_the_alignment_sentence_opens_a_prompt_only_when_a_keyframe_sits_inside_the_clip():
    assert child.aligned_prompt("A kite.", ["first", "last"], 73) == "A kite."
    assert child.aligned_prompt("A kite.", ["last"], 73) == "A kite."
    assert child.aligned_prompt(" A kite.", ["first", "frame:36", "last"], 73) == (
        "How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
        "0.00-second mark of the target video; Picture 2 (from Shot 1) aligns with the 1.50-second mark of the "
        "target video; Picture 3 (from Shot 1) aligns with the 3.04-second mark of the target video.\n\nA kite."
    )


def test_the_alignment_sentence_names_the_final_shot_and_is_not_written_twice():
    shots = child.aligned_prompt("[Shot 1] a kite. [Shot 2] a lake.", ["frame:12"], 73)
    assert shots.startswith("How the reference pictures align with the target video — Picture 1 (from Shot 2)")
    written = "How the reference pictures align with the target video — mine.\n\nA kite."
    assert child.aligned_prompt(written, ["frame:12"], 73) == written


def test_a_keyframe_inside_the_clip_is_fitted_and_timed_and_the_prompt_says_when(world):
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}

    child.run(pipe, {**job, "first": png(size=(40, 30)), "keyframes": [{"png": png(size=(20, 20)), "frame": 36}]})

    arguments = pipe.calls[-1]
    [(image, frame)] = arguments["timed_keyframes"]
    assert (image.size, frame) == ((32, 18), 36)
    assert "1.50-second mark" in arguments["prompt"] and arguments["prompt"].endswith("\n\np")
    child.run(pipe, {**job, "first": png(size=(40, 30))})
    assert "timed_keyframes" not in pipe.calls[-1] and pipe.calls[-1]["prompt"] == "p"


def fake_clip_av(monkeypatch, count, rotation=0.0, rate=30, video=True, sound=None):
    """PyAV over a clip of `count` 4 x 6 frames at `rate`, each frame's red value its index."""

    class Frame:
        def __init__(self, index):
            self.index = index
            self.rotation = rotation

        def to_ndarray(self, format):
            assert format == "rgb24"
            frame = np.zeros((4, 6, 3), dtype=np.uint8)
            frame[..., 0] = self.index
            return frame

    class Container:
        def __init__(self, source):
            self.read = 0
            stream = SimpleNamespace(average_rate=rate, guessed_rate=None)
            self.streams = SimpleNamespace(video=[stream] if video else [], audio=[] if sound is None else [sound])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, stream):
            for index in range(count):
                self.read += 1
                decoded.append(index)
                yield Frame(index)

    decoded = []
    monkeypatch.setitem(sys.modules, "av", fake_module("av", open=Container, FFmpegError=FFmpegError))
    return decoded


def test_a_reference_clip_is_decoded_in_memory_only_as_far_as_the_clip_being_made_lasts(world, monkeypatch):
    """73 frames at 24 fps last 3.04 s, which is 92 frames of a 30 fps clip, and one more."""
    decoded = fake_clip_av(monkeypatch, 400, rate=30)
    clip, fps = child.decode_clip(base64.b64encode(b"mp4").decode(), 73)
    assert (clip.shape, fps, len(decoded)) == ((93, 4, 6, 3), 30.0, 93)


@pytest.mark.parametrize("rotation", [90.0, -90.0])
def test_a_reference_clip_with_a_display_rotation_is_turned_upright(world, monkeypatch, rotation):
    fake_clip_av(monkeypatch, 5, rotation=rotation, rate=24)
    clip, _ = child.decode_clip(base64.b64encode(b"mp4").decode(), 73)
    assert clip.shape == (5, 6, 4, 3)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"video": False}, "holds no video"),
        ({"rate": 0}, "names no frame rate"),
        ({"count": 0}, "holds no frame"),
    ],
)
def test_a_reference_clip_the_child_cannot_read_is_refused_by_what_is_missing(world, monkeypatch, settings, message):
    fake_clip_av(monkeypatch, **{"count": 3, **settings})
    with pytest.raises(ValueError, match=message):
        child.decode_clip(base64.b64encode(b"mp4").decode(), 73)


def test_listed_references_keep_their_order_and_a_clip_carries_its_sound_only_when_asked(world, monkeypatch):
    pipe = child.load("m", "/local")
    pipe.components["audio_sampling_rate"] = 32000
    tracks = []
    monkeypatch.setattr(child, "decode_clip", lambda encoded, frames: (np.zeros((9, 4, 6, 3)), 25.0))
    monkeypatch.setattr(
        child, "decode_track", lambda encoded, rate, limit: tracks.append((encoded, limit)) or np.zeros((2, 4))
    )
    listed = [
        {"kind": "video", "data": "c1", "sound": True},
        {"kind": "picture", "png": png()},
        {"kind": "video", "data": "c2", "sound": False},
        {"kind": "audio", "data": "a1"},
    ]

    references = child.media_references(pipe, listed, 73)

    assert [reference[0] for reference in references] == ["clip", "picture", "clip", "track"]
    assert references[0][3] == ("tensor", (2, 4)) and references[0][4] == 32000
    assert references[2][3:] == (None, None)
    assert tracks == [("c1", 97333), ("a1", 97333)]


def test_a_run_with_listed_references_sets_the_reference_edge_and_skips_the_picture_form(world, monkeypatch):
    pipe = child.load("m", "/local")
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: ["listed", len(listed)])
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}

    child.run(
        pipe, {**job, "references": [{"kind": "picture", "png": png()}], "reference_edge": 288, "picture_edge": 512}
    )

    assert pipe.calls[-1]["references"] == ["listed", 1]
    assert pipe.components["canvas_short_edge"] == 288
    assert pipe.components["reference_image_short_edge"] == 512
    assert pipe.components["canvas_max_pixels"] == int(288 * 288 * 1344 / 768)


def test_an_edit_puts_its_source_on_the_canvas_of_the_clip_it_makes(world, monkeypatch):
    pipe = child.load("m", "/local")
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: ["listed", len(listed)])
    job = {"prompt": "p", "width": 1024, "height": 576, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}
    source = {"kind": "video", "data": "c291cmNl", "sound": True}

    child.run(
        pipe,
        {**job, "references": [source], "reference_edge": 576, "reference_pixels": 1024 * 576, "picture_edge": 512},
    )

    assert pipe.components["canvas_short_edge"] == 576
    assert pipe.components["canvas_max_pixels"] == 1024 * 576


def test_pins_beside_listed_references_go_in_fitted_on_their_frames(world, monkeypatch):
    # Remake lists its source clip and painted frames, and pins each painted frame as well.
    pipe = child.load("m", "/local")
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: ["listed", len(listed)])
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}
    listed = {"references": [{"kind": "picture", "png": png()}], "reference_edge": 288, "picture_edge": 512}

    child.run(pipe, {**job, **listed, "reference_keyframes": [{"png": png(size=(40, 30)), "frame": 36}]})
    [(image, frame)] = pipe.calls[-1]["reference_keyframes"]
    assert (image.size, frame) == ((32, 18), 36)
    child.run(pipe, {**job, **listed})
    assert "reference_keyframes" not in pipe.calls[-1]


def test_a_gateway_job_with_keyframes_and_a_clip_reaches_the_pipeline_with_each_keyframe_on_its_frame(
    world, monkeypatch
):
    """The gateway's own payload, through the child's run: the listed media go to diffusers as
    references in order, and the keyframes as (image, frame) pairs, fitted to the canvas."""
    from studio.l1_entities.video_job import VideoAudio, VideoClipReference, VideoJob, VideoReference
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        clip_payload,
    )

    pipe = child.load("m", "/local")
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: [entry["kind"] for entry in listed])
    stills = tuple(VideoReference("k.png", base64.b64decode(png(size=(40, 30))), frame, 1.0) for frame in (72, 0))
    job = VideoJob(
        "p",
        32,
        18,
        73,
        24,
        7,
        stills,
        clips=(VideoClipReference("c.mp4", b"clip", with_sound=True),),
        sounds=(VideoAudio(b"wav", "a.wav"),),
        order=("video", "audio"),
    )

    child.run(pipe, clip_payload(job))

    arguments = pipe.calls[-1]
    assert arguments["references"] == ["video", "audio"]
    assert [(image.size, frame) for image, frame in arguments["reference_keyframes"]] == [((32, 18), 0), ((32, 18), 72)]
    assert "image" not in arguments and "timed_keyframes" not in arguments


def test_a_square_grid_spans_zero_to_thirty_two_and_a_wide_one_is_centred_on_its_own_area():
    square, width = child.spatial_grid(4, 4, 2, 2)
    assert list(width) == [0, 16] and square.tolist() == [[0, 0], [0, 16], [16, 0], [16, 16]]
    wide, width = child.spatial_grid(2, 8, 1, 2)
    assert list(width) == [-16, 0, 16, 32] and wide.shape == (8, 2)


class TextTags(np.ndarray):
    def numpy(self):
        return np.asarray(self)


def reference_steps(world):
    child.load("m", "/local")
    tree = world.blocks.sub_blocks
    return tree["vae_encoder"].sub_blocks["ref2va"], tree["denoise"].sub_blocks["ref2va"].sub_blocks["prepare_layout"]


def test_keyframes_beside_references_are_encoded_after_them_and_the_layout_is_told_their_frames(world, monkeypatch):
    encoder, layout = reference_steps(world)
    monkeypatch.setattr(sys.modules["torch"], "from_numpy", lambda array: FakeTensorish(array), raising=False)
    components = SimpleNamespace(
        _execution_device="cuda", vae="vae", pixel_mean=0, pixel_std=1, keyframe_encode_seed=42
    )
    state = State(
        references=["picture"], reference_keyframes=[(Image.new("RGB", (4, 2)), 0), (Image.new("RGB", (4, 2)), 36)]
    )

    encoder(components, state)
    seen = []
    monkeypatch.setattr(child, "splice_keyframes", lambda packed, *rest: seen.append((packed, rest)) or "spliced")
    laid = State(state, tags=np.ones(3))
    layout(None, laid)

    assert state["condition_latents"] == ["ref 0", ("keyframe latent", 42), ("keyframe latent", 42)]
    assert seen == [(("built", ("ref 0",)), ((0, 36), 3, 4, 6, (1, 2, 2), 0))] and laid["packed"] == "spliced"
    assert ("input", "reference_keyframes") in encoder.inputs


class FakeTensorish:
    def __init__(self, array):
        self.array = array

    def to(self, device):
        return self

    def permute(self, *order):
        return self

    def __getitem__(self, index):
        return self


def test_a_run_without_reference_keyframes_encodes_and_packs_as_diffusers_does(world):
    encoder, layout = reference_steps(world)
    state = State(references=["picture"], reference_keyframes=None, tags=np.ones(3))
    encoder(None, state)
    layout(None, state)
    assert state["condition_latents"] == ["ref 0"]
    assert state["packed"] == ("built", ("ref 0",)) and layout.frames == ()


def test_a_keyframe_block_goes_in_at_the_first_target_audio_row_on_the_targets_clock(monkeypatch):
    """3 text rows, a 4-row picture, then 2 target audio rows from time 4 and 4 target video rows.
    A keyframe on frame 6 over a 4 x 4 latent frame adds 4 rows at 4 + 6 x 5/3."""
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda array: array))
    positions = np.zeros((13, 3))
    positions[7:9, 0] = 4
    tags = np.array([1, 1, 1, 0, 0, 0, 0, 2, 2, 0, 0, 0, 0])
    packed = tuple(
        array.view(Arrays) for array in (positions, tags, np.array([3, 4, 5, 6, 9, 10, 11, 12]), np.array([7, 8]))
    )

    spliced = child.splice_keyframes((*packed, "text", 4, 0), (6,), 3, 4, 4, (1, 2, 2), 0)

    positions, tags, video, audio, text, video_rows, audio_rows = spliced
    assert list(positions[7:11, 0]) == [14.0] * 4
    grid, _ = child.spatial_grid(4, 4, 2, 2)
    assert np.array_equal(positions[7:11, 1:], grid)
    assert list(tags[7:11]) == [0] * 4 and list(tags[11:13]) == [2, 2]
    assert list(video) == [3, 4, 5, 6, 7, 8, 9, 10, 13, 14, 15, 16] and list(audio) == [11, 12]
    assert (text, video_rows, audio_rows) == ("text", 8, 0)


def test_a_keyframe_block_goes_in_after_a_clips_own_sound_and_leaves_that_sound_where_it_was(monkeypatch):
    """2 text rows, a clip with its sound (2 audio rows, then 4 video rows), then 2 target audio
    rows from time 9 and 4 target video rows. The keyframe goes in at row 8, the first target
    audio row, and the clip's sound keeps rows 2 and 3."""
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda array: array))
    positions = np.zeros((14, 3))
    positions[8:10, 0] = 9
    tags = np.array([1, 1, 2, 2, 0, 0, 0, 0, 2, 2, 0, 0, 0, 0])
    video, audio = np.array([4, 5, 6, 7, 10, 11, 12, 13]), np.array([2, 3, 8, 9])
    packed = tuple(array.view(Arrays) for array in (positions, tags, video, audio))

    spliced = child.splice_keyframes((*packed, "text", 4, 2), (3,), 2, 4, 4, (1, 2, 2), 0)

    positions, tags, video, audio, _, video_rows, audio_rows = spliced
    assert list(positions[8:12, 0]) == [9 + 3 * child.ROPE_FRAME_RESCALE] * 4
    assert list(video) == [4, 5, 6, 7, 8, 9, 10, 11, 14, 15, 16, 17] and list(audio) == [2, 3, 12, 13]
    assert list(tags[2:4]) == [2, 2] and list(tags[12:14]) == [2, 2]
    assert (video_rows, audio_rows) == (8, 2)


def test_a_tree_without_one_reference_encoder_and_one_reference_layout_is_refused(world):
    blocks = workflow_blocks()
    blocks.sub_blocks["vae_encoder"].sub_blocks["ref2va"] = object()
    with pytest.raises(RuntimeError, match="0 reference encoders and 1 reference layouts"):
        child.insert_reference_keyframe_steps(blocks)


def test_pictures_with_keyframes_on_ref2va_carry_the_keyframes_fitted_and_the_picture_edge(world):
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}

    child.run(
        pipe,
        {
            **job,
            "pictures": [png()],
            "reference_keyframes": [{"png": png(size=(40, 30)), "frame": 36}],
            "picture_edge": 512,
        },
    )

    arguments = pipe.calls[-1]
    [(image, frame)] = arguments["reference_keyframes"]
    assert (image.size, frame, len(arguments["references"])) == ((32, 18), 36, 1)
    assert pipe.components["reference_image_short_edge"] == 512 and arguments["prompt"] == "p"
    child.run(pipe, {**job, "pictures": [png()], "picture_edge": 384})
    assert pipe.components["reference_image_short_edge"] == 384 and "reference_keyframes" not in pipe.calls[-1]


def test_a_job_that_lets_its_pins_go_installs_the_release_and_a_plain_job_holds_them(world, monkeypatch):
    installed = []
    monkeypatch.setattr(child, "install_pin_release", lambda: installed.append(child.PINS["until"]))
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}

    child.run(pipe, {**job, "pictures": [png()], "picture_edge": 512, "pins_until": 0.9})
    assert installed == [0.9]
    child.run(pipe, {**job, "pictures": [png()], "picture_edge": 512})
    assert installed == [0.9] and child.PINS["until"] is None


@pytest.mark.parametrize(("rate", "count", "frames"), [(24, 10, 10), (30, 10, 8), (12, 11, 22)])
def test_a_probe_counts_a_clips_frames_on_the_models_clock_without_cutting_it(world, monkeypatch, rate, count, frames):
    """diffusers holds frame i until slot floor(i * 24 / rate + 0.5), so 10 frames at 30 fps
    are 8 at 24, and 11 at 12 fps are 22. A probe counts every frame, past the clip's window."""
    decoded = fake_clip_av(monkeypatch, count, rate=rate)
    reply = child.probe_clips({"type": "probe", "clips": [{"index": 3, "kind": "video", "data": "AA=="}], "rate": 24})
    assert reply == {
        "clips": [{"index": 3, "frames": frames, "rate": 24.0, "width": 6, "height": 4, "has_audio": False}]
    }
    assert len(decoded) == count


@pytest.mark.parametrize(("rotation", "size"), [(0.0, (6, 4)), (90.0, (4, 6)), (-90.0, (4, 6)), (180.0, (6, 4))])
def test_a_probe_names_a_clips_upright_size_and_its_sound(world, monkeypatch, rotation, size):
    fake_clip_av(monkeypatch, 3, rotation=rotation, rate=24, sound=object())
    [clip] = child.probe_clips({"clips": [{"index": 0, "data": "AA=="}], "rate": 24})["clips"]
    assert ((clip["width"], clip["height"]), clip["has_audio"]) == (size, True)


def test_a_track_with_no_sound_stream_is_refused_as_silent_rather_than_crashing(world, monkeypatch):
    """A silent MP4 sent as a track or as a clip's own sound held no audio stream, and indexing
    one raised IndexError past every refusal, so the run failed as an engine error."""
    fake_av(monkeypatch, 2, streams=[stream(kind="video")])
    with pytest.raises(child.Rejected, match=child.DRIVE_SILENT):
        child.decode_track(base64.b64encode(b"mp4").decode(), 32000, 100)


@pytest.mark.parametrize("settings", [{"video": False}, {"rate": 0}, {"count": 0}])
def test_a_clip_the_probe_cannot_read_is_named_unreadable(world, monkeypatch, settings):
    fake_clip_av(monkeypatch, **{"count": 3, **settings})
    reply = child.probe_clips({"clips": [{"index": 0, "data": "AA=="}]})
    assert reply == {"clips": [{"index": 0, "error": "unreadable"}]}


def test_a_clip_pyav_cannot_open_is_named_unreadable(world, monkeypatch):
    fake_clip_av(monkeypatch, 3)

    def broken(source):
        raise FFmpegError("Invalid data found when processing input")

    monkeypatch.setattr(sys.modules["av"], "open", broken)
    assert child.probe_clips({"clips": [{"index": 1, "data": "AA=="}]})["clips"] == [
        {"index": 1, "error": "unreadable"}
    ]


def test_a_loaded_child_answers_a_probe_between_runs(world, monkeypatch, capsys):
    fake_clip_av(monkeypatch, 5, rate=24)
    monkeypatch.setattr(sys, "argv", ["child"])
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"type": "probe", "clips": [{"index": 0, "data": "AA=="}], "request_id": "p"}) + "\n"),
    )
    monkeypatch.setattr(child, "snapshot", lambda model, revision: "/local")

    assert child.main() == 0

    [reply] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert reply == {
        "clips": [{"index": 0, "frames": 5, "rate": 24.0, "width": 6, "height": 4, "has_audio": False}],
        "request_id": "p",
    }


def test_a_probe_child_loads_nothing_needs_no_gpu_and_refuses_a_run(world, monkeypatch, capsys):
    fake_clip_av(monkeypatch, 5, rate=24)
    sys.modules["torch"].cuda.is_available = lambda: False
    monkeypatch.setattr(child, "load", Mock(side_effect=AssertionError("a probe child loads no weights")))
    jobs = [
        json.dumps({"type": "probe", "clips": [{"index": 0, "data": "AA=="}], "request_id": "p"}),
        json.dumps({"request_id": "r"}),
    ]
    monkeypatch.setattr(sys, "argv", ["child", "--probe"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(jobs) + "\n"))

    assert child.main() == 0

    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies[0]["clips"] == [{"index": 0, "frames": 5, "rate": 24.0, "width": 6, "height": 4, "has_audio": False}]
    assert replies[1] == {
        "error": "RuntimeError: This child was started with --probe and runs no clip.",
        "request_id": "r",
    }


class Tensor:
    """A numpy array behind the torch calls the source steps make: device moves, reads back,
    the pixel arithmetic and the reshapes."""

    def __init__(self, array, device="cuda"):
        self.array = np.asarray(array)
        self.device = device

    @property
    def shape(self):
        return self.array.shape

    def cpu(self):
        return Tensor(self.array, "cpu")

    def numpy(self):
        return self.array

    def to(self, device):
        return Tensor(self.array, device)

    def float(self):
        return Tensor(self.array.astype(np.float32), self.device)

    def permute(self, *axes):
        return Tensor(self.array.transpose(axes), self.device)

    def div(self, value):
        return Tensor(self.array / value, self.device)

    def view(self, shape):
        return Tensor(self.array.reshape(shape), self.device)

    def mode(self):
        return self

    def __getitem__(self, index):
        return Tensor(self.array[index], self.device)

    def __sub__(self, other):
        return Tensor(self.array - other.array, self.device)

    def __truediv__(self, other):
        return Tensor(self.array / other.array, self.device)


@pytest.fixture
def tensors(world, monkeypatch):
    torch = sys.modules["torch"]
    monkeypatch.setattr(torch, "from_numpy", lambda array: Tensor(array, "cpu"), raising=False)
    monkeypatch.setattr(torch, "tensor", lambda values, device: Tensor(np.asarray(values), device), raising=False)
    return torch


def plan_rows(entry):
    """Every row's value in each column of a plan step."""
    *columns, indices = entry
    return [column.array[indices.array] for column in columns]


# Rows 0 and 1 are text, 2 a keyframe, 3 and 4 the clip's video, 5 and 6 its audio.
SOURCE_ROWS = np.array([3, 4])


def test_a_base_plan_step_puts_the_source_rows_at_one_and_leaves_the_text_on_the_schedule(tensors):
    step = (Tensor([0.3, 0.5, 0.999]), Tensor([0, 0, 2, 0, 0, 1, 1]))

    pinned = child.pinned_plan(step, SOURCE_ROWS)

    assert np.allclose(plan_rows(pinned)[0], [0.3, 0.3, 0.999, 1.0, 1.0, 0.5, 0.5])
    assert pinned[0].array.tolist() == pytest.approx([0.3, 0.5, 0.999, 1.0])
    assert all(part.device == "cuda" for part in pinned)


def test_a_flash_plan_step_puts_both_the_time_and_the_endpoint_of_the_source_rows_at_one(tensors):
    step = (Tensor([0.3, 0.5, 0.999]), Tensor([0.4, 0.6, 0.999]), Tensor([0, 0, 2, 0, 0, 1, 1]))

    times, endpoints = plan_rows(child.pinned_plan(step, SOURCE_ROWS))

    assert np.allclose(times, [0.3, 0.3, 0.999, 1.0, 1.0, 0.5, 0.5])
    assert np.allclose(endpoints, [0.4, 0.4, 0.999, 1.0, 1.0, 0.6, 0.6])


def source_state(**fields):
    state = {"source_video_rows": None, "num_condition_video_rows": 2, "num_keyframe_video_rows": 0, **fields}
    return SimpleNamespace(**state)


class VideoRows(AudioRows):
    pass


def test_without_a_source_the_hold_pin_and_release_change_nothing(world, monkeypatch):
    hold, pin, release, _ = child.source_steps()
    monkeypatch.setattr(child, "pinned_plan", lambda entry, target: pytest.fail("pinned without a source"))
    rows = VideoRows(8)
    state = source_state(latents=rows, row_timestep_plan=["step"], video_indices=Tensor([2, 3]))

    hold()(None, state)
    pin()(None, state)
    release()(None, state)

    assert (state.num_keyframe_video_rows, state.num_condition_video_rows, rows.written) == (2, 2, None)
    assert state.row_timestep_plan == ["step"] and state.saved


class Encoded:
    def __init__(self, count):
        self.shape = (count, 4)

    def to(self, rows):
        return ("source rows for", rows)


def test_a_source_fills_the_clips_video_rows_and_is_held_and_pinned_until_unpacking(world, monkeypatch):
    seen = []
    monkeypatch.setattr(child, "pinned_plan", lambda entry, target: seen.append((entry, target.tolist())) or "pinned")
    hold, pin, release, _ = child.source_steps()
    rows = VideoRows(8)
    state = source_state(
        source_video_rows=Encoded(6), latents=rows, row_timestep_plan=["a", "b"], video_indices=Tensor([2, 3, 4])
    )

    hold()(None, state)
    assert rows.written == (slice(2, None), ("source rows for", rows))
    assert (state.num_keyframe_video_rows, state.num_condition_video_rows) == (2, 8)

    state.num_keyframe_video_rows = 1
    pin()(None, state)
    assert seen == [("a", [3, 4]), ("b", [3, 4])] and state.row_timestep_plan == ["pinned", "pinned"]

    release()(None, state)
    assert state.num_condition_video_rows == 1


def test_a_source_of_another_length_than_the_clip_is_refused(world):
    hold, *_ = child.source_steps()
    state = source_state(source_video_rows=Encoded(5), latents=VideoRows(8))
    with pytest.raises(ValueError, match="encodes to 5 rows, where the clip has 6"):
        hold()(None, state)


def test_the_source_steps_declare_what_they_read_and_write(world):
    hold, pin, release, decode = child.source_steps()
    assert ("input", "source_video_rows") in hold().inputs
    assert ("output", "num_keyframe_video_rows") in hold().intermediate_outputs
    assert ("input", "row_timestep_plan") in pin().inputs and pin().intermediate_outputs == [
        ("output", "row_timestep_plan")
    ]
    assert release().inputs == [("input", "num_keyframe_video_rows")]
    assert release().intermediate_outputs == [("output", "num_condition_video_rows")]
    assert decode().inputs == [("input", "latents"), ("input", "source_video_rows")]


def test_the_video_decode_runs_for_a_clip_and_is_skipped_for_a_source(world):
    *_, decode = child.source_steps()
    clip = source_state()
    decode()(None, clip)
    assert clip.decoded

    held = source_state(source_video_rows="rows")
    decode()(None, held)
    assert held.videos is None and held.saved and not hasattr(held, "decoded")


CANVAS = {"min": 32, "max": 128, "step": 32, "most_pixels": 128 * 64}


@pytest.mark.parametrize(("size", "canvas"), [((64, 36), (64, 32)), ((50, 90), (64, 96)), ((40, 40), (32, 32))])
def test_a_source_is_read_on_its_own_size_on_the_grid(size, canvas):
    assert child.source_canvas(size[0], size[1], CANVAS) == canvas


CUDA_CANVAS = {"min": 256, "max": 1280, "step": 32, "most_pixels": 768 * 1344}


@pytest.mark.parametrize(
    ("size", "canvas"),
    # 1920 x 1080 fits at 1280 x 720 by its long side; 720 floors to 704, and 704 at 16:9 is
    # 1251.6, which floors to 1248. 1280 x 704 would be 2.3% wider than the picture.
    [
        ((1920, 1080), (1248, 704)),
        ((1080, 1920), (704, 1248)),
        ((1600, 1600), (992, 992)),
        ((3840, 2160), (1248, 704)),
    ],
)
def test_a_source_past_the_largest_side_or_area_is_fitted_with_its_ratio_kept(size, canvas):
    width, height = child.source_canvas(size[0], size[1], CUDA_CANVAS)
    assert (width, height) == canvas
    assert abs(width / height - size[0] / size[1]) < 32 / min(width, height)


@pytest.mark.parametrize("size", [(10, 10), (400, 20)])
def test_a_source_too_small_for_the_canvas_is_refused(size):
    with pytest.raises(
        child.Rejected, match=f"at least 64 pixels a side on the model's canvas; this one is {size[0]} x"
    ):
        child.source_canvas(size[0], size[1], {**CANVAS, "min": 64})


@pytest.mark.parametrize(("count", "window"), [(1, 73), (72, 73), (73, 73), (74, 90), (330, 345), (345, 345)])
def test_a_window_is_the_shortest_clip_on_the_grid_that_holds_the_source(count, window):
    assert child.window_frames(count) == window


def test_a_window_repeats_the_last_source_frame_and_refuses_a_longer_source():
    frames = np.arange(3).reshape(3, 1, 1, 1).astype(np.uint8)
    assert child.held_window(frames, 5).ravel().tolist() == [0, 1, 2, 2, 2]
    with pytest.raises(child.Rejected, match="runs 3 frames at 24 fps, past the 2"):
        child.held_window(frames, 2)


def fake_video_av(
    monkeypatch, times, codec="h264", rate=30, streams=True, size=(64, 36), failure=None, durations=None, sounds=()
):
    """PyAV with one picture stream whose frames show their own index in the red channel, and
    record no duration unless `durations` gives one per frame, in hundredths of a second. The
    file also holds the sound `sounds`, none by default."""
    durations = durations or [0] * len(times)

    class Frame:
        def __init__(self, time, index):
            self.time, self.index = time, index
            self.duration, self.time_base = durations[index], 0.01

        def to_image(self):
            return Image.new("RGB", size, (self.index, 0, 0))

    stream = SimpleNamespace(
        type="video",
        start_time=None,
        codec_context=SimpleNamespace(name=codec, width=size[0], height=size[1]),
        average_rate=rate,
    )

    class Streams(list):
        def __init__(self):
            super().__init__([*([stream] if streams else []), *sounds])
            self.video = [stream] if streams else []
            self.audio = list(sounds)

    class Container:
        def __init__(self, source):
            if failure is not None:
                raise failure
            self.streams = Streams()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, picture):
            return [Frame(time, index) for index, time in enumerate(times)]

    monkeypatch.setitem(sys.modules, "av", fake_module("av", open=Container, FFmpegError=FFmpegError))


def read(times, max_seconds=10.0):
    return child.read_source(base64.b64encode(b"clip").decode(), CANVAS, max_seconds)


def test_a_picture_that_starts_late_is_read_from_its_first_frame_with_no_padding(monkeypatch):
    """A picture that starts 0.083 s into its file, beside a sound at 0, is 73 frames, not 75."""
    fake_video_av(monkeypatch, [0.083 + index / 24 for index in range(73)], rate=24)
    source = read(None)
    assert len(source["frames"]) == 73 and source["duration"] == pytest.approx(73 / 24)
    assert [int(frame[0, 0, 0]) for frame in source["frames"][:2]] == [0, 1]


def test_a_30_fps_source_is_read_at_24_fps_by_the_frame_each_instant_shows(monkeypatch):
    times = [index / 30 for index in range(30)]
    fake_video_av(monkeypatch, [*times[:5], None, *times[5:]])

    source = read(times)

    shown = source["frames"][:, 0, 0, 0].tolist()
    # The frame at index 5 has no time and is skipped, so every later index is one higher.
    expected = [max(i for i, time in enumerate(times) if time <= k / 24 + 1e-9) for k in range(24)]
    assert shown == [index + (index >= 5) for index in expected]
    assert source["frames"].shape == (24, 32, 64, 3)
    assert (source["width"], source["height"], source["duration"], source["fps"]) == (64, 32, pytest.approx(1.0), 30.0)
    assert (source["picture_width"], source["picture_height"], source["picture_frames"]) == (64, 36, 30)


def test_a_source_without_a_stated_rate_takes_its_rate_from_its_frames(monkeypatch):
    fake_video_av(monkeypatch, [index / 20 for index in range(21)], rate=None)
    assert read(None)["fps"] == pytest.approx(20.0)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"streams": False}, "has no picture"),
        ({"codec": "mjpeg"}, "picture is mjpeg, which an MP4 cannot carry"),
        ({"times": [0.0]}, "fewer than two frames"),
        ({"times": [0.0, 1.0], "durations": [0, 100]}, r"at most 1\.5 s; this one is 2\.00 s"),
        ({"times": [0.0, 1.48]}, r"at most 1\.5 s; this one is 1\.51 s"),
        ({"failure": FFmpegError("Invalid data")}, "cannot be read: FFmpegError: Invalid data"),
        ({"failure": ValueError("bad header")}, "cannot be read: ValueError: bad header"),
    ],
)
def test_a_source_the_child_cannot_hold_is_refused_before_the_gpu(monkeypatch, settings, message):
    fake_video_av(monkeypatch, **{"times": [0.0, 0.5], **settings})
    with pytest.raises(child.Rejected, match=message):
        read(None, max_seconds=1.5)


def test_the_source_picture_is_the_vae_posterior_mean_normalized_and_packed(tensors):
    seen = {}

    class Vae:
        config = SimpleNamespace(latents_mean=[1.0, 2.0], latents_std=[2.0, 4.0])

        def parameters(self):
            return iter([SimpleNamespace(device="cuda")])

        def encode(self, pixels, return_dict):
            seen["pixels"] = pixels.array
            return [Tensor(np.full((1, 2, 1, 1, 1), 5.0))]

    pipe = SimpleNamespace(vae=Vae(), pixel_mean=(0.0, 0.0, 0.1), pixel_std=(1.0, 2.0, 1.0), patch_size=(1, 2, 2))
    frames = np.full((2, 1, 1, 3), 51, dtype=np.uint8)

    label, latents, patch = child.source_rows(pipe, frames)

    assert seen["pixels"].shape == (1, 3, 2, 1, 1)
    assert seen["pixels"][0, :, 0, 0, 0] == pytest.approx([0.2, 0.1, 0.1])
    assert (label, patch) == ("rows of", (1, 2, 2))
    assert latents.array.ravel().tolist() == [2.0, 0.75]


class Packet:
    """A picture packet: its bytes, its times in thousandths, and the stream it is muxed to."""

    time_base = 0.001

    def __init__(self, data, dts=0, pts=None):
        self.data, self.dts = data, dts
        self.pts = dts if pts is None else pts

    def __bytes__(self):
        return self.data


def box(kind, size):
    return size.to_bytes(4, "big") + kind + bytes(size - 8)


def fake_mux_av(monkeypatch, packets, start_time=None, clips=None):
    """PyAV reading `packets` off a source and recording what each new MP4 is given. A first pass
    writes a 24-byte index; the pass with room kept for it writes `clip`. `clips` maps a clip's
    bytes to its sound track count and picture packets, for the checks that read it back."""
    record = SimpleNamespace(passes=[], frames=[])
    picture = SimpleNamespace(start_time=start_time, time_base=0.001)

    class Track:
        def encode(self, frame):
            return [("sound", frame)] if frame is not None else [("flush",)]

    class Output:
        def __init__(self, target, options):
            self.target, self.options, self.muxed = target, options, []
            record.passes.append(self)

        def add_stream_from_template(self, template):
            record.template = template
            return "copied"

        def add_stream(self, codec, rate, layout):
            record.track = (codec, rate, layout)
            return Track()

        def mux(self, packet):
            self.muxed.append(packet)

    class Source:
        def __init__(self, data):
            audio, stored = (clips or {}).get(data, (0, packets))
            self.streams = SimpleNamespace(video=[picture], audio=[None] * audio)
            self.stored = stored

        def demux(self, stream):
            # A demux reads fresh packets each time, so a shift on one pass leaves the next alone.
            return [Packet(packet.data, packet.dts, packet.pts) for packet in self.stored]

    class Open:
        def __init__(self, target, mode="r", format=None, options=None):
            self.target = target
            self.opened = Output(target, options) if mode == "w" else Source(target.getvalue())

        def __enter__(self):
            return self.opened

        def __exit__(self, *_):
            if isinstance(self.opened, Output):
                self.target.write(b"clip" if self.opened.options else box(b"ftyp", 8) + box(b"moov", 24))
            return False

    class AudioFrame:
        @staticmethod
        def from_ndarray(wave, format, layout):
            frame = SimpleNamespace(wave=wave, format=format, layout=layout)
            record.frames.append(frame)
            return frame

    monkeypatch.setitem(sys.modules, "av", fake_module("av", open=Open, AudioFrame=AudioFrame))
    return record


def test_the_new_sound_rides_on_the_source_picture_from_its_first_frame_with_the_index_first(monkeypatch):
    packets = [Packet(b"a", dts=500), Packet(b"none", dts=None), Packet(b"b", dts=480, pts=520)]
    record = fake_mux_av(monkeypatch, packets, start_time=500)
    sound = np.stack([np.linspace(-2, 2, 6), np.ones(6)]).astype(np.float32)

    clip = child.mux_sound(b"source", sound, 4, duration=2.0)

    # The first pass learns the 24-byte index; the second keeps room for it and is the clip.
    assert clip == b"clip" and [one.options for one in record.passes] == [{}, {"moov_size": "4120"}]
    assert record.track == ("aac", 4, "stereo")
    frame = record.frames[-1]
    # Cut to two seconds at 4 Hz, clipped to [-1, 1], padded with silence, from time 0.
    assert frame.wave.shape == (2, 8) and frame.wave[0, 0] == -1.0 and frame.wave[0, 5] == 1.0
    assert frame.wave[:, 6:].tolist() == [[0.0, 0.0], [0.0, 0.0]]
    assert (frame.sample_rate, frame.pts) == (4, 0)
    muxed = record.passes[-1].muxed
    # The picture's first frame becomes time 0, and every packet keeps its distance from it.
    assert [(packet.stream, bytes(packet), packet.pts, packet.dts) for packet in muxed[:2]] == [
        ("copied", b"a", 0, 0),
        ("copied", b"b", 20, -20),
    ]
    assert muxed[2:] == [("sound", frame), ("flush",)]


def test_a_source_picture_without_a_start_time_keeps_its_packet_times(monkeypatch):
    record = fake_mux_av(monkeypatch, [Packet(b"a", dts=7)], start_time=None)
    child.mux_sound(b"source", np.zeros((2, 2), dtype=np.float32), 4, duration=1.0)
    assert record.passes[-1].muxed[0].pts == 7 and record.frames[-1].wave.shape == (2, 4)


def test_the_boxes_of_an_mp4_are_read_with_their_sizes_large_and_open_ended():
    large = (1).to_bytes(4, "big") + b"mdat" + (24).to_bytes(8, "big") + bytes(8)
    data = box(b"ftyp", 8) + large + (0).to_bytes(4, "big") + b"free" + bytes(4)
    assert child.mp4_boxes(data) == [(b"ftyp", 8), (b"mdat", 24), (b"free", 12)]


@pytest.mark.parametrize(
    ("delivered", "message"),
    [
        ((0, [Packet(b"a")]), "carries 0 sound tracks"),
        ((1, [Packet(b"a"), Packet(b"x")]), "picture packets differ"),
        ((1, [Packet(b"a", dts=40)]), "picture packets differ"),
    ],
)
def test_a_clip_that_lost_its_sound_or_changed_its_picture_is_an_engine_failure(monkeypatch, delivered, message):
    fake_mux_av(monkeypatch, [], clips={b"source": (1, [Packet(b"a")]), b"clip": delivered})
    with pytest.raises(RuntimeError, match=message):
        child.checked_mux(b"source", b"clip")


def test_a_clip_with_the_source_packets_at_their_times_and_one_sound_track_passes(monkeypatch):
    """The source started late and the clip at 0: each packet keeps its time from the start."""
    stored = [Packet(b"a", dts=1400), Packet(b"skip", dts=None), Packet(b"b", dts=1433)]
    record = fake_mux_av(monkeypatch, [], start_time=1400, clips={b"source": (1, stored)})
    record.template = None
    fake = sys.modules["av"]
    late = fake.open

    class Clip:
        def __init__(self, target, *args, **settings):
            self.inner = late(target, *args, **settings)
            if target.getvalue() == b"clip":
                self.inner.opened.stored = [Packet(b"a", dts=0), Packet(b"b", dts=33)]
                self.inner.opened.streams.video = [SimpleNamespace(start_time=0, time_base=0.001)]
                self.inner.opened.streams.audio = [None]

        def __enter__(self):
            return self.inner.opened

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(fake, "open", Clip)
    child.checked_mux(b"source", b"clip")


def test_video_to_audio_holds_the_source_shows_its_first_frame_and_delivers_its_picture(world, monkeypatch):
    frames = np.arange(3).reshape(3, 1, 1, 1).repeat(3, axis=3).astype(np.uint8)
    source = {
        "frames": frames,
        "width": 1,
        "height": 1,
        "duration": 0.125,
        "fps": 29.97,
        "picture_width": 1920,
        "picture_height": 1080,
        "picture_frames": 4,
    }
    seen = {}
    monkeypatch.setattr(
        child, "read_source", lambda encoded, canvas, seconds: seen.update(read=(canvas, seconds)) or source
    )
    monkeypatch.setattr(child, "source_rows", lambda pipe, window: seen.update(window=window) or "rows")
    monkeypatch.setattr(
        child, "mux_sound", lambda data, sound, rate, duration: seen.update(mux=(data, sound, rate, duration)) or b"out"
    )
    monkeypatch.setattr(child, "checked_mux", lambda data, delivered: seen.update(checked=(data, delivered)))
    pipe = child.load("m", "/local")
    pipe.sound = Tensor(np.ones((2, 3)))
    job = {"prompt": "rain", "source": base64.b64encode(b"src").decode(), "canvas": "c", "max_seconds": 14.375}

    reply = child.run(pipe, {**job, "steps": 6, "forwards": 5, "seed": 9})

    call = pipe.calls[-1]
    assert seen["read"] == ("c", 14.375)
    assert seen["window"].shape[0] == 73 and seen["window"][-1, 0, 0, 0] == 2
    assert (call["num_frames"], call["width"], call["height"], call["generator"]) == (73, 1, 1, ("generator", 9))
    assert call["source_video_rows"] == "rows" and call["output"] == ["audio", "sampling_rate"]
    assert np.asarray(call["image"]).ravel().tolist() == [0, 0, 0]
    data, sound, rate, duration = seen["mux"]
    assert (data, rate, duration, sound.shape) == (b"src", 32000, 0.125, (2, 3))
    assert seen["checked"] == (b"src", b"out")
    assert reply == {
        "mp4": base64.b64encode(b"out").decode(),
        "width": 1920,
        "height": 1080,
        "frames": 4,
        "frame_rate": 29.97,
        "steps": 5,
    }


MLX_LAYOUT = json.loads((Path(__file__).with_name("mlx_carried_layout.json")).read_text())
WINDOW = {"frames": 7, "height": 4, "width": 6, "audio": 12, "patch": (1, 2, 2), "channels": 2}


@pytest.mark.parametrize(
    ("case", "anchors", "offset"), [("first", ("first",), 0.0), ("first_last", ("first", "last"), 0.25)]
)
def test_the_carried_layout_is_the_mlx_engines_row_for_row(case, anchors, offset):
    wanted = MLX_LAYOUT[case]

    layout = child.carried_layout(7, WINDOW, anchors, {"frames": 5, "audio": 30, "offset": offset})

    assert np.array_equal(layout["positions"].astype(np.float32), np.asarray(wanted["positions"], dtype=np.float32))
    assert layout["video"].tolist() == wanted["video"] and layout["audio"].tolist() == wanted["audio"]
    assert (layout["condition_video"], layout["condition_audio"]) == (
        wanted["condition_video"],
        wanted["condition_audio"],
    )


def test_a_last_keyframe_moved_inside_the_window_sits_on_its_own_frame():
    carried = {"frames": 5, "audio": 30, "offset": 0.0}

    layout = child.carried_layout(7, WINDOW, ("first", "frame:9"), carried)

    target = 7 + child.rope_span(5)
    # The second keyframe block follows the five carried frames and the first keyframe, six rows each.
    assert layout["positions"][7 + 6 * 6, 0] == pytest.approx(target + 9 * 5 / 3)
    assert child.anchor_time("frame:21", 7, target) == pytest.approx(child.anchor_time("last", 7, target))


class Tags(np.ndarray):
    def to(self, dtype):
        return np.asarray(self, dtype=dtype)


@pytest.fixture
def layout_torch(world, monkeypatch):
    torch = sys.modules["torch"]
    for name, value in (
        ("from_numpy", lambda array: array),
        ("empty", lambda length, dtype: np.zeros(length, dtype=dtype)),
        ("long", np.int64),
        ("arange", np.arange),
        ("cat", lambda parts: Tensor(np.concatenate([part.array for part in parts]))),
    ):
        monkeypatch.setattr(torch, name, value, raising=False)
    return torch


def layout_state(**fields):
    tags = np.array([1] * 6 + [0]).view(Tags)
    state = {
        "history_latents": None,
        "history_audio_rows": None,
        "history_audio_offset": None,
        "last_frame": None,
        "layout_arguments": (tags, 7, 4, 6, 12, (1, 2, 2), 2, 2, 0, ("first", "last")),
        **fields,
    }
    return SimpleNamespace(**state)


def test_without_carried_rows_the_layout_is_diffusers_own(layout_torch):
    layout, *_ = child.history_steps()
    state = layout_state()

    layout()(SimpleNamespace(audio_channels=2), state)

    plain = MiniMaxH3PrepareLayoutStep.build_packed_sequence(*state.layout_arguments)
    assert np.array_equal(state.layout[0], plain[0]) and state.layout[1:] == plain[1:]


def test_without_carried_rows_a_keyframe_inside_the_clip_keeps_the_timed_layout(layout_torch):
    """The carried layout is the one `fl2va` layout, so a keyframe on frame 36 sits at the text
    length plus 36 times 5/3, as `timed_layout` places it."""
    layout, *_ = child.history_steps()
    state = layout_state()
    state.layout_arguments = (*state.layout_arguments[:-1], ("first", "frame:36", "last"))

    layout()(SimpleNamespace(audio_channels=2), state)

    rows = (4 // 2) * (6 // 2)
    assert set(state.layout[0][7 + rows : 7 + 2 * rows, 0]) == {7 + 36 * 5 / 3}


def test_carried_rows_take_the_mlx_layout_with_tags_and_moved_last_keyframe(layout_torch):
    layout, *_ = child.history_steps()
    state = layout_state(
        history_latents=Tensor(np.zeros((1, 4, 5, 4, 6))),
        history_audio_rows=Tensor(np.zeros((60, 8))),
        history_audio_offset=0.25,
        last_frame=9,
    )

    layout()(SimpleNamespace(audio_channels=2), state)

    positions, tags, video, audio, text, condition_video, condition_audio = state.layout
    wanted = child.carried_layout(7, WINDOW, ("first", "frame:9"), {"frames": 5, "audio": 30, "offset": 0.25})
    assert np.array_equal(positions, wanted["positions"])
    assert tags[:7].tolist() == [1] * 6 + [0] and set(tags[audio].tolist()) == {2} and set(tags[video].tolist()) == {0}
    assert text.tolist() == list(range(7)) and (condition_video, condition_audio) == (42, 60)


def test_a_moved_last_keyframe_alone_takes_the_carried_layout_with_nothing_carried(layout_torch):
    layout, *_ = child.history_steps()
    state = layout_state(last_frame=3)

    layout()(SimpleNamespace(audio_channels=2), state)

    wanted = child.carried_layout(7, WINDOW, ("first", "frame:3"), {"frames": 0, "audio": 0, "offset": 0.0})
    assert np.array_equal(state.layout[0], wanted["positions"]) and state.layout[5:] == (12, 0)


def test_the_carried_picture_leads_the_conditioning_and_the_carried_sound_leads_the_audio(layout_torch):
    _, prepend, hold = child.history_steps()
    state = SimpleNamespace(
        history_latents="carried",
        condition_latents=["first", "last"],
        history_audio_rows=Tensor([[1.0]]),
        audio_latents=Tensor([[2.0], [3.0]]),
    )

    prepend()(None, state)
    hold()(None, state)

    assert state.condition_latents == ["carried", "first", "last"]
    assert state.audio_latents.array.ravel().tolist() == [1.0, 2.0, 3.0]


def test_without_carried_rows_the_conditioning_and_audio_stay_as_they_are(layout_torch):
    _, prepend, hold = child.history_steps()
    audio = Tensor([[2.0]])
    state = SimpleNamespace(
        history_latents=None, condition_latents=["first"], history_audio_rows=None, audio_latents=audio
    )

    prepend()(None, state)
    hold()(None, state)

    assert state.condition_latents == ["first"] and state.audio_latents is audio and state.saved


def test_the_history_steps_declare_what_they_read_and_write(layout_torch):
    layout, prepend, hold = child.history_steps()

    assert [name for _, name in layout().inputs] == [
        "keyframe_anchors",
        "history_latents",
        "history_audio_rows",
        "history_audio_offset",
        "last_frame",
    ]
    assert [name for _, name in prepend().inputs] == ["history_latents", "condition_latents"]
    assert [name for _, name in hold().inputs] == ["history_audio_rows", "audio_latents"]
    assert prepend().intermediate_outputs == [("output", "condition_latents")]
    assert hold().intermediate_outputs == [("output", "audio_latents")]


def test_the_fl2va_workflow_carries_history_around_its_conditioning(world):
    child.build_pipeline("/weights")

    steps = list(world.blocks.sub_blocks["denoise"].sub_blocks["fl2va"].sub_blocks)
    assert steps[:5] == [
        "prepare_layout",
        "prepend_history",
        "prepare_condition_latents",
        "prepare_latents",
        "prepare_latents_fl2va",
    ]
    assert steps[5] == "hold_history_audio"
    layout = world.blocks.sub_blocks["denoise"].sub_blocks["fl2va"].sub_blocks["prepare_layout"]
    assert type(layout).__name__ == "CarriedLayout"


def test_the_carried_frames_are_one_vae_clip_sampled_at_the_keyframe_seed(tensors, monkeypatch):
    seen = {}

    class Posterior:
        def __init__(self, moments):
            seen["moments"] = moments

        def sample(self, generator):
            seen["generator"] = generator
            return Tensor(np.full((1, 2, 5, 1, 1), 5.0))

    monkeypatch.setitem(
        sys.modules,
        "diffusers.models.autoencoders.vae",
        fake_module("diffusers.models.autoencoders.vae", DiagonalGaussianDistribution=Posterior),
    )
    monkeypatch.setattr(sys.modules["torch"], "float16", "float16", raising=False)
    monkeypatch.setattr(
        sys.modules["torch"], "tensor", lambda values, device="cpu": Tensor(np.asarray(values), device), raising=False
    )

    class Vae:
        config = SimpleNamespace(latents_mean=[1.0, 2.0], latents_std=[2.0, 4.0])

        def parameters(self):
            return iter([SimpleNamespace(device="cuda")])

        def _encode_clip(self, pixels):
            seen["pixels"] = pixels.array
            return "moments"

    pipe = SimpleNamespace(vae=Vae(), pixel_mean=(0.0, 0.0, 0.1), pixel_std=(1.0, 2.0, 1.0), keyframe_encode_seed=42)
    frames = np.full((17, 1, 1, 3), 51, dtype=np.uint8)

    latents = child.history_latents(pipe, frames)

    assert seen["pixels"].shape == (1, 3, 17, 1, 1) and seen["pixels"][0, :, 0, 0, 0] == pytest.approx([0.2, 0.1, 0.1])
    assert seen["moments"] == "moments" and seen["generator"] == ("generator", 42)
    assert latents.array.ravel().tolist() == [2.0] * 5 + [0.75] * 5


def test_fit_cuts_or_pads_a_sound_to_its_length():
    wave = np.ones((2, 3), dtype=np.float32)

    assert child.fit(wave, 2).shape == (2, 2)
    assert child.fit(wave, 5)[:, 3:].tolist() == [[0, 0], [0, 0]]


@pytest.mark.parametrize(
    ("facts", "decoded", "wanted"),
    [
        ({"has_sound": False}, None, 0),
        ({"has_sound": True}, np.ones((2, 4), np.float32), 4),
        ({"has_sound": True}, child.Rejected(child.DRIVE_SILENT), 0),
        ({"has_sound": True}, child.Rejected(child.DRIVE_PAST_END), 0),
    ],
)
def test_a_source_sound_is_read_from_its_first_picture_and_silence_stands_in_for_none(
    monkeypatch, facts, decoded, wanted
):
    seen = []

    def decode(encoded, rate, limit, start):
        seen.append((encoded, rate, limit, start))
        if isinstance(decoded, Exception):
            raise decoded
        return decoded

    monkeypatch.setattr(child, "decode_track", decode)
    source = {"duration": 2.0, "picture_start": 0.1, **facts}

    sound = child.source_sound("clip", source, 32000)

    assert sound.shape == (2, wanted)
    assert seen == ([("clip", 32000, 96000, 3200)] if facts["has_sound"] else [])


def test_an_unreadable_source_sound_is_refused_as_a_drive_is(monkeypatch):
    def unreadable(*_):
        raise child.Rejected(child.DRIVE_UNREADABLE)

    monkeypatch.setattr(child, "decode_track", unreadable)

    with pytest.raises(child.Rejected, match=r"^drive_unreadable$"):
        child.source_sound("clip", {"has_sound": True, "duration": 1.0, "picture_start": 0.0}, 32000)


def test_the_carried_sound_is_whole_latents_ending_with_the_first_window_frame(world, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        child, "drive_rows", lambda vae, wave, latents: seen.update(wave=wave, latents=latents) or "rows"
    )
    pipe = world.pipe
    pipe.components["audio_vae"] = SimpleNamespace(hop_length=800)
    sound = np.arange(2 * 30000, dtype=np.float32).reshape(2, 30000)

    carried = child.carried_sound(pipe, sound, 20)

    # 20 frames at 24 fps hold 26,667 samples; the last 18 frames are 24,000, which is 30 latents.
    assert carried == {"history_audio_rows": "rows", "history_audio_offset": 0.0}
    assert seen["latents"] == 30 and seen["wave"].shape == (2, 24000)
    assert seen["wave"][0, -1] == 26666 and seen["wave"][0, 0] == 2667


def fake_encode_av(monkeypatch, frames):
    """PyAV that decodes `frames`, each (pts, duration, colour) in thousandths, and records each
    frame the encoder takes and each packet the muxer writes."""
    record = SimpleNamespace(encoded=[], muxed=[], options=None)

    class Stream:
        codec_context = SimpleNamespace(time_base=None)

        def encode(self, frame):
            record.encoded.append(None if frame is None else (frame.pts, frame.time_base, frame.colour))
            return ["packet"]

    record.encoder = Stream.codec_context

    class Output:
        def __init__(self, target):
            self.target = target

        def add_stream(self, codec, rate, options):
            record.options = (codec, rate, options)
            return Stream()

        def mux(self, packet):
            record.muxed.append(packet)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.target.write(b"pictures")
            return False

    class Frame:
        time_base = Fraction(1, 1000)

        def __init__(self, pts, duration, colour):
            self.pts, self.duration, self.colour = pts, duration, colour

        def to_image(self):
            return Image.new("RGB", (4, 4), (self.colour, 0, 0))

    class Source:
        def __init__(self):
            self.streams = SimpleNamespace(video=[SimpleNamespace(average_rate=Fraction(25))])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, picture):
            return [Frame(*frame) for frame in frames]

    def open_file(target, mode="r", format=None):
        return Output(target) if mode == "w" else Source()

    def from_image(image):
        return SimpleNamespace(pts=None, time_base=None, colour=image.getpixel((0, 0))[0])

    monkeypatch.setitem(
        sys.modules, "av", fake_module("av", open=open_file, VideoFrame=SimpleNamespace(from_image=from_image))
    )
    return record


def test_the_extended_pictures_keep_each_source_time_and_follow_its_end_at_24_fps(monkeypatch):
    # A frame at 1.0 s, a frame with no time, then the last one at 1.1 s with no recorded duration.
    record = fake_encode_av(monkeypatch, [(1000, 100, 10), (None, 0, 99), (1100, 0, 20)])
    new = [Image.new("RGB", (4, 4), (colour, 0, 0)) for colour in (30, 40)]

    data, end = child.extend_pictures(b"source", new, 2, 2)

    # The last frame lasts one frame at 25 fps, so the source ends at 0.14 s on its own clock.
    assert (data, end) == (b"pictures", 16800)
    assert record.options == ("libx264", 24, {"crf": "18", "bf": "0"})
    ticks = Fraction(1, child.TICKS)
    assert record.encoded == [(0, ticks, 10), (12000, ticks, 20), (16800, ticks, 30), (21800, ticks, 40), None]
    assert record.muxed == ["packet"] * 5
    encoder = record.encoder
    assert (encoder.color_primaries, encoder.color_trc, encoder.colorspace, encoder.color_range) == child.COLOURS


def test_labelled_sends_the_picture_through_the_header_filter_and_copies_the_sound(monkeypatch):
    # The filter holds the first picture packet back, as a real one may, and gives it at the flush.
    picture, sound = SimpleNamespace(index=0), SimpleNamespace(index=1)
    packets = [
        SimpleNamespace(name="p0", stream=picture, dts=0),
        SimpleNamespace(name="s0", stream=sound, dts=0),
        SimpleNamespace(name="p1", stream=picture, dts=1),
        SimpleNamespace(name="end", stream=picture, dts=None),
    ]
    seen = SimpleNamespace(muxed=[], filter=None)

    class Streams(list):
        video = (picture,)

    class Clip:
        streams = Streams([picture, sound])

        def __init__(self, target):
            self.target = target

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def demux(self):
            return packets

        def add_stream_from_template(self, stream):
            return ("copy", stream.index)

        def mux(self, packet):
            seen.muxed.append((packet.name, packet.stream))
            self.target.write(packet.name.encode())

    class Header:
        def __init__(self, description, source, copied):
            seen.filter = (description, source, copied)
            self.held = None

        def filter(self, packet):
            ready, self.held = self.held, packet
            return [ready] if ready else None

    bitstream = SimpleNamespace(BitStreamFilterContext=Header)
    monkeypatch.setitem(
        sys.modules, "av", fake_module("av", open=lambda target, *_, **__: Clip(target), bitstream=bitstream)
    )

    assert child.labelled(b"clip") == b"s0p0p1"
    assert seen.muxed == [("s0", ("copy", 1)), ("p0", ("copy", 0)), ("p1", ("copy", 0))]
    names = "colour_primaries=1:transfer_characteristics=1:matrix_coefficients=6:video_full_range_flag=0"
    assert seen.filter == (f"h264_metadata={names}", picture, ("copy", 0))


def extend_world(world, monkeypatch, count, last=None, added=24):
    frames = np.arange(count).reshape(count, 1, 1, 1).repeat(3, axis=3).astype(np.uint8)
    source = {"frames": frames, "width": 1, "height": 1, "duration": count / 24, "picture_frames": count + 1}
    seen = {}
    monkeypatch.setattr(
        child, "read_source", lambda encoded, canvas, seconds: seen.update(read=(canvas, seconds)) or source
    )
    monkeypatch.setattr(child, "source_sound", lambda encoded, facts, rate: np.ones((2, 32000), np.float32))
    monkeypatch.setattr(child, "history_latents", lambda pipe, carried: seen.update(carried=carried) or "carried")
    monkeypatch.setattr(
        child, "carried_sound", lambda pipe, sound, frames: {"history_audio_rows": "heard", "history_audio_offset": 0.5}
    )
    monkeypatch.setattr(
        child,
        "extend_pictures",
        lambda data, new, width, height: seen.update(pictures=(data, list(new), width, height)) or (b"pics", 120000),
    )
    monkeypatch.setattr(
        child, "mux_sound", lambda data, sound, rate, duration: seen.update(mux=(data, sound, rate, duration)) or b"out"
    )
    pipe = child.load("m", "/local")
    pipe.sound = Tensor(np.full((2, 64000), 2.0))
    job = {
        "prompt": "rain",
        "source": base64.b64encode(b"src").decode(),
        "canvas": "c",
        "max_seconds": 6.0,
        "extend_frames": added,
        "steps": 9,
        "forwards": 8,
        "seed": 3,
    }
    if last is not None:
        job["last"] = last
    return pipe, job, seen


def test_an_extend_anchors_the_source_end_carries_its_tail_and_delivers_the_new_frames(world, monkeypatch):
    pipe, job, seen = extend_world(world, monkeypatch, 30, last=png())

    reply = child.run(pipe, job)

    call = pipe.calls[-1]
    assert seen["read"] == ("c", 6.0)
    assert (call["num_frames"], call["num_inference_steps"], call["generator"]) == (73, 9, ("generator", 3))
    assert np.asarray(call["image"]).ravel().tolist() == [29, 29, 29]
    assert call["last_image"].size == (8, 8) and call["last_frame"] == 24
    assert seen["carried"][:, 0, 0, 0].tolist() == list(range(12, 29))
    assert (call["history_latents"], call["history_audio_rows"], call["history_audio_offset"]) == (
        "carried",
        "heard",
        0.5,
    )
    data, new, width, height = seen["pictures"]
    assert (data, len(new), width, height) == (base64.b64decode(job["source"]), 24, 1, 1)
    pictures, sound, rate, duration = seen["mux"]
    # The source ends at 1 s: its sound to one frame before, then the generated sound from there.
    assert (pictures, rate, duration) == (b"pics", 32000, 2.0)
    assert sound.shape == (2, 32000 - 1333 + 1333 + 32000)
    assert sound[0, 30666] == 1.0 and sound[0, 30667] == 2.0
    assert reply == {"mp4": base64.b64encode(b"out").decode(), "width": 1, "height": 1, "frames": 55, "steps": 8}


def test_a_short_source_carries_nothing_and_a_last_keyframe_on_the_window_end_keeps_its_anchor(world, monkeypatch):
    pipe, job, seen = extend_world(world, monkeypatch, 17, last=png(), added=72)

    child.run(pipe, job)

    call = pipe.calls[-1]
    assert call["num_frames"] == 73 and "last_frame" not in call and "last_image" in call
    assert "history_latents" not in call and "carried" not in seen


def test_an_extend_without_an_ending_frame_has_no_last_keyframe(world, monkeypatch):
    pipe, job, _ = extend_world(world, monkeypatch, 30)

    child.run(pipe, job)

    assert "last_image" not in pipe.calls[-1] and "last_frame" not in pipe.calls[-1]


@pytest.mark.parametrize("size", [(512, 288), (1920, 1080), (1080, 1920), (1600, 1600), (3840, 2160), (1300, 300)])
def test_a_plan_never_reads_a_source_smaller_than_the_child_does(size):
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES

    plan = CAPABILITIES.source_canvas(*size)
    run = child.source_canvas(size[0], size[1], CUDA_CANVAS)

    assert min(plan) == min(run) and max(run) <= max(plan) <= max(run) + 32


def fake_sound_av(monkeypatch, samples, rate=48000, audio=True):
    """PyAV holding one sound stream of frames with `samples` each, or no sound. The frames it
    decoded are returned."""
    sound = SimpleNamespace(rate=rate, codec_context=SimpleNamespace(sample_rate=rate))
    decoded = []

    class Container:
        def __init__(self, source):
            self.streams = SimpleNamespace(audio=[sound] if audio else [], video=[])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, stream):
            for count in samples:
                decoded.append(count)
                yield SimpleNamespace(samples=count)

    monkeypatch.setitem(sys.modules, "av", fake_module("av", open=Container, FFmpegError=FFmpegError))
    return decoded


def test_a_probe_reads_a_sounds_length_from_its_decoded_samples(world, monkeypatch):
    """A track's own duration can be a guess, so the probe counts what decodes: 1.5 s here."""
    fake_sound_av(monkeypatch, [24000, 24000, 24000])
    reply = child.probe_clips({"clips": [{"index": 2, "kind": "audio", "data": "AA=="}], "rate": 24})
    assert reply == {"clips": [{"index": 2, "seconds": 1.5}]}


@pytest.mark.parametrize("settings", [{"audio": False}, {"samples": []}, {"samples": [10], "rate": 0}])
def test_a_sound_the_probe_cannot_read_is_named_unreadable(world, monkeypatch, settings):
    fake_sound_av(monkeypatch, **{"samples": [10], **settings})
    reply = child.probe_clips({"clips": [{"index": 0, "kind": "audio", "data": "AA=="}]})
    assert reply == {"clips": [{"index": 0, "error": "unreadable"}]}


def test_a_sound_probe_stops_one_second_past_the_clip_being_made(world, monkeypatch):
    """A 20 s track for a 1 s clip decodes 2.5 s, the first half second past 2 s, as the Mac does."""
    decoded = fake_sound_av(monkeypatch, [24000] * 40)
    entry = {"index": 0, "kind": "audio", "data": "AA==", "longest": 1.0}

    assert child.probe_clips({"clips": [entry]}) == {"clips": [{"index": 0, "seconds": 2.5}]}
    assert len(decoded) == 5


@pytest.mark.parametrize("failure", [False, True])
def test_encode_writes_the_clip_inside_the_folder_the_studio_removes_on_cancel(monkeypatch, tmp_path, failure):
    # A cancel kills the child with SIGKILL, so its own cleanup never runs. The clip is safe only
    # because it sits in SPEECH_GEN_SCRATCH, which StdioChild removes after the kill.
    written = []

    def encode_video(frames, fps, output_path, audio, audio_sample_rate):
        target = Path(output_path)
        target.write_bytes(b"mp4")
        written.append(target)
        if failure:
            raise RuntimeError("encoder failed")

    exporter = fake_module("diffusers.utils.export_utils", encode_video=encode_video)
    monkeypatch.setitem(sys.modules, "diffusers.utils", types.ModuleType("diffusers.utils"))
    monkeypatch.setitem(sys.modules, "diffusers.utils.export_utils", exporter)
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    monkeypatch.setattr(child, "labelled", lambda data: b"labelled " + data)

    if failure:
        with pytest.raises(RuntimeError, match="encoder failed"):
            child.encode([np.zeros((2, 2, 3))], None, None)
    else:
        assert child.encode([np.zeros((2, 2, 3))], None, None) == b"labelled mp4"

    assert tmp_path in written[0].parents
    assert list(tmp_path.iterdir()) == []
