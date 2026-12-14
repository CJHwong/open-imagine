from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import ModelNotReady
from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.model_readiness_gate import ReadyModelResidency, ReadyPromptRewriter


class Readiness(ModelReadinessGateway):
    def __init__(self, ready=(), setups=None):
        self.ready = set(ready)
        self.setups = setups or {}

    def readiness(self, backend_id):
        state = READY if backend_id in self.ready else MISSING
        return ModelReadiness(backend_id, state, setup=self.setups.get(backend_id, ""))

    def mark_prepared(self, backend_id):
        self.ready.add(backend_id)

    def mark_unprepared(self, backend_id):
        self.ready.discard(backend_id)

    def mark_unfinished(self, backend_id):
        self.ready.discard(backend_id)


class Residency(ModelResidencyGateway):
    def __init__(self):
        self.calls = []

    def resident_gib(self, backend_id):
        self.calls.append(("resident_gib", backend_id))
        return 2.5

    def select(self, backend_id):
        self.calls.append(("select", backend_id))

    def claim(self, backend_id):
        self.calls.append(("claim", backend_id))
        return ("freed",)

    def release_active(self):
        self.calls.append(("release_active",))

    def release_idle(self):
        self.calls.append(("release_idle",))

    def release(self):
        self.calls.append(("release",))

    def can_keep(self, backend_id):
        self.calls.append(("can_keep", backend_id))
        return True

    def admit(self, backend_id):
        self.calls.append(("admit", backend_id))
        return True

    def holds(self, backend_id):
        self.calls.append(("holds", backend_id))
        return True

    def free(self, backend_id):
        self.calls.append(("free", backend_id))

    def evictable_gib(self, backend_id):
        self.calls.append(("evictable_gib", backend_id))
        return 7.5

    def release_evictable(self, backend_id):
        self.calls.append(("release_evictable", backend_id))
        return True

    def release_largest(self, backend_id):
        self.calls.append(("release_largest", backend_id))
        return True


def test_a_run_on_a_prepared_model_claims_it():
    inner = Residency()

    assert ReadyModelResidency(inner, Readiness({"qwen"})).claim("qwen") == ("freed",)
    assert inner.calls == [("claim", "qwen")]


def test_a_run_on_a_model_that_is_not_prepared_is_refused_before_anything_loads():
    inner = Residency()

    with pytest.raises(ModelNotReady, match=r"qwen is not downloaded yet.*\"kind\": \"prepare\".*--prepare") as refused:
        ReadyModelResidency(inner, Readiness()).claim("qwen")

    assert refused.value.backend_id == "qwen"
    assert inner.calls == []


def test_a_model_whose_weights_a_prepare_cannot_fetch_names_its_setup_and_not_a_prepare():
    inner = Residency()
    readiness = Readiness(setups={"h3": 'Install them as "Install the pack" says.'})

    with pytest.raises(ModelNotReady) as refused:
        ReadyModelResidency(inner, readiness).claim("h3")

    assert str(refused.value) == (
        'h3 is not installed, and a prepare does not fetch its weights. Install them as "Install the pack" says.'
    )
    # The page still prepares it and sends the run again: a prepare builds its engine environment.
    assert refused.value.backend_id == "h3"
    assert inner.calls == []


def test_everything_else_passes_straight_through():
    inner = Residency()
    gated = ReadyModelResidency(inner, Readiness())

    assert gated.resident_gib("a") == 2.5
    gated.select("a")
    gated.release_active()
    gated.release_idle()
    gated.release()
    assert gated.evictable_gib("a") == 7.5
    assert gated.release_evictable("a") is True
    assert gated.release_largest("a") is True
    assert gated.warm_release_gib("a") == 0.0

    assert inner.calls == [
        ("resident_gib", "a"),
        ("select", "a"),
        ("release_active",),
        ("release_idle",),
        ("release",),
        ("evictable_gib", "a"),
        ("release_evictable", "a"),
        ("release_largest", "a"),
    ]


def test_a_rewrite_for_a_prepared_model_reaches_its_rewriter():
    inner = Mock()
    inner.rewrite.return_value = "longer"
    gated = ReadyPromptRewriter(inner, Readiness({"qwen"}), lambda: "qwen")

    assert gated.rewrite("a cat", "generate", (), "writing", "stop") == "longer"
    inner.rewrite.assert_called_once_with("a cat", "generate", (), "writing", "stop")


def test_a_rewrite_for_the_active_model_that_is_not_prepared_is_refused():
    inner = Mock()
    active = iter(["qwen", "h3"])
    gated = ReadyPromptRewriter(inner, Readiness({"qwen"}), lambda: next(active))

    gated.rewrite("a", "generate", (), None, None)
    with pytest.raises(ModelNotReady, match="h3"):
        gated.rewrite("a", "generate", (), None, None)

    assert inner.rewrite.call_count == 1


def test_the_rewriter_gate_passes_its_other_calls_through():
    inner = Mock()
    inner.modes.return_value = ("generate",)
    gated = ReadyPromptRewriter(inner, Readiness(), lambda: "qwen")

    assert gated.modes() == ("generate",)
    gated.release()
    gated.prepare()

    inner.release.assert_called_once_with()
    inner.prepare.assert_called_once_with()


def test_the_model_a_rewriter_runs_inside_passes_through_the_gate():
    """Without it the rewrite use case reads None and frees every model, the video child the
    LTX-2.5 enhancer runs in included: a rewrite after a clip then reloaded 80 GB."""
    inner = Mock()
    inner.resident_in.return_value = "ltx_2_5"
    assert ReadyPromptRewriter(inner, Mock(), lambda: "ltx_2_5").resident_in() == "ltx_2_5"


def test_the_gate_passes_the_keeping_calls_through():
    inner = Residency()
    gate = ReadyModelResidency(inner, Readiness(set()))

    assert gate.can_keep("pen") and gate.admit("pen") and gate.holds("pen")
    gate.free("pen")
    assert gate.reclaimable_gib("pen") == 0.0

    assert inner.calls == [("can_keep", "pen"), ("admit", "pen"), ("holds", "pen"), ("free", "pen")]
