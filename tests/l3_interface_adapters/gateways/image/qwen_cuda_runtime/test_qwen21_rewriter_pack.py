"""The fp8 card pack in the rewriter child: how it is quantized, written, checked and served.

The engine packages are faked at the module boundary, so these run without torch. The real
quantize, write and load are proved on the GPU by the live run and the window measurements.
"""

import contextlib
import json
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_rewriter_cuda_child as child

MODEL = "Qwen/Qwen-Image-2.1-PE-T2I"


@pytest.fixture(autouse=True)
def no_cuda_ptxas(monkeypatch, tmp_path):
    monkeypatch.setattr(child, "PTXAS", tmp_path / "no-ptxas")


class Rows:
    """Enough of a 2-D tensor for the quantize: rows, slicing, copies and a device."""

    def __init__(self, rows, columns=16, device="cpu"):
        self.rows, self.columns, self.device = list(rows), columns, device

    @property
    def shape(self):
        return (len(self.rows), self.columns)

    def __getitem__(self, part):
        return Rows(self.rows[part], self.columns, self.device)

    def __eq__(self, other):
        return isinstance(other, Rows) and (self.rows, self.columns) == (other.rows, other.columns)

    def clone(self):
        return Rows(self.rows, self.columns, self.device)

    def contiguous(self):
        return self

    def to(self, device):
        return Rows(self.rows, self.columns, device)

    def cpu(self):
        return self.to("cpu")


class Fp8:
    """torchao's fp8 weight as the child reads it: data, scales and the parts a pack leaves out."""

    def __init__(
        self,
        qdata,
        scale,
        block_size=None,
        mm_config="mm",
        act_quant_kwargs="act",
        kernel_preference="torch",
        dtype="bfloat16",
    ):
        self.qdata, self.scale, self.block_size = qdata, scale, block_size
        self.mm_config, self.act_quant_kwargs = mm_config, act_quant_kwargs
        self.kernel_preference, self.dtype = kernel_preference, dtype


class FakeLinear:
    def __init__(self, columns=16, rows=16, bias=False, weight=None):
        self.weight = weight


def module(name: str, **attributes) -> types.ModuleType:
    made = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(made, key, value)
    return made


class FakeOutOfMemory(RuntimeError):
    """torch.cuda.OutOfMemoryError, without torch: the CUDA host's studio has none."""


@pytest.fixture
def short_of_memory(monkeypatch) -> type[RuntimeError]:
    """The only part of torch that load_packed reads, the error a load short of memory raises."""
    monkeypatch.setitem(sys.modules, "torch", module("torch", cuda=SimpleNamespace(OutOfMemoryError=FakeOutOfMemory)))
    return FakeOutOfMemory


