"""The LoRAs a model offers, and the ones a request picks.

A model declares each LoRA by id, with the strength it starts at and the range it
takes. The declaration names no file: the gateway that owns the weights resolves
the id itself, so a path never reaches the page or the API. A request names LoRAs
by id, each with a strength, and the same rules check it at every door.
"""

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob

LORA_ID = re.compile(r"[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class Lora:
    """One LoRA that a model offers.

    `trigger` holds the words that the LoRA was trained to answer to. The host adds
    them after the prompt when the prompt does not already hold them, so a person
    who picks the LoRA does not also have to know its words. `recommended` is the
    range that its author suggests, which the page shows inside the wider range
    that the model accepts. The range reaches 0, because the page shows every LoRA as a
    slider and a slider at 0 is a LoRA that is off.

    `modes` lists the modes the LoRA runs in; empty means every mode. A pick in another mode is
    refused, and the page offers the LoRA only in its modes. `credit` is the line its author
    asks a result to carry, which the page shows beside the LoRA and the clip it made.

    A LoRA can change what its modes take. `keyframes` is the (fewest, most) keyframes it adds
    to them, pinned on the clip's timeline; (0, 0) adds none. `pictures` False takes the mode's
    plain pictures away, with its reference clips, and its audio references on a mode with no
    drive, for a LoRA that was trained on its keyframes alone.

    `forwards` is the transformer calls a run with this LoRA takes; 0 keeps the model's. A plan
    prices the clip at it, so a LoRA with its own schedule is not priced at the model's.
    """

    id: str
    label: str
    strength: float = 1.0
    min_strength: float = 0.0
    max_strength: float = 2.0
    strength_step: float = 0.05
    recommended: tuple[float, float] | None = None
    trigger: str = ""
    hint: str = ""
    modes: tuple[str, ...] = ()
    credit: str = ""
    keyframes: tuple[int, int] = (0, 0)
    pictures: bool = True
    forwards: int = 0
    keyframes_as_pictures: bool = False
    """Whether a run with this LoRA also shows each keyframe to the prompt as a picture, right after
    the source clip and in frame order, so the prompt names them <Picture 1> on. Viggle Remake's
    painted frames are such pictures."""

    def __post_init__(self) -> None:
        if not LORA_ID.fullmatch(self.id):
            raise ValueError(f"LoRA id {self.id!r} must use lowercase letters, digits and underscores")
        if not self.min_strength <= 0 < self.max_strength:
            raise ValueError(f"LoRA {self.id!r} needs a strength range from 0 or below to above 0")
        if not 0 <= self.keyframes[0] <= self.keyframes[1]:
            raise ValueError(f"LoRA {self.id!r} needs keyframes as (fewest, most), from 0")
        if self.forwards < 0:
            raise ValueError(f"LoRA {self.id!r} needs forwards of 0 or more")
        if not self.min_strength <= self.strength <= self.max_strength:
            raise ValueError(f"LoRA {self.id!r} starts outside its own strength range")
        if self.strength_step <= 0:
            raise ValueError(f"LoRA {self.id!r} needs a strength step above 0")
        if self.recommended is not None:
            low, high = self.recommended
            if not self.min_strength <= low <= high <= self.max_strength:
                raise ValueError(f"LoRA {self.id!r} recommends a range outside its strength range")


@dataclass(frozen=True)
class LoraUse:
    """One LoRA that a request picks, and its strength."""

    id: str
    strength: float


@dataclass(frozen=True)
class LoraSkip:
    """The part of a LoRA that a run did not apply, because the model removed the blocks that
    part belongs to. A distilled pack can drop whole transformer blocks, and an adapter
    trained on the full model has layers there that nothing runs.

    `skipped` counts only the layers in removed blocks. A layer that does not match for any
    other reason refuses the job (`lora_unfit`), so it never reaches a result. `total` counts
    all the adapter's layers. Both are layers as this engine loads them: one engine can split
    a fused layer that another keeps whole, so the counts are not comparable across
    platforms. `blocks` lists the removed blocks that held this adapter's layers. A LoRA with
    nothing skipped has no entry."""

    id: str
    skipped: int
    total: int
    blocks: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if not 0 < self.skipped <= self.total:
            raise ValueError(f"LoRA {self.id!r} skips {self.skipped} of {self.total} layers")


def lora_unfit(lora_id: str, unfit: int, total: int) -> InvalidJob:
    """The refusal of a LoRA with parts this model cannot take: `unfit` of its `total` parts
    have no matching layer, or a layer of another shape. A part in a block the model removed
    is not unfit; it is skipped and reported. Every runtime words it here, so a gateway that
    learns the counts from a child process builds the same text."""
    return InvalidJob(f"LoRA {lora_id} has parts this model cannot take ({unfit} of {total}). No clip was made.")


def check_offer(loras: tuple[Lora, ...], max_loras: int, owner: str) -> None:
    """A model that offers LoRAs has to take at least one, and each id once."""
    ids = [lora.id for lora in loras]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{owner} offers a LoRA id twice")
    if loras and max_loras < 1:
        raise ValueError(f"{owner} offers LoRAs, so max_loras must be at least 1")
    if max_loras < 0:
        raise ValueError(f"{owner} needs a max_loras of 0 or more")


def parse_loras(raw: object, offered: tuple[Lora, ...], max_loras: int, mode: str = "") -> tuple[LoraUse, ...]:
    """The picks of a request, checked against what the model offers.

    `raw` is a list of {"id", "strength"} objects, as the JSON API sends it, or the
    same list as one JSON string, as a form field carries it. Blank means no LoRA.
    A pick without a strength takes the LoRA's own default strength. A pick at 0 is
    off, the way the page's slider is: it is checked like any other, then left out,
    so it does not count toward `max_loras`. A pick of a LoRA that does not run in `mode` is
    refused; an empty `mode` names none, for a model whose modes scope their own offer.
    """
    items = _items(raw)
    if not items:
        return ()
    if not offered:
        raise InvalidJob("This model offers no LoRAs.")
    by_id = {lora.id: lora for lora in offered}
    picks: list[LoraUse] = []
    for item in items:
        pick = _pick(item, by_id)
        if any(chosen.id == pick.id for chosen in picks):
            raise InvalidJob(f"LoRA {pick.id} is picked twice.")
        modes = by_id[pick.id].modes
        if mode and modes and mode not in modes:
            raise InvalidJob(f"LoRA {pick.id} runs only in {', '.join(modes)}.")
        picks.append(pick)
    used = tuple(pick for pick in picks if pick.strength != 0)
    if len(used) > max_loras:
        raise InvalidJob(f"This model takes at most {max_loras} LoRA{'' if max_loras == 1 else 's'}.")
    return used


def with_triggers(prompt: str, picks: tuple[LoraUse, ...], offered: tuple[Lora, ...]) -> str:
    """The prompt with each picked LoRA's trigger words added, unless it holds them already."""
    by_id = {lora.id: lora for lora in offered}
    missing = []
    for pick in picks:
        trigger = by_id[pick.id].trigger.strip()
        if trigger and trigger.casefold() not in prompt.casefold() and trigger not in missing:
            missing.append(trigger)
    if not missing:
        return prompt
    return ", ".join([prompt.rstrip(), *missing]) if prompt.strip() else ", ".join(missing)


def _items(raw: object) -> list:
    if raw is None:
        return []
    if isinstance(raw, str):
        if not raw.strip():
            return []
        try:
            raw = json.loads(raw)
        except ValueError:
            raise InvalidJob("loras must be a JSON list of {id, strength} objects") from None
    if not isinstance(raw, list):
        raise InvalidJob("loras must be a list of {id, strength} objects")
    return raw


def _pick(item: object, by_id: Mapping[str, Lora]) -> LoraUse:
    if not isinstance(item, Mapping):
        raise InvalidJob("Each LoRA must be an object with an id and a strength")
    lora_id = item.get("id")
    if not isinstance(lora_id, str) or lora_id not in by_id:
        raise InvalidJob(f"LoRA must be one of {', '.join(by_id)}")
    lora = by_id[lora_id]
    raw = item.get("strength", lora.strength)
    try:
        strength = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else math.nan
    except OverflowError:
        strength = math.nan
    if not math.isfinite(strength):
        raise InvalidJob(f"The strength of LoRA {lora_id} must be a number")
    if not lora.min_strength <= strength <= lora.max_strength:
        raise InvalidJob(
            f"The strength of LoRA {lora_id} must be between {lora.min_strength:g} and {lora.max_strength:g}"
        )
    return LoraUse(lora_id, strength)
