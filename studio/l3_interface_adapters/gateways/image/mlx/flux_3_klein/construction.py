"""Composition factory for image/mlx/flux_3_klein."""

from pathlib import Path

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.boundaries.process_gateway import ProcessGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.flux3_backend_gateway import Flux3BackendGateway
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.storage_assets import storage_assets
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import LoraTablePolicy
from studio.l3_interface_adapters.gateways.model_configuration.offering import badge, offering
from studio.l3_interface_adapters.gateways.preparation import engine_environment

LORA_POLICY = LoraTablePolicy(mode_scoped=True)


def flux3_backend(config: ModelConfigurationGateway, *, execute_process: ProcessGateway, **_) -> Flux3BackendGateway:
    quantize = config.backend("flux_3_klein").get("quantize", 8)
    return offering(
        Flux3BackendGateway(
            config.required("flux_3_klein", "model_dir"),
            quantize,
            badge=badge(quantize),
            execute_process=execute_process,
            loras=parse_lora_tables(config.backend("flux_3_klein"), "flux_3_klein", policy=LORA_POLICY),
        ),
        "flux_3_klein",
    )


CHILD = Path(__file__).with_name("flux3_child.py")


def memory_estimator(config: ModelConfigurationGateway):
    """The figures were measured on eight-bit weights. Another quantize has none."""
    measured = config.backend("flux_3_klein").get("quantize", 8) == 8
    return estimate_peak_gib if measured else lambda payload: None


PROVIDER = ModelProvider(
    "flux_3_klein",
    "image",
    flux3_backend,
    settings=(("flux_3_klein", frozenset({"model_dir", "quantize"}) | LORA_KEYS),),
    estimator=memory_estimator,
    storage_assets=storage_assets,
    storage_name="FLUX3",
    environments=lambda config: (engine_environment(CHILD),),
)
