"""Composition factory for voice/auk_flash_cuda."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.auk_flash_cuda_backend_gateway import (
    AukFlashCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.storage_assets import storage_assets


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("AuK Flash on CUDA needs uv on PATH.")
    return found


def voice_auk_flash_cuda_backend(config: ModelConfigurationGateway, **_):
    script = Path(__file__).with_name("auk_flash_cuda_child.py")
    return AukFlashCudaBackendGateway(StdioChild([uv_launcher(), "run", "--script", str(script)]))


def memory_estimator(config):
    return estimate_peak_gib


PROVIDER = ModelProvider(
    "auk_flash_cuda",
    "voice",
    voice_auk_flash_cuda_backend,
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="AuK Flash",
    # 30.3 GiB of machine memory while loaded and idle, measured on the DGX Spark,
    # 2026-11-28. The device allocation is about 21.5 GiB of that.
    resident_gib=30.3,
)
