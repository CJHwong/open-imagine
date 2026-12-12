"""Composition factory for music/mlx/yue_2."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.memory_estimate import (
    YUE2_WEIGHT_FLOOR_GIB,
    estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.storage_assets import storage_assets
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.yue2_backend_gateway import Yue2BackendGateway
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.yue2_mlx_child import HELPER_PACKAGE
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild


def uv_launcher() -> str:
    """The uv that runs the studio, so the worker's environment matches the parent's version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("YuE2 needs uv on PATH. Follow the Music setup in docs/how-to/music.md.")
    return found


def music_yue2_backend(config: ModelConfigurationGateway, **_):
    settings = config.backend("yue_2")
    if settings.get("engine", "mlx-q8") != "mlx-q8":
        raise ModelConfigurationError("YuE2 only supports the mlx-q8 engine. Remove the old PyTorch settings.")
    if "python_path" in settings:
        raise ModelConfigurationError(
            "YuE2 no longer takes [yue_2].python_path. The worker runs as a uv script with its own pinned "
            "dependencies. Remove the setting."
        )
    script = Path(__file__).with_name("yue2_mlx_child.py")
    command = [uv_launcher(), "run", "--script", str(script)]
    model_dir = str(settings.get("model_dir", Path.home() / "Library/Caches/models/yue2-mlx"))
    vae_dir = str(settings.get("vae_dir", model_dir + "-vae"))
    if Path(vae_dir).resolve().is_relative_to(Path(model_dir).resolve()):
        raise ModelConfigurationError(
            "[yue_2].vae_dir must be outside model_dir; converted model integrity requires a clean directory."
        )
    transcription_cache = str(
        settings.get("transcription_cache_dir", Path.home() / "Library/Caches/models/yue2-transcription")
    )
    command += ["--transcription-cache-dir", transcription_cache]
    command += ["--model-dir", model_dir, "--vae-dir", vae_dir]
    helpers = Path(transcription_cache).expanduser() / HELPER_PACKAGE
    return Yue2BackendGateway(StdioChild(command), model_dir, vae_dir, command, helpers)


def memory_estimator(config):
    return estimate_peak_gib


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("yue2_mlx_child.py")),)


PROVIDER = ModelProvider(
    "yue_2",
    "music",
    music_yue2_backend,
    settings=(("yue_2", frozenset({"engine", "python_path", "model_dir", "vae_dir", "transcription_cache_dir"})),),
    estimator=memory_estimator,
    storage_assets=storage_assets,
    storage_name="YuE2",
    resident_gib=YUE2_WEIGHT_FLOOR_GIB,
    # The worker releases the generator before a transcription cache miss, and the
    # transcriber releases its model. A live worker may hold no model, so the file
    # floor is a budget and not a credit.
    resident_credit_gib=0.0,
    environments=environments,
)
