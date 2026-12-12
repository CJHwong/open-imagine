"""What a backend can do, declared as data.

The page draws its controls from this and nothing else, so a backend that lacks
a mode or a parameter simply does not show it. The same declaration checks every
job before it reaches the backend.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob, InvalidSetting, UnsupportedMode
from studio.l1_entities.estimate_stages import Stage, check_parts
from studio.l1_entities.image_job import OptionValue
from studio.l1_entities.lora import Lora, LoraUse, check_offer, parse_loras
from studio.l1_entities.reference import IMAGE, ReferenceKind, ReferenceStrength
from studio.l1_entities.template_translation import TemplateTranslation


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


@dataclass(frozen=True)
class ParamSpec:
    """One setting of a mode: a number in a range, one of a list, or free text."""

    id: str
    kind: str  # "number", "choice" or "text"
    default: OptionValue
    minimum: float | None = None
    maximum: float | None = None
    integer: bool = False
    step: float | None = None  # the input's increment on the page
    choices: tuple[Choice, ...] = ()
    # A guidance scale that a negative prompt depends on: the value the page
    # raises it to while a negative prompt is set. None means no dependence.
    with_negative: float | None = None
    match_first_reference_dimensions: bool = False
    # The name this setting had before, which an older caller may still send. Its value counts
    # only when the request leaves `id` out, and a number below `minimum` is raised to it: the
    # engine read such a value as the minimum. Empty means the setting had no other name.
    former_id: str = ""

    def raw_value(self, raw: Mapping[str, str]) -> str | None:
        """The request's value for this setting, under its own name or else its former one. A blank
        value under its own name is no value, as `parse` reads it."""
        own = raw.get(self.id)
        if (own is not None and str(own).strip()) or not self.former_id or self.former_id not in raw:
            return own
        return self._raised(raw[self.former_id])

    def _raised(self, text: str) -> str:
        try:
            number = float(text)
        except ValueError:
            return text
        return str(self.minimum) if self.minimum is not None and number < self.minimum else text

    def parse(self, raw: str | None) -> OptionValue:
        """A raw form value as this setting's value. A blank value takes the default."""
        text = (raw or "").strip()
        if self.kind == "text":
            return text
        if not text:
            return self.default
        if self.kind == "choice":
            return self._parse_choice(text)
        return self._parse_number(text)

    def _parse_choice(self, text: str) -> str:
        values = [choice.value for choice in self.choices]
        if text not in values:
            raise InvalidSetting(f"{self.id} must be one of {', '.join(values)}", "setting.choice", setting=self.id)
        return text

    def _parse_number(self, text: str) -> float | int:
        try:
            number = float(text)
        except ValueError:
            raise InvalidSetting(f"{self.id} must be a number", "setting.number", setting=self.id) from None
        if self.integer and not number.is_integer():
            raise InvalidSetting(f"{self.id} must be a whole number", "setting.whole", setting=self.id)
        self._check_range(number)
        return int(number) if self.integer else number

    def _check_range(self, number: float) -> None:
        low, high = self.minimum, self.maximum
        if low is not None and high is not None and not low <= number <= high:
            raise InvalidSetting(
                f"{self.id} must be between {_plain(low)} and {_plain(high)}",
                "setting.range",
                setting=self.id,
                low=_plain(low),
                high=_plain(high),
            )
        if low is not None and number < low:
            raise InvalidSetting(
                f"{self.id} must be at least {_plain(low)}", "setting.min", setting=self.id, low=_plain(low)
            )
        if high is not None and number > high:
            raise InvalidSetting(
                f"{self.id} must be at most {_plain(high)}", "setting.max", setting=self.id, high=_plain(high)
            )


@dataclass(frozen=True)
class LookRow:
    """A row of Look choices. A row takes one choice, and it adds one sentence after the prompt.

    `avoids` gives an option, by name, a part for the negative prompt. It is
    for a backend with a negative prompt, and only where a test showed that
    the avoid part adds what the sentence alone cannot, since it doubles the
    time of each image.
    """

    name: str
    options: tuple[tuple[str, str], ...]
    avoids: tuple[tuple[str, str], ...] = ()


