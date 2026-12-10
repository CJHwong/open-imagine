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

from studio.l1_entities.errors import UnreadableImage
from studio.l1_entities.reference import AUDIO, DRIVE, KEYFRAME, PICTURE, VIDEO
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


def request_media(payload: Mapping[str, object], default_role: str) -> RequestMedia | None:
    """The media of `payload`, or None when a field has a shape this cannot read. A track sent
    without a role takes `default_role`: a drive on the Mac, a reference on CUDA."""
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


ClipProbe = Callable[[list[str]], list[ClipFacts | None]]
"""Reads base64 clips in memory and returns the facts of each, or None for one it cannot read."""


def with_decoded_facts(payload: Mapping[str, object], probe: ClipProbe) -> dict[str, object]:
    """`payload` with the facts of its media as decoded, for the memory check at Run: each
    picture's size from its header, and each reference clip's and the source's size, length and
    sound from `probe`. Nothing goes to disk. A medium that cannot be read keeps no facts, so its
    cost stays at the most it can be, and the run's own checks refuse it."""
    decoded: dict[str, object] = dict(payload)
    references = [dict(entry) if isinstance(entry, Mapping) else entry for entry in _list(payload.get("references"))]
    pictures = [dict(entry) if isinstance(entry, Mapping) else entry for entry in _list(payload.get("pictures"))]
    for entry in (*pictures, *(item for item in references if _kind(item) == PICTURE)):
        if isinstance(entry, dict):
            entry.update(_picture_size(entry.get("image")))
    clips = [entry for entry in references if _kind(entry) == VIDEO and isinstance(entry.get("data"), str)]
    source = payload.get("source")
    sources = [source] if isinstance(source, Mapping) and isinstance(source.get("data"), str) else []
    found = probe([str(entry["data"]) for entry in (*clips, *sources)]) if clips or sources else []
    for entry, facts in zip(clips, found, strict=False):
        if facts is not None:
            entry.update(width=facts.width, height=facts.height, seconds=facts.seconds, has_audio=facts.has_audio)
    if sources and len(found) > len(clips) and (facts := found[len(clips)]) is not None:
        decoded.update(source_width=facts.width, source_height=facts.height)
        decoded.update(source_frames=round(facts.seconds * FPS), source_has_audio=facts.has_audio)
    # A field of another shape stays as sent, so the estimate still finds it unreadable.
    if isinstance(payload.get("references"), list):
        decoded["references"] = references
    if isinstance(payload.get("pictures"), list):
        decoded["pictures"] = pictures
    return decoded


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
