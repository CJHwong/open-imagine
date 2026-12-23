#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "torch==2.15.0",
#   "transformers==5.24.1",
#   "accelerate==1.16.0",
#   "torchvision==0.29.2",
#   "pillow==13.0.0",
#   "huggingface-hub==2.5.0",
#   "safetensors==0.8.0",
# ]
# [tool.uv]
# index-strategy = "unsafe-best-match"
# extra-index-url = ["https://download.pytorch.org/whl/cu130"]
# ///
"""One language model on a CUDA GPU, one JSON job per line.

The child owns torch and the weights; the studio reaches it over the shared `StdioChild`
contract. It streams the answer so the first token is measured, keeps the last text prompt's
KV cache so a later request reads only its new tokens, and reports tokens, time and peak
device memory.

A run reads the local hub snapshot only. `--allow-download` is for the prepare child alone,
whose process group a Cancel can kill.
"""

import argparse
import base64
import io
import json
import math
import sys
import threading
import time
from pathlib import Path

PICTURE_PIXELS = 1024 * 1024
"""A picture's larger side is reduced to about this many pixels, as the MLX runtime does, so a
phone photo does not spend many vision tokens for no better prompt."""

THOUGHT_MARKS = ("<|channel>", "<channel|>")
"""The tokens that open and close a thought block of a model that can write one, such as Gemma 4."""


def without_thoughts(text: str, opening: str = THOUGHT_MARKS[0], closing: str = THOUGHT_MARKS[1]) -> str:
    """The answer without its thought blocks. A block that has no end goes to the end of the text.

    The marks come from the MLX runtime, so one prompt gets the same answer on both platforms.
    """
    return "".join(part.split(opening)[0] for part in text.split(closing))


class InputError(ValueError):
    """The job itself is wrong, so the studio answers 400 and the child stays healthy."""


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def answer(document: dict) -> None:
    print(json.dumps(document), flush=True)


def local_snapshot(model: str, allow_download: bool = False) -> str:
    """The cached directory of a model id, so a run does not ask the Hub."""
    folder = Path(model).expanduser()
    if folder.is_dir():
        return str(folder)
    from huggingface_hub import constants

    root = Path(constants.HF_HUB_CACHE) / f"models--{model.replace('/', '--')}"
    reference = root / "refs" / "main"
    if reference.is_file():
        candidate = root / "snapshots" / reference.read_text().strip()
        if candidate.is_dir():
            return str(candidate)
    if allow_download:
        return model
    raise RuntimeError(f"{model} is not in the hub cache. Prepare the model first.")


def move_by_way_of_memory(module, device: str = "cuda") -> None:
    """Send each weight through ordinary memory before it lands on the device.

    `device_map="cuda"` moves safetensors' memory-mapped tensors straight to the device. On the
    DGX Spark on 2026-12-23 that took 61.5 s for Qwen3 4B, with the file already in the page
    cache, against 1.9 s this way and 3.1 s from disk. One group of aliased weights is cloned
    and moved at a time, so the temporary is one tensor rather than the model.
    """
    groups: dict[int, list] = {}
    for tensor in [*module.parameters(), *module.buffers()]:
        groups.setdefault(tensor.data.data_ptr(), []).append(tensor)
    for tensors in groups.values():
        landed = tensors[0].data.clone().to(device)
        for tensor in tensors:
            tensor.data = landed


def load(model: str, vision: bool, allow_download: bool = False) -> dict:
    import torch
    from huggingface_hub.utils import disable_progress_bars
    from transformers import AutoModelForCausalLM, AutoModelForImageTextToText, AutoProcessor
    from transformers.utils import logging as transformer_logging

    disable_progress_bars()
    transformer_logging.set_verbosity_error()
    started = time.time()
    source = local_snapshot(model, allow_download)
    local_only = not allow_download
    processor = AutoProcessor.from_pretrained(source, local_files_only=local_only)
    weights_class = AutoModelForImageTextToText if vision else AutoModelForCausalLM
    weights = weights_class.from_pretrained(
        source,
        dtype=torch.bfloat16,
        device_map="cpu",
        local_files_only=local_only,
    )
    move_by_way_of_memory(weights, "cuda")
    weights.eval()
    torch.cuda.synchronize()
    say(f"loaded {model} in {time.time() - started:.1f}s")
    return {
        "processor": processor,
        "model": weights,
        "tokenizer": getattr(processor, "tokenizer", processor),
        "cache": None,
    }


