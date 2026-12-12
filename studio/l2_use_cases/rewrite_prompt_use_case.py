"""Lengthen what is in the prompt box, beside the loaded models when memory allows.

The rewriter is a second model and it does not fit beside an image engine on a
64 GB machine, so there the engines go first and the run that follows loads one
back. The cost is one engine rebuild after a rewrite, 3.8s for mflux.

A boundary policy with a measured rewriter keeps both instead. On a DGX Spark the
rebuild cost 14.6 s on the Generate after each Rewrite, with 78 GiB still free. The
rewriter then stays loaded for the next press, and it is the first model a run frees
for room. A rewrite matters less than a run, so it never frees a model to get in: when
it does not fit beside the loaded ones, it is refused.

This use case also publishes the rewrite's phase, because the page draws its
button from it: a rewrite is worth cancelling, and the page can only offer that
while the model is writing rather than loading.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from studio.l1_entities.capabilities import Capabilities
from studio.l1_entities.errors import BackendBusy, Cancelled, InsufficientMemory, InvalidJob
from studio.l1_entities.image_job import ReferenceImage
from studio.l2_use_cases.boundaries.backend_catalog_gateway import BackendCatalogGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.boundaries.rewrite_progress_gateway import RewriteProgressGateway

# A rewriter suggests a shape as a ratio, and only a generate mode offers one:
# its size choices are named "WxH". An edit mode sizes itself from the picture
# it is given, so a ratio from the rewriter changes nothing there.
_RATIO_TOLERANCE = 0.01


class Clock(Protocol):
    def __call__(self) -> float: ...


@dataclass(frozen=True)
class RewriteRequest:
    prompt: str
    mode: str
    references: tuple[ReferenceImage, ...] = ()
    workspace: str = "image"
    """Which workspace asked, "image" or "video". The two name their shapes
    differently: an image mode picks from a size list, and a video picks from its own
    shapes, so the ratio the rewriter suggests is looked up only for an image."""


@dataclass(frozen=True)
class RewriteResponse:
    prompt: str
    size: str | None
    """A size choice of the mode, or None when the rewriter suggested no shape."""
    elapsed: float
    cancelled: bool = False
    """True when the page stopped the rewrite. The prompt is then the one it sent."""


def _shapes(capabilities: Capabilities, mode_id: str) -> tuple[tuple[str, float], ...]:
    """The mode's size choices that name a width and a height, with their ratios."""
    found = []
    for param in capabilities.mode(mode_id).params:
        if param.kind != "choice":
            continue
        for choice in param.choices:
            width, _, height = choice.value.partition("x")
            if width.isdigit() and height.isdigit():
                found.append((choice.value, int(width) / int(height)))
    return tuple(found)


def _size_for(ratio: str, capabilities: Capabilities, mode_id: str) -> str | None:
    """The declared size whose shape is closest to `ratio`, within one percent.

    Within one percent, because the list is on a 16 pixel grid and no ratio lands
    exactly. Outside it the rewriter asked for a shape this mode cannot render,
    and saying nothing is better than silently rendering a different one.
    """
    left, _, right = ratio.partition(":")
    if not (left.isdigit() and right.isdigit() and int(right)):
        return None
    wanted = int(left) / int(right)
    close = [(abs(value - wanted) / wanted, name) for name, value in _shapes(capabilities, mode_id)]
    if not close:
        return None
    off, name = min(close)
    return name if off <= _RATIO_TOLERANCE else None


class RewritePromptUseCase:
    def __init__(
        self,
        rewriter: PromptRewriterGateway,
        catalog: BackendCatalogGateway,
        progress: RewriteProgressGateway,
        clock: Callable[[], float] = time.monotonic,
        *,
        engine_lock: threading.Lock,
        residency: ModelResidencyGateway,
        video_rewriter: PromptRewriterGateway | None = None,
        rewriter_slot: Callable[[str], str | None] = lambda workspace: None,
    ):
        self._rewriter = rewriter
        self._video_rewriter = video_rewriter
        self._catalog = catalog
        self._progress = progress
        self._clock = clock
        self._engine_lock = engine_lock
        self._residency = residency
        # The residency's name for the rewriter a workspace would run now, or None when
        # the residency does not count it.
        self._rewriter_slot = rewriter_slot

    def _free_host(self, host: str | None, kept: str | None) -> None:
        """Free the model a failed rewrite ran inside, as a failed run frees its model."""
        if host is not None:
            self._residency.release_active()
        if kept is not None:
            self._residency.free(kept)

    def _make_room(self, host: str | None, slot: str | None) -> str | None:
        """Claim the host, keep the rewriter beside the loaded models, or free them all.

        Returns the slot when the residency keeps the rewriter, and None otherwise.
        """
        if host is not None:
            self._residency.claim(host)
            return None
        if slot is None or not self._residency.can_keep(slot):
            self._residency.release()
            return None
        if not self._residency.admit(slot):
            raise InsufficientMemory(
                "The prompt rewriter does not fit beside the loaded models. Release memory in "
                "Settings, or run without rewriting."
            )
        return slot

    def execute(self, request: RewriteRequest) -> RewriteResponse:
        rewriter = (
            self._video_rewriter
            if request.workspace == "video" and self._video_rewriter is not None
            else self._rewriter
        )
        if not request.prompt.strip():
            raise InvalidJob("Write something to rewrite first.")
        if request.mode not in rewriter.modes():
            raise InvalidJob(f"This backend rewrites no {request.mode} prompt.")
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy(
                "The model is busy with a run in another tab. Wait for it, or cancel it there.", "model.busy_elsewhere"
            )
        started = 0.0
        progress_started = False
        host = None
        kept = None
        refused = False
        try:
            host = rewriter.resident_in()
            started = self._clock()
            try:
                kept = self._make_room(host, self._rewriter_slot(request.workspace))
            except InsufficientMemory:
                refused = True
                raise
            # A cancel from an earlier request must not stop this rewrite.
            self._progress.clear_cancel()
            self._progress.begin()
            progress_started = True
            try:
                rewrite = rewriter.rewrite(
                    request.prompt,
                    request.mode,
                    request.references,
                    self._progress.writing,
                    self._progress.cancel_requested,
                )
            except Cancelled:
                # A cancel stops the child the rewrite ran in, so a host model is gone.
                self._free_host(host, kept)
                return RewriteResponse(
                    prompt=request.prompt,
                    size=None,
                    elapsed=self._clock() - started,
                    cancelled=True,
                )
            except Exception:
                self._free_host(host, kept)
                raise
            # A video's shape comes from its own controls, and its form has no size
            # list for a ratio to match. Looking one up there would name an image size
            # that the video never offered.
            size = None
            if rewrite.ratio and request.workspace == "image":
                capabilities = self._catalog.get(self._catalog.active_id()).capabilities()
                size = _size_for(rewrite.ratio, capabilities, request.mode)
            return RewriteResponse(prompt=rewrite.prompt, size=size, elapsed=self._clock() - started)
        finally:
            try:
                if progress_started:
                    self._progress.finish()
                # A refused rewrite loaded nothing, and the release would stop every
                # backend's rewriter, a kept one too. A kept rewriter stays for the next press.
                if kept is None and not refused:
                    rewriter.release()
            finally:
                self._engine_lock.release()
