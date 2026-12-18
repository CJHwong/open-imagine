"""Composition factory for music/cuda/ace_music_v1_flash."""

import os
import shutil
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.ace_music_cuda_backend_gateway import (
    AceMusicCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.memory_estimate import (
    ACE_MUSIC_CUDA_RESIDENT_GIB,
    estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.storage_assets import (
    DEFAULT_BITS,
    DEFAULT_GPU_MEMORY_UTILIZATION,
    DEFAULT_LM_BACKEND,
    DEFAULT_MODEL_DIR,
    configured_bits,
    configured_gpu_memory_utilization,
    configured_lm_backend,
    configured_sheetsage2_dir,
    sheetsage2_ready,
    storage_assets,
)
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("ACE Music needs uv on PATH. Follow the Music setup in docs/how-to/music.md.")
    return found


def ace_music_cuda_backend(config: ModelConfigurationGateway, **_):
    lm_backend = configured_lm_backend(config)
    bits = configured_bits(config, lm_backend)
    gpu_share = configured_gpu_memory_utilization(config)
    settings = config.backend("ace_music_v1_flash")
    model_dir = str(Path(str(settings.get("model_dir", DEFAULT_MODEL_DIR))).expanduser())
    sheetsage2_dir = configured_sheetsage2_dir(config)
    sheetsage2 = sheetsage2_ready(sheetsage2_dir)
    script = Path(__file__).with_name("ace_music_cuda_child.py")
    command = [
        uv_launcher(),
        "run",
        "--python",
        "3.12",
        "--script",
        str(script),
        "--models",
        model_dir,
        "--bits",
        str(bits),
        "--backend",
        "pytorch",
        "--lm-backend",
        lm_backend,
        "--gpu-memory-utilization",
        f"{gpu_share:g}",
        "--sheetsage2-dir",
        sheetsage2_dir,
    ]
    return AceMusicCudaBackendGateway(
        StdioChild(command),
        model_dir=model_dir,
        bits=bits,
        lm_backend=lm_backend,
        sheetsage2=sheetsage2,
        fetch=(*command, "--download"),
    )


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("ace_music_cuda_child.py"), "3.12"),)


# Measured on the DGX Spark GB10 on 2026-12-18: after the first generate the process tree
# idled at 21.92 GiB RSS and peaked at 22.08 GiB after a cached cover. 23.0 GiB is the
# residence budget; the runtime may hold no model after a release or plan switch, so no
# resident credit is granted.
def memory_estimator(config):
    settings = config.backend("ace_music_v1_flash")
    bits = settings.get("bits", DEFAULT_BITS)
    lm_backend = settings.get("lm_backend", DEFAULT_LM_BACKEND)
    share = settings.get("gpu_memory_utilization", DEFAULT_GPU_MEMORY_UTILIZATION)
    if bits != 8 or lm_backend != DEFAULT_LM_BACKEND or share != DEFAULT_GPU_MEMORY_UTILIZATION:
        return lambda payload: None
    return estimate_peak_gib


PROVIDER = ModelProvider(
    "ace_music_v1_flash",
    "music",
    ace_music_cuda_backend,
    settings=(
        (
            "ace_music_v1_flash",
            frozenset({"model_dir", "bits", "lm_backend", "gpu_memory_utilization", "sheetsage2_dir"}),
        ),
    ),
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets,
    storage_name="ACE Music v1 Flash",
    resident_gib=ACE_MUSIC_CUDA_RESIDENT_GIB,
    resident_credit_gib=0.0,
    environments=environments,
)
