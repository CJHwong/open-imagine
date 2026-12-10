"""The media of an H3 request, read for its cost without decoding a byte.

A request lists its references in `references`, each with a `kind`, and may carry pictures in the
older `pictures` field and a track in `audio`. A plan, or a run that has decoded its media, may
add each reference's `width`, `height` and `seconds`, and `has_audio` for a clip. The cost takes
a missing fact at its most (`h3_layout.ReferenceFacts`).
"""

from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.reference import AUDIO, DRIVE, KEYFRAME, PICTURE, VIDEO
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import ReferenceFacts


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
