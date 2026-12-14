"""One language model in a resident CUDA child, reached over StdioChild.

The child owns torch and the weights, so the studio process keeps its own dependency set.
It streams the answer token by token and reports what one request cost: the prompt and
answer tokens, the tokens a kept prefix cache served, the time to the first token, the
decode time and the peak device memory.

A request never downloads. The run child reads the local hub snapshot only. Prepare fetches
the whole hub repository in a child a Cancel can kill, then starts a second child that loads
it once and frees it. The fetch is the whole repository, not the files a load happens to need:
the readiness check compares the cache against every file, and a partial snapshot would read
as missing.
"""

import base64
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from studio.l1_entities.errors import InvalidJob, StudioError
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l3_interface_adapters.gateways.preparation import (
    cached_snapshot,
    fetch_repository,
    is_hub_repository,
)
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild


def _ignore_step(step: int, total: int) -> None:
    """The language child reports no engine steps; the answer is the progress."""


class CudaLanguageModelGateway(LanguageModelGateway):
    """A language model whose engine runs in its own pinned environment."""

    def __init__(
        self,
        capabilities: LanguageCapabilities,
        repo: str,
        sampling: Mapping[str, Any],
        child: StdioChild,
        prepare_child: StdioChild | None = None,
        clock: Callable[[], float] = time.perf_counter,
        fetch: Callable[..., str] = fetch_repository,
    ):
        self._capabilities = capabilities
        self._repo = repo
        self._sampling = dict(sampling)
        self._child = child
        self._prepare_child = prepare_child
        self._clock = clock
        self._fetch = fetch
        self._loaded = False
        self._weights_checked = False

    def capabilities(self) -> LanguageCapabilities:
        return self._capabilities

    def is_loaded(self) -> bool:
        return self._loaded and self._child.running()

    def load(self) -> None:
        if self.is_loaded():
            return
        self._require_weights()
        self._child.wait_ready()
        self._loaded = True

    def prepare(self) -> None:
        """Fetch and load in the child that may download, then free it.

        The run child is stopped first, so the prepare and the resident model never hold
        two copies of the weights.
        """
        if self._prepare_child is None:
            self.load()
            return
        self._child.stop()
        self._loaded = False
        if is_hub_repository(self._repo) and not Path(self._repo).expanduser().exists():
            self._fetch(self._repo)
        try:
            self._prepare_child.wait_ready()
        finally:
            self._prepare_child.stop()

    def release(self) -> None:
        self._child.stop()
        self._loaded = False

    def generate(
        self,
        system: str,
        user: str,
        images: tuple[ReferenceImage, ...],
        max_tokens: int,
        should_stop: Callable[[], bool],
    ) -> LanguageReply:
        if images and not self._capabilities.reads_images:
            raise InvalidJob(f"{self._capabilities.name} reads text only.")
        if len(images) > self._capabilities.max_images:
            raise InvalidJob(
                f"{self._capabilities.name} reads at most {self._capabilities.max_images} pictures in one request."
            )
        payload = {
            "system": system,
            "user": user,
            "images": [base64.b64encode(image.png).decode("ascii") for image in images],
            "max_tokens": max_tokens,
            "context_tokens": self._capabilities.context_tokens,
            **self._sampling,
        }
        loading = self._clock()
        cold = not self.is_loaded()
        self.load()
        load_seconds = self._clock() - loading if cold else 0.0
        try:
            reply = self._child.request(payload, _ignore_step, should_stop)
        except InvalidJob:
            # The job was wrong and the child answered it; the engine is still healthy.
            raise
        except BaseException:
            # A failed inference may leave the engine in any state, and a child that answered
            # an error stays running, so stop it. The next request is cold.
            self._child.stop()
            self._loaded = False
            raise
        return LanguageReply(
            text=str(reply["text"]),
            prompt_tokens=int(reply["prompt_tokens"]),
            generated_tokens=int(reply["generated_tokens"]),
            prefill_seconds=float(reply["prefill_seconds"]),
            generate_seconds=float(reply["generate_seconds"]),
            cached_prompt_tokens=int(reply.get("cached_prompt_tokens", 0)),
            peak_memory_gib=reply.get("peak_memory_gib"),
            load_seconds=load_seconds,
            truncated=bool(reply.get("truncated", False)),
        )

    def _require_weights(self) -> None:
        """Refuse a hub model that a prepare never fetched, before a child starts.

        The run child also reads only a local snapshot. This check makes the refusal a
        503 that names the prepare, before any process starts.
        """
        if self._weights_checked:
            return
        folder = Path(self._repo).expanduser()
        if not folder.exists():
            if not is_hub_repository(self._repo):
                raise StudioError(
                    f"{self._capabilities.name}: the weights folder {self._repo} is not there. Prepare the model first."
                )
            cached_snapshot(self._repo)
        self._weights_checked = True
