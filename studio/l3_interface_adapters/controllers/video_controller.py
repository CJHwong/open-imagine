"""Decode the video form and keyframes before the use case sees them."""

import base64
import binascii
import io
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import NamedTuple

from PIL import Image, UnidentifiedImageError

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l1_entities.lora import LoraUse
from studio.l1_entities.reference import (
    AUDIO,
    CLIP,
    DRIVE,
    IMAGE,
    KEYFRAME,
    KINDS,
    PICTURE,
    REFERENCE,
    SOURCE,
    VIDEO,
    Labelled,
    reference_labels,
)
from studio.l1_entities.reference_rows import ReferenceRowCount, ReferenceRows
from studio.l1_entities.video_capabilities import (
    SOURCE_SOUND_ALWAYS,
    SOURCE_SOUND_WHEN_PRESENT,
    VideoAdapter,
    VideoCapabilities,
    VideoMode,
)
from studio.l1_entities.video_estimate import AUDIO_REFERENCES, REFERENCE_CLIPS, SOURCE_CLIP
from studio.l1_entities.video_job import VideoAudio, VideoEdit, VideoJob, VideoPicture, VideoReference, VideoResult
from studio.l2_use_cases.boundaries.video_backend_catalog_gateway import VideoBackendCatalogGateway
from studio.l2_use_cases.plan_video_use_case import PlanVideoRequest, PlanVideoResponse, PlanVideoUseCase
from studio.l2_use_cases.run_video_use_case import RunVideoUseCase
from studio.l2_use_cases.switch_video_backend_use_case import SwitchVideoBackendUseCase
from studio.l3_interface_adapters.controllers.image_import_controller import (
    MAX_IMAGE_IMPORT_PIXELS,
    ImageImportController,
    decode_image_base64,
)
from studio.l3_interface_adapters.controllers.video_media import (
    ListedMedia,
    MediaCounts,
    budgets_media,
    check_budget,
    check_clip_sound,
    check_counts,
    check_declared,
    check_role_named,
    check_track,
    decode_track,
    is_declared,
    listed_media,
    sent_sizes,
    source_clip,
    track_on_edit,
    track_role,
    track_start,
    with_sound,
)

# A source with no length limit of its own: the request reader caps the bytes long before this.
MAX_SOURCE_FRAMES = 1_000_000


class VideoController:
    def __init__(
        self,
        run: RunVideoUseCase,
        catalog: VideoBackendCatalogGateway,
        switch: SwitchVideoBackendUseCase,
        plan: PlanVideoUseCase,
    ):
        self._run = run
        self._catalog = catalog
        self._switch = switch
        self._plan = plan

    def capabilities(self, backend_id: str = "") -> VideoCapabilities:
        return self._catalog.get(backend_id or self._catalog.active_id()).capabilities()

    def run(self, payload: Mapping) -> VideoResult:
        request_id = _request_id(payload.get("request_id"))
        backend_id = payload.get("backend") or self._catalog.active_id()
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a video model id", "video.backend")
        backend = self._catalog.get(backend_id)
        return self._run.execute(video_job(payload, backend.capabilities()), backend_id, request_id)

    def media_facts(self, payload: Mapping) -> Mapping:
        """The run's payload with what its model decodes of the media, for the memory check at Run."""
        backend_id = payload.get("backend") or self._catalog.active_id()
        if not isinstance(backend_id, str):
            return payload
        return self._catalog.get(backend_id).media_facts(payload)

    def forget_media_facts(self, payload: Mapping) -> None:
        """Drop what `media_facts` kept of the run's media, on the model it names or the active one."""
        backend_id = payload.get("backend") or self._catalog.active_id()
        if isinstance(backend_id, str):
            self._catalog.get(backend_id).forget_media_facts()

    def plan(self, payload: Mapping) -> PlanVideoResponse:
        """What the run of this body would do, on the model it names or the active one. It
        switches nothing, so the model need not be the active one."""
        backend_id = payload.get("backend") or ""
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a video model id", "video.backend")
        backend_id, capabilities = self._plan.capabilities(backend_id)
        return self._plan.execute(plan_request(payload, backend_id, capabilities))

    def cancel(self, payload: Mapping) -> bool:
        return self._run.cancel(_request_id(payload.get("request_id")))

    def run_batch(
        self,
        payloads: list[Mapping],
        completed: Callable[[int, VideoResult], None],
        started: Callable[[int, int], None],
        cancelled: Callable[[], bool],
    ) -> list[VideoResult]:
        if not payloads:
            raise InvalidJob("The video batch cannot be empty.", "video.batch_empty")
        backend_id = payloads[0].get("backend") or self._catalog.active_id()
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a video model id", "video.backend")
        if any((payload.get("backend") or self._catalog.active_id()) != backend_id for payload in payloads):
            raise InvalidJob("Each video batch item must use the same backend.", "video.batch_backend")
        capabilities = self._catalog.get(backend_id).capabilities()
        jobs = [video_job(payload, capabilities) for payload in payloads]
        if len({job.fast_mode for job in jobs}) != 1:
            raise InvalidJob("Each video batch item must use the same fast_mode.", "video.batch_fast")
        # A batch may keep one pipeline for every clip, and its LoRAs are set when it loads.
        if len({job.loras for job in jobs}) != 1:
            raise InvalidJob("Each video batch item must use the same LoRAs.", "video.batch_loras")
        request_id = _request_id(payloads[0].get("request_id"))
        return self._run.execute_batch(jobs, backend_id, request_id, completed, started, cancelled)

    def switch(self, form: Mapping[str, str]) -> None:
        self._switch.execute(form.get("backend", ""))


