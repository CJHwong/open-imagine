"""Storage owned by this model integration.

Both entries read the same repository, so each one resolves its own section and asks for the
same checkpoint. The patterns name what the diffusers pipeline opens, so a cache that kept the
transformer but lost its encoder does not read ready.
"""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset

DEFAULT_MODEL = "Qwen/Qwen-Image-2.1-Turbo"
PIPELINE = (
    "model_index.json",
    "transformer/*.safetensors",
    "transformer/*.index.json",
    "text_encoder/*.safetensors",
    "vae/*.safetensors",
    "processor/*",
    "scheduler/*",
)


def storage_assets_for(backend_id: str):
    def assets(config):
        return hub_asset(str(config.backend(backend_id).get("model", DEFAULT_MODEL)), required=PIPELINE)

    return assets


storage_assets = storage_assets_for("qwen_image_2_1_turbo")
