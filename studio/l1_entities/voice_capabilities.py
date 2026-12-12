"""What a backend can do, declared as data.

A client draws its controls from this and nothing else, so a backend that lacks
a mode or a parameter simply does not show it. The same declaration checks every
job before it reaches the backend.
"""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob, InvalidSetting, UnsupportedMode
from studio.l1_entities.estimate_stages import Stage, check_parts
from studio.l1_entities.template_translation import TemplateTranslation
from studio.l1_entities.voice_job import OptionValue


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
    step: float | None = None  # the input's increment in a client
    choices: tuple[Choice, ...] = ()
    hint: str = ""  # a line a client shows beside the input
    required: bool = False
    limit_note: str = ""
    """Said after the range when a value passes the maximum: where a larger one fits."""

    def parse(self, raw: str | None) -> OptionValue:
        """A raw form value as this setting's value. A blank value takes the default."""
        text = (raw or "").strip()
        if self.kind == "text":
            if self.required and not text:
                raise InvalidJob(f"{self.id} must contain text", "setting.text", setting=self.id)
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
                self._past(f"{self.id} must be between {_plain(low)} and {_plain(high)}", number),
                "setting.range",
                setting=self.id,
                low=_plain(low),
                high=_plain(high),
                **self._note(number),
            )
        if low is not None and number < low:
            raise InvalidSetting(
                f"{self.id} must be at least {_plain(low)}", "setting.min", setting=self.id, low=_plain(low)
            )
        if high is not None and number > high:
            raise InvalidSetting(
                self._past(f"{self.id} must be at most {_plain(high)}", number),
                "setting.max",
                setting=self.id,
                high=_plain(high),
                **self._note(number),
            )

    def _past(self, rule: str, number: float) -> str:
        """The range rule, and the limit note when the value passes the maximum."""
        note = self._note(number)
        return f"{rule}. {note['note']}" if note else rule

    def _note(self, number: float) -> dict[str, str]:
        """The limit note as a refusal value, so the page can write it in its own language."""
        if self.limit_note and self.maximum is not None and number > self.maximum:
            return {"note": self.limit_note}
        return {}


@dataclass(frozen=True)
class Template:
    """A starting text a client can offer, such as a tested edit instruction.

    The text names each blank as `{id}`. A client draws one input for each of `fields`,
    fills the blanks from them, and groups the templates by `group`. `length_by` names
    the field whose value divides the length of the result, for a change of speed.
    """

    name: str
    hint: str
    text: str
    group: str = ""
    fields: tuple[ParamSpec, ...] = ()
    length_by: str = ""
    target: str = "text"
    translations: tuple[TemplateTranslation, ...] = ()


# One Han character, and one English word with its inner apostrophes and dots. The page's
# voice-studio.js `speechSeconds` holds the same two patterns. AuK's chunks.py splits on the
# same Han range.
HAN_RANGE = r"\u3400-\u4dbf\u4e00-\u9fff"
HAN = re.compile(f"[{HAN_RANGE}]")
WORD = re.compile(r"[A-Za-z0-9]+(?:['.][A-Za-z0-9]+)*")


@dataclass(frozen=True)
class SpeechRate:
    """How long a script takes to say, for an engine that fits its speech into a length it
    computes from the script.

    Han characters and English words read at different rates: one figure per character
    reads the two languages about 2x apart. A script never takes less than
    `minimum_seconds`, because a shorter window cuts the end of its last word."""

    han_per_second: float
    words_per_second: float
    minimum_seconds: float

    def __post_init__(self):
        rates = (self.han_per_second, self.words_per_second)
        if not all(0 < rate < math.inf for rate in rates) or not 0 <= self.minimum_seconds < math.inf:
            raise ValueError("A speech rate needs positive finite rates and a minimum of 0 or more.")

    def seconds(self, text: str) -> float:
        han = len(HAN.findall(text)) / self.han_per_second
        words = len(WORD.findall(text)) / self.words_per_second
        return max(self.minimum_seconds, han + words)


@dataclass(frozen=True)
class Estimate:
    """The constants behind a time estimate: seconds of work per second of audio
    (the real-time factor), and the fixed cost of a run, such as a model load.

    `seconds_per_character` lets a mode that follows its script say a time before it
    runs. Its audio length is not known then, and this is the measured length of speech
    one character of the script produces. `speech_rate` does the same for a mode whose
    `seconds` of 0 asks the engine to size the clip from its script. `fixed_parts` names the
    pieces of `overhead`, in seconds that add up to it, for the stages of a plan."""

    rtf: float
    overhead: float
    seconds_per_character: float | None = None
    fixed_parts: tuple[Stage, ...] = ()
    speech_rate: SpeechRate | None = None

    def __post_init__(self):
        check_parts(self.fixed_parts, self.overhead, "The overhead")


@dataclass(frozen=True)
class ModeSpec:
    id: str
    label: str
    params: tuple[ParamSpec, ...]
    min_references: int = 0
    max_references: int = 0
    text_hint: str = ""
    text_required: str = "Some text is required."
    templates: tuple[Template, ...] = ()
    estimate: Estimate | None = None

    def parse_options(self, raw: Mapping[str, str]) -> dict[str, OptionValue]:
        """The mode's settings from a form. Fields the mode does not declare are ignored."""
        return {param.id: param.parse(raw.get(param.id)) for param in self.params}

    def check_references(self, count: int) -> None:
        if count < self.min_references:
            raise InvalidJob(
                f"{self.label} needs at least {_clips(self.min_references)}",
                "voice.references_min",
                mode=self.label,
                count=str(self.min_references),
                clips=_clips(self.min_references),
            )
        if count > self.max_references:
            raise InvalidJob(
                f"{self.label} takes at most {_clips(self.max_references)}",
                "voice.references_max",
                mode=self.label,
                count=str(self.max_references),
                clips=_clips(self.max_references),
            )


@dataclass(frozen=True)
class LoadingPolicy:
    policy: str = ""
    repository: str = ""
    revision: str = ""
    note: str = ""


@dataclass(frozen=True)
class Capabilities:
    backend_id: str
    name: str
    badge: str
    modes: tuple[ModeSpec, ...]
    max_batch: int
    loading: LoadingPolicy = LoadingPolicy()
    default_mode: str = "design"
    reference_sample_rate: int = 24000
    max_reference_seconds: float = 120
    reference_limit_note: str = ""
    """Said after the reference limit when a reference is too long: where a longer one fits."""
    description: str = ""
    # The seconds a cold load takes, which no figure holds, or None when unmeasured, and a
    # cost that a first run may add.
    load_seconds: float | None = None
    may_add: tuple[Stage, ...] = ()
    engine: str = "mlx"
    """The engine this build runs on. The same model id can be offered on MLX and CUDA."""

    def mode(self, mode_id: str) -> ModeSpec:
        for mode in self.modes:
            if mode.id == mode_id:
                return mode
        raise UnsupportedMode(f"{self.name} has no {mode_id} mode", "mode.unsupported", model=self.name, mode=mode_id)


def _plain(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else str(number)


def _clips(count: int) -> str:
    return f"{count} reference clip" + ("" if count == 1 else "s")
