"""Request-memory estimates, independent of model implementations and host probes."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping


class Bounded(float):
    """A figure no measured row covers: a bound inferred from other setups, such as a variant
    never run in this combination or a build that borrows another's figure. Admission charges it
    like a measured figure and reports the request `bounded`, never `measured`. Arithmetic on it
    gives a plain float, so an estimator wraps its final figure."""


class MemoryEstimateGateway(ABC):
    @abstractmethod
    def estimate(self, payload: Mapping[str, object], total_memory_gib: float) -> float | None:
        """Return the GiB requirement, or None for an unmeasured setup. A `Bounded` figure is an
        inferred bound, not a measured peak."""

    def ceiling(self, payload: Mapping[str, object], total_memory_gib: Callable[[], float]) -> float | None:
        """Return a figure extrapolated past the measured requests, or None. It serves only to
        refuse a request the calibrated machine can never hold: it never admits one. The total
        is read only when a figure exists, so a request without one probes no memory."""
        return None
