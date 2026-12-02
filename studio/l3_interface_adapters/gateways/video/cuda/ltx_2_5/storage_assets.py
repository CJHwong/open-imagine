"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.layout import UPSAMPLER_REPOSITORY, UPSAMPLER_REVISION
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_child import EDIT_EFFECTS, edit_file

DEFAULT_MODEL = "Lightricks/LTX-2.5-Diffusers"


def storage_assets(config):
    """The model, and the files Edit reads offline: each effect's adapter and the upsampler."""
    model = str(config.backend("ltx_2_5").get("model", DEFAULT_MODEL))
    adapters = (
        hub_asset(repository, label, required=(filename,), revision=revision)
        for adapter, (card, version, revision, label) in EDIT_EFFECTS.items()
        for repository, filename in (edit_file(card, version, adapter),)
    )
    return (
        *hub_asset(model),
        *(asset for pair in adapters for asset in pair),
        *hub_asset(
            UPSAMPLER_REPOSITORY,
            "Layout to Render upsampler",
            required=("latent_upsampler/config.json",),
            revision=UPSAMPLER_REVISION,
        ),
    )
