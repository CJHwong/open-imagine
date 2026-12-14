from abc import ABC, abstractmethod


class ModelResidencyGateway(ABC):
    """Own the studio's model memory under one of two release policies.

    `immediate` keeps one model: a claim or a selection frees the other, as the studio
    always did. `boundary` keeps every model whose measured footprint fits, oldest first,
    and frees the oldest only when another model would take the total past the boundary.
    Both policies allow one claim at a time, because one GPU serves them.
    """

    @abstractmethod
    def resident_gib(self, backend_id: str) -> float:
        """The memory this model holds right now, or 0 when it is not loaded.

        Admission subtracts this from a run's peak, because free memory already
        excludes the loaded model and the peak counts it again. A gateway that
        keeps no model loaded reports 0.
        """

    def reclaimable_gib(self, backend_id: str) -> float:
        """The memory of the other loaded models that a claim of this one would free.

        Admission counts it as free, because the claim frees those models before this one
        loads. A gateway that keeps no other model loaded reports 0.
        """
        return 0.0

    def evictable_gib(self, backend_id: str) -> float | None:
        """The most memory a release for this request's peak could return, above the
        credits that admission already counts, or None when that cannot be bounded.

        A budget is an upper bound, so admission uses this figure only to avoid a refusal
        it knows cannot help: every release it makes is followed by a headroom measurement,
        never by this estimate. None means a model this request may release has no budget,
        so a release may still help and admission must try it. A gateway that releases
        nothing for a request reports 0.
        """
        return 0.0

    def warm_release_gib(self, backend_id: str) -> float:
        """The most a release of this loaded model could return above its credit, or 0
        when it is not loaded or has no budget.

        Admission frees the model a run will use only when this bound says the run could
        then fit cold, and measures the headroom again before it decides. A gateway that
        keeps no model loaded reports 0.
        """
        return 0.0

    def release_evictable(self, backend_id: str) -> bool:
        """Free one loaded model that is not the one this request will use, to make room
        for the request's peak. True when one model was released, False when none is left.

        The gateway picks the model, expendable ones first, in the same order its own
        policy uses. The caller measures the headroom again after each release.
        """
        return False

    def release_largest(self, backend_id: str) -> bool:
        """Free the loaded model with the largest credit that is not this request's.

        Admission uses this release to leave the most room per eviction and to keep a
        smaller model, such as the language writer, warm. True when one model was
        released, False when none is left.
        """
        return False

    @abstractmethod
    def select(self, backend_id: str) -> None:
        """Record the model that the next run will use. Load nothing; free the old model
        only when the policy is immediate."""

    @abstractmethod
    def claim(self, backend_id: str) -> tuple[str, ...]:
        """Make room for this model before its run, and name the models that it freed."""

    @abstractmethod
    def release_active(self) -> None:
        """Free the model that the last claim named, and leave no model active."""

    @abstractmethod
    def release_idle(self) -> None:
        """Free the loaded models when the policy is immediate; keep them under boundary."""

    @abstractmethod
    def release(self) -> None:
        """Free every model now, whatever the policy."""

    @abstractmethod
    def can_keep(self, backend_id: str) -> bool:
        """Whether this policy can keep this model beside others: a boundary policy, and a
        measured footprint to count it by."""

    @abstractmethod
    def admit(self, backend_id: str) -> bool:
        """Keep this model beside the loaded ones without freeing any, and leave the active
        model as it is. False when the policy cannot keep it, or when it fits neither the
        boundary nor the memory the machine has free now."""

    @abstractmethod
    def holds(self, backend_id: str) -> bool:
        """Whether this model is kept now."""

    @abstractmethod
    def free(self, backend_id: str) -> None:
        """Free this one model now and stop keeping it. A model that is not kept is left alone."""
