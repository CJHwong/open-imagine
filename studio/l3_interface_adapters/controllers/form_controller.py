"""The page's form, turned into use case calls."""

import base64
import binascii
import io
import json
from collections.abc import Callable, Mapping

from PIL import Image, UnidentifiedImageError

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.rewrite_progress import RewriteProgress
from studio.l1_entities.run_progress import RunProgress
from studio.l2_use_cases.cancel_rewrite_use_case import CancelRewriteUseCase
from studio.l2_use_cases.cancel_run_use_case import CancelRunUseCase
from studio.l2_use_cases.describe_studio_use_case import DescribeStudioUseCase, StudioView
from studio.l2_use_cases.plan_image_use_case import PlanImageRequest, PlanImageResponse, PlanImageUseCase
from studio.l2_use_cases.read_progress_use_case import ReadProgressUseCase
from studio.l2_use_cases.read_rewrite_progress_use_case import ReadRewriteProgressUseCase
from studio.l2_use_cases.release_model_use_case import ReleaseModelUseCase
from studio.l2_use_cases.rewrite_prompt_use_case import RewritePromptUseCase, RewriteRequest, RewriteResponse
from studio.l2_use_cases.run_image_use_case import RunImageRequest, RunImageResponse, RunImageUseCase
from studio.l2_use_cases.switch_backend_use_case import SwitchBackendUseCase
from studio.l3_interface_adapters.controllers.image_import_controller import ImageImportController, decode_image_base64


class FormController:
    def __init__(
        self,
        describe: DescribeStudioUseCase,
        run: RunImageUseCase,
        read_progress: ReadProgressUseCase,
        cancel: CancelRunUseCase,
        switch: SwitchBackendUseCase,
        rewrite: RewritePromptUseCase,
        read_rewrite_progress: ReadRewriteProgressUseCase,
        cancel_rewrite: CancelRewriteUseCase,
        release_model: ReleaseModelUseCase,
        plan: PlanImageUseCase,
    ):
        self._describe = describe
        self._run = run
        self._read_progress = read_progress
        self._cancel = cancel
        self._switch = switch
        self._rewrite = rewrite
        self._read_rewrite_progress = read_rewrite_progress
        self._cancel_rewrite = cancel_rewrite
        self._release_model = release_model
        self._plan = plan

    def capabilities(self, backend_id: str):
        return self._describe.capabilities(backend_id)

    def page(self) -> StudioView:
        return self._describe.execute()

    def run(self, form: Mapping[str, str]) -> RunImageResponse:
        return self._run.execute(run_request(form))

    def continuation_references(self, token: str) -> list[str]:
        return [base64.b64encode(image.png).decode("ascii") for image in self._run.continuation_references(token)]

    def plan(self, form: Mapping[str, str]) -> PlanImageResponse:
        return self._plan.execute(plan_request(form))

    def run_batch(self, forms, completed, started, cancelled) -> list[RunImageResponse]:
        return self._run.execute_batch([run_request(form) for form in forms], completed, started, cancelled)

    def rewrite(self, form: Mapping[str, str]) -> RewriteResponse:
        return self._rewrite.execute(rewrite_request(form))

    def progress(self) -> RunProgress:
        return self._read_progress.execute()

    def watch_cancel(
        self, identity: str, active: Callable[[], bool], guarded_release: Callable[[Callable[[], None]], None]
    ) -> None:
        self._cancel.watch(active, guarded_release, identity)

    def cancel(self) -> None:
        self._cancel.execute()

    def rewrite_state(self) -> RewriteProgress:
        return self._read_rewrite_progress.execute()

    def cancel_rewrite(self) -> None:
        self._cancel_rewrite.execute()

    def release_model(self, explicit: bool = False) -> None:
        self._release_model.execute(explicit)

    def switch(self, form: Mapping[str, str]) -> None:
        self._switch.execute(form.get("backend", ""))


