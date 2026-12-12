"""The media of an H3 request, read for its cost without decoding a byte.

A request lists its references in `references`, each with a `kind`, and may carry pictures in the
older `pictures` field and a track in `audio`. A plan, or a run that has decoded its media, may
add each reference's `width`, `height` and `seconds`, and `has_audio` for a clip. The cost takes
a missing fact at its most (`h3_layout.ReferenceFacts`).
"""

import base64
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from PIL import Image, UnidentifiedImageError

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l1_entities.reference import AUDIO, DRIVE, KEYFRAME, PICTURE, VIDEO
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import FPS, ReferenceFacts


@dataclass(frozen=True)
class RequestMedia:
    """The keyframes of a request, and its other references in the order the model packs them.
    `sound_track` is a track in the reference role, which adds rows; a drive fills the target's
    own sound rows and adds none."""

    keyframes: int
    references: tuple[ReferenceFacts, ...]
    sound_track: ReferenceFacts | None = None

    @property
    def pictures(self) -> int:
        return sum(facts.kind == PICTURE for facts in self.references)

    @property
    def clips(self) -> int:
        return sum(facts.kind == VIDEO for facts in self.references)

    @property
    def sounds(self) -> int:
        """The listed sounds, not the track."""
        return sum(facts.kind == AUDIO for facts in self.references)


def track_default(capabilities: VideoCapabilities, payload: Mapping[str, object]) -> str:
    """The role a track sent without one takes in `payload`, as the run reads it: the mode's own,
    or the soundtrack under a picked LoRA that takes the pictures away. A request whose mode or
    LoRAs this cannot read is refused at run, and keeps the role that adds no rows."""
    try:
        mode = capabilities.mode(str(payload.get("mode") or "generate"))
        mode = capabilities.with_loras(mode, capabilities.parse_loras(payload.get("loras"), mode.id))
    except InvalidJob:
        return DRIVE
    return mode.default_audio_role or DRIVE


def request_media(payload: Mapping[str, object], default_role: str) -> RequestMedia | None:
    """The media of `payload`, or None when a field has a shape this cannot read. A track sent
    without a role takes `default_role`, which `track_default` reads off the model's record."""
    references = payload.get("references") or []
    pictures = payload.get("pictures") or []
    if not isinstance(references, list) or not isinstance(pictures, list):
        return None
    if not all(isinstance(entry, Mapping) for entry in (*references, *pictures)):
        return None
    keyframes = sum(entry.get("kind") in (None, KEYFRAME) for entry in references)
    listed = [_facts(entry, entry["kind"]) for entry in references if entry.get("kind") not in (None, KEYFRAME)]
    leading = [_facts(entry, PICTURE) for entry in pictures]
    found = [facts for facts in (*leading, *listed) if facts is not None]
    if len(found) < len(leading) + len(listed):
        return None
    return RequestMedia(keyframes, tuple(found), _sound_track(payload, default_role))


def _facts(entry: Mapping, kind: object) -> ReferenceFacts | None:
    if kind not in (PICTURE, VIDEO, AUDIO):
        return None
    width, height = _positive(entry.get("width")), _positive(entry.get("height"))
    known = width is not None and height is not None
    # A clip's sound rides when asked for, unless the clip is known to have none.
    sound = kind == VIDEO and entry.get("with_sound") is True and entry.get("has_audio") is not False
    return ReferenceFacts(
        str(kind),
        int(width) if known and width else None,
        int(height) if known and height else None,
        seconds=_positive(entry.get("seconds")),
        sound=sound,
    )


