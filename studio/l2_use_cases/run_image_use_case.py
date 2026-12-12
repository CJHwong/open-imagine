"""Make one image, a legacy request chain, or one server-side batch.

A native batch holds the engine lock across its items and prepares shared work once.
The page's existing image-count flow still sends one request per image.
Inference stays sequential because these engines do not benefit from parallel images.
"""

import random
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from studio.l1_entities.capabilities import ModeSpec
from studio.l1_entities.errors import (
    BackendBusy,
    BackendChanged,
    Cancelled,
    InvalidJob,
    MissingPrompt,
    ReferenceExpired,
    RejectedInput,
)
from studio.l1_entities.image_job import ImageJob, ImageResult, ReferenceImage
from studio.l1_entities.lora import LoraUse, with_triggers
from studio.l2_use_cases.boundaries.backend_catalog_gateway import BackendCatalogGateway
from studio.l2_use_cases.boundaries.image_backend_gateway import ImageBackendGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.progress_gateway import ProgressGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.boundaries.reference_store_gateway import ReferenceStoreGateway


@dataclass(frozen=True)
class RunImageRequest:
    mode: str
    prompt: str
    seed: str  # blank draws one
    options: Mapping[str, str]  # raw form values, checked against the mode
    references: tuple[ReferenceImage, ...] = field(default=())  # sent with the first image only
    reference_token: str = ""  # what the later images of a batch carry instead
    total: int = 1
    index: int = 1
    backend: str = ""  # the backend the page was built for; blank skips the check
    each_reference: bool = False  # one image of the batch per reference, instead of one of all
    mask: bool = False  # the last reference is the region mask, which is nobody's own picture


@dataclass(frozen=True)
class NextRun:
    """What the page posts for the next image of the batch: the same job at seed + 1."""

    mode: str
    prompt: str
    seed: int
    options: Mapping[str, str]
    total: int
    index: int
    reference_token: str
    backend: str
    each_reference: bool = False
    mask: bool = False


@dataclass(frozen=True)
class RunImageResponse:
    image: ImageResult
    mode: str
    prompt: str
    position: str  # "2 of 4", or "1 image"
    elapsed: float  # seconds, loads included
    next_run: NextRun | None
    reference: int = -1
    """Which reference of the batch this image edited, or -1 when all of them made one
    picture. The page uses it to line the result up with the image it came from."""
    loras: tuple[LoraUse, ...] = ()
    """The LoRAs the image ran with, each at the strength used, so a pick that named no
    strength still records the one it got."""


