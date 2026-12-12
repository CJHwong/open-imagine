"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.drama3_cuda_child import (
    DEFAULT_CHECKPOINT,
)
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.drama3_cuda_child import (
    DEFAULT_CHECKPOINT_REVISION as DEFAULT_REVISION,
)


def configured_revision(settings) -> str:
    """The configured revision, else the pin for the released repository. Another
    repository or a local folder has no pin."""
    if settings.get("revision"):
        return str(settings["revision"])
    return DEFAULT_REVISION if str(settings.get("checkpoint", DEFAULT_CHECKPOINT)) == DEFAULT_CHECKPOINT else ""


def storage_assets(config):
    settings = config.backend("drama_3")
    checkpoint = str(settings.get("checkpoint", DEFAULT_CHECKPOINT))
    return hub_asset(checkpoint, revision=configured_revision(settings))