def picture(raw: bytes):
    """The picture as an RGB PIL image of about PICTURE_PIXELS, with its shape kept."""
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as found:
        image = found.convert("RGB")
    width, height = image.size
    if width * height <= PICTURE_PIXELS:
        return image
    scale = math.sqrt(PICTURE_PIXELS / (width * height))
    return image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)


def model_inputs(processor, system: str, user: str, images: list, thoughts: bool = False) -> dict:
    """The processor's own chat template and multimodal inputs, with the pictures in order.

    `thoughts` is true for a model that can write a thought block. Its template then takes
    `enable_thinking=False`, as the MLX runtime passes it. The other models keep the template's
    own default, so their answers do not change.
    """
    content = [{"type": "image"} for _ in images]
    content.append({"type": "text", "text": user})
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": content if images else user},
    ]
    thinking = {"enable_thinking": False} if thoughts else {}
    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, **thinking)
    if images:
        inputs = processor(text=[text], images=images, return_tensors="pt")
    else:
        inputs = processor(text=[text], return_tensors="pt")
    return inputs.to("cuda")


def common_prefix(cached: list[int], current: list[int]) -> int:
    count = 0
    for old, new in zip(cached, current, strict=False):
        if old != new:
            break
        count += 1
    return count


def _run_generation(model, arguments: dict, outputs: list, failures: list, streamer) -> None:
    import torch

    try:
        with torch.inference_mode():
            outputs.append(model.generate(**arguments))
    except BaseException as error:  # the request's failure, not a reason to keep the child
        failures.append(error)
    finally:
        streamer.end()


def ended_on_end_token(model, sequences) -> bool:
    """True when the answer's last token is the model's end token.

    A reply that uses the whole token budget has not been cut when its final token is the
    end token: the model finished on the last allowed step. The studio refuses a cut reply
    and frees the model, so counting this case as a cut would cost a reload for nothing.
    """
    ends = getattr(getattr(model, "generation_config", None), "eos_token_id", None)
    if ends is None:
        return False
    tokens = {ends} if isinstance(ends, int) else {int(one) for one in ends}
    try:
        last = int(sequences[0, -1].item())
    except (IndexError, TypeError, ValueError):
        return False
    return last in tokens


