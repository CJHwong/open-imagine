"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset, hub_asset
from studio.l3_interface_adapters.gateways.video.gemma3.prompt_enhancer import GEMMA_REPOSITORY


def storage_assets(config):
    # The Rewrite and an enhanced clip load Gemma, so readiness checks it beside the model.
    return (*configured_asset(config, "mlx_video", "model_ltx25", "Weights"), *hub_asset(GEMMA_REPOSITORY, "Rewriter"))
