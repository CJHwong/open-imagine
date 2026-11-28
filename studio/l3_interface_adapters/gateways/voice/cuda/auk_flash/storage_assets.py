"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset

FLASH_MODEL = "tencent/AuK-Flash"
# The child pins both revisions. The release alone does not load without its encoder.
ENCODER_MODEL = "Qwen/Qwen2.5-Omni-3B"


def storage_assets(config):
    return hub_asset(FLASH_MODEL) + hub_asset(ENCODER_MODEL)
