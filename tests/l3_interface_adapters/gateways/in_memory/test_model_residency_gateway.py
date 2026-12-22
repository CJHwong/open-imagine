import threading
import time
from typing import Any

import pytest

from studio.l1_entities.errors import UnknownBackend
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
    InMemoryModelResidencyGateway,
)


class Runtime(ModelLifecycleGateway):
    def __init__(self, name, events):
        self.name = name
        self.events = events

    def load(self) -> None:
        pass

    def release(self) -> None:
        self.events.append("release " + self.name)


def gateway(events, names, **options):
    return InMemoryModelResidencyGateway({name: Runtime(name, events) for name in names}, **options)


def test_unknown_footprint_runtime_releases_on_explicit_stop_once():
    events = []
    residency = boundary(events, {"known": 10.0})
    residency._backends["unknown"] = Runtime("unknown", events)
    residency.claim("known")
    residency.claim("unknown")

    residency.release_active()
    residency.release_active()

    assert events == ["release known", "release unknown"]
    assert residency.resident_ids() == ()
    assert residency.active_id() is None


@pytest.mark.parametrize("action", ["release", "release_idle"])
def test_unknown_footprint_runtime_is_not_retained_when_idle(action):
    events = []
    residency = boundary(events, {})
    residency._backends["unknown"] = Runtime("unknown", events)
    residency.claim("unknown")

    getattr(residency, action)()

    assert events == ["release unknown"]


def test_claim_releases_an_unknown_runtime_before_the_next_model():
    events = []
    residency = boundary(events, {"known": 10.0})
    residency._backends["unknown"] = Runtime("unknown", events)
    residency.claim("unknown")

    freed = residency.claim("known")

    assert events == ["release unknown"]
    assert freed == ("unknown",)
    assert residency.resident_ids() == ("known",)


def test_claiming_the_same_unknown_runtime_keeps_its_live_owner():
    events = []
    residency = boundary(events, {})
    residency._backends["unknown"] = Runtime("unknown", events)
    residency.claim("unknown")

    assert residency.claim("unknown") == ()
    assert events == []

    residency.release_active()
    assert events == ["release unknown"]


def boundary(events, footprints, boundary_gib=50.0, credits=None):
    # These tests compare a footprint with the memory it credits, so the footprint is the
    # declared credit unless a test supplies a lower one. The separate no-credit case below
    # covers the production default.
    return InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in footprints},
        policy="boundary",
        boundary_gib=boundary_gib,
        footprints=footprints,
        credits=footprints if credits is None else credits,
    )


def test_claiming_a_different_model_releases_the_previous_model_without_loading_the_new_one():
    events = []
    residency = gateway(events, ("image", "video"))

    residency.claim("image")
    freed = residency.claim("video")

    assert events == ["release image"]
    assert freed == ("image",)
    assert residency.active_id() == "video"
    assert residency.resident_ids() == ("video",)


def test_a_footprint_alone_grants_no_memory_credit():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("first", "second")},
        policy="boundary",
        boundary_gib=15.0,
        footprints={"first": 10.0, "second": 10.0},
    )
    residency.claim("first")

    assert residency.resident_gib("first") == 0.0
    assert residency.reclaimable_gib("second") == 0.0
    assert residency.claim("second") == ("first",)


def test_a_release_for_a_request_frees_expendables_first_and_then_the_oldest_model():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("first", "second", "rewriter", "next")},
        policy="boundary",
        boundary_gib=100.0,
        footprints={"first": 10.0, "second": 10.0, "rewriter": 5.0, "next": 10.0},
        expendable=("rewriter",),
    )
    residency.claim("first")
    residency.claim("second")
    residency.claim("rewriter")

    assert residency.release_evictable("next") is True
    assert events == ["release rewriter"]
    assert residency.active_id() is None
    assert residency.release_evictable("next") is True
    assert events == ["release rewriter", "release first"]
    assert residency.release_evictable("next") is True
    assert events == ["release rewriter", "release first", "release second"]
    assert residency.release_evictable("next") is False


def test_release_largest_frees_the_loaded_model_with_the_most_credit():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("writer", "image", "next")},
        policy="boundary",
        boundary_gib=100.0,
        footprints={"writer": 8.2, "image": 34.0, "next": 68.5},
        credits={"writer": 8.2, "image": 34.0, "next": 68.5},
    )
    residency.claim("writer")
    residency.claim("image")

    assert residency.release_largest("next") is True

    assert events == ["release image"]
    assert residency.resident_ids() == ("writer",)


