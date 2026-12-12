from abc import ABC, abstractmethod

from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway


class LanguageModelCatalogGateway(ABC):
    """The language models this studio offers, and the one selected for requests that name
    none."""

    @abstractmethod
    def ids(self) -> tuple[str, ...]: ...

    @abstractmethod
    def get(self, backend_id: str) -> LanguageModelGateway:
        """Raise `UnknownBackend` for an id the studio does not offer."""

    @abstractmethod
    def active_id(self) -> str:
        """The selected model, or "" when the studio offers none."""

    @abstractmethod
    def select(self, backend_id: str) -> None: ...
