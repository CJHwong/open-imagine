"""Composition factory for image/mlx/flux_2_klein."""

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.mlx.flux_2_klein.flux2_backend_gateway import Flux2BackendGateway
from studio.l3_interface_adapters.gateways.image.mlx.flux_2_klein.klein_models import KleinModels
from studio.l3_interface_adapters.gateways.image.mlx.flux_2_klein.storage_assets import storage_assets
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import reject_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.offering import badge


def flux2_backend(config: ModelConfigurationGateway, **_) -> Flux2BackendGateway:
    quantize = config.backend("flux_2_klein").get("quantize")
    reject_lora_tables(config.backend("flux_2_klein"), "flux_2_klein")
    return Flux2BackendGateway(
        KleinModels(config.required("flux_2_klein", "model_dir"), quantize), badge=badge(quantize)
    )


PROVIDER = ModelProvider(
    "flux_2_klein",
    "image",
    flux2_backend,
    # loras is read only to refuse it, with a message that says this model takes none.
    settings=(("flux_2_klein", frozenset({"model_dir", "quantize", "loras"})),),
    storage_assets=storage_assets,
    storage_name="FLUX.2",
)
