#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = [
#     # the PyTorch build this machine runs; upstream pins torch>=2.7,<2.8
#     "torch==2.7.1",
#     "torchaudio==2.7.1",
#     "torchvision==0.22.1",
#     # the cuBLAS this machine's GEMMs need; see load_the_newer_cublas
#     "nvidia-cublas-cu12==12.9.1.4; platform_machine == 'aarch64'",
#     "transformers==4.57.6",
#     "auk @ git+https://github.com/Tencent-Hunyuan/AuK.git@6943a1e967409e8c73139a7a345f2a611cfb3dd6",
#     "qwen-omni-utils==0.0.9",
#     "librosa==0.11.0",
#     "av==17.1.0",
#     "soundfile==0.13.1",
#     "soxr==1.1.0",
#     "omegaconf==2.4.0",
#     "safetensors==0.8.0",
#     "numpy==2.5.5",
#     "opencc-python-reimplemented==0.1.7",
# ]
# [tool.uv]
# index-strategy = "unsafe-best-match"
# extra-index-url = ["https://download.pytorch.org/whl/cu128"]
# ///
"""The AuK engine on CUDA, resident, answering one JSON call per line on stdin.

    {"instruction": "...", "audio": "<base64 WAV>" | null, "seconds": 12.5 | null,
     "seed": 7, "convert": true}
    -> {"wav": "<base64 WAV>", "seconds": 12.4, "sample_rate": 24000, "steps": 4}
    -> {"error": "..."}

Each DiT call prints `step n/N` on stderr, after `step 0/N` when a job starts.
`seconds` null regenerates a segment as long as the input. The upstream processor
reads a clip by path only, so a clip lives in the server's scratch folder
(SPEECH_GEN_SCRATCH) for one call.

`--variant` chooses the weights. `flash` is tencent/AuK-Flash, a four-step release
that locks its own CFG-off recipe. `base` is tencent/AuK, the upstream 32-step
schedule with guidance 2. Both use the Qwen2.5-Omni-3B encoder at a fixed revision.
The first audio call of a process adds about 7s of warmup on Flash.

USAGE:
    uv run auk_cuda_child.py --variant flash
    uv run auk_cuda_child.py --variant base
"""

import argparse
import base64
import contextlib
import functools
import importlib.util
import io
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

# Xet delivery stalled on the DGX Spark (the setup guide's "Offer the installed models"), so
# this child uses the plain transfer it was tested with.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

ENCODER_REPO = "Qwen/Qwen2.5-Omni-3B"
ENCODER_REVISION = "f75b40e3da2003cdd6e1829b1f420ca70797c34e"


@dataclass(frozen=True)
class Variant:
    repository: str
    revision: str
    checkpoint: str
    steps: int


VARIANTS = {
    "flash": Variant(
        "tencent/AuK-Flash",
        "575b92f0895f75180bf2cbd35f2e176c5732b8ed",
        "auk_flash.safetensors",
        4,  # the release's fixed recipe
    ),
    "base": Variant(
        "tencent/AuK",
        "790742b71a4430120daf2b2099192abae449eb9f",
        "auk_base.safetensors",
        32,  # the upstream schedule, with guidance 2
    ),
}


