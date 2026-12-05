import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo import construction
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.construction import (
    DEFAULT_MODEL,
    PROVIDER,
    qwen21_cuda_backend,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return self._section[key]


def test_the_provider_names_the_cuda_engine():
    assert PROVIDER.engine == "cuda"
    assert PROVIDER.backend_id == "qwen_image_2_1_turbo"


def test_the_entry_runs_bf16(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = qwen21_cuda_backend(Config({}))

    assert gateway._child._command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert gateway._child._command[-6:] == [
        "--model",
        DEFAULT_MODEL,
        "--quantize",
        "bf16",
        "--revision",
        "fc13ba1986fcb905854dc8de2f52eee395f49b5b",
    ]
    assert gateway.capabilities().badge == "bf16"
    assert gateway.capabilities().name == "Qwen-Image-2.1-Turbo"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (34.0, 34.0)
    assert (PROVIDER.rewriter_resident_gib, PROVIDER.rewriter_credit_gib) == (22.5, 21.1)


def test_the_section_can_name_another_checkpoint_and_bf16(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = qwen21_cuda_backend(Config({"model": "me/my-pack", "quantize": "bf16"}))

    assert gateway._child._command[-4:] == ["--model", "me/my-pack", "--quantize", "bf16"]
    assert gateway.capabilities().badge == "bf16"


def test_an_unknown_quantize_is_refused_by_name(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    with pytest.raises(ModelConfigurationError, match=r"quantize is 'int8'"):
        qwen21_cuda_backend(Config({"quantize": "int8"}))


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        qwen21_cuda_backend(Config({}))


def test_the_launcher_prefers_the_parents_uv(monkeypatch):
    monkeypatch.setenv("UV", "/from/parent/uv")

    assert construction.uv_launcher() == "/from/parent/uv"


def test_a_studio_without_uv_env_falls_back_to_path(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(construction.shutil, "which", lambda name: "/usr/bin/uv")
    assert construction.uv_launcher() == "/usr/bin/uv"


def test_the_provider_declares_the_memory_estimator_for_its_shipped_build():
    factory = PROVIDER.estimator
    assert factory is not None
    estimator = factory(Config({"quantize": "bf16"}))

    assert estimator({"mode": "generate", "size": "512x512"}) == 44.9
    assert factory(Config({"quantize": "nvfp4"}))({"mode": "generate", "size": "512x512"}) is None
    assert factory(Config({"model": "me/my-pack"}))({"mode": "generate", "size": "512x512"}) is None


def test_the_storage_names_the_pipeline_files_a_partial_cache_can_lose():
    asset = construction.storage_assets_for("qwen_image_2_1_turbo")(Config({}))[0]

    assert "transformer/*.safetensors" in asset.required
    assert "text_encoder/*.safetensors" in asset.required
    assert "vae/*.safetensors" in asset.required


def test_an_unmeasured_nvfp4_override_keeps_the_budget_and_loses_the_credit():
    bf16 = Config({"quantize": "bf16"})
    nvfp4 = Config({"quantize": "nvfp4"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(bf16) == 34.0
    assert PROVIDER.resident_credit_gib_for_config(bf16) == 34.0
    assert PROVIDER.resident_gib_for_config(nvfp4) == 34.0
    assert PROVIDER.resident_credit_gib_for_config(nvfp4) is None


def test_another_checkpoint_gets_no_budget_and_no_credit():
    custom = Config({"model": "me/my-pack"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(custom) is None
    assert PROVIDER.resident_credit_gib_for_config(custom) is None
    assert PROVIDER.resident_gib_for_config(Config({})) == 34.0
    assert PROVIDER.resident_credit_gib_for_config(Config({})) == 34.0


def test_the_rewriter_slot_holds_the_measured_fp8_cards():
    measured = Config(
        {
            "rewrite_generate_model": "Qwen/Qwen-Image-2.1-PE-T2I",
            "rewrite_edit_model": "Qwen/Qwen-Image-2.1-PE-I2I",
            "rewrite_quantize": 8,
        }
    )

    assert PROVIDER.rewriter_resident_gib_for_config is not None
    assert PROVIDER.rewriter_credit_gib_for_config is not None
    assert PROVIDER.rewriter_resident_gib_for_config(measured) == 22.5
    assert PROVIDER.rewriter_credit_gib_for_config(measured) == 21.1


def test_a_bf16_rewriter_has_no_measured_slot():
    bf16 = Config(
        {
            "rewrite_generate_model": "Qwen/Qwen-Image-2.1-PE-T2I",
            "rewrite_edit_model": "Qwen/Qwen-Image-2.1-PE-I2I",
            "rewrite_quantize": 0,
        }
    )

    assert PROVIDER.rewriter_resident_gib_for_config is not None
    assert PROVIDER.rewriter_credit_gib_for_config is not None
    assert PROVIDER.rewriter_resident_gib_for_config(bf16) is None
    assert PROVIDER.rewriter_credit_gib_for_config(bf16) is None


def test_another_rewriter_card_has_no_measured_slot():
    custom = Config(
        {
            "rewrite_generate_model": "me/card",
            "rewrite_edit_model": "me/edit",
            "rewrite_quantize": 8,
        }
    )

    assert PROVIDER.rewriter_resident_gib_for_config is not None
    assert PROVIDER.rewriter_credit_gib_for_config is not None
    assert PROVIDER.rewriter_resident_gib_for_config(custom) is None
    assert PROVIDER.rewriter_credit_gib_for_config(custom) is None


def test_a_section_without_rewriter_cards_gets_no_slot_before_the_precision():
    """A hidden section with an old rewrite_quantize must not stop the studio at start."""
    section = Config({"rewrite_quantize": 4})

    assert PROVIDER.rewriter_resident_gib_for_config is not None
    assert PROVIDER.rewriter_credit_gib_for_config is not None
    assert PROVIDER.rewriter_resident_gib_for_config(section) is None
    assert PROVIDER.rewriter_credit_gib_for_config(section) is None


def test_an_invalid_rewriter_width_gets_no_slot_rather_than_stopping_the_memory_map():
    section = Config(
        {
            "rewrite_generate_model": "Qwen/Qwen-Image-2.1-PE-T2I",
            "rewrite_edit_model": "Qwen/Qwen-Image-2.1-PE-I2I",
            "rewrite_quantize": 4,
        }
    )

    assert PROVIDER.rewriter_resident_gib_for_config is not None
    assert PROVIDER.rewriter_credit_gib_for_config is not None
    assert PROVIDER.rewriter_resident_gib_for_config(section) is None
    assert PROVIDER.rewriter_credit_gib_for_config(section) is None


def test_a_configured_revision_reaches_the_child(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = qwen21_cuda_backend(Config({"revision": "abc"}))

    assert gateway._child._command[-2:] == ["--revision", "abc"]


def test_another_revision_or_checkpoint_gets_no_budget_no_credit_and_no_estimate():
    payload = {"mode": "generate", "size": "512x512"}
    assert PROVIDER.estimator is not None
    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    for unmeasured in (Config({"revision": "abc", "quantize": "bf16"}), Config({"model": "me/my-pack"})):
        assert PROVIDER.estimator(unmeasured)(payload) is None
        assert PROVIDER.resident_gib_for_config(unmeasured) is None
        assert PROVIDER.resident_credit_gib_for_config(unmeasured) is None
    pinned = Config({"revision": "fc13ba1986fcb905854dc8de2f52eee395f49b5b", "quantize": "bf16"})
    assert PROVIDER.estimator(pinned)(payload) == 44.9
    assert PROVIDER.resident_credit_gib_for_config(pinned) == 34.0
