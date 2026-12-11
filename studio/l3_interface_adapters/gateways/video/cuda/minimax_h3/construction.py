"""Composition factory for video/cuda/minimax_h3."""

import os
import shutil
from dataclasses import replace
from functools import partial
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import (
    VIDEO_OPTION_FIELDS,
    LoraTablePolicy,
)
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    FLASH_CAPABILITIES,
    REFERENCE_EDGE,
    TRANSFORMER_RUNS,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.flash_memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import (
    MINIMAX_H3_CUDA_REMAKE_RESIDENT_GIB,
    estimator_with_remake,
    remake_ceiling,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
    MinimaxH3CudaBackendGateway,
    flash_schedule,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.storage_assets import (
    DEFAULT_MODEL,
    flash_storage_assets,
    storage_assets,
)


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("MiniMax H3 on CUDA needs uv on PATH.")
    return found


def child_command(config: ModelConfigurationGateway) -> list[str]:
    settings = config.backend("minimax_h3")
    script = Path(__file__).with_name("minimax_h3_cuda_child.py")
    command = [uv_launcher(), "run", "--python", "3.12", "--script", str(script)]
    command += ["--model", str(settings.get("model", DEFAULT_MODEL))]
    if settings.get("revision"):
        command += ["--revision", str(settings["revision"])]
    return command


def reference_edge(config: ModelConfigurationGateway) -> int:
    """The short edge a reference clip is conditioned at. The default is the measured one."""
    edge = int(config.backend("minimax_h3").get("reference_edge", REFERENCE_EDGE))
    if edge < 256 or edge % 32:
        raise ModelConfigurationError("[minimax_h3] reference_edge is a multiple of 32, at least 256.")
    return edge


LORA_POLICY = LoraTablePolicy(mode_scoped=True, supported_options=VIDEO_OPTION_FIELDS)
"""The [[minimax_h3.loras]] tables, read as the Mac reads them, `modes` and `credit` included."""


def lora_tables(config: ModelConfigurationGateway) -> LoraFiles:
    """The [[minimax_h3.loras]] tables, each transformer one H3 on CUDA knows. Base and Flash read
    the same list, so a transformer that only Base runs still starts Flash; Flash does not offer
    the LoRA, and refuses it when a job names it."""
    loras = parse_lora_tables(config.backend("minimax_h3"), "minimax_h3", policy=LORA_POLICY)
    for lora_id, transformer in loras.transformers().items():
        if transformer not in TRANSFORMER_RUNS:
            known = ", ".join(sorted(TRANSFORMER_RUNS))
            raise ModelConfigurationError(
                f"[[minimax_h3.loras]] {lora_id} names transformer {transformer}. H3 on CUDA knows {known}."
            )
    return loras


def offer(loras: LoraFiles, capabilities: VideoCapabilities) -> VideoCapabilities:
    """The model with its LoRA tables, each one that declares a transformer at its run's forwards,
    with its keyframes named as pictures, as remake_payload sends them, and with no listed media:
    remake_payload refuses a picture, a clip or a sound, whatever the table says."""
    offered = loras.offer_video(capabilities)
    transformers = loras.transformers()
    priced = tuple(
        replace(
            lora,
            forwards=TRANSFORMER_RUNS[transformers[lora.id]]["forwards"],
            keyframes_as_pictures=True,
            pictures=False,
        )
        if lora.id in transformers
        else lora
        for lora in offered.loras
    )
    return replace(offered, loras=priced)


def base_only_left_out(capabilities: VideoCapabilities, loras: LoraFiles) -> VideoCapabilities:
    """Flash without the tables that declare a transformer. Only Base runs one, so a Flash run
    refuses the pick, and its record must not offer it."""
    transformers = loras.transformers()
    return replace(capabilities, loras=tuple(lora for lora in capabilities.loras if lora.id not in transformers))


def on_edge(capabilities: VideoCapabilities, edge: int) -> VideoCapabilities:
    """The model whose plan prices an edit's source, and counts a reference clip's rows, on the
    edge its run sends them on."""
    assert capabilities.estimate is not None  # both CUDA models carry a measured estimate
    modes = tuple(
        replace(mode, max_reference_rows=replace(mode.max_reference_rows, clip_edge=edge))
        if mode.max_reference_rows is not None
        else mode
        for mode in capabilities.modes
    )
    return replace(capabilities, modes=modes, estimate=replace(capabilities.estimate, source_edge=edge))


def minimax_h3_cuda_backend(config: ModelConfigurationGateway, **_):
    loras = lora_tables(config)
    edge = reference_edge(config)
    return MinimaxH3CudaBackendGateway(
        StdioChild(child_command(config)),
        offer(loras, on_edge(CAPABILITIES, edge)),
        reference_edge=edge,
        probe=probe_child(config),
        loras=loras,
        transformers=loras.transformers(),
    )


def minimax_h3_flash_cuda_backend(config: ModelConfigurationGateway, **_):
    """Flash runs on the child of base H3 and reads the encoder and the VAEs of the model that the
    [minimax_h3] section names, and its LoRA tables. Only its two transformers and its schedule
    differ."""
    command = [*child_command(config), "--flash"]
    loras = lora_tables(config)
    edge = reference_edge(config)
    return MinimaxH3CudaBackendGateway(
        StdioChild(command),
        base_only_left_out(offer(loras, on_edge(FLASH_CAPABILITIES, edge)), loras),
        flash_schedule,
        edge,
        probe_child(config),
        loras,
        loras.transformers(),
    )


def probe_child(config: ModelConfigurationGateway) -> StdioChild:
    """The child that counts a reference clip's frames before the model loads: it loads no weights."""
    return StdioChild([*child_command(config), "--probe"])


def base_memory_estimator(config):
    """The base figure holds for the measured model only, as the footprint beside it does. A clip
    reference's rows follow the configured edge, and an edit on a bf16 FL2VA table takes the
    Remake figure."""
    if not _shared_model_is_measured(config):
        return _unmeasured
    return estimator_with_remake(remake_ids(config), reference_edge(config))


def base_memory_ceiling(config):
    """The Remake figure, on the measured model only. Every other run has no ceiling."""
    if not _shared_model_is_measured(config):
        return _unmeasured
    return remake_ceiling(remake_ids(config))


def remake_ids(config: ModelConfigurationGateway) -> frozenset[str]:
    """The LoRA tables whose run lands FL2VA in bf16."""
    return frozenset(
        lora_id
        for lora_id, transformer in lora_tables(config).transformers().items()
        if TRANSFORMER_RUNS[transformer].get("weights") == "bf16"
    )


def _unmeasured(payload) -> None:
    return None


def _shared_model_is_measured(config: ModelConfigurationGateway) -> bool:
    """Both entries read the encoder and the VAEs of the [minimax_h3] model at the revision
    the child pins. Another model or an explicit revision has no measurement."""
    settings = config.backend("minimax_h3")
    return str(settings.get("model", DEFAULT_MODEL)) == DEFAULT_MODEL and not settings.get("revision")


def footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    # A studio idle with both transformers loaded had 62.3 GiB less free memory than before its
    # first clip, on the DGX Spark on 2026-11-28. The weights alone are 56.3 GiB. A Remake table
    # lets the child idle on FL2VA in bf16 instead, which holds more; the credit keeps 62.3.
    if not _shared_model_is_measured(config):
        return None
    return MINIMAX_H3_CUDA_REMAKE_RESIDENT_GIB if remake_ids(config) else 62.3


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    return 62.3 if _shared_model_is_measured(config) else None


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("minimax_h3_cuda_child.py"), "3.12"),)


