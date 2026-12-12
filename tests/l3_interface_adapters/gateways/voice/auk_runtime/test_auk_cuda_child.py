"""The shared AuK CUDA child, driven in-process with AuK, the hub and opencc stubbed.

The stubs record what the child asks of the engine, so each test checks the
contract: the weights its variant fetches, the call it makes, and the JSON it answers.
"""

import base64
import builtins
import ctypes
import importlib.util
import io
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import Mock

import numpy as np
import pytest

from tests.support import SOURCE_ROOT
from tests.support.heavy import heavy_modules
from tests.support.voice_audio import read, wav

CHILD_SCRIPT = SOURCE_ROOT / "l3_interface_adapters/gateways/voice/auk_runtime/auk_cuda_child.py"
RATE = 24000


def load_child():
    spec = importlib.util.spec_from_file_location("auk_cuda_child_under_test", CHILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeTensor:
    def __init__(self, dtype, cloned=False):
        self.dtype = dtype
        self.cloned = cloned

    def to(self, dtype):
        return FakeTensor(dtype)

    def clone(self):
        return FakeTensor(self.dtype, cloned=True)

    def is_floating_point(self):
        return self.dtype != "int64"


class FakeParameter:
    def __init__(self, dtype="f32"):
        self.data = FakeTensor(dtype)

    def is_floating_point(self):
        return self.data.is_floating_point()


class FakeLinear:
    def __init__(self, bias=True, dtype="f32"):
        self.weight = FakeParameter(dtype)
        self.bias = FakeParameter("f32") if bias else None

    def parameters(self, recurse=False):
        return [self.weight] + ([self.bias] if self.bias is not None else [])

    def buffers(self, recurse=False):
        return []


class FakeConv1d(FakeLinear):
    pass


class FakeEmbedding:
    def __init__(self, dtype="f32"):
        self.weight = FakeParameter(dtype)

    def parameters(self, recurse=False):
        return [self.weight]

    def buffers(self, recurse=False):
        return []


class FakeNorm:
    def __init__(self, dtype="f32"):
        self.weight = FakeParameter(dtype)
        self.bias = FakeParameter(dtype)

    def parameters(self, recurse=False):
        return [self.weight, self.bias]

    def buffers(self, recurse=False):
        return []


class FakeBuffer:
    def __init__(self, dtype="int64"):
        self.data = FakeTensor(dtype)

    def is_floating_point(self):
        return self.data.is_floating_point()


class FakeBufferModule:
    def __init__(self, dtype="int64"):
        self.buffer = FakeBuffer(dtype)

    def parameters(self, recurse=False):
        return []

    def buffers(self, recurse=False):
        return [self.buffer]


class FakeParameterModule:
    def __init__(self, dtype="int64"):
        self.weight = FakeParameter(dtype)

    def parameters(self, recurse=False):
        return [self.weight]

    def buffers(self, recurse=False):
        return []


class FakeThinker:
    """The thinker's module tree: the two autocast types, an embedding, a norm, and the edges."""

    def __init__(self):
        self.linear = FakeLinear(dtype="bf16")
        self.conv = FakeConv1d(dtype="bf16")
        self.embedding = FakeEmbedding(dtype="bf16")
        self.norm = FakeNorm(dtype="bf16")
        self.biasless = FakeLinear(bias=False, dtype="bf16")
        self.integer_parameter = FakeParameterModule("int64")
        self.integer_buffer = FakeBufferModule("int64")
        self.float_buffer = FakeBufferModule("f32")

    def modules(self):
        return [
            self.linear,
            self.conv,
            self.embedding,
            self.norm,
            self.biasless,
            self.integer_parameter,
            self.integer_buffer,
            self.float_buffer,
        ]


class FakeCFMEdit:
    def __init__(self, *args, **kwargs):
        self.text_encoder = FakeThinker()


class FakeModel:
    """The module tree the cast walks. Only the types matter, not the shapes."""

    def __init__(self, transformer):
        self.transformer = transformer
        self.linear = FakeLinear()
        self.conv = FakeConv1d()
        self.embedding = FakeEmbedding()
        self.norm = FakeNorm()

    def modules(self):
        return [self.linear, self.conv, self.embedding, self.norm]


class FakeAuk:
    """The engine. generate() calls the DiT as the sampler would, and records its arguments."""

    built: ClassVar[list] = []

    def __init__(self, config_path, ckpt_path, *, device=None, dtype="bf16", qwen_path=None):
        FakeAuk.built.append((config_path, ckpt_path, device, dtype, qwen_path))
        self.calls = []
        self.fail = None
        self.steps = SimpleNamespace(total=0, done=0)
        self.transformer = SimpleNamespace(forward=lambda *args, **kwargs: None, clear_cache=lambda: None)
        self.model = FakeModel(self.transformer)

    def generate(self, messages, *, audio=None, gen_seconds=None, seed=None):
        if self.fail:
            raise self.fail
        heard = Path(audio).read_bytes() if audio else None
        self.calls.append((messages, audio, heard, gen_seconds, seed))
        for _ in range(self.steps.total):
            self.transformer.forward()
        return np.full(int((gen_seconds or 1.0) * RATE), 0.1, dtype=np.float32), RATE


class FakeConverter:
    built = 0

    def __init__(self, config):
        assert config == "tw2s"
        FakeConverter.built += 1

    def convert(self, text):
        return text.replace("颱風", "台风")


@pytest.fixture
def engines(tmp_path):
    FakeAuk.built = []
    FakeConverter.built = 0
    downloads = []
    settings = SimpleNamespace(integrated=True, emptied=0, seeds=[])

    def download(repo, revision=None):
        downloads.append((repo, revision))
        return str(tmp_path / repo.replace("/", "--"))

    def empty_cache():
        settings.emptied += 1

    stubs = {
        "huggingface_hub": {"snapshot_download": download},
        "auk.infer.infer_auk": {"AukInfer": FakeAuk, "CFMEdit": FakeCFMEdit},
        "opencc": {"OpenCC": FakeConverter},
        "torch": {
            "nn": SimpleNamespace(Linear=FakeLinear, Conv1d=FakeConv1d),
            "bfloat16": "bf16",
            "float32": "f32",
            "manual_seed": settings.seeds.append,
            "cuda": SimpleNamespace(
                get_device_properties=lambda device: SimpleNamespace(is_integrated=settings.integrated),
                empty_cache=empty_cache,
            ),
        },
    }
    with heavy_modules(stubs):
        yield SimpleNamespace(
            downloads=downloads,
            weights=tmp_path,
            settings=settings,
            engine_module=sys.modules["auk.infer.infer_auk"],
        )


def drive(monkeypatch, child, variant, lines):
    """Feed the child's loop the given lines, and return its answers and its stderr."""
    stdout, stderr = io.StringIO(), io.StringIO()
    monkeypatch.setattr(
        sys, "stdin", SimpleNamespace(buffer=io.BytesIO("".join(f"{line}\n" for line in lines).encode()))
    )
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    child.serve(child.VARIANTS[variant])
    return [json.loads(line) for line in stdout.getvalue().splitlines()], stderr.getvalue()


def job(**overrides):
    return json.dumps(
        {"instruction": "Say hi.", "audio": None, "seconds": 2.0, "seed": 7, "convert": False, **overrides}
    )


@pytest.mark.parametrize("variant", ["flash", "base"])
def test_the_child_fetches_the_variant_release_and_its_encoder_at_the_pinned_revisions(engines, variant):
    child = load_child()
    release = child.VARIANTS[variant]
    engine = child.load_engine(release)

    assert engines.downloads == [
        (release.repository, release.revision),
        (child.ENCODER_REPO, child.ENCODER_REVISION),
    ]
    weights = engines.weights / release.repository.replace("/", "--")
    assert FakeAuk.built == [
        (
            str(weights / "config.yaml"),
            str(weights / release.checkpoint),
            "cuda",
            "bf16",
            str(engines.weights / "Qwen--Qwen2.5-Omni-3B"),
        )
    ]
    assert engine.steps.total == release.steps


@pytest.mark.parametrize(("variant", "steps"), [("flash", 4), ("base", 32)])
def test_a_call_answers_a_wav_and_the_steps_the_dit_ran(engines, monkeypatch, variant, steps):
    answers, said = drive(monkeypatch, load_child(), variant, [job(seconds=0.5)])
    (answer,) = answers
    samples, rate = read(base64.b64decode(answer["wav"]))
    assert (rate, len(samples), answer["seconds"], answer["sample_rate"], answer["steps"]) == (
        RATE,
        RATE // 2,
        0.5,
        RATE,
        steps,
    )
    assert (
        said.index("ready")
        < said.index(f"step 0/{steps}")
        < said.index(f"step 1/{steps}")
        < said.index(f"step {steps}/{steps}")
    )


def test_the_step_count_starts_again_for_every_call(engines, monkeypatch):
    answers, said = drive(monkeypatch, load_child(), "flash", [job(), job()])
    assert [answer["steps"] for answer in answers] == [4, 4]
    assert said.count("step 0/4") == 2


def test_a_clip_reaches_the_engine_as_a_file_in_the_scratch_folder_gone_after_the_call(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    clip = wav(0.2)
    child.answer(engine, json.loads(job(audio=base64.b64encode(clip).decode())))
    messages, path, heard, _, _ = engine.calls[0]
    assert heard == clip and Path(path).parent == tmp_path and not Path(path).exists()
    assert messages[0]["content"][-1] == {"type": "audio", "audio": path}


def test_a_clip_is_gone_even_when_the_engine_fails(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    engine.generate = lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("too long"))
    with pytest.raises(ValueError):
        child.answer(engine, json.loads(job(audio=base64.b64encode(wav(0.2)).decode())))
    assert list(tmp_path.iterdir()) == []


def test_the_call_carries_the_length_the_seed_and_no_reference(engines):
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    child.answer(engine, json.loads(job(seconds=None)))
    messages, audio, heard, gen_seconds, seed = engine.calls[0]
    assert (audio, heard, gen_seconds, seed) == (None, None, None, 7)
    assert messages == [{"role": "user", "content": [{"type": "text", "text": "Say hi."}]}]


def test_a_user_reference_seeds_the_draw_that_encodes_it_before_the_engine_runs(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    generate = engine.generate
    engine.generate = lambda *args, **kwargs: (engines.settings.seeds.append("generate"), generate(*args, **kwargs))[1]
    clip = base64.b64encode(wav(0.2)).decode()
    child.answer(engine, json.loads(job(audio=clip, seed_reference=True)))
    assert engines.settings.seeds == [7, "generate"]


def test_a_reference_the_engine_made_itself_leaves_the_generator_as_it_was(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    clip = base64.b64encode(wav(0.2)).decode()
    child.answer(engine, json.loads(job(audio=clip)))
    child.answer(engine, json.loads(job(audio=clip, seed_reference=False)))
    child.answer(engine, json.loads(job(audio=clip, seed_reference=True, seed=None)))
    assert engines.settings.seeds == []


def test_convert_turns_traditional_into_simplified_first(engines):
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    child.answer(engine, json.loads(job(instruction="颱風假", convert=True)))
    assert engine.calls[0][0][0]["content"][0]["text"] == "台风假"


def test_the_converter_is_built_once_for_every_call(engines):
    # opencc reads its dictionaries on each build, 14.5 s of a 40 s clone in the real run.
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    for _ in range(3):
        child.answer(engine, json.loads(job(instruction="颱風假", convert=True)))
    assert FakeConverter.built == 1
    assert [call[0][0]["content"][0]["text"] for call in engine.calls] == ["台风假"] * 3


def test_an_engine_error_is_answered_and_the_loop_goes_on(engines, monkeypatch):
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    engine.fail = ValueError("bad reference")
    monkeypatch.setattr(child, "load_engine", lambda variant: engine)
    answers, _ = drive(monkeypatch, child, "flash", [job(request_id="r1"), "", "not json"])
    assert answers == [
        {"error": "ValueError: bad reference", "request_id": "r1"},
        # A line the child cannot parse carries no id, so the parent ignores it rather
        # than taking it as its answer.
        {"error": "JSONDecodeError: Expecting value: line 1 column 1 (char 0)", "request_id": ""},
    ]


def test_shared_memory_holds_the_cast_weights_at_bf16_and_the_rest_at_f32(engines):
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    model = engine.model

    assert (model.linear.weight.data.dtype, model.conv.weight.data.dtype) == ("bf16", "bf16")
    assert (model.linear.bias.data.dtype, model.conv.bias.data.dtype) == ("f32", "f32")
    assert (model.embedding.weight.data.dtype, model.norm.weight.data.dtype) == ("f32", "f32")
    assert engines.settings.emptied == 1


def test_a_card_with_its_own_memory_keeps_every_weight_at_f32(engines):
    engines.settings.integrated = False
    child = load_child()
    engine = child.load_engine(child.VARIANTS["base"])

    assert {module.weight.data.dtype for module in engine.model.modules()} == {"f32"}
    assert engines.settings.emptied == 0


def test_shared_memory_skips_the_whole_model_upcast(engines):
    child = load_child()
    child.load_engine(child.VARIANTS["flash"])

    assert issubclass(engines.engine_module.CFMEdit, FakeCFMEdit)
    assert engines.engine_module.CFMEdit is not FakeCFMEdit


def test_a_card_with_its_own_memory_keeps_the_upstream_upcast(engines):
    engines.settings.integrated = False
    child = load_child()
    child.load_engine(child.VARIANTS["base"])

    assert engines.engine_module.CFMEdit is FakeCFMEdit


def test_the_upcast_override_keeps_the_autocast_weights_and_upcasts_the_rest():
    child = load_child()
    torch = SimpleNamespace(nn=SimpleNamespace(Linear=FakeLinear, Conv1d=FakeConv1d), float32="f32")
    thinker = FakeThinker()

    child.materialize_the_autocast_weights(thinker, torch)

    assert (thinker.linear.weight.data.dtype, thinker.conv.weight.data.dtype) == ("bf16", "bf16")
    assert thinker.linear.weight.data.cloned and thinker.conv.weight.data.cloned
    assert thinker.linear.bias is not None and thinker.conv.bias is not None
    assert (thinker.linear.bias.data.dtype, thinker.conv.bias.data.dtype) == ("f32", "f32")
    assert (thinker.embedding.weight.data.dtype, thinker.norm.weight.data.dtype) == ("f32", "f32")
    assert thinker.biasless.bias is None and thinker.biasless.weight.data.cloned
    assert thinker.integer_parameter.weight.data.dtype == "int64"
    assert thinker.integer_buffer.buffer.data.dtype == "int64"
    assert thinker.float_buffer.buffer.data.dtype == "f32"


def test_the_upcast_override_skips_only_a_dtype_only_conversion():
    child = load_child()
    torch = SimpleNamespace(nn=SimpleNamespace(Linear=FakeLinear, Conv1d=FakeConv1d), float32="f32")
    seen = []

    class Base:
        def to(self, *args, **kwargs):
            seen.append((args, kwargs))
            return self

    thinker = FakeThinker()
    CFMEdit = child.hold_the_thinker_at_bf16(Base, torch)
    model = CFMEdit()
    model.text_encoder = thinker

    assert model.to(torch.float32) is model
    assert thinker.linear.weight.data.cloned
    assert seen == []

    model.to("cuda")
    assert seen == [(("cuda",), {})]
    model.to(dtype=torch.float32)
    assert seen[-1] == ((), {"dtype": "f32"})


def test_the_step_wrapper_leaves_the_module_clear_cache_alone(engines):
    child = load_child()
    engine = child.load_engine(child.VARIANTS["flash"])
    engine.model.transformer.clear_cache()  # the Module's own method still answers
    assert engine.steps.done == 0


def test_the_variant_argument_selects_the_weights():
    child = load_child()

    assert child.parse_variant(["--variant", "base"]) is child.VARIANTS["base"]
    assert child.parse_variant(["--variant", "flash"]) is child.VARIANTS["flash"]


@pytest.mark.parametrize("argv", ([], ["--variant", "turbo"]))
def test_a_missing_or_unknown_variant_is_refused(argv):
    with pytest.raises(SystemExit) as refused:
        load_child().parse_variant(argv)
    assert refused.value.code == 2


def test_main_serves_the_variant(monkeypatch):
    child = load_child()
    serve = Mock()
    monkeypatch.setattr(child, "serve", serve)
    monkeypatch.setattr(sys, "argv", ["auk_cuda_child.py", "--variant", "base"])
    child.main()
    serve.assert_called_once_with(child.VARIANTS["base"])


def test_the_script_serves_as_main_until_stdin_closes(engines, monkeypatch):
    stdout = io.StringIO()
    monkeypatch.setattr(sys, "argv", [str(CHILD_SCRIPT), "--variant", "flash"])
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"")))
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    runpy.run_path(str(CHILD_SCRIPT), run_name="__main__")
    assert stdout.getvalue() == "" and FakeAuk.built[0][1].endswith("auk_flash.safetensors")


def test_what_the_engine_prints_goes_to_stderr_not_into_the_replies(engines, monkeypatch):
    child = load_child()
    real_load = child.load_engine

    def noisy_load(variant):
        print("Loading weights 100%")  # an engine library may print on stdout
        return real_load(variant)

    monkeypatch.setattr(child, "load_engine", noisy_load)
    answers, said = drive(monkeypatch, child, "flash", [job()])  # every stdout line must parse as a reply
    assert len(answers) == 1 and "Loading weights 100%" in said


@pytest.mark.parametrize("variant", ["flash", "base"])
def test_the_child_frees_the_allocator_pool_after_each_answer_and_each_failure(engines, monkeypatch, variant):
    child = load_child()
    after_load = []
    original = child.load_engine

    def load(release):
        engine = original(release)
        after_load.append(engines.settings.emptied)
        return engine

    monkeypatch.setattr(child, "load_engine", load)

    answers, _ = drive(monkeypatch, child, variant, [job(), "", "not json", job()])

    assert ["error" in answer for answer in answers] == [False, True, False]
    assert engines.settings.emptied - after_load[0] == 3


def test_the_cublas_wheel_loads_its_libraries_globally_lt_first(monkeypatch, tmp_path):
    """The torch that loads after them finds both sonames taken and uses these copies."""
    package = tmp_path / "nvidia" / "cublas"
    (package / "lib").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in [name for name in sys.modules if name == "nvidia" or name.startswith("nvidia.")]:
        monkeypatch.delitem(sys.modules, name)
    loaded = []
    monkeypatch.setattr(ctypes, "CDLL", lambda path, mode: loaded.append((path, mode)))

    load_child().load_the_newer_cublas()

    assert loaded == [
        (str(package / "lib" / "libcublasLt.so.12"), ctypes.RTLD_GLOBAL),
        (str(package / "lib" / "libcublas.so.12"), ctypes.RTLD_GLOBAL),
    ]


@pytest.mark.parametrize("missing", ["no nvidia namespace", "no cublas package"])
def test_without_the_cublas_wheel_torch_keeps_the_copy_it_carries(monkeypatch, missing):
    def find_spec(name):
        if missing == "no nvidia namespace":
            raise ModuleNotFoundError(name)
        return None

    child = load_child()
    monkeypatch.setattr(child.importlib.util, "find_spec", find_spec)
    loaded = []
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: loaded.append(args))

    child.load_the_newer_cublas()

    assert loaded == []


def test_the_engine_load_swaps_cublas_before_it_imports_torch(engines, monkeypatch):
    """Once torch is imported its bundled cuBLAS holds the soname, and a later load is a
    second copy nobody calls: the GEMMs would fall back to the SIMT kernel without an error."""
    child = load_child()
    events = []
    monkeypatch.setattr(child, "load_the_newer_cublas", lambda: events.append("cublas"))
    real_import = builtins.__import__

    def recording_import(name, *args, **kwargs):
        if name == "torch" or name.startswith("torch."):
            events.append("torch")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", recording_import)
    child.load_engine(child.VARIANTS["flash"])

    assert events[:2] == ["cublas", "torch"]


def test_the_header_pins_the_cublas_wheel_on_aarch64_only():
    """Without the pin the preload finds nothing and torch keeps cuBLAS 12.8; on x86_64 the
    torch wheel pins its own cuBLAS, and a second pin would not resolve."""
    assert "#     \"nvidia-cublas-cu12==12.9.1.4; platform_machine == 'aarch64'\"," in CHILD_SCRIPT.read_text()