def video_job(payload: Mapping, capabilities: VideoCapabilities) -> VideoJob:
    mode = capabilities.mode(run_video_mode(payload))
    loras = capabilities.parse_loras(payload.get("loras"), mode.id)
    # A LoRA can add keyframes to its modes or take their pictures away.
    mode = capabilities.with_loras(mode, loras)
    adapter = _adapter(payload, mode, capabilities) if mode.needs_clip else None
    prompt = _prompt(payload.get("prompt"))
    width, height, num_frames, frame_rate = _geometry(payload, mode, capabilities, adapter)
    seed = _seed(payload.get("seed"), capabilities)
    keyframes, picture_entries, listed_entries = _split_references(payload.get("references", []), mode)
    _refuse_keyframes(len(keyframes), mode, adapter)
    _check_fewest_keyframes(len(keyframes), mode)
    references = _references(keyframes, num_frames, capabilities, mode)
    if adapter is not None and not adapter.min_references <= len(references) <= adapter.max_references:
        raise InvalidJob(
            f"{adapter.label} needs between {adapter.min_references} and {adapter.max_references} image references.",
            "video.effect_references",
            effect=adapter.label,
            low=str(adapter.min_references),
            high=str(adapter.max_references),
        )
    _check_frames(references, num_frames, mode, adapter)
    pictures = _pictures(_merged_pictures(payload, picture_entries), mode)
    check_clip_sound(listed_entries, mode)
    listed = listed_media(listed_entries, _leading_pictures(payload), capabilities)
    audio = _audio(payload.get("audio"), mode, capabilities)
    role = track_role(payload["audio"], mode) if audio is not None else DRIVE
    start = track_start(payload["audio"], mode, role) if audio is not None else 0.0
    source = source_clip(payload.get("source"), mode, capabilities)
    counts = MediaCounts(
        len(references),
        len(pictures),
        len(listed.clips),
        len(listed.sounds),
        audio is not None and role == REFERENCE,
        audio is not None and role == DRIVE,
    )
    _check_mix(mode, counts)
    check_counts(mode, counts)
    if mode.max_reference_rows is not None:
        # The controller decodes the pictures, so it knows their sizes; a clip, a sound and a
        # reference track are bytes here, so each counts at the target's length, a clip on the
        # largest canvas. The gateway may count again after it decodes them.
        target = _target(num_frames, frame_rate, capabilities)
        sizes = [_png_size(picture.png) for picture in pictures]
        clip_sounds = [clip.with_sound for clip in listed.clips]
        # A reference track is one more sound the model reads; a drive track fills the target's own
        # audio rows, so it adds none.
        sounds = len(listed.sounds) + counts.reference_track
        total = _listed_rows(mode.max_reference_rows, target, sizes, clip_sounds, sounds)
        mode.max_reference_rows.check(total)
    if budgets_media(mode):
        check_budget(capabilities, sent_sizes(payload))
    if listed.order or source is not None:
        check_budget(capabilities, _media_sizes(references, pictures, audio, listed, source))
    # An audio reference of the list follows the same rule as a track in either role.
    if loras and (audio is not None or listed.sounds) and not mode.loras_with_audio:
        raise InvalidJob(
            "This video model cannot apply LoRAs to a clip that follows an audio track.", "video.loras_with_audio"
        )
    return VideoJob(
        # No trigger words here: a video gateway enhances the prompt first, and an exact
        # Rewrite output must still match. The gateway adds them after, with `with_triggers`.
        prompt,
        width,
        height,
        num_frames,
        frame_rate,
        seed,
        references,
        enhance=_enhance(payload.get("enhance", True), mode),
        edit=_edit(payload, adapter, capabilities) if adapter else None,
        audio=audio,
        fast_mode=_fast_mode(payload.get("fast_mode", False), capabilities, mode),
        include_audio=_include_audio(
            payload.get("include_audio", True), mode, capabilities, audio is not None or bool(listed.sounds)
        ),
        loras=loras,
        pictures=pictures,
        audio_role=role,
        audio_start_seconds=start,
        clips=listed.clips,
        sounds=listed.sounds,
        order=listed.order,
        source=source,
        mode=mode.id,
    )


def _geometry(
    payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities, adapter: VideoAdapter | None
) -> tuple[int, int, int, int]:
    """The size, the frames and the rate of the run. A run that keeps a source clip takes
    the source's size and rate, so it sends neither, and its engine reads them off the clip.
    An extend sends the frames it adds; a video-to-audio run adds none. A mode with
    `sized_source`, such as an edit, names its size and length as a generate run does."""
    if mode.kind(SOURCE) is not None and not mode.sized_source:
        return _source_geometry(payload, mode, capabilities)
    if adapter is not None and adapter.width and adapter.height:
        width, height = _adapter_dimensions(payload, adapter)
    else:
        width = _dimension(payload.get("width"), "width", capabilities)
        height = _dimension(payload.get("height"), "height", capabilities)
        _shape(width, height, capabilities, adapter)
    num_frames = _frame_count(payload.get("num_frames"), mode, capabilities)
    if adapter is not None and adapter.num_frames and num_frames != adapter.num_frames:
        raise InvalidJob(
            f"This effect renders {adapter.num_frames} frames.", "video.effect_frames", frames=str(adapter.num_frames)
        )
    return width, height, num_frames, _frame_rate(payload.get("frame_rate"), capabilities)


def _source_geometry(payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities) -> tuple[int, int, int, int]:
    sent = [name for name in ("width", "height", "frame_rate") if payload.get(name) is not None]
    if not mode.adds_frames and payload.get("num_frames") is not None:
        sent.append("num_frames")
    if sent:
        raise InvalidJob(
            f"This run takes its {', '.join(sent)} from the source clip. Leave them out.",
            "video.source_fields",
            fields=", ".join(sent),
        )
    num_frames = _frame_count(payload.get("num_frames"), mode, capabilities) if mode.adds_frames else 0
    return 0, 0, num_frames, capabilities.frame_rate


def _leading_pictures(payload: Mapping) -> int:
    """The pictures of the older `pictures` field, which go before every listed reference."""
    top = payload.get("pictures")
    return len(top) if isinstance(top, list) else 0


def _media_sizes(
    references: tuple[VideoReference, ...],
    pictures: tuple[VideoPicture, ...],
    audio: VideoAudio | None,
    listed: ListedMedia,
    source,
) -> list[int]:
    return [
        *(len(reference.png) for reference in references),
        *(len(picture.png) for picture in pictures),
        *([len(audio.data)] if audio is not None else []),
        *(len(clip.data) for clip in listed.clips),
        *(len(sound.data) for sound in listed.sounds),
        *([len(source.data)] if source is not None else []),
    ]


