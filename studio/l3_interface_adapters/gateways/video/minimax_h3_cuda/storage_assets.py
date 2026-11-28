"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.video.minimax_h3_cuda.minimax_h3_cuda_child import (
    DEFAULT_REVISION,
    FLASH_REVISION,
    TRANSFORMERS,
)

DEFAULT_MODEL = "MiniMaxAI/MiniMax-H3"
# The child pins this repository's revision. Flash reads the encoder and the VAEs of DEFAULT_MODEL.
FLASH_MODEL = "VideoRebirthAI/hyperflow-h3-flash"
# What each entry opens. The safetensors patterns are required, because a folder that holds
# only its config is the interrupted cache the child used to accept.
H3_REQUIRED = (
    "model_index.json",
    "modular_model_index.json",
    "LICENSE",
    "transformer/*.safetensors",
    "transformer_ref/*.safetensors",
    "text_encoder/*.safetensors",
    "vae/*.safetensors",
    "audio_vae/*.safetensors",
    "processor/*",
    "tokenizer/*",
    "scheduler/*",
    "audio_scheduler/*",
)
SHARED_REQUIRED = tuple(pattern for pattern in H3_REQUIRED if pattern.split("/")[0] not in TRANSFORMERS)
FLASH_REQUIRED = ("fl2va_bf16/*.safetensors", "ref2va_bf16/*.safetensors", "LICENSE", "NOTICE")


def _base_asset(config, required):
    model = str(config.backend("minimax_h3_cuda").get("model", DEFAULT_MODEL))
    return hub_asset(model, required=required, revision=DEFAULT_REVISION)


def storage_assets(config):
    return _base_asset(config, H3_REQUIRED)


def flash_storage_assets(config):
    """Flash owns only its two transformers. The text encoder and the VAEs belong to base H3, and
    its readiness names them: a plan that called Flash ready without them would download them at
    its first run."""
    return _base_asset(config, SHARED_REQUIRED) + hub_asset(
        FLASH_MODEL, required=FLASH_REQUIRED, revision=FLASH_REVISION
    )
