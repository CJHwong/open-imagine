"""Prepare one model's whole selection: its engine and its prompt rewriter.

A first load downloads the weights, builds any pack and compiles kernels for this
machine. A run never does that, so this is where it happens: as an operation of its own,
holding the GPU like a run, and recorded once it has proved every file is present.
"""

import threading
from collections.abc import Callable, Mapping

from studio.l1_entities.errors import BackendBusy, Cancelled, UnknownBackend
from studio.l1_entities.model_readiness import ModelReadiness
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.prepare_interrupt_gateway import PrepareInterruptGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway

ENGINE = "engine"
REWRITER = "rewriter"
# How often the watch reads the Cancel flag while a load blocks.
WATCH_SECONDS = 0.25


class PrepareModelUseCase:
    """Load the engine, free it, then load the rewriter, and record the model as ready.

    The engine and its rewriter do not fit in memory together, so the engine goes before
    the rewriter loads. A load is one blocking call, so a watch reads the Cancel flag while
    it runs and has the interrupt stop what the load started, such as a 60 GB download.
    The model is marked unfinished before the first load and only a finished prepare clears
    the mark, because the files a stopped download left can look complete.
    """

    def __init__(
        self,
        engine_lock: threading.Lock,
        residency: ModelResidencyGateway,
        models: Mapping[str, ModelLifecycleGateway],
        rewriters: Mapping[str, PromptRewriterGateway],
        readiness: ModelReadinessGateway,
        interrupt: PrepareInterruptGateway,
        watch_seconds: float = WATCH_SECONDS,
        rewriter_slot: Callable[[str], str | None] = lambda backend_id: None,
    ):
        self._engine_lock = engine_lock
        self._residency = residency
        self._models = models
        self._rewriters = rewriters
        # The residency's name for a backend's kept rewriter, or None when it keeps none.
        self._rewriter_slot = rewriter_slot
        self._readiness = readiness
        self._interrupt = interrupt
        self._watch_seconds = watch_seconds

    def execute(
        self,
        backend_id: str,
        on_stage: Callable[[str], None] = lambda stage: None,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> ModelReadiness:
        model = self._models.get(backend_id)
        if model is None:
            raise UnknownBackend(f"No model is offered under the id {backend_id!r}.")
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy("The model is busy. Wait for it, or cancel the active operation.", "model.busy")
        try:
            self._stop_if_asked(should_stop)
            self._readiness.mark_unfinished(backend_id)
            try:
                self._watched(backend_id, model, on_stage, should_stop)
            except Exception:
                self._stop_if_asked(should_stop)  # a load the stop killed fails; the stop is the reason
                raise
            self._readiness.mark_prepared(backend_id)
            return self._readiness.readiness(backend_id)
        finally:
            self._engine_lock.release()

    def _watched(self, backend_id, model, on_stage, should_stop) -> None:
        ended = threading.Event()

        def watch() -> None:
            while not ended.wait(self._watch_seconds):
                if should_stop():
                    self._interrupt.interrupt()
                    return

        self._interrupt.open()
        watcher = threading.Thread(target=watch, name=f"prepare-watch-{backend_id}", daemon=True)
        watcher.start()
        try:
            self._load(backend_id, model, on_stage, should_stop)
        finally:
            ended.set()
            watcher.join()
            self._interrupt.close()

    def _load(self, backend_id, model, on_stage, should_stop) -> None:
        on_stage(ENGINE)
        self._residency.claim(backend_id)
        try:
            model.prepare()
        finally:
            self._residency.release_active()
        rewriter = self._rewriters.get(backend_id)
        if rewriter is not None:
            self._stop_if_asked(should_stop)
            on_stage(REWRITER)
            # Preparing stops the rewriter's process, so a kept copy must leave the count first.
            slot = self._rewriter_slot(backend_id)
            if slot is not None:
                self._residency.free(slot)
            rewriter.prepare()

    @staticmethod
    def _stop_if_asked(should_stop: Callable[[], bool]) -> None:
        if should_stop():
            raise Cancelled("The prepare was cancelled.")
