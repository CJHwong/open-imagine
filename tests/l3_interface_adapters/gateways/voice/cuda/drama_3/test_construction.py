import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3 import construction
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.construction import (
    DEFAULT_CHECKPOINT,
    PROVIDER,
    voice_drama_cuda_backend,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return self._section[key]


def test_the_provider_names_the_cuda_engine_and_the_voice_kind():
    assert PROVIDER.engine == "cuda" and PROVIDER.kind == "voice"
    assert PROVIDER.backend_id == "drama_3"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (45.2, 45.2)


def test_the_command_runs_the_child_on_python_312_with_the_checkpoint(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = voice_drama_cuda_backend(Config({}))

    assert gateway._child._command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert gateway._child._command[-4:] == [
        "--checkpoint",
        DEFAULT_CHECKPOINT,
        "--revision",
        "78e5ab79e49aa9a25abe8799eff2c4d73a1c3216",
    ]


def test_a_configured_revision_reaches_the_child(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = voice_drama_cuda_backend(Config({"revision": "abc"}))
    assert gateway._child._command[-2:] == ["--revision", "abc"]


def test_a_local_checkpoint_carries_no_pin(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = voice_drama_cuda_backend(Config({"checkpoint": "/weights/drama"}))
    assert gateway._child._command[-2:] == ["--checkpoint", "/weights/drama"]


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        voice_drama_cuda_backend(Config({}))


def test_the_provider_declares_the_memory_estimator():
    estimator = PROVIDER.estimator
    assert estimator is not None
    payload = {"mode": "generate", "text": "hello"}
    assert estimator(Config({}))(payload) == 51.0
    assert estimator(Config({"checkpoint": "me/drama-3"}))(payload) is None


def test_another_checkpoint_gets_no_budget_and_no_credit():
    custom = Config({"checkpoint": "me/drama-3"})

    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(custom) is None
    assert PROVIDER.resident_credit_gib_for_config(custom) is None
    assert PROVIDER.resident_gib_for_config(Config({})) == 45.2
    assert PROVIDER.resident_credit_gib_for_config(Config({})) == 45.2


def test_another_revision_gets_no_budget_no_credit_and_no_estimate():
    revision = Config({"revision": "abc"})

    assert PROVIDER.estimator is not None
    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.estimator(revision)({"mode": "generate", "text": "hello"}) is None
    assert PROVIDER.resident_gib_for_config(revision) is None
    assert PROVIDER.resident_credit_gib_for_config(revision) is None
    assert PROVIDER.resident_gib_for_config(Config({"revision": "78e5ab79e49aa9a25abe8799eff2c4d73a1c3216"})) == 45.2
