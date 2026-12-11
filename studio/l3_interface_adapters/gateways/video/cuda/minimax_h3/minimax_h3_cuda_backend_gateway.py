"""MiniMax H3 on CUDA: one resident child, one clip per request. HyperFlow H3 Flash runs on the
same child and the same form, with its own transformers and schedule."""

import base64
import binascii
import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import replace

from studio.l1_entities.errors import Cancelled, InvalidJob, RejectedInput
from studio.l1_entities.lora import LoraSkip, lora_unfit
from studio.l1_entities.reference import DRIVE, REFERENCE, SOURCE, VIDEO, format_seconds
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l1_entities.video_job import (
    VideoAudio,
    VideoClipReference,
    VideoJob,
    VideoPicture,
    VideoReference,
    VideoResult,
    VideoSource,
)
from studio.l2_use_cases.boundaries.video_backend_gateway import VideoBackendGateway
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    EXTEND,
    EXTEND_SOURCE_SECONDS,
    FAST_STEPS,
    FLASH_STEPS,
    MAX_EXTEND_FRAMES,
    MOST_PIXELS,
    PICTURE_EDGE,
    REFERENCE_EDGE,
    SCORE_SOURCE_SECONDS,
    STEPS,
    TRANSFORMER_RUNS,
    VIDEO_TO_AUDIO,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_edit_prompt import edit_prompt
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import ClipFacts, with_decoded_facts


def drive_refusal(reason: str, start: float) -> str | None:
    """The sentence for a drive track the child refused, worded here from the job's own start,
    so the CUDA and Mac gateways read the same. None for a reason that is not about a drive."""
    sentences = {
        "drive_past_end": f"The soundtrack ends before its start, {format_seconds(start)} s in.",
        "drive_silent": "The audio track holds no sound H3 can decode.",
        "drive_unreadable": "H3 could not read the audio track.",
    }
    return sentences.get(reason)


def _png(reference) -> str:
    return base64.b64encode(reference.png).decode("ascii")