def fake_engine(monkeypatch) -> dict[str, Any]:
    """torch, torchao, safetensors, accelerate and transformers, as far as the pack reaches."""
    recorded: dict[str, Any] = {"quantized": [], "saved": None}

    def quantize_(layer, config):
        recorded["quantized"].append((layer.weight.shape, layer.weight.device, config))
        rows, columns = layer.weight.shape
        if rows % 16 or columns % 16:
            return
        device = layer.weight.device
        data = Rows([f"q{row}" for row in layer.weight.rows], columns, device)
        layer.weight = Fp8(data, Rows([f"s{row}" for row in layer.weight.rows], 1, device), [1, columns])

    def save_file(tensors, path):
        recorded["saved"] = dict(tensors)
        Path(path).write_bytes(json.dumps(sorted(tensors)).encode())

    @contextlib.contextmanager
    def safe_open(path, framework):
        tensors = recorded["on_disk"]
        yield SimpleNamespace(keys=lambda: list(tensors), get_tensor=lambda key: tensors[key])

    def emptied():
        recorded["emptied"] = True

    engine = {
        "torch": module(
            "torch",
            bfloat16="bfloat16",
            device=lambda name: contextlib.nullcontext(),
            nn=SimpleNamespace(Linear=FakeLinear, Parameter=lambda value, requires_grad=False: value),
            cat=lambda parts: Rows([row for part in parts for row in part.rows], parts[0].columns),
            zeros=lambda rows, columns, dtype, device: Rows(range(rows), columns, device),
            cuda=SimpleNamespace(empty_cache=emptied, synchronize=lambda: None),
        ),
        "torchao": module("torchao"),
        "torchao.quantization": module(
            "torchao.quantization",
            quantize_=quantize_,
            PerRow=lambda: "per-row",
            Float8DynamicActivationFloat8WeightConfig=lambda granularity, kernel_preference: (
                "fp8",
                granularity,
                kernel_preference,
            ),
            Float8Tensor=Fp8,
        ),
        "torchao.quantization.quantize_": module("torchao.quantization.quantize_"),
        "torchao.quantization.quantize_.common": module("torchao.quantization.quantize_.common"),
        "torchao.quantization.quantize_.common.kernel_preference": module(
            "kernel_preference", KernelPreference=SimpleNamespace(TORCH="torch")
        ),
        "safetensors": module("safetensors", safe_open=safe_open),
        "safetensors.torch": module("safetensors.torch", save_file=save_file),
        "accelerate": module("accelerate", init_empty_weights=contextlib.nullcontext),
        "transformers": module(
            "transformers",
            AutoConfig=SimpleNamespace(from_pretrained=lambda path: ("config", path)),
            GenerationConfig=SimpleNamespace(from_pretrained=lambda path: ("generation", path)),
            Qwen3_5ForConditionalGeneration=SimpleNamespace(
                _from_config=lambda config, torch_dtype: recorded["empty"],
                from_pretrained=lambda path, **options: recorded["bf16"],
            ),
        ),
    }
    for name, fake in engine.items():
        monkeypatch.setitem(sys.modules, name, fake)
    monkeypatch.setattr(child, "local_snapshot", lambda model: f"/snapshots/{model}")
    return recorded


class Card:
    """A loaded card: named linear layers and the state dict around them."""

    def __init__(self, layers, others=None):
        self.layers = layers
        self.others = others or {}

    def named_modules(self):
        yield "", object()
        yield from self.layers.items()

    def state_dict(self):
        state = {f"{name}.weight": layer.weight.data for name, layer in self.layers.items()}
        return {**state, **self.others}


def linear(rows, columns=16):
    layer = FakeLinear(weight=None)
    layer.weight = SimpleNamespace(data=Rows(range(rows), columns), shape=(rows, columns))
    return layer


class Holder:
    def __init__(self, buffers):
        self._buffers = buffers


class EmptyCard:
    """A card built from its config: modules to fill, a state dict to assign, buffers on the CPU."""

    def __init__(self, missing=(), unexpected=()):
        self.submodules = {}
        self.assigned = None
        self.missing, self.unexpected = list(missing), list(unexpected)
        self.buffers = Holder({"inv_freq": Rows([1], 1), "absent": None})
        self.evaluated = False

    def get_submodule(self, name):
        return self.submodules.setdefault(name, SimpleNamespace(weight=None))

    def load_state_dict(self, state, strict, assign):
        self.assigned = (state, strict, assign)
        return self.missing, self.unexpected

    def modules(self):
        return [self.buffers]

    def eval(self):
        self.evaluated = True


def test_the_card_takes_fp8_on_the_language_model_and_the_head_and_not_the_vision_tower(monkeypatch):
    fake_engine(monkeypatch)

    assert child.fp8_linear(FakeLinear(), "model.language_model.layers.0.mlp.up_proj")
    assert child.fp8_linear(FakeLinear(), "lm_head")
    assert not child.fp8_linear(FakeLinear(), "model.visual.blocks.0.attn.qkv")
    assert not child.fp8_linear(object(), "model.language_model.norm")


def test_the_quantize_pins_per_row_scales_and_torchs_own_kernels(monkeypatch):
    fake_engine(monkeypatch)

    assert child.fp8_config() == ("fp8", "per-row", "torch")


