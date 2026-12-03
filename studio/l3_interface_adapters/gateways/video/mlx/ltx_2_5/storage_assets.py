"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset, hub_asset
from studio.l3_interface_adapters.gateways.video.gemma3.prompt_enhancer import GEMMA_REPOSITORY
from studio.l3_interface_adapters.gateways.video.ltx_runtime.runner import PackSource

# The pack that fills the folder `model_ltx25` names, at the revision the studio was measured
# on. Only the audio track route opens transformer-dev, so a pack without it still runs a
# text-only clip and reads as present.
PACK = PackSource(
    "dgrauet/ltx-2.5-mlx-q8",
    "746ca9aacb697d2c739f544d68b584214dedcc75",
    (
        "audio_vae.safetensors",
        "chat_template.jinja",
        "connector.safetensors",
        "duration_head.safetensors",
        "embedded_config.json",
        "generation_config.json",
        "ltx-2.5-22b-distilled-lora-450-bf16.safetensors",
        "processor_config.json",
        "quantize_config.json",
        "spatial_upscaler_x2_v1_0.safetensors",
        "spatial_upscaler_x2_v1_0_config.json",
        "split_model.json",
        "temporal_upscaler_x2_v1_0.safetensors",
        "temporal_upscaler_x2_v1_0_config.json",
        "text_encoder.safetensors",
        "text_encoder_config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "transformer-dev.safetensors",
        "transformer-distilled.safetensors",
        "vae_decoder_av.safetensors",
        "vae_decoder_conv.safetensors",
        "vae_encoder_av.safetensors",
        "vae_encoder_conv.safetensors",
        "vocoder.safetensors",
    ),
    optional=("transformer-dev.safetensors",),
)


def storage_assets(config):
    # The Rewrite and an enhanced clip load Gemma, so readiness checks it beside the model.
    # The pack reads present only with every file a run needs.
    return (
        *configured_asset(config, "mlx_video", "model_ltx25", "Weights", required=PACK.required),
        *hub_asset(GEMMA_REPOSITORY, "Rewriter"),
    )
