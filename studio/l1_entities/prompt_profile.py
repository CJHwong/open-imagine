"""A Prompt Profile: the prompting rules of one target generation model.

Three things stay apart. The inference model is the language model that writes the prompt.
The target model is the generation model that will read it. The profile is the target
model's official prompting guide. A profile names no language model, so a change of the
inference model never needs the target's rules written again.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProfileMode:
    id: str
    """The target model's input mode, such as "t2va" or "ref2va"."""
    label: str
    documents: tuple[str, ...]
    """The guide files this mode reads, in order. The guide's own workflow chooses them."""
    images: str = ""
    """What a picture means in this mode, for example "the first frame". Empty: the mode
    takes no pictures, and the assistant refuses a request that carries them."""
    max_images: int = 0
    min_images: int = 0
    """The pictures the mode needs, such as both keyframes of FL2VA."""

    @property
    def takes_images(self) -> bool:
        return bool(self.images)


@dataclass(frozen=True)
class PromptProfile:
    id: str
    name: str
    target_models: tuple[str, ...]
    """The generation models whose prompts follow this guide."""
    modes: tuple[ProfileMode, ...]
    default_mode: str
    """The mode of a request that names none and carries no pictures."""
    image_mode: str
    """The mode of a request that names none and carries pictures."""
    source: str
    """Where the guide comes from, with its pinned revision."""
    duration_seconds: tuple[float, float] | None = None
    """The clip lengths the guide writes for, or None when it states none."""

    def __post_init__(self) -> None:
        ids = [mode.id for mode in self.modes]
        if len(set(ids)) != len(ids) or not ids:
            raise ValueError(f"profile {self.id} needs modes with unique ids")
        if self.default_mode not in ids or self.image_mode not in ids:
            raise ValueError(f"profile {self.id}: the default modes must be among its modes")

    def mode(self, mode_id: str) -> ProfileMode:
        for mode in self.modes:
            if mode.id == mode_id:
                return mode
        raise KeyError(mode_id)


@dataclass(frozen=True)
class PromptGuide:
    """The text of one profile mode, as the inference model reads it."""

    profile_id: str
    mode: str
    text: str
    documents: tuple[str, ...]
    source: str
