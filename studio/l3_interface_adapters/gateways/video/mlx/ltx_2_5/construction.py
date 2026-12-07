"""Composition factory for video/mlx/ltx_2_5."""

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import LoraTablePolicy
from studio.l3_interface_adapters.gateways.video.ltx_runtime.construction import (
    MLX_VIDEO_KEYS,
    _mlx_video_runner,
    validate_lora_section,
)
from studio.l3_interface_adapters.gateways.video.ltx_runtime.rewriter_configuration import (
    build_rewriter,
    enhancer,
    environments,
)
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.ltx25_backend_gateway import Ltx25BackendGateway
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK, storage_assets

LORA_POLICY = LoraTablePolicy(mode_scoped=False)


def ltx25_mlx_backend(
    config: ModelConfigurationGateway, enhanced_prompt=None, *, execute_process, services=None, **_
) -> Ltx25BackendGateway:
    # The engine's settings are shared under [mlx_video]; each model's LoRAs are its own.
    validate_lora_section(config, "ltx_2_5")
    loras = parse_lora_tables(config.backend("ltx_2_5"), "ltx_2_5", policy=LORA_POLICY)
    model = str(config.backend("mlx_video").get("model_ltx25", ""))
    if services is not None and enhanced_prompt is None:
        enhanced_prompt = enhancer(services).is_enhanced
    runner = _mlx_video_runner(
        config,
        model,
        "model_ltx25",
        execute_process=execute_process,
        keyframe_two_stage=False,
        enhanced_prompt=enhanced_prompt,
        loras=loras,
        pack=PACK,
    )
    return Ltx25BackendGateway(runner, loras)


def memory_estimator(config):
    return estimate_peak_gib


PROVIDER = ModelProvider(
    "ltx_2_5",
    "video",
    ltx25_mlx_backend,
    settings=(("ltx_2_5", LORA_KEYS), ("mlx_video", MLX_VIDEO_KEYS)),
    estimator=memory_estimator,
    rewriter=build_rewriter,
    environments=environments,
    storage_assets=storage_assets,
    storage_name="LTX-2.5",
)
