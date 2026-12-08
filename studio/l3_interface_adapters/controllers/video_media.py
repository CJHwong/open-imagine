"""Read the media a video run takes beyond its stills: reference clips, audio references, the
role of its track, and the clip it keeps.

Each of these is its own field or its own kind, never inferred. A reference clip is read for
its motion or its camera and is not changed. An audio reference is read as a sound to follow
and the model writes a new soundtrack. A track that drives the clip is kept and returned. A
source clip is the clip an extend continues or a video-to-audio run scores.
"""

import base64
import binascii
import math
from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import AUDIO, DRIVE, KEYFRAME, PICTURE, REFERENCE, ROLES, SOURCE, VIDEO, ReferenceKind
from studio.l1_entities.video_capabilities import VideoCapabilities, VideoMode
from studio.l1_entities.video_job import VideoAudio, VideoClipReference, VideoSource

MEGABYTE = 1024 * 1024


@dataclass(frozen=True)
class ListedMedia:
    """The reference clips and audio references a request listed, and the kind of every
    listed reference in the order sent. `order` is empty when the request listed neither."""

    clips: tuple[VideoClipReference, ...] = ()
    sounds: tuple[VideoAudio, ...] = ()
    order: tuple[str, ...] = ()


def listed_media(entries: list, leading_pictures: int, capabilities: VideoCapabilities) -> ListedMedia:
    """The clips and audio references among the listed references, read in the order sent.

    `entries` holds the pictures, clips and audio references of the `references` array, in
    its order, already checked against the mode. The pictures of the older `pictures` field
    go first, `leading_pictures` of them.
    """
    clips, sounds, order = [], [], [PICTURE] * leading_pictures
    for entry in entries:
        kind = entry.get("kind")
        order.append(kind)
        if kind == VIDEO:
            clips.append(_clip_reference(entry, capabilities))
        elif kind == AUDIO:
            sounds.append(decode_track(entry, capabilities))
    if not (clips or sounds):
        return ListedMedia()
    return ListedMedia(tuple(clips), tuple(sounds), tuple(order))


def _clip_reference(entry: Mapping, capabilities: VideoCapabilities) -> VideoClipReference:
    data, name = decode_media(entry, "reference clip", capabilities.max_clip_megabytes)
    return VideoClipReference(name, data, with_sound(entry))


def with_sound(entry: Mapping) -> bool:
    """Whether a reference clip brings its own sound. It has none unless the request says so."""
    value = entry.get("with_sound", False)
    if type(value) is not bool:
        raise InvalidJob("with_sound must be a boolean")
    return value


def carries_new_media(payload: Mapping) -> bool:
    """Whether a run body carries a reference clip, a listed audio reference or a source clip."""
    values = payload.get("references")
    listed = values if isinstance(values, list) else []
    return payload.get("source") is not None or any(
        isinstance(value, Mapping) and value.get("kind") in (VIDEO, AUDIO) for value in listed
    )


def track_role(value: Mapping, mode: VideoMode) -> str:
    """What the track does: the role the request names, or, without one, what a track has
    always done on this mode."""
    role = value.get("role")
    if role is None:
        return REFERENCE if mode.reference_audio else DRIVE
    if role not in ROLES:
        raise InvalidJob('The audio role must be "drive" or "reference".')
    if mode.kind(AUDIO, role) is None:
        if role == DRIVE:
            raise InvalidJob('This video model does not follow an audio track. Send it with "role": "reference".')
        raise InvalidJob('This video model does not read an audio reference. Send the track with "role": "drive".')
    return role


def track_start(value: Mapping, mode: VideoMode, role: str) -> float:
    """Where the track starts, in seconds: 0, or the request's `start_seconds` on a runtime
    that can start a drive track part way in."""
    if "start_seconds" not in value:
        return 0.0
    start = value["start_seconds"]
    kind = mode.kind(AUDIO, role)
    if kind is None or not kind.start_offset:
        raise InvalidJob("This video model starts every track at its beginning. Leave out start_seconds.")
    seconds = _seconds(start)
    if seconds is None or seconds < 0:
        raise InvalidJob("start_seconds must be a number of seconds at or above 0")
    return seconds


