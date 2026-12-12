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
# What a track on an edit has always been told. A mode that now reads a track only in a named role
# keeps this answer for a track that names none.
TRACK_ON_EDIT = "An edit changes a clip. Audio is a Generate input."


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


def check_clip_sound(entries: list, mode: VideoMode) -> None:
    """A reference clip sent `with_sound: true` on a video kind that takes clips without it. The
    refusal names the clip by its place among the clips, never by its file name: a name can say
    what a private operation holds."""
    kind = mode.kind(VIDEO)
    if kind is None or kind.with_sound:
        return
    clips = [entry for entry in entries if entry.get("kind") == VIDEO]
    for number, entry in enumerate(clips, start=1):
        if with_sound(entry):
            raise InvalidJob(
                f"This video model reads reference clip {number} without its sound. Turn its sound off.",
                "video.clip_without_sound",
                number=str(number),
            )


MEDIA_FIELDS = ("image", "data")
"""The fields that carry a medium's bytes: a still's `image`, and every other medium's `data`."""


def is_declared(value) -> bool:
    """Whether a plan entry describes a medium without sending it: no `image` and no `data`. An
    entry that names an earlier result is one, because a plan holds no key to read it."""
    return isinstance(value, Mapping) and not any(field in value for field in MEDIA_FIELDS)


def with_sound(entry: Mapping) -> bool:
    """Whether a reference clip brings its own sound. It has none unless the request says so."""
    value = entry.get("with_sound", False)
    if type(value) is not bool:
        raise InvalidJob("with_sound must be a boolean", "setting.boolean", setting="with_sound")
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
        check_role_named(mode, track_on_edit())
        return REFERENCE if mode.reference_audio else DRIVE
    if role not in ROLES:
        raise InvalidJob('The audio role must be "drive" or "reference".', "video.audio_role")
    if mode.kind(AUDIO, role) is None:
        if role == DRIVE:
            raise InvalidJob(
                'This video model does not follow an audio track. Send it with "role": "reference".',
                "video.no_drive_track",
            )
        raise InvalidJob(
            'This video model does not read an audio reference. Send the track with "role": "drive".',
            "video.no_audio_reference",
        )
    return role


def track_on_edit() -> InvalidJob:
    """The refusal a track on an edit has always had, with its code."""
    return InvalidJob(TRACK_ON_EDIT, "video.track_on_edit")


def check_role_named(mode: VideoMode, refusal: InvalidJob) -> None:
    """Refuse a track without a role on a mode whose one role is not what such a track means. The
    refusal is the caller's: the text the same request got before the mode took a track at all."""
    if mode.audio_role_required:
        raise refusal


def track_start(value: Mapping, mode: VideoMode, role: str) -> float:
    """Where the track starts, in seconds: 0, or the request's `start_seconds` on a runtime
    that can start a drive track part way in."""
    if "start_seconds" not in value:
        return 0.0
    start = value["start_seconds"]
    kind = mode.kind(AUDIO, role)
    if kind is None or not kind.start_offset:
        raise InvalidJob(
            "This video model starts every track at its beginning. Leave out start_seconds.", "video.track_start_fixed"
        )
    seconds = _seconds(start)
    if seconds is None or seconds < 0:
        raise InvalidJob(
            "start_seconds must be a number of seconds at or above 0", "setting.min", setting="start_seconds", low="0"
        )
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
            raise InvalidJob("A source clip belongs to an extend or a video-to-audio run.", "video.source_unwanted")
        return None
    if value is None:
        raise InvalidJob("This run needs a source clip.", "video.source_missing")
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
    drive_track: bool = False


def check_counts(mode: VideoMode, counts: MediaCounts) -> None:
    """Each kind against its own limit and what it needs beside it, then every reference
    together against the mode's total. A reference track counts against the audio references'
    limits; what it needs beside it is `check_track`'s, because a keyframe stands in for its
    picture."""
    clip_kind = mode.kind(VIDEO)
    if clip_kind is not None and counts.clips > clip_kind.maximum:
        raise InvalidJob(
            f"A video can use at most {clip_kind.maximum} reference clips",
            "video.max_clips",
            high=str(clip_kind.maximum),
        )
    sounds = counts.sounds + counts.reference_track
    sound_kind = mode.kind(AUDIO, REFERENCE)
    if counts.sounds and sound_kind is not None and sounds > sound_kind.maximum:
        raise InvalidJob(
            f"A video can use at most {sound_kind.maximum} audio references",
            "video.max_audio_references",
            high=str(sound_kind.maximum),
        )
    present = {KEYFRAME: counts.keyframes, PICTURE: counts.pictures, VIDEO: counts.clips, AUDIO: sounds}
    for kind in mode.references:
        counted = _kind_counts(kind, counts)
        if counted is None:
            continue
        total, listed = counted
        if total < kind.minimum:
            kinds = _plural(kind, kind.minimum)
            raise InvalidJob(
                f"This run needs at least {kind.minimum} {kinds}.",
                "video.kind_minimum",
                count=str(kind.minimum),
                kinds=kinds,
            )
        if listed:
            _check_requires(kind, present)
    total = counts.pictures + counts.clips + sounds
    if mode.max_media_references is not None and total > mode.max_media_references:
        raise InvalidJob(
            f"A video can use at most {mode.max_media_references} references together",
            "video.max_references",
            high=str(mode.max_media_references),
        )