def _positive(value: object) -> float | None:
    """A positive number, or None for anything else."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def _sound_track(payload: Mapping[str, object], default_role: str) -> ReferenceFacts | None:
    """A track in the reference role. A drive adds no rows, and `has_audio` stands in for a track
    with `audio_role` beside it."""
    track = payload.get("audio")
    sent = track if isinstance(track, Mapping) else {}
    if sent.get("role") == DRIVE:
        return None
    if payload.get("has_audio") is True:
        role = payload.get("audio_role") or default_role
    elif track:
        role = sent.get("role") or default_role
    else:
        return None
    return None if role == DRIVE else ReferenceFacts(AUDIO, seconds=_positive(sent.get("seconds")))


@dataclass(frozen=True)
class ClipFacts:
    """What a runtime decoded of one clip, in memory."""

    width: int
    height: int
    seconds: float
    has_audio: bool


MediaProbe = Callable[[list[str], list[str], float | None], tuple[list[ClipFacts | None], list[float | None]]]
"""Reads base64 clips and sounds in memory, in one pass of the runtime's reader. It returns each
clip's facts and each sound's length in seconds, or None for one it cannot read. A sound past the
third argument, the length of the clip being made, may be read as that length: both runtimes cut
a sound to it."""

# What a request may say about its own media. At Run only the decoded bytes say it.
ENTRY_FACTS = ("width", "height", "seconds", "has_audio")
SOURCE_FACTS = ("source_width", "source_height", "source_frames", "source_has_audio")


def with_decoded_facts(payload: Mapping[str, object], probe: MediaProbe, default_role: str) -> dict[str, object]:
    """`payload` with the facts of its media as decoded, for the memory check at Run: each
    picture's and each keyframe's size from its header, each reference clip's and the source's size, length and sound,
    and each sound's length, from `probe`. Nothing goes to disk.

    Every fact the request sent is dropped first: a browser's account of a file is not evidence,
    and a short `seconds` on a long track would lower the figure. `with_sound` stays, because it
    is the caller's choice, not a fact. A medium that cannot be read keeps no facts, so its cost
    takes the most it can be, and the run's own checks refuse it. A track is read only when it
    adds rows, in the reference role; `default_role` is the role of a track sent without one."""
    decoded = {name: value for name, value in payload.items() if name not in SOURCE_FACTS}
    references = [
        _without_facts(entry) if isinstance(entry, Mapping) else entry for entry in _list(payload.get("references"))
    ]
    pictures = [
        _without_facts(entry) if isinstance(entry, Mapping) else entry for entry in _list(payload.get("pictures"))
    ]
    # A Remake sends each keyframe again as a picture, so its size adds rows there.
    for entry in (*pictures, *(item for item in references if _kind(item) in (PICTURE, KEYFRAME, None))):
        if isinstance(entry, dict):
            entry.update(_picture_size(entry.get("image")))
    clips = [entry for entry in references if _kind(entry) == VIDEO and isinstance(entry.get("data"), str)]
    source = payload.get("source")
    sources = [source] if isinstance(source, Mapping) and isinstance(source.get("data"), str) else []
    sounds = [entry for entry in references if _kind(entry) == AUDIO and isinstance(entry.get("data"), str)]
    sent = payload.get("audio")
    if isinstance(sent, Mapping):
        track = decoded["audio"] = _without_facts(sent)
        if isinstance(track.get("data"), str) and _sound_track(payload, default_role):
            sounds.append(track)
    read = [str(entry["data"]) for entry in (*clips, *sources)]
    heard = [str(entry["data"]) for entry in sounds]
    found, lengths = probe(read, heard, _target_seconds(payload)) if read or heard else ([], [])
    for entry, facts in zip(clips, found, strict=False):
        if facts is not None:
            entry.update(width=facts.width, height=facts.height, seconds=facts.seconds, has_audio=facts.has_audio)
    if sources and len(found) > len(clips) and (facts := found[len(clips)]) is not None:
        decoded.update(source_width=facts.width, source_height=facts.height)
        decoded.update(source_frames=round(facts.seconds * FPS), source_has_audio=facts.has_audio)
    for entry, seconds in zip(sounds, lengths, strict=False):
        if seconds is not None:
            entry["seconds"] = seconds
    # A field of another shape stays as sent, so the estimate still finds it unreadable.
    if isinstance(payload.get("references"), list):
        decoded["references"] = references
    if isinstance(payload.get("pictures"), list):
        decoded["pictures"] = pictures
    return decoded


def _without_facts(entry: Mapping) -> dict:
    """A copy of a media entry without the facts a request may claim."""
    return {name: value for name, value in entry.items() if name not in ENTRY_FACTS}


def _target_seconds(payload: Mapping[str, object]) -> float | None:
    """The length of the clip being made, when the request names it."""
    frames = _positive(payload.get("num_frames"))
    return frames / FPS if frames is not None else None


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _kind(entry: object) -> object:
    return entry.get("kind") if isinstance(entry, Mapping) else None


def _picture_size(encoded: object) -> dict[str, int]:
    """A picture's size from its header, read in memory, or nothing for bytes that are no image:
    the controller refuses those itself. A header past Pillow's pixel limit is refused here, with
    the controller's own answer, because Pillow raises it while it opens the header."""
    if not isinstance(encoded, str):
        return {}
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            return {"width": image.width, "height": image.height}
    except Image.DecompressionBombError:
        raise UnreadableImage("Could not read that image.") from None
    except (ValueError, OSError, UnidentifiedImageError):
        return {}
