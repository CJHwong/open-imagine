import base64
import contextlib
import io
import json
import sys
import types
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_rewriter_cuda_child as child


class FakeTensor:
    def __init__(self, name):
        self.name, self.clones, self.device = name, 0, "cpu"

    def clone(self):
        self.clones += 1
        return FakeTensor(self.name + "-clone")

    def to(self, device):
        self.device = device
        return self

    def data_ptr(self):
        return id(self)


class Holder:
    def __init__(self, tensor):
        self.data = tensor


class Module:
    def __init__(self, parameters, buffers=()):
        self._parameters = list(parameters)
        self._buffers = list(buffers)

    def parameters(self):
        return self._parameters

    def buffers(self):
        return self._buffers


class FakeInputs(dict):
    def __init__(self):
        super().__init__({"input_ids": SimpleNamespace(shape=(1, 5))})
        self.device = None

    def to(self, device):
        self.device = device
        return self


class Written:
    def getitem(self, key):
        return "tokens"

    def __getitem__(self, key):
        return "tokens"


class FakeProcessor:
    def __init__(self):
        self.tokenizer = SimpleNamespace(eos_token_id=248046)
        self.messages = []
        self.images = []
        self.inputs = FakeInputs()

    def apply_chat_template(self, messages, tokenize, add_generation_prompt, enable_thinking):
        self.messages = messages
        return "formatted"

    def __call__(self, text, images, return_tensors):
        self.images = images
        self.text = text
        return self.inputs

    def batch_decode(self, written, skip_special_tokens):
        return ["the answer"]


class FakeModel(Module):
    def __init__(self, eos=248044):
        super().__init__([Holder(FakeTensor("w"))])
        self.generation_config = SimpleNamespace(eos_token_id=eos)
        self.kwargs = {}

    def generate(self, **kwargs):
        self.kwargs = kwargs
        return Written()


def fake_torch(monkeypatch, available=True):
    torch = types.ModuleType("torch")
    monkeypatch.setattr(torch, "bfloat16", "bfloat16", raising=False)
    monkeypatch.setattr(
        torch,
        "cuda",
        SimpleNamespace(is_available=lambda: available, synchronize=Mock(), empty_cache=Mock()),
        raising=False,
    )
    monkeypatch.setattr(torch, "inference_mode", contextlib.nullcontext, raising=False)
    monkeypatch.setitem(sys.modules, "torch", torch)
    return torch


def fake_transformers(monkeypatch, processor, model):
    module = types.ModuleType("transformers")
    monkeypatch.setattr(module, "AutoProcessor", SimpleNamespace(from_pretrained=lambda path: processor), raising=False)
    monkeypatch.setattr(
        module,
        "Qwen3_5ForConditionalGeneration",
        SimpleNamespace(from_pretrained=lambda path, **kwargs: model),
        raising=False,
    )
    monkeypatch.setitem(sys.modules, "transformers", module)