def test_a_weight_is_quantized_on_the_device_a_slice_of_rows_at_a_time(monkeypatch):
    recorded = fake_engine(monkeypatch)
    monkeypatch.setattr(child, "SLICE_ROWS", 32)

    data, scales = child.fp8_parts(Rows(range(80)))

    assert [shape for shape, _, _ in recorded["quantized"]] == [(32, 16), (32, 16), (16, 16)]
    assert all(device == "cuda" for _, device, _ in recorded["quantized"])
    assert data == Rows([f"q{row}" for row in range(80)]) and data.device == "cpu"
    assert scales == Rows([f"s{row}" for row in range(80)], 1)


def test_a_weight_torchao_keeps_in_bf16_stays_out_of_the_fp8_layers(monkeypatch):
    fake_engine(monkeypatch)

    assert child.fp8_parts(Rows(range(16), columns=20)) is None


def test_the_template_and_its_signature_are_torchaos_own(monkeypatch):
    recorded = fake_engine(monkeypatch)

    assert child.float8_signature() == repr(("mm", "act", "torch", "bfloat16"))
    assert recorded["quantized"][-1][:2] == ((16, 16), "cuda")


def test_the_pack_holds_each_fp8_layer_as_data_and_scales_and_every_other_tensor_as_it_is(monkeypatch):
    fake_engine(monkeypatch)
    card = Card(
        {
            "model.language_model.layers.0.mlp.up_proj": linear(32),
            "lm_head": linear(16),
            "model.visual.proj": linear(16),
        },
        {"model.language_model.embed_tokens.weight": Rows([7])},
    )
    card.layers["odd"] = linear(16, columns=20)

    tensors, layers = child.pack_tensors(card)

    assert layers == ["model.language_model.layers.0.mlp.up_proj", "lm_head"]
    assert sorted(tensors) == sorted(
        [
            "model.language_model.layers.0.mlp.up_proj.weight.qdata",
            "model.language_model.layers.0.mlp.up_proj.weight.scale",
            "lm_head.weight.qdata",
            "lm_head.weight.scale",
            "model.visual.proj.weight",
            "odd.weight",
            "model.language_model.embed_tokens.weight",
        ]
    )


def test_the_digest_reads_the_whole_file(tmp_path):
    path = tmp_path / "weights.safetensors"
    path.write_bytes(b"x" * ((1 << 24) + 3))

    import hashlib

    assert child.file_digest(path) == hashlib.sha256(b"x" * ((1 << 24) + 3)).hexdigest()


def test_versions_names_each_package_a_pack_depends_on(monkeypatch):
    for name, version in {"torch": "2.15.0+cu132", "torchao": "0.18.0", "transformers": "5.24.1"}.items():
        monkeypatch.setitem(sys.modules, name, module(name, __version__=version))

    assert child.versions() == {"torch": "2.15.0+cu132", "torchao": "0.18.0", "transformers": "5.24.1"}


def test_the_expected_manifest_is_the_spec_at_this_cards_revision(monkeypatch):
    monkeypatch.setattr(child.pack_spec, "source_revision", lambda model: "f3ed798")

    assert child.expected_manifest(MODEL) == child.pack_spec.expected_manifest(MODEL, "f3ed798")


def test_a_written_pack_records_its_size_and_digest_and_is_published(monkeypatch, tmp_path):
    recorded = fake_engine(monkeypatch)
    directory = tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I"

    child.write_pack({"lm_head.weight.qdata": Rows([1])}, directory, {"format": 1})

    weights = directory / child.WEIGHTS
    manifest = json.loads((directory / "pack.json").read_text())
    assert recorded["saved"] == {"lm_head.weight.qdata": Rows([1])}
    assert manifest == {
        "format": 1,
        "files": {child.WEIGHTS: weights.stat().st_size},
        "sha256": child.file_digest(weights),
    }
    assert [path.name for path in tmp_path.iterdir()] == [directory.name]