def check_track(mode: VideoMode, counts: MediaCounts) -> None:
    """A reference track against what its kind needs beside it. A track sent with keyframes and
    no pictures is the older form of a reference run, in which every keyframe stands for a
    picture, so a keyframe counts as one here. When a picture would complete the run, the
    refusal asks for one in the words it always has."""
    kind = mode.kind(AUDIO, REFERENCE)
    if not counts.reference_track or kind is None:
        return
    present = {KEYFRAME: counts.keyframes, PICTURE: counts.pictures + counts.keyframes, VIDEO: counts.clips}
    if _required(kind, present) and not _required(kind, {**present, PICTURE: 1}):
        raise InvalidJob(
            "This video model needs a picture with an audio track. Add a picture of who or what to show.",
            "video.track_needs_picture",
        )
    _check_requires(kind, present)


def _kind_counts(kind: ReferenceKind, counts: MediaCounts) -> tuple[int, int] | None:
    """How many of this kind a run carries, and how many of them were listed beside the others,
    or None for a kind whose own field keeps its checks: keyframes, a source and an edit clip. A
    reference track counts in the total of the audio references only."""
    if kind.kind == PICTURE:
        return counts.pictures, counts.pictures
    if kind.kind == VIDEO:
        return counts.clips, counts.clips
    if kind.kind == AUDIO and kind.role == REFERENCE:
        return counts.sounds + counts.reference_track, counts.sounds
    if kind.kind == AUDIO:
        return int(counts.drive_track), int(counts.drive_track)
    return None


NAMES = {KEYFRAME: "a keyframe", PICTURE: "a picture", VIDEO: "a reference clip"}
SUBJECTS = {
    KEYFRAME: "keyframe",
    PICTURE: "picture",
    VIDEO: "reference clip",
    REFERENCE: "audio reference",
    DRIVE: "drive track",
}


def _subject(kind: ReferenceKind) -> str:
    return SUBJECTS[kind.role or kind.kind]


def _plural(kind: ReferenceKind, count: int) -> str:
    return _subject(kind) + ("" if count == 1 else "s")


def _required(kind: ReferenceKind, present: Mapping[str, int]) -> str:
    """What this kind needs beside it and the run lacks, in words, or empty: first every one of
    `requires`, then one of `requires_any`."""
    missing = [NAMES.get(required, f"a {required}") for required in kind.requires if not present.get(required)]
    if missing:
        return " and ".join(missing)
    if kind.requires_any and not any(present.get(required) for required in kind.requires_any):
        return " or ".join(NAMES.get(required, f"a {required}") for required in kind.requires_any)
    return ""


def _check_requires(kind: ReferenceKind, present: Mapping[str, int]) -> None:
    missing = _required(kind, present)
    if missing:
        subject = _subject(kind)
        article = "An" if subject[0] in "aeiou" else "A"
        raise InvalidJob(
            f"{article} {subject} needs {missing} beside it.",
            "video.requires",
            subject=f"{article} {subject}",
            missing=missing,
        )


def budgets_media(mode: VideoMode) -> bool:
    """Whether a mode checks one budget over the bytes sent in every field: a mode that lists
    media or takes a source. Any other mode, such as an effect edit, keeps the request body cap
    as its only bound, as it always has."""
    return mode.lists_media or mode.kind(SOURCE) is not None


def check_budget(capabilities: VideoCapabilities, sizes: list[int]) -> None:
    """Media against the model's one budget for a run. On a mode that `budgets_media`, a run
    checks the bytes each medium was sent as, and a plan the same bytes or the sizes a client
    declares for media it has not sent. A run that carries a clip, an audio reference or a
    source clip checks the stills again as decoded, because a still grows when it is decoded."""
    if sum(sizes) > capabilities.max_media_megabytes * MEGABYTE:
        megabytes = f"{capabilities.max_media_megabytes:g}"
        raise InvalidJob(
            f"The media of one video run add up to more than {megabytes} MB.", "video.media_budget", megabytes=megabytes
        )


def decode_media(value, what: str, megabytes: float) -> tuple[bytes, str]:
    """The bytes and the name of a clip sent as an object with a name and base64 data."""
    if not isinstance(value, Mapping):
        raise InvalidJob(f"The {what} must be an object with a name and data", "video.media_object", what=what)
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob(f"The {what} needs a name", "video.media_name", what=what)
    data = _base64(value.get("data"), what)
    if len(data) > int(megabytes * MEGABYTE):
        raise InvalidJob(
            f"The {what} is larger than {megabytes:g} MB.", "video.media_size", what=what, megabytes=f"{megabytes:g}"
        )
    return data, name.strip()