H3_KEYS = frozenset({"model", "revision", "reference_edge"}) | LORA_KEYS
"""H3 and H3 Flash both read [minimax_h3] on CUDA."""

PROVIDER = ModelProvider(
    "minimax_h3",
    "video",
    minimax_h3_cuda_backend,
    settings=(("minimax_h3", H3_KEYS),),
    estimator=base_memory_estimator,
    ceiling=base_memory_ceiling,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="MiniMax H3",
    resident_gib=62.3,
    resident_credit_gib=62.3,
    resident_gib_for_config=footprint_for_config,
    resident_credit_gib_for_config=credit_for_config,
    environments=environments,
)

# A studio idle with Flash loaded had 43.8 GiB less available memory than before its first clip,
# on the DGX Spark on 2026-11-28. It drops 18 GiB against base H3: the transformers are half the size.
FLASH_RESIDENT_GIB = 43.8


def flash_memory_estimator(config):
    if not _shared_model_is_measured(config):
        return _unmeasured
    return partial(estimate_peak_gib, reference_edge=reference_edge(config))


def flash_footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    return FLASH_RESIDENT_GIB if _shared_model_is_measured(config) else None


def flash_credit_for_config(config: ModelConfigurationGateway) -> float | None:
    return FLASH_RESIDENT_GIB if _shared_model_is_measured(config) else None


FLASH_PROVIDER = ModelProvider(
    "minimax_h3_flash",
    "video",
    minimax_h3_flash_cuda_backend,
    settings=(("minimax_h3", H3_KEYS),),
    estimator=flash_memory_estimator,
    engine="cuda",
    storage_assets=flash_storage_assets,
    storage_name="HyperFlow H3 Flash",
    resident_gib=FLASH_RESIDENT_GIB,
    resident_credit_gib=FLASH_RESIDENT_GIB,
    resident_gib_for_config=flash_footprint_for_config,
    resident_credit_gib_for_config=flash_credit_for_config,
    environments=environments,
)
