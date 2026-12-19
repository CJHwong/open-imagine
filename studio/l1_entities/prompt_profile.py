"""A Prompt Profile: the prompting rules of one target generation model.

Three things stay apart. The inference model is the language model that writes the prompt.
The target model is the generation model that will read it. The profile is the target
model's official prompting guide. A profile names no language model, so a change of the
inference model never needs the target's rules written again.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FileLabel:
    """A label the guide binds to a file that a request to the assistant cannot carry."""

    name: str
    """The label's name, such as "Audio" for `<Audio N>`."""
    task_types: tuple[str, ...] = ()
    """The guide's task types that need such a file, such as "audio reuse"."""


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
    unattached_labels: tuple[FileLabel, ...] = ()
    """The labels of the files the guide binds but a request cannot carry, such as `<Audio N>`
    and `<Video N>`. The assistant receives pictures only, so such a label and its task types
    are valid only when the request's own text names the label."""
    brief: str = ""
    """What the guide does not say about this mode, for the inference model. A mode that the
    studio adds, such as Extend, has no section in the guide."""
    reference_brief: str = ""
    """What the model is told when the plan names no keyframe: each picture is a reference, not
    a frame of the target video. A plan that names a keyframe speaks for itself."""
    picture_labels: bool = True
    """Whether the target model's prompt names each picture as `<Picture N>`. False: the picture
    is only a frame anchor or a reference for the writer, and the prompt names no picture label."""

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
