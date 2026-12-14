#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "h3-image-mlx @ git+https://github.com/Anionex/h3-image-mlx@64df997cd00a698302b1303f51028eee179487fe",
# ]
# [tool.uv]
# exclude-newer = "2026-12-02T00:00:00Z"
# ///
"""Standalone child: one engine stage, then exit. No Studio imports, no nested subprocesses.

A stage reads its inputs from stdin and writes its output to stdout, so a run writes no file.
The prompt, the references, the tensors between two stages and the picture stay in memory.
The engine's own stage runner passes these through a work folder, so this child calls the
engine's stage functions itself, with the same arguments in the same order. When the pin
above moves, compare run_stage with the engine's _stage.main again.
"""

import contextlib
import io
import json
import os
import struct
import sys
import time
from pathlib import Path


def event(**data):
    print("\nH3_IMAGE_EVENT " + json.dumps(data), file=sys.stderr, flush=True)


def write_frame(request, blobs):
    """One frame: an 8-byte length, a JSON header, then the named blobs in the header's order."""
    header = json.dumps({"request": request, "blobs": [[name, len(blob)] for name, blob in blobs.items()]}).encode()
    return b"".join((struct.pack(">Q", len(header)), header, *blobs.values()))


def read_frame(data):
    (length,) = struct.unpack(">Q", data[:8])
    header = json.loads(data[8 : 8 + length])
    blobs, offset = {}, 8 + length
    for name, size in header["blobs"]:
        blobs[name] = data[offset : offset + size]
        offset += size
    return header["request"], blobs


def pack_tensors(mx, np, tensors):
    """Each tensor as its raw bytes with its type and shape. numpy has no bfloat16, so the
    bytes travel as uint8 and the reader views them as the named type again."""
    specs, blobs = {}, {}
    for name, value in tensors.items():
        specs[name] = [str(value.dtype).rsplit(".", 1)[-1], list(value.shape)]
        blobs[name] = np.asarray(value.reshape(-1).view(mx.uint8)).tobytes()
    return write_frame(specs, blobs)


def unpack_tensors(mx, np, data):
    specs, blobs = read_frame(data)
    return {
        name: mx.array(np.frombuffer(blobs[name], np.uint8)).view(getattr(mx, kind)).reshape(shape)
        for name, (kind, shape) in specs.items()
    }


def run_stage(stage, request, blobs):
    import mlx.core as mx
    import numpy as np
    from h3_image_mlx import core
    from h3_image_mlx._stage import select_backend
    from h3_image_mlx.models import DIT, TEXT, TOKENIZER, VAE, VAE_CONFIG

    started = time.monotonic()
    info = mx.device_info()
    backend = select_backend(request["backend"], info["device_name"])
    core.backend.set(backend)
    mx.set_cache_limit(96 << 20)
    models = Path(request["models"])
    # The engine opens a reference with PIL, which reads a memory buffer as it reads a path.
    # Only the text and the references stages get the pictures.
    references = [io.BytesIO(blob) for name, blob in blobs.items() if name.startswith("reference-")]
    if stage == "text":
        from h3_image_mlx.text import encode

        embedding, tags, _ = encode(models / TEXT, models / TOKENIZER, request["prompt"], references)
        output = pack_tensors(mx, np, {"embedding": embedding, "tags": tags})
    elif stage == "references":
        from h3_image_mlx.ref_vae import encode_reference

        weights = core.Weights(models / VAE, True)
        stats = json.loads((models / VAE_CONFIG).read_text())
        latents = {}
        for index, reference in enumerate(references):
            latents[str(index)] = encode_reference(weights, reference, stats)
            mx.eval(latents[str(index)])
        output = pack_tensors(mx, np, latents)
    elif stage == "dit":
        from h3_image_mlx.dit import denoise

        inputs = unpack_tensors(mx, np, blobs["embedding"])
        images = unpack_tensors(mx, np, blobs["references"]) if "references" in blobs else {}
        latents = [images[str(index)] for index in range(len(images))]
        width, height = request["width"], request["height"]
        rows = inputs["embedding"].shape[0] + width * height // 1024
        rows += sum(latent.shape[1] * latent.shape[2] // 4 for latent in latents)
        mode = request["dit_mode"]
        resident = mode == "resident" or (
            mode == "auto" and backend == "w8a8" and info["memory_size"] >= 32 * 1024**3 and rows <= 8192
        )
        latent, _ = denoise(
            models / DIT,
            inputs["embedding"],
            width,
            height,
            request["seed"],
            resident,
            latents,
            inputs["tags"],
            # The engine calls the hook after it evaluates the step, so each event is a finished step.
            progress=lambda step, _seconds: event(type="step", step=step),
        )
        output = pack_tensors(mx, np, {"latent": latent})
    elif stage == "vae":
        from h3_image_mlx.vae import decode

        stats = json.loads((models / VAE_CONFIG).read_text())
        picture = io.BytesIO()
        decode(models / VAE, unpack_tensors(mx, np, blobs["latent"])["latent"], stats).save(picture, format="PNG")
        output = picture.getvalue()
    else:
        raise ValueError(f"Unknown stage: {stage}")
    mx.synchronize()
    event(
        type="result",
        stage=stage,
        engine_seconds=time.monotonic() - started,
        peak_memory_bytes=mx.get_peak_memory(),
    )
    return output


def claim_stdout():
    """The pipe to the studio, moved off descriptor 1. A write to descriptor 1 from native
    code then goes to stderr, and cannot land inside the stage's output."""
    output = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    return output


def main(stage, stdin, stdout):
    request, blobs = read_frame(stdin.read())
    # The pipe carries the stage's output and nothing else, so a print from the engine goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        output = run_stage(stage, request, blobs)
    stdout.write(output)
    stdout.flush()


if __name__ == "__main__":
    main(sys.argv[1], sys.stdin.buffer, claim_stdout())
