"""One reference contract, shared by the image and video modes.

A mode declares what it takes as references: the kinds, how many of each, where a kind
may sit, and how strong each one may be. The capability document carries this list, so a
client renders and validates the same controls the page does, without learning each
model's flags.
"""

from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob

IMAGE = "image"
KEYFRAME = "keyframe"
PICTURE = "picture"
CLIP = "clip"
AUDIO = "audio"
VIDEO = "video"
"""A clip the run reads as a reference, such as its motion or its camera. It is not a
keyframe, and the run does not change it."""
SOURCE = "source"
"""The clip a run keeps and works from: the clip it extends, or the clip it scores."""

KINDS = (IMAGE, KEYFRAME, PICTURE, CLIP, AUDIO, VIDEO, SOURCE)
LENGTH_NAMES = {SOURCE: "source clip", VIDEO: "reference clip", AUDIO: "track"}


def format_seconds(value: float) -> str:
    """A time as a person reads it, in at most two decimals: 145/24 s is "6.04", not "6.04167".
    Every time a refusal names uses it, so all runtimes word a time alike. A comparison keeps
    the exact value, so the rounding changes only the words."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


DRIVE = "drive"
"""An audio track the clip follows. The run keeps the track and returns it."""
REFERENCE = "reference"
"""An audio track the run reads as a reference. The model writes a new soundtrack."""
ROLES = (DRIVE, REFERENCE)


@dataclass(frozen=True)
class ReferenceStrength:
    """The range a reference's strength takes, and the value it opens on."""

    minimum: float
    maximum: float
    default: float
    step: float = 0.05

    def __post_init__(self) -> None:
        if not self.minimum <= self.default <= self.maximum:
            raise ValueError(f"reference strength {self.default:g} is outside {self.minimum:g} to {self.maximum:g}")
        if self.step <= 0:
            raise ValueError(f"reference strength step must be above 0, not {self.step:g}")


@dataclass(frozen=True)
class ReferenceKind:
    """One kind a mode takes as a reference.

    `positions` is None for a kind that may sit anywhere, a tuple of frame indices for a
    kind that is placed. `-1` means the last frame, so `(0, -1)` is the two ends and
    `(0,)` is the first frame. `requires` names the kinds that must be present with this
    one, such as an audio track that needs a picture. `requires_any` names kinds of which at
    least one must be present, such as an audio reference that needs a picture or a video.

    `role` says what an audio kind does: `drive` or `reference`. A mode that takes both
    publishes one audio kind per role. `max_seconds` is the longest clip or track the kind
    takes, and `min_seconds` the shortest, or None when the kind has no such limit.
    """

    kind: str
    minimum: int = 0
    maximum: int = 0
    positions: tuple[int, ...] | None = None
    strength: ReferenceStrength | None = None
    label: str = ""
    requires: tuple[str, ...] = ()
    requires_any: tuple[str, ...] = ()
    role: str = ""
    max_seconds: float | None = None
    min_seconds: float | None = None
    """The shortest clip the kind takes. A reference clip shorter than its encoder's first
    window reaches the model cut to a length no run has shown it can use, so it is refused."""
    start_offset: bool = False
    """Whether a drive track of this kind can start part way in, at the request's
    `start_seconds`. A runtime that has not wired the offset leaves it off, and a request
    that sends one is refused rather than started at the beginning."""
    with_sound: bool = True
    """Whether a reference clip of this kind may bring its own soundtrack, `with_sound: true`.
    Only a video kind sets it False; a page shows the soundtrack switch only when it is True."""

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"reference kind {self.kind!r} is not one of {', '.join(KINDS)}")
        if not self.with_sound and self.kind != VIDEO:
            raise ValueError(
                f"reference kind {self.kind!r} has no soundtrack to refuse: only a video kind sets with_sound"
            )
        if not 0 <= self.minimum <= self.maximum:
            raise ValueError(f"reference kind {self.kind!r} takes {self.minimum} to {self.maximum}")
        if self.positions is not None:
            if not self.positions:
                raise ValueError(f"reference kind {self.kind!r} declares no position")
            if any(position < -1 for position in self.positions):
                raise ValueError(f"reference kind {self.kind!r} declares a position below -1")
            if len(set(self.positions)) != len(self.positions):
                raise ValueError(f"reference kind {self.kind!r} repeats a position")
        if any(required not in KINDS for required in (*self.requires, *self.requires_any)):
            raise ValueError(f"reference kind {self.kind!r} requires an unknown kind")
        self._check_role()
        if self.max_seconds is not None and self.max_seconds <= 0:
            raise ValueError(f"reference kind {self.kind!r} takes a length above 0, not {self.max_seconds:g}")
        if self.min_seconds is not None and not 0 < self.min_seconds <= (self.max_seconds or float("inf")):
            raise ValueError(f"reference kind {self.kind!r} takes a shortest length above 0 and within its longest")

    def check_length(self, frames: int, rate: float) -> None:
        """Refuse a clip or track outside this kind's lengths, by the kind's name, in the same
        words on every runtime. The length is the one the model takes: `frames` is the count
        after the clip is resampled to the model's `rate` (samples at the sample rate, for a
        track). A container's duration is not that length. A container can read 0.92 s and hold
        21 frames at 24 fps, which the model takes as 0.875 s. A runtime never passes a length
        the client reported."""
        seconds = frames / rate
        what = LENGTH_NAMES.get(self.kind, f"{self.kind} clip")
        if self.max_seconds is not None and seconds > self.max_seconds:
            raise InvalidJob(
                f"This mode takes a {what} of at most {format_seconds(self.max_seconds)} s. Trim the clip."
            )
        if self.min_seconds is not None and seconds < self.min_seconds:
            raise InvalidJob(
                f"This mode takes a {what} of at least {format_seconds(self.min_seconds)} s. Use a longer clip."
            )

    def _check_role(self) -> None:
        if self.start_offset and self.role != DRIVE:
            raise ValueError(f"only a drive track takes a start offset, not {self.kind!r} {self.role!r}")
        if self.role and self.kind != AUDIO:
            raise ValueError(f"only an audio kind has a role, not {self.kind!r}")
        if self.kind == AUDIO and self.role not in ROLES:
            raise ValueError(f"an audio kind's role is drive or reference, not {self.role!r}")


