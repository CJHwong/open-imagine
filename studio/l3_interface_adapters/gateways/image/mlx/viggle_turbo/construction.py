"""Composition factory for image/viggle_turbo."""

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.mlx.viggle_turbo.storage_assets import storage_assets
from studio.l3_interface_adapters.gateways.image.mlx.viggle_turbo.viggle_turbo_backend_gateway import (
    ViggleTurboBackendGateway,
)
from studio.l3_interface_adapters.gateways.image.qwen_runtime.edit import Qwen21Edit
from studio.l3_interface_adapters.gateways.image.qwen_runtime.generator import Qwen21Generator
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
    SECTION_KEYS as REWRITER_KEYS,
)
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
    build_rewriter,
    rewriter_cache,
)
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import LoraTablePolicy
from studio.l3_interface_adapters.gateways.model_configuration.offering import badge, offering

LORA_POLICY = LoraTablePolicy(mode_scoped=True)


def viggle_turbo_backend(config: ModelConfigurationGateway, **_) -> ViggleTurboBackendGateway:
    """The two models qwen21 drives, built with Viggle's adapter and its schedule.

    The generator is told to sample the turbo schedule, which its command accepts.
    The edit half receives the same schedule through its engine argument.

    The adapter's file is checked when this backend loads, not here. A backend is
    built whether or not it is used, and the stub builds every one of them, so a
    check here would stop page work on a machine that never asked for the model.
    """
    settings = config.backend("viggle_turbo")
    lora_path = config.required("viggle_turbo", "lora_path")
    quantize = settings.get("quantize")
    loras = parse_lora_tables(config.backend("viggle_turbo"), "viggle_turbo", policy=LORA_POLICY)
    return offering(
        ViggleTurboBackendGateway(
            Qwen21Generator(quantize, lora_path=lora_path, scheduler="viggle_turbo", lora_files=loras),
            Qwen21Edit(quantize, lora_path=lora_path, lora_files=loras, scheduler="viggle_turbo"),
            badge=badge(quantize),
            lora_path=lora_path,
            loras=loras,
        ),
        "viggle_turbo",
    )


PROVIDER = ModelProvider(
    "viggle_turbo",
    "image",
    viggle_turbo_backend,
    settings=(("viggle_turbo", frozenset({"lora_path", "quantize"}) | LORA_KEYS | REWRITER_KEYS),),
    rewriter=build_rewriter,
    rewriter_cache=rewriter_cache,
    storage_assets=storage_assets,
    storage_name="Viggle Turbo",
)
