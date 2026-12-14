import threading
from collections.abc import Callable, Iterable, Mapping

from studio.l1_entities.errors import UnknownBackend
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway

IMMEDIATE = "immediate"
BOUNDARY = "boundary"


class InMemoryModelResidencyGateway(ModelResidencyGateway):
    """Free the previous owner at once, or keep loaded models under a memory boundary.

    Under `boundary`, a claim frees from the front of the resident list until the new
    model fits, and a model that is already resident keeps its place. A model with no
    measured footprint is never kept, because its cost cannot be counted; claiming one
    frees every resident model first.

    An expendable model, such as a prompt rewriter, never frees another model to get in, and
    is the first one freed when a claim needs room.
    """

    def __init__(
        self,
        backends: Mapping[str, ModelLifecycleGateway],
        *,
        policy: str = IMMEDIATE,
        boundary_gib: float | None = None,
        footprints: Mapping[str, float] | None = None,
        credits: Mapping[str, float] | None = None,
        expendable: Iterable[str] = (),
        free_gib: Callable[[], float] | None = None,
    ):
        if policy not in (IMMEDIATE, BOUNDARY):
            raise ValueError(f"unknown memory policy {policy!r}")
        if policy == BOUNDARY and boundary_gib is None:
            raise ValueError("a boundary policy needs a boundary in GiB")
        self._backends = dict(backends)
        self._policy = policy
        self._boundary_gib = boundary_gib
        # The footprint is the boundary budget: the most a model can hold. The credit is
        # what it certainly holds now, which is what admission may subtract or a claim may
        # count as freed. They differ for a model whose idle grows after a mode is used.
        self._footprints = dict(footprints or {})
        self._credits = dict(credits or {})
        self._expendable = frozenset(expendable)
        # The memory a new model may take now, from the machine, which also counts programs
        # outside the studio that the footprints cannot see.
        self._free_gib = free_gib
        self._resident: list[str] = []
        self._active_id: str | None = None
        self._owned_id: str | None = None
        self._lock = threading.RLock()

    def resident_gib(self, backend_id: str) -> float:
        """The memory a resident model certainly holds, which admission may subtract."""
        with self._lock:
            if backend_id not in self._resident:
                return 0.0
            return self._credits.get(backend_id, 0.0)

    def reclaimable_gib(self, backend_id: str) -> float:
        """What a claim of this model would certainly free, from the claim's own plan, with
        the state put back. A freed model with no measured footprint counts as 0, because its
        size is not known."""
        with self._lock:
            resident, owned = list(self._resident), self._owned_id
            try:
                freed, _ = self._plan_claim(backend_id)
            finally:
                self._resident, self._owned_id = resident, owned
            return sum(self._credits.get(name, 0.0) for name in freed)

    def _extra_expendable(self, backend_id: str) -> list[str]:
        resident, owned = list(self._resident), self._owned_id
        try:
            freed, _ = self._plan_claim(backend_id)
        finally:
            self._resident, self._owned_id = resident, owned
        return [name for name in resident if name in self._expendable and name not in freed and name != backend_id]

    def expendable_gib(self, backend_id: str) -> float:
        with self._lock:
            return sum(self._credits.get(name, 0.0) for name in self._extra_expendable(backend_id))

    def release_expendable(self, backend_id: str) -> bool:
        with self._lock:
            candidates = self._extra_expendable(backend_id)
            if not candidates:
                return False
            active = self._active_id
            restore = self._detach_in_place(candidates[0])
        self._release_in_place(candidates[0], restore, active)
        return True

    def evictable_gib(self, backend_id: str) -> float | None:
        """The most memory a release for this request could return, above the credits
        admission already counts, or None when a model it may release has no budget.

        A model the claim of this request will free is counted only above the credit the
        claim plan already gives it, so one model is never counted twice. Every other
        loaded model counts at its boundary budget, which is an upper bound: admission
        uses the figure to avoid a refusal that no release could change, and each release
        it makes is followed by a fresh headroom measurement. A model without a budget
        cannot bound the room its release returns, so it makes the whole figure unknown.
        """
        with self._lock:
            candidates = [name for name in self._resident if name != backend_id]
            if any(name not in self._footprints for name in candidates):
                return None
            resident, owned = list(self._resident), self._owned_id
            try:
                freed, _ = self._plan_claim(backend_id)
            finally:
                self._resident, self._owned_id = resident, owned
            claim_credit = {name: self._credits.get(name, 0.0) for name in freed}
            return sum(max(0.0, self._footprints[name] - claim_credit.get(name, 0.0)) for name in candidates)

    def warm_release_gib(self, backend_id: str) -> float:
        """The budget of this resident model above its credit, the most its own release
        could add to the memory admission already counts for it."""
        with self._lock:
            if backend_id not in self._resident or backend_id not in self._footprints:
                return 0.0
            return max(0.0, self._footprints[backend_id] - self._credits.get(backend_id, 0.0))

    def release_evictable(self, backend_id: str) -> bool:
        """Free the next model a request's peak may need, expendable ones first and then
        the oldest, never the model the request will use. Admission frees that one on its
        own, through `free`, and only when no model is left here.
        """
        with self._lock:
            candidates = [name for name in self._eviction_order() if name != backend_id]
            if not candidates:
                return False
            name = candidates[0]
            active = self._active_id
            restore = self._detach_in_place(name)
            if active == name:
                self._active_id = None
        self._release_in_place(name, restore, active)
        return True

    def release_largest(self, backend_id: str) -> bool:
        """Free the loaded model with the largest credit that is not this request's.

        Admission prefers this to the policy's own oldest-first order: one large release
        leaves more room than several small ones, and it keeps a small writer warm beside
        the run. The caller measures the headroom again after the release.
        """
        with self._lock:
            candidates = [name for name in self._resident if name != backend_id]
            if not candidates:
                return False
            name = max(candidates, key=lambda one: self._credits.get(one, 0.0))
            active = self._active_id
            restore = self._detach_in_place(name)
            if active == name:
                self._active_id = None
        self._release_in_place(name, restore, active)
        return True

    def _detach_in_place(self, name: str) -> tuple[int, str | None]:
        """Detach a resident model under the lock, and return where it was and who owned."""
        index, owned = self._resident.index(name), self._owned_id
        self._detach(name)
        return index, owned

    def _release_in_place(self, name: str, restore: tuple[int, str | None], active: str | None) -> None:
        """Free one detached model outside the lock. A model that will not free still holds
        its memory: it goes back where it was in the eviction order, and the owner and the
        active model stay as they were."""
        try:
            self._backends[name].release()
        except Exception:
            with self._lock:
                index, owned = restore
                self._resident.insert(index, name)
                self._owned_id, self._active_id = owned, active
            raise

    def select(self, backend_id: str) -> None:
        with self._lock:
            self._check(backend_id)
            freed = self._detach_all() if self._policy == IMMEDIATE and backend_id != self._active_id else []
            self._active_id = backend_id
        self._free(freed)

    def claim(self, backend_id: str) -> tuple[str, ...]:
        with self._lock:
            self._check(backend_id)
            freed, keep = self._plan_claim(backend_id)
        # The engines are freed outside the lock: `status()` and the state poll read this
        # gateway, and a model that takes seconds to free must not hold them. The caller
        # holds the engine lock, so no other claim or free runs beside this one.
        self._free(freed)
        with self._lock:
            if keep:
                self._keep(backend_id)
            self._active_id = backend_id
            self._owned_id = backend_id
        return tuple(freed)

    def _plan_claim(self, backend_id: str) -> tuple[list[str], bool]:
        """Which models this claim frees, and whether the claimed one stays resident.

        A model with no measured footprint is never kept: its cost cannot be counted, so
        it is claimed and freed before the next one arrives.
        """
        if self._policy == IMMEDIATE:
            return self._detach_all(except_id=backend_id), True
        freed = self._detach_unretained(except_id=backend_id)
        if backend_id in self._resident:
            return freed, True
        footprint = self._footprints.get(backend_id)
        if footprint is None:
            return freed + self._detach_all(except_id=backend_id), False
        boundary = self._boundary_gib
        assert boundary is not None  # the constructor refuses a boundary policy without one
        while self._resident and self._used() + footprint > boundary:
            freed.append(self._detach(self._eviction_order()[0]))
        return freed, True

    def _eviction_order(self) -> list[str]:
        """Expendable models first, then the rest oldest first."""
        return sorted(self._resident, key=lambda name: name not in self._expendable)

    def release_active(self) -> None:
        with self._lock:
            # A failed load cannot supply the resident credit, even if cleanup also fails.
            freed = [self._detach(self._owned_id)] if self._owned_id is not None else []
            self._active_id = None
        self._free(freed, resident_credit=False)

    def release_idle(self) -> None:
        with self._lock:
            if self._policy == IMMEDIATE:
                freed = self._detach_all()
                self._active_id = None
            elif self._owned_id is not None and self._owned_id not in self._resident:
                freed = [self._detach(self._owned_id)]
                self._active_id = None
            else:
                freed = []
        self._free(freed)

    def release(self) -> None:
        with self._lock:
            freed = self._detach_all()
            self._active_id = None
        self._free(freed)

    def can_keep(self, backend_id: str) -> bool:
        return self._policy == BOUNDARY and backend_id in self._footprints

    def admit(self, backend_id: str) -> bool:
        with self._lock:
            self._check(backend_id)
            if backend_id in self._resident:
                return True
            if not self.can_keep(backend_id):
                return False
            footprint = self._footprints[backend_id]
            assert self._boundary_gib is not None  # can_keep holds only under a boundary
            if self._used() + footprint > self._boundary_gib:
                return False
            if self._free_gib is not None and self._free_gib() < footprint:
                return False
            self._keep(backend_id)
            return True

    def holds(self, backend_id: str) -> bool:
        with self._lock:
            return backend_id in self._resident

    def free(self, backend_id: str) -> None:
        with self._lock:
            if backend_id not in self._resident:
                return
            active = self._active_id
            restore = self._detach_in_place(backend_id)
        self._release_in_place(backend_id, restore, active)

    def active_id(self) -> str | None:
        with self._lock:
            return self._active_id

    def resident_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._resident)

    def status(self) -> dict[str, object]:
        with self._lock:
            return {
                "policy": self._policy,
                "boundary_gib": self._boundary_gib,
                "resident": list(self._resident),
            }

    def _check(self, backend_id: str) -> None:
        if backend_id not in self._backends:
            raise UnknownBackend(f"no runtime registered as {backend_id}")

    def _keep(self, backend_id: str) -> None:
        if backend_id not in self._resident:
            self._resident.append(backend_id)

    def _used(self) -> float:
        return sum(self._footprints.get(name, 0.0) for name in self._resident)

    def _detach(self, backend_id: str) -> str:
        """Drop one model from the bookkeeping, under the lock, and return its id."""
        if backend_id in self._resident:
            self._resident.remove(backend_id)
        if self._owned_id == backend_id:
            self._owned_id = None
        return backend_id

    def _detach_all(self, except_id: str | None = None) -> list[str]:
        owned = self._owned_id
        targets = list(self._resident)
        if owned is not None and owned not in targets:
            targets.append(owned)
        return [self._detach(one) for one in targets if one != except_id]

    def _detach_unretained(self, except_id: str) -> list[str]:
        owned = self._owned_id
        if owned is None or owned in self._resident or owned == except_id:
            return []
        return [self._detach(owned)]

    def _free(self, backend_ids: list[str], *, resident_credit: bool = True) -> list[str]:
        """Free the engines the caller detached, outside the lock.

        A model that will not free keeps owning its slot, so the next claim frees it
        before loading anything else. It is only recorded as resident when it holds
        memory that works: a runtime whose load failed must not count against the
        boundary, even if its cleanup also fails.
        """
        for backend_id in backend_ids:
            try:
                self._backends[backend_id].release()
            except Exception:
                # The caller detached this id, so recording it again is one entry, not two.
                with self._lock:
                    if resident_credit:
                        self._resident.append(backend_id)
                    self._owned_id = backend_id
                raise
        return backend_ids
