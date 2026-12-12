"""Storage owned by this model integration.

Both entries read the same repository, so each one resolves its own section and asks for the
same checkpoint. The patterns name what the diffusers pipeline opens, so a cache that kept the
transformer but lost its encoder does not read ready.
"""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset

DEFAULT_MODEL = "Qwen/Qwen-Image-2.1-Turbo"
# The snapshot every memory figure was measured on, read from the DGX Spark's cache on
# 2026-12-06. The child holds the same value; it cannot import this module.
DEFAULT_REVISION = "fc13ba1986fcb905854dc8de2f52eee395f49b5b"
PIPELINE = (
    "model_index.json",
    "transformer/*.safetensors",
    "transformer/*.index.json",
    "text_encoder/*.safetensors",
    "vae/*.safetensors",
    "processor/*",
    "scheduler/*",
)


def configured_revision(settings) -> str:
    """The configured revision, else the pin for the released repository. Another
    repository or a local folder has no pin."""
    if settings.get("revision"):
        return str(settings["revision"])
    return DEFAULT_REVISION if str(settings.get("model", DEFAULT_MODEL)) == DEFAULT_MODEL else ""


def storage_assets_for(backend_id: str):
    def assets(config):
        settings = config.backend(backend_id)
        model = str(settings.get("model", DEFAULT_MODEL))
        return hub_asset(model, required=PIPELINE, revision=configured_revision(settings))

    return assets


storage_assets = storage_assets_for("qwen_image_2_1_turbo")