def test_release_largest_keeps_the_requested_model_active():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("writer", "image")},
        policy="boundary",
        boundary_gib=100.0,
        footprints={"writer": 8.2, "image": 34.0},
        credits={"writer": 8.2, "image": 34.0},
    )
    residency.claim("writer")
    residency.claim("image")

    assert residency.release_largest("image") is True

    assert events == ["release writer"]
    assert residency.active_id() == "image"


def test_release_largest_reports_when_no_other_model_is_loaded():
    events = []
    residency = InMemoryModelResidencyGateway(
        {"only": Runtime("only", events)},
        policy="boundary",
        boundary_gib=50.0,
        footprints={"only": 10.0},
        credits={"only": 10.0},
    )
    residency.claim("only")

    assert residency.release_largest("only") is False


def test_the_base_gateway_releases_nothing_for_room():
    from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway

    residency = InMemoryModelResidencyGateway({}, policy="boundary", boundary_gib=1.0)

    assert ModelResidencyGateway.release_largest(residency, "model") is False


def test_a_model_released_for_a_request_is_no_longer_counted_as_reclaimable():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("first", "second", "next")},
        policy="boundary",
        boundary_gib=15.0,
        footprints={"first": 5.0, "second": 5.0, "next": 10.0},
        credits={"first": 4.0, "second": 4.0},
    )
    residency.claim("first")
    residency.claim("second")
    assert residency.reclaimable_gib("next") == 4.0
    assert residency.evictable_gib("next") == 6.0

    assert residency.release_evictable("next") is True

    assert residency.resident_ids() == ("second",)
    assert residency.reclaimable_gib("next") == 0.0
    assert residency.evictable_gib("next") == 5.0


def test_a_release_for_a_request_never_frees_the_model_that_request_will_use():
    events = []
    residency = boundary(events, {"model": 10.0})
    residency.claim("model")

    assert residency.release_evictable("model") is False
    assert events == []


def test_evictable_memory_counts_budgets_and_leaves_out_the_requests_own_model():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("first", "second", "model")},
        policy="boundary",
        boundary_gib=100.0,
        footprints={"first": 10.0, "second": 20.0, "model": 5.0},
        credits={"first": 1.0, "second": 2.0, "model": 3.0},
    )
    residency.claim("first")
    residency.claim("second")
    residency.claim("model")

    assert residency.evictable_gib("model") == 30.0


def test_evictable_memory_subtracts_the_credit_the_claim_plan_already_frees():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("first", "second", "next")},
        policy="boundary",
        boundary_gib=35.0,
        footprints={"first": 10.0, "second": 20.0, "next": 10.0},
        credits={"first": 1.0, "second": 2.0, "next": 3.0},
    )
    residency.claim("first")
    residency.claim("second")

    assert residency.reclaimable_gib("next") == 1.0
    assert residency.evictable_gib("next") == 9.0 + 20.0
    assert residency.resident_ids() == ("first", "second")


def test_evictable_memory_is_unknown_when_a_release_cannot_be_bounded():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("known", "unknown", "next")},
        policy="immediate",
        footprints={"known": 10.0},
    )
    residency.claim("known")
    residency.claim("unknown")

    assert residency.resident_ids() == ("unknown",)
    assert residency.evictable_gib("next") is None


def test_the_boundary_budgets_the_footprint_and_admission_credits_the_lower_bound():
    events = []
    residency = boundary(
        events,
        {"yue": 10.3, "other": 10.0},
        boundary_gib=15.0,
        credits={"yue": 7.2, "other": 10.0},
    )
    residency.claim("yue")

    assert residency.resident_gib("yue") == 7.2
    assert residency.reclaimable_gib("other") == 7.2
    # The budget is 10.3, so 10.3 + 10.0 passes the 15 GiB boundary and the claim frees yue.
    assert residency.claim("other") == ("yue",)
    assert residency.resident_ids() == ("other",)


def test_the_boundary_keeps_models_by_the_footprint_not_the_credit():
    events = []
    residency = boundary(
        events,
        {"a": 10.0, "b": 10.0, "c": 10.0},
        boundary_gib=25.0,
        credits={"a": 1.0, "b": 1.0, "c": 1.0},
    )
    residency.claim("a")
    residency.claim("b")

    assert residency.resident_ids() == ("a", "b")
    # The credits sum to 2, but the 10 GiB bills put a + b + c over the 25 GiB boundary.
    assert residency.claim("c") == ("a",)