def run_request(form: Mapping[str, str]) -> RunImageRequest:
    """The first request of a batch carries the images as base64 in a JSON array,
    and `count`. Every later one carries `total`, `index` and the token instead."""
    return RunImageRequest(
        mode=form.get("mode") or "generate",
        prompt=form.get("prompt", ""),
        seed=form.get("seed", ""),
        options=form,
        references=_references(form.get("references") or "[]"),
        reference_token=form.get("reference_token", "").strip(),
        total=_whole(form.get("total") or form.get("count") or "1", "count"),
        index=_whole(form.get("index") or "1", "index"),
        backend=form.get("backend", "").strip(),
        # The page sends it only when the user asked for one result per reference, and only
        # where the mode declares that it may, so its presence is the whole of the answer.
        each_reference=bool(form.get("each_reference")),
        # The page sets this only when it appended the region mask as the last reference.
        mask=bool(form.get("mask")),
    )


def plan_request(form: Mapping[str, str]) -> PlanImageRequest:
    """The form of a run, read for its plan. The pictures count only by their size, so a
    caller may send `reference_sizes`, a JSON array of [width, height], in their place."""
    if form.get("references") and form.get("reference_sizes"):
        raise InvalidJob("Send references or reference_sizes, not both")
    if form.get("reference_sizes"):
        sizes = _sizes(form["reference_sizes"])
    else:
        sizes = tuple((image.width, image.height) for image in _references(form.get("references") or "[]"))
    return PlanImageRequest(
        mode=form.get("mode") or "generate",
        options=form,
        reference_sizes=sizes,
        total=_whole(form.get("total") or form.get("count") or "1", "count"),
        backend=form.get("backend", "").strip(),
        each_reference=bool(form.get("each_reference")),
        mask=bool(form.get("mask")),
        seed=form.get("seed", ""),
    )


def _sizes(raw: str) -> tuple[tuple[int, int], ...]:
    try:
        sizes = json.loads(raw)
    except json.JSONDecodeError:
        sizes = None
    if not isinstance(sizes, list) or not all(_is_size(pair) for pair in sizes):
        raise InvalidJob("reference_sizes must be an array of [width, height] pairs of whole numbers above 0")
    return tuple((pair[0], pair[1]) for pair in sizes)


def _is_size(pair: object) -> bool:
    return isinstance(pair, list) and len(pair) == 2 and all(type(side) is int and side > 0 for side in pair)


def rewrite_request(form: Mapping[str, str]) -> RewriteRequest:
    """A rewrite carries the same prompt the run would send, and the pictures it would carry.

    The page leaves the mask out: it is a technical picture, and the rewriter is
    asked about the scene the run is of. It names the workspace it is in, because
    only an image form has a size list for the rewriter's ratio to land in.
    """
    return RewriteRequest(
        prompt=form.get("prompt", ""),
        mode=form.get("mode") or "generate",
        references=_references(form.get("references") or "[]"),
        workspace=form.get("workspace") or "image",
    )


def _whole(text: str, name: str) -> int:
    if not text.strip().isdigit():
        raise InvalidJob(f"{name} must be a whole number")
    return int(text)


def _references(raw: str) -> tuple[ReferenceImage, ...]:
    try:
        blobs = json.loads(raw)
    except json.JSONDecodeError:
        raise InvalidJob("references must be a JSON array") from None
    return tuple(_reference(blob) for blob in blobs)


def _reference(blob: str) -> ReferenceImage:
    """Any image the browser sends becomes an upright RGB or RGBA PNG here, so every
    engine gets one kind. A phone photo stores its turn in EXIF, and the sizes the
    page offers follow the reference, so the turn is applied first. Every image is
    encoded again, which also drops the text a PNG can carry, such as a prompt."""
    try:
        png = ImageImportController().normalize(decode_image_base64(blob), convert_profile=False)
        with Image.open(io.BytesIO(png)) as image:
            return ReferenceImage(png=png, width=image.width, height=image.height)
    except InvalidJob:
        raise
    except (binascii.Error, UnidentifiedImageError, OSError, ValueError, UnreadableImage) as error:
        raise UnreadableImage(f"Could not read that reference image: {error}") from None
