"""Composition factory for image/cuda/minimax_h3_image."""

import os
import shutil
from functools import partial
from pathlib import Path

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image import h3_pack_spec
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.minimax_h3_image_cuda_backend_gateway import (
    MinimaxH3ImageCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.storage_assets import storage_assets_for
from studio.l3_interface_adapters.gateways.image.shared.h3_image_pe_rewriter import H3ImagePeRewriter
from studio.l3_interface_adapters.gateways.image.shared.rewrite_precision import rewrite_precision
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

DEFAULT_MODEL = "MiniMaxAI/MiniMax-H3-Image"
# A pack is one model at one precision, so each precision keeps its own folder. Sharing one
# let a prepare of the NVFP4 entry overwrite the FP8 entry's pack on 2026-11-19. FP8 keeps
# the folder it always had, so an existing FP8 pack stays where it is.
DEFAULT_PACK_DIRS = {
    "fp8": "~/.cache/open-imagine/h3-pack",
    "nvfp4": "~/.cache/open-imagine/h3-pack-nvfp4",
    "fp8-encoder": "~/.cache/open-imagine/h3-pack-fp8-encoder",
}


def pack_root(settings, quantize: str) -> Path:
    """The folder that holds this precision's packs, unless the section names its own. A
    bf16 child reads no pack, so it takes the FP8 folder only to fill its argument."""
    default = DEFAULT_PACK_DIRS.get(quantize, DEFAULT_PACK_DIRS["fp8"])
    return Path(str(settings.get("pack_dir", default))).expanduser()


# The release's own prompt enhancer, the same one the MLX setup converts. A Hub repo id or a
# local folder that already holds it; empty or absent hides the page's Rewrite toggle.
DEFAULT_REWRITE_MODEL = "MiniMaxAI/MiniMax-H3-Image-PE"
"""Where the quantized weights are kept, built on the first run of each quantizer."""
QUANTIZERS = {"nvfp4", "fp8", "bf16", "fp8-encoder"}


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("MiniMax H3-Image on CUDA needs uv on PATH.")
    return found


def build_rewriter(config: ModelConfigurationGateway, backend_id: str, **_):
    """The enhancer child, when the section names one.

    The gateway is the MLX one: it drives any child that answers the same job with the same
    reply, and the two ports keep that protocol identical.
    """
    settings = config.backend(backend_id)
    model = str(settings.get("rewrite_model", "") or "")
    if not model:
        return NoPromptRewriterGateway()
    script = Path(__file__).with_name("h3_image_pe_cuda_child.py")
    precision = rewrite_precision(config, backend_id)
    command = [uv_launcher(), "run", "--python", "3.12", "--script", str(script), "--model", model]
    return H3ImagePeRewriter([*command, "--quantize", precision])


# backend id -> (name in the picker, the build this entry runs, its resident memory in GiB).
# fp8 was 70.3 GB of packed weights, fp8 in the encoder and the transformer, plus the run's
# own buffers; a studio idle with it loaded had 77.4 GiB less free memory than before it
# started, on 2026-11-19. Dropping the encoder layers and head that H3 never reads took
# 8.4 GiB off that: 68.8 against 60.4 GiB, measured the same way on the same day.
# The NVFP4 entry was dropped on 2026-11-20: it ran faster at large sizes and held less memory,
# but its pictures were too grainy to use. `quantize = "nvfp4"` still selects that build.
BUILDS = {
    "minimax_h3_image": ("MiniMax H3-Image", "fp8", 65.0),
}

# The budget is the most a loaded model holds, so it must cover the idle after any job. The
# credit is the least it holds. Until 2026-12-07 the child kept the allocator pool of its
# largest job, and the idle grew past the budget: fp8 from 60.6 to 71.6 GiB and the mixed build
# from 92.2 to 103.1 over edits up to four references at 2048. The child now frees that pool
# after each answer. On the DGX Spark the same sequence then idled at 62.3 GiB at most for fp8
# and 93.6 for the mixed build, in two runs, with the warm times and the pictures unchanged.
# The fp8 credit is its measured first idle, 60.4.
H3_IMAGE_IDLE_GIB = 60.4
# NVFP4, measured on the DGX Spark on 2026-12-08 through the studio: a 41.23 GiB cold peak at
# 1024, 47.10 for a four-reference edit at 2048, and an idle of 36.36 before that edit and 36.94
# after it. The budget is the larger idle plus 1.5; the credit is the smaller.
H3_IMAGE_NVFP4_BUDGET_GIB = 38.5
H3_IMAGE_NVFP4_IDLE_GIB = 36.3
# The mixed build keeps the encoder at fp8 and the transformer at bf16. Its first idle was
# 92.11 to 92.32 GiB in three runs, so the credit is 92.1. The budget is the 93.6 maximum
# plus 1.5. A budget only lets admission refuse early; `prepare` measures the headroom after
# each release before a run starts. The shipped default stays fp8.
H3_IMAGE_MIXED_BUDGET_GIB = 95.2
H3_IMAGE_MIXED_IDLE_GIB = 92.1


def _settings(config: ModelConfigurationGateway):
    return config.backend("minimax_h3_image")


def _model(config: ModelConfigurationGateway) -> str:
    return str(_settings(config).get("model", DEFAULT_MODEL))


def _quantize(config: ModelConfigurationGateway) -> str:
    return str(_settings(config).get("quantize", BUILDS["minimax_h3_image"][1]))


def footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    """The fp8, fp8-encoder and nvfp4 builds are measured. A bf16 build and another checkpoint
    are not."""
    if _model(config) != DEFAULT_MODEL:
        return None
    return {
        "fp8": BUILDS["minimax_h3_image"][2],
        "fp8-encoder": H3_IMAGE_MIXED_BUDGET_GIB,
        "nvfp4": H3_IMAGE_NVFP4_BUDGET_GIB,
    }.get(_quantize(config))


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    """Only the measured fp8, fp8-encoder and nvfp4 builds have a credit. A bf16 build does not."""
    if _model(config) != DEFAULT_MODEL:
        return None
    return {
        "fp8": H3_IMAGE_IDLE_GIB,
        "fp8-encoder": H3_IMAGE_MIXED_IDLE_GIB,
        "nvfp4": H3_IMAGE_NVFP4_IDLE_GIB,
    }.get(_quantize(config))


def pack_assets_for(backend_id: str):
    """The pack a run reads, where the child writes it: the pack root, then the model's
    folder, with the manifest the child will check. A bf16 run quantizes nothing, so it
    reads no pack."""
    _, default_quantize, _ = BUILDS[backend_id]

    def assets(config: ModelConfigurationGateway) -> tuple[ModelAsset, ...]:
        settings = config.backend(backend_id)
        quantize = str(settings.get("quantize", default_quantize))
        if quantize == "bf16":
            return ()
        model = str(settings.get("model", DEFAULT_MODEL))

        def expected():
            return h3_pack_spec.expected_manifest(model, quantize, h3_pack_spec.source_revision(model))

        folder = str(pack_root(settings, quantize) / model.replace("/", "--"))
        return (ModelAsset("Pack", folder, "pack", expected=expected),)

    return assets


def backend_factory(backend_id: str):
    """The factory for one entry. The entry names the build it runs, and its own section
    keeps the model, the packing and the enhancer."""
    name, default_quantize, _ = BUILDS[backend_id]

    def build(config: ModelConfigurationGateway, **_):
        settings = config.backend(backend_id)
        model = str(settings.get("model", DEFAULT_MODEL))
        quantize = str(settings.get("quantize", default_quantize))
        if quantize not in QUANTIZERS:
            raise ModelConfigurationError(
                f"[{backend_id}].quantize is {quantize!r}; it must be one of {', '.join(sorted(QUANTIZERS))}."
            )
        script = Path(__file__).with_name("minimax_h3_image_cuda_child.py")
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
            "--pack-dir",
            str(pack_root(settings, quantize)),
        ]
        # Only a prepare starts the child that may build a pack; a run's child refuses to.
        return MinimaxH3ImageCudaBackendGateway(
            StdioChild(command),
            prepare_child=StdioChild([*command, "--may-build"]),
            backend_id=backend_id,
            name=name,
            badge=quantize,
        )

    return build


