import os
import re
import sys
import types
from pathlib import Path

from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo import construction
from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_rewriter_cuda_child as child
from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_rewriter_pack_spec as spec

CARDS = {
    "rewrite_generate_model": "Qwen/Qwen-Image-2.1-PE-T2I",
    "rewrite_edit_model": "Qwen/Qwen-Image-2.1-PE-I2I",
    "rewrite_quantize": 8,
}


class Config:
    def __init__(self, settings):
        self._settings = settings

    def backend(self, backend_id):
        return self._settings

    def required(self, backend_id, key):
        return self._settings[key]


def header_pins(path: Path) -> dict:
    header = path.read_text().split("# /// script", 1)[1].split("# ///", 1)[0]
    return dict(re.findall(r'"([A-Za-z0-9_.-]+)==([^"]+)"', header))


def fake_hub(monkeypatch, root):
    hub = types.ModuleType("huggingface_hub")
    constants = types.ModuleType("huggingface_hub.constants")
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(root), raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", constants)


def test_each_declared_version_is_a_release_the_header_pins_or_torchvision_brings():
    pins = header_pins(Path(child.__file__))

    assert pins["torchao"] == spec.RUNTIME_VERSIONS["torchao"]
    assert pins["transformers"] == spec.RUNTIME_VERSIONS["transformers"]
    # torchvision 0.29.2 requires torch 2.15.0 exactly; the header pins torch through it.
    assert pins["torchvision"] == "0.29.2" and spec.RUNTIME_VERSIONS["torch"] == "2.15.0"


def test_the_studio_expects_the_manifest_the_child_checks_and_writes(monkeypatch):
    monkeypatch.setattr(spec, "source_revision", lambda model: f"rev-of-{model}")

    generate, edit = construction.rewriter_pack_assets(Config({**CARDS, "rewrite_pack_dir": "/packs"}))

    assert (generate.label, generate.kind) == ("Generate rewriter pack", "pack")
    assert generate.location == os.path.join("/packs", "Qwen--Qwen-Image-2.1-PE-T2I")
    assert edit.location == os.path.join("/packs", "Qwen--Qwen-Image-2.1-PE-I2I")
    assert generate.expected is not None and edit.expected is not None
    assert generate.expected() == child.expected_manifest("Qwen/Qwen-Image-2.1-PE-T2I")
    assert edit.expected()["source"] == "rev-of-Qwen/Qwen-Image-2.1-PE-I2I"


def test_the_packs_default_under_the_studio_cache(monkeypatch):
    monkeypatch.setattr(spec, "source_revision", lambda model: "rev")

    generate, _ = construction.rewriter_pack_assets(Config(dict(CARDS)))

    assert generate.location == os.path.join(
        os.path.expanduser(construction.DEFAULT_REWRITER_PACK_DIR), "Qwen--Qwen-Image-2.1-PE-T2I"
    )


def test_a_rewriter_that_reads_no_pack_declares_none():
    assert construction.rewriter_pack_assets(Config({})) == ()
    assert construction.rewriter_pack_assets(Config({**CARDS, "rewrite_quantize": 0})) == ()
    assert construction.rewriter_pack_assets(Config({**CARDS, "rewrite_quantize": 7})) == ()


def test_a_matching_environment_has_no_mismatch_and_a_build_suffix_is_not_one():
    assert spec.version_mismatch({**spec.RUNTIME_VERSIONS, "torch": "2.15.0+cu132"}) is None
    assert spec.version_mismatch({"torch": "2.16.0+cu132", "torchao": "0.18.0"}) == (
        "torch is 2.16.0+cu132, the header installs 2.15.0; transformers is None, the header installs 5.24.1"
    )


def test_the_source_is_the_commit_the_cache_resolves(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path)
    root = tmp_path / "models--me--t2i"
    (root / "refs").mkdir(parents=True)
    (root / "refs" / "main").write_text("abc123\n")
    (root / "snapshots" / "abc123").mkdir(parents=True)

    assert spec.source_revision("me/t2i") == "abc123"


def test_a_ref_whose_snapshot_is_gone_names_no_source(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path)
    (tmp_path / "models--me--t2i" / "refs").mkdir(parents=True)
    (tmp_path / "models--me--t2i" / "refs" / "main").write_text("abc123")

    assert spec.source_revision("me/t2i") == "unknown"


def test_a_local_card_is_named_by_its_files(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", None)
    card = tmp_path / "card"
    (card / "sub").mkdir(parents=True)
    (card / "config.json").write_text("{}")
    (card / "sub" / "model.safetensors").write_text("weights")

    first = spec.source_revision(str(card))
    (card / "config.json").write_text('{"changed": 1}')

    assert first.startswith("local:") and spec.source_revision(str(card)) != first


def test_a_card_this_machine_cannot_name_has_an_unknown_source(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path)

    assert spec.source_revision("me/absent") == "unknown"


def test_a_pack_folder_names_the_card_under_the_root():
    assert spec.pack_folder("/packs", "Qwen/Qwen-Image-2.1-PE-T2I") == Path("/packs/Qwen--Qwen-Image-2.1-PE-T2I")
