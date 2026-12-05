"""One model's construction and optional measured services; no engine is loaded here."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from studio.l1_entities.model_asset import ModelAsset
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway


@dataclass(frozen=True)
class ModelProvider:
    backend_id: str
    kind: str
    create: Callable[..., Any]
    estimator: Callable[..., Any] | None = None
    rewriter: Callable[..., Any] | None = None
    rewriter_cache: Callable[..., str] | None = None
    engine: str = "mlx"
    """The engine this backend needs: "mlx", "cuda", or "" for a plugin that owns its own
    runtime. Layer 4 compares it with what the host can run, so one tree serves both
    machines and no adapter branches on the platform."""
    storage_assets: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    storage_name: str = ""
    storage_roots: tuple[str, ...] = ()
    resident_gib: float | Callable[[], float | None] | None = None
    """The memory this model holds while it is loaded and idle, from its weight size.
    A boundary policy can keep only a model with this figure, because it cannot count
    the cost of one without it. A run's transient peak still goes through admission.
    A callable is read when the residency is built, for a model whose strategy, and so
    its footprint, depends on the device."""
    ready_assets: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    """Files a prepare builds and a run reads, such as a pack of quantized weights. The
    model is not ready without them. They stay out of the storage cleanup's scope."""
    rewriter_resident_gib: float | None = None
    """The most memory this model's prompt rewriter takes, its load included. A boundary
    policy keeps the rewriter beside the loaded models only with this figure, and refuses a
    rewrite that does not fit rather than freeing a model for it."""
    environments: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    """The engine scripts a run starts through uv, each with the Python the run asks for.
    A prepare builds their environments and the model is not ready without them. Storage
    never lists them, because one environment can serve several models."""
