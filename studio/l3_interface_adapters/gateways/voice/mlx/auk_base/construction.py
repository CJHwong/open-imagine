"""Composition factory for voice/auk."""

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.voice.auk_runtime.construction import (
    CHILD_KEYS,
    _auk_child,
    mlx_environments,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.mlx.auk_base.auk_backend_gateway import AukBackendGateway
from studio.l3_interface_adapters.gateways.voice.mlx.auk_base.storage_assets import storage_assets


def memory_estimator(config):
    return estimate_peak_gib


def voice_auk_backend(config: ModelConfigurationGateway, **_) -> AukBackendGateway:
    return AukBackendGateway(_auk_child(config, "auk_base", "base"))


PROVIDER = ModelProvider(
    "auk_base",
    "voice",
    voice_auk_backend,
    settings=(("auk", CHILD_KEYS), ("auk_base", CHILD_KEYS)),
    estimator=memory_estimator,
    storage_assets=storage_assets,
    storage_name="AuK",
    environments=mlx_environments("auk_base"),
)