def test_an_expendable_model_credits_the_lower_bound():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("model", "rewriter", "other")},
        policy="boundary",
        boundary_gib=50.0,
        footprints={"model": 10.0, "rewriter": 22.5, "other": 10.0},
        credits={"model": 10.0, "rewriter": 21.1, "other": 10.0},
        expendable=("rewriter",),
    )
    residency.claim("model")
    residency.claim("rewriter")

    assert residency.expendable_gib("other") == 21.1


def test_claiming_the_same_model_keeps_it_resident():
    events = []
    residency = gateway(events, ("image",))
    residency.claim("image")

    freed = residency.claim("image")

    assert events == []
    assert freed == ()
    assert residency.resident_ids() == ("image",)


def test_select_frees_the_previous_model_under_an_immediate_policy():
    events = []
    residency = gateway(events, ("image", "video"))
    residency.claim("image")

    residency.select("video")

    assert events == ["release image"]
    assert residency.active_id() == "video"
    assert residency.resident_ids() == ()


def test_releasing_an_idle_model_is_safe():
    events = []
    residency = gateway(events, ("image",))

    residency.release()
    residency.release_active()
    residency.release_idle()
    residency.claim("image")
    residency.release()

    assert events == ["release image"]
    assert residency.active_id() is None


def test_a_model_outside_the_registry_is_refused():
    residency = InMemoryModelResidencyGateway({})

    with pytest.raises(UnknownBackend, match="no runtime registered as missing"):
        residency.select("missing")
    with pytest.raises(UnknownBackend, match="no runtime registered as missing"):
        residency.claim("missing")


def test_a_boundary_policy_keeps_models_that_fit_together():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0})

    residency.claim("small")
    freed = residency.claim("other")

    assert events == []
    assert freed == ()
    assert residency.resident_ids() == ("small", "other")


def test_a_loaded_model_reports_the_footprint_it_holds_and_frees_it_on_release():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0})
    residency.claim("small")

    assert residency.resident_gib("small") == 10.0
    assert residency.resident_gib("other") == 0.0

    residency.release()

    assert residency.resident_gib("small") == 0.0


def test_a_model_loaded_without_a_declared_footprint_reports_none():
    events = []
    residency = gateway(events, ("image",))
    residency.claim("image")

    assert residency.resident_gib("image") == 0.0


def test_a_boundary_policy_frees_the_oldest_model_first_until_the_new_one_fits():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0, "large": 45.0})

    residency.claim("small")
    residency.claim("other")
    freed = residency.claim("large")

    assert events == ["release small", "release other"]
    assert freed == ("small", "other")
    assert residency.resident_ids() == ("large",)


def test_a_resident_model_keeps_its_place_in_the_fifo_order():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0, "large": 45.0})

    residency.claim("small")
    residency.claim("other")
    residency.claim("small")
    freed = residency.claim("large")

    assert freed == ("small", "other")
    assert events == ["release small", "release other"]


def test_a_model_with_no_footprint_frees_every_resident_model_and_is_not_kept():
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("small", "unknown")},
        policy="boundary",
        boundary_gib=50.0,
        footprints={"small": 10.0},
    )

    residency.claim("small")
    freed = residency.claim("unknown")

    assert freed == ("small",)
    assert events == ["release small"]
    assert residency.resident_ids() == ()


def test_a_model_larger_than_the_boundary_evicts_the_others_and_still_runs():
    events = []
    residency = boundary(events, {"small": 10.0, "huge": 80.0})

    residency.claim("small")
    freed = residency.claim("huge")

    assert freed == ("small",)
    assert residency.resident_ids() == ("huge",)


def test_a_large_mixed_h3_edit_then_another_model_frees_the_mixed_build():
    # The DGX Spark's 84% boundary is 102.2 GiB. The mixed H3-Image build holds 92.1 to 93.6
    # after any edit, four references at 2048 included; its budget is 95.2 and its credit 92.1.
    events = []
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in ("qwen", "h3_mixed")},
        policy="boundary",
        boundary_gib=102.2,
        footprints={"qwen": 34.0, "h3_mixed": 95.2},
        credits={"qwen": 34.0, "h3_mixed": 92.1},
    )
    residency.claim("qwen")

    assert residency.claim("h3_mixed") == ("qwen",)
    assert residency.resident_ids() == ("h3_mixed",)
    # The claim for qwen frees the mixed build, so only its budget above the credit is extra.
    assert residency.evictable_gib("qwen") == pytest.approx(95.2 - 92.1)
    assert residency.claim("qwen") == ("h3_mixed",)
    assert events == ["release qwen", "release h3_mixed"]
    assert residency.resident_ids() == ("qwen",)


