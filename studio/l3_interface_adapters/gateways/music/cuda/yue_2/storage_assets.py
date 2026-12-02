"""Storage owned by this model integration.

Both entries read the same repository, so each one resolves its own section and asks for the
same checkpoint. The NVFP4 entry also builds a pack from it, which is not a repository
download and is not declared here.
"""

from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import hub_asset
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.yue2_cuda_child import (
    MERT,
    MERT_REVISION,
    SHEETSAGE,
    SHEETSAGE_REVISION,
)

DEFAULT_MODEL = "m-a-p/YuE2-3B"


def storage_assets_for(backend_id: str):
    def assets(config):
        model = str(config.backend(backend_id).get("model", DEFAULT_MODEL))
        # Transcription reads SheetSage2 on MERT-v2 offline, so readiness checks both.
        return (
            *hub_asset(model),
            *hub_asset(SHEETSAGE, "Transcription", required=("config.json",), revision=SHEETSAGE_REVISION),
            *hub_asset(MERT, "Transcription encoder", required=("config.json",), revision=MERT_REVISION),
        )

    return assets


storage_assets = storage_assets_for("yue_2")
