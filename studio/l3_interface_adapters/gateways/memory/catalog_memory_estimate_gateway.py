"""Select injected estimators and account for retained batch results."""

import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded, MemoryEstimateGateway


def _machine_name() -> str:
    """The SoC this host reports, for a calibration measured on one machine.

    A probe that cannot run returns an empty name and reads as an uncalibrated host.
    The request is then reported `unmeasured`; it does not borrow another machine's figure.
    """
    sysctl = shutil.which("sysctl") or "/usr/sbin/sysctl"
    try:
        result = subprocess.run([sysctl, "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip()


class CatalogMemoryEstimateGateway(MemoryEstimateGateway):
    def __init__(
        self,
        estimators: Mapping[tuple[str, str], Callable[[Mapping[str, object]], float | None]],
        *,
        ceilings: Mapping[tuple[str, str], Callable[[Mapping[str, object]], float | None]] | None = None,
        platform: str = "darwin",
        total_memory_gib: float = 64.0,
        tolerance_gib: float = 0.0,
        machine: str | None = None,
        machine_name: Callable[[], str] | None = None,
    ):
        self._estimators = dict(estimators)
        self._ceilings = dict(ceilings or {})
        self._platform = platform
        self._total_memory_gib = total_memory_gib
        self._tolerance_gib = tolerance_gib
        self._expected_machine = machine
        self._host_machine = (machine_name or _machine_name)() if machine is not None else ""

    def _calibrated_machine(self) -> bool:
        """Whether this host's platform and, where one is named, its SoC are the measured ones."""
        return sys.platform == self._platform and (
            self._expected_machine is None or self._host_machine == self._expected_machine
        )

    def _calibrated_total(self, total_memory_gib: float) -> bool:
        return abs(total_memory_gib - self._total_memory_gib) <= self._tolerance_gib

    def ceiling(self, payload: Mapping[str, object], total_memory_gib: Callable[[], float]) -> float | None:
        """The largest extrapolated figure of the request or its items, on the calibrated host only."""
        if not self._calibrated_machine():
            return None
        items = payload.get("items")
        if not isinstance(items, list):
            figure = self._ceiling_one(payload)
        else:
            shared = {key: value for key, value in payload.items() if key != "items"}
            figures = [
                one
                for item in items
                if isinstance(item, Mapping) and (one := self._ceiling_one({**shared, **item})) is not None
            ]
            figure = max(figures, default=None)
        return figure if figure is not None and self._calibrated_total(total_memory_gib()) else None

    def _ceiling_one(self, payload: Mapping[str, object]) -> float | None:
        ceiling = self._ceilings.get((str(payload.get("kind")), str(payload.get("backend"))))
        return ceiling(payload) if ceiling is not None else None

    def estimate(self, payload: Mapping[str, object], total_memory_gib: float) -> float | None:
        if not self._calibrated_machine() or not self._calibrated_total(total_memory_gib):
            return None
        items = payload.get("items")
        if not isinstance(items, list):
            return self._estimate_one(payload)
        estimates = []
        shared = {key: value for key, value in payload.items() if key != "items"}
        for item in items:
            if not isinstance(item, Mapping):
                return None
            estimate = self._estimate_one({**shared, **item})
            if estimate is not None:
                estimates.append(estimate)
        if not estimates:
            return None
        # An unmeasured item must not hide a measured item's memory requirement.
        # Batches retain finished media while the next item runs, including unmeasured items.
        figure = max(estimates) + max(0, len(items) - 1) * 0.125
        return Bounded(figure) if any(isinstance(one, Bounded) for one in estimates) else figure

    def _estimate_one(self, payload: Mapping[str, object]) -> float | None:
        estimator = self._estimators.get((str(payload.get("kind")), str(payload.get("backend"))))
        return estimator(payload) if estimator is not None else None
