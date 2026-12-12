from abc import abstractmethod
from collections.abc import Callable

from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway


class LanguageModelGateway(ModelLifecycleGateway):
    """One language model that writes prompts. The studio holds it like any other model:
    it loads on the first request, takes the shared model-memory slot, and a run of another
    model frees it.

    The gateway fixes its identity. It applies no prompt rules of its own: the caller sends
    the whole system text, the target model's guide included.
    """

    @abstractmethod
    def capabilities(self) -> LanguageCapabilities: ...

    @abstractmethod
    def is_loaded(self) -> bool:
        """True when the weights are resident, so the next request is a warm start."""

    @abstractmethod
    def generate(
        self,
        system: str,
        user: str,
        images: tuple[ReferenceImage, ...],
        max_tokens: int,
        should_stop: Callable[[], bool],
    ) -> LanguageReply:
        """Answer `user` under `system`. `images` go to the model's own vision input; the
        caller sends them only to a model whose capabilities read images. Read
        `should_stop` between tokens and raise `Cancelled` when it is true."""
