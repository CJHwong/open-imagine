"""Composition factory for voice/cuda/auk_flash."""

from functools import partial

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.cuda_device import integrated_memory
from studio.l3_interface_adapters.gateways.voice.auk_runtime.construction import cuda_child, cuda_environments
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.auk_flash_cuda_backend_gateway import (
    AukFlashCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.storage_assets import storage_assets


def voice_auk_flash_cuda_backend(config: ModelConfigurationGateway, **_):
    return AukFlashCudaBackendGateway(cuda_child("flash"))


def memory_estimator(config):
    return partial(estimate_peak_gib, integrated=integrated_memory())


def footprint() -> float:
    """The machine memory the loaded child holds, from the device's weight strategy.

    On shared memory the weights autocast casts are held at bf16 from the load, and the
    child idles at 15.8 to 16.15 GiB through the studio with cuBLAS 12.9 (2026-12-06). A card
    with its own memory keeps the f32 weights; its 30.3 GiB idle is the f32 figure measured
    on Spark, not a discrete card.
    """
    return 16.2 if integrated_memory() else 30.3


def credit() -> float:
    """A floor under every measured studio idle; a discrete card has none.

    With the cache emptied after each answer the child idled at 14.74 to 15.83 GiB through the
    studio on 2026-12-07, after every case up to a 120 s reference.
    """
    return 14.7 if integrated_memory() else 0.0


PROVIDER = ModelProvider(
    "auk_flash",
    "voice",
    voice_auk_flash_cuda_backend,
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="AuK Flash",
    resident_gib=footprint,
    resident_credit_gib=credit,
    environments=cuda_environments,
)