@dataclass(frozen=True)
class Labelled:
    """The names a prompt uses for one reference. A clip with its own sound takes two."""

    kind: str
    labels: tuple[str, ...]


def check_pins(frame_indices: tuple[int, ...], source_frames: int) -> None:
    """Refuse a keyframe pinned past the source clip. The controller cannot read the clip, so
    a gateway calls this with the frame count it decoded."""
    for index in frame_indices:
        if not 0 <= index < source_frames:
            raise InvalidJob(f"A keyframe at frame {index} is outside the source clip's {source_frames} frames.")


def reference_labels(
    media: tuple[tuple[str, bool], ...],
    keyframes: int,
    numbered_keyframes: bool,
    reference_track: bool,
    source: bool = False,
    source_sound: bool = False,
) -> tuple[Labelled, ...]:
    """The prompt's names for a run's references, in the order the model packs them.

    `media` holds each picture, reference clip and audio reference as (kind, with_sound), in
    the order sent. Each kind counts on its own: <Picture n>, <Video n>, <Audio n>. A clip
    with its own sound takes an <Audio n> before its <Video n>. A model that packs keyframes
    as pictures names them first, so its pictures start after them. A reference track comes
    last, as the next <Audio n>. A `source` clip the prompt names comes first, as <Video 1>, and
    with `source_sound` its sound takes <Audio 1> before it, as a clip with its own sound does.
    """
    counts = {PICTURE: 0, VIDEO: 0, AUDIO: 0}

    def label(kind: str) -> str:
        counts[kind] += 1
        return f"<{kind.capitalize()} {counts[kind]}>"

    labelled = []
    if source:
        sound = (label(AUDIO),) if source_sound else ()
        labelled.append(Labelled(SOURCE, (*sound, label(VIDEO))))
    labelled += [Labelled(KEYFRAME, (label(PICTURE),)) for _ in range(keyframes if numbered_keyframes else 0)]
    for kind, with_sound in media:
        sound = (label(AUDIO),) if kind == VIDEO and with_sound else ()
        labelled.append(Labelled(kind, (*sound, label(kind))))
    if reference_track:
        labelled.append(Labelled("track", (label(AUDIO),)))
    return tuple(labelled)