def decode_track(value, capabilities: VideoCapabilities) -> VideoAudio:
    """An audio track or an audio reference.

    The suffix comes from the bytes, because the pipeline's decoder opens the file by its
    content and the name a browser sends is not a fact about the format.
    """
    if not isinstance(value, Mapping):
        raise InvalidJob("audio must be an object with a name and data", "video.audio_object")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidJob("The audio track needs a name", "video.audio_name")
    data = _base64(value.get("data"), "audio track")
    if len(data) > int(capabilities.max_audio_megabytes * MEGABYTE):
        megabytes = f"{capabilities.max_audio_megabytes:g}"
        raise InvalidJob(f"The audio track is larger than {megabytes} MB.", "video.audio_size", megabytes=megabytes)
    if not is_audio(data):
        raise InvalidJob(
            "That file is not audio this model reads. Use WAV, MP3, FLAC, OGG, M4A or AIFF.", "video.audio_format"
        )
    return VideoAudio(data=data, name=name.strip())


def _base64(encoded, what: str) -> bytes:
    """The bytes of a medium's base64 data. The refusal names the medium, such as "audio track"."""
    if not isinstance(encoded, str) or not encoded:
        raise InvalidJob(f"Could not read that {what}.", "video.media_unreadable", what=what)
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidJob(f"Could not read that {what}.", "video.media_unreadable", what=what) from None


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


DECLARED_NUMBERS = ("seconds", "width", "height", "bytes")


def sent_sizes(payload: Mapping, *, declared: bool = False) -> list[int]:
    """The bytes of every medium a run body sends: the stills of `references` and `pictures`,
    the listed clips and audio references, the audio track and the source. A plan
    passes `declared` to count the `bytes` a client declares for an entry it sends without
    media. A run never counts them: it reads the bytes it was sent."""
    entries = [*_listed_values(payload.get("references")), *_listed_values(payload.get("pictures"))]
    entries += [payload[field] for field in ("audio", "source") if isinstance(payload.get(field), Mapping)]
    sizes = []
    for entry in entries:
        encoded = next((entry[field] for field in MEDIA_FIELDS if isinstance(entry.get(field), str)), None)
        if encoded is not None:
            sizes.append(base64_size(encoded))
        elif declared and type(entry.get("bytes")) is int:
            sizes.append(entry["bytes"])
    return sizes


def _listed_values(values) -> list[Mapping]:
    return [value for value in values if isinstance(value, Mapping)] if isinstance(values, list) else []


def base64_size(encoded: str) -> int:
    """The bytes a base64 text holds, read from its length, without decoding it."""
    return len(encoded) // 4 * 3 - (len(encoded) - len(encoded.rstrip("="))) if encoded else 0


def check_declared(entry: Mapping, mode: VideoMode, frame_rate: int, *, track_role: str = "") -> None:
    """The facts a plan entry declares for a medium it does not send, checked as the run will
    check the medium: `seconds`, `width`, `height`, `bytes`, `with_sound`, `has_audio` and
    `result_id`. A run never trusts them: it reads each fact off the medium itself. The audio
    track has no kind of its own, so its role names the kind its length is checked against."""
    for name in DECLARED_NUMBERS:
        if name in entry and not _declared_number(entry[name], name):
            if name == "seconds":
                raise InvalidJob(f"{name} must be a number at or above 0", "setting.number_min", setting=name, low="0")
            raise InvalidJob(f"{name} must be a whole number at or above 0", "setting.whole_min", setting=name, low="0")
    if "has_audio" in entry and type(entry["has_audio"]) is not bool:
        raise InvalidJob("has_audio must be a boolean", "setting.boolean", setting="has_audio")
    result_id = entry.get("result_id")
    if "result_id" in entry and (not isinstance(result_id, str) or not result_id):
        raise InvalidJob("result_id must be an operation id", "video.result_id")
    kind = AUDIO if track_role else entry.get("kind")
    if kind == VIDEO and with_sound(entry) and entry.get("has_audio") is False:
        raise InvalidJob(
            "That reference clip has no sound. Send with_sound false, or use a clip with sound.",
            "video.clip_has_no_sound",
        )
    if "seconds" in entry:
        _check_declared_length(entry["seconds"], kind, mode, frame_rate, track_role or REFERENCE)


def _declared_number(value, name: str) -> bool:
    if name == "seconds":
        seconds = _seconds(value)
        return seconds is not None and seconds >= 0
    return type(value) is int and value >= 0


def _check_declared_length(seconds: float, kind, mode: VideoMode, frame_rate: int, role: str) -> None:
    """A declared length against the kind's, in the model's frames for a clip and in
    milliseconds for a track."""
    declared = mode.kind(VIDEO) if kind == VIDEO else mode.kind(AUDIO, role) if kind == AUDIO else None
    rate = frame_rate if kind == VIDEO else 1000
    if declared is not None:
        declared.check_length(round(seconds * rate), rate)
