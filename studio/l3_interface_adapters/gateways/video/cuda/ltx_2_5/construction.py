"""Composition factory for video/cuda/ltx_2_5."""

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_backend_gateway import Ltx25CudaBackendGateway
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.rewriter import Ltx25CudaRewriter, RewrittenPrompts
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.storage_assets import (
    DEFAULT_MODEL,
    DEFAULT_REVISION,
    configured_revision,
    storage_assets,
)

# 78.6 GiB of machine memory while loaded and idle, measured on the DGX Spark, 2026-11-28.
# The module weights are 80.3 GB on disk.
RESIDENT_GIB = 78.6


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("LTX-2.5 on CUDA needs uv on PATH.")
    return found


@dataclass(frozen=True)
class SharedChild:
    """The video child, and the record of the prompts its enhancer wrote."""

    child: StdioChild
    fetch_edit: tuple[str, ...] = ()
    rewritten: RewrittenPrompts = field(default_factory=RewrittenPrompts)


def _new_child(config: ModelConfigurationGateway) -> SharedChild:
    settings = config.backend("ltx_2_5")
    model = str(settings.get("model", DEFAULT_MODEL))
    script = Path(__file__).with_name("ltx25_cuda_child.py")
    command = [uv_launcher(), "run", "--python", "3.12", "--script", str(script), "--model", model]
    revision = configured_revision(settings)
    if revision:
        command += ["--revision", revision]
    return SharedChild(StdioChild(command), fetch_edit=(*command, "--fetch-edit"))


def _resident(config: ModelConfigurationGateway, services) -> SharedChild:
    """The child the backend and its rewriter share in one studio. The enhancer is part of the
    video pipeline, so a second child would hold the video model twice. A build outside a
    studio, which only a test or a single backend makes, gets a child of its own."""
    if services is None:
        return _new_child(config)
    shared = services.shared.get("ltx_2_5")
    if not isinstance(shared, SharedChild):
        shared = services.shared["ltx_2_5"] = _new_child(config)
    return shared


def ltx25_cuda_backend(config: ModelConfigurationGateway, services=None, **_):
    shared = _resident(config, services)
    return Ltx25CudaBackendGateway(shared.child, shared.rewritten, shared.fetch_edit)


def build_rewriter(config: ModelConfigurationGateway, backend_id: str, *, services=None, **_):
    shared = _resident(config, services)
    return Ltx25CudaRewriter(shared.child, shared.rewritten)


def memory_estimator(config):
    """The measured curve is for the released checkpoint. Another one has no calibration,
    so it answers None rather than inheriting this one's figures."""
    if not _model_is_measured(config):
        return lambda payload: None
    return estimate_peak_gib


def _model_is_measured(config: ModelConfigurationGateway) -> bool:
    """The figures below are for the released checkpoint at the pinned snapshot. Another
    checkpoint or revision has no measurement, and its idle size is not known."""
    settings = config.backend("ltx_2_5")
    model = str(settings.get("model", DEFAULT_MODEL))
    return model == DEFAULT_MODEL and configured_revision(settings) == DEFAULT_REVISION


def footprint_for_config(config: ModelConfigurationGateway) -> float | None:
    return RESIDENT_GIB if _model_is_measured(config) else None


def credit_for_config(config: ModelConfigurationGateway) -> float | None:
    return RESIDENT_GIB if _model_is_measured(config) else None


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("ltx25_cuda_child.py"), "3.12"),)


PROVIDER = ModelProvider(
    "ltx_2_5",
    "video",
    ltx25_cuda_backend,
    settings=(("ltx_2_5", frozenset({"model", "revision"})),),
    estimator=memory_estimator,
    engine="cuda",
    rewriter=build_rewriter,
    storage_assets=storage_assets,
    storage_name="LTX-2.5",
    resident_gib=RESIDENT_GIB,
    resident_credit_gib=RESIDENT_GIB,
    resident_gib_for_config=footprint_for_config,
    resident_credit_gib_for_config=credit_for_config,
    environments=environments,
)
