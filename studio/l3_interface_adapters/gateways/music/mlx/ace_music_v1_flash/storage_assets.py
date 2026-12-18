"""Storage and weight selection owned by this model integration."""

from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset

DEFAULT_SHEETSAGE2_DIR = "~/.cache/open-imagine/ace-music-sheetsage2"


def configured_sheetsage2_dir(config) -> str:
    return str(Path(config.backend("ace_music_v1_flash").get("sheetsage2_dir", DEFAULT_SHEETSAGE2_DIR)).expanduser())


def sheetsage2_ready(directory) -> bool:
    root = Path(str(directory)).expanduser()
    python = next(
        (
            path
            for path in (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe")
            if path.is_file()
        ),
        None,
    )
    model = root / "SheetSage2"
    encoder = root / "MERT-v2-FullSong"
    return bool(
        python
        and (model / "infer.py").is_file()
        and (model / "config.json").is_file()
        and (encoder / "model.safetensors").is_file()
    )


DEFAULT_MODEL_DIR = "~/.cache/open-imagine/ace-music-v1-flash"
DEFAULT_BITS = 4
ALLOWED_BITS = (4, 8)


def configured_bits(config) -> int:
    value = config.backend("ace_music_v1_flash").get("bits", DEFAULT_BITS)
    try:
        bits = int(value)
    except (TypeError, ValueError) as error:
        raise ModelConfigurationError("ACE Music on MLX takes bits = 4 or 8.") from error
    if bits not in ALLOWED_BITS:
        raise ModelConfigurationError("ACE Music on MLX takes bits = 4 or 8.")
    return bits


def weights_required(bits: int) -> tuple[str, ...]:
    """The files the child reads for this precision. The drafter is optional."""
    return (
        "config.json",
        f"lm-mlx-{bits}bit/config.json",
        "dit/config.json",
        "decoder/config.json",
    )


def storage_assets(config):
    bits = configured_bits(config)
    return configured_asset(
        config,
        "ace_music_v1_flash",
        "model_dir",
        "Weights",
        DEFAULT_MODEL_DIR,
        required=weights_required(bits),
    )
