"""Composition factory for image/cuda/qwen_image_2_1_turbo: the Turbo checkpoint on an NVIDIA GPU."""

import os
import shutil
from functools import partial
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.qwen21_cuda_backend_gateway import (
    Qwen21CudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.rewriter import (
    build_rewriter,
    rewriter_cache,
)
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.storage_assets import storage_assets_for
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

DEFAULT_MODEL = "Qwen/Qwen-Image-2.1-Turbo"
QUANTIZERS = {"nvfp4", "bf16"}

# A studio idle with the model loaded had 34.0 GiB less free memory than before its first
# request, on the DGX Spark on 2026-11-28. The model runs at bf16.
RESIDENT_GIB = 34.0
# A Rewrite press with either card, in fp8, lowered free memory by 21.9 GiB at most, its load
# included, on the DGX Spark on 2026-12-04. The Edit card later idled at 22.4 GiB, so the
# budget is 22.5. The idle after a Generate rewrite was 21.1; that is the guaranteed credit.
REWRITER_RESIDENT_GIB = 22.5
REWRITER_CREDIT_GIB = 21.1


def rewriter_command(models: dict, quantize: str = "bf16") -> list[str]:
    """The command that runs the prompt cards on this engine, one child for both modes."""
    script = Path(__file__).parent.parent.parent / "qwen_cuda_runtime" / "qwen21_rewriter_cuda_child.py"
    return [
        uv_launcher(),
        "run",
        "--python",
        "3.12",
        "--script",
        str(script),
        "--generate-model",
        models["generate"],
        "--edit-model",
        models["edit"],
        "--quantize",
        quantize,
    ]


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("Qwen-Image-2.1-Turbo on CUDA needs uv on PATH.")
    return found


def qwen21_cuda_backend(config: ModelConfigurationGateway, **_):
    settings = config.backend("qwen_image_2_1_turbo")
    model = str(settings.get("model", DEFAULT_MODEL))
    quantize = str(settings.get("quantize", "bf16"))
    if quantize not in QUANTIZERS:
        raise ModelConfigurationError(
            f"[qwen_image_2_1_turbo].quantize is {quantize!r}; it must be one of {', '.join(sorted(QUANTIZERS))}."
        )
    script = Path(__file__).parent.parent.parent / "qwen_cuda_runtime" / "qwen21_cuda_child.py"
    command = [
        uv_launcher(),
        "run",
        "--python",
        "3.12",
        "--script",
        str(script),
        "--model",
        model,
        "--quantize",
        quantize,
    ]
    return Qwen21CudaBackendGateway(StdioChild(command), badge=quantize)


def memory_estimator(config):
    return partial(estimate_peak_gib, quantize=config.backend("qwen_image_2_1_turbo").get("quantize", "bf16"))


def footprint_for_config(config: ModelConfigurationGateway) -> float:
    """The bf16 idle is the larger build, so it is an upper bound for the nvfp4 pack too."""
    return RESIDENT_GIB


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    """Only the measured bf16 build has a credit. An nvfp4 override has no measurement."""
    quantize = str(config.backend("qwen_image_2_1_turbo").get("quantize", "bf16"))
    return RESIDENT_GIB if quantize == "bf16" else None


def environments(config: ModelConfigurationGateway):
    runtime = Path(__file__).parent.parent.parent / "qwen_cuda_runtime"
    return (
        engine_environment(runtime / "qwen21_cuda_child.py", "3.12"),
        engine_environment(runtime / "qwen21_rewriter_cuda_child.py", "3.12", "Rewriter engine"),
    )


PROVIDER = ModelProvider(
    "qwen_image_2_1_turbo",
    "image",
    qwen21_cuda_backend,
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets_for("qwen_image_2_1_turbo"),
    storage_name="Qwen-Image-2.1-Turbo",
    rewriter=build_rewriter,
    rewriter_cache=rewriter_cache,
    resident_gib=RESIDENT_GIB,
    resident_credit_gib=RESIDENT_GIB,
    resident_gib_for_config=footprint_for_config,
    resident_credit_gib_for_config=credit_for_config,
    rewriter_resident_gib=REWRITER_RESIDENT_GIB,
    rewriter_credit_gib=REWRITER_CREDIT_GIB,
    environments=environments,
)