def _seconds(value) -> float | None:
    """A finite number of seconds, or None. JSON reads a long integer as an int too large
    for a float, so the conversion itself can fail."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
    except OverflowError:
        return None
    return seconds if math.isfinite(seconds) else None


def source_clip(value, mode: VideoMode, capabilities: VideoCapabilities) -> VideoSource | None:
    """The clip the run keeps, on a mode that takes one."""
    if mode.kind(SOURCE) is None:
        if value is not None:
            raise InvalidJob("A source clip belongs to an extend or a video-to-audio run.")
        return None
    if value is None:
        raise InvalidJob("This run needs a source clip.")
    data, name = decode_media(value, "source clip", capabilities.max_clip_megabytes)
    return VideoSource(name, data)


@dataclass(frozen=True)
class MediaCounts:
    """How many of each reference a run carries. A plan counts them without their bytes."""

    keyframes: int = 0
    pictures: int = 0
    clips: int = 0
    sounds: int = 0
    reference_track: bool = False


def check_counts(mode: VideoMode, counts: MediaCounts) -> None:
    """Each kind against its own limit and what it needs beside it, then every reference
    together against the mode's total."""
    clip_kind = mode.kind(VIDEO)
    if clip_kind is not None and counts.clips > clip_kind.maximum:
        raise InvalidJob(f"A video can use at most {clip_kind.maximum} reference clips")
    sounds = counts.sounds + counts.reference_track
    sound_kind = mode.kind(AUDIO, REFERENCE)
    if counts.sounds and sound_kind is not None:
        if sounds > sound_kind.maximum:
            raise InvalidJob(f"A video can use at most {sound_kind.maximum} audio references")
        present = {KEYFRAME: counts.keyframes, PICTURE: counts.pictures, VIDEO: counts.clips}
        _check_requires(sound_kind, present)
    total = counts.pictures + counts.clips + sounds
    if mode.max_media_references is not None and total > mode.max_media_references:
        raise InvalidJob(f"A video can use at most {mode.max_media_references} references together")


NAMES = {KEYFRAME: "a keyframe", PICTURE: "a picture", VIDEO: "a reference clip"}


def _check_requires(kind: ReferenceKind, present: Mapping[str, int]) -> None:
    missing = [NAMES.get(required, f"a {required}") for required in kind.requires if not present.get(required)]
    if missing:
        raise InvalidJob(f"An audio reference needs {' and '.join(missing)} beside it.")
    if kind.requires_any and not any(present.get(required) for required in kind.requires_any):
        names = " or ".join(NAMES.get(required, f"a {required}") for required in kind.requires_any)
        raise InvalidJob(f"An audio reference needs {names} beside it.")


def check_budget(capabilities: VideoCapabilities, sizes: list[int]) -> None:
    """Every medium of a run that carries a clip, an audio reference or a source clip,
    against one budget. A run without them keeps the limits it always had."""
    if sum(sizes) > capabilities.max_media_megabytes * MEGABYTE:
        raise InvalidJob(f"The media of one video run add up to more than {capabilities.max_media_megabytes:g} MB.")


def decode_media(value, what: str, megabytes: float) -> tuple[bytes, str]:
    """The bytes and the name of a clip sent as an object with a name and base64 data."""
    if not isinstance(value, Mapping):
        raise InvalidJob(f"The {what} must be an object with a name and data")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob(f"The {what} needs a name")
    data = _base64(value.get("data"), f"Could not read that {what}.")
    if len(data) > int(megabytes * MEGABYTE):
        raise InvalidJob(f"The {what} is larger than {megabytes:g} MB.")
    return data, name.strip()


def decode_track(value, capabilities: VideoCapabilities) -> VideoAudio:
    """An audio track or an audio reference.

    The suffix comes from the bytes, because the pipeline's decoder opens the file by its
    content and the name a browser sends is not a fact about the format.
    """
    if not isinstance(value, Mapping):
        raise InvalidJob("audio must be an object with a name and data")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob("The audio track needs a name")
    data = _base64(value.get("data"), "Could not read that audio track.")
    if len(data) > int(capabilities.max_audio_megabytes * MEGABYTE):
        raise InvalidJob(f"The audio track is larger than {capabilities.max_audio_megabytes:g} MB.")
    if not is_audio(data):
        raise InvalidJob("That file is not audio this model reads. Use WAV, MP3, FLAC, OGG, M4A or AIFF.")
    return VideoAudio(data=data, name=name.strip())


def _base64(encoded, message: str) -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise InvalidJob(message)
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidJob(message) from None


def is_audio(data: bytes) -> bool:
    """Whether the bytes start with a container signature this engine decodes.

    The engine sniffs the container again when it decodes, so this is a refusal before a
    long render can die on a text file, not a parser.
    """
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return True
    if data[:4] == b"fLaC":
        return True
    if data[:4] == b"OggS":
        return True
    # `say` writes an AIFF-C container, which the decoder reads as well as AIFF.
    if data[:4] == b"FORM" and data[8:12] in (b"AIFF", b"AIFC"):
        return True
    if data[4:8] == b"ftyp":
        return True
    if data[:3] == b"ID3":
        return True
    # An MPEG frame starts with eleven set bits, which covers the files that carry no tag.
    return len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