def memory_estimator(config):
    """The measured curve is for this checkpoint. Another one answers None, because its
    size is not known, and it gets no estimate rather than this model's figure."""
    if _model(config) != DEFAULT_MODEL:
        return lambda payload: None
    return partial(estimate_peak_gib, quantize=_quantize(config))


def environments(config: ModelConfigurationGateway):
    """The run's child, and the rewriter's when the section names a rewrite model."""
    folder = Path(__file__).parent
    run = engine_environment(folder / "minimax_h3_image_cuda_child.py", "3.12")
    if not config.backend("minimax_h3_image").get("rewrite_model"):
        return (run,)
    return (run, engine_environment(folder / "h3_image_pe_cuda_child.py", "3.12", "Rewriter engine"))


PROVIDER = ModelProvider(
    "minimax_h3_image",
    "image",
    backend_factory("minimax_h3_image"),
    settings=(("minimax_h3_image", frozenset({"model", "quantize", "pack_dir", "rewrite_model", "rewrite_quantize"})),),
    estimator=memory_estimator,
    engine="cuda",
    storage_assets=storage_assets_for("minimax_h3_image"),
    ready_assets=pack_assets_for("minimax_h3_image"),
    storage_name="MiniMax H3-Image",
    storage_roots=tuple(os.path.expanduser(folder) for folder in DEFAULT_PACK_DIRS.values()),
    rewriter=build_rewriter,
    resident_gib=BUILDS["minimax_h3_image"][2],
    resident_credit_gib=H3_IMAGE_IDLE_GIB,
    resident_gib_for_config=footprint_for_config,
    resident_credit_gib_for_config=credit_for_config,
    environments=environments,
)
