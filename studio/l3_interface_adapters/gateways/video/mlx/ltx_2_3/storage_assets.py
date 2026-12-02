"""Storage owned by this model integration."""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset, hub_asset
from studio.l3_interface_adapters.gateways.preparation import is_hub_repository
from studio.l3_interface_adapters.gateways.video.gemma3.prompt_enhancer import GEMMA_REPOSITORY


def storage_assets(config):
    model = str(config.backend("mlx_video").get("model_ltx23", ""))
    if not model:
        return ()
    # The Rewrite and an enhanced clip load Gemma, so readiness checks it beside the model.
    rewriter = hub_asset(GEMMA_REPOSITORY, "Rewriter")
    # The same rule as the runner, so readiness looks where the prepare fetched.
    if not is_hub_repository(model):
        return (*configured_asset(config, "mlx_video", "model_ltx23", "Weights"), *rewriter)
    return (*hub_asset(model), *rewriter)
