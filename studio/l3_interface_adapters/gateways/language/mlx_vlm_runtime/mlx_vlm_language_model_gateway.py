"""One language model on mlx-vlm, in this process, on the GPU thread.

mlx-vlm 0.7.3 loads both kinds the POC needs through one call: a native multimodal model
such as Gemma 3, whose vision tower reads the pictures, and a text-only model such as Qwen3,
which has no tower. The runtime is one inference mechanism; the model's identity and what it
reads come from its capability record, never from a branch here.

Two costs dominate a request: reading the guide (prefill) and writing the answer (decode).
The guide is the same for every request of one profile mode, so the gateway keeps a prefix
cache of the last request's tokens and their KV state. mlx-vlm trims the cache back to the
shared prefix and reads only the new suffix. A request with pictures neither reads nor writes
the cache, and it empties the cache: mlx-vlm compares token ids only, and two pictures of the
same size give the same ids, so a kept cache could answer with the last caller's picture. A model whose attention window wraps,
such as Gemma 3's sliding layers past 1024 tokens, cannot trim back, and mlx-vlm reads the
whole prompt again; the reply reports the cached tokens it used, so a measurement shows it.

Such a model, and one with linear-attention layers such as Qwen3.5, sets `checkpoint_cache`.
Then mlx-vlm keeps restorable checkpoints of the cache at fixed token intervals, and a request
starts from the last checkpoint inside the shared prefix. The gateway gives this cache no disk
store, so it stays in memory as the other one does. mlx-vlm keeps no checkpoint when the free
memory is too small for it; then the request reads the whole prompt again.

The cache holds the last prompts in memory only, and it goes with the weights on release.
"""

import contextlib
import gc
import io
import math
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l3_interface_adapters.gateways.preparation import cached_snapshot, fetch_repository, is_hub_repository

# A picture costs vision tokens by its size on some towers. The language model reads a
# picture to know what it shows, so about a megapixel is enough, and a 12 MP phone photo
# would cost many times the tokens for no better prompt.
PICTURE_PIXELS = 1024 * 1024

# The most tokens one picture adds beside its placeholder text, for the context check. Gemma 3
# spends 256; a tower that tiles a megapixel can spend more, and the check is an estimate.
IMAGE_TOKENS = 1024

# The checkpoint cache: the tokens between two checkpoints, and the checkpoints it keeps.
# A request reads again at most one interval of the shared prefix.
CHECKPOINT_INTERVAL_TOKENS = 512
CHECKPOINT_ENTRIES = 4


def without_thoughts(text: str, opening: str, closing: str) -> str:
    """The answer without its thought blocks. A block that has no end goes to the end of the text."""
    return "".join(part.split(opening)[0] for part in text.split(closing))


def smaller_picture(png: bytes, pixels: int = PICTURE_PIXELS):
    """The picture as an RGB PIL image of about `pixels`, with its shape kept."""
    from PIL import Image

    with Image.open(io.BytesIO(png)) as found:
        picture = found.convert("RGB")
    width, height = picture.size
    if width * height <= pixels:
        return picture
    scale = math.sqrt(pixels / (width * height))
    return picture.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)