def test_a_pack_that_dies_while_it_is_written_is_not_published(monkeypatch, tmp_path):
    fake_engine(monkeypatch)
    directory = tmp_path / "pack"
    directory.mkdir()
    (directory / "pack.json").write_text('{"old": true}')

    def explode(tensors, path):
        raise OSError("the disk went away")

    monkeypatch.setattr(sys.modules["safetensors.torch"], "save_file", explode)

    with pytest.raises(OSError, match="the disk went away"):
        child.write_pack({}, directory, {})
    assert json.loads((directory / "pack.json").read_text()) == {"old": True}


def test_the_build_quantizes_the_card_on_the_cpu_and_writes_what_it_found(monkeypatch, tmp_path, capsys):
    recorded = fake_engine(monkeypatch)
    recorded["bf16"] = Card({"lm_head": linear(16)})
    written = {}
    monkeypatch.setattr(
        child, "write_pack", lambda tensors, directory, manifest: written.update(tensors=tensors, manifest=manifest)
    )

    child.build_pack(MODEL, tmp_path / "pack", {"format": 1})

    assert written["manifest"] == {
        "format": 1,
        "layers": ["lm_head"],
        "float8_tensor": repr(("mm", "act", "torch", "bfloat16")),
    }
    assert sorted(written["tensors"]) == ["lm_head.weight.qdata", "lm_head.weight.scale"]
    assert recorded["emptied"] is True
    assert "built the pack of Qwen/Qwen-Image-2.1-PE-T2I with 1 fp8 layers" in capsys.readouterr().err


def test_an_empty_card_carries_the_generation_settings_of_its_folder(monkeypatch):
    """`stop_tokens` reads the card's end tokens; a card built from its config alone has the
    defaults, which let it write past the end of its turn."""
    recorded = fake_engine(monkeypatch)
    recorded["empty"] = SimpleNamespace(generation_config=None)

    card = child.empty_card(MODEL)

    assert card.generation_config == ("generation", f"/snapshots/{MODEL}")


def packed_on_disk(recorded, layers=("lm_head",)):
    tensors = {"model.language_model.embed_tokens.weight": Rows([7])}
    for name in layers:
        tensors[f"{name}.weight.qdata"] = Rows(["q"], 16)
        tensors[f"{name}.weight.scale"] = Rows(["s"], 1)
    recorded["on_disk"] = tensors
    return {"layers": list(layers), "float8_tensor": repr(("mm", "act", "torch", "bfloat16"))}


def test_a_pack_is_served_as_fp8_weights_beside_the_plain_tensors(monkeypatch, tmp_path):
    recorded = fake_engine(monkeypatch)
    manifest = packed_on_disk(recorded)
    recorded["empty"] = EmptyCard(missing=["lm_head.weight"])

    card = child.serve_pack(MODEL, tmp_path, manifest)

    head = card.submodules["lm_head"].weight
    assert isinstance(head, Fp8) and head.block_size == [1, 16]
    assert (head.qdata.device, head.scale.device) == ("cuda", "cuda")
    assert (head.mm_config, head.act_quant_kwargs, head.kernel_preference, head.dtype) == (
        "mm",
        "act",
        "torch",
        "bfloat16",
    )
    state, strict, assign = card.assigned
    assert (
        list(state) == ["model.language_model.embed_tokens.weight"]
        and state["model.language_model.embed_tokens.weight"].device == "cuda"
    )
    assert (strict, assign) == (False, True)
    assert card.buffers._buffers["inv_freq"].device == "cuda" and card.buffers._buffers["absent"] is None
    assert card.evaluated


def test_a_pack_from_another_torchao_fp8_form_is_refused(monkeypatch, tmp_path):
    recorded = fake_engine(monkeypatch)
    manifest = {**packed_on_disk(recorded), "float8_tensor": "another"}

    with pytest.raises(ValueError, match="builds fp8 weights otherwise"):
        child.serve_pack(MODEL, tmp_path, manifest)


