"""Admission policy: compare an injected estimate with current memory headroom."""

import time
from collections.abc import Callable, Mapping

from studio.l1_entities.errors import Cancelled, InsufficientMemory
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
        evictable_gib: Callable[[str], float | None] | None = None,
        release_evictable: Callable[[str], bool] | None = None,
    ):
        self._memory_headroom = memory_headroom
        self._estimates = estimates
        self._settings = settings
        self._resident_gib = resident_gib
        self._reclaimable_gib = reclaimable_gib
        self._expendable_gib = expendable_gib
        self._release_expendable = release_expendable
        self._evictable_gib = evictable_gib
        self._release_evictable = release_evictable

    def __call__(self, payload: Mapping[str, object]) -> None:
        self.check(payload)

    def check(self, payload: Mapping[str, object]) -> None:
        """Refuse a run whose measured peak does not fit in the memory free now, unless
        releasing a loaded model could still make room.

        A setup with no measurement runs unchecked: `coverage` names it, so the run says so.
        In a batch, the measured items still decide, because an unmeasured item must not
        hide a measured item's need.

        The release bound here only avoids a refusal that no release could change. A
        release is counted only after it happens, by `prepare`, which measures the
        headroom again before the run allocates.
        """
        if not self._settings.require_memory_estimate():
            return
        total_bytes, available_bytes = self._memory_headroom()
        estimate_gib = self._estimates.estimate(payload, total_bytes / GIB)
        if estimate_gib is None:
            return
        available_gib = available_bytes / GIB
        needed_gib = self._needed(estimate_gib, payload)
        backend = str(payload.get("backend") or "")
        # A budget is an upper bound on what a release returns, so it may not admit a run.
        # It may refuse one only when even every bounded eligible release would leave it
        # short. An unbounded eligible release, such as a loaded model with no budget,
        # defers the decision to `prepare`. A release that makes no room stops `prepare`,
        # which then refuses from measured headroom, so this bound cannot let a run
        # through on predicted memory alone.
        required_gib = needed_gib + OS_RESERVE_GIB
        possible = self._possible_release_gib(backend)
        if possible is not None and required_gib > available_gib + possible:
            raise self._refusal(needed_gib, available_gib, estimate_gib)
        if required_gib > total_bytes / GIB:
            # No release can free more than the machine holds, so an unbounded release
            # must not cost the warm models of a run that is refused anyway.
            raise self._refusal(needed_gib, available_gib, estimate_gib)

    def prepare(self, payload: Mapping[str, object], should_stop: Callable[[], bool] = lambda: False) -> None:
        """Free loaded models until the run fits, then check the measured headroom.

        With the memory check on, a run may release any loaded model except the one it
        will use, expendable components first. With the check off, it frees only the
        expendables, as before. Stops when a release returns no memory: another release
        cannot help then, and a loop keyed only on a boolean answer would never end.
        """
        if self._settings.require_memory_estimate():
            release = self._release_evictable or self._release_expendable
        else:
            release = self._release_expendable
        if release is None:
            return
        total, available = self._memory_headroom()
        estimate = self._estimates.estimate(payload, total / GIB)
        if estimate is None:
            return
        backend = str(payload.get("backend") or "")
        if self._settings.require_memory_estimate() and self._needed(estimate, payload) + OS_RESERVE_GIB > total / GIB:
            self._verify(payload, estimate)
        while self._needed(estimate, payload) + OS_RESERVE_GIB > available / GIB:
            if should_stop():
                raise Cancelled("The operation was cancelled before it started.")
            before = available
            if not release(backend):
                break
            available = self._wait_for_room(estimate, payload, should_stop)
            if available <= before:
                break
        if self._settings.require_memory_estimate():
            self._verify(payload, estimate)

    def _verify(self, payload: Mapping[str, object], estimate_gib: float) -> None:
        """Refuse from the headroom measured now, counting no release that has not
        happened. The credits that remain are the ones the run's own claim frees before
        it loads, so the check still judges the allocation that follows the claim."""
        _, available_bytes = self._memory_headroom()
        needed_gib = self._needed(estimate_gib, payload)
        available_gib = available_bytes / GIB
        if needed_gib + OS_RESERVE_GIB > available_gib:
            raise self._refusal(needed_gib, available_gib, estimate_gib)

    def _possible_release_gib(self, backend: str) -> float | None:
        """The most the loaded models a request may release could return now, or None
        when that cannot be bounded and a release must be tried."""
        if self._evictable_gib is not None and self._release_evictable is not None:
            return self._evictable_gib(backend)
        if self._expendable_gib is not None and self._release_expendable is not None:
            return self._expendable_gib(backend)
        return 0.0

    def _wait_for_room(
        self, estimate_gib: float, payload: Mapping[str, object], should_stop: Callable[[], bool]
    ) -> int:
        """The free memory, sampled until the run fits, the wait runs out, or the run is
        cancelled."""
        deadline = time.monotonic() + RECLAIM_WAIT_SECONDS
        while True:
            if should_stop():
                raise Cancelled("The operation was cancelled before it started.")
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

    @staticmethod
    def _refusal(needed_gib: float, available_gib: float, estimate_gib: float) -> InsufficientMemory:
        # A credit makes the figure the run's need on top of memory it already counts.
        # Stating only that figure beside the free memory reads as a near fit.
        held_gib = estimate_gib - needed_gib
        held = (
            f" on top of the {held_gib:.1f} GiB that loaded models already hold or will free, "
            f"for a peak of about {estimate_gib:.1f} GiB,"
            if held_gib >= 0.05
            else ""
        )
        return InsufficientMemory(
            f"Not enough memory to start this request. It needs about {needed_gib:.1f} GiB{held} "
            f"plus {OS_RESERVE_GIB:.0f} GiB reserved for the operating system; about {available_gib:.1f} GiB is available. "
            "Close other memory-heavy apps or release the loaded model, then retry. "
            "For images or video, try a smaller output or fewer references."
        )