def test_select_keeps_every_model_under_a_boundary_policy():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0})

    residency.claim("small")
    residency.select("other")

    assert events == []
    assert residency.resident_ids() == ("small",)
    assert residency.active_id() == "other"


def test_leaving_a_workspace_keeps_the_models_under_a_boundary_policy():
    events = []
    residency = boundary(events, {"small": 10.0})
    residency.claim("small")

    residency.release_idle()

    assert events == []
    assert residency.resident_ids() == ("small",)


def test_an_explicit_release_frees_every_model_under_a_boundary_policy():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0})
    residency.claim("small")
    residency.claim("other")

    residency.release()

    assert events == ["release small", "release other"]
    assert residency.resident_ids() == ()
    assert residency.active_id() is None


def test_releasing_the_active_model_keeps_the_other_residents():
    events = []
    residency = boundary(events, {"small": 10.0, "other": 20.0})
    residency.claim("small")
    residency.claim("other")

    residency.release_active()

    assert events == ["release other"]
    assert residency.resident_ids() == ("small",)


def test_a_boundary_policy_needs_a_boundary_value():
    with pytest.raises(ValueError, match="needs a boundary in GiB"):
        InMemoryModelResidencyGateway({"image": Runtime("image", [])}, policy="boundary")


def test_an_unknown_policy_is_refused():
    with pytest.raises(ValueError, match="unknown memory policy"):
        InMemoryModelResidencyGateway({"image": Runtime("image", [])}, policy="lazy")


def test_status_reports_the_policy_boundary_and_resident_models():
    residency = boundary([], {"small": 10.0})
    residency.claim("small")

    assert residency.status() == {"policy": "boundary", "boundary_gib": 50.0, "resident": ["small"]}


def test_a_reader_does_not_wait_for_a_model_to_be_freed():
    """The phone's heartbeat reads this gateway while a workspace switch frees a model.
    A free that takes seconds must not hold the reader with it."""
    freed = threading.Event()
    started_release = threading.Event()

    class SlowRuntime(ModelLifecycleGateway):
        def load(self) -> None:
            pass

        def release(self) -> None:
            started_release.set()
            freed.wait(5)

    residency = InMemoryModelResidencyGateway({"slow": SlowRuntime()}, policy="immediate")
    residency.claim("slow")
    worker = threading.Thread(target=residency.release)
    worker.start()
    assert started_release.wait(2)

    began = time.monotonic()
    assert residency.status()["resident"] == []
    assert residency.active_id() is None
    assert time.monotonic() - began < 0.5

    freed.set()
    worker.join(5)


def test_a_model_that_will_not_free_stays_recorded():
    """A failed free leaves the model in memory, so the next claim has to free it before
    it loads another one beside it."""

    class StuckRuntime(ModelLifecycleGateway):
        def load(self) -> None:
            pass

        def release(self) -> None:
            raise RuntimeError("the runtime will not free")

    residency = InMemoryModelResidencyGateway({"stuck": StuckRuntime()}, policy="immediate")
    residency.claim("stuck")

    with pytest.raises(RuntimeError, match="will not free"):
        residency.release()

    assert residency.resident_ids() == ("stuck",)
    assert residency.active_id() is None


def test_a_release_for_a_request_that_fails_keeps_the_model_recorded():
    class StuckRuntime(ModelLifecycleGateway):
        def load(self) -> None:
            pass

        def release(self) -> None:
            raise RuntimeError("the runtime will not free")

    residency = InMemoryModelResidencyGateway(
        {"stuck": StuckRuntime(), "other": Runtime("other", []), "next": Runtime("next", [])},
        policy="boundary",
        boundary_gib=100.0,
        footprints={"stuck": 10.0, "other": 10.0, "next": 10.0},
        credits={"stuck": 10.0, "other": 10.0, "next": 10.0},
    )
    residency.claim("stuck")
    residency.claim("other")

    with pytest.raises(RuntimeError, match="will not free"):
        residency.release_evictable("next")

    assert residency.resident_ids() == ("stuck", "other")
    assert residency.active_id() == "other"
    with pytest.raises(RuntimeError, match="will not free"):
        residency.release_evictable("next")
    assert residency.resident_ids() == ("stuck", "other")


