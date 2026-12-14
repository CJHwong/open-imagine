"""Admission policy: compare an injected estimate with current memory headroom."""

import time
from collections.abc import Callable, Mapping
from functools import cache

from studio.l1_entities.errors import Cancelled, InsufficientMemory, InvalidJob
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded, MemoryEstimateGateway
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
        warm_release_gib: Callable[[str], float] | None = None,
        release_warm: Callable[[str], None] | None = None,
        reclaim_cache: Callable[[], None] | None = None,
    ):
        self._memory_headroom = memory_headroom
        self._estimates = estimates
        self._settings = settings
        # A shared-memory GPU allocates from free pages, not from the file cache. This drops
        # clean model-file pages before admission gives up or a model is evicted.
        self._reclaim_cache = reclaim_cache
        self._resident_gib = resident_gib
        self._reclaimable_gib = reclaimable_gib
        self._expendable_gib = expendable_gib
        self._release_expendable = release_expendable
        self._evictable_gib = evictable_gib
        self._release_evictable = release_evictable
        self._warm_release_gib = warm_release_gib
        self._release_warm = release_warm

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

        A request the calibrated machine can never hold is refused first, with the check on
        or off; see `refuse_never_fits`.
        """
        self.refuse_never_fits(payload)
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
        if possible is not None:
            possible += self._warm_bound(backend)
        if possible is not None and required_gib > available_gib + possible and self._reclaim_cache is not None:
            # Free pages the driver cannot take from the file cache before refusing a run
            # that would fit once they are free.
            self._reclaim_cache()
            _total_bytes, available_bytes = self._memory_headroom()
            available_gib = available_bytes / GIB
        if possible is not None and required_gib > available_gib + possible:
            raise self._refusal(needed_gib, available_gib, estimate_gib)
        if required_gib > total_bytes / GIB:
            # No release can free more than the machine holds, so an unbounded release
            # must not cost the warm models of a run that is refused anyway.
            raise self._refusal(needed_gib, available_gib, estimate_gib)

    def refuse_never_fits(self, payload: Mapping[str, object]) -> None:
        """Refuse a request whose extrapolated figure passes what this machine can give a run.

        The figure exists only on the machine and the pack it was fitted on, so another machine
        is not held to it. It is not a shortage of free memory, which a wait or a release can
        change, so it holds with the memory check off, and it is a bad request (400), not 503.
        """
        total_gib = cache(self._total_gib)  # the catalog and this check read one probe
        figure = self._estimates.ceiling(payload, total_gib)
        if figure is None:
            return
        total = total_gib()
        if figure + OS_RESERVE_GIB <= total:
            return
        raise InvalidJob(
            f"This request needs about {figure:.1f} GiB. The figure extends the measurements on this machine "
            "model past the largest request measured, so it is an estimate, not a measured peak. It passes the "
            f"{total - OS_RESERVE_GIB:.1f} GiB this machine can give a run: {total:.1f} GiB less "
            f"{OS_RESERVE_GIB:.0f} GiB reserved for the operating system. Choose a smaller size or fewer frames."
        )

    def _total_gib(self) -> float:
        return self._memory_headroom()[0] / GIB

    def prepare(self, payload: Mapping[str, object], should_stop: Callable[[], bool] = lambda: False) -> None:
        """Free loaded models until the run fits, then the file cache, then check the headroom.

        A model goes first: the load that follows reads the cached model files again, so
        dropping the pages before the eviction would spend the free pages twice. The cache
        is the room when no model is left, such as before the first load.

        With the memory check on, a run may release any other loaded model, expendable
        components first, and last the model it will use, when only a cold load can fit.
        With the check off, it frees only the expendables, as before. Stops once the bound
        on what the models still loaded could return cannot make room. One model may return nothing while the next one
        holds enough, so a release that returns nothing ends the loop only when there is
        no bound to judge by.
        """
        release, bound = self._reclaimer()
        if release is None:
            return
        total, available = self._memory_headroom()
        estimate = self._estimates.estimate(payload, total / GIB)
        if estimate is None:
            return
        backend = str(payload.get("backend") or "")
        if self._settings.require_memory_estimate() and self._needed(estimate, payload) + OS_RESERVE_GIB > total / GIB:
            self._verify(payload, estimate)
        trimmed = False
        while self._needed(estimate, payload) + OS_RESERVE_GIB > available / GIB:
            if should_stop():
                raise Cancelled("The operation was cancelled before it started.")
            before = available
            if release(backend):
                available = self._wait_for_room(estimate, payload, should_stop)
                if self._reclaim_is_spent(bound, backend, estimate, payload, available, before):
                    break
                continue
            # A warm model goes before the file cache: the load that follows reads the
            # cached model files again, so dropping them first spends the free pages twice.
            # With no model left to free, such as before the first load, the cache is the
            # only room there is.
            if self._reclaim_cache is None or trimmed:
                break
            trimmed = True
            self._reclaim_cache()
            _total, available = self._memory_headroom()
        if self._settings.require_memory_estimate():
            available = self._release_the_warm_model(backend, estimate, payload, available, should_stop)
            self._verify(payload, estimate)

    def _release_the_warm_model(
        self,
        backend: str,
        estimate_gib: float,
        payload: Mapping[str, object],
        available: int,
        should_stop: Callable[[], bool],
    ) -> int:
        """Free the model the run will use, so it reloads cold, when that alone can make room.

        A warm model with no credit is charged its whole peak on top of the memory it
        holds, so a run it could do cold may be refused warm. It is released only when
        the run does not fit as it is, no other model is left to release, and its budget
        says a full release could cover the shortfall. The headroom is measured again
        afterwards, and that measurement decides. The budget is an upper bound, so the
        other models released before this one, and this one, can still end in a refusal.
        A cancel that arrives during the release leaves the model released.
        """
        warm = self._warm_bound(backend)
        required = self._needed(estimate_gib, payload) + OS_RESERVE_GIB
        if warm <= 0 or required <= available / GIB or required > available / GIB + warm:
            return available
        if self._possible_release_gib(backend) != 0:
            return available
        if should_stop():
            raise Cancelled("The operation was cancelled before it started.")
        assert self._release_warm is not None  # a warm bound exists only beside its release
        self._release_warm(backend)
        return self._wait_for_room(estimate_gib, payload, should_stop)

    def _warm_bound(self, backend: str) -> float:
        """The most a release of the model the run will use could return, above its credit:
        0 when it is not loaded, has no budget, or the check cannot release it."""
        if self._warm_release_gib is None or self._release_warm is None:
            return 0.0
        return self._warm_release_gib(backend)

    def _reclaimer(self) -> tuple[Callable[[str], bool] | None, Callable[[str], float | None] | None]:
        """The release a request may make under the current setting, and the bound on what
        the models it may release could still return. An expendable release has no bound:
        its figure is the credits, a floor on what it returns, not a ceiling."""
        if self._settings.require_memory_estimate() and self._release_evictable is not None:
            return self._release_evictable, self._evictable_gib
        return self._release_expendable, None

    def _reclaim_is_spent(
        self,
        bound: Callable[[str], float | None] | None,
        backend: str,
        estimate_gib: float,
        payload: Mapping[str, object],
        available: int,
        before: int,
    ) -> bool:
        """Whether no further release can make room. With a bound, the loop ends once the
        models still loaded could not cover the shortfall; each release removes one model,
        so the bound shrinks and the loop ends. With none, a release that returned nothing
        ends it, because then nothing says another one would do better."""
        possible = bound(backend) if bound is not None else None
        if possible is None:
            return available <= before
        # Only the check's own release has a bound, so the warm model is in reach here.
        possible += self._warm_bound(backend)
        return self._needed(estimate_gib, payload) + OS_RESERVE_GIB > available / GIB + possible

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
        """Whether the memory check covers this request: `measured` when measured rows cover
        every item, `bounded` when an item's figure is an inferred bound, `unmeasured` when an
        item has no figure, or None when the check is off.

        It is decided when the request arrives, because whether a measurement exists does
        not change while a request waits; the free memory does, so the comparison waits.
        """
        if not self._settings.require_memory_estimate():
            return None
        total_bytes, _ = self._memory_headroom()
        figures = self._item_figures(payload, total_bytes / GIB)
        if any(figure is None for figure in figures):
            return "unmeasured"
        return "bounded" if any(isinstance(figure, Bounded) for figure in figures) else "measured"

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

    def _item_figures(self, payload: Mapping[str, object], total_gib: float) -> list[float | None]:
        items = payload.get("items")
        if not isinstance(items, list):
            return [self._estimates.estimate(payload, total_gib)]
        shared = {key: value for key, value in payload.items() if key != "items"}
        return [self._estimates.estimate({**shared, **item}, total_gib) for item in items]

    @staticmethod
    def _refusal(needed_gib: float, available_gib: float, estimate_gib: float) -> InsufficientMemory:
        # A credit makes the figure the run's need on top of memory it already counts.
        # Stating only that figure beside the free memory reads as a near fit.
        held_gib = estimate_gib - needed_gib
        held = (
            f" on top of the {held_gib:.1f} GiB of its {estimate_gib:.1f} GiB peak that loaded models "
            "already hold or will free,"
            if held_gib >= 0.05
            else ""
        )
        return InsufficientMemory(
            f"Not enough memory to start this request. It needs about {needed_gib:.1f} GiB{held} "
            f"plus {OS_RESERVE_GIB:.0f} GiB reserved for the operating system; about {available_gib:.1f} GiB is available. "
            "Close other memory-heavy apps or release the loaded model, then retry. "
            "For images or video, try a smaller output or fewer references."
        )