class RunImageUseCase:
    def __init__(
        self,
        catalog: BackendCatalogGateway,
        progress: ProgressGateway,
        references: ReferenceStoreGateway,
        seed_source: Callable[[], int] = lambda: random.randint(0, 1_000_000_000),
        clock: Callable[[], float] = time.time,
        engine_lock: "threading.Lock | None" = None,
        rewriter: PromptRewriterGateway | None = None,
        *,
        residency: ModelResidencyGateway,
        rewriter_slots: tuple[str, ...] = (),
    ):
        self._catalog = catalog
        self._progress = progress
        self._references = references
        self._seed_source = seed_source
        self._clock = clock
        self._rewriter = rewriter
        self._residency = residency
        # The residency's names for the rewriters it can keep beside an engine.
        self._rewriter_slots = rewriter_slots
        # One run at a time: the GPU is saturated by one, and two only slow each other.
        # A switch takes the same lock, so the backend cannot change under a run.
        self._engine_lock = engine_lock or threading.Lock()

    def execute(self, request: RunImageRequest) -> RunImageResponse:
        """Refuse a run while another is in flight, rather than queue it.

        The progress and the cancel belong to the one run in flight. A queued
        run's tab would show that run's steps, and its Cancel would stop it.
        """
        started = self._clock()
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy(
                "The model is busy with a run in another tab. Wait for it, or cancel it there.", "model.busy_elsewhere"
            )
        try:
            return self._execute(request, started)
        finally:
            self._engine_lock.release()

    def execute_batch(self, requests, completed, started, cancelled) -> list[RunImageResponse]:
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy(
                "The model is busy with a run in another tab. Wait for it, or cancel it there.", "model.busy_elsewhere"
            )
        try:
            self._progress.clear_cancel()
            return self._execute_batch(requests, completed, started, cancelled)
        except Exception:
            if cancelled() or self._progress.cancel_requested():
                self._progress.clear_cancel()
                raise Cancelled("The image batch was cancelled.") from None
            raise
        finally:
            self._progress.finish()
            self._engine_lock.release()

    def _release_rewriter(self) -> None:
        """Free the rewriter before the engine loads, unless the residency keeps it.

        The rewriter is a second model and does not fit beside an engine on a 64 GB machine,
        so there it goes first, at the cost of an engine rebuild after a rewrite, 3.8s for
        mflux. A rewriter the residency keeps is counted against its boundary, and the claim
        that follows frees it first when the engine needs the room.
        """
        if self._rewriter is None:
            return
        if any(self._residency.holds(slot) for slot in self._rewriter_slots):
            return
        self._rewriter.release()

    def _execute_batch(self, requests, completed, started, cancelled) -> list[RunImageResponse]:
        if not requests:
            raise InvalidJob("A batch needs at least one image.")
        backend_id = self._catalog.active_id()
        backend = self._catalog.get(backend_id)
        jobs = [self._batch_job(request, backend_id, backend) for request in requests]
        # An engine builds its model with one LoRA set, so a second set in the same mode would
        # rebuild it. A LoRA may apply to one mode only, so two modes may differ.
        if any(len({job.loras for job in jobs if job.mode == mode}) > 1 for mode in {job.mode for job in jobs}):
            raise InvalidJob("Each image batch item in one mode must use the same LoRAs.")
        self._check_batch_cancel(cancelled)
        self._release_rewriter()
        self._residency.claim(backend_id)
        self._progress.begin("Preparing batch")
        try:
            backend.prepare_batch(jobs, lambda: cancelled() or self._progress.cancel_requested())
        except Exception as error:
            # A refused input left the engine as it was, so the model stays loaded.
            if not isinstance(error, RejectedInput):
                self._residency.release_active()
            raise
        results = []
        for index, job in enumerate(jobs, 1):
            self._check_batch_cancel(cancelled)
            self._progress.begin(f"{index} of {len(jobs)}")
            started(index, len(jobs))
            began = self._clock()
            image = self._run(backend, backend_id, job, f"{index} of {len(jobs)}", cancelled)
            # The words the request sent, not the engine's prompt: the page matches a result to
            # its run by them, and trigger words are the model's business, not the reader's.
            response = RunImageResponse(
                image,
                job.mode,
                requests[index - 1].prompt.strip(),
                f"{index} of {len(jobs)}",
                self._clock() - began,
                None,
                loras=job.loras,
            )
            completed(index, response)
            results.append(response)
        return results

    def _check_batch_cancel(self, cancelled) -> None:
        if cancelled() or self._progress.cancel_requested():
            raise Cancelled("The image batch was cancelled.")

    def _batch_job(self, request, backend_id, backend) -> ImageJob:
        if request.total != 1 or request.index != 1 or request.reference_token or request.each_reference:
            raise InvalidJob("Each batch item must request one image without a legacy reference token.")
        if request.backend and request.backend != backend_id:
            raise BackendChanged("The model changed in another tab. Reload the page.", "model.changed")
        mode = backend.capabilities().mode(request.mode)
        images, token = self._load_references(request, mode)
        self._drop(token)
        job = self._job(request, mode, images)
        if not job.prompt:
            raise MissingPrompt(mode.prompt_required)
        return job

    def _execute(self, request: RunImageRequest, started: float) -> RunImageResponse:
        backend_id = self._catalog.active_id()
        if request.backend and request.backend != backend_id:
            raise BackendChanged("The model changed in another tab. Reload the page.", "model.changed")
        backend = self._catalog.get(backend_id)
        capabilities = backend.capabilities()
        mode = capabilities.mode(request.mode)
        images, token = self._load_references(request, mode)
        # The mode is what declares the two meanings of several references, so a page that asks
        # for the other one where the model was not built for it gets the declared behaviour.
        # A mask is one more image of the run that carries it, not a member of a batch: the
        # page appends it last, and walking it would edit the mask itself as a picture.
        each = request.each_reference and mode.each_reference and not request.mask
        # The count means what the mode means by it: with the references composed into one
        # picture it is the images that run makes, and with one image per reference it is what
        # each reference gets. So the limit multiplies too.
        limit = capabilities.max_batch * (len(images) if each else 1)
        if not 1 <= request.total <= limit:
            raise InvalidJob(f"count must be between 1 and {limit}")
        chosen, reference = self._one_reference(request, images, each)
        job = self._job(request, mode, chosen)
        if request.index == 1:
            self._progress.clear_cancel()  # a fresh batch, so a stale cancel goes
        if not job.prompt:
            raise MissingPrompt(mode.prompt_required)
        label = f"{request.index} of {request.total}" if request.total > 1 else ""
        try:
            image = self._run(backend, backend_id, job, label)
        except Exception:
            self._drop(token)  # either way the batch ends here
            raise
        next_run = self._next_run(request, mode, job, image, token, backend_id)
        if next_run is None:
            self._drop(token)
        return RunImageResponse(
            image=image,
            mode=job.mode,
            prompt=request.prompt.strip(),
            position=label or "1 image",
            elapsed=self._clock() - started,
            next_run=next_run,
            reference=reference,
            loras=job.loras,
        )

    def _job(self, request: RunImageRequest, mode: ModeSpec, references: tuple[ReferenceImage, ...]) -> ImageJob:
        """The job the engine runs. A blank prompt stays blank, so the caller can refuse it
        with the mode's own words; trigger words go only after a prompt that has words. They
        stay in the job alone: what the run reports is the request's own prompt."""
        seed = self._seed(request.seed)
        options = mode.parse_options(request.options)
        loras = mode.parse_loras(request.options.get("loras"))
        prompt = request.prompt.strip()
        return ImageJob(
            mode=mode.id,
            prompt=with_triggers(prompt, loras, mode.loras) if prompt else "",
            seed=seed,
            options=options,
            references=references,
            loras=loras,
        )

    def continuation_references(self, token: str) -> tuple[ReferenceImage, ...]:
        images = self._references.get(token)
        if images is None:
            raise ReferenceExpired("The reference image expired. Pick it again.")
        return images

    def _load_references(self, request: RunImageRequest, mode: ModeSpec) -> tuple[tuple[ReferenceImage, ...], str]:
        if request.reference_token:
            images = self.continuation_references(request.reference_token)
            mode.check_references(len(images))
            return images, request.reference_token
        mode.check_references(len(request.references))
        if not request.references:
            return (), ""
        return request.references, self._references.add(request.references)

    def _seed(self, raw: str) -> int:
        text = raw.strip()
        if not text:
            return self._seed_source()
        if not text.isdigit():
            raise InvalidJob("seed must be a whole number")
        return int(text)

    def _run(
        self, backend: ImageBackendGateway, backend_id: str, job: ImageJob, label: str, cancelled=None
    ) -> ImageResult:
        if self._progress.consume_cancel():
            raise Cancelled("stopped before this image started")
        self._release_rewriter()
        self._residency.claim(backend_id)
        self._progress.begin(label)
        should_stop = (
            (lambda: cancelled() or self._progress.cancel_requested()) if cancelled else self._progress.cancel_requested
        )
        try:
            return backend.run(job, self._progress.set_step, should_stop)
        except Cancelled:
            if backend.cancel_stops_worker():
                self._residency.release_active()
            # Only a cancel this run obeyed is spent. One that lands after the
            # engine's last look must still stop the next image of the batch.
            self._progress.clear_cancel()
            raise
        except Exception as error:
            # A refused input left the engine as it was, so the model stays loaded.
            if not isinstance(error, RejectedInput):
                self._residency.release_active()
            # A stop that the engine never saw is enforced by freeing it, and the engine
            # dying is how that reads here. The user asked to stop, so this reports a
            # stop rather than the engine's own account of dying.
            if should_stop():
                self._progress.clear_cancel()
                raise Cancelled("stopped by freeing the engine") from None
            raise
        finally:
            self._progress.finish()

    @staticmethod
    def _one_reference(
        request: RunImageRequest, images: tuple[ReferenceImage, ...], each: bool
    ) -> tuple[tuple[ReferenceImage, ...], int]:
        """What this run edits, and which reference that is: one, or all of them as one scene.

        With `each_reference` the batch walks the references in turn and the index says which:
        several images, one each, so a reference keeps its place however many images it was
        asked for. Every other mode hands them all to one run, which is how several images
        become one picture, and then there is no single reference to name.
        """
        if not each or len(images) < 2:
            return images, -1
        place = (request.index - 1) % len(images)
        return (images[place],), place

    @staticmethod
    def _next_run(
        request: RunImageRequest, mode: ModeSpec, job: ImageJob, image: ImageResult, token: str, backend_id: str
    ) -> NextRun | None:
        if request.index >= request.total:
            return None
        # The raw values, not the parsed ones, so the next request parses the same way.
        # The LoRA picks ride as one raw field too, so each image of the batch checks them again.
        declared = {param.id for param in mode.params} | ({"loras"} if mode.loras else set())
        options = {key: value for key, value in request.options.items() if key in declared}
        return NextRun(
            mode=job.mode,
            prompt=request.prompt.strip(),
            seed=image.seed + 1,
            options=options,
            total=request.total,
            index=request.index + 1,
            reference_token=token,
            backend=backend_id,
            each_reference=request.each_reference,
            mask=request.mask,
        )

    def _drop(self, token: str) -> None:
        if token:
            self._references.drop(token)
