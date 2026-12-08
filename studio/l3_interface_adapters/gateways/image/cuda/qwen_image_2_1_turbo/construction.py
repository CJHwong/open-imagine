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
    rewrite_models,
    rewriter_cache,
)
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.storage_assets import (
    DEFAULT_MODEL,
    DEFAULT_REVISION,
    configured_revision,
    storage_assets_for,
)
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
    SECTION_KEYS as REWRITER_KEYS,
)
from studio.l3_interface_adapters.gateways.image.shared.rewrite_precision import rewrite_precision
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

QUANTIZERS = {"nvfp4", "bf16"}

# The cards the rewriter's 22.3 GiB budget and 14.1 GiB credit were measured with. A section
# can name other cards, and a converted local card replaces the repo id; neither has a
# measurement, so neither gets a slot figure.
MEASURED_REWRITE_MODELS = {
    "generate": "Qwen/Qwen-Image-2.1-PE-T2I",
    "edit": "Qwen/Qwen-Image-2.1-PE-I2I",
}

# A studio idle with the model loaded had 34.0 GiB less free memory than before its first
# request, on the DGX Spark on 2026-11-28. The model runs at bf16.
RESIDENT_GIB = 34.0
# NVFP4, measured on the DGX Spark on 2026-12-08 through the studio: a 35.82 GiB cold peak at
# 512, 57.49 for a four-reference edit at 1328, then an idle of 23.90 to 24.22 GiB.
NVFP4_RESIDENT_GIB = 24.3
NVFP4_CREDIT_GIB = 23.9
# A Rewrite press with either card, in fp8, lowered free memory by 20.6 GiB at most, its load
# included, on the DGX Spark on 2026-12-07: a fresh studio per press, two of each card, 19.7 to
# 20.6, and one more with the memory check on. The load holds the bf16 card, 17.5 GiB in use,
# before it quantizes, so the load set the budget: 20.6 and the same 0.1 margin as before,
# then 20.7. On 2026-12-04 the press peaked later, at 21.9, while the card wrote beside the 18.8 GiB
# the quantize left in torch's cache. The child now frees that cache after an fp8 load, so the
# card writes in 12.3, the Generate card idles at 14.1 to 14.2 GiB and the Edit card at 15.6 to
# 16.0, against 21.1 and 22.4 before. 14.1 is the guaranteed credit.
# The same method on 2026-12-08 (one press per fresh studio, two presses per card) measured
# 20.47 and 20.72 GiB for the Generate card and 21.19 and 21.04 for the Edit card with one
# reference. A loaded rewriter reaches more in real use: one studio running eight rewrites in
# a row, five Generate then three Edit, peaked at 20.6 and 22.2 GiB over two sessions on
# 2026-12-08, as the cards swapped. The session peak sets the budget: 22.2 and the same 0.1
# margin make 22.3. The press idles were 14.66 to 16.49, so 14.1 still holds as the credit.
REWRITER_RESIDENT_GIB = 22.3
REWRITER_CREDIT_GIB = 14.1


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
    revision = configured_revision(settings)
    if revision:
        command += ["--revision", revision]
    return Qwen21CudaBackendGateway(StdioChild(command), badge=quantize)


def memory_estimator(config):
    """The measured peaks are for the released checkpoint. Another one has no calibration,
    so it answers None rather than inheriting this one's figures."""
    if not _model_is_measured(config):
        return lambda payload: None
    return partial(estimate_peak_gib, quantize=_quantize(config))


def _model_is_measured(config: ModelConfigurationGateway) -> bool:
    """The figures are for the released checkpoint at the pinned snapshot. Another checkpoint
    or another revision has no measurement."""
    settings = config.backend("qwen_image_2_1_turbo")
    model = str(settings.get("model", DEFAULT_MODEL))
    return model == DEFAULT_MODEL and configured_revision(settings) == DEFAULT_REVISION


def _quantize(config: ModelConfigurationGateway) -> str:
    return str(config.backend("qwen_image_2_1_turbo").get("quantize", "bf16"))


def footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    """The measured idle of the build. Another checkpoint has no measurement, and its size is
    not known."""
    if not _model_is_measured(config):
        return None
    return NVFP4_RESIDENT_GIB if _quantize(config) == "nvfp4" else RESIDENT_GIB


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    """Only the measured bf16 and nvfp4 builds have a credit. Another checkpoint has no
    measurement."""
    if not _model_is_measured(config):
        return None
    return {"bf16": RESIDENT_GIB, "nvfp4": NVFP4_CREDIT_GIB}.get(_quantize(config))


def rewriter_is_measured(config: ModelConfigurationGateway) -> bool:
    """The two cards at fp8 are the measured rewriter. A bf16 card or another checkpoint
    changes the build, so its slot figure is unknown.

    Read the cards first. A hidden section with no cards and an old rewrite_quantize must
    not stop the studio when the memory map is built. A visible section with an invalid
    width is still refused by build_rewriter when its rewriter is built.
    """
    models = rewrite_models(config, "qwen_image_2_1_turbo")
    if not models:
        return False
    try:
        precision = rewrite_precision(config, "qwen_image_2_1_turbo")
    except ModelConfigurationError:
        return False
    return precision == "fp8" and models == MEASURED_REWRITE_MODELS


def rewriter_footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    return REWRITER_RESIDENT_GIB if rewriter_is_measured(config) else None


def rewriter_credit_for_config(config: ModelConfigurationGateway) -> float | None:
    return REWRITER_CREDIT_GIB if rewriter_is_measured(config) else None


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
    settings=(("qwen_image_2_1_turbo", frozenset({"model", "quantize", "revision"}) | REWRITER_KEYS),),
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
    rewriter_resident_gib_for_config=rewriter_footprint_for_config,
    rewriter_credit_gib_for_config=rewriter_credit_for_config,
    environments=environments,
)