@pytest.mark.parametrize(("missing", "unexpected"), [(["model.norm.weight"], []), (["lm_head.weight"], ["extra"])])
def test_a_pack_that_does_not_fit_the_card_is_refused(monkeypatch, tmp_path, missing, unexpected):
    recorded = fake_engine(monkeypatch)
    manifest = packed_on_disk(recorded)
    recorded["empty"] = EmptyCard(missing=missing, unexpected=unexpected)

    with pytest.raises(ValueError, match="does not fit the card"):
        child.serve_pack(MODEL, tmp_path, manifest)


def current_pack(directory: Path, expected: dict, size: int = 4):
    directory.mkdir(parents=True)
    (directory / child.WEIGHTS).write_bytes(b"x" * size)
    manifest = {
        **expected,
        "files": {child.WEIGHTS: 4},
        "layers": [],
        "sha256": child.file_digest(directory / child.WEIGHTS),
    }
    (directory / "pack.json").write_text(json.dumps(manifest))
    return manifest


def test_a_current_pack_is_usable(tmp_path):
    current_pack(tmp_path / "pack", {"format": 1})

    assert child.pack_state(tmp_path / "pack", {"format": 1}) is None


def test_a_missing_pack_reads_as_no_manifest(tmp_path):
    assert child.pack_state(tmp_path / "pack", {"format": 1}) == "there is no readable pack"


def test_a_pack_for_another_card_or_version_is_not_used(tmp_path):
    current_pack(tmp_path / "pack", {"format": 1, "versions": {"torchao": "0.17.0"}})

    reason = child.pack_state(tmp_path / "pack", {"format": 1, "versions": {"torchao": "0.18.0"}})

    assert reason == "the pack was made for another card, version or revision"


def test_a_pack_whose_weights_changed_size_is_not_used(tmp_path):
    current_pack(tmp_path / "pack", {"format": 1}, size=3)

    assert child.pack_state(tmp_path / "pack", {"format": 1}) == f"{child.WEIGHTS} is missing or the wrong size"


def test_a_manifest_that_names_no_files_is_not_used(tmp_path):
    (tmp_path / "pack").mkdir()
    (tmp_path / "pack" / "pack.json").write_text(json.dumps({"format": 1, "files": []}))

    assert child.pack_state(tmp_path / "pack", {"format": 1}) == f"{child.WEIGHTS} is missing or the wrong size"


def test_a_half_written_manifest_reads_as_no_pack(tmp_path, capsys):
    (tmp_path / "pack.json").write_text('{"format": 1, "layers": [')

    assert child.read_manifest(tmp_path) is None
    assert "built again" in capsys.readouterr().err


def test_a_manifest_that_is_not_an_object_reads_as_no_pack(tmp_path, capsys):
    (tmp_path / "pack.json").write_text("[]")

    assert child.read_manifest(tmp_path) is None
    assert "not a pack manifest" in capsys.readouterr().err


def test_a_prepare_moves_aside_a_pack_that_differs_from_its_digest(tmp_path, capsys):
    current_pack(tmp_path / "pack", {"format": 1})
    (tmp_path / "pack" / child.WEIGHTS).write_bytes(b"yyyy")

    child.verify_pack(tmp_path / "pack")

    assert not (tmp_path / "pack").exists()
    assert [path.name.startswith("pack.corrupt-") for path in tmp_path.iterdir()] == [True]
    assert "does not match the digest" in capsys.readouterr().err


def test_a_prepare_keeps_a_pack_that_matches_its_digest(tmp_path):
    current_pack(tmp_path / "pack", {"format": 1})

    child.verify_pack(tmp_path / "pack")

    assert (tmp_path / "pack" / child.WEIGHTS).is_file()


def test_a_prepare_with_no_pack_yet_has_nothing_to_read(tmp_path):
    child.verify_pack(tmp_path / "pack")

    assert list(tmp_path.iterdir()) == []


def test_quarantine_says_so_when_the_pack_cannot_be_moved(tmp_path, capsys):
    child.quarantine(tmp_path / "absent")

    assert "could not move the pack aside" in capsys.readouterr().err


