import base64
import io
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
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
        return {"videos": [frames], "audio": [self.sound], "sampling_rate": 32000}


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


class MiniMaxH3PrepareLayoutStep:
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
            "prepare_layout", "set_timesteps", "denoise", "after_denoise", prepare_layout=MiniMaxH3PrepareLayoutStep()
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
            decode=object(),
        )
    )


class NoGrad:
    def __call__(self, function):
        return function

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class BlockBase:
    """`ModularPipelineBlocks`: a block reads and writes its state through these two calls."""

    def get_block_state(self, state):
        return state

    def set_block_state(self, state, block_state):
        state.saved = True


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
    layout = fake_module("diffusers.modular_pipelines.minimax_h3.before_denoise", _ROPE_FRAME_RESCALE=5.0 / 3.0)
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


def fake_av(monkeypatch, planes, frames=1):
    """PyAV with `frames` decoded frames, each resampled to `planes`, then the flush."""

    class Container:
        def __init__(self, source):
            self.source = source

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def decode(self, audio):
            return ["frame"] * frames if planes is not None else []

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
        sys.modules, "av", fake_module("av", open=Container, AudioResampler=Resampler, FFmpegError=FFmpegError)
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
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 6, "forwards": 6, "seed": 0}
    child.run(pipe, {**job, "pictures": [png()]}, flash=True)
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
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 2, "forwards": 1, "seed": 0}
    child.run(pipe, {**job, "pictures": [png(), png((0, 0, 255))], "audio": base64.b64encode(b"wav").decode()})

    references = pipe.calls[-1]["references"]
    assert references[:2] == [("picture", (8, 8)), ("picture", (8, 8))]
    # The track is decoded only as far as the clip: 124 frames at 24 fps.
    assert references[2] == ("track", ("tensor", (2, round(124 / 24 * 32000))), 32000)
    assert world.encoded[-1][2:] == ("generated sound", 32000)


def test_pictures_without_a_track_run_the_reference_workflow_with_pictures_only(world):
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 2, "forwards": 1, "seed": 0}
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
    with pytest.raises(ValueError, match="holds no sound"):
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

    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies[0] == {
        "error": "InvalidDataError: [Errno 1094995529] Invalid data found when processing input: '<none>'",
        "kind": "rejected",
        "request_id": "a",
    }
    assert "mp4" in replies[1]
    assert replies[2]["error"].startswith("KeyError") and "kind" not in replies[2]


def test_a_track_with_no_sound_from_its_start_is_rejected(world, monkeypatch):
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=2)
    with pytest.raises(child.Rejected, match=r"^ValueError: The soundtrack ends before its start, 0\.15625 s in\.$"):
        child.decode_track(base64.b64encode(b"wav").decode(), 32000, 100, start=5000)
    fake_av(monkeypatch, None)
    with pytest.raises(child.Rejected, match=r"^ValueError: The audio track holds no sound"):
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


def test_each_workflow_holds_the_drive_before_its_plan_and_releases_it_before_unpacking(world):
    child.load("m", "/local")

    assert world.built == "/downloaded"
    for name in ("t2va", "fl2va", "ref2va"):
        steps = list(world.blocks.sub_blocks["denoise"].sub_blocks[name].sub_blocks)
        assert steps[steps.index("hold_drive") + 1] == "set_timesteps"
        assert steps[steps.index("release_drive") + 1] == "after_denoise"
        assert steps.index("release_drive") > steps.index("denoise")
    assert list(world.blocks.sub_blocks["text_encoder"].sub_blocks) == ["encode"]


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


def test_a_drive_past_the_end_of_its_track_is_refused(world, monkeypatch):
    fake_av(monkeypatch, np.ones((2, 1000), dtype=np.float32), frames=2)
    with pytest.raises(ValueError, match=r"ends before its start, 0\.15625 s in"):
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
    job = {"prompt": "p", "width": 8, "height": 8, "frames": 124, "steps": 2, "forwards": 1, "seed": 0}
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
            self.streams = SimpleNamespace(video=[stream] if video else [])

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

    child.run(pipe, {**job, "references": [{"kind": "picture", "png": png()}], "reference_edge": 288})

    assert pipe.calls[-1]["references"] == ["listed", 1]
    assert pipe.components["canvas_short_edge"] == 288
    assert pipe.components["canvas_max_pixels"] == int(288 * 288 * 1344 / 768)


