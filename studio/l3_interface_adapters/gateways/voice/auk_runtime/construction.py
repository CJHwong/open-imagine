"""Construct the shared AuK child process."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

CHILD_KEYS = frozenset({"child_script"})
"""AuK on the Mac reads the child script from [auk], or from the model's own table."""


def _auk_script(config: ModelConfigurationGateway, backend_id: str) -> str:
    settings = {**config.backend("auk"), **config.backend(backend_id)}
    return str(settings.get("child_script", Path(__file__).with_name("auk_child.py")))


def _auk_child(config: ModelConfigurationGateway, backend_id: str, variant: str) -> StdioChild:
    return StdioChild(["uv", "run", "--script", _auk_script(config, backend_id), "--variant", variant])


def mlx_environments(backend_id: str):
    return lambda config: (engine_environment(_auk_script(config, backend_id)),)


def cuda_environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("auk_cuda_child.py")),)


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("AuK on CUDA needs uv on PATH.")
    return found


def cuda_child(variant: str) -> StdioChild:
    script = Path(__file__).with_name("auk_cuda_child.py")
    return StdioChild([uv_launcher(), "run", "--script", str(script), "--variant", variant])
