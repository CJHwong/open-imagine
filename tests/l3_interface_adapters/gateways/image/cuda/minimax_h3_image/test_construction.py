import os

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image import construction
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.construction import (
    DEFAULT_MODEL,
    PROVIDER,
    backend_factory,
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
    assert PROVIDER.backend_id == "minimax_h3_image"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (65.0, 60.4)


def test_the_default_entry_runs_fp8(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend_factory("minimax_h3_image")(Config({}))

    assert gateway._child._command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert gateway._child._command[-6:-2] == ["--model", DEFAULT_MODEL, "--quantize", "fp8"]
    assert gateway._child._command[-2] == "--pack-dir"
    assert gateway._child._command[-1] == os.path.expanduser("~/.cache/open-imagine/h3-pack")
    assert gateway.capabilities().badge == "fp8"


def test_fp8_is_the_only_entry_and_its_name_leaves_the_engine_to_the_description():
    """The NVFP4 entry was dropped for its grain; a section can still set it."""
    from studio.l3_interface_adapters.gateways.model_catalog.registry import BUILTIN_PROVIDERS

    ids = [provider.backend_id for provider in BUILTIN_PROVIDERS if provider.backend_id.startswith("minimax_h3_image")]
    assert sorted(ids) == ["minimax_h3_image", "minimax_h3_image"]
    assert construction.BUILDS == {"minimax_h3_image": ("MiniMax H3-Image", "fp8", 65.0)}


def test_each_precision_keeps_its_own_pack_unless_a_section_names_one(monkeypatch):
    """Each precision reads the same model. Sharing one default folder let a prepare of one
    build overwrite the other's pack, so each then refused to run until prepared again."""
    from studio.l1_entities.model_asset import ModelAsset

    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    folder = DEFAULT_MODEL.replace("/", "--")
    fp8 = os.path.expanduser("~/.cache/open-imagine/h3-pack")
    nvfp4 = os.path.expanduser("~/.cache/open-imagine/h3-pack-nvfp4")
    mixed = os.path.expanduser("~/.cache/open-imagine/h3-pack-fp8-encoder")
    assert PROVIDER.ready_assets is not None

    assert backend_factory("minimax_h3_image")(Config({}))._child._command[-1] == fp8
    assert backend_factory("minimax_h3_image")(Config({"quantize": "nvfp4"}))._child._command[-1] == nvfp4
    assert PROVIDER.ready_assets(Config({})) == (ModelAsset("Pack", os.path.join(fp8, folder), "pack"),)
    assert PROVIDER.ready_assets(Config({"quantize": "nvfp4"})) == (
        ModelAsset("Pack", os.path.join(nvfp4, folder), "pack"),
    )
    assert backend_factory("minimax_h3_image")(Config({"quantize": "fp8-encoder"}))._child._command[-1] == mixed
    assert PROVIDER.ready_assets(Config({"quantize": "fp8-encoder"})) == (
        ModelAsset("Pack", os.path.join(mixed, folder), "pack"),
    )
    # A bf16 entry reads no pack; its child still takes a folder for the argument.
    assert backend_factory("minimax_h3_image")(Config({"quantize": "bf16"}))._child._command[-1] == fp8


def test_the_section_can_keep_its_pack_elsewhere(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend_factory("minimax_h3_image")(Config({"pack_dir": "~/elsewhere"}))

    assert gateway._child._command[-1] == os.path.expanduser("~/elsewhere")


def test_an_unknown_quantize_is_refused_by_name(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    with pytest.raises(ModelConfigurationError, match=r"quantize is 'int4'"):
        backend_factory("minimax_h3_image")(Config({"quantize": "int4"}))


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        backend_factory("minimax_h3_image")(Config({}))


def test_the_section_can_name_the_prompt_enhancer(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = construction.build_rewriter(Config({"rewrite_model": "me/pe"}), "minimax_h3_image")

    assert gateway.modes() == ("generate", "edit")
    assert gateway._child._command[-4:] == ["--model", "me/pe", "--quantize", "bf16"]


def test_the_section_can_hold_the_prompt_enhancer_in_fp8(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = construction.build_rewriter(Config({"rewrite_model": "me/pe", "rewrite_quantize": 8}), "minimax_h3_image")

    assert gateway._child._command[-2:] == ["--quantize", "fp8"]


def test_the_enhancer_refuses_a_width_it_cannot_hold(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    with pytest.raises(ModelConfigurationError, match=r"rewrite_quantize under \[minimax_h3_image\] must be 0 or 8"):
        construction.build_rewriter(Config({"rewrite_model": "me/pe", "rewrite_quantize": 4}), "minimax_h3_image")


def test_without_the_setting_the_page_offers_no_rewrite():
    assert construction.build_rewriter(Config({}), "minimax_h3_image").modes() == ()


def test_only_the_prepare_child_may_build_a_pack(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend_factory("minimax_h3_image")(Config({}))

    assert "--may-build" not in gateway._child._command
    assert gateway._prepare_child._command == [*gateway._child._command, "--may-build"]


def test_the_pack_is_a_file_a_run_needs_unless_the_entry_runs_bf16():
    from studio.l1_entities.model_asset import ModelAsset

    assert PROVIDER.ready_assets is not None
    folder = os.path.join(os.path.expanduser("~/packs"), DEFAULT_MODEL.replace("/", "--"))
    assert PROVIDER.ready_assets(Config({"pack_dir": "~/packs"})) == (ModelAsset("Pack", folder, "pack"),)
    assert PROVIDER.ready_assets(Config({"quantize": "bf16"})) == ()


def test_the_budget_and_credit_follow_the_configured_precision():
    fp8 = Config({})
    nvfp4 = Config({"quantize": "nvfp4"})
    bf16 = Config({"quantize": "bf16"})
    mixed = Config({"quantize": "fp8-encoder"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert (PROVIDER.resident_gib_for_config(fp8), PROVIDER.resident_credit_gib_for_config(fp8)) == (65.0, 60.4)
    assert (PROVIDER.resident_gib_for_config(nvfp4), PROVIDER.resident_credit_gib_for_config(nvfp4)) == (65.0, None)
    assert (PROVIDER.resident_gib_for_config(bf16), PROVIDER.resident_credit_gib_for_config(bf16)) == (None, None)
    # The mixed build's credit is its idle measured after the first image.
    assert (PROVIDER.resident_gib_for_config(mixed), PROVIDER.resident_credit_gib_for_config(mixed)) == (100.0, 92.3)


def test_another_checkpoint_gets_no_budget_and_no_credit():
    custom = Config({"model": "me/h3-image"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(custom) is None
    assert PROVIDER.resident_credit_gib_for_config(custom) is None


def test_the_provider_declares_the_memory_estimator_for_its_shipped_build():
    factory = PROVIDER.estimator
    assert factory is not None
    estimator = factory(Config({}))
    payload = {"mode": "generate", "size": "1024x1024"}

    assert estimator(payload) == 63.5
    assert factory(Config({"quantize": "nvfp4"}))(payload) is None
    assert factory(Config({"model": "me/h3-image"}))(payload) is None