def test_pictures_follow_the_timed_keyframes_each_named_by_its_latent_grid(world):
    _, resize, _ = keyframe_steps(world)
    square, wide = Image.new("RGB", (512, 512)), Image.new("RGB", (896, 512))
    state = State(image="a", timed_keyframes=[("b", 36)], keyframe_pictures=[square, wide])

    resize(SimpleNamespace(vae_spatial_compression_ratio=16), state)

    assert state["keyframe_anchors"] == ("first", "frame:36", "picture:32x32", "picture:32x56")
    assert state["keyframes"] == ["a", "b", square, wide]


def test_pictures_beside_a_first_frame_alone_join_it_with_no_timed_keyframe(world):
    _, resize, _ = keyframe_steps(world)
    square = Image.new("RGB", (512, 512))
    state = State(image="a", timed_keyframes=None, keyframe_pictures=[square])

    resize(SimpleNamespace(vae_spatial_compression_ratio=16), state)

    assert (state["keyframe_anchors"], state["keyframes"]) == (("first", "picture:32x32"), ["a", square])


def test_each_picture_takes_one_slot_after_the_text_on_its_own_grid_and_the_media_clock_moves_past_them():
    """10 text rows, then the first frame and frame 36 at 2 x 2 latent cells over a 4 x 4 frame,
    then a 4 x 4 and a 4 x 8 picture. Two pictures start the media clock at 12."""
    positions, tags, video, audio, condition = child.picture_positions(
        np.full(10, 7), 3, 4, 4, 2, (1, 2, 2), 2, 5, 9, ("first", "frame:36", "picture:4x4", "picture:4x8")
    )

    assert condition == 4 + 4 + 4 + 8
    assert list(positions[10:18:4, 0]) == [12, 12 + 36 * 5 / 3]
    assert list(positions[18:30, 0]) == [10] * 4 + [11] * 8
    square, _ = child.spatial_grid(4, 4, 2, 2)
    wide, _ = child.spatial_grid(4, 8, 2, 2)
    assert np.array_equal(positions[18:22, 1:], square) and np.array_equal(positions[22:30, 1:], wide)
    assert list(positions[30:34, 0]) == [12, 13, 12, 13]
    assert list(positions[34::4, 0]) == [12, 12 + 5 / 3, 12 + 5 / 3 * 5]
    assert list(audio) == [30, 31, 32, 33] and list(video) == [*range(10, 30), *range(34, 46)]
    assert list(tags[:10]) == [7] * 10 and set(tags[audio]) == {5} and set(tags[video]) == {9}


def test_a_square_grid_spans_zero_to_thirty_two_and_a_wide_one_is_centred_on_its_own_area():
    square, width = child.spatial_grid(4, 4, 2, 2)
    assert list(width) == [0, 16] and square.tolist() == [[0, 0], [0, 16], [16, 0], [16, 16]]
    wide, width = child.spatial_grid(2, 8, 1, 2)
    assert list(width) == [-16, 0, 16, 32] and wide.shape == (8, 2)


def test_the_last_frame_sits_one_frame_before_the_clips_rotary_span():
    assert child.anchor_time("first", 7) == 0
    assert child.anchor_time("last", 7) == pytest.approx(5 / 3 * (1 + 4 * 4 + 1 + 4) - 5 / 3)
    assert child.anchor_time("frame:12", 7) == 20


def test_a_layout_with_a_picture_is_built_by_the_picture_rule(world, monkeypatch):
    _, _, layout = keyframe_steps(world)
    monkeypatch.setattr(sys.modules["torch"], "from_numpy", lambda array: array, raising=False)
    text = np.ones(10).view(TextTags)

    packed = layout.build_packed_sequence(text, 3, 4, 4, 2, (1, 2, 2), 2, 5, 9, ("frame:6", "picture:4x4"))

    expected = child.picture_positions(np.ones(10), 3, 4, 4, 2, (1, 2, 2), 2, 5, 9, ("frame:6", "picture:4x4"))
    assert np.array_equal(packed[0], expected[0]) and list(packed[4]) == list(range(10))
    assert packed[5:] == (8, 0)


