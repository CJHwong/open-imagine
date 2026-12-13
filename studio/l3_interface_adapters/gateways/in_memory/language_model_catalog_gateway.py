"""InMemoryLanguageModelCatalogGateway: the offered language models and the selected one."""

import threading
from collections.abc import Mapping

from studio.l1_entities.errors import UnknownBackend
from studio.l2_use_cases.boundaries.language_model_catalog_gateway import LanguageModelCatalogGateway
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway


class InMemoryLanguageModelCatalogGateway(LanguageModelCatalogGateway):
    def __init__(self, models: Mapping[str, LanguageModelGateway], default_id: str = ""):
        self._models = dict(models)
        self._active = default_id if default_id in self._models else next(iter(self._models), "")
        self._lock = threading.Lock()

    def ids(self) -> tuple[str, ...]:
        return tuple(self._models)

    def get(self, backend_id: str) -> LanguageModelGateway:
        try:
            return self._models[backend_id]
        except KeyError:
            raise UnknownBackend(backend_id) from None

    def active_id(self) -> str:
        with self._lock:
            return self._active

    def select(self, backend_id: str) -> None:
        self.get(backend_id)
        with self._lock:
            self._active = backend_id
