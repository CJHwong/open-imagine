"""The LoRAs a backend offers, and the file behind each one.

A capability record names a LoRA by id and never by file, so a path does not reach
the page, the API or an operation record. This table is the other half: the gateway
keeps it, offers its LoRAs on the record, and turns a job's picks into the files
and strengths its engine loads.

A file that is not on disk is refused by its id, and the server log names its path. It is
never fetched: an engine that reads a missing path as a Hugging Face id would start a
download nobody asked for. An engine error that names a file is reworded by `hidden`, so
the operation record keeps the id in place of the path.
"""

import sys
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path

from studio.l1_entities.capabilities import Capabilities
from studio.l1_entities.errors import StudioError
from studio.l1_entities.lora import Lora, LoraUse, check_offer, with_triggers
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l3_interface_adapters.gateways.hidden_paths import hidden, hide


@dataclass(frozen=True)
class LoraFile:
    """One LoRA, the file that holds it, and the image modes it applies to.

    `modes` is empty for every mode. An image model offers each mode its own LoRAs; a video
    model offers one list, and each LoRA carries its modes on the record.
    """

    lora: Lora
    path: str
    modes: tuple[str, ...] = ()
    transformer: str = ""
    """The transformer the gateway loads for this LoRA, as the table declares it, or empty for
    the model's own. A gateway fact like the path: it never reaches the page or the API."""


@dataclass(frozen=True)
class LoraFiles:
    files: tuple[LoraFile, ...] = ()
    max_loras: int = 0

    def __post_init__(self) -> None:
        check_offer(tuple(item.lora for item in self.files), self.max_loras, "the LoRA table")

    def offered(self, mode: str | None = None) -> tuple[Lora, ...]:
        return tuple(item.lora for item in self.files if mode is None or not item.modes or mode in item.modes)

    def offer_image(self, capabilities: Capabilities) -> Capabilities:
        """The record with each mode's LoRAs. A mode that none applies to offers none."""
        if not self.files:
            return capabilities
        self._check_modes({mode.id for mode in capabilities.modes}, capabilities.name)
        modes = []
        for mode in capabilities.modes:
            loras = self.offered(mode.id)
            modes.append(replace(mode, loras=loras, max_loras=self.max_loras if loras else 0))
        return replace(capabilities, modes=tuple(modes))

    def offer_video(self, capabilities: VideoCapabilities) -> VideoCapabilities:
        if not self.files:
            return capabilities
        self._check_modes({mode.id for mode in capabilities.modes} or {"generate"}, capabilities.name)
        loras = tuple(replace(item.lora, modes=item.modes) for item in self.files)
        return replace(capabilities, loras=loras, max_loras=self.max_loras)

    def _check_modes(self, modes: set[str], name: str) -> None:
        unknown = {mode for item in self.files for mode in item.modes} - modes
        if unknown:
            raise StudioError(f"A LoRA names a mode that {name} does not have: {', '.join(sorted(unknown))}")

    def transformers(self) -> dict[str, str]:
        """Each LoRA that needs its own transformer, by id."""
        return {item.lora.id: item.transformer for item in self.files if item.transformer}

    def paths(self, picks: tuple[LoraUse, ...]) -> tuple[tuple[str, float], ...]:
        """Each pick as the file and strength its engine loads, in the order picked."""
        by_id = {item.lora.id: item for item in self.files}
        loaded = []
        # Inside, because a folder that cannot be read raises with the file's path.
        with self.hidden():
            for pick in picks:
                item = by_id.get(pick.id)
                if item is None:
                    raise StudioError(f"This model has no LoRA called {pick.id}.")
                if not Path(item.path).is_file():
                    print(f"[LoRA {pick.id}] no file at {item.path}", file=sys.stderr, flush=True)
                    raise StudioError(f"The weights of LoRA {pick.id} are not on disk. The server log names the path.")
                loaded.append((item.path, pick.strength))
        return tuple(loaded)

    def hide(self, text: str) -> str:
        """The text with each file path replaced by its LoRA's id."""
        return hide(text, self._names())

    def hidden(self) -> AbstractContextManager[None]:
        """Reword an error that names a LoRA file, so the page and the API see only the id."""
        return hidden(self._names())

    def _names(self) -> tuple[tuple[str, str], ...]:
        return tuple((item.path, f"LoRA {item.lora.id}") for item in self.files)

    def with_triggers(self, prompt: str, picks: tuple[LoraUse, ...]) -> str:
        return with_triggers(prompt, picks, self.offered())

    def triggers(self, picks: tuple[LoraUse, ...]) -> tuple[str, ...]:
        """The trigger words of the picks, each once, in the order picked."""
        by_id = {lora.id: lora for lora in self.offered()}
        words: list[str] = []
        for pick in picks:
            trigger = by_id[pick.id].trigger.strip() if pick.id in by_id else ""
            if trigger and trigger not in words:
                words.append(trigger)
        return tuple(words)
