"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.layout import UPSAMPLER_REPOSITORY, UPSAMPLER_REVISION
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_child import (
    DEFAULT_MODEL,
    DEFAULT_REVISION,
    EDIT_EFFECTS,
    edit_file,
)


def configured_revision(settings) -> str:
    """The configured revision, else the pin for the released repository. Another
    repository or a local folder has no pin."""
    if settings.get("revision"):
        return str(settings["revision"])
    return DEFAULT_REVISION if str(settings.get("model", DEFAULT_MODEL)) == DEFAULT_MODEL else ""


def storage_assets(config):
    """The model, and the files Edit reads offline: each effect's adapter and the upsampler."""
    settings = config.backend("ltx_2_5")
    model = str(settings.get("model", DEFAULT_MODEL))
    adapters = (
        hub_asset(repository, label, required=(filename,), revision=revision)
        for adapter, (card, version, revision, label) in EDIT_EFFECTS.items()
        for repository, filename in (edit_file(card, version, adapter),)
    )
    return (
        *hub_asset(model, revision=configured_revision(settings)),
        *(asset for pair in adapters for asset in pair),
        *hub_asset(
            UPSAMPLER_REPOSITORY,
            "Layout to Render upsampler",
            required=("latent_upsampler/config.json",),
            revision=UPSAMPLER_REVISION,
        ),
    )
