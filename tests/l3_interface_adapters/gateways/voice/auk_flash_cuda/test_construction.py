"""The provider is a CUDA voice model with a footprint and a uv-launched shared child."""

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.construction import (
    PROVIDER,
    voice_auk_flash_cuda_backend,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime import construction as runtime_construction


class Config:
    def backend(self, backend_id):
        return {}

    def required(self, backend_id, key):
        raise KeyError(key)


def test_the_provider_names_the_cuda_engine_and_the_voice_kind():
    assert (PROVIDER.engine, PROVIDER.kind, PROVIDER.backend_id) == ("cuda", "voice", "auk_flash_cuda")
    assert PROVIDER.resident_gib == 30.3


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


def test_the_provider_declares_the_memory_estimator():
    estimator = PROVIDER.estimator
    assert estimator is not None
    assert estimator(Config())({"mode": "design", "seconds": 4}) == 31.1
