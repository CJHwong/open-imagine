"""The provider is a CUDA voice model with a footprint and a uv-launched child."""

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda import construction
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.construction import (
    PROVIDER,
    voice_auk_flash_cuda_backend,
)


class Config:
    def backend(self, backend_id):
        return {}

    def required(self, backend_id, key):
        raise KeyError(key)


def test_the_provider_names_the_cuda_engine_and_the_voice_kind():
    assert (PROVIDER.engine, PROVIDER.kind, PROVIDER.backend_id) == ("cuda", "voice", "auk_flash_cuda")
    assert PROVIDER.resident_gib == 30.3


def test_the_command_runs_the_child_script_with_the_studio_uv(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = voice_auk_flash_cuda_backend(Config())

    command = gateway._engine._child._command
    assert command[:3] == ["/bin/uv", "run", "--script"]
    assert command[3].endswith("auk_flash_cuda_child.py")


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        voice_auk_flash_cuda_backend(Config())


def test_the_provider_declares_the_memory_estimator():
    estimator = PROVIDER.estimator
    assert estimator is not None
    assert estimator(Config())({"mode": "design", "seconds": 4}) == 31.1