TEMPLATE_BLANK = re.compile(r"\{\{([^{}\n]+)\}\}")
"""A blank in a template's text: `{{name}}`. Square brackets stay free for the prompt, where
some models read them as their own syntax."""
REGION_MARKER = "[the region you marked]"
"""The page's token for a drawn region. It is not a blank: the page writes the number of the
image that holds the mark in its place before a run, so it never reaches a model. A client of
the API has no page, so it fills the marker in `template_values` under this name."""


@dataclass(frozen=True)
class Template:
    """A tested starting prompt. Its text marks each blank to fill as `{{name}}`."""

    name: str
    hint: str
    text: str
    min_references: int = 0
    translations: tuple[TemplateTranslation, ...] = ()


@dataclass(frozen=True)
class Estimate:
    """The constants behind the time estimate under the run button.

    Seconds per step at one megapixel, how that grows with the pixel count, and
    the fixed cost of a run, paid once per image or once per batch.
    `match_cap` bounds the side of an output sized from its reference.
    `two_pass` says the step cost was measured with guidance above 1, which
    runs two passes per step. The page halves or doubles it from there.
    `per_reference` is how much one more reference multiplies the step cost: each
    one is encoded and attended to, so a mode that takes several needs it. A
    marked region rides as one more reference. `per_reference_ratio` is how much
    of the step cost each reference adds for each unit of its aspect ratio past
    1:1, for an engine that reads a long reference at more pixels than a square
    one. `strength_scales_steps` says a starting image shortens the schedule
    according to the selected strength. `reference_short_edge` is the (low, high) range an
    engine resizes each reference's short edge into, for an engine that attends to every
    reference pixel: the step cost then reads the output's pixels plus each reference's pixels
    at that size. `per_reference_seconds` is the fixed cost of each reference an image carries,
    such as its encode, paid once for each image. `fixed_parts` names the pieces of `overhead`, such
    as the text encode and the decode, in seconds that add up to it. A plan reports them
    as stages; an empty tuple reports one "fixed" stage.
    """

    step_cost: float
    exponent: float
    overhead: float
    overhead_per_image: bool
    match_cap: int | None = None
    two_pass: bool = False
    per_reference: float = 0.0
    strength_scales_steps: bool = False
    per_reference_ratio: float = 0.0
    fixed_parts: tuple[Stage, ...] = ()
    reference_short_edge: tuple[int, int] | None = None
    per_reference_seconds: float = 0.0

    def __post_init__(self):
        check_parts(self.fixed_parts, self.overhead, "The overhead")
        if self.reference_short_edge is not None:
            low, high = self.reference_short_edge
            if not 0 < low <= high:
                raise ValueError(f"reference_short_edge needs 0 < low <= high, not {self.reference_short_edge}")
        if self.per_reference_seconds and self.fixed_parts:
            # The parts split the overhead alone, so a reference cost would land in one of them.
            raise ValueError("per_reference_seconds cannot be split into fixed_parts")