def generate(state: dict, job: dict, clock=time.perf_counter) -> dict:
    import torch
    from transformers import TextIteratorStreamer

    processor, model, tokenizer = state["processor"], state["model"], state["tokenizer"]
    thoughts = bool(state.get("thoughts"))
    images = [picture(base64.b64decode(raw)) for raw in job.get("images") or []]
    max_tokens = int(job.get("max_tokens", 1536))
    inputs = model_inputs(processor, str(job.get("system", "")), str(job.get("user", "")), images, thoughts)
    input_ids = inputs["input_ids"]
    prompt_tokens = int(input_ids.shape[1])
    context = int(job.get("context_tokens") or 0)
    if context and prompt_tokens + max_tokens > context:
        raise InputError(
            f"The model holds {context} tokens; this request needs about {prompt_tokens + max_tokens}, "
            "the guide and the answer included."
        )

    cache = None
    cached_prompt_tokens = 0
    if images:
        # A picture request neither reads nor keeps the text cache: two pictures of one
        # size can share token ids, and a kept cache would answer with the last caller's.
        state["cache"] = None
    elif state.get("cache"):
        cached_ids, candidate = state["cache"]
        cached_prompt_tokens = min(common_prefix(cached_ids, input_ids[0].tolist()), prompt_tokens - 1)
        if cached_prompt_tokens > 0:
            try:
                candidate.crop(-(candidate.get_seq_length() - cached_prompt_tokens))
            except Exception:  # a cache this model cannot trim back, such as a wrapped window
                state["cache"] = None
            else:
                if candidate.get_seq_length() == cached_prompt_tokens:
                    cache = candidate
                else:
                    state["cache"] = None
        else:
            state["cache"] = None

    streamer = TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True)
    temperature = float(job.get("temperature", 1.0))
    arguments = {
        **inputs,
        "max_new_tokens": max_tokens,
        "do_sample": temperature > 0,
        "streamer": streamer,
        "use_cache": True,
        # Without this, generate returns the token tensor alone and the cache and the
        # generated count are out of reach.
        "return_dict_in_generate": True,
    }
    if temperature > 0:
        arguments["temperature"] = temperature
        arguments["top_p"] = float(job.get("top_p", 0.95))
        arguments["top_k"] = int(job.get("top_k", 20))
    if cache is not None:
        arguments["cache"] = cache

    # The peak counter is process-wide; without a reset it reports an earlier request.
    torch.cuda.reset_peak_memory_stats()
    outputs: list = []
    failures: list = []
    started = clock()
    worker = threading.Thread(
        target=_run_generation,
        args=(model, arguments, outputs, failures, streamer),
        daemon=True,
    )
    worker.start()
    first = None
    written: list[str] = []
    for text in streamer:
        if first is None:
            first = clock()
        if text:
            written.append(text)
    finished = clock()
    worker.join()
    if failures:
        raise failures[0]
    torch.cuda.synchronize()
    output = outputs[0]
    generated_tokens = max(0, int(output.sequences.shape[1]) - prompt_tokens)

    _remember_cache(state, images, input_ids, output, prompt_tokens)
    text = "".join(written)
    if thoughts:
        text = without_thoughts(text)
    return {
        "text": text,
        "prompt_tokens": prompt_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "generated_tokens": generated_tokens,
        "prefill_seconds": (first if first is not None else finished) - started,
        "generate_seconds": finished - first if first is not None else 0.0,
        "peak_memory_gib": torch.cuda.max_memory_allocated() / 1024**3,
        "truncated": generated_tokens >= max_tokens and not ended_on_end_token(model, output.sequences),
    }


def _remember_cache(state: dict, images: list, input_ids, output, prompt_tokens: int) -> None:
    """Keep the prompt's KV state, less the answer, for a later request with the same guide."""
    if images:
        state["cache"] = None
        return
    cache = getattr(output, "past_key_values", None)
    if cache is None or not hasattr(cache, "get_seq_length"):
        state["cache"] = None
        return
    try:
        extra = cache.get_seq_length() - prompt_tokens
        if extra > 0:
            cache.crop(-extra)
        state["cache"] = (input_ids[0].tolist(), cache) if cache.get_seq_length() == prompt_tokens else None
    except Exception:
        state["cache"] = None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--vision", action="store_true", help="load a model with its own vision tower")
    parser.add_argument(
        "--thoughts",
        action="store_true",
        help="turn thinking off and remove a thought block, for a model such as Gemma 4",
    )
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="the prepare child may fetch the weights; a run child reads the local snapshot only",
    )
    arguments = parser.parse_args()
    import torch

    if not torch.cuda.is_available():
        say("CUDA is not available in this environment")
        return 2
    state = load(arguments.model, arguments.vision, arguments.allow_download)
    state["thoughts"] = arguments.thoughts
    say("ready")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = {}
        try:
            job = json.loads(line)
            result = generate(state, job)
            answer({**result, "request_id": job.get("request_id", "")})
        except InputError as error:
            answer({"error": str(error), "kind": "input", "request_id": job.get("request_id", "")})
        except Exception as error:  # the parent turns this into a failed job
            answer({"error": f"{type(error).__name__}: {error}", "request_id": job.get("request_id", "")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