def test_the_first_pack_is_published_into_a_folder_that_does_not_exist_yet(tmp_path):
    staging = child.staging_directory(tmp_path / "pack")
    (staging / "pack.json").write_text("{}")

    child.publish(staging, tmp_path / "pack")

    assert (tmp_path / "pack" / "pack.json").is_file()
    assert not staging.exists()


def test_a_new_pack_replaces_the_one_in_use(tmp_path):
    (tmp_path / "pack").mkdir()
    (tmp_path / "pack" / "pack.json").write_text('{"old": true}')
    staging = child.staging_directory(tmp_path / "pack")
    (staging / "pack.json").write_text('{"new": true}')

    child.publish(staging, tmp_path / "pack")

    assert json.loads((tmp_path / "pack" / "pack.json").read_text()) == {"new": True}
    assert [path.name for path in tmp_path.iterdir()] == ["pack"]


def test_a_pack_left_under_its_old_name_is_put_back(tmp_path):
    (tmp_path / "pack.old").mkdir()
    (tmp_path / "pack.old" / "pack.json").write_text("{}")

    child.recover(tmp_path / "pack")

    assert (tmp_path / "pack" / "pack.json").is_file()


def test_two_builders_never_share_a_staging_folder(tmp_path):
    assert child.staging_directory(tmp_path / "pack") != child.staging_directory(tmp_path / "pack")


def test_a_lock_left_by_a_dead_process_is_taken_over(tmp_path):
    (tmp_path / "pack.lock").write_text("4194303")

    with child.pack_lock(tmp_path / "pack"):
        assert (tmp_path / "pack.lock").read_text() == str(os.getpid())

    assert not (tmp_path / "pack.lock").exists()


def test_a_lock_with_no_holder_and_an_old_stamp_is_left_over(tmp_path):
    lock = tmp_path / "pack.lock"
    lock.write_text("garbage")
    old = lock.stat().st_mtime - 120
    os.utime(lock, (old, old))

    with child.pack_lock(tmp_path / "pack"):
        assert lock.is_file()

    assert not lock.exists()


def test_a_live_lock_is_waited_for(monkeypatch, tmp_path):
    lock = tmp_path / "pack.lock"
    lock.write_text(str(os.getpid()))
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        lock.unlink()

    monkeypatch.setattr(child.time, "sleep", sleep)

    with child.pack_lock(tmp_path / "pack"):
        assert lock.is_file()

    assert waits == [5]


def test_a_fresh_lock_with_no_holder_yet_is_waited_for(monkeypatch, tmp_path):
    lock = tmp_path / "pack.lock"
    lock.write_text("")

    def sleep(seconds):
        lock.unlink()

    monkeypatch.setattr(child.time, "sleep", sleep)

    with child.pack_lock(tmp_path / "pack"):
        assert lock.is_file()


def test_the_running_check_answers_for_this_process_and_a_dead_one():
    assert child.running(os.getpid()) is True
    assert child.running(4194303) is False
    assert child.running(1) is True, "another user's process is there; this one may not signal it"


