"""Admission policy: compare an injected estimate with current memory headroom."""

import time
from collections.abc import Callable, Mapping

from studio.l1_entities.errors import InsufficientMemory
from studio.l2_use_cases.boundaries.memory_estimate_gateway import MemoryEstimateGateway
from studio.l2_use_cases.boundaries.studio_settings_gateway import StudioSettingsGateway

GIB = 1024**3
OS_RESERVE_GIB = 8.0
RECLAIM_WAIT_SECONDS = 3.0


class ResourceAdmission:
    def __init__(
        self,
        memory_headroom: Callable[[], tuple[int, int]],
        estimates: MemoryEstimateGateway,
        settings: StudioSettingsGateway,
        resident_gib: Callable[[str], float] | None = None,
        reclaimable_gib: Callable[[str], float] | None = None,
        expendable_gib: Callable[[str], float] | None = None,
        release_expendable: Callable[[str], bool] | None = None,
    ):
        self._memory_headroom = memory_headroom
        self._estimates = estimates
        self._settings = settings
        self._resident_gib = resident_gib
        self._reclaimable_gib = reclaimable_gib
        self._expendable_gib = expendable_gib
        self._release_expendable = release_expendable

    def __call__(self, payload: Mapping[str, object]) -> None:
        self.check(payload)

    def check(self, payload: Mapping[str, object]) -> None:
        """Refuse a run whose measured peak does not fit in the memory free now.

        A setup with no measurement runs unchecked: `coverage` names it, so the run says so.
        In a batch, the measured items still decide, because an unmeasured item must not
        hide a measured item's need.
        """
        if not self._settings.require_memory_estimate():
            return
        total_bytes, available_bytes = self._memory_headroom()
        estimate_gib = self._estimates.estimate(payload, total_bytes / GIB)
        if estimate_gib is None:
            return
        available_gib = available_bytes / GIB
        needed_gib = self._needed(estimate_gib, payload)
        required_gib = needed_gib + OS_RESERVE_GIB
        backend = str(payload.get("backend") or "")
        expendable = (
            self._expendable_gib(backend)
            if self._expendable_gib is not None and self._release_expendable is not None
            else 0.0
        )
        if required_gib > available_gib + expendable:
            raise InsufficientMemory(
                f"Not enough memory to start this request. It needs about {needed_gib:.1f} GiB "
                f"plus {OS_RESERVE_GIB:.0f} GiB reserved for the operating system; about {available_gib:.1f} GiB is available. "
                "Close other memory-heavy apps or release the loaded model, then retry. "
                "For images or video, try a smaller output or fewer references."
            )

    def prepare(self, payload: Mapping[str, object]) -> None:
        """Free expendable models when the run needs their memory.

        Stops when a release returns no memory: another release cannot help then, and a
        loop keyed only on a boolean answer would never end.
        """
        if self._release_expendable is None:
            return
        total, available = self._memory_headroom()
        estimate = self._estimates.estimate(payload, total / GIB)
        if estimate is None:
            return
        backend = str(payload.get("backend") or "")
        while self._needed(estimate, payload) + OS_RESERVE_GIB > available / GIB:
            before = available
            if not self._release_expendable(backend):
                break
            available = self._wait_for_room(estimate, payload)
            if available <= before:
                break
        if self._settings.require_memory_estimate():
            self.check(payload)

    def _wait_for_room(self, estimate_gib: float, payload: Mapping[str, object]) -> int:
        """The free memory, sampled until the run fits or the wait runs out."""
        deadline = time.monotonic() + RECLAIM_WAIT_SECONDS
        while True:
            _, available = self._memory_headroom()
            if self._needed(estimate_gib, payload) + OS_RESERVE_GIB <= available / GIB:
                return available
            if time.monotonic() >= deadline:
                return available
            time.sleep(0.1)

    def coverage(self, payload: Mapping[str, object]) -> str | None:
        """Whether the memory check covers this request: `measured`, `unmeasured`, or None
        when the check is off.

        It is decided when the request arrives, because whether a measurement exists does
        not change while a request waits; the free memory does, so the comparison waits.
        """
        if not self._settings.require_memory_estimate():
            return None
        total_bytes, _ = self._memory_headroom()
        return "unmeasured" if self._unmeasured(payload, total_bytes) else "measured"

    def _needed(self, estimate_gib: float, payload: Mapping[str, object]) -> float:
        """The run's peak, less the model that is loaded already and the models it frees.

        Free memory leaves out a loaded model, and the measured peak counts it again,
        so charging the whole peak would ask for the model twice. The subtraction
        charges only what the run allocates on top of the weights it already holds.
        Another loaded model that the run's claim frees before the load is free memory
        for this run, so a switch between two large models is not refused for the
        model it is about to unload.
        """
        backend = str(payload.get("backend") or "")
        credit = self._resident_gib(backend) if self._resident_gib is not None else 0.0
        credit += self._reclaimable_gib(backend) if self._reclaimable_gib is not None else 0.0
        return max(0.0, estimate_gib - credit)

    def _unmeasured(self, payload: Mapping[str, object], total_bytes: int) -> bool:
        items = payload.get("items")
        if not isinstance(items, list):
            return self._estimates.estimate(payload, total_bytes / GIB) is None
        shared = {key: value for key, value in payload.items() if key != "items"}
        return any(self._estimates.estimate({**shared, **item}, total_bytes / GIB) is None for item in items)