def png():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_load_sends_each_weight_through_memory(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = FakeProcessor(), FakeModel()
    fake_transformers(monkeypatch, processor, model)

    assert child.load("me/t2i") == (processor, model)
    assert model.parameters()[0].data.device == "cuda"


def test_resident_keeps_the_card_that_is_already_loaded(monkeypatch):
    fake_torch(monkeypatch)
    state = {"role": "generate", "processor": Mock(), "model": Mock()}

    assert child.resident(state, "generate", {"generate": "me/t2i"}) is state


def test_resident_swaps_the_cards_and_empties_the_cache(monkeypatch, capsys):
    torch = fake_torch(monkeypatch)
    processor, model = FakeProcessor(), FakeModel()
    fake_transformers(monkeypatch, processor, model)
    state = {"role": "generate", "processor": Mock(), "model": Mock()}

    swapped = child.resident(state, "edit", {"generate": "me/t2i", "edit": "me/i2i"})

    assert swapped["role"] == "edit" and swapped["model"] is model
    torch.cuda.empty_cache.assert_called()
    assert "swapping generate for edit" in capsys.readouterr().err


def test_generate_sends_the_images_and_reads_only_the_new_tokens(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = FakeProcessor(), FakeModel()
    encoded = png()

    reply = child.generate(
        {"processor": processor, "model": model},
        {
            "role": "edit",
            "system": "You lengthen an instruction.",
            "user": "make it night",
            "references": [encoded],
            "max_tokens": 64,
            "temperature": 0.9,
            "top_p": 0.95,
            "top_k": 20,
            "enable_thinking": False,
        },
    )

    assert reply == {"text": '{"rewritten_prompt": "the answer'}
    assert processor.text == ['formatted{"rewritten_prompt": "']
    content = processor.messages[1]["content"]
    assert content[0] == {"type": "image"} and content[1] == {"type": "text", "text": "make it night"}
    assert len(processor.images) == 1
    assert model.kwargs["max_new_tokens"] == 64 and model.kwargs["do_sample"] is True
    assert model.kwargs["eos_token_id"] == [248044, 248046]


def recording_random(monkeypatch, torch, events):
    """torch's fork and seed calls, written down in the order the child makes them."""

    @contextlib.contextmanager
    def fork_rng(devices):
        events.append(("fork", tuple(devices)))
        try:
            yield
        finally:
            events.append(("restore",))

    monkeypatch.setattr(torch, "random", SimpleNamespace(fork_rng=fork_rng), raising=False)
    monkeypatch.setattr(torch, "manual_seed", lambda seed: events.append(("every device", seed)), raising=False)
    monkeypatch.setattr(torch.cuda, "manual_seed", lambda seed: events.append(("seed", seed)), raising=False)
    monkeypatch.setattr(torch.cuda, "current_device", lambda: 0, raising=False)


class RecordingModel(FakeModel):
    def __init__(self, events, failure=None):
        super().__init__()
        self.events, self.failure = events, failure

    def generate(self, **kwargs):
        self.events.append(("generate",))
        if self.failure:
            raise self.failure
        return super().generate(**kwargs)


def test_a_seeded_job_samples_inside_a_fork_of_the_random_state(monkeypatch):
    """The draws read the device's global state, and this child outlives the job, so the
    seed is set inside a fork that puts the state back once the job is done."""
    torch = fake_torch(monkeypatch)
    events = []
    recording_random(monkeypatch, torch, events)

    child.generate(
        {"processor": FakeProcessor(), "model": RecordingModel(events)},
        {"role": "generate", "system": "s", "user": "a pear", "seed": 7},
    )

    assert events == [("fork", (0,)), ("seed", 7), ("generate",), ("restore",)]


def test_seed_zero_is_a_seed(monkeypatch):
    torch = fake_torch(monkeypatch)
    events = []
    recording_random(monkeypatch, torch, events)

    child.generate(
        {"processor": FakeProcessor(), "model": RecordingModel(events)},
        {"role": "generate", "system": "s", "user": "a pear", "seed": 0},
    )

    assert ("seed", 0) in events


def test_an_unseeded_job_leaves_the_random_state_alone(monkeypatch):
    torch = fake_torch(monkeypatch)
    events = []
    recording_random(monkeypatch, torch, events)

    child.generate(
        {"processor": FakeProcessor(), "model": RecordingModel(events)},
        {"role": "generate", "system": "s", "user": "a pear"},
    )

    assert events == [("generate",)]


def test_a_seeded_job_that_fails_still_puts_the_random_state_back(monkeypatch):
    torch = fake_torch(monkeypatch)
    events = []
    recording_random(monkeypatch, torch, events)

    with pytest.raises(RuntimeError, match="no room"):
        child.generate(
            {"processor": FakeProcessor(), "model": RecordingModel(events, RuntimeError("no room"))},
            {"role": "generate", "system": "s", "user": "a pear", "seed": 7},
        )

    assert events[-1] == ("restore",)


def test_a_thinking_turn_is_not_given_the_answer_opening(monkeypatch):
    """A thinking turn opens with its thinking block, so the JSON opening would skip it."""
    fake_torch(monkeypatch)
    processor = FakeProcessor()

    reply = child.generate(
        {"processor": processor, "model": FakeModel()},
        {"role": "generate", "system": "s", "user": "a pear", "enable_thinking": True},
    )

    assert reply == {"text": "the answer"}
    assert processor.text == ["formatted"]


def test_the_answer_ends_at_the_end_of_the_turn_as_well_as_the_configured_end():
    processor = FakeProcessor()

    assert child.stop_tokens(processor, FakeModel(eos=248044)) == [248044, 248046]
    assert child.stop_tokens(processor, FakeModel(eos=[248044, 248046])) == [248044, 248046]
    assert child.stop_tokens(processor, FakeModel(eos=None)) == [248046]


def test_reference_image_decodes_a_png():
    image = child.reference_image(png())

    assert (image.size, image.mode) == ((4, 3), "RGB")


def test_move_by_way_of_memory_clones_once_and_keeps_shared_storage_shared():
    shared = FakeTensor("tied")
    module = Module([Holder(shared), Holder(shared)])

    child.move_by_way_of_memory(module, "cuda")

    assert shared.clones == 1
    first, second = module.parameters()
    assert first.data is second.data
    assert first.data.device == "cuda"


def test_main_refuses_a_host_without_cuda(monkeypatch, capsys):
    fake_torch(monkeypatch, available=False)
    monkeypatch.setattr(sys, "argv", ["child"])

    assert child.main() == 2
    assert "CUDA is not available" in capsys.readouterr().err


def test_main_answers_each_line_and_survives_a_failed_job(monkeypatch, capsys):
    fake_torch(monkeypatch)
    processor, model = FakeProcessor(), FakeModel()
    fake_transformers(monkeypatch, processor, model)
    monkeypatch.setattr(sys, "argv", ["child"])
    jobs = [
        json.dumps({"role": "generate", "system": "s", "user": "u", "request_id": "r1"}),
        "",
        json.dumps({"role": "music", "system": "s", "user": "u", "request_id": "r2"}),
        json.dumps({"role": "generate", "request_id": "r3"}),
    ]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(jobs)))

    assert child.main() == 0

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == {"text": child.ANSWER_OPENING + "the answer", "request_id": "r1"}
    assert lines[1]["error"].startswith("ValueError") and lines[1]["request_id"] == "r2"
    assert lines[2]["error"].startswith("KeyError") and lines[2]["request_id"] == "r3"