def test_reclaimable_memory_under_immediate_is_every_other_loaded_model():
    residency = InMemoryModelResidencyGateway(
        {name: Runtime(name, []) for name in ("ltx", "qwen")},
        footprints={"ltx": 78.6, "qwen": 30.0},
        credits={"ltx": 78.6, "qwen": 30.0},
    )
    residency.claim("ltx")

    assert residency.reclaimable_gib("qwen") == 78.6
    assert residency.reclaimable_gib("ltx") == 0.0
    assert residency.resident_ids() == ("ltx",)


@pytest.mark.parametrize(
    ("claimed", "expected"),
    (("small", 0.0), ("big", 30.0), ("huge", 40.0), ("unmeasured", 40.0), ("image", 0.0)),
)
def test_reclaimable_memory_under_boundary_is_what_the_claim_would_free(claimed, expected):
    """The dry reading has to match the real claim, or admission credits memory that stays
    taken."""
    footprints = {"image": 30.0, "voice": 10.0, "small": 5.0, "big": 35.0, "huge": 60.0}
    residency = boundary([], footprints)
    residency._backends["unmeasured"] = Runtime("unmeasured", [])
    residency.claim("image")
    residency.claim("voice")

    assert residency.reclaimable_gib(claimed) == expected
    assert residency.resident_ids() == ("image", "voice")
    freed = residency.claim(claimed)
    assert sum(footprints.get(name, 0.0) for name in freed) == expected


def test_a_residency_that_keeps_no_other_model_has_nothing_to_reclaim():
    from tests.support.fakes import FakeModelResidencyGateway

    residency = FakeModelResidencyGateway()

    assert residency.reclaimable_gib("any") == 0.0
    assert residency.evictable_gib("any") == 0.0
    assert residency.release_evictable("any") is False


class FailingRelease(Runtime):
    """Fails its first release, as an engine that is slow to stop can."""

    failed = False

    def release(self):
        super().release()
        if not self.failed:
            self.failed = True
            raise RuntimeError("release failed")


def credit_then_claim(residency, backend_id, footprints):
    credit = residency.reclaimable_gib(backend_id)
    freed = residency.claim(backend_id)
    return credit, sum(footprints.get(name, 0.0) for name in freed)


def test_a_kept_model_with_no_footprint_is_not_credited_for_others_it_keeps():
    """A failed release can leave an unmeasured model kept. Claiming it again frees nothing,
    so the model loaded beside it is not free memory for that run."""
    footprints = {"image": 30.0, "voice": 10.0}
    runtimes = {name: Runtime(name, []) for name in footprints}
    runtimes["odd"] = FailingRelease("odd", [])
    residency = InMemoryModelResidencyGateway(runtimes, policy="boundary", boundary_gib=50.0, footprints=footprints)
    residency.claim("image")
    residency.claim("odd")
    with pytest.raises(RuntimeError):
        residency.claim("voice")
    residency.claim("image")

    assert credit_then_claim(residency, "odd", footprints) == (0.0, 0.0)


@pytest.mark.parametrize("policy", ("immediate", "boundary"))
def test_an_owned_model_that_a_failed_release_left_behind_is_credited(policy):
    footprints = {"image": 30.0, "voice": 10.0}
    runtimes = {"image": FailingRelease("image", []), "voice": Runtime("voice", [])}
    options: dict[str, Any] = {"boundary_gib": 35.0} if policy == "boundary" else {}
    residency = InMemoryModelResidencyGateway(
        runtimes, policy=policy, footprints=footprints, credits=footprints, **options
    )
    residency.claim("image")
    with pytest.raises(RuntimeError):
        residency.release_active()

    credit, freed = credit_then_claim(residency, "voice", footprints)
    assert credit == freed == 30.0


def keeping(events, footprints, boundary_gib=50.0, free_gib=100.0, expendable=("pen",)):
    return InMemoryModelResidencyGateway(
        {name: Runtime(name, events) for name in footprints},
        policy="boundary",
        boundary_gib=boundary_gib,
        footprints=footprints,
        credits=footprints,
        expendable=expendable,
        free_gib=lambda: free_gib,
    )


