"""One reference contract, shared by the image and video modes.

A mode declares what it takes as references: the kinds, how many of each, where a kind
may sit, and how strong each one may be. The capability document carries this list, so a
client renders and validates the same controls the page does, without learning each
model's flags.
"""

from dataclasses import dataclass

IMAGE = "image"
KEYFRAME = "keyframe"
PICTURE = "picture"
CLIP = "clip"
AUDIO = "audio"

KINDS = (IMAGE, KEYFRAME, PICTURE, CLIP, AUDIO)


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
    one, such as an audio track that needs a picture.
    """

    kind: str
    minimum: int = 0
    maximum: int = 0
    positions: tuple[int, ...] | None = None
    strength: ReferenceStrength | None = None
    label: str = ""
    requires: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"reference kind {self.kind!r} is not one of {', '.join(KINDS)}")
        if not 0 <= self.minimum <= self.maximum:
            raise ValueError(f"reference kind {self.kind!r} takes {self.minimum} to {self.maximum}")
        if self.positions is not None:
            if not self.positions:
                raise ValueError(f"reference kind {self.kind!r} declares no position")
            if any(position < -1 for position in self.positions):
                raise ValueError(f"reference kind {self.kind!r} declares a position below -1")
            if len(set(self.positions)) != len(self.positions):
                raise ValueError(f"reference kind {self.kind!r} repeats a position")
        if any(required not in KINDS for required in self.requires):
            raise ValueError(f"reference kind {self.kind!r} requires an unknown kind")
