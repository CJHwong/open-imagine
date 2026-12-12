from unittest.mock import Mock

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5 import construction
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.construction import (
    DEFAULT_MODEL,
    PROVIDER,
    ltx25_cuda_backend,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return self._section[key]


def test_the_provider_names_the_cuda_engine_and_the_video_kind():
    assert PROVIDER.engine == "cuda" and PROVIDER.kind == "video"
    assert PROVIDER.backend_id == "ltx_2_5"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (78.6, 78.6)


def test_the_command_runs_the_child_on_312_with_the_model(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = ltx25_cuda_backend(Config({}))
    assert gateway._child._command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert gateway._child._command[-4:] == [
        "--model",
        DEFAULT_MODEL,
        "--revision",
        "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3",
    ]


def test_a_configured_revision_reaches_the_child(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = ltx25_cuda_backend(Config({"revision": "abc"}))
    assert gateway._child._command[-2:] == ["--revision", "abc"]


def test_another_model_carries_no_pin(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = ltx25_cuda_backend(Config({"model": "/weights/ltx"}))
    assert gateway._child._command[-2:] == ["--model", "/weights/ltx"]


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        ltx25_cuda_backend(Config({}))


def test_the_uv_that_runs_the_studio_launches_the_child(monkeypatch):
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    assert construction.uv_launcher() == "/opt/uv/bin/uv"


def test_the_backend_and_its_rewriter_share_one_child_in_a_studio(monkeypatch):
    """The enhancer lives in the video child, so a second child would load the video model twice."""
    from studio.l2_use_cases.model_services import ModelServices
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.rewriter import Ltx25CudaRewriter

    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    assert PROVIDER.rewriter is not None
    services = ModelServices(run_process=Mock())

    backend = ltx25_cuda_backend(Config({}), services=services)
    rewriter = PROVIDER.rewriter(Config({}), "ltx_2_5", services=services)

    assert isinstance(rewriter, Ltx25CudaRewriter)
    assert rewriter._child is backend._child
    assert rewriter._rewritten is backend._rewritten
    other = ltx25_cuda_backend(Config({}), services=ModelServices(run_process=Mock()))
    assert other._child is not backend._child


def test_without_a_studio_each_build_gets_its_own_child(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    assert PROVIDER.rewriter is not None
    rewriter = PROVIDER.rewriter(Config({}), "ltx_2_5")
    assert rewriter._child is not ltx25_cuda_backend(Config({}))._child


def test_the_provider_declares_the_memory_estimator():
    estimator = PROVIDER.estimator
    assert estimator is not None
    payload = {"mode": "generate", "width": 384, "height": 384, "num_frames": 25}
    assert estimator(Config({}))(payload) == 84.0
    assert estimator(Config({"model": "me/ltx-2.5"}))(payload) is None


def test_the_prepare_fetch_is_the_child_command_with_the_edit_flag(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = ltx25_cuda_backend(Config({}))
    assert gateway._fetch_edit == [*gateway._child._command, "--fetch-edit"]


def test_another_checkpoint_gets_no_budget_and_no_credit():
    custom = Config({"model": "me/ltx-2.5"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(custom) is None
    assert PROVIDER.resident_credit_gib_for_config(custom) is None
    assert PROVIDER.resident_gib_for_config(Config({})) == 78.6
    assert PROVIDER.resident_credit_gib_for_config(Config({})) == 78.6


def test_another_revision_gets_no_budget_no_credit_and_no_estimate():
    revision = Config({"revision": "abc"})
    payload = {"mode": "generate", "width": 384, "height": 384, "num_frames": 25}

    assert PROVIDER.estimator is not None
    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.estimator(revision)(payload) is None
    assert PROVIDER.resident_gib_for_config(revision) is None
    assert PROVIDER.resident_credit_gib_for_config(revision) is None
    assert PROVIDER.resident_gib_for_config(Config({"revision": "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"})) == 78.6
