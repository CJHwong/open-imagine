"""Storage owned by this model integration."""

from pathlib import Path

from studio.l1_entities.model_asset import ModelAsset
from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.download import BASE_SOURCE
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import (
    DEFAULT_ENGINE,
    FLASH_PACK,
    FLASH_PICTURE_PACK,
    pack_files,
    shared_files,
)

ROOT = Path()
SHARED_REQUIRED = tuple(str(path) for path in shared_files(ROOT))
BASE_REQUIRED = tuple(f"{BASE_SOURCE[2]}/{name}" for name in BASE_SOURCE[3] if name.endswith((".safetensors", ".json")))


FLASH_REQUIRED = tuple(path.name for path in pack_files(ROOT, FLASH_PACK))


def storage_assets(config):
    """The model folder also holds Flash, so base H3 names its own files: a folder with only
    Flash in it is not base H3."""
    weights = configured_asset(
        config, "minimax_h3", "model_dir", "Weights", required=(*BASE_REQUIRED, *SHARED_REQUIRED)
    )
    return weights + configured_asset(config, "minimax_h3", "engine_dir", "Runtime", kind="runtime")


def engine_assets(config):
    """The engine source, which a run imports. A prepare clones it."""
    return configured_asset(
        config,
        "minimax_h3",
        "engine_dir",
        "Engine source",
        DEFAULT_ENGINE,
        required=("scripts/generate_staged.py",),
    )


def flash_ready_assets(config):
    """What Flash reads and base H3 owns: the engine, the text encoder and the VAEs."""
    shared = configured_asset(config, "minimax_h3", "model_dir", "Text encoder and VAEs", required=SHARED_REQUIRED)
    return shared + engine_assets(config)


def flash_storage_assets(config):
    """Flash owns only its transformers, folders inside the model folder of base H3. The text
    encoder, the VAEs and the engine belong to base H3.

    The picture pack is a second download that only a clip with pictures needs. Its kind is
    not one that readiness requires, so a model without it, or with a part of it, stays ready
    for every other clip."""
    root = config.backend("minimax_h3").get("model_dir")
    if not root:
        return ()
    return (
        ModelAsset("Weights", str(Path(str(root)) / FLASH_PACK), required=FLASH_REQUIRED),
        ModelAsset("Picture weights", str(Path(str(root)) / FLASH_PICTURE_PACK), kind="optional"),
    )