def test_local_snapshot_prefers_the_cached_directory(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    root = tmp_path / "models--me--t2i"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("abc123")
    (root / "snapshots" / "abc123").mkdir(parents=True)

    assert child.local_snapshot("me/t2i") == str(root / "snapshots" / "abc123")


def test_local_snapshot_keeps_an_id_that_is_not_cached(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    assert child.local_snapshot("me/t2i") == "me/t2i"


def test_local_snapshot_keeps_an_id_whose_snapshot_is_gone(monkeypatch, tmp_path):
    hub = types.ModuleType("huggingface_hub")
    monkeypatch.setattr(hub, "constants", SimpleNamespace(HF_HUB_CACHE=str(tmp_path)), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    root = tmp_path / "models--me--t2i"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("abc123")

    assert child.local_snapshot("me/t2i") == "me/t2i"


def test_the_script_enters_through_its_main_guard(monkeypatch):
    import runpy

    monkeypatch.setattr(sys, "argv", ["child", "--help"])

    with pytest.raises(SystemExit) as exited:
        runpy.run_path(child.__file__, run_name="__main__")

    assert exited.value.code == 0


def test_load_at_bf16_reads_the_card_itself(monkeypatch, capsys):
    torch = fake_torch(monkeypatch)
    fake_transformers(monkeypatch, FakeProcessor(), FakeModel())
    monkeypatch.setattr(child, "load_packed", lambda model, root: pytest.fail("a bf16 card reads no pack"))

    child.load("me/i2i", "bf16", None)

    torch.cuda.empty_cache.assert_not_called()
    assert "loaded me/i2i as bf16" in capsys.readouterr().err


def test_load_at_fp8_serves_the_card_from_its_pack(monkeypatch, tmp_path, capsys):
    fake_torch(monkeypatch)
    processor, packed = FakeProcessor(), Mock()
    fake_transformers(monkeypatch, processor, FakeModel())
    monkeypatch.setattr(
        child,
        "load_packed",
        lambda model, root, build: packed if (model, root, build) == ("me/i2i", tmp_path, False) else None,
    )

    assert child.load("me/i2i", "fp8", tmp_path) == (processor, packed)
    assert "loaded me/i2i as fp8" in capsys.readouterr().err


def test_fp8_refuses_to_run_without_a_pack_directory(monkeypatch):
    fake_torch(monkeypatch)
    fake_transformers(monkeypatch, FakeProcessor(), FakeModel())

    with pytest.raises(SystemExit, match="needs --pack-dir"):
        child.load("me/i2i", "fp8", None)


def test_main_holds_the_cards_at_the_precision_and_pack_it_was_given(monkeypatch, tmp_path):
    fake_torch(monkeypatch)
    loaded = []
    monkeypatch.setattr(child, "versions", lambda: dict(child.pack_spec.RUNTIME_VERSIONS))
    monkeypatch.setattr(child, "load", lambda *arguments: loaded.append(arguments) or (Mock(), Mock()))
    monkeypatch.setattr(child, "generate", lambda state, job: {"text": "ok"})
    monkeypatch.setattr(sys, "argv", ["child", "--quantize", "fp8", "--pack-dir", str(tmp_path)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"role": "edit", "request_id": "r1"})))

    assert child.main() == 0

    assert loaded == [("Qwen/Qwen-Image-2.1-PE-I2I", "fp8", tmp_path, False)]


def test_a_prepare_reads_the_pack_against_its_digest_before_the_load(monkeypatch, tmp_path):
    fake_torch(monkeypatch)
    events = []
    monkeypatch.setattr(child, "versions", lambda: dict(child.pack_spec.RUNTIME_VERSIONS))
    monkeypatch.setattr(child, "verify_pack", lambda directory: events.append(("verify", directory)))
    monkeypatch.setattr(
        child, "load", lambda *arguments: events.append(("load", arguments[0], arguments[3])) or (Mock(), Mock())
    )
    monkeypatch.setattr(child, "generate", lambda state, job: {"text": "ok"})
    monkeypatch.setattr(sys, "argv", ["child", "--quantize", "fp8", "--pack-dir", str(tmp_path)])
    jobs = [{"role": "generate", "verify_pack": True}, {"role": "generate"}]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(json.dumps(job) for job in jobs)))

    assert child.main() == 0

    assert events == [
        ("verify", tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I"),
        ("load", "Qwen/Qwen-Image-2.1-PE-T2I", True),
    ]


def test_a_prepare_that_moves_the_loaded_cards_pack_aside_loads_the_rebuild(monkeypatch, tmp_path):
    fake_torch(monkeypatch)
    loads = []
    monkeypatch.setattr(child, "versions", lambda: dict(child.pack_spec.RUNTIME_VERSIONS))
    monkeypatch.setattr(child, "verify_pack", lambda directory: True)
    monkeypatch.setattr(child, "load", lambda *arguments: loads.append(arguments[3]) or (Mock(), Mock()))
    monkeypatch.setattr(child, "generate", lambda state, job: {"text": "ok"})
    monkeypatch.setattr(sys, "argv", ["child", "--quantize", "fp8", "--pack-dir", str(tmp_path)])
    jobs = [{"role": "generate"}, {"role": "generate", "verify_pack": True}]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(json.dumps(job) for job in jobs)))

    assert child.main() == 0

    assert loads == [False, True]


def test_a_bf16_prepare_has_no_pack_to_read(monkeypatch):
    fake_torch(monkeypatch)
    monkeypatch.setattr(child, "verify_pack", lambda directory: pytest.fail("bf16 has no pack"))
    monkeypatch.setattr(child, "load", lambda *arguments: (Mock(), Mock()))
    monkeypatch.setattr(child, "generate", lambda state, job: {"text": "ok"})
    monkeypatch.setattr(sys, "argv", ["child", "--pack-dir", "/packs"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"role": "generate", "verify_pack": True})))

    assert child.main() == 0


def test_main_refuses_fp8_with_packages_the_header_does_not_declare(monkeypatch, capsys):
    fake_torch(monkeypatch)
    monkeypatch.setattr(child, "versions", lambda: {**child.pack_spec.RUNTIME_VERSIONS, "torchao": "0.19.0"})
    monkeypatch.setattr(child, "load", lambda *arguments: pytest.fail("loaded"))
    monkeypatch.setattr(sys, "argv", ["child", "--quantize", "fp8", "--pack-dir", "/packs"])

    assert child.main() == 2
    assert "torchao is 0.19.0, the header installs 0.18.0" in capsys.readouterr().err
