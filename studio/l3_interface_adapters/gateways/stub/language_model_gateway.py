"""StubLanguageModelGateway: the stub server's language model. No weights, no GPU."""

from collections.abc import Callable

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway


class StubLanguageModelGateway(LanguageModelGateway):
    """Keeps the model's declared capabilities, so the stub refuses what the real model
    refuses, and answers with the request it was given, so a check can read it back."""

    def __init__(self, capabilities: LanguageCapabilities):
        self._capabilities = capabilities
        self._loaded = False

    def capabilities(self) -> LanguageCapabilities:
        return self._capabilities

    def is_loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        self._loaded = True

    def release(self) -> None:
        self._loaded = False

    def generate(
        self,
        system: str,
        user: str,
        images: tuple[ReferenceImage, ...],
        max_tokens: int,
        should_stop: Callable[[], bool],
    ) -> LanguageReply:
        if should_stop():
            raise Cancelled("stopped while writing the prompt")
        self._loaded = True
        task = "REFINE" if "TASK: REFINE" in system else "ENHANCE"
        text = f"[stub {self._capabilities.backend_id} {task}, {len(images)} picture(s)]\n{user}"
        if task == "REFINE":
            # A real model ends a Refine answer with its own account of the change.
            text += "\nCHANGE: The stub changed nothing."
        return LanguageReply(
            text=text,
            prompt_tokens=len(system.split()) + len(user.split()),
            generated_tokens=len(text.split()),
            prefill_seconds=0.0,
            generate_seconds=0.0,
        )
