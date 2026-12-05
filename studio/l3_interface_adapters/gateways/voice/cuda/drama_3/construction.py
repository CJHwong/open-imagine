"""Composition factory for voice/cuda/drama_3."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.drama3_cuda_backend_gateway import (
    Drama3CudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.storage_assets import storage_assets

DEFAULT_CHECKPOINT = "fishaudio/drama-3"
# 45.2 GiB of machine memory while loaded and idle, measured on the DGX Spark, 2026-11-28.
# The FP8 weights are about 40 GiB of that.
RESIDENT_GIB = 45.2


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("Drama-3 on CUDA needs uv on PATH.")
    return found


def voice_drama_cuda_backend(config: ModelConfigurationGateway, **_):
    settings = config.backend("drama_3")
    checkpoint = str(settings.get("checkpoint", DEFAULT_CHECKPOINT))
    script = Path(__file__).with_name("drama3_cuda_child.py")
    command = [uv_launcher(), "run", "--python", "3.12", "--script", str(script), "--checkpoint", checkpoint]
    return Drama3CudaBackendGateway(StdioChild(command))


def memory_estimator(config):
    """The measured peaks are for the released checkpoint. Another one has no calibration,
    so it answers None rather than inheriting this one's figures."""
    if not _checkpoint_is_measured(config):
        return lambda payload: None
    return estimate_peak_gib


def _checkpoint_is_measured(config: ModelConfigurationGateway) -> bool:
    """The figures below are for the released checkpoint. Another one has no measurement,
    and its idle size is not known."""
    return str(config.backend("drama_3").get("checkpoint", DEFAULT_CHECKPOINT)) == DEFAULT_CHECKPOINT


def footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    return RESIDENT_GIB if _checkpoint_is_measured(config) else None


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    return RESIDENT_GIB if _checkpoint_is_measured(config) else None


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("drama3_cuda_child.py"), "3.12"),)


PROVIDER = ModelProvider(
    "drama_3",
    "voice",
    voice_drama_cuda_backend,
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="Drama-3",
    resident_gib=RESIDENT_GIB,
    resident_credit_gib=RESIDENT_GIB,
    resident_gib_for_config=footprint_for_config,
    resident_credit_gib_for_config=credit_for_config,
    environments=environments,
)