def test_a_prepare_builds_the_missing_pack_then_serves_it(monkeypatch, tmp_path, capsys, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    built = []

    def build(model, directory, expected):
        built.append(directory)
        current_pack(directory, expected)

    monkeypatch.setattr(child, "build_pack", build)
    monkeypatch.setattr(
        child, "serve_pack", lambda model, directory, manifest: ("served", directory, manifest["format"])
    )

    served = child.load_packed(MODEL, tmp_path, build=True)

    assert built == [tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I"]
    assert served == ("served", tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I", 1)
    assert "there is no readable pack, so the pack is built" in capsys.readouterr().err


def test_a_second_builder_waiting_uses_what_the_first_published(monkeypatch, tmp_path, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    reasons = iter(["there is no readable pack", None])
    monkeypatch.setattr(child, "pack_state", lambda directory, expected: next(reasons))
    monkeypatch.setattr(child, "build_pack", lambda *arguments: pytest.fail("the first builder published it"))
    monkeypatch.setattr(child, "serve_pack", lambda model, directory, manifest: "served")

    assert child.load_packed(MODEL, tmp_path, build=True) == "served"


def test_a_pack_that_will_not_load_is_moved_aside_and_built_once_more(monkeypatch, tmp_path, capsys, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    current_pack(tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I", {"format": 1})
    monkeypatch.setattr(child, "build_pack", lambda model, directory, expected: current_pack(directory, expected))
    answers = iter([ValueError("the weights are truncated"), "served"])

    def serve(model, directory, manifest):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(child, "serve_pack", serve)

    assert child.load_packed(MODEL, tmp_path, build=True) == "served"
    assert "the pack did not load (the weights are truncated)" in capsys.readouterr().err
    assert any(path.name.startswith("Qwen--Qwen-Image-2.1-PE-T2I.corrupt-") for path in tmp_path.iterdir())


def test_a_pack_that_will_not_load_twice_raises(monkeypatch, tmp_path, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    monkeypatch.setattr(child, "pack_state", lambda directory, expected: None)

    def refuse(*arguments):
        raise ValueError("the weights are truncated")

    monkeypatch.setattr(child, "serve_pack", refuse)

    with pytest.raises(ValueError, match="truncated"):
        child.load_packed(MODEL, tmp_path, build=True)


def test_a_run_with_no_usable_pack_asks_for_a_prepare_and_builds_nothing(monkeypatch, tmp_path, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    monkeypatch.setattr(child, "build_pack", lambda *arguments: pytest.fail("a run built the pack"))

    with pytest.raises(RuntimeError, match="there is no readable pack; a prepare builds the fp8 pack"):
        child.load_packed(MODEL, tmp_path)


def test_a_run_keeps_a_pack_that_will_not_load(monkeypatch, tmp_path, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    current_pack(tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I", {"format": 1})

    def refuse(*arguments):
        raise ValueError("the weights are truncated")

    monkeypatch.setattr(child, "serve_pack", refuse)

    with pytest.raises(ValueError, match="truncated"):
        child.load_packed(MODEL, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["Qwen--Qwen-Image-2.1-PE-T2I"]


def test_a_prepare_short_of_memory_keeps_the_pack(monkeypatch, tmp_path, short_of_memory):
    monkeypatch.setattr(child, "expected_manifest", lambda model: {"format": 1})
    current_pack(tmp_path / "Qwen--Qwen-Image-2.1-PE-T2I", {"format": 1})
    monkeypatch.setattr(child, "build_pack", lambda *arguments: pytest.fail("rebuilt a good pack"))

    def short(*arguments):
        raise short_of_memory("CUDA out of memory")

    monkeypatch.setattr(child, "serve_pack", short)

    with pytest.raises(short_of_memory):
        child.load_packed(MODEL, tmp_path, build=True)
    assert [path.name for path in tmp_path.iterdir()] == ["Qwen--Qwen-Image-2.1-PE-T2I"]


def test_the_cuda_ptxas_is_used_when_this_host_has_one(monkeypatch, tmp_path):
    ptxas = tmp_path / "ptxas"
    ptxas.write_text("")
    monkeypatch.setattr(child, "PTXAS", ptxas)
    monkeypatch.delenv("TRITON_PTXAS_PATH", raising=False)

    child.prepare_environment()

    assert os.environ["TRITON_PTXAS_PATH"] == str(ptxas)


def test_a_host_without_the_cuda_ptxas_keeps_tritons_own(monkeypatch):
    monkeypatch.delenv("TRITON_PTXAS_PATH", raising=False)

    child.prepare_environment()

    assert "TRITON_PTXAS_PATH" not in os.environ


def test_a_pack_tensor_reaches_the_device_by_way_of_ordinary_memory():
    """From the file's memory map straight to the device, a pack took 57 s to load."""
    steps = []
    mapped = SimpleNamespace(
        clone=lambda: steps.append("clone") or SimpleNamespace(to=lambda device: steps.append(device) or "landed")
    )

    assert child.landed(mapped) == "landed"
    assert steps == ["clone", "cuda"]