@dataclass(frozen=True)
class ModeSpec:
    id: str
    label: str
    params: tuple[ParamSpec, ...]
    min_references: int = 0
    max_references: int = 0
    prompt_hint: str = ""
    prompt_required: str = "A prompt is required."
    looks: tuple[LookRow, ...] = ()
    templates: tuple[Template, ...] = ()
    estimate: Estimate | None = None
    region_marking: bool = False
    """The page offers the draw tool for this mode, and appends the marked region
    as the last image of the run. Only a mode whose model was tested with a
    region gets it: the page hides the tool where it is not declared. The mask
    rides as one more reference, so the mode needs a slot for it: max_references
    has to leave room past min_references."""

    each_reference: bool = False
    """Several references may mean two things, and the page offers both only where this
    says so: composed into one picture, which is the default, or edited one at a time,
    each reference getting its own result from the same prompt. A mode that edits one
    picture at a time, or that reads several as one scene, leaves this off."""

    reference_estimate: Estimate | None = None

    loras: tuple[Lora, ...] = ()
    """The LoRAs that a run of this mode can pick, and how many of them at once. A mode
    that offers none hides the picker, and refuses a request that names one."""

    max_loras: int = 0

    references: tuple[ReferenceKind, ...] = ()
    """The reference contract this mode exposes to the API and the page. A backend may
    declare it, or the two counts above derive one image kind."""

    avoid_reference_seed: bool = False
    """A gallery edit should start with fresh noise when reusing the source seed can degrade it."""

    def __post_init__(self) -> None:
        if self.references:
            image = next((kind for kind in self.references if kind.kind == IMAGE), None)
            if image is None:
                raise ValueError(f"mode {self.id!r} declares no image reference kind")
            object.__setattr__(self, "min_references", image.minimum)
            object.__setattr__(self, "max_references", image.maximum)
        elif self.max_references:
            object.__setattr__(self, "references", (self._image_reference(),))
        check_offer(self.loras, self.max_loras, f"mode {self.id!r}")
        # The mask is one more reference, so a mode that offers the tool has to be
        # able to carry the picture and the mask. Without this check the page would
        # offer a tool whose every run the backend refuses.
        if self.region_marking and self.max_references <= self.min_references:
            raise ValueError(
                f"mode {self.id!r} declares region_marking, so max_references must leave room for the "
                f"mask: {self.max_references} is not more than {self.min_references}"
            )

    def _image_reference(self) -> ReferenceKind:
        strength = next((param for param in self.params if param.id == "strength"), None)
        spec = None
        if strength is not None and strength.minimum is not None and strength.maximum is not None:
            spec = ReferenceStrength(
                minimum=float(strength.minimum),
                maximum=float(strength.maximum),
                default=float(strength.default),
                step=float(strength.step or 0.05),
            )
        return ReferenceKind(IMAGE, self.min_references, self.max_references, strength=spec)

    def parse_options(self, raw: Mapping[str, str]) -> dict[str, OptionValue]:
        """The mode's settings from a form. Fields the mode does not declare are ignored."""
        return {param.id: param.parse(param.raw_value(raw)) for param in self.params}

    def parse_loras(self, raw: object) -> tuple[LoraUse, ...]:
        """The LoRAs a request picks, checked against the ones this mode offers."""
        return parse_loras(raw, self.loras, self.max_loras)

    def check_references(self, count: int) -> None:
        if count < self.min_references:
            raise InvalidJob(f"{self.label} needs at least {_images(self.min_references)}")
        if count > self.max_references:
            raise InvalidJob(f"{self.label} takes at most {_images(self.max_references)}")


@dataclass(frozen=True)
class Capabilities:
    backend_id: str
    name: str
    badge: str
    modes: tuple[ModeSpec, ...]
    max_batch: int
    # One line for the model picker, so a reader knows what each one is before
    # switching to it. Empty means the picker shows the name alone.
    description: str = ""
    # False when the engine reads the prompt or a reference from a plaintext file. The API then
    # refuses a private operation on this model, because a private run adds no copy on disk.
    private_operations: bool = True
    # The seconds a cold load of the model takes, which no image figure holds, or None when
    # unmeasured. `may_add` names a cost that a first run may add, such as a compile.
    load_seconds: float | None = None
    may_add: tuple[Stage, ...] = ()
    engine: str = "mlx"
    """The engine this build runs on. The same model id can be offered on MLX and CUDA."""

    def mode(self, mode_id: str) -> ModeSpec:
        for mode in self.modes:
            if mode.id == mode_id:
                return mode
        raise UnsupportedMode(f"{self.name} has no {mode_id} mode")


def _plain(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else str(number)


def _images(count: int) -> str:
    return f"{count} reference image" + ("" if count == 1 else "s")
