"""Request-memory estimates, independent of model implementations and host probes."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping


class MemoryEstimateGateway(ABC):
    @abstractmethod
    def estimate(self, payload: Mapping[str, object], total_memory_gib: float) -> float | None:
        """Return the measured GiB requirement, or None for an unmeasured setup."""

    def ceiling(self, payload: Mapping[str, object], total_memory_gib: Callable[[], float]) -> float | None:
        """Return a figure extrapolated past the measured requests, or None. It serves only to
        refuse a request the calibrated machine can never hold: it never admits one. The total
        is read only when a figure exists, so a request without one probes no memory."""
        return None
