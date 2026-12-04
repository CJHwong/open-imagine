"""Composition factory for voice/cuda/auk_flash."""

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.voice.auk_runtime.construction import cuda_child, cuda_environments
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.auk_flash_cuda_backend_gateway import (
    AukFlashCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.storage_assets import storage_assets


def voice_auk_flash_cuda_backend(config: ModelConfigurationGateway, **_):
    return AukFlashCudaBackendGateway(cuda_child("flash"))


def memory_estimator(config):
    return estimate_peak_gib


PROVIDER = ModelProvider(
    "auk_flash",
    "voice",
    voice_auk_flash_cuda_backend,
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="AuK Flash",
    # 16.1 GiB of machine memory while loaded and idle, measured on the DGX Spark,
    # 2026-12-05 with the weights at bf16. Before the cast it was 30.3 GiB.
    resident_gib=16.1,
    environments=cuda_environments,
)
