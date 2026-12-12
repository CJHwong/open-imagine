"""Composition factory for voice/mlx/drama_3."""

from pathlib import Path

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.drama3_backend_gateway import Drama3BackendGateway
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.memory_estimate import (
    DRAMA_WEIGHTS_GIB,
    estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.storage_assets import storage_assets


def voice_drama_backend(config: ModelConfigurationGateway, **_):
    child_path = Path(__file__).with_name("drama3_child.py")
    settings = config.backend("drama_3")
    script = str(settings.get("child_script", child_path))
    python = settings.get("python_path")
    command = [str(python), script] if python else ["uv", "run", "--script", script]
    return Drama3BackendGateway(StdioChild(command))


def memory_estimator(config):
    return estimate_peak_gib


def environments(config: ModelConfigurationGateway):
    """None when a configured Python runs the child, because uv then builds nothing."""
    settings = config.backend("drama_3")
    if settings.get("python_path"):
        return ()
    return (engine_environment(str(settings.get("child_script", Path(__file__).with_name("drama3_child.py")))),)


PROVIDER = ModelProvider(
    "drama_3",
    "voice",
    voice_drama_backend,
    settings=(("drama_3", frozenset({"child_script", "python_path"})),),
    estimator=memory_estimator,
    storage_assets=storage_assets,
    storage_name="Drama-3",
    resident_gib=DRAMA_WEIGHTS_GIB,
    # The weight-file floor is not a measured resident upper, so it grants no credit.
    resident_credit_gib=0.0,
    environments=environments,
)
