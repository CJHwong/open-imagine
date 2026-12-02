"""Storage owned by this model integration.

Both entries read the same repository, so each one resolves its own section and asks for the
same checkpoint.
"""

from studio.l1_entities.model_asset import ModelAsset
from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.preparation import is_hub_repository

DEFAULT_MODEL = "MiniMaxAI/MiniMax-H3-Image"


def storage_assets_for(backend_id: str):
    def assets(config):
        settings = config.backend(backend_id)
        model = hub_asset(str(settings.get("model", DEFAULT_MODEL)))
        # A named enhancer is part of what this selection reads, so readiness checks it too.
        rewriter = str(settings.get("rewrite_model", "") or "")
        if not rewriter:
            return model
        if is_hub_repository(rewriter):
            return (*model, *hub_asset(rewriter, "Rewriter"))
        return (*model, ModelAsset("Rewriter", rewriter))

    return assets


storage_assets = storage_assets_for("minimax_h3_image")