class MlxVlmLanguageModelGateway(LanguageModelGateway):
    def __init__(
        self,
        capabilities: LanguageCapabilities,
        repo: str,
        sampling: Mapping[str, Any],
        prefix_cache: bool = True,
        clock: Callable[[], float] = time.perf_counter,
        fetch: Callable[..., str] = fetch_repository,
        checkpoint_cache: bool = False,
        thought_marks: tuple[str, str] | None = None,
    ):
        self._capabilities = capabilities
        self._repo = repo
        self._sampling = dict(sampling)
        self._prefix_cache = prefix_cache
        self._checkpoint_cache = checkpoint_cache
        # The tokens that open and close a thought block of the model, when it can write one.
        self._thought_marks = thought_marks
        self._clock = clock
        self._fetch = fetch
        self._local_repo: str | None = None
        self._resident: tuple[Any, Any, dict] | None = None
        self._cache_state: Any = None

    def capabilities(self) -> LanguageCapabilities:
        return self._capabilities

    def is_loaded(self) -> bool:
        return self._resident is not None

    def load(self) -> None:
        if self._resident is not None:
            return
        from huggingface_hub import logging as hub_logging
        from huggingface_hub.utils import disable_progress_bars
        from mlx_vlm import load
        from mlx_vlm.utils import load_config

        # The server keeps its terminal quiet; the hub prints a bar even for a cached model.
        disable_progress_bars()
        hub_logging.set_verbosity_error()
        repo = self._resolved_repo()
        config = load_config(repo)
        if self._capabilities.reads_images and "vision_config" not in config:
            raise InvalidJob(f"{self._capabilities.name} declares image input, but {self._repo} has no vision tower.")
        model, processor = load(repo)
        self._resident = (model, processor, config)
        self._cache_state = self._new_cache_state()

    def _resolved_repo(self) -> str:
        """The folder a load reads, never a hub id that would download on the request thread.

        Prepare fetches a hub repository in a child a Cancel can kill and keeps the folder
        it filled. A model already in the hub cache resolves offline here, so an earlier
        prepare serves the request. A model that is neither fetched nor cached refuses with
        a 503 that names the prepare.
        """
        if self._local_repo is not None:
            return self._local_repo
        repo = str(Path(self._repo).expanduser())
        if is_hub_repository(self._repo) and not Path(repo).exists():
            self._local_repo = cached_snapshot(self._repo)
            return self._local_repo
        return repo

    def prepare(self) -> None:
        """Fetch the weights in a child a Cancel can kill, load once, then free them.

        mlx-vlm downloads inside its load, on the studio's own thread, where a Cancel cannot
        reach it. The fetch takes the same files first in a child, so the load finds them in
        the cache and a request later reads only the disk.
        """
        repo = str(Path(self._repo).expanduser())
        if is_hub_repository(self._repo) and not Path(repo).exists():
            self._local_repo = self._fetch(self._repo)
        try:
            self.load()
        finally:
            self.release()

    def release(self) -> None:
        if self._resident is None:
            return
        self._resident = None
        self._cache_state = None
        import mlx.core as mx

        gc.collect()
        mx.clear_cache()

    def generate(
        self,
        system: str,
        user: str,
        images: tuple[ReferenceImage, ...],
        max_tokens: int,
        should_stop: Callable[[], bool],
    ) -> LanguageReply:
        if images and not self._capabilities.reads_images:
            # The use case refuses this first; this line keeps the promise for any caller.
            raise InvalidJob(f"{self._capabilities.name} reads text only.")
        import mlx.core as mx
        from mlx_vlm import stream_generate
        from mlx_vlm.prompt_utils import apply_chat_template

        # The load runs inside this one GPU-thread call, so no release from another request
        # can land between the load and the first token.
        loading = self._clock()
        cold = self._resident is None
        self.load()
        load_seconds = self._clock() - loading if cold else 0.0
        model, processor, config = cast(tuple[Any, Any, dict], self._resident)
        pictures = [smaller_picture(image.png) for image in images]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        formatted = cast(str, apply_chat_template(processor, config, messages, num_images=len(pictures)))
        self._refuse_overflow(processor, formatted, len(pictures), max_tokens)
        # The peak counter is process-wide; without a reset it reports an earlier image run.
        mx.reset_peak_memory()
        started = self._clock()
        first = None
        written: list[str] = []
        last = None
        # The sampler settings come first, so they can never replace the answer budget.
        options: dict[str, Any] = {**self._sampling, "max_tokens": max_tokens, "verbose": False}
        if pictures:
            self._cache_state = self._new_cache_state()
        elif self._cache_state is not None:
            options["apc_manager" if self._checkpoint_cache else "prompt_cache_state"] = self._cache_state
        for segment in stream_generate(
            model,
            processor,
            formatted,
            # mlx-vlm passes a PIL image straight through, so no picture reaches the disk.
            image=pictures or None,
            **options,
        ):
            if first is None:
                first = self._clock()
            if should_stop():
                raise Cancelled("stopped while writing the prompt")
            written.append(segment.text)
            last = segment
            if self._thought_after_answer(written):
                break
        finished = self._clock()
        if last is None or first is None:
            raise InvalidJob(f"{self._capabilities.name} wrote nothing.")
        return LanguageReply(
            text=self._answer(written),
            prompt_tokens=int(last.prompt_tokens),
            generated_tokens=int(last.generation_tokens),
            prefill_seconds=first - started,
            generate_seconds=finished - first,
            cached_prompt_tokens=int(last.cached_tokens),
            peak_memory_gib=float(last.peak_memory) * 1e9 / 1024**3,
            load_seconds=load_seconds,
            truncated=last.finish_reason == "length",
        )

    def _answer(self, written: list[str]) -> str:
        text = "".join(written)
        return without_thoughts(text, *self._thought_marks) if self._thought_marks else text

    def _thought_after_answer(self, written: list[str]) -> bool:
        """A thought block that starts after the answer adds nothing, so the stream can stop."""
        if not self._thought_marks or self._thought_marks[0] not in written[-1]:
            return False
        opening, closing = self._thought_marks
        text = "".join(written)
        return bool(without_thoughts(text, opening, closing).strip()) and closing not in text.rsplit(opening, 1)[1]

    def _refuse_overflow(self, processor, formatted: str, pictures: int, max_tokens: int) -> None:
        """Refuse a prompt that leaves no room for the answer, before any token is read.

        A picture's tokens are not in the text; IMAGE_TOKENS is the most one costs here.
        """
        tokenizer = getattr(processor, "tokenizer", processor)
        needed = len(tokenizer.encode(formatted)) + pictures * IMAGE_TOKENS + max_tokens
        if needed > self._capabilities.context_tokens:
            raise InvalidJob(
                f"{self._capabilities.name} holds {self._capabilities.context_tokens} tokens; this request needs about "
                f"{needed}, the guide and the answer included."
            )

    def _new_cache_state(self):
        if not self._prefix_cache:
            return None
        if self._checkpoint_cache:
            from mlx_vlm.apc import APCManager

            # `disk=None`: no prompt state reaches the disk.
            return APCManager(
                disk=None,
                overrides={
                    "checkpoint_interval_tokens": CHECKPOINT_INTERVAL_TOKENS,
                    "checkpoint_entries": CHECKPOINT_ENTRIES,
                },
            )
        with contextlib.suppress(ImportError):
            from mlx_vlm.generate.common import PromptCacheState

            return PromptCacheState()
        return None
