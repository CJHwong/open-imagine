"""Storage and weight selection owned by this model integration."""

import math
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
DEFAULT_BITS = 8
DEFAULT_LM_BACKEND = "vllm"
DEFAULT_GPU_MEMORY_UTILIZATION = 0.35
ALLOWED_LM_BACKENDS = ("vllm", "transformers")
ALLOWED_BITS = (4, 8, 16)


def configured_gpu_memory_utilization(config) -> float:
    value = config.backend("ace_music_v1_flash").get("gpu_memory_utilization", DEFAULT_GPU_MEMORY_UTILIZATION)
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ModelConfigurationError(
            "ACE Music on CUDA takes gpu_memory_utilization between 0.05 and 0.95."
        ) from error
    if not math.isfinite(number) or not 0.05 <= number <= 0.95:
        raise ModelConfigurationError("ACE Music on CUDA takes gpu_memory_utilization between 0.05 and 0.95.")
    return number


def configured_lm_backend(config) -> str:
    value = config.backend("ace_music_v1_flash").get("lm_backend", DEFAULT_LM_BACKEND)
    if value not in ALLOWED_LM_BACKENDS:
        raise ModelConfigurationError("ACE Music on CUDA takes lm_backend = vllm or transformers.")
    return value


def configured_bits(config, lm_backend: str | None = None) -> int:
    settings = config.backend("ace_music_v1_flash")
    lm_backend = lm_backend or configured_lm_backend(config)
    default = 16 if lm_backend == "transformers" else DEFAULT_BITS
    value = settings.get("bits", default)
    try:
        bits = int(value)
    except (TypeError, ValueError) as error:
        raise ModelConfigurationError("ACE Music on CUDA takes bits = 4, 8 or 16.") from error
    if bits not in ALLOWED_BITS:
        raise ModelConfigurationError("ACE Music on CUDA takes bits = 4, 8 or 16.")
    if lm_backend == "transformers" and bits != 16:
        raise ModelConfigurationError("ACE Music with lm_backend = transformers runs BF16; use bits = 16.")
    return bits


def language_model_folder(bits: int, lm_backend: str) -> str:
    if lm_backend == "transformers" or bits == 16:
        return "lm"
    return f"lm-int{bits}"


def weights_required(bits: int, lm_backend: str) -> tuple[str, ...]:
    """The files the child reads for this build. The drafter is optional on CUDA."""
    return (
        "config.json",
        f"{language_model_folder(bits, lm_backend)}/config.json",
        "dit/config.json",
        "decoder/config.json",
    )


def storage_assets(config):
    lm_backend = configured_lm_backend(config)
    bits = configured_bits(config, lm_backend)
    return configured_asset(
        config,
        "ace_music_v1_flash",
        "model_dir",
        "Weights",
        DEFAULT_MODEL_DIR,
        required=weights_required(bits, lm_backend),
    )
