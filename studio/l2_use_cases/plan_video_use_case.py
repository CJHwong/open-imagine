"""What a video run would do, without running it.

The video side of `plan_image_use_case.py`: the run's own checks, the settings that the clip
would take, and the time. It reads the named model's capabilities only, so it loads no
weights, takes no lock and leaves the active model as it is.
"""

from dataclasses import dataclass, replace

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.lora import LoraUse
from studio.l1_entities.reference import DRIVE, REFERENCE, Labelled
from studio.l1_entities.reference_rows import ReferenceRowCount
from studio.l1_entities.video_capabilities import VideoCapabilities, VideoEstimate
from studio.l1_entities.video_estimate import SOURCE_CLIP, TRACK_ROLE, ClipEstimate, estimate_clip
from studio.l2_use_cases.boundaries.video_backend_catalog_gateway import VideoBackendCatalogGateway


@dataclass(frozen=True)
class PlanVideoRequest:
    """One clip, checked as a run checks it. The media do not travel: `references` counts the
    keyframes, `pictures` the pictures, and `audio` says whether a track drives the clip."""

    backend: str
    mode: str
    width: int
    height: int
    num_frames: int
    frame_rate: int
    references: int = 0
    pictures: int = 0
    audio: bool = False
    enhance: bool = True
    fast_mode: bool = False
    include_audio: bool = True
    loras: tuple[LoraUse, ...] = ()
    adapter: str = ""  # the effect of an edit
    adapter_strength: float | None = None
    unpriced: tuple[str, ...] = ()
    """The media the run carries that no time figure holds. A plan that names one gives no
    seconds and names each in its excludes."""
    source: bool = False
    """Whether the plan prices a source: the clip an edit remakes, or a source whose size the
    plan names for a mode that keeps it."""
    source_frames: int = 0
    """The source's frames when they differ from the clip's, as an extend's do; 0 otherwise."""
    audio_role: str = ""
    """The role of the track, "drive" or "reference", when `audio` is set."""
    reference_labels: tuple[Labelled, ...] = ()
    """The prompt's names for the references, in the order the model packs them."""
    notes: tuple[str, ...] = ()
    """What the plan assumed because it could not read it: whether the source has sound, or the
    size of a picture it only counts."""
    reference_rows: ReferenceRowCount | None = None
    """The rows the plan's listed references take, against the mode's cap, or None when the
    mode sets no cap."""


@dataclass(frozen=True)
class PlanVideoResponse:
    backend: str
    mode: str
    count: int
    effective_options: dict[str, object]
    """The clip's settings, as the run would take them."""
    loras: tuple[LoraUse, ...]
    offers_loras: bool
    estimate: ClipEstimate
    reference_labels: tuple[Labelled, ...] = ()
    notes: tuple[str, ...] = ()
    """What the plan assumed because it could not read it: whether the source has sound, or the
    size of a picture it only counts."""
    reference_rows: ReferenceRowCount | None = None
    """The rows the plan's listed references take, against the mode's cap, or None when the
    mode sets no cap."""


class PlanVideoUseCase:
    def __init__(self, catalog: VideoBackendCatalogGateway):
        self._catalog = catalog

    def capabilities(self, backend_id: str) -> tuple[str, VideoCapabilities]:
        """The model that a plan reads, and its capabilities: the one it names, or the active one."""
        backend_id = backend_id or self._catalog.active_id()
        if backend_id not in self._catalog.visible_ids():
            raise InvalidJob(f"No video model is offered as {backend_id}.")
        return backend_id, self._catalog.get(backend_id).capabilities()

    def execute(self, request: PlanVideoRequest) -> PlanVideoResponse:
        backend_id, capabilities = self.capabilities(request.backend)
        adapter = next((one for one in capabilities.adapters if one.id == request.adapter), None)
        model = _estimate(request, capabilities)
        source = request.source and _prices_source(request, model, capabilities)
        estimate = estimate_clip(
            model,
            request.width,
            request.height,
            request.num_frames,
            references=request.references,
            pictures=request.pictures,
            loras=len(request.loras),
            audio=request.audio and not _track_adds_no_time(request, capabilities),
            enhance=request.enhance,
            fast_mode=request.fast_mode,
            adapter=adapter,
            forwards=_lora_forwards(request.loras, capabilities),
            source=source,
            source_frames=request.source_frames,
        )
        estimate = replace(estimate, load_seconds=capabilities.load_seconds, may_add=capabilities.may_add)
        unpriced = request.unpriced + ((SOURCE_CLIP,) if request.source and not source else ())
        unpriced += (TRACK_ROLE,) if _track_unpriced(request, capabilities) else ()
        if unpriced:
            estimate = replace(
                estimate,
                basis="unavailable",
                per_item_seconds=None,
                setup_seconds=None,
                total_seconds=None,
                stages=(),
                excludes=estimate.excludes + unpriced,
            )
        options: dict[str, object] = {
            "width": request.width,
            "height": request.height,
            "num_frames": request.num_frames,
            "frame_rate": request.frame_rate,
            "enhance": request.enhance,
            "fast_mode": request.fast_mode,
            "include_audio": request.include_audio,
        }
        if adapter is not None:
            options.update(adapter=adapter.id, adapter_strength=request.adapter_strength)
        return PlanVideoResponse(
            backend_id,
            request.mode,
            1,
            options,
            request.loras,
            bool(capabilities.loras),
            estimate,
            request.reference_labels,
            request.notes,
            request.reference_rows,
        )


def _track_adds_no_time(request: PlanVideoRequest, capabilities: VideoCapabilities) -> bool:
    estimate = capabilities.estimate
    drive_free = estimate is not None and request.audio_role == DRIVE and estimate.drive_adds_no_time
    return drive_free or (estimate is not None and estimate.track_adds_no_time)


def _track_unpriced(request: PlanVideoRequest, capabilities: VideoCapabilities) -> bool:
    """A fit prices a track in the role it always had on this model. A track in the other
    role has no figure, unless the model declares that the track adds no time."""
    if not request.audio or _track_adds_no_time(request, capabilities):
        return False
    legacy = REFERENCE if capabilities.mode(request.mode).reference_audio else DRIVE
    return request.audio_role not in ("", legacy)


def _estimate(request: PlanVideoRequest, capabilities: VideoCapabilities) -> VideoEstimate | None:
    """The constants the plan reads: the mode's own, those of a picked LoRA's recipe in this mode,
    or the model's."""
    mode = capabilities.mode(request.mode)
    if _lora_forwards(request.loras, capabilities) and mode.lora_estimate:
        return mode.lora_estimate
    return mode.estimate or capabilities.estimate


def _prices_source(request: PlanVideoRequest, estimate: VideoEstimate | None, capabilities: VideoCapabilities) -> bool:
    """A source has a figure where the constants the plan reads declare its edge. A picked LoRA
    with its own recipe, such as Remake, puts the source elsewhere, so only the mode's constants
    for that recipe price it."""
    mode = capabilities.mode(request.mode)
    recipe = bool(_lora_forwards(request.loras, capabilities))
    return bool(estimate and estimate.source_edge) and (not recipe or estimate is mode.lora_estimate)


def _lora_forwards(picks: tuple[LoraUse, ...], capabilities: VideoCapabilities) -> int:
    """The transformer calls a picked LoRA runs, or 0 when none names its own."""
    picked = {pick.id for pick in picks}
    return next((lora.forwards for lora in capabilities.loras if lora.id in picked and lora.forwards), 0)
