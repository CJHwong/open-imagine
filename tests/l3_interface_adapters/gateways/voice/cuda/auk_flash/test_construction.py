"""The provider is a CUDA voice model with a footprint and a uv-launched shared child."""

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.voice.auk_runtime import construction as runtime_construction
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash import construction
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.construction import (
    PROVIDER,
    voice_auk_flash_cuda_backend,
)


class Config:
    def backend(self, backend_id):
        return {}

    def required(self, backend_id, key):
        raise KeyError(key)


def test_the_provider_names_the_cuda_engine_and_the_voice_kind():
    assert (PROVIDER.engine, PROVIDER.kind, PROVIDER.backend_id) == ("cuda", "voice", "auk_flash")
    assert callable(PROVIDER.resident_gib) and callable(PROVIDER.resident_credit_gib)


@pytest.mark.parametrize(
    ("integrated", "footprint", "credit", "peak"),
    [(True, 15.6, 15.3, 20.6), (False, 30.3, 0.0, 31.1)],
)
def test_the_footprint_and_the_estimator_follow_the_device(monkeypatch, integrated, footprint, credit, peak):
    monkeypatch.setattr(construction, "integrated_memory", lambda: integrated)
    declared = PROVIDER.resident_gib
    counted = PROVIDER.resident_credit_gib
    estimator = PROVIDER.estimator
    assert callable(declared) and callable(counted)
    assert estimator is not None

    assert declared() == footprint
    assert counted() == credit
    assert estimator(Config())({"mode": "design", "seconds": 4}) == peak


def test_the_command_runs_the_shared_child_script_with_the_flash_variant(monkeypatch):
    monkeypatch.setattr(runtime_construction, "uv_launcher", lambda: "/bin/uv")

    gateway = voice_auk_flash_cuda_backend(Config())

    command = gateway._engine._child._command
    assert command[:3] == ["/bin/uv", "run", "--script"]
    assert command[3].endswith("auk_cuda_child.py")
    assert command[4:] == ["--variant", "flash"]


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(runtime_construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        voice_auk_flash_cuda_backend(Config())