def test_a_model_is_admitted_beside_the_resident_ones_without_freeing_any():
    events = []
    residency = keeping(events, {"image": 30.0, "pen": 20.0})
    residency.claim("image")

    assert residency.admit("pen") is True

    assert events == []
    assert residency.resident_ids() == ("image", "pen")
    assert residency.holds("pen") and residency.holds("image")


def test_a_model_past_the_boundary_is_refused_and_frees_nothing():
    events = []
    residency = keeping(events, {"image": 31.0, "pen": 20.0})
    residency.claim("image")

    assert residency.admit("pen") is False

    assert events == []
    assert residency.resident_ids() == ("image",)
    assert not residency.holds("pen")


def test_a_model_the_machine_has_no_room_for_is_refused_inside_the_boundary():
    """Another program on the machine takes memory the studio's own count cannot see."""
    events = []
    residency = keeping(events, {"image": 10.0, "pen": 20.0}, free_gib=19.0)
    residency.claim("image")

    assert residency.admit("pen") is False
    assert residency.resident_ids() == ("image",)


def test_a_resident_model_is_admitted_again_without_asking_for_memory():
    events = []
    residency = keeping(events, {"pen": 20.0}, free_gib=0.0)
    residency._resident.append("pen")

    assert residency.admit("pen") is True
    assert residency.resident_ids() == ("pen",)


def test_admitting_leaves_the_active_model_alone():
    events = []
    residency = keeping(events, {"image": 30.0, "pen": 20.0})
    residency.claim("image")
    residency.admit("pen")

    residency.release_active()

    assert events == ["release image"]
    assert residency.resident_ids() == ("pen",)


def test_only_a_boundary_with_a_footprint_can_keep_a_model():
    events = []
    assert keeping(events, {"pen": 20.0}).can_keep("pen") is True
    assert keeping(events, {"image": 30.0}).can_keep("pen") is False
    immediate = InMemoryModelResidencyGateway(
        {"pen": Runtime("pen", events)}, footprints={"pen": 20.0}, free_gib=lambda: 100.0
    )
    assert immediate.can_keep("pen") is False
    assert immediate.admit("pen") is False


def test_a_claim_frees_an_expendable_model_before_an_older_one():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0, "video": 20.0})
    residency.claim("image")
    residency.admit("pen")

    residency.claim("video")

    assert events == ["release pen"]
    assert residency.resident_ids() == ("image", "video")


def test_the_reclaimable_memory_counts_the_expendable_model_first():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0, "video": 20.0})
    residency.claim("image")
    residency.admit("pen")

    assert residency.reclaimable_gib("video") == 20.0
    assert residency.resident_ids() == ("image", "pen")


def test_free_releases_one_model_and_forgets_it():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0})
    residency.claim("image")
    residency.admit("pen")

    residency.free("pen")
    residency.free("pen")

    assert events == ["release pen"]
    assert residency.resident_ids() == ("image",)
    assert residency.active_id() == "image"


def test_release_frees_an_admitted_model_too():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0})
    residency.claim("image")
    residency.admit("pen")

    residency.release()

    assert sorted(events) == ["release image", "release pen"]
    assert residency.resident_ids() == ()


def test_an_admitted_model_that_cannot_be_checked_is_refused():
    events = []
    residency = keeping(events, {"pen": 20.0})
    with pytest.raises(UnknownBackend):
        residency.admit("ghost")


def test_rewriter_headroom_excludes_models_the_claim_already_frees():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0, "video": 20.0}, boundary_gib=70)
    residency.claim("image")
    assert residency.admit("pen")

    assert residency.expendable_gib("image") == 20
    assert residency.expendable_gib("video") == 20
    assert residency.release_expendable("image") is True
    assert residency.resident_ids() == ("image",)
    assert residency.release_expendable("image") is False
    assert events == ["release pen"]


def test_rewriter_headroom_does_not_count_a_pending_claim_twice():
    events = []
    residency = keeping(events, {"image": 25.0, "pen": 20.0, "video": 20.0}, boundary_gib=50)
    residency.claim("image")
    assert residency.admit("pen")

    assert residency.reclaimable_gib("video") == 20
    assert residency.expendable_gib("video") == 0
    assert residency.release_expendable("video") is False
    assert events == []
