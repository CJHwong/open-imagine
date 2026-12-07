"""Composition factory for video/mlx/ltx_2_5."""

import os

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.lora import parse_loras
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import LoraTablePolicy
from studio.l3_interface_adapters.gateways.preparation import is_hub_repository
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
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.memory_estimate import ceiling_peak_gib, estimate_peak_gib
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK, storage_assets

LORA_POLICY = LoraTablePolicy(mode_scoped=False)
LORA_MEASURED_BYTES = 1_711_643_914
"""The LoRA the figures were measured with, ltx-2.5-22b-ic-lora-restore-1.0.safetensors. A
larger file or a second LoRA was not measured, so it has no figure."""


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


def _pinned_pack(config: ModelConfigurationGateway) -> bool:
    """Whether `model_ltx25` names the pack the figures were measured on: a folder whose files
    the hub recorded at the pinned revision. A hub id has no figure, because the prepare fetches
    it at the repository's latest commit, not the measured one. A finetune, another pack or a
    copy without the records has no figure either, rather than this pack's."""
    model = str(config.backend("mlx_video").get("model_ltx25", ""))
    return bool(model) and not is_hub_repository(model) and PACK.recorded(os.path.expanduser(model))


def _active_loras(config: ModelConfigurationGateway, raw: object) -> int | None:
    """How many LoRAs the run loads, as the engine counts them: a pick at strength 0 loads
    nothing. None when that is more than one, or one larger than the file measured."""
    files = parse_lora_tables(config.backend("ltx_2_5"), "ltx_2_5", policy=LORA_POLICY)
    try:
        picks = parse_loras(raw, files.offered(), files.max_loras)
    except InvalidJob:
        return None  # the request itself is refused before it runs
    if len(picks) > 1:
        return None
    paths = {item.lora.id: item.path for item in files.files}
    try:
        measured = all(os.path.getsize(paths[pick.id]) <= LORA_MEASURED_BYTES for pick in picks)
    except OSError:
        return None  # a missing file fails the run, not the estimate
    return len(picks) if measured else None


def memory_estimator(config):
    def estimate(payload):
        if not _pinned_pack(config):
            return None
        active = _active_loras(config, payload.get("loras"))
        if active is None:
            return None
        return estimate_peak_gib(payload if active else {**payload, "loras": []})

    return estimate


def memory_ceiling(config):
    return lambda payload: ceiling_peak_gib(payload) if _pinned_pack(config) else None


PROVIDER = ModelProvider(
    "ltx_2_5",
    "video",
    ltx25_mlx_backend,
    settings=(("ltx_2_5", LORA_KEYS), ("mlx_video", MLX_VIDEO_KEYS)),
    estimator=memory_estimator,
    ceiling=memory_ceiling,
    rewriter=build_rewriter,
    environments=environments,
    storage_assets=storage_assets,
    storage_name="LTX-2.5",
)
