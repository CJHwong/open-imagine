"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset

AUK_MODEL = "tencent/AuK"
AUK_REVISION = "790742b71a4430120daf2b2099192abae449eb9f"
# The child pins both revisions. The base release alone does not load without its encoder.
ENCODER_MODEL = "Qwen/Qwen2.5-Omni-3B"
ENCODER_REVISION = "f75b40e3da2003cdd6e1829b1f420ca70797c34e"


def storage_assets(config):
    return hub_asset(
        AUK_MODEL,
        required=("config.yaml", "auk_base.safetensors", "vae.safetensors"),
        revision=AUK_REVISION,
    ) + hub_asset(ENCODER_MODEL, revision=ENCODER_REVISION)
