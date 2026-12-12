import threading
import time
from typing import Any, cast

import pytest

from studio.l1_entities.errors import BackendBusy, Cancelled, UnknownBackend
from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l2_use_cases.boundaries.prepare_interrupt_gateway import PrepareInterruptGateway
from studio.l2_use_cases.prepare_model_use_case import ENGINE, REWRITER, PrepareModelUseCase


class Model(ModelLifecycleGateway):
    def __init__(self, log, failure=None):
        self._log = log
        self._failure = failure

    def load(self):
        self._log.append("load")
        if self._failure:
            raise self._failure

    def release(self):
        self._log.append("release")

    def prepare(self):
        self._log.append("prepare")
        self.load()


class Rewriter:
    def __init__(self, log):
        self._log = log

    def prepare(self):
        self._log.append("rewriter")


class Residency:
    def __init__(self, log):
        self._log = log

    def claim(self, backend_id):
        self._log.append(f"claim {backend_id}")

    def release_active(self):
        self._log.append("release_active")

    def free(self, backend_id):
        self._log.append(f"free {backend_id}")


class Readiness(ModelReadinessGateway):
    def __init__(self, log):
        self._log = log
        self.ready = set()

    def readiness(self, backend_id):
        return ModelReadiness(backend_id, READY if backend_id in self.ready else MISSING, 7)

    def mark_prepared(self, backend_id):
        self._log.append(f"mark {backend_id}")
        self.ready.add(backend_id)

    def mark_unprepared(self, backend_id):
        self.ready.discard(backend_id)

    def mark_unfinished(self, backend_id):
        self._log.append(f"unfinished {backend_id}")


class Interrupt(PrepareInterruptGateway):
    def __init__(self, log):
        self._log = log
        self.interrupted = threading.Event()

    def open(self):
        self._log.append("open")

    def interrupt(self):
        self._log.append("interrupt")
        self.interrupted.set()

    def close(self):
        self._log.append("close")


def build(log, model=None, rewriters=None, lock=None, interrupt=None, watch_seconds=60, rewriter_slot=None):
    return PrepareModelUseCase(
        lock or threading.Lock(),
        cast(Any, Residency(log)),
        {"qwen": model or Model(log)},
        cast(Any, {"qwen": Rewriter(log)} if rewriters is None else rewriters),
        Readiness(log),
        interrupt or Interrupt(log),
        watch_seconds=watch_seconds,
        **({"rewriter_slot": rewriter_slot} if rewriter_slot else {}),
    )


def test_the_engine_loads_and_goes_before_the_rewriter_and_the_model_is_recorded_ready():
    log, stages = [], []

    readiness = build(log).execute("qwen", stages.append)

    assert log == [
        "unfinished qwen",
        "open",
        "claim qwen",
        "prepare",
        "load",
        "release_active",
        "rewriter",
        "close",
        "mark qwen",
    ]
    assert stages == [ENGINE, REWRITER]
    assert readiness == ModelReadiness("qwen", READY, 7)


def test_a_kept_rewriter_leaves_the_residency_before_its_prepare_stops_it():
    log = []

    build(log, rewriter_slot=lambda backend_id: f"{backend_id}:rewriter").execute("qwen", lambda stage: None)

    assert log.index("free qwen:rewriter") == log.index("rewriter") - 1


def test_a_model_without_a_rewriter_is_recorded_after_its_engine():
    log = []

    build(log, rewriters={}).execute("qwen")

    assert log == ["unfinished qwen", "open", "claim qwen", "prepare", "load", "release_active", "close", "mark qwen"]


def test_a_failed_load_frees_the_engine_and_marks_the_model_unfinished():
    log = []

    with pytest.raises(RuntimeError, match="no network"):
        build(log, model=Model(log, RuntimeError("no network"))).execute("qwen")

    assert log == ["unfinished qwen", "open", "claim qwen", "prepare", "load", "release_active", "close"]


def test_a_stop_before_the_engine_loads_nothing():
    log = []

    with pytest.raises(Cancelled):
        build(log).execute("qwen", should_stop=lambda: True)

    assert log == []


def test_a_stop_after_the_engine_skips_the_rewriter_and_marks_the_model_unfinished():
    log = []
    asked = iter([False, True, True])

    with pytest.raises(Cancelled):
        build(log).execute("qwen", should_stop=lambda: next(asked))

    assert log == ["unfinished qwen", "open", "claim qwen", "prepare", "load", "release_active", "close"]


class Download(ModelLifecycleGateway):
    """A load that blocks, like a download, until the interrupt kills it."""

    def __init__(self, interrupt, started):
        self._interrupt = interrupt
        self._started = started

    def load(self):
        self._started.set()
        if not self._interrupt.interrupted.wait(5):
            raise AssertionError("the watch never interrupted the load")
        raise RuntimeError("Could not download Qwen/Qwen-Image-2.1: killed")

    def release(self):
        pass


def test_a_stop_during_a_load_interrupts_it_and_the_prepare_ends_cancelled():
    log = []
    interrupt = Interrupt(log)
    started = threading.Event()
    use_case = build(log, model=Download(interrupt, started), interrupt=interrupt, watch_seconds=0.01)

    with pytest.raises(Cancelled):
        use_case.execute("qwen", should_stop=started.is_set)

    assert log == ["unfinished qwen", "open", "claim qwen", "interrupt", "release_active", "close"]


def test_a_load_that_ends_before_any_stop_leaves_nothing_interrupted():
    log = []

    build(log, watch_seconds=0.001).execute("qwen")

    assert "interrupt" not in log


def test_an_unknown_model_is_refused():
    with pytest.raises(UnknownBackend, match="flux9"):
        build([]).execute("flux9")


def test_a_busy_engine_is_refused_and_its_lock_is_kept():
    lock = threading.Lock()
    lock.acquire()
    log = []

    with pytest.raises(BackendBusy):
        build(log, lock=lock).execute("qwen")

    assert log == []
    assert lock.locked()


def test_the_lock_is_given_back_after_a_failure():
    lock = threading.Lock()

    with pytest.raises(RuntimeError):
        build([], model=Model([], RuntimeError("x")), lock=lock).execute("qwen")

    assert not lock.locked()


class SlowModel(Model):
    def prepare(self):
        time.sleep(0.05)


def test_the_watch_keeps_reading_the_flag_while_a_load_runs():
    log, asked = [], []

    build(log, model=SlowModel(log), watch_seconds=0.002).execute("qwen", should_stop=lambda: asked.append(1) or False)

    assert len(asked) > 2
    assert "interrupt" not in log