def log(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


class StepCounter:
    """Count the DiT calls by wrapping the module's forward. Its other methods stay intact."""

    def __init__(self, module, total: int):
        self.total = total
        self.done = 0
        original = module.forward

        def counted(*args, **kwargs):
            out = original(*args, **kwargs)
            self.done += 1
            log(f"step {self.done}/{self.total}")
            return out

        module.forward = counted


def shares_memory(torch) -> bool:
    """Whether the device shares the host's memory, so a cached copy frees nothing."""
    return bool(torch.cuda.get_device_properties("cuda").is_integrated)


def hold_the_thinker_at_bf16(cfm_edit, torch):
    """Return a CFMEdit whose whole-model upcast to f32 keeps the autocast weights at bf16.

    Upstream loads the thinker at bf16, upcasts the whole model to f32, loads the checkpoint,
    and moves the model to the device. The thinker then runs under bf16 autocast, which casts
    each Linear and Conv1d weight back on every call. The upcast holds about 7 GiB of f32 bits
    that no kernel reads.

    This subclass upcasts every other thinker tensor, so the model ends in the state the
    post-load cast leaves and the audio is bit-identical. The bf16 weights stay bf16 from the
    load. They arrive memory-mapped, where a device copy runs at about 128 MB/s, so they are
    cloned into ordinary memory first; the device move then runs at full speed.
    """

    class CFMEditHoldingTheThinkerAtBf16(cfm_edit):
        def to(self, *args, **kwargs):
            if args == (torch.float32,) and not kwargs:
                materialize_the_autocast_weights(self.text_encoder, torch)
                return self
            return super().to(*args, **kwargs)

    return CFMEditHoldingTheThinkerAtBf16


def materialize_the_autocast_weights(thinker, torch) -> None:
    """Keep the weights autocast casts at their stored dtype, and hold the rest at f32."""
    for module in thinker.modules():
        if isinstance(module, (torch.nn.Linear, torch.nn.Conv1d)):
            module.weight.data = module.weight.data.clone()
            if module.bias is not None:
                module.bias.data = module.bias.data.to(torch.float32)
            continue
        for parameter in module.parameters(recurse=False):
            if parameter.is_floating_point():
                parameter.data = parameter.data.to(torch.float32)
        for buffer in module.buffers(recurse=False):
            if buffer.is_floating_point():
                buffer.data = buffer.data.to(torch.float32)


def release_the_freed_host_pages() -> None:
    """Return the host pages the skipped upcast and its materialized copy left behind.

    A process that allocates several GiB and frees it does not always return the pages to
    the kernel: glibc keeps them in its arena. The child runs on Linux only, and the pages
    belong to no one after the move to the device.
    """
    import ctypes
    import gc

    gc.collect()
    with contextlib.suppress(OSError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)


def load_the_newer_cublas() -> None:
    """Load cuBLAS 12.9 before torch, so its bf16 GEMMs run on tensor cores.

    The aarch64 torch 2.7.1 wheel bundles cuBLAS 12.8.3, and on the DGX Spark (compute
    capability 12.1) that copy runs every bf16 GEMM as `magma_sgemmEx`, a SIMT kernel: 37.6%
    of the kernel time in a Flash design. cuBLAS 12.9.1 picks a CUTLASS tensor-core kernel
    for the same calls: the DiT's 652 x 6144 x 1536 projection fell from 1097 to 158 us.
    AuK pins torch below 2.8, so the library is swapped, not torch. The two copies share a
    soname, so the loader takes the one already loaded when torch asks for it.

    The pin is aarch64 only. An x86_64 torch wheel depends on its own cuBLAS, and on that
    platform this loads the copy torch would load anyway.
    """
    try:
        spec = importlib.util.find_spec("nvidia.cublas")
    except ModuleNotFoundError:
        spec = None
    if spec is None or not spec.submodule_search_locations:
        return  # no cuBLAS wheel here: torch uses the copy it carries
    folder = Path(next(iter(spec.submodule_search_locations))) / "lib"
    import ctypes

    for name in ("libcublasLt.so.12", "libcublas.so.12"):  # cuBLAS links against cuBLASLt
        ctypes.CDLL(str(folder / name), mode=ctypes.RTLD_GLOBAL)


def load_engine(variant: Variant):
    from huggingface_hub import snapshot_download

    log(f"fetching {variant.repository} and {ENCODER_REPO}")
    release = Path(snapshot_download(variant.repository, revision=variant.revision))
    encoder = Path(snapshot_download(ENCODER_REPO, revision=ENCODER_REVISION))
    log("loading")
    load_the_newer_cublas()
    import torch
    from auk.infer import infer_auk

    if shares_memory(torch):
        infer_auk.CFMEdit = hold_the_thinker_at_bf16(infer_auk.CFMEdit, torch)
    engine = infer_auk.AukInfer(
        config_path=str(release / "config.yaml"),
        ckpt_path=str(release / variant.checkpoint),
        device="cuda",
        dtype="bf16",
        qwen_path=str(encoder),
    )
    engine.steps = StepCounter(engine.model.transformer, variant.steps)
    return store_the_weights_at_bf16(engine)


def store_the_weights_at_bf16(engine):
    """Hold the weights autocast casts on every call at bf16, not f32.

    Upstream builds the DiT in f32 and runs the whole model in a bf16 autocast context, so
    every Linear and Conv1d kernel casts its f32 weight down on each call. The low 16 bits
    are stored, moved and never used: 7 GiB on a DGX Spark. The load already holds the
    thinker at bf16; this casts the DiT weights after its checkpoint arrives. Embeddings,
    norms and biases stay f32, because autocast keeps them. A card with its own memory keeps
    its f32 storage, because the change is not measured there.
    """
    import torch

    if not shares_memory(torch):
        return engine
    for module in engine.model.modules():
        if isinstance(module, (torch.nn.Linear, torch.nn.Conv1d)):
            module.weight.data = module.weight.data.to(torch.bfloat16)
    torch.cuda.empty_cache()  # without this the f32 blocks stay in the allocator's pool
    release_the_freed_host_pages()
    return engine


@functools.cache
def tw2s():
    """Built once: opencc reads its dictionaries on every build, 14.5 s of a 40 s clone."""
    import opencc

    return opencc.OpenCC("tw2s")


def to_simplified(text: str) -> str:
    """AuK misreads Traditional Chinese. tw2s changes characters, not vocabulary."""
    return tw2s().convert(text)


def answer(engine, job: dict) -> dict:
    import numpy as np
    import soundfile

    instruction = to_simplified(job["instruction"]) if job.get("convert") else job["instruction"]
    path = None
    if job.get("audio"):
        path = Path(os.environ["SPEECH_GEN_SCRATCH"]) / "in.wav"
        path.write_bytes(base64.b64decode(job["audio"]))
    content = [{"type": "text", "text": instruction}]
    if path is not None:
        content.append({"type": "audio", "audio": str(path)})
    messages = [{"role": "user", "content": content}]
    engine.steps.done = 0
    log(f"step 0/{engine.steps.total}")
    if job.get("seed_reference") and job.get("seed") is not None:
        # Upstream's reference encode samples `mean + randn * std` before `sample` seeds the
        # generator, so a clone drew from whatever state the last call left. The seed set here
        # reaches only that draw: `sample` seeds again before its own noise.
        import torch

        torch.manual_seed(int(job["seed"]))
    try:
        audio, rate = engine.generate(
            messages,
            audio=str(path) if path is not None else None,
            gen_seconds=job.get("seconds"),
            seed=job.get("seed"),
        )
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    buffer = io.BytesIO()
    soundfile.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
    return {
        "wav": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "seconds": len(samples) / rate,
        "sample_rate": rate,
        "steps": engine.steps.done,
    }


def parse_variant(argv: list[str] | None = None) -> Variant:
    parser = argparse.ArgumentParser(description="AuK on CUDA")
    parser.add_argument("--variant", choices=tuple(VARIANTS), required=True)
    return VARIANTS[parser.parse_args(argv).variant]


def serve(variant: Variant) -> None:
    """One JSON line in, one out. json.dumps escapes newlines, so a message is one line."""
    replies, sys.stdout = sys.stdout, sys.stderr  # an engine library may print on stdout
    engine = load_engine(variant)
    import torch

    log("ready")
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        job = {}
        try:
            job = json.loads(line)
            reply = answer(engine, job)
        except Exception as error:  # the server shows it; the engine stays up for the next call
            reply = {"error": f"{type(error).__name__}: {error}"}
        reply["request_id"] = job.get("request_id", "")
        print(json.dumps(reply), file=replies, flush=True)
        # The allocator keeps the largest call's pool: on the DGX Spark a clone from a 120 s
        # reference left the child 45 GiB below the start, against about 16 for a short call.
        # Freeing it after each answer, failed ones included, returns the idle to the short figure.
        torch.cuda.empty_cache()


def main() -> None:
    serve(parse_variant())


if __name__ == "__main__":
    main()
