"""Run one owned H3 child, in the environment its script declares, with input and output held in memory."""

import base64
import io
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.lora import with_triggers
from studio.l1_entities.reference import AUDIO, DRIVE, REFERENCE, SOURCE, VIDEO, format_seconds
from studio.l1_entities.video_job import VideoClipReference, VideoPicture, VideoResult
from studio.l2_use_cases.boundaries.video_backend_gateway import VideoBackendGateway
from studio.l3_interface_adapters.gateways.preparation import build_script_environment
from studio.l3_interface_adapters.gateways.video.shared.h3_edit_prompt import edit_prompt
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import (
    ClipFacts,
    track_default,
    with_decoded_facts,
)

from .capabilities import (
    BASE,
    CAPABILITIES,
    EDIT,
    EXTEND,
    FAST_FORWARDS,
    PICTURE_SIZE,
    REFERENCE_CLIPS,
    REMAKE_FORWARDS,
    VIDEO_TO_AUDIO,
)
from .install import install
from .launcher import uv_launcher
from .media import probe_media, probe_sound
from .references import REFERENCE_EDGE
from .runtime import (
    DEFAULT_ENGINE,
    DEFAULT_MODELS,
    FLASH_PICTURE_PACK,
    MAX_RESULT_BYTES,
    REFERENCE_PACK,
    missing_pack,
    weights_ready,
)


def unfit(lora_id, applied, unaccounted):
    """Why the worker stopped before the denoise: the engine could not apply all of a LoRA."""
    if not applied and not unaccounted:
        return (
            f"H3 found no layer that it can load in LoRA {lora_id}. "
            "H3 reads LoRA files whose tensors end in lora_A.weight and lora_B.weight. No clip was made."
        )
    if not applied:
        return f"No part of LoRA {lora_id} matches a layer of H3. No clip was made."
    parts = "1 part" if unaccounted == 1 else f"{unaccounted} parts"
    return f"LoRA {lora_id} has {parts} with no matching layer in H3. No clip was made."


# A clip keeps any ratio. The shapes are the page's menu, and the largest one bounds the pixels,
# because the memory figures come from those runs. The host checks the same rule first.
MOST_PIXELS = max(shape.width * shape.height for shape in CAPABILITIES.shapes)


def _fits(width, height):
    step = CAPABILITIES.dimension_step
    sides = all(
        CAPABILITIES.min_dimension <= side <= CAPABILITIES.max_dimension and not side % step for side in (width, height)
    )
    return sides and width * height <= MOST_PIXELS