def plan_request(payload: Mapping, backend_id: str, capabilities: VideoCapabilities) -> PlanVideoRequest:
    """The parts of a run body that a plan reads, checked as `video_job` checks them.

    No prompt is needed, and no media: `reference_count` can stand in for the keyframes,
    `picture_count` for the pictures and `has_audio` for the track. An edit needs no clip,
    and an extend or video-to-audio plan needs no source, so the page can plan before the
    upload; a source it is sent is checked. A seed is checked when it is sent.
    """
    mode = capabilities.mode(video_mode(payload))
    loras = capabilities.parse_loras(payload.get("loras"), mode.id)
    mode = capabilities.with_loras(mode, loras)
    adapter = _adapter(payload, mode, capabilities) if mode.needs_clip else None
    width, height, num_frames, frame_rate = _geometry(payload, mode, capabilities, adapter)
    # The run cuts references to these frames: it reads no source length before its gateway does.
    run_target = _target(num_frames, frame_rate, capabilities)
    source_size = _source_size(payload, mode, capabilities)
    source_frames = 0
    if source_size:
        width, height, source_frames = source_size
        num_frames = num_frames if mode.adds_frames else source_frames
    source = payload.get("source")
    if mode.kind(SOURCE) is None or (source is not None and not _names_result(source)):
        source_clip(source, mode, capabilities)
    if payload.get("seed") not in (None, ""):
        _seed(payload.get("seed"), capabilities)
    references = _reference_count(payload, num_frames, mode, capabilities, adapter)
    # The run refuses too few keyframes, as a Remake with none, so the plan refuses them as well.
    _check_fewest_keyframes(references, mode)
    if adapter is not None and not adapter.min_references <= references <= adapter.max_references:
        raise InvalidJob(
            f"{adapter.label} needs between {adapter.min_references} and {adapter.max_references} image references.",
            "video.effect_references",
            effect=adapter.label,
            low=str(adapter.min_references),
            high=str(adapter.max_references),
        )
    pictures = _picture_count(payload, mode)
    audio = _has_audio(payload, mode, capabilities)
    role = _plan_role(payload, mode)
    tracks = MediaCounts(
        references, pictures, reference_track=audio and role == REFERENCE, drive_track=audio and role == DRIVE
    )
    counts, held = _media_counts(payload, mode, tracks, capabilities)
    _check_mix(mode, counts)
    _check_declared_entries(payload, mode, capabilities)
    reference_rows = None
    if mode.max_reference_rows is not None:
        used = _planned_rows(payload, mode, counts, run_target)
        mode.max_reference_rows.check(used)
        reference_rows = ReferenceRowCount(used, mode.max_reference_rows.rows)
    _check_held_media(payload, mode, capabilities, num_frames, held)
    if budgets_media(mode):
        check_budget(capabilities, sent_sizes(payload, declared=True))
    if loras and (audio or counts.sounds) and not mode.loras_with_audio:
        raise InvalidJob(
            "This video model cannot apply LoRAs to a clip that follows an audio track.", "video.loras_with_audio"
        )
    labels, notes = _labels(payload, mode, counts, _shows_keyframes_as_pictures(loras, capabilities))
    if mode.max_reference_rows is not None and counts.pictures:
        notes = (*notes, *_budget_notes(payload, mode))
    notes = (*notes, *_source_notes(payload, bool(source_size)))
    return PlanVideoRequest(
        backend=backend_id,
        mode=mode.id,
        width=width,
        height=height,
        num_frames=num_frames,
        frame_rate=frame_rate,
        references=references,
        pictures=pictures,
        audio=audio,
        enhance=_enhance(payload.get("enhance", True), mode),
        fast_mode=_fast_mode(payload.get("fast_mode", False), capabilities, mode),
        include_audio=_include_audio(
            payload.get("include_audio", True), mode, capabilities, audio or bool(counts.sounds)
        ),
        loras=loras,
        adapter=adapter.id if adapter else "",
        adapter_strength=_adapter_strength(payload.get("adapter_strength"), adapter) if adapter else None,
        unpriced=_unpriced(mode, counts, bool(source_size)),
        source=mode.kind(SOURCE) is not None and (mode.sized_source or bool(source_size)),
        source_frames=source_frames if mode.adds_frames else 0,
        audio_role=role if audio else "",
        reference_labels=labels,
        notes=notes,
        reference_rows=reference_rows,
    )


def _check_declared_entries(payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities) -> None:
    """The facts of each medium a plan describes without sending it. A run reads them off the
    medium itself, so it never reads these."""
    for field in ("references", "pictures"):
        values = payload.get(field)
        for entry in values if isinstance(values, list) else ():
            if isinstance(entry, Mapping) and is_declared(entry):
                check_declared(entry, mode, capabilities.frame_rate)
    audio = payload.get("audio")
    if isinstance(audio, Mapping) and is_declared(audio):
        check_declared(audio, mode, capabilities.frame_rate, track_role=_plan_role(payload, mode))


def _names_result(source) -> bool:
    """A plan's source sent without its bytes: one that names an earlier result, which the run
    reads with the caller's key, or one the client only describes. A plan reads its size from
    `source_width`, `source_height` and `source_frames`, and leaves the clip to the run."""
    return isinstance(source, Mapping) and is_declared(source)


SOURCE_SIZE_NOTE = (
    "The plan read no size for the source clip, so its memory figure takes the largest canvas the "
    "model makes and its time leaves the source out. Send source_width, source_height and "
    "source_frames, read off the clip, to price it."
)


def _source_notes(payload: Mapping, source_sized: bool) -> tuple[str, ...]:
    """A note when the plan was sent a source without its bytes and without its size."""
    return () if source_sized or not _names_result(payload.get("source")) else (SOURCE_SIZE_NOTE,)


def _labels(
    payload: Mapping, mode: VideoMode, counts: MediaCounts, keyframe_pictures: bool
) -> tuple[tuple[Labelled, ...], tuple[str, ...]]:
    """The prompt's names for the plan's references, and what they depend on that the plan could
    not read. The pictures of the older `pictures` field, or `picture_count` in their place, come
    before the listed references. A LoRA that shows its keyframes as pictures, as Remake does,
    numbers them after the source, and its runtime hands the source over without its sound."""
    _, picture_entries, listed = _split_references(payload.get("references", []), mode)
    leading = ((PICTURE, False),) * (counts.pictures - len(picture_entries))
    media = tuple((entry.get("kind"), entry.get("kind") == VIDEO and with_sound(entry)) for entry in listed)
    sent = _sent_source_sound(payload, mode)
    sound, notes = (False, ()) if keyframe_pictures else _source_sound(sent, mode)
    labelled = reference_labels(
        leading + media,
        counts.keyframes,
        keyframe_pictures or mode.numbers_keyframes(len(leading + media)),
        counts.reference_track,
        mode.source_label,
        sound,
    )
    return labelled, notes


SOURCE_SOUND_NOTE = (
    "<Audio 1> names the source clip's sound, and only when the source carries sound; without it every "
    "later <Audio n> moves down by one. Send source_has_audio to plan the labels the run will use."
)


def _sent_source_sound(payload: Mapping, mode: VideoMode) -> bool | None:
    """`source_has_audio` as the client read it off the clip, or None when it sent none."""
    sent = payload.get("source_has_audio")
    if sent is not None and type(sent) is not bool:
        raise InvalidJob("source_has_audio must be a boolean", "setting.boolean", setting="source_has_audio")
    if sent is not None and mode.kind(SOURCE) is None:
        raise InvalidJob("This mode takes no source_has_audio. Leave it out.", "video.source_sound_unwanted")
    return sent


def _source_sound(sent: bool | None, mode: VideoMode) -> tuple[bool, tuple[str, ...]]:
    """Whether the plan names the source's sound as <Audio 1>, as the runtime will, and a note when
    that rests on a sound the plan assumed. A plan without `source_has_audio` assumes the sound,
    so the labels it gives are never a silent guess."""
    if mode.source_sound_label == SOURCE_SOUND_ALWAYS:
        return True, ()
    if mode.source_sound_label == SOURCE_SOUND_WHEN_PRESENT:
        return (sent, ()) if sent is not None else (True, (SOURCE_SOUND_NOTE,))
    return False, ()


def _target(num_frames: int, frame_rate: int, capabilities: VideoCapabilities) -> tuple[int, int]:
    """The frames and the rate references are cut to: the run's, or the longest the model makes
    when the run keeps its source's length and the plan does not know it."""
    return num_frames or capabilities.max_frames, frame_rate or capabilities.frame_rate


def _listed_rows(
    budget: ReferenceRows,
    target: tuple[int, int],
    pictures: Sequence[tuple[int, int] | None],
    clip_sounds: Sequence[bool],
    sounds: int,
) -> int:
    """The rows of a run's references, counted the same way in a plan and in a run. A picture is
    its size, or None for one counted at the most it can take. Each clip counts at the target's
    length on the widest canvas, with its sound when it brings one, and each sound at the
    target's length.

    TODO(h3c estimator lane): count a clip and a sound from their decoded length and size once
    the gateway rechecks the budget after its decode. Until then the controller has only the
    bytes, and the plan counts rows as the run does, so the budget never lets a plan accept what
    the run refuses. A source mode cuts to the frames the run knows, not to the source's."""
    frames, rate = target
    seconds = frames / rate
    total = sum(budget.picture(size) for size in pictures)
    total += sum(
        budget.clip(frames, frames) + (budget.sound(seconds, seconds) if sound else 0) for sound in clip_sounds
    )
    return total + sounds * budget.sound(seconds, seconds)