def _bytes(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _medium(reference: VideoPicture | VideoClipReference | VideoAudio) -> dict:
    """One reference as the child reads it: its kind, its bytes, and for a clip whether its own
    soundtrack is a reference too."""
    if isinstance(reference, VideoPicture):
        return {"kind": "picture", "png": _png(reference)}
    if isinstance(reference, VideoClipReference):
        return {"kind": "video", "data": _bytes(reference.data), "sound": reference.with_sound}
    return {"kind": "audio", "data": _bytes(reference.data)}


def stills_by_frame(job: VideoJob, name: str) -> dict[int, VideoReference]:
    """The keyframes by frame, refused when two share a frame or one falls off the clip."""
    last = job.num_frames - 1
    frames = [reference.frame_index for reference in job.references]
    if len(set(frames)) < len(frames):
        raise InvalidJob(f"{name} on CUDA takes one still per frame. Remove the second still on the same frame.")
    for reference in job.references:
        if not 0 <= reference.frame_index <= last:
            raise InvalidJob(
                f"{name} on CUDA places a still on frame 0 to {last}. Move the still at frame {reference.frame_index}."
            )
    return {reference.frame_index: reference for reference in job.references}


def timed_keyframes(job: VideoJob, name: str) -> list[dict]:
    """Every keyframe on its frame, in frame order, for the child to splice into the `ref2va`
    layout on that frame. None of them joins the references: a picture has no frame."""
    by_frame = stills_by_frame(job, name)
    return [{"png": _png(by_frame[frame]), "frame": frame} for frame in sorted(by_frame)]


def reference_keyframes(payload: dict, job: VideoJob, name: str, track) -> dict:
    """Pictures, an optional reference track, and every keyframe by its frame, on `ref2va`, as
    Viggle Remake runs them."""
    payload["pictures"] = [_png(picture) for picture in job.pictures]
    if track is not None:
        payload["audio"] = base64.b64encode(track.data).decode("ascii")
    payload["reference_keyframes"] = timed_keyframes(job, name)
    return payload


def edit_references(payload: dict, job: VideoJob, reference_edge: int) -> dict:
    """An edit on `ref2va`: the source as <Video 1> with its own sound when it has one (the run
    asks the probe), then the listed media in
    the order sent, with a reference track last, and the prompt names the edit once. The source goes on the reference edge, as a reference clip does,
    and never above the short edge of the clip being made. Through the studio on Spark on
    2026-12-09, a 1024 x 576 x 124 edit took 28.1 s a step with its source on 288 against 58.0 s
    on 576, and followed the source's camera and motion as closely."""
    assert job.source is not None  # the controller refuses an edit without its source
    payload["prompt"] = edit_prompt(job.prompt)
    source = {"kind": "video", "data": _bytes(job.source.data), "sound": True}
    payload["references"] = [source, *(_medium(reference) for reference in job.reference_media())]
    payload["reference_edge"] = min(reference_edge, job.width, job.height)
    return payload


def base_schedule(fast_mode: bool) -> tuple[int, int]:
    """The steps diffusers is asked for, and the transformer calls they make: diffusers counts
    sigma points, the final 0 among them."""
    steps = FAST_STEPS if fast_mode else STEPS
    return steps, steps - 1


def flash_schedule(fast_mode: bool) -> tuple[int, int]:
    """Flash's sampler counts transformer calls, on a grid of 4, 6 or 8."""
    if fast_mode:
        raise InvalidJob("HyperFlow H3 Flash on CUDA does not support Fast mode.")
    return FLASH_STEPS, FLASH_STEPS


def clip_payload(
    job: VideoJob,
    name: str = CAPABILITIES.name,
    schedule: Callable[[bool], tuple[int, int]] = base_schedule,
    reference_edge: int = REFERENCE_EDGE,
) -> dict:
    """One job as the child's JSON.

    A drive track becomes the clip's sound, from `audio_start_seconds` in, and the picture
    follows it. It rides on any workflow, so it changes nothing else about the run.

    Pictures run the reference workflow, with a reference track when there is one. The pipeline
    refuses a reference track on its own. A reference track steers the sound the model generates;
    the clip is not timed to it. Otherwise a still is a keyframe on its frame: the first and the
    last frame go to the pipeline as its own two, and a keyframe inside the clip goes to the child,
    which places it on that frame.

    Keyframes beside pictures run the reference workflow too, each keyframe held on its frame,
    with a reference track when there is one. A reference track beside keyframes needs a picture:
    the pipeline refuses a reference track on its own, and a keyframe sent as a picture would lose
    its frame.
    """
    if job.edit is not None:
        raise InvalidJob(f"{name} on CUDA does not support Edit.")
    if job.mode == "edit" and job.fast_mode:
        raise InvalidJob(f"{name} on CUDA has no Fast mode for Edit. Turn Fast mode off.")
    if job.mode == VIDEO_TO_AUDIO.id:
        assert job.source is not None  # the controller refuses a video-to-audio run without its source
        return source_payload(job, job.source, name, schedule)
    if job.mode == EXTEND.id:
        assert job.source is not None  # the controller refuses an extend without its source
        return source_payload(job, job.source, name, schedule)
    steps, forwards = schedule(job.fast_mode)
    payload = {
        "prompt": job.prompt,
        "width": job.width,
        "height": job.height,
        "frames": job.num_frames,
        "seed": job.seed if job.seed is not None else 0,
        "steps": steps,
        "forwards": forwards,
        "include_audio": job.include_audio,
        # Every picture, on any workflow, goes on this short edge.
        "picture_edge": PICTURE_EDGE,
    }
    track = job.audio
    if track is not None and job.audio_role == DRIVE:
        payload["audio_drive"] = base64.b64encode(track.data).decode("ascii")
        payload["audio_drive_offset"] = job.audio_start_seconds
        track = None
    if job.mode == "edit":
        return edit_references(payload, job, reference_edge)
    if job.clips or job.sounds:
        # Every listed reference in the model's order, with a reference track last. The clips
        # go on a canvas of `reference_edge` on its short side. Keyframes ride beside them on
        # their own frames, as Remake runs them.
        payload["references"] = [_medium(reference) for reference in job.reference_media()]
        payload["reference_edge"] = reference_edge
        if job.references:
            payload["reference_keyframes"] = timed_keyframes(job, name)
        return payload
    if job.references and job.pictures:
        return reference_keyframes(payload, job, name, track)
    if track is not None and job.references:
        raise InvalidJob(
            f"{name} on CUDA does not take keyframes with an audio reference and no picture. "
            "Add a picture of who or what to show, or send the track with role drive."
        )
    if track is not None and not job.pictures:
        raise InvalidJob(f"{name} on CUDA needs a picture with an audio track. Add a picture of who or what to show.")
    if job.pictures:
        payload["pictures"] = [_png(picture) for picture in job.pictures]
        if track is not None:
            payload["audio"] = base64.b64encode(track.data).decode("ascii")
    if not job.references:
        return payload
    by_frame = stills_by_frame(job, name)
    last = job.num_frames - 1
    if 0 in by_frame:
        payload["first"] = _png(by_frame[0])
    if last in by_frame and last != 0:
        payload["last"] = _png(by_frame[last])
    inside = sorted(frame for frame in by_frame if 0 < frame < last)
    if inside:
        payload["keyframes"] = [{"png": _png(by_frame[frame]), "frame": frame} for frame in inside]
    return payload


def source_payload(job: VideoJob, source: VideoSource, name: str, schedule: Callable[[bool], tuple[int, int]]) -> dict:
    """An extend, which adds `num_frames`, or a video-to-audio job, which adds none: the source
    clip, and the sizes the child may read it on. The child decodes the clip and holds its own
    facts to these limits, because the studio has no decoder on this host and a client's account
    of a clip is not evidence."""
    if job.pictures or job.audio is not None or job.clips or job.sounds or job.loras:
        raise InvalidJob("An H3 extend or video-to-audio run takes no pictures, track or LoRAs.")
    # As on the Mac: a source run's cost and quality are measured on the full schedule only.
    if job.fast_mode:
        raise InvalidJob("An H3 extend or video-to-audio run has no Fast mode. Turn Fast mode off.")
    steps, forwards = schedule(job.fast_mode)
    capabilities = CAPABILITIES
    payload = {
        "prompt": job.prompt,
        "source": base64.b64encode(source.data).decode("ascii"),
        "canvas": {
            "min": capabilities.min_dimension,
            "max": capabilities.max_dimension,
            "step": capabilities.dimension_step,
            "most_pixels": MOST_PIXELS,
        },
        "max_seconds": SCORE_SOURCE_SECONDS,
        "seed": job.seed if job.seed is not None else 0,
        "steps": steps,
        "forwards": forwards,
    }
    if job.mode == VIDEO_TO_AUDIO.id:
        if job.references:
            raise InvalidJob("An H3 video-to-audio run takes no keyframe.")
        return payload
    if job.num_frames > MAX_EXTEND_FRAMES:
        raise InvalidJob(f"{name} on CUDA extends a clip by at most {MAX_EXTEND_FRAMES} frames.")
    if len(job.references) > 1 or any(reference.frame_index != job.num_frames - 1 for reference in job.references):
        raise InvalidJob("An H3 extend takes one keyframe, on its last frame.")
    payload.update(max_seconds=EXTEND_SOURCE_SECONDS, extend_frames=job.num_frames)
    if job.references:
        payload["last"] = _png(job.references[0])
    return payload


def transformer_run(job: VideoJob, transformers: Mapping[str, str], name: str) -> dict:
    """The child fields for the transformer the job's LoRAs declare, or none."""
    declared = [(pick.id, transformers[pick.id]) for pick in job.loras if pick.id in transformers]
    if not declared:
        return {}
    lora_id, transformer = declared[0]
    if name != CAPABILITIES.name:
        raise InvalidJob(f"LoRA {lora_id} runs on H3 Base only. Switch the model to H3 Base or remove the LoRA.")
    run = TRANSFORMER_RUNS[transformer]
    # diffusers counts sigma points, one more than the transformer calls.
    return {**run, "steps": run["forwards"] + 1}


def remake_payload(job: VideoJob, name: str, schedule: Callable[[bool], tuple[int, int]]) -> dict:
    """A Remake job is an edit, laid out as Viggle runs it: the source first, with its own sound
    held in the clip as its drive rather than shown as a reference, then each painted frame as a
    picture in frame order, so the prompt's <Picture 1> is the first, and each painted frame also
    pinned on its frame. The pictures sit on the output's short edge, as the Mac reads them."""
    lora_id = job.loras[0].id
    if job.source is None or job.pictures or job.clips or job.sounds or job.audio is not None:
        raise InvalidJob(f"LoRA {lora_id} edits one source clip with its painted frames, and takes nothing else.")
    by_frame = stills_by_frame(job, name)
    painted = [by_frame[frame] for frame in sorted(by_frame)]
    # The edit places the source on the output's canvas and names the edit in the prompt; the
    # painted frames are placed here.
    payload = clip_payload(replace(job, references=()), name, schedule)
    source = payload["references"][0]
    payload["references"] = [
        {**source, "sound": False},
        *({"kind": "picture", "png": _png(still)} for still in painted),
    ]
    payload["reference_keyframes"] = [{"png": _png(still), "frame": still.frame_index} for still in painted]
    payload["picture_edge"] = min(job.width, job.height)
    # Remake keeps its source on the canvas of the clip being made, where its runs were measured;
    # no Remake run has measured the smaller edge a plain edit takes.
    payload["reference_edge"] = min(job.width, job.height)
    payload["reference_pixels"] = job.width * job.height
    payload["audio_drive"] = source["data"]
    payload["audio_drive_offset"] = 0.0
    return payload


class MinimaxH3CudaBackendGateway(VideoBackendGateway):
    def __init__(
        self,
        child: StdioChild,
        capabilities: VideoCapabilities = CAPABILITIES,
        schedule: Callable[[bool], tuple[int, int]] = base_schedule,
        reference_edge: int = REFERENCE_EDGE,
        probe: StdioChild | None = None,
        loras: LoraFiles | None = None,
        transformers: Mapping[str, str] | None = None,
    ):
        self._child = child
        self._probe = probe
        self._capabilities = capabilities
        self._schedule = schedule
        self._reference_edge = reference_edge
        self._loras = loras or LoraFiles()
        self._transformers = transformers or {}
        # What a memory check read of each clip, by the digest of its bytes, so the length check of
        # the run that follows asks the child nothing again. Facts only, never the bytes; the run
        # takes its entries out, and the oldest go once PROBED_KEPT clips wait.
        self._probed: dict[str, dict] = {}

    def capabilities(self) -> VideoCapabilities:
        return self._capabilities

    def load(self) -> None:
        self._child.wait_ready()

    def run(
        self,
        job: VideoJob,
        progress: Callable[[int, int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> VideoResult:
        if cancelled is not None and cancelled():
            raise Cancelled("Video generation was cancelled.")
        try:
            payload = self._payload(job)
        except InvalidJob as error:
            # Nothing before the request reaches the model child but a probe, so the engine is as
            # it was, and the run use case keeps a model loaded only for a RejectedInput. A LoRA
            # file gone from disk is a StudioError, the server's fault: it is not refused here, the
            # sync route answers 503 for it, and the model is released, as on main.
            raise RejectedInput(str(error)) from None

        def on_step(step: int, total: int) -> None:
            if progress is not None:
                progress(step, total, 1)

        try:
            reply = self._child.request(payload, on_step, cancelled or (lambda: False))
        except RejectedInput as error:
            sentence = drive_refusal(str(error), job.audio_start_seconds)
            if sentence is None:
                raise unfit_refusal(error) from None
            raise RejectedInput(sentence) from None
        return VideoResult(
            mp4=base64.b64decode(reply["mp4"]),
            width=int(reply["width"]),
            height=int(reply["height"]),
            num_frames=int(reply["frames"]),
            # A video-to-audio clip keeps the source's own rate.
            frame_rate=round(reply.get("frame_rate", job.frame_rate)),
            seed=job.seed,
            lora_skips=tuple(
                LoraSkip(report["id"], report["skipped"], report["total"], tuple(report["blocks"]))
                for report in reply.get("loras", ())
                if report["skipped"]
            ),
        )

    def _payload(self, job: VideoJob) -> dict:
        """The job as the child reads it, refused here when the model cannot take it."""
        if job.loras and job.audio is not None and not self._capabilities.mode(job.mode).loras_with_audio:
            raise InvalidJob("H3 applies no LoRA to a clip that follows a track. Remove the track or the LoRAs.")
        remake = transformer_run(job, self._transformers, self._capabilities.name)
        if remake:
            payload = remake_payload(job, self._capabilities.name, self._schedule)
        else:
            payload = clip_payload(job, self._capabilities.name, self._schedule, self._reference_edge)
        found = self._check_clips(payload, job.mode)
        self._sound_as_found(payload, found, job.mode)
        payload.update(remake)
        if job.loras:
            # The child loads each file itself. The path goes to it on stdin and nowhere else.
            files = self._loras.paths(job.loras)
            payload["prompt"] = self._loras.with_triggers(payload["prompt"], job.loras)
            payload["loras"] = [
                {"id": pick.id, "path": path, "scale": scale}
                for pick, (path, scale) in zip(job.loras, files, strict=True)
            ]
        return payload

    def release(self) -> None:
        self._child.stop()

    def media_facts(self, payload):
        """The payload's media as the child decodes them in memory: no clip or sound goes to disk.
        The run that follows reuses what this read of each clip, so a clip starts no second probe.
        A track without a role is a reference here, and adds rows."""
        return with_decoded_facts(payload, self._media_facts, REFERENCE)

    def forget_media_facts(self) -> None:
        """The operation ended: no clip it read waits for a run."""
        self._probed.clear()

    def _media_facts(
        self, clips: list[str], sounds: list[str], longest: float | None
    ) -> tuple[list[ClipFacts | None], list[float | None]]:
        """Each clip's facts and each sound's length in seconds, from one probe."""
        entries: list[dict[str, object]] = [
            {"index": index, "kind": "video", "data": data} for index, data in enumerate(clips)
        ]
        entries += [
            {"index": len(clips) + index, "kind": "audio", "data": data, "longest": longest}
            for index, data in enumerate(sounds)
        ]
        replies = self._probe_clips(entries)["clips"]
        return [_clip_facts(reply) for reply in replies[: len(clips)]], [
            None if "error" in reply else float(reply["seconds"]) for reply in replies[len(clips) :]
        ]

    def _probe_clips(self, clips: list[dict]) -> dict:
        """The child's reading of `clips`, asking only for those a memory check has not read. A
        sound is read each time and kept nowhere: only the length check of a clip reuses a
        reading. A loaded child answers between runs; otherwise a child that loads no weights
        answers, so a probe never costs a model load."""
        keys = [_digest(clip["data"]) if clip["kind"] == "video" else None for clip in clips]
        wanted: dict[object, dict] = {}
        for position, (clip, key) in enumerate(zip(clips, keys, strict=True)):
            if key is None:
                wanted[("sound", position)] = clip
            elif key not in self._probed:
                wanted[key] = clip
        heard: dict[int, dict] = {}
        if wanted:
            request = {"type": "probe", "clips": list(wanted.values()), "rate": self._capabilities.frame_rate}
            for slot, reading in zip(wanted, self._ask(request)["clips"], strict=True):
                facts = {name: value for name, value in reading.items() if name != "index"}
                if isinstance(slot, tuple):
                    heard[slot[1]] = facts
                else:
                    self._probed[str(slot)] = facts
        readings = [heard[position] if key is None else self._probed[key] for position, key in enumerate(keys)]
        for stale in list(self._probed)[:-PROBED_KEPT]:
            self._probed.pop(stale, None)
        return {"clips": [{"index": clip["index"], **facts} for clip, facts in zip(clips, readings, strict=True)]}

    def _ask(self, request: dict) -> dict:
        if self._child.running() or self._probe is None:
            return self._child.request(request, lambda step, total: None, lambda: False)
        try:
            return self._probe.request(request, lambda step, total: None, lambda: False)
        finally:
            self._probe.stop()

    def _check_clips(self, payload: dict, mode: str = "generate") -> dict[int, dict]:
        """Refuse a reference clip of a length the model does not take, and a source clip the
        child cannot read, before the run, from what the child decodes on the model's clock. Only
        the child can read a clip here. A loaded child answers between runs; otherwise a child
        that loads no weights answers, so a refusal never costs a model load. A clip the memory
        check read starts no probe at all. Returns what the child found of each reference clip, by
        its place among the media."""
        clips = [
            {"index": index, "kind": "video", "data": entry["data"]}
            for index, entry in enumerate(payload.get("references", ()))
            if entry["kind"] == "video"
        ]
        # The source of an extend or a video to audio is read for its readability only: the
        # child holds its length to the mode's limit itself.
        source = payload.get("source")
        sources = [{"index": len(clips), "kind": "video", "data": source}] if isinstance(source, str) else []
        # The run takes out what the memory check read of its media, on every path.
        read = [str(clip["data"]) for clip in (*clips, *sources)]
        try:
            if not read:
                return {}
            readings = self._probe_clips([*clips, *sources])["clips"]
        finally:
            for encoded in read:
                self._probed.pop(_digest(encoded), None)
        if sources and "error" in readings[-1]:
            raise InvalidJob(f"{self._capabilities.name} could not read the source clip. Send an MP4 or a MOV.")
        found = readings[: len(clips)]
        for clip in found:
            kind = self._clip_kind(mode, clip["index"])
            what = "source clip" if kind.kind == SOURCE else "reference clip"
            if "error" in clip:
                raise InvalidJob(f"{self._capabilities.name} could not read the {what}. Send an MP4 or a MOV.")
            kind.check_length(int(clip["frames"]), float(clip["rate"]))
        return {clip["index"]: clip for clip in found}

    def _sound_as_found(self, payload: dict, found: dict[int, dict], mode: str) -> None:
        """Ask for a clip's own sound only where the probe found a sound stream. A silent source
        edits without one, and the prompt names it as <Video 1> alone, as the mode's
        `when_present` label says. A silent Remake source has no soundtrack to keep, so the clip
        it makes carries none rather than a sound the model made up. A reference clip sent with
        its sound and holding none is refused by its label, before the model loads."""
        has_source = self._capabilities.mode(mode).kind(SOURCE) is not None
        videos = 0
        for index, entry in enumerate(payload.get("references", ())):
            if entry["kind"] != "video":
                continue
            videos += 1
            if found[index]["has_audio"]:
                continue
            if has_source and index == 0:
                self._silent_source(payload)
            elif entry["sound"]:
                raise InvalidJob(f"<Video {videos}> has no sound track. Turn off its soundtrack.")

    @staticmethod
    def _silent_source(payload: dict) -> None:
        source = payload["references"][0]
        payload["references"][0] = {**source, "sound": False}
        if payload.get("audio_drive") == source["data"]:
            del payload["audio_drive"], payload["audio_drive_offset"]
            payload["include_audio"] = False

    def _clip_kind(self, mode: str, index: int):
        """The rule a clip at this place among the media is held to. A mode with a source sends
        it first, so the clip there is the source and any clip after it a reference clip."""
        record = self._capabilities.mode(mode)
        source = record.kind(SOURCE)
        kind = source if source is not None and index == 0 else record.kind(VIDEO)
        assert kind is not None  # the studio refuses a clip before it reaches a mode that takes none
        return kind


def _clip_facts(reply: dict) -> ClipFacts | None:
    if "error" in reply:
        return None
    return ClipFacts(
        int(reply["width"]), int(reply["height"]), reply["frames"] / reply["rate"], bool(reply["has_audio"])
    )


# The clips a memory check read and no run has taken yet: a queue of a few jobs, not a store.
PROBED_KEPT = 16


def _digest(encoded: str) -> str:
    """The digest of a clip's bytes, so two spellings of one clip's base64 find one reading."""
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        data = encoded.encode()
    return hashlib.sha256(data).hexdigest()


def unfit_refusal(refused: RejectedInput) -> RejectedInput:
    """The child refuses a LoRA it cannot take with the counts only, as JSON, and the studio's
    `lora_unfit` words it, so CUDA and the Mac say the same. Any other refusal passes through."""
    try:
        values = json.loads(str(refused))["lora_unfit"]
    except (ValueError, TypeError, KeyError):
        return refused
    return RejectedInput(str(lora_unfit(*values)))
