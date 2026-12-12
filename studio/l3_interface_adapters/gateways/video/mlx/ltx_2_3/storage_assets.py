"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset, hub_asset
from studio.l3_interface_adapters.gateways.preparation import is_hub_repository
from studio.l3_interface_adapters.gateways.video.gemma3.prompt_enhancer import GEMMA_REPOSITORY

# The files the pinned engine opens for a generate, with or without keyframes. The engine
# prefers a versioned file to its unversioned twin, so the repository's
# `transformer-distilled.safetensors` and `ltx-2.3-22b-distilled-lora-384.safetensors` are
# never read, nor are the x1.5 and temporal upscalers. Those four are about 30 GB of the
# repository's 88 GB. The prepare fetches only this list, and readiness requires all of it.
HUB_FILES = (
    "*.json",
    "connector.safetensors",
    "transformer-distilled-1.1.safetensors",
    "transformer-dev.safetensors",
    "ltx-2.3-22b-distilled-lora-384-1.1.safetensors",
    "spatial_upscaler_x2_v1_1.safetensors",
    "vae_encoder.safetensors",
    "vae_decoder.safetensors",
    "audio_vae.safetensors",
    "vocoder.safetensors",
)


def storage_assets(config):
    model = str(config.backend("mlx_video").get("model_ltx23", ""))
    if not model:
        return ()
    # The Rewrite and an enhanced clip load Gemma, so readiness checks it beside the model.
    rewriter = hub_asset(GEMMA_REPOSITORY, "Rewriter")
    # The same rule as the runner, so readiness looks where the prepare fetched.
    if not is_hub_repository(model):
        return (*configured_asset(config, "mlx_video", "model_ltx23", "Weights"), *rewriter)
    return (*hub_asset(model, required=HUB_FILES), *rewriter)