def _planned_rows(payload: Mapping, mode: VideoMode, counts: MediaCounts, target: tuple[int, int]) -> int:
    """The rows of a plan's references. A picture sent with its image counts at that image's size.
    A picture described with its width and height counts at that size: a plan judges what the
    request declares, as it does a source's size, and the run reads the bytes and refuses a
    picture past the limit, so a wrong size can only make the plan hopeful, never let a run
    through. A `picture_count` picture, and a picture described without a size, counts at the
    most it can take."""
    _, picture_entries, listed = _split_references(payload.get("references", []), mode)
    if "picture_count" in payload:
        pictures: Sequence[tuple[int, int] | None] = [None] * counts.pictures
    else:
        entries = _merged_pictures(payload, picture_entries)
        merged = _pictures(entries, mode, plan=True)
        pictures = [_planned_size(entry, picture) for entry, picture in zip(entries, merged, strict=True)]
    clip_sounds = [with_sound(entry) for entry in listed if entry.get("kind") == VIDEO]
    sounds = sum(entry.get("kind") == AUDIO for entry in listed) + counts.reference_track
    assert mode.max_reference_rows is not None  # the caller checks it
    return _listed_rows(mode.max_reference_rows, target, pictures, clip_sounds, sounds)


BUDGET_NOTE = (
    "The reference budget counted each picture of picture_count as a 4:1 picture, the most a picture "
    "takes. Send the pictures themselves to count them at their own size."
)


DESCRIBED_NOTE = (
    "The reference budget counted each picture sent without its image or its size as a 4:1 picture, "
    "the most a picture takes. Send each picture, or its width and height, to count it at its own size."
)


def _budget_notes(payload: Mapping, mode: VideoMode) -> tuple[str, ...]:
    """Why the plan counted a picture at the most it can take: a `picture_count`, or a picture
    it describes with neither its image nor its size."""
    if "picture_count" in payload:
        return (BUDGET_NOTE,)
    _, picture_entries, _ = _split_references(payload.get("references", []), mode)
    unsized = any(
        is_declared(entry) and _declared_size(entry) is None for entry in _merged_pictures(payload, picture_entries)
    )
    return (DESCRIBED_NOTE,) if unsized else ()


def _planned_size(entry: Mapping, picture: VideoPicture) -> tuple[int, int] | None:
    """The size a plan counts a picture at: its image's, or the width and height it declares,
    or None when it has neither."""
    if picture.png:
        return _png_size(picture.png)
    return _declared_size(entry)


def _declared_size(entry: Mapping) -> tuple[int, int] | None:
    """A described picture's declared width and height, both whole and above 0, or None. The
    callers pass only an entry `_picture` or `is_declared` already took as an object. A size past
    the most pixels the run decodes is refused as the run refuses the image: a larger number
    cannot be a picture, and one past a float's range would break the row count."""
    width, height = entry.get("width"), entry.get("height")
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        return None
    if width * height > MAX_IMAGE_IMPORT_PIXELS:
        raise InvalidJob("Choose an image with at most 64 megapixels.", "video.image_pixels")
    return width, height


def _png_size(png: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(png)) as image:
        return image.width, image.height


def _shows_keyframes_as_pictures(loras: tuple[LoraUse, ...], capabilities: VideoCapabilities) -> bool:
    picked = {pick.id for pick in loras}
    return any(lora.keyframes_as_pictures for lora in capabilities.loras if lora.id in picked)


def _media_counts(
    payload: Mapping, mode: VideoMode, counts: MediaCounts, capabilities: VideoCapabilities
) -> tuple[MediaCounts, ListedMedia]:
    """The references of a plan, checked in the run's order, and the clips and sounds the plan
    holds the bytes of. The sound of each clip is checked first, then each clip or audio
    reference sent with its bytes is read as the run reads it, so a plan refuses the size and
    the format the run refuses; one sent without them is only counted. A track the plan stands
    in for with `has_audio` keeps the role it always had."""
    _, _, listed = _split_references(payload.get("references", []), mode)
    check_clip_sound(listed, mode)
    held = listed_media([entry for entry in listed if entry.get("data") is not None], 0, capabilities)
    counts = replace(
        counts,
        clips=sum(entry.get("kind") == VIDEO for entry in listed),
        sounds=sum(entry.get("kind") == AUDIO for entry in listed),
    )
    check_counts(mode, counts)
    return counts, held


def _check_held_media(
    payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities, num_frames: int, held: ListedMedia
) -> None:
    """The run's one budget for all its media, over the bytes the plan holds: the keyframes,
    pictures, track, clips, sounds and source it was sent rather than counted. A plan that
    stands in for some of them weighs only the rest: it cannot weigh what it was not sent."""
    keyframes, picture_entries, listed = _split_references(payload.get("references", []), mode)
    source = payload.get("source")
    if not any(entry.get("kind") in (VIDEO, AUDIO) for entry in listed) and source is None:
        return
    sent_source = source_clip(source, mode, capabilities) if source is not None and not _names_result(source) else None
    references = _references(keyframes, num_frames, capabilities, mode, plan=True) if keyframes else ()
    pictures = (
        () if "picture_count" in payload else _pictures(_merged_pictures(payload, picture_entries), mode, plan=True)
    )
    audio = _audio(payload.get("audio"), mode, capabilities) if payload.get("audio") is not None else None
    check_budget(capabilities, _media_sizes(references, pictures, audio, held, sent_source))


def _plan_role(payload: Mapping, mode: VideoMode) -> str:
    """The role of the plan's track, checked with its start as a run checks them.
    `audio_role` stands in for the track's role beside `has_audio`."""
    audio = payload.get("audio")
    if "audio_role" in payload:
        if payload.get("has_audio") is not True:
            raise InvalidJob(
                "audio_role stands in with has_audio: true. Send the role inside audio otherwise.",
                "video.audio_role_plan",
            )
        return track_role({"role": payload["audio_role"]}, mode)
    if not (isinstance(audio, Mapping) and mode.accepts_audio):
        if payload.get("has_audio") is True:
            check_role_named(mode, _no_track(mode))
        return REFERENCE if mode.reference_audio else DRIVE
    role = track_role(audio, mode)
    track_start(audio, mode, role)
    return role


def _unpriced(mode: VideoMode, counts: MediaCounts, source_sized: bool = False) -> tuple[str, ...]:
    """The media of the run that no time figure holds. The plan prices the track's role, and a
    source whose size it knows where the model measured one, so neither is named here."""
    unpriced = []
    if counts.clips:
        unpriced.append(REFERENCE_CLIPS)
    if counts.sounds:
        unpriced.append(AUDIO_REFERENCES)
    if mode.kind(SOURCE) is not None and not mode.sized_source and not source_sized:
        unpriced.append(SOURCE_CLIP)
    return tuple(unpriced)