def _window(frames):
    """The engine's window for a source run: the shortest clip length that holds `frames`, within
    the clip lengths H3 makes. A longer run takes more windows of the longest length."""
    steps = -(-max(0, frames - CAPABILITIES.min_frames) // CAPABILITIES.frame_step)
    return min(CAPABILITIES.max_frames, CAPABILITIES.min_frames + steps * CAPABILITIES.frame_step)


def _probed(encoded):
    """One clip's facts, or None for one ffprobe cannot read."""
    try:
        facts = probe_media(base64.b64decode(encoded))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return None
    if not facts["frames"] or not facts["fps"] or not facts["width"] or not facts["height"]:
        return None
    seconds = facts["frames"] / facts["fps"]
    return ClipFacts(facts["width"], facts["height"], seconds, bool(facts["has_audio"]))


def _probe_media(clips, sounds, longest):
    """Each clip's facts and each sound's length, read in memory."""
    return [_probed(encoded) for encoded in clips], [_heard(encoded, longest) for encoded in sounds]


def _heard(encoded, longest):
    """A sound's length in seconds, or None for one ffprobe cannot read. It reads no further than
    `longest`, the clip being made, because the run cuts the sound there."""
    try:
        return probe_sound(base64.b64decode(encoded), longest)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return None


def _probe_source(source, kind):
    """The source's facts, and its length in frames at H3's rate, checked against the mode's
    limit. The messages name no file, because the clip of a private run is part of its settings."""
    try:
        facts = probe_media(source.data)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        raise InvalidJob("H3 could not read the source clip.") from None
    if not facts["frames"] or not facts["fps"]:
        raise InvalidJob("H3 could not read the source clip.")
    # The length the engine takes: the source's frames resampled to H3's rate, not the
    # container's duration, which can count sound that runs past the picture.
    rate = CAPABILITIES.frame_rate
    frames = round(facts["frames"] * rate / facts["fps"])
    kind.check_length(frames, rate)
    return facts, frames


def _source_canvas(source, kind):
    """The canvas the engine reads a source clip on: its own size on the 32-pixel grid."""
    facts, _ = _probe_source(source, kind)
    width, height = _scaled_canvas(facts["width"], facts["height"])
    if not _fits(width, height):
        raise InvalidJob(
            f"H3 takes a source clip whose short side is at least {CAPABILITIES.min_dimension} pixels once it "
            f"fits in {CAPABILITIES.max_dimension} pixels a side and {MOST_PIXELS} pixels."
        )
    return facts, width, height


def _scaled_canvas(width, height):
    """The source's own size on the 32-pixel grid, or, past the largest side or the pixel cap,
    the source scaled down to fit both and put on the grid. The engine reads the source onto
    this canvas. A video-to-audio run still delivers the source's own picture."""
    step = CAPABILITIES.dimension_step
    grid = [max(step, round(side / step) * step) for side in (width, height)]
    if max(grid) <= CAPABILITIES.max_dimension and grid[0] * grid[1] <= MOST_PIXELS:
        return grid[0], grid[1]
    scale = min(CAPABILITIES.max_dimension / max(width, height), (MOST_PIXELS / (width * height)) ** 0.5)
    return tuple(max(step, int(side * scale) // step * step) for side in (width, height))


def _lists_media(job):
    """Whether the job holds a reference clip or an audio reference. Only then do its pictures go in
    the ordered references, on the reference transformer. Text, keyframes and pictures alone keep
    the `pictures` field and the transformer they always ran on."""
    return bool(job.clips or job.sounds or (job.audio is not None and job.audio_role == REFERENCE))


def _ordered_references(job, edge=None):
    """The job's pictures, clips and audio references as the worker reads them, in the order the
    prompt numbers them. Each clip and sound is checked here, before the worker starts, and a
    refusal names it by its number, never by its file. `edge` is the short side a clip is read at
    when it is not the worker's default."""
    entries, clips, sounds = [], 0, 0
    for item in job.reference_media():
        if isinstance(item, VideoPicture):
            entries.append({"kind": "picture", "data": base64.b64encode(item.png).decode()})
        elif isinstance(item, VideoClipReference):
            clips += 1
            entries.append(_clip_entry(item, clips, edge))
        else:
            sounds += 1
            if not _holds_sound(item.data, job.num_frames / CAPABILITIES.frame_rate):
                raise InvalidJob(f"H3 could not read audio reference {sounds}. Choose another track.")
            entries.append({"kind": "audio", "data": base64.b64encode(item.data).decode()})
    return entries


def _holds_sound(data, longest):
    """Whether a track held in memory holds sound ffprobe can count, read no further than `longest`.
    A track it cannot read, or one that counts no time, is refused by its number before the worker
    starts, rather than by the child once the model has loaded."""
    try:
        return probe_sound(data, longest) > 0
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return False


def _generate_references(job):
    """A Generate run's ordered references. The engine reads a sound only beside a picture or a
    clip. The controller lets a keyframe stand for a picture beside an older reference track, and
    the worker would refuse that run only once its child started, so it is refused here."""
    if not (job.pictures or job.clips):
        raise InvalidJob(
            "H3 reads an audio reference beside a picture or a reference clip, and a keyframe is neither. "
            'Add a picture or a clip, or send the track with "role": "drive".'
        )
    return _ordered_references(job)


def _clip_entry(clip, number, edge):
    """One reference clip, once its length, its shape and its sound pass what the worker needs."""
    try:
        facts = probe_media(clip.data)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        raise InvalidJob(f"H3 could not read reference clip {number}.") from None
    if not (facts["frames"] and facts["fps"] and facts["width"] and facts["height"]):
        raise InvalidJob(f"H3 could not read reference clip {number}.")
    rate = CAPABILITIES.frame_rate
    REFERENCE_CLIPS.check_length(round(facts["frames"] * rate / facts["fps"]), rate)
    if not 0.25 <= facts["width"] / facts["height"] <= 4:
        raise InvalidJob(f"Reference clip {number} is wider than 4:1 or taller than 1:4. Crop it, or choose another.")
    if clip.with_sound and not facts["has_audio"]:
        raise InvalidJob(f"Reference clip {number} has no sound. Send it without its sound, or choose another.")
    entry = {"kind": "clip", "data": base64.b64encode(clip.data).decode(), "with_sound": clip.with_sound}
    return {**entry, "edge": edge} if edge else entry


def _edit_references(job):
    """What an edit sends the worker: the source as the first reference clip, then the pictures,
    clips and audio references, in the order the prompt numbers them. The worker reads the source
    at the output's short edge and cuts it to the output's length, so a source shorter than the
    output is refused here. A further clip is read at the reference edge, as on Generate."""
    if job.fast_mode:
        raise InvalidJob("An H3 edit has no Fast mode. Turn Fast mode off.")
    facts, frames = _probe_source(job.source, EDIT.kind(SOURCE))
    # The worker reads the clip on its own ratio and refuses past 4:1 only after the child starts.
    if not 0.25 <= facts["width"] / facts["height"] <= 4:
        raise InvalidJob("The source clip is wider than 4:1 or taller than 1:4. Crop it, or choose another.")
    if frames < job.num_frames:
        rate = CAPABILITIES.frame_rate
        raise InvalidJob(
            f"The source clip runs {format_seconds(frames / rate)} s, shorter than the "
            f"{format_seconds(job.num_frames / rate)} s clip to make. Choose a shorter clip, or a longer source."
        )
    clip = {"kind": "clip", "data": base64.b64encode(job.source.data).decode(), "with_sound": facts["has_audio"]}
    others = _ordered_references(job, REFERENCE_EDGE) if job.reference_media() else []
    return {"references": [clip, *others], "reference_edge": min(job.width, job.height)}


def _drive_refusal(reason, start):
    """The words for a drive the worker refused before the model loaded. The worker sends only a
    reason, so the start it names comes from the job and no setting crosses the pipe."""
    if reason == "drive_past_end":
        return f"The soundtrack ends before its start, {format_seconds(start)} s in."
    if reason == "drive_silent":
        return "The audio track holds no sound H3 can decode."
    if reason == "drive_short":
        return f"The soundtrack holds less than 0.25 s of sound after its start, {format_seconds(start)} s in."
    return "H3 could not read the audio track."


def _check_picture_shape(png: bytes) -> None:
    """The engine takes a picture within 4:1 either way, and fails the whole run on one past it."""
    with Image.open(io.BytesIO(png)) as image:
        long, short = max(image.size), min(image.size)
    if long > 4 * short:
        raise InvalidJob("H3 takes a picture no wider or taller than 4:1. Crop the picture.")


class MinimaxH3BackendGateway(VideoBackendGateway):
    def __init__(self, context, variant=BASE, transformers=None):
        self._context = context
        # The transformer a LoRA's table declares, by LoRA id: "fl2va" for Viggle Remake.
        self._transformers = transformers or {}
        # Base H3 or Flash. Both have one envelope of sizes and frames, so the checks below
        # read CAPABILITIES for either.
        self._variant = variant
        # The host offers the LoRAs of the [[minimax_h3.loras]] tables on this record.
        self._capabilities = variant.capabilities if context.capabilities is None else context.capabilities

    def capabilities(self):
        return self._capabilities

    def media_facts(self, payload):
        """The payload's media as ffprobe and the track decoder read them from memory: the bytes go
        in on a pipe or a buffer and never touch the disk, so a private run's media stay in memory.
        A track without a role takes the role this record's mode and LoRAs give it at run."""
        return with_decoded_facts(payload, _probe_media, track_default(self._capabilities, payload))

    def run(self, job, progress=None, cancelled=None):
        if cancelled and cancelled():
            raise Cancelled("H3 generation was cancelled.")
        if job.edit is not None:
            raise InvalidJob("H3 draws a new clip. It takes no clip to change.")
        listed = _lists_media(job)
        if listed:
            self._check_listed_kinds(job)
        if job.fast_mode and not self._variant.capabilities.fast_mode:
            raise InvalidJob(f"{self._variant.name} has no Fast mode. Turn Fast mode off.")
        if any(shutil.which(tool) is None for tool in ("ffmpeg", "ffprobe")):
            raise InvalidJob("Install ffmpeg and ffprobe before generating an H3 clip.")
        edit = job.mode == EDIT.id
        transformer = self._transformer(job)
        if listed and transformer:
            raise InvalidJob("H3 remakes a clip from its painted frames only. Remove the reference clips and sounds.")
        if edit:
            geometry = {**self._geometry(job), **_edit_references(job)}
        elif job.source is not None:
            geometry = self._source_geometry(job)
        else:
            geometry = self._geometry(job)
        if listed and not edit:
            geometry["references"] = _generate_references(job)
        frames = [reference.frame_index for reference in job.references]
        if (
            len(frames) > CAPABILITIES.max_references
            or len(set(frames)) != len(frames)
            or any(type(frame) is not int or not 0 <= frame < job.num_frames for frame in frames)
        ):
            raise InvalidJob(
                f"Place at most {CAPABILITIES.max_references} H3 keyframes, each on its own frame of the clip."
            )
        if any(reference.strength != 1 for reference in job.references):
            raise InvalidJob("An H3 keyframe has no strength setting. Send a strength of 1.")
        if job.seed is not None and (type(job.seed) is not int or not 0 <= job.seed < 2**32):
            raise InvalidJob("Choose an H3 seed between 0 and 4294967295.")
        # The job's own mode: an edit takes pictures on a Flash record without the picture pack too,
        # and its run names the pack it lacks.
        max_pictures = self._capabilities.mode(job.mode).max_pictures
        # Pictures beside a clip or a sound run on the reference pack, which the check below names.
        picture_pack = self._variant.picture_pack if job.pictures and not listed else None
        if picture_pack and not max_pictures:
            raise InvalidJob(
                f"{self._variant.name} takes pictures only with its picture pack, {picture_pack}. "
                "Install the pack and restart the server."
            )
        if len(job.pictures) > max_pictures:
            raise InvalidJob(f"{self._variant.name} takes at most {max_pictures} pictures.")
        for picture in job.pictures:
            _check_picture_shape(picture.png)
        loras = self._lora_files(job)
        forwards = REMAKE_FORWARDS if transformer else FAST_FORWARDS if job.fast_mode else self._variant.forwards
        settings = self._context.settings
        engine = Path(settings.get("engine_dir", DEFAULT_ENGINE)).expanduser()
        models = Path(settings.get("model_dir", DEFAULT_MODELS)).expanduser()
        if not (engine / "scripts" / "generate_staged.py").is_file():
            raise InvalidJob(
                'Install the pinned H3 engine source first, as "Install the engine" in the H3 setup guide says. '
                "Or pick another Video model."
            )
        uv = uv_launcher()
        name = self._variant.name
        if not weights_ready(models, self._variant.pack):
            raise InvalidJob(
                f'{name} weights are incomplete. Complete them as "{self._variant.setup_step}" in the H3 setup '
                "guide says. Or pick another Video model."
            )
        if picture_pack and (refusal := missing_pack(models, picture_pack)):
            raise InvalidJob(f"{refusal} Or remove the pictures.")
        # Remake runs on the first pack, which the check above found whole.
        if (edit or listed) and not transformer:
            self._check_reference_pack(models)
        seed = job.seed if job.seed is not None else secrets.randbelow(2**32)
        # On an extend, the one keyframe ends the clip, and the worker reads -1 as that frame.
        ending = job.mode == EXTEND.id
        prompt = with_triggers(job.prompt, job.loras, self._capabilities.loras)
        # The stills and the track travel without their names, which the engine has no use for.
        request = json.dumps(
            {
                "prompt": edit_prompt(prompt) if edit else prompt,
                **geometry,
                "seed": seed,
                "keyframes": [
                    {"frame": -1 if ending else reference.frame_index, "png": base64.b64encode(reference.png).decode()}
                    for reference in sorted(job.references, key=lambda reference: reference.frame_index)
                ],
                # In the order the prompt numbers them, after the keyframes. An edit, and a clip
                # with a reference clip or sound, sends its pictures in its ordered references.
                "pictures": []
                if edit or listed
                else [base64.b64encode(picture.png).decode() for picture in job.pictures],
                "picture_size": PICTURE_SIZE,
                # A track to follow. A track that is an audio reference goes in the references.
                "audio": base64.b64encode(job.audio.data).decode()
                if job.audio is not None and job.audio_role == DRIVE
                else None,
                "audio_start": job.audio_start_seconds,
                "include_audio": job.include_audio,
                # The clip an extend or a video-to-audio run continues. An edit's goes in its references.
                "source": base64.b64encode(job.source.data).decode() if job.source is not None and not edit else None,
                "transformer": transformer,
                "loras": loras,
                "forwards": forwards,
                "flash": self._variant.flash,
            }
        ).encode()
        output = bytearray()
        buffered = ""

        def receive(chunk):
            if len(output) + len(chunk) > MAX_RESULT_BYTES:
                raise InvalidJob("H3 returned a clip larger than its output limit.")
            output.extend(chunk)

        def consume(text):
            nonlocal buffered
            buffered += text
            if len(buffered) > 16384:
                raise InvalidJob("H3 returned an invalid progress stream.")
            while "\n" in buffered:
                line, buffered = buffered.split("\n", 1)
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if (
                    isinstance(event, dict)
                    and event.get("event") == "step"
                    and type(event.get("step")) is int
                    and type(event.get("total")) is int
                    and 0 < event["step"] <= event["total"]
                    # A source run of more than one window counts the steps of all of them.
                    and (event["total"] == forwards or (job.source is not None and event["total"] % forwards == 0))
                    and progress
                ):
                    progress(event["step"], event["total"], seed)
                if isinstance(event, dict) and event.get("event") == "rejected":
                    raise InvalidJob(_drive_refusal(event.get("reason"), job.audio_start_seconds or 0.0))
                if (
                    isinstance(event, dict)
                    and event.get("event") == "lora_unfit"
                    and type(event.get("index")) is int
                    and 0 <= event["index"] < len(job.loras)
                    and type(event.get("applied")) is int
                    and type(event.get("unaccounted")) is int
                ):
                    raise InvalidJob(unfit(job.loras[event["index"]].id, event["applied"], event["unaccounted"]))

        self._context.run_process(
            [uv, "run", "--script", str(Path(__file__).with_name("worker.py")), str(engine), str(models)],
            cancelled=cancelled,
            consume=consume,
            input_bytes=request,
            consume_output=receive,
            terminate_group=True,
            timeout_seconds=7200,
            environment={"HF_HUB_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"},
            failure_message=lambda code, lines: f"H3 generation failed ({code}). No clip was saved.",
        )
        if len(output) < 12 or output[4:8] != b"ftyp":
            raise InvalidJob("H3 did not return an MP4 clip.")
        if job.source is None:
            return VideoResult(bytes(output), job.width, job.height, job.num_frames, job.frame_rate, seed)
        # A source run's size, length and rate come from its clip, so the result reports what it
        # delivers. A video-to-audio run keeps the source's picture and its rate. A rate that
        # varies rounds to no whole number that gives the length, so the length goes as measured.
        try:
            delivered = probe_media(bytes(output))
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
            raise InvalidJob("H3 did not return a readable MP4 clip.") from None
        return VideoResult(
            bytes(output),
            delivered["width"],
            delivered["height"],
            delivered["frames"],
            round(delivered["fps"]),
            seed,
            duration=delivered["duration"],
        )

    def _geometry(self, job):
        if (
            not _fits(job.width, job.height)
            or not CAPABILITIES.min_frames <= job.num_frames <= CAPABILITIES.max_frames
            or (job.num_frames - CAPABILITIES.min_frames) % CAPABILITIES.frame_step
            or job.frame_rate != 24
        ):
            raise InvalidJob(
                f"Choose an H3 size of {CAPABILITIES.min_dimension}-{CAPABILITIES.max_dimension} pixels a side "
                f"on the {CAPABILITIES.dimension_step} pixel grid, with at most {MOST_PIXELS} pixels, "
                f"and a {CAPABILITIES.min_frames}-{CAPABILITIES.max_frames} frame clip at 24 fps."
            )
        return {"width": job.width, "height": job.height, "frames": job.num_frames}

    def _source_geometry(self, job):
        """The canvas and the window of an extend, which adds `num_frames`, or of a
        video-to-audio run, which adds none and makes the sound of every source frame."""
        mode = EXTEND if job.mode == EXTEND.id else VIDEO_TO_AUDIO
        facts, width, height = _source_canvas(job.source, mode.kind(SOURCE))
        if job.pictures or job.audio is not None or job.loras:
            raise InvalidJob("An H3 extend or video-to-audio run takes no pictures, track or LoRAs.")
        if job.fast_mode:
            raise InvalidJob("An H3 extend or video-to-audio run has no Fast mode. Turn Fast mode off.")
        if mode is VIDEO_TO_AUDIO:
            if job.references:
                raise InvalidJob("An H3 video-to-audio run takes no keyframe.")
            return {"width": width, "height": height, "frames": _window(round(facts["duration"] * 24))}
        if len(job.references) > 1 or any(reference.frame_index != job.num_frames - 1 for reference in job.references):
            raise InvalidJob("An H3 extend takes one keyframe, on its last frame.")
        window = _window(job.num_frames + 1)
        return {"width": width, "height": height, "frames": window, "extend_frames": job.num_frames}

    def _transformer(self, job):
        """The transformer the job's LoRAs declare, or None for the model's own."""
        declared = [(pick.id, self._transformers[pick.id]) for pick in job.loras if pick.id in self._transformers]
        if not declared:
            return None
        lora_id, transformer = declared[0]
        if self._variant.flash:
            raise InvalidJob(f"LoRA {lora_id} runs on H3 Base only. Switch the model to H3 Base or remove the LoRA.")
        return transformer

    def _check_listed_kinds(self, job):
        """A record without the reference pack lists no clip or audio reference, and the controller
        refuses them first. A run that reaches here without the kind is refused the same way."""
        mode = self._capabilities.mode(job.mode)
        sounds = job.sounds or job.audio_role == REFERENCE
        if not (job.clips and mode.kind(VIDEO) is None) and not (sounds and mode.kind(AUDIO, REFERENCE) is None):
            return
        # On Flash, Generate and Edit take them with the pack, so the refusal names it.
        if self._variant.flash and mode.id in ("generate", "edit"):
            raise InvalidJob(
                f"{self._variant.name} takes reference clips and audio references only with its reference pack, "
                f"{self._reference_pack()}. Install the pack and restart the server."
            )
        raise InvalidJob(f"An H3 {mode.label.lower()} run takes no reference clip or audio reference.")

    def _reference_pack(self):
        return FLASH_PICTURE_PACK if self._variant.flash else REFERENCE_PACK

    def _check_reference_pack(self, models):
        """An edit reads its source on the Ref2VA transformer, a second download for either model.
        A clip with a reference clip or sound runs on it too."""
        if refusal := missing_pack(models, self._reference_pack()):
            raise InvalidJob(refusal)

    def _lora_files(self, job):
        """Each pick as the file and the scale the engine loads, in the order picked.

        A missing file is refused by its id. Nothing goes to the log, because the pick of a
        private operation is part of its settings.
        """
        audio = job.audio is not None or job.sounds
        if job.loras and audio and not self._capabilities.mode(job.mode).loras_with_audio:
            raise InvalidJob("H3 applies no LoRA to a clip that follows a track. Remove the track or the LoRAs.")
        loras = []
        for pick in job.loras:
            path = self._context.lora_paths.get(pick.id)
            if path is None:
                raise InvalidJob(f"H3 has no LoRA called {pick.id}.")
            # os.path.isfile is False on any OSError. Path.is_file raises on a folder that it
            # cannot read, and that error names the path.
            if not os.path.isfile(path):
                raise InvalidJob(
                    f"The weights of LoRA {pick.id} are not on disk. Check its path under [[minimax_h3.loras]]."
                )
            loras.append({"path": path, "scale": pick.strength})
        return loras

    def prepare(self) -> None:
        """Install what a run reads and must not fetch: the engine, the weights, the environment."""
        settings = self._context.settings
        install(
            Path(settings.get("engine_dir", DEFAULT_ENGINE)).expanduser(),
            Path(settings.get("model_dir", DEFAULT_MODELS)).expanduser(),
            self._variant.pack,
        )
        build_script_environment(Path(__file__).with_name("worker.py"))

    def load(self) -> None:
        """Nothing to load: the owned child starts and exits inside one run."""

    def release(self):
        # The owned child exits before run returns, including cancellation and failure.
        pass
