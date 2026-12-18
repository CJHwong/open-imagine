"""Composition factory for music/mlx/ace_music_v1_flash."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.ace_music_mlx_backend_gateway import (
    AceMusicMlxBackendGateway,
)
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.memory_estimate import (
    ACE_MUSIC_MLX_RESIDENT_GIB,
    estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.storage_assets import (
    DEFAULT_BITS,
    DEFAULT_MODEL_DIR,
    configured_bits,
    configured_sheetsage2_dir,
    sheetsage2_ready,
    storage_assets,
)
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("ACE Music needs uv on PATH. Follow the Music setup in docs/how-to/music.md.")
    return found


def ace_music_mlx_backend(config: ModelConfigurationGateway, **_):
    bits = configured_bits(config)
    settings = config.backend("ace_music_v1_flash")
    model_dir = str(Path(str(settings.get("model_dir", DEFAULT_MODEL_DIR))).expanduser())
    sheetsage2_dir = configured_sheetsage2_dir(config)
    sheetsage2 = sheetsage2_ready(sheetsage2_dir)
    script = Path(__file__).with_name("ace_music_mlx_child.py")
    command = [
        uv_launcher(),
        "run",
        "--script",
        str(script),
        "--models",
        model_dir,
        "--bits",
        str(bits),
        "--backend",
        "mlx",
        "--lm-backend",
        "mlx",
        "--sheetsage2-dir",
        sheetsage2_dir,
    ]
    return AceMusicMlxBackendGateway(
        StdioChild(command),
        model_dir=model_dir,
        bits=bits,
        sheetsage2=sheetsage2,
        fetch=(*command, "--download"),
    )


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("ace_music_mlx_child.py")),)


def memory_estimator(config):
    if config.backend("ace_music_v1_flash").get("bits", DEFAULT_BITS) != 4:
        return lambda payload: None
    return estimate_peak_gib


PROVIDER = ModelProvider(
    "ace_music_v1_flash",
    "music",
    ace_music_mlx_backend,
    settings=(("ace_music_v1_flash", frozenset({"model_dir", "bits", "sheetsage2_dir"})),),
    estimator=memory_estimator,
    engine="mlx",
    storage_assets=storage_assets,
    storage_name="ACE Music v1 Flash",
    resident_gib=ACE_MUSIC_MLX_RESIDENT_GIB,
    resident_credit_gib=0.0,
    environments=environments,
)