SOURCE_SIZE = ("source_width", "source_height", "source_frames")


def _source_size(payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities) -> tuple[int, int, int] | None:
    """The canvas and the frames of the source a plan names for a mode that keeps the source's size,
    checked as the run checks the clip. A plan holds no clip, so the client reads these off it; a
    plan without them prices no source. Only a plan reads them."""
    sent = [name for name in SOURCE_SIZE if payload.get(name) is not None]
    if not sent:
        return None
    kind = mode.kind(SOURCE)
    if kind is None or mode.sized_source:
        raise InvalidJob(
            f"This mode takes no {', '.join(sent)}. Leave them out.", "video.fields_unwanted", fields=", ".join(sent)
        )
    if len(sent) < len(SOURCE_SIZE):
        raise InvalidJob(
            "A plan names the source's size with source_width, source_height and source_frames together.",
            "video.source_size_together",
        )
    for name in SOURCE_SIZE:
        if type(payload[name]) is not int or payload[name] < 1:
            raise InvalidJob(f"{name} must be a whole number above 0", "setting.positive", setting=name)
    kind.check_length(payload["source_frames"], capabilities.frame_rate)
    width, height = capabilities.source_canvas(payload["source_width"], payload["source_height"])
    return width, height, payload["source_frames"]


def _reference_count(
    payload: Mapping,
    num_frames: int,
    mode: VideoMode,
    capabilities: VideoCapabilities,
    adapter: VideoAdapter | None,
) -> int:
    """The images that the clip carries: the images themselves, checked as a run checks them,
    or `reference_count` in their place."""
    keyframes, _, _ = _split_references(payload.get("references", []), mode)
    stand_in = payload.get("reference_count")
    _refuse_keyframes(len(keyframes) or (stand_in if type(stand_in) is int else 0), mode, adapter)
    if "reference_count" not in payload:
        references = _references(keyframes, num_frames, capabilities, mode, plan=True)
        _check_frames(references, num_frames, mode, adapter)
        return len(references)
    if keyframes:
        raise InvalidJob("Send references or reference_count, not both.", "video.references_or_count")
    count = payload["reference_count"]
    most = _most_keyframes(mode, capabilities)
    if type(count) is not int:
        raise InvalidJob(f"reference_count must be between 0 and {most}", "setting.whole", setting="reference_count")
    if not 0 <= count <= most:
        raise InvalidJob(
            f"reference_count must be between 0 and {most}",
            "setting.range",
            setting="reference_count",
            low="0",
            high=str(most),
        )
    return count


def _picture_count(payload: Mapping, mode: VideoMode) -> int:
    """The pictures that the clip carries: the pictures themselves, or `picture_count` in their place."""
    _, picture_entries, _ = _split_references(payload.get("references", []), mode)
    merged = _merged_pictures(payload, picture_entries)
    if "picture_count" not in payload:
        return len(_pictures(merged, mode, plan=True))
    if merged:
        raise InvalidJob("Send pictures or picture_count, not both.", "video.pictures_or_count")
    count = payload["picture_count"]
    if type(count) is not int:
        raise InvalidJob(
            f"picture_count must be between 0 and {mode.max_pictures}", "setting.whole", setting="picture_count"
        )
    if not 0 <= count <= mode.max_pictures:
        raise InvalidJob(
            f"picture_count must be between 0 and {mode.max_pictures}",
            "setting.range",
            setting="picture_count",
            low="0",
            high=str(mode.max_pictures),
        )
    return count


def _check_mix(mode: VideoMode, counts: MediaCounts) -> None:
    """The pictures and the reference clips against the keyframes, on a model that runs them
    as two workflows, and a reference track against what its kind needs beside it."""
    if counts.pictures and counts.keyframes and not mode.pictures_with_keyframes:
        raise InvalidJob(
            "This video model takes pictures or keyframes, not both. Remove the keyframes or the pictures.",
            "video.pictures_or_keyframes",
        )
    if counts.clips and counts.keyframes and not mode.clips_with_keyframes:
        raise InvalidJob(
            "This video model takes reference clips or keyframes, not both. Remove one of them.",
            "video.clips_or_keyframes",
        )
    check_track(mode, counts)


def _check_frames(
    references: tuple[VideoReference, ...],
    num_frames: int,
    mode: VideoMode,
    adapter: VideoAdapter | None,
) -> None:
    """The mode's placement first, because it applies to every reference, then the
    effect's own single frame."""
    if mode.keyframes_at_ends:
        last = num_frames - 1
        for reference in references:
            if reference.frame_index not in (0, last):
                raise InvalidJob(
                    f"This video model places a still only on the first or the last frame. "
                    f"Move the still at frame {reference.frame_index} to frame 0 or {last}.",
                    "video.still_at_ends",
                    frame=str(reference.frame_index),
                    last=str(last),
                )
    keyframe = mode.kind(KEYFRAME)
    if keyframe is not None and keyframe.positions is not None and not mode.keyframes_at_ends:
        _check_positions(references, num_frames, keyframe.positions)
    if (
        adapter is not None
        and adapter.reference_frame_index is not None
        and any(reference.frame_index != adapter.reference_frame_index for reference in references)
    ):
        raise InvalidJob(
            f"The look image must use frame_index {adapter.reference_frame_index}.",
            "video.look_frame",
            frame=str(adapter.reference_frame_index),
        )


def _check_positions(references: tuple[VideoReference, ...], num_frames: int, positions: tuple[int, ...]) -> None:
    allowed = sorted({num_frames - 1 if position == -1 else position for position in positions})
    for reference in references:
        if reference.frame_index not in allowed:
            frames = " or ".join(str(frame) for frame in allowed)
            raise InvalidJob(
                f"This run places a still only on frame {frames}. Move the still at frame {reference.frame_index}.",
                "video.still_positions",
                frames=frames,
                frame=str(reference.frame_index),
            )


def _has_audio(payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities) -> bool:
    """Whether a track drives the clip: the track itself, or `has_audio` in its place."""
    if "has_audio" not in payload:
        audio = payload.get("audio")
        if is_declared(audio) and mode.accepts_audio:
            return True
        return _audio(audio, mode, capabilities) is not None
    if payload.get("audio") is not None:
        raise InvalidJob("Send audio or has_audio, not both.", "video.audio_or_has_audio")
    if type(payload["has_audio"]) is not bool:
        raise InvalidJob("has_audio must be a boolean", "setting.boolean", setting="has_audio")
    if payload["has_audio"] and not mode.accepts_audio:
        raise _no_track(mode)
    return payload["has_audio"]


def _no_track(mode: VideoMode) -> InvalidJob:
    """What a plan with `has_audio` is told on a mode that takes no track."""
    return (
        track_on_edit() if mode.needs_clip else InvalidJob("This video model takes no audio track.", "video.no_track")
    )


def _enhance(value, mode: VideoMode) -> bool:
    """Generate enhances unless the request says false. An Edit is never enhanced: the
    effect's prompt is part of its recipe, and the page sends true for every mode."""
    if type(value) is not bool:
        raise InvalidJob("enhance must be a boolean", "setting.boolean", setting="enhance")
    return value and not mode.needs_clip


