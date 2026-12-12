"""A prompt rewriter as the residency holds a model: it loads on its first rewrite."""

from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway


class RewriterLifecycle(ModelLifecycleGateway):
    def __init__(self, rewriter: PromptRewriterGateway):
        self._rewriter = rewriter

    def load(self) -> None:
        """Nothing to do: the rewrite loads its card, and only the rewrite knows which."""

    def release(self) -> None:
        self._rewriter.release()
