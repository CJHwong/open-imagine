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
    ceiling: Callable[..., Any] | None = None
    """Like `estimator`, a figure extrapolated past the measured requests. Admission uses it only
    to refuse a request the calibrated machine can never hold."""
    rewriter: Callable[..., Any] | None = None
    rewriter_cache: Callable[..., str] | None = None
    engine: str = "mlx"
    """The engine this backend needs: "mlx", "cuda", or "" for a plugin that owns its own
    runtime. Layer 4 compares it with what the host can run, so one tree serves both
    machines and no adapter branches on the platform."""
    storage_assets: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    storage_name: str = ""
    storage_roots: tuple[str, ...] = ()
    setup: str = ""
    """For a model whose weights a prepare does not fetch, the sentence that says how to install
    them. A run on the model without them names this instead of a prepare."""
    resident_gib: float | Callable[[], float | None] | None = None
    """The memory this model holds while it is loaded and idle, from its weight size.
    A boundary policy can keep only a model with this figure, because it cannot count
    the cost of one without it. A run's transient peak still goes through admission.
    A callable is read when the residency is built, for a model whose strategy, and so
    its footprint, depends on the device."""
    resident_credit_gib: float | Callable[[], float | None] | None = None
    """The memory this model certainly holds while it is loaded, for an admission credit
    and for memory that a claim frees. None grants no credit: resident_gib is a budget and
    is never a credit. A model whose idle footprint depends on a mode declares its lower
    bound here and its maximum in resident_gib: the boundary budgets the maximum, and the
    credit counts the minimum."""
    resident_gib_for_config: Callable[[ModelConfigurationGateway], float | None] | None = None
    """The footprint for one configuration, when a section can change the build, such as a
    quantization. The static resident_gib is the default build's figure."""
    resident_credit_gib_for_config: Callable[[ModelConfigurationGateway], float | None] | None = None
    """The lower-bound footprint for one configuration, when the build changes it. Like
    resident_credit_gib, it is a declared credit; resident_gib_for_config is a budget and
    never stands in for it."""
    ready_assets: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    """Files a prepare builds and a run reads, such as a pack of quantized weights. The
    model is not ready without them. They stay out of the storage cleanup's scope."""
    rewriter_resident_gib: float | None = None
    """The most memory this model's prompt rewriter takes, its load included. A boundary
    policy keeps the rewriter beside the loaded models only with this figure, and refuses a
    rewrite that does not fit rather than freeing a model for it."""
    rewriter_credit_gib: float | None = None
    """The memory the prompt rewriter certainly holds while it is loaded, for a reclaimable
    credit. None grants no credit. The resident figure is a load-included maximum, which is
    the right budget for the slot but not the amount a release returns."""
    rewriter_resident_gib_for_config: Callable[[ModelConfigurationGateway], float | None] | None = None
    """The rewriter budget for one configuration, when a section can change its build,
    such as its quantization or the card it loads. The static figure is the measured
    default build's."""
    rewriter_credit_gib_for_config: Callable[[ModelConfigurationGateway], float | None] | None = None
    """The rewriter's lower-bound footprint for one configuration. Like
    resident_credit_gib_for_config, it is a declared credit and never the budget."""
    settings: tuple[tuple[str, frozenset[str]], ...] = ()
    """Each studio.toml table this model reads, with every key its code reads there. The
    studio refuses any other key in a model's table at start, so a key that the code reads
    and this list leaves out refuses a valid file. The model's own table is known even when
    it reads no key."""
    environments: Callable[[ModelConfigurationGateway], tuple[ModelAsset, ...]] | None = None
    """The engine scripts a run starts through uv, each with the Python the run asks for.
    A prepare builds their environments and the model is not ready without them. Storage
    never lists them, because one environment can serve several models."""
