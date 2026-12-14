"""Shared composition for the CUDA language models: one pinned child, one command shape."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.preparation import engine_environment, is_hub_repository

CHILD_SCRIPT = Path(__file__).with_name("language_cuda_child.py")


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("The Prompt Assistant on CUDA needs uv on PATH.")
    return found


def language_child_command(model: str, vision: bool, thoughts: bool = False) -> list[str]:
    command = [uv_launcher(), "run", "--python", "3.12", "--script", str(CHILD_SCRIPT), "--model", model]
    if vision:
        command.append("--vision")
    if thoughts:
        command.append("--thoughts")
    return command


def weights_assets(backend_id: str, default_repo: str):
    """The weights a prepare fetches and a run reads: one hub repository or one folder."""

    def assets(config: ModelConfigurationGateway) -> tuple[ModelAsset, ...]:
        repo = str(config.backend(backend_id).get("repo") or default_repo)
        return hub_asset(repo) if is_hub_repository(repo) else (ModelAsset("Weights", repo),)

    return assets


def environments(config: ModelConfigurationGateway) -> tuple[ModelAsset, ...]:
    """The child's PEP 723 environment, built by a prepare before a run starts it."""
    return (engine_environment(CHILD_SCRIPT, "3.12"),)