def _fast_mode(value, capabilities: VideoCapabilities, mode: VideoMode) -> bool:
    if type(value) is not bool:
        raise InvalidJob("fast_mode must be a boolean", "setting.boolean", setting="fast_mode")
    if value and not capabilities.fast_mode:
        raise InvalidJob("This video model does not support Fast mode.", "video.no_fast_model")
    if value and mode.no_fast:
        raise InvalidJob(mode.no_fast, "video.no_fast", mode=mode.id)
    return value


def _include_audio(value, mode: VideoMode, capabilities: VideoCapabilities, has_audio: bool) -> bool:
    """Whether the output keeps its sound. The mode's record says whether it can leave it out,
    and a clip that takes audio, a track or an audio reference, keeps it. A model that can
    never leave it out shows no sound switch, so its refusal names the field, not a switch."""
    if type(value) is not bool:
        raise InvalidJob("include_audio must be a boolean", "setting.boolean", setting="include_audio")
    if not value:
        if not capabilities.can_skip_audio:
            raise InvalidJob(
                "This video model always makes its sound. Send include_audio true, or leave it out.",
                "video.always_sound",
            )
        if not mode.can_skip_audio:
            raise InvalidJob("This mode keeps its sound. Turn the sound on.", "video.keeps_sound")
        if has_audio:
            raise InvalidJob(
                "A clip that takes audio keeps its sound. Turn the sound on, or remove the audio.",
                "video.audio_keeps_sound",
            )
    return value


def run_video_mode(payload: Mapping) -> str:
    """The mode of a run body. `has_audio` stands in for a track only in a plan: a run that sent
    it would be charged for a track and then render without one. The source's size stands in for
    the clip only in a plan too, and so does whether it has sound: a run reads the clip itself."""
    if "has_audio" in payload:
        raise InvalidJob("has_audio only plans a run; send audio", "video.has_audio_plan_only")
    sent = next((name for name in (*SOURCE_SIZE, "source_has_audio") if name in payload), None)
    if sent:
        raise InvalidJob(f"{sent} only plans a run; send the source", "video.plan_only", field=sent)
    return video_mode(payload)


def video_mode(payload: Mapping) -> str:
    """The mode the page asked for. A page that sends none is a page before the mode switch,
    and it wants the run that draws a clip.

    A request with no mode that carries an adapter or a clip is refused: a Generate would
    drop both, and the studio does not guess that the caller meant an edit."""
    value = payload.get("mode")
    if value is None or value == "":
        if payload.get("adapter") or payload.get("clip"):
            raise InvalidJob(
                'An adapter or a clip belongs to an edit. Send "mode": "edit" with them.', "video.edit_needs_mode"
            )
        if payload.get("source") is not None:
            raise InvalidJob(
                'A source clip belongs to an extend or a video-to-audio run. Send "mode" with it.',
                "video.source_needs_mode",
            )
        return "generate"
    if not isinstance(value, str):
        raise InvalidJob("mode must be a string", "setting.string", setting="mode")
    return value


def _adapter(payload: Mapping, mode: VideoMode, capabilities: VideoCapabilities) -> VideoAdapter:
    """The adapter an edit carries. It is required, and it has to be one this mode offers: an
    adapter from the other mode is a request the form never makes."""
    adapters = capabilities.adapters_for(mode.id)
    if not adapters:
        raise InvalidJob(
            f"This video model offers no {mode.label.lower()} adapter.", "video.no_adapter", kind=mode.label.lower()
        )
    wanted = payload.get("adapter")
    adapter = next((one for one in adapters if one.id == wanted), None)
    if adapter is None:
        raise InvalidJob(
            "adapter must be one of " + ", ".join(one.id for one in adapters), "setting.choice", setting="adapter"
        )
    return adapter


def _edit(payload: Mapping, adapter: VideoAdapter, capabilities: VideoCapabilities) -> VideoEdit:
    """The clip and the adapter an edit carries."""
    clip, clip_name = _clip(payload.get("clip"), capabilities)
    return VideoEdit(
        adapter=adapter.id,
        strength=_adapter_strength(payload.get("adapter_strength"), adapter),
        lora_file=adapter.file,
        clip=clip,
        clip_name=clip_name,
        stage_2_conditioning=adapter.stage_2_conditioning,
        card=adapter.card,
    )


def _clip(value, capabilities: VideoCapabilities) -> tuple[bytes, str]:
    if not isinstance(value, Mapping):
        raise InvalidJob("An edit needs a clip to change.", "video.clip_missing")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob("The clip needs a name", "video.clip_name")
    encoded = value.get("data")
    if not isinstance(encoded, str) or not encoded:
        raise InvalidJob("Could not read that clip.", "video.clip_unreadable")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidJob("Could not read that clip.", "video.clip_unreadable") from None
    limit = int(capabilities.max_clip_megabytes * 1024 * 1024)
    if len(data) > limit:
        raise InvalidJob(
            f"The clip is larger than {capabilities.max_clip_megabytes:g} MB.",
            "video.clip_size",
            megabytes=f"{capabilities.max_clip_megabytes:g}",
        )
    return data, name.strip()


def _audio(value, mode: VideoMode, capabilities: VideoCapabilities) -> VideoAudio | None:
    """The track a generate run follows, or None for a run that draws without one.

    The mode decides whether there is one at all: an edit takes the clip as its whole
    input, so a track that arrives with one is a request the form never makes. The suffix
    comes from the bytes, because the pipeline's decoder opens the file by its content and
    the name a browser sends is not a fact about the format.
    """
    if value is None:
        return None
    if not mode.accepts_audio:
        raise track_on_edit()
    return decode_track(value, capabilities)


def _adapter_strength(value, adapter: VideoAdapter) -> float:
    if value is None or value == "":
        return adapter.strength
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidJob("adapter_strength must be a number", "setting.number", setting="adapter_strength")
    if not adapter.min_strength <= value <= adapter.max_strength:
        raise InvalidJob(
            f"adapter_strength must be between {adapter.min_strength:g} and {adapter.max_strength:g}",
            "setting.range",
            setting="adapter_strength",
            low=f"{adapter.min_strength:g}",
            high=f"{adapter.max_strength:g}",
        )
    return float(value)


def _request_id(value) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise InvalidJob("request_id must be a non-empty string up to 128 characters", "video.request_id")
    return value


