from abc import ABC, abstractmethod
from collections.abc import Callable

from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.prompt_rewrite import PromptRewrite


class PromptRewriterGateway(ABC):
    """One model that lengthens a prompt. Not an image backend, and not part of one.

    It is a second model. By default the caller frees the engines before it runs and
    frees it before an engine loads. Under the boundary memory policy, a rewriter with
    a measured footprint stays resident beside the engines in its own residency slot,
    and is refused when that slot does not fit.
    A rewriter that runs inside a model the studio holds names that model through
    `resident_in`, and the caller claims it instead. Every call runs on the GPU
    thread, like every other model call.

    An adapter keeps at most one model resident, because a mode maps to a model
    and the two do not both fit.
    """

    @abstractmethod
    def modes(self) -> tuple[str, ...]:
        """The modes this rewriter serves. An empty tuple hides the page's toggle."""

    @abstractmethod
    def rewrite(
        self,
        prompt: str,
        mode: str,
        references: tuple[ReferenceImage, ...],
        on_writing: Callable[[], None],
        should_stop: Callable[[], bool],
    ) -> PromptRewrite:
        """Lengthen `prompt` for `mode`. `references` are the pictures the run will carry.

        A marked run has no business sending its mask here: the mask is a
        technical picture, and the rewriter is asked about the scene. The caller
        decides what counts as a picture.

        `on_writing` is called once, when the weights are resident and the first
        segment is about to be written. The caller cannot tell a weight load from
        a decode by itself, so the adapter says which side of the load it is on.

        `should_stop` is read before that first segment and between segments, and
        a true answer raises `Cancelled`. So a stop lands within one segment, and
        never during the load, which is one blocking call.
        """

    @abstractmethod
    def release(self) -> None:
        """Free the model memory. The next rewrite brings it back."""

    def resident_in(self) -> str | None:
        """The backend whose resident model this rewriter runs inside, or None when the
        rewriter is a model of its own. Inside one, freeing the engines would unload the
        rewriter with them."""
        return None

    def prepare(self) -> None:  # noqa: B027  # a rewriter with nothing to fetch keeps this
        """Fetch and load each mode's weights once, then free them, so no rewrite downloads.

        A rewriter that has no weights of its own, or whose weights arrive with its engine,
        has nothing to do here.
        """
