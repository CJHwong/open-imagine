"""The single explicit list of supported built-in integrations."""

import sys
from functools import partial

from studio.l3_interface_adapters.gateways.cuda_device import integrated_memory
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.construction import (
    PROVIDER as minimax_h3_image_cuda_provider,
)
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.construction import (
    PROVIDER as qwen21_turbo_cuda_provider,
)
from studio.l3_interface_adapters.gateways.image.mlx.flux_2_klein.construction import PROVIDER as flux2_provider
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.construction import PROVIDER as flux3_provider
from studio.l3_interface_adapters.gateways.image.mlx.krea_2.construction import PROVIDER as krea2_provider
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.construction import (
    PROVIDER as minimax_h3_image_provider,
)
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1.construction import PROVIDER as qwen21_provider
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1_turbo.construction import (
    PROVIDER as qwen21_turbo_provider,
)
from studio.l3_interface_adapters.gateways.image.mlx.viggle_turbo.construction import PROVIDER as viggle_turbo_provider
from studio.l3_interface_adapters.gateways.language.cuda.gemma_3_12b import (
    PROVIDER as gemma3_cuda_language_provider,
)
from studio.l3_interface_adapters.gateways.language.cuda.gemma_4_e4b import (
    PROVIDER as gemma4_e4b_cuda_language_provider,
)
from studio.l3_interface_adapters.gateways.language.cuda.qwen3_4b_instruct import (
    PROVIDER as qwen3_cuda_language_provider,
)
from studio.l3_interface_adapters.gateways.language.mlx.gemma_3_12b.construction import (
    PROVIDER as gemma3_language_provider,
)
from studio.l3_interface_adapters.gateways.language.mlx.gemma_4_26b_a4b.construction import (
    PROVIDER as gemma4_26b_a4b_language_provider,
)
from studio.l3_interface_adapters.gateways.language.mlx.gemma_4_e4b.construction import (
    PROVIDER as gemma4_e4b_language_provider,
)
from studio.l3_interface_adapters.gateways.language.mlx.qwen3_4b_instruct.construction import (
    PROVIDER as qwen3_language_provider,
)
from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import CatalogMemoryEstimateGateway
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.construction import (
    PROVIDER as ace_music_cuda_provider,
)
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.construction import PROVIDER as yue2_cuda_provider
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.construction import (
    PROVIDER as ace_music_provider,
)
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.construction import PROVIDER as yue2_provider
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.construction import PROVIDER as ltx25_cuda_provider
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import (
    FLASH_PROVIDER as minimax_h3_flash_cuda_provider,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import (
    PROVIDER as minimax_h3_cuda_provider,
)
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_3.construction import PROVIDER as ltx23_provider
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.construction import PROVIDER as ltx25_provider
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import (
    FLASH_PROVIDER as minimax_h3_flash_provider,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import PROVIDER as minimax_h3_provider
from studio.l3_interface_adapters.gateways.voice.cuda.auk_base.construction import PROVIDER as auk_cuda_provider
from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.construction import (
    PROVIDER as auk_flash_cuda_provider,
)
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.construction import PROVIDER as drama3_cuda_provider
from studio.l3_interface_adapters.gateways.voice.mlx.auk_base.construction import PROVIDER as auk_provider
from studio.l3_interface_adapters.gateways.voice.mlx.auk_flash.construction import PROVIDER as auk_flash_provider
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.construction import PROVIDER as drama3_provider

# The order of each model menu under --all-backends: each family together, its full model first.
# The shipped studio.toml files list their models in the same order.
BUILTIN_PROVIDERS = (
    qwen21_provider,
    qwen21_turbo_cuda_provider,
    qwen21_turbo_provider,
    viggle_turbo_provider,
    flux2_provider,
    flux3_provider,
    krea2_provider,
    minimax_h3_image_provider,
    minimax_h3_image_cuda_provider,
    ltx25_provider,
    ltx25_cuda_provider,
    ltx23_provider,
    minimax_h3_provider,
    minimax_h3_flash_provider,
    minimax_h3_cuda_provider,
    minimax_h3_flash_cuda_provider,
    auk_provider,
    auk_cuda_provider,
    auk_flash_provider,
    auk_flash_cuda_provider,
    drama3_provider,
    drama3_cuda_provider,
    yue2_provider,
    yue2_cuda_provider,
    ace_music_provider,
    ace_music_cuda_provider,
    qwen3_language_provider,
    gemma3_language_provider,
    qwen3_cuda_language_provider,
    gemma3_cuda_language_provider,
    gemma4_e4b_cuda_language_provider,
    gemma4_e4b_language_provider,
    gemma4_26b_a4b_language_provider,
)


def builtin_section_keys() -> dict[str, frozenset[str]]:
    """Each studio.toml table a built-in model reads, with the keys read there. The union
    runs over both engines, because one file is copied between the Mac and the NVIDIA
    machine: a table holds the keys of the MLX and the CUDA build at once."""
    known: dict[str, frozenset[str]] = {}
    for provider in BUILTIN_PROVIDERS:
        known.setdefault(provider.backend_id, frozenset())
        for table, keys in provider.settings:
            known[table] = known.get(table, frozenset()) | keys
    return known


def host_providers():
    """The built-in providers this host can run. The full list carries both platforms, so an
    id can name the same model on MLX and CUDA; a host runs one of them."""
    on_linux = sys.platform == "linux"
    return tuple(provider for provider in BUILTIN_PROVIDERS if (provider.engine == "cuda") is on_linux)


def backend_factories(kind, execute_process):
    return {
        provider.backend_id: partial(provider.create, execute_process=execute_process)
        for provider in host_providers()
        if provider.kind == kind
    }


SPARK_TOTAL_MEMORY_GIB = 127_598_480 * 1024 / 1024**3
"""The DGX Spark's MemTotal, the host its CUDA estimates were measured on. A Linux host with
another total, or a GPU with its own memory, keeps no calibrated estimate."""
UNIFIED_MEMORY = "a CUDA device that shares the host's memory"


def _estimator_map(config):
    return {
        (provider.kind, provider.backend_id): provider.estimator(config)
        for provider in host_providers()
        if provider.estimator is not None
    }


def _ceiling_map(config):
    return {
        (provider.kind, provider.backend_id): provider.ceiling(config)
        for provider in host_providers()
        if provider.ceiling is not None
    }


def build_memory_estimates(config):
    if sys.platform == "linux":
        return CatalogMemoryEstimateGateway(
            _estimator_map(config),
            ceilings=_ceiling_map(config),
            platform="linux",
            total_memory_gib=SPARK_TOTAL_MEMORY_GIB,
            tolerance_gib=0.5,
            # The figures count the GPU's work in the host's memory, as the GB10 holds it.
            machine=UNIFIED_MEMORY,
            machine_name=lambda: UNIFIED_MEMORY if integrated_memory() else "",
        )
    return CatalogMemoryEstimateGateway(_estimator_map(config), ceilings=_ceiling_map(config), machine="Apple M5 Pro")


def provider_for(kind, name):
    return next(
        (provider for provider in host_providers() if provider.kind == kind and provider.backend_id == name), None
    )