def _prompt(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidJob("A video prompt is required.", "video.prompt_missing")
    return value.strip()


def _dimension(value, name: str, capabilities: VideoCapabilities) -> int:
    if type(value) is not int:
        raise InvalidJob(f"{name} must be a whole number", "setting.whole", setting=name)
    if not capabilities.min_dimension <= value <= capabilities.max_dimension or value % capabilities.dimension_step:
        raise InvalidJob(
            f"{name} must be between {capabilities.min_dimension} and {capabilities.max_dimension}, "
            f"on a {capabilities.dimension_step}-pixel grid",
            "video.dimension",
            setting=name,
            low=str(capabilities.min_dimension),
            high=str(capabilities.max_dimension),
            step=str(capabilities.dimension_step),
        )
    return value


def _adapter_dimensions(payload: Mapping, adapter: VideoAdapter) -> tuple[int, int]:
    """The card's own size, in either orientation.

    An effect is trained at one geometry, and 960 x 544 does not sit on the 64 pixel grid the
    generated clips use, so this pair is validated against the adapter rather than the ladder.
    """
    width = payload.get("width")
    height = payload.get("height")
    allowed = {(adapter.width, adapter.height), (adapter.height, adapter.width)}
    if type(width) is not int or type(height) is not int or (width, height) not in allowed:
        raise InvalidJob(
            f"This effect renders at {adapter.width} by {adapter.height}, in either orientation.",
            "video.effect_size",
            width=str(adapter.width),
            height=str(adapter.height),
        )
    return width, height


def _shape(width: int, height: int, capabilities: VideoCapabilities, adapter: VideoAdapter | None = None) -> None:
    """A rendered size keeps any ratio, so a clip from a picture keeps the picture's shape.

    The declared shapes are the page's menu, not a limit of the API. A size may hold no more
    pixels than the largest declared shape: the memory and time figures come from those runs.
    An adapter that doubles the reference's size may ask for exactly twice a size that fits,
    up to the pixels of the largest doubled shape.
    Each side is on the grid and in range already, because `_dimension` checked it first.
    """
    if _fits(width, height, capabilities):
        return
    if adapter is not None and adapter.doubles_output and _half_fits(width, height, capabilities):
        return
    raise InvalidJob(
        f"width x height must be at most {_most_pixels(capabilities)} pixels, "
        "the size of the largest supported video shape",
        "video.most_pixels",
        pixels=str(_most_pixels(capabilities)),
    )


def _most_pixels(capabilities: VideoCapabilities) -> int:
    return max(shape.width * shape.height for shape in capabilities.shapes)


def _fits(width: int, height: int, capabilities: VideoCapabilities) -> bool:
    return width * height <= _most_pixels(capabilities)


def _half_fits(width: int, height: int, capabilities: VideoCapabilities) -> bool:
    """Whether half of each side is a size on the grid that fits: the reference's size."""
    doubled_step = 2 * capabilities.dimension_step
    if width % doubled_step or height % doubled_step:
        return False
    if width * height > _most_doubled_pixels(capabilities):
        return False
    half_width, half_height = width // 2, height // 2
    return min(half_width, half_height) >= capabilities.min_dimension and _fits(half_width, half_height, capabilities)


def _most_doubled_pixels(capabilities: VideoCapabilities) -> int:
    """The pixels of the largest declared shape that stays in range when each side doubles.

    Without this bound a doubled size could hold four times the pixels of the largest shape,
    which is more than a doubled shape ever held.
    """
    longest = capabilities.max_dimension // 2
    return max(
        (4 * shape.width * shape.height for shape in capabilities.shapes if max(shape.width, shape.height) <= longest),
        default=0,
    )


def _frame_count(value, mode: VideoMode, capabilities: VideoCapabilities) -> int:
    if type(value) is not int:
        raise InvalidJob("num_frames must be a whole number", "setting.whole", setting="num_frames")
    frame_offset = capabilities.min_frames % capabilities.frame_step
    most = mode.max_frames or capabilities.max_frames
    if not capabilities.min_frames <= value <= most or (value - frame_offset) % capabilities.frame_step:
        raise InvalidJob(
            f"num_frames must be {capabilities.frame_step}k + {frame_offset}, between {capabilities.min_frames} and {most}",
            "video.frames",
            step=str(capabilities.frame_step),
            offset=str(frame_offset),
            low=str(capabilities.min_frames),
            high=str(most),
        )
    return value


def _frame_rate(value, capabilities: VideoCapabilities) -> int:
    if type(value) is not int or value != capabilities.frame_rate:
        raise InvalidJob(
            f"frame_rate must be {capabilities.frame_rate}", "video.frame_rate", rate=str(capabilities.frame_rate)
        )
    return value


def _seed(value, capabilities: VideoCapabilities) -> int | None:
    minimum = capabilities.min_seed
    maximum = capabilities.max_seed
    if value is None or value == "":
        if minimum is None or maximum is None:
            return None
        return minimum + secrets.randbelow(maximum - minimum + 1)
    if minimum is None or maximum is None:
        raise InvalidJob("This video model does not support a seed", "video.no_seed")
    if type(value) is not int:
        raise InvalidJob(
            f"seed must be a whole number between {minimum} and {maximum}", "setting.whole", setting="seed"
        )
    if not minimum <= value <= maximum:
        raise InvalidJob(
            f"seed must be a whole number between {minimum} and {maximum}",
            "setting.range",
            setting="seed",
            low=str(minimum),
            high=str(maximum),
        )
    return value


def _merged_pictures(payload: Mapping, picture_entries: list) -> list:
    """The pictures from both doors: the `pictures` field, and the unified array's picture
    kinds. A `pictures` value that is not a list is named here, before it is expanded."""
    top = payload.get("pictures")
    if top is None:
        return list(picture_entries)
    if not isinstance(top, list):
        raise InvalidJob("pictures must be a list", "setting.list", setting="pictures")
    return [*top, *picture_entries]


def _split_references(values, mode: VideoMode) -> tuple[list, list, list]:
    """The unified references array: its keyframes, its pictures, and every picture, clip
    and audio reference in the order sent, which the model reads as an order.

    A kind with its own field is named here, so a caller who puts a track or a clip in the
    array learns where it goes instead of seeing it read as a keyframe. A reference clip and
    an audio reference belong in the array only on a mode that lists them.
    """
    if not isinstance(values, list):
        raise InvalidJob("references must be a list", "setting.list", setting="references")
    keyframes, pictures, listed = [], [], []
    for value in values:
        kind = value.get("kind") if isinstance(value, Mapping) else None
        if kind in (None, KEYFRAME):
            keyframes.append(value)
        elif kind == PICTURE:
            listed.append(value)
            pictures.append(value)
        elif _lists(mode, kind):
            listed.append(value)
        elif kind == AUDIO:
            if mode.accepts_audio:
                raise InvalidJob(AUDIO_AS_TRACK, "video.audio_as_track")
            raise InvalidJob(NO_AUDIO_REFERENCE, "video.audio_not_in_references")
        elif isinstance(kind, str) and kind in _OWN_FIELD:
            refusal = _OWN_FIELD[kind]
            if _takes_own_field(mode, kind):
                raise InvalidJob(refusal.taken, f"video.{kind}_elsewhere")
            raise InvalidJob(refusal.not_taken, f"video.{kind}_not_taken")
        else:
            # Name the kind only when it is one of the studio's own words: a client's value can be
            # any size, and the refusal must not echo it.
            named = f", not {kind!r}" if isinstance(kind, str) and kind in KINDS else ""
            raise InvalidJob(
                f"references kind must be keyframe or picture{named}.", "video.reference_kind", named=named
            )
    return keyframes, pictures, listed


# What to do with a kind that does not belong in `references`, said in the refusal itself: where
# it goes when the mode takes it, and that the mode takes none when it does not, so no refusal
# points at a field that refuses it again or drops it.
class _OwnField(NamedTuple):
    taken: str
    """Where the reference goes, on a mode that takes that field."""
    not_taken: str
    """That the mode takes none, on a mode that does not."""


_OWN_FIELD = {
    IMAGE: _OwnField(
        'A video takes no image reference. Send the picture with kind "picture", or as a keyframe.',
        "A video takes no image reference. Send it as a keyframe, or remove it from references.",
    ),
    CLIP: _OwnField(
        "The clip to edit goes in clip, not in references. Move it there.",
        "This mode takes no clip to edit. Remove it from references.",
    ),
    SOURCE: _OwnField(
        "The source clip goes in source, not in references. Move it there.",
        "This mode takes no source clip. Remove it from references.",
    ),
}


def _takes_own_field(mode: VideoMode, kind: str) -> bool:
    """Whether the mode takes this kind in its own field: pictures, a clip to edit, a source."""
    if kind == IMAGE:
        return mode.max_pictures > 0 or mode.kind(PICTURE) is not None
    if kind == CLIP:
        return mode.needs_clip
    return mode.kind(SOURCE) is not None


AUDIO_AS_TRACK = "This mode takes its audio as a track. Send it in audio, not in references."
NO_AUDIO_REFERENCE = "This mode takes no audio reference. Remove it from references."


def _lists(mode: VideoMode, kind) -> bool:
    """Whether this mode takes a reference clip or an audio reference of this kind in the array."""
    if not mode.lists_media:
        return False
    return (kind == VIDEO and mode.kind(VIDEO) is not None) or (
        kind == AUDIO and mode.kind(AUDIO, REFERENCE) is not None
    )


def _refuse_keyframes(count: int, mode: VideoMode, adapter: VideoAdapter | None) -> None:
    """A mode whose record declares its references and lists no keyframe kind takes none. A
    mode whose references the studio derived keeps the model's own limit, and an effect brings
    its own image references, so an edit with one is checked by the effect."""
    declared = mode.references and not mode.derived_references
    if count > 0 and declared and adapter is None and mode.kind(KEYFRAME) is None:
        raise InvalidJob("This mode takes no keyframes. Remove them.", "video.no_keyframes")


def _references(
    values, num_frames: int, capabilities: VideoCapabilities, mode: VideoMode, *, plan: bool = False
) -> tuple[VideoReference, ...]:
    most = _most_keyframes(mode, capabilities)
    if len(values) > most:
        raise InvalidJob(f"A video can use at most {most} image references", "video.max_keyframes", high=str(most))
    # A mode that keeps its source's length pins its keyframes on the source's timeline. Only
    # the source's own limit bounds them here; the gateway checks them against the decoded clip.
    frames = num_frames or _source_frames(mode, capabilities)
    return tuple(_reference(value, frames, capabilities, plan) for value in values)


def _most_keyframes(mode: VideoMode, capabilities: VideoCapabilities) -> int:
    """The model's limit, or the mode's own when a LoRA raised it past the model's."""
    keyframe = mode.kind(KEYFRAME)
    return keyframe.maximum if keyframe is not None and mode.references else capabilities.max_references


def _check_fewest_keyframes(count: int, mode: VideoMode) -> None:
    keyframe = mode.kind(KEYFRAME)
    if keyframe is not None and count < keyframe.minimum:
        raise InvalidJob(
            f"This run needs at least {keyframe.minimum} keyframe{'' if keyframe.minimum == 1 else 's'}.",
            "video.keyframes_minimum",
            count=str(keyframe.minimum),
            keyframes="keyframe" if keyframe.minimum == 1 else "keyframes",
        )


def _source_frames(mode: VideoMode, capabilities: VideoCapabilities) -> int:
    source = mode.kind(SOURCE)
    limit = source.max_seconds if source is not None else None
    return round(limit * capabilities.frame_rate) if limit else MAX_SOURCE_FRAMES


def _pictures(values, mode: VideoMode, plan: bool = False) -> tuple[VideoPicture, ...]:
    if len(values) > mode.max_pictures:
        if not mode.max_pictures:
            raise InvalidJob("This video model takes no pictures. Use keyframes instead.", "video.no_pictures")
        raise InvalidJob(
            f"A video can use at most {mode.max_pictures} pictures", "video.max_pictures", high=str(mode.max_pictures)
        )
    return tuple(_picture(value, plan) for value in values)


def _picture(value, plan: bool = False) -> VideoPicture:
    """A picture, decoded. A plan takes a picture it is not sent, such as one that names an
    earlier result, without its bytes."""
    if not isinstance(value, Mapping):
        raise InvalidJob("Each picture must be an object", "video.picture_object")
    if plan and is_declared(value):
        return VideoPicture(str(value.get("name") or ""), b"")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob("Each picture needs a name", "video.picture_name")
    png, _, _ = _decode_png(value.get("image"))
    return VideoPicture(name.strip(), png)


def _reference(value, num_frames: int, capabilities: VideoCapabilities, plan: bool = False) -> VideoReference:
    """A keyframe, decoded. A plan checks the place and the strength of a keyframe it is not
    sent, such as one that names an earlier result, and takes it without its bytes."""
    if not isinstance(value, Mapping):
        raise InvalidJob("Each video reference must be an object", "video.reference_object")
    declared = plan and is_declared(value)
    name = value.get("name")
    if not declared and (not isinstance(name, str) or not name.strip()):
        raise InvalidJob("Each video reference needs a name", "video.reference_name")
    frame_index = value.get("frame_index")
    if type(frame_index) is not int:
        raise InvalidJob(f"frame_index must be between 0 and {num_frames - 1}", "setting.whole", setting="frame_index")
    if not 0 <= frame_index < num_frames:
        raise InvalidJob(
            f"frame_index must be between 0 and {num_frames - 1}",
            "setting.range",
            setting="frame_index",
            low="0",
            high=str(num_frames - 1),
        )
    strength = _strength(value.get("strength"), capabilities)
    if declared:
        return VideoReference(str(name or ""), b"", frame_index, strength)
    png, _, _ = _decode_png(value.get("image"))
    return VideoReference(name.strip(), png, frame_index, strength)


def _strength(value, capabilities: VideoCapabilities) -> float:
    minimum = capabilities.min_reference_strength
    maximum = capabilities.max_reference_strength
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidJob(f"strength must be between {minimum:g} and {maximum:g}", "setting.number", setting="strength")
    if not minimum <= value <= maximum:
        raise InvalidJob(
            f"strength must be between {minimum:g} and {maximum:g}",
            "setting.range",
            setting="strength",
            low=f"{minimum:g}",
            high=f"{maximum:g}",
        )
    return float(value)


def _decode_png(encoded: object) -> tuple[bytes, int, int]:
    if not isinstance(encoded, str) or not encoded:
        raise UnreadableImage("Could not read that video reference image.")
    try:
        png = ImageImportController().normalize(decode_image_base64(encoded, validate=True), convert_profile=False)
        with Image.open(io.BytesIO(png)) as image:
            return png, image.width, image.height
    except InvalidJob:
        raise
    except (binascii.Error, UnidentifiedImageError, OSError, ValueError, UnreadableImage):
        raise UnreadableImage("Could not read that video reference image.") from None