class TextTags(np.ndarray):
    def numpy(self):
        return np.asarray(self)


def test_a_picture_is_put_on_its_own_canvas_at_the_reference_edge():
    assert child.reference_picture(Image.new("RGB", (1600, 900)), 288).size == (512, 288)
    same = Image.new("RGB", (512, 288))
    assert child.reference_picture(same, 288) is same
    assert child.reference_picture(Image.new("RGB", (40, 30)), 288).size == (384, 288)
    with pytest.raises(ValueError, match="within 1:4 and 4:1, got 900x200"):
        child.reference_picture(Image.new("RGB", (900, 200)), 288)


def test_pictures_beside_the_ends_take_the_macs_sentence_whole():
    """New conditioning, so no earlier output to keep: the sentence opens for any keyframe but a
    lone first frame, in the Mac's two forms."""
    assert child.aligned_prompt("A kite.", ["first"], 73, ends_too=True) == "A kite."
    assert child.aligned_prompt("A kite.", ["last"], 73, ends_too=True) == (
        "How the reference pictures align with the target video — <Picture 1> (from [Shot 1]) aligns with the "
        "3.04-second mark of the target video.\n\nA kite."
    )
    assert child.aligned_prompt("A kite.", ["first", "last"], 73, ends_too=True).startswith(
        "How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
        "0.00-second mark of the target video; Picture 2"
    )


def test_pictures_beside_keyframes_ride_the_keyframe_workflow_at_the_reference_edge(world):
    pipe = child.load("m", "/local")
    job = {"prompt": "p", "width": 32, "height": 18, "frames": 73, "steps": 2, "forwards": 1, "seed": 0}

    child.run(pipe, {**job, "last": png(size=(40, 30)), "pictures": [png(size=(60, 30))], "reference_edge": 64})

    arguments = pipe.calls[-1]
    assert "references" not in arguments and arguments["last_image"].size == (32, 18)
    assert [image.size for image in arguments["keyframe_pictures"]] == [(128, 64)]
    assert arguments["prompt"].startswith("How the reference pictures align with the target video — <Picture 1>")
    assert "timed_keyframes" not in arguments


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
            "reference_edge": 288,
        },
    )

    arguments = pipe.calls[-1]
    [(image, frame)] = arguments["reference_keyframes"]
    assert (image.size, frame, len(arguments["references"])) == ((32, 18), 36, 1)
    assert pipe.components["reference_image_short_edge"] == 288 and arguments["prompt"] == "p"
    child.run(pipe, {**job, "pictures": [png()]})
    assert pipe.components["reference_image_short_edge"] == 2048 and "reference_keyframes" not in pipe.calls[-1]


@pytest.mark.parametrize(("rate", "count", "frames"), [(24, 10, 10), (30, 10, 8), (12, 11, 22)])
def test_a_probe_counts_a_clips_frames_on_the_models_clock_without_cutting_it(world, monkeypatch, rate, count, frames):
    """diffusers holds frame i until slot floor(i * 24 / rate + 0.5), so 10 frames at 30 fps
    are 8 at 24, and 11 at 12 fps are 22. A probe counts every frame, past the clip's window."""
    decoded = fake_clip_av(monkeypatch, count, rate=rate)
    reply = child.probe_clips({"type": "probe", "clips": [{"index": 3, "kind": "video", "data": "AA=="}], "rate": 24})
    assert reply == {"clips": [{"index": 3, "frames": frames, "rate": 24.0}]}
    assert len(decoded) == count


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
    assert reply == {"clips": [{"index": 0, "frames": 5, "rate": 24.0}], "request_id": "p"}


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
    assert replies[0]["clips"] == [{"index": 0, "frames": 5, "rate": 24.0}]
    assert replies[1] == {
        "error": "RuntimeError: This child was started with --probe and runs no clip.",
        "request_id": "r",
    }
