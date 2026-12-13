"""Select the language model for requests that name none, and describe what is offered."""

import threading
from dataclasses import dataclass

from studio.l1_entities.errors import BackendBusy, InvalidJob, UnknownBackend
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_profile import PromptProfile
from studio.l2_use_cases.boundaries.language_model_catalog_gateway import LanguageModelCatalogGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.operation_gateway import OperationGateway
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway


@dataclass(frozen=True)
class LanguageModelEntry:
    capabilities: LanguageCapabilities
    loaded: bool


@dataclass(frozen=True)
class PromptAssistantDescription:
    selected: str
    models: tuple[LanguageModelEntry, ...]
    profiles: tuple[PromptProfile, ...]


class SelectLanguageModelUseCase:
    def __init__(
        self,
        catalog: LanguageModelCatalogGateway,
        profiles: PromptProfileGateway,
        residency: ModelResidencyGateway,
        engine_lock: threading.Lock,
        operations: OperationGateway | None = None,
    ):
        self._catalog = catalog
        self._profiles = profiles
        self._residency = residency
        self._engine_lock = engine_lock
        self._operations = operations

    def describe(self) -> PromptAssistantDescription:
        return PromptAssistantDescription(
            selected=self._catalog.active_id(),
            models=tuple(
                LanguageModelEntry(model.capabilities(), model.is_loaded())
                for model in (self._catalog.get(one) for one in self._catalog.ids())
            ),
            profiles=self._profiles.profiles(),
        )

    def select(self, backend_id: str) -> PromptAssistantDescription:
        """Make `backend_id` the selected model and free the one it replaces, so a switch
        never holds two language models. The new one loads on its first request."""
        try:
            self._catalog.get(backend_id)
        except UnknownBackend:
            raise InvalidJob(
                f"No language model called {backend_id}. Offered: {', '.join(self._catalog.ids())}"
            ) from None
        if self._operations is None:
            return self._locked_select(backend_id)
        # A switch takes the same operation slot as a run. A queued or running operation
        # keeps it, and the switch answers 409 instead of taking the engine from it.
        result: list[PromptAssistantDescription] = []

        def action() -> None:
            result.append(self._locked_select(backend_id))

        self._operations.exclusive(action)
        return result[0]

    def _locked_select(self, backend_id: str) -> PromptAssistantDescription:
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy("The model is busy. Wait for it, or cancel the active operation.", "model.busy")
        try:
            previous = self._catalog.active_id()
            if previous != backend_id:
                self._residency.free(previous)
                # A model the residency owns but does not keep, as under a boundary policy
                # with no measured footprint, is not in its list, so free() leaves it loaded.
                if previous and self._catalog.get(previous).is_loaded():
                    self._catalog.get(previous).release()
                self._catalog.select(backend_id)
        finally:
            self._engine_lock.release()
        return self.describe()
