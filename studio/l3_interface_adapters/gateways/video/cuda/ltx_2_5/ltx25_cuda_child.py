#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "diffusers==0.43.0",
#   "peft==0.22.0",
#   "transformers==5.24.1",
#   "accelerate==1.16.0",
#   "torchvision==0.29.2",
#   "torchaudio==2.11.1",
#   "torchao==0.18.0",
#   "mslk==1.4.0",
#   "huggingface-hub==2.5.0",
#   "pillow==13.0.0",
#   "numpy==2.5.5",
#   "safetensors==0.8.0",
#   "sentencepiece==0.2.3",
#   "protobuf==7.36.2",
#   "imageio==2.38.2",
#   "imageio-ffmpeg==0.8.2",
#   "av==19.0.2",
# ]
# [tool.uv]
# index-strategy = "unsafe-best-match"
# extra-index-url = ["https://download.pytorch.org/whl/cu130"]
# ///
"""
LTX-2.5 on a CUDA GPU, one JSON job per line.

The pipeline is diffusers' `LTX2DFRPipeline`, which is the one the LTX-2.5 checkpoint is
documented for. It runs the distilled eight-value sigma schedule by default, with no
classifier-free guidance, and that is the same schedule the MLX backend runs when it takes
its distilled path. `LTX2Pipeline` would run the base thirty-step schedule instead, which
takes 3.75 times as long for a clip the checkpoint was not trained to make.

The prompt enhancer is the checkpoint's own Gemma 4 E2B, a component of the same pipeline, so it
is resident beside the video model. It serves two calls. A job with `"task": "rewrite"` asks it
for the longer prompt and returns the text, which is the page's Rewrite. A clip whose `enhance`
is true runs it inside the call first; the studio sends false for a prompt it rewrote already.
Its chat template keeps thinking off unless asked, and nothing asks: the answer starts with the
prompt, with no thought block.

The enhancer's language layers run NVFP4 W4A4 with a static cache, so its decode step compiles
once. Measured on the DGX Spark on 2026-11-20, three prompts after a warm-up: bf16 eager wrote
27.7 tokens/s, NVFP4 eager 23.8, bf16 static 33.7, NVFP4 static 60.0. A rewrite of about 150
tokens takes about 2.5 s instead of 5 to 7, and the enhancer holds 7.0 GiB instead of 9.5. The
first rewrite of a child pays the compile, 27.9 s. The NVFP4 text keeps every element of each
prompt and reads a little shorter.
"""

import argparse
import base64
import io
import json
import os
import sys
import time
from fractions import Fraction
from math import ceil
from pathlib import Path

# The compile cache holds generated kernels, never a request's prompt or references. torch
# puts it under /tmp by default, and a reboot drops it, so the first clip pays the compile
# again. Measured on the DGX Spark on the Qwen child: a fresh server with a warm cache took
# 25.59 s against 29.51 s with an empty cache, and the decoded pixels were identical. Keep
# it in the user's cache. TORCHINDUCTOR_CACHE_DIR keeps a value the caller already chose.
os.environ.setdefault("TORCHINDUCTOR_CACHE_DIR", str(Path.home() / ".cache" / "open-imagine" / "torchinductor"))

PTXAS = Path("/usr/local/cuda/bin/ptxas")
DISTILLED_STEPS = 8
"""`LTX2DFRPipeline` runs `DISTILLED_SIGMA_VALUES`, which holds eight values. The count is
the schedule's, not a setting: the checkpoint is distilled to that schedule."""


EDIT_EFFECTS = {
    "day-to-night": ("Day-To-Night", "0.9", "efacd584eb2275c1cbf82c3d80093c428d4382cd", "Day to night"),
    "deblur": ("Deblur", "0.9", "3cb83280c7559fbfd85a499a888f16728f548090", "Deblur"),
    "decompression": ("Decompression", "0.9", "34d894589c9ae0e4e62646c8d3e24fe95862a033", "Decompression"),
    "restore": ("Restore", "1.0", "edcc59233ba034620962fd0fd554a37abaf64c23", "Restore"),
    "water-simulation": ("Water-Simulation", "0.9", "9e390ae5224c8416dc5e627e445c10fa9fca3ab6", "Water simulation"),
    "upscale-2x": ("Pixel-Spatial-Upscaler", "1.0", "0d85601add8298d431507144d370c9aa00ac7863", "Upscale 2x"),
    "clean-plate": ("Clean-Plate", "1.0", "87056fa96550168c92f69a4df911a83d8b2e003a", "Clean plate"),
    "layout-to-render": ("Layout-To-Render", "1.0", "892901ee494ccc0b19b0928c68c12c230fa3a06b", "Layout to Render"),
}
"""Each Edit effect: its adapter card, version, pinned revision and label."""


def prepare_environment() -> None:
    """Use the CUDA ptxas that knows this GPU, and avoid the chunked downloader.

    Triton's bundled ptxas rejects `sm_121a` on the DGX Spark. CUDA 13.0's own compiles
    it. Xet delivery stalls on this network at about 2 KiB/s against 56 MB/s over plain
    HTTPS.
    """
    if PTXAS.is_file():
        os.environ.setdefault("TRITON_PTXAS_PATH", str(PTXAS))
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


DEFAULT_MODEL = "Lightricks/LTX-2.5-Diffusers"
# The snapshot every memory figure was measured on, read from the DGX Spark's cache on
# 2026-12-06. The studio's storage_assets imports it.
DEFAULT_REVISION = "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def answer(document: dict) -> None:
    print(json.dumps(document), flush=True)


def local_snapshot(model: str, revision: str | None = None) -> str:
    """The cached directory of a model id, so the pipeline does not ask the Hub.

    Asking the Hub costs about 13 s per start on this machine even when every file is
    cached: the empty pipeline took 14.1 s to build from the id. The directory is found
    in the cache rather than through `snapshot_download(local_files_only=True)`, which
    refuses a partial cache, and diffusers only fetches the files it needs. A pinned
    revision names its own snapshot; without one, the cache's main ref does.
    """
    from pathlib import Path

    from huggingface_hub import constants

    root = Path(constants.HF_HUB_CACHE) / f"models--{model.replace('/', '--')}"
    if not revision:
        reference = root / "refs" / "main"
        if not reference.is_file():
            return model
        revision = reference.read_text().strip()
    candidate = root / "snapshots" / revision
    return str(candidate) if candidate.is_dir() else model


def resolved_revision(model: str, revision: str | None) -> str | None:
    """The given revision, else the pin for the released repository. Another repository
    has no pin."""
    return revision or (DEFAULT_REVISION if model == DEFAULT_MODEL else None)


def move_by_way_of_memory(module, device: str = "cuda") -> None:
    """Send each weight through ordinary memory before it lands on the device.

    Measured on this machine: safetensors' mmap-backed tensors reach the device at
    128 MB/s; the same tensors from ordinary memory at 14 GiB/s. One group of aliased
    weights is cloned and moved at a time and the clone is dropped as the group lands, so
    the host high-water mark is one tensor. Cloning a whole 38 GB component first holds it
    beside the device copy out of the same pool, and the move then crawls.
    """
    groups: dict[int, list] = {}
    for tensor in [*module.parameters(), *module.buffers()]:
        groups.setdefault(tensor.data.data_ptr(), []).append(tensor)
    for tensors in groups.values():
        landed = tensors[0].data.clone().to(device)
        for tensor in tensors:
            tensor.data = landed


def install_adapter(editor, weight, name: str) -> None:
    """Install a LoRA from a file read into ordinary memory first.

    safetensors' mmap-backed tensors reach the device at 128 MB/s, and the same tensors
    from ordinary memory at 14 GiB/s. Restore took 9.88 to 10.35 s through the memory
    map; the staged read took 0.60 to 0.91 s. Diffusers installs the same state dict it
    would have read from the file.
    """
    from safetensors.torch import load

    editor.load_lora_weights(load(weight.read_bytes()), adapter_name=name)


def load(model: str, revision: str | None = None):
    import torch
    from diffusers import LTX2DFRPipeline

    started = time.time()
    pinned = {"revision": revision} if revision else {}
    pipe = LTX2DFRPipeline.from_pretrained(local_snapshot(model, revision), torch_dtype=torch.bfloat16, **pinned)
    for component in pipe.components.values():
        if hasattr(component, "parameters"):
            move_by_way_of_memory(component, "cuda")
    # Every weight is on the device already; this call sets the pipeline's own bookkeeping.
    pipe.to("cuda")
    # One transformer block is compiled and its code serves every block. The compile runs
    # on the first call of each canvas and frame count, inside that run. On the DGX Spark a
    # 768 x 768, 97-frame clip took 70.8 s eager, 65.6 s on its first compiled run and 53.6
    # s after; the transformer alone went from 60.4 s to 43.0 s.
    # Each canvas and frame count is its own graph, and the page offers 30 of them. Dynamo
    # stops at 8 and runs every later one eager: on the DGX Spark the tenth count in one
    # session hit the limit, and the transformer runs about 40% slower eager. 64 leaves room.
    torch._dynamo.config.recompile_limit = 64
    pipe.transformer.compile_repeated_blocks(fullgraph=False, dynamic=False)
    # A whole long clip decodes in one piece and peaks past the machine: on the DGX Spark a
    # 768 x 768, 361-frame clip left 5 GiB free, and in tiles 14 GiB. Tiles decoded a 121-frame
    # clip in 4.4 s against 5.1 s, and the frames differ by 45.3 dB, where the tiles overlap.
    pipe.vae.enable_tiling()
    prepare_enhancer(pipe)
    torch.cuda.synchronize()
    say(f"loaded {model} in {time.time() - started:.1f}s")
    return pipe


def video_chunks(frames):
    """Keep the exporter's rounding without its complete-clip temporary arrays."""
    import numpy as np

    frames = np.asarray(frames)
    if not frames.size or not (frames.min(initial=0) >= 0 and frames.max(initial=1) <= 1):
        return frames

    import torch

    return (torch.from_numpy((frame[None] * 255).round().astype("uint8")) for frame in frames)


def encode(frames, rate: int, audio=None, audio_sample_rate: int | None = None) -> bytes:
    """Use the pinned pipeline's encoder to keep video and audio in one MP4."""
    import tempfile

    from diffusers.utils.export_utils import encode_video

    with tempfile.TemporaryDirectory(prefix="ltx-cuda-", dir=os.environ.get("SPEECH_GEN_SCRATCH")) as scratch:
        target = Path(scratch) / "clip.mp4"
        encode_video(video_chunks(frames), rate, str(target), audio=audio, audio_sample_rate=audio_sample_rate)
        return target.read_bytes()


def unpack(frames):
    """The clip's frames, whatever shape the pipeline hands back.

    With `output_type="np"` the result is either a list of per-video frame lists or one
    array of (batch, frames, height, width, channels). Taking the first element blindly
    turned a whole clip into one "frame" and imageio refused it: "Image must have 1, 2, 3
    or 4 channels".
    """
    if hasattr(frames, "ndim"):
        if frames.ndim == 5:
            return frames[0]
        return frames
    if isinstance(frames, (list, tuple)) and frames and isinstance(frames[0], (list, tuple)):
        return frames[0]
    return frames


def enhancer_linear(module, name: str) -> bool:
    """A linear layer of the enhancer's language model: not its vision or audio tower, not
    its output head."""
    import torch

    return isinstance(module, torch.nn.Linear) and "language_model" in name and "lm_head" not in name


def prepare_enhancer(pipe) -> None:
    """Quantize the enhancer where it computes, and give it a static cache so its decode
    compiles. The module docstring holds the measurement."""
    enhancer = getattr(pipe, "prompt_enhancer", None)
    if enhancer is None:
        return
    from torchao.prototype.mx_formats import NVFP4DynamicActivationNVFP4WeightConfig
    from torchao.quantization import quantize_

    quantize_(enhancer, NVFP4DynamicActivationNVFP4WeightConfig(), filter_fn=enhancer_linear)
    enhancer.generation_config.cache_implementation = "static"


def rewrite(pipe, job: dict) -> dict:
    """The enhancer's longer prompt, with the instructions a run would use: the image ones when
    a keyframe is given, read from the first, as the pipeline reads a clip's first condition."""
    from diffusers.pipelines.ltx2.utils import (
        LTX2_5_I2V_DEFAULT_SYSTEM_PROMPT,
        LTX2_5_T2V_DEFAULT_SYSTEM_PROMPT,
    )

    references = job.get("references") or []
    image = reference_image(references[0]) if references else None
    system = LTX2_5_I2V_DEFAULT_SYSTEM_PROMPT if image is not None else LTX2_5_T2V_DEFAULT_SYSTEM_PROMPT
    return {"text": pipe.enhance_prompt(job["prompt"], system, image=image)[0]}


def reference_image(encoded: str):
    """A keyframe the parent sent as a base64 PNG, as the pipeline wants it."""
    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(encoded))) as found:
        return found.convert("RGB")


def edit_file(card: str, version: str, adapter: str) -> tuple[str, str]:
    """The repository and file of one effect's adapter."""
    name = "pixel-spatial-upscaler-x2" if adapter == "upscale-2x" else adapter
    return f"Lightricks/LTX-2.5-22b-IC-LoRA-{card}", f"ltx-2.5-22b-ic-lora-{name}-{version}.safetensors"


def fetch_edit_weights() -> None:
    """Download every Edit adapter and the Layout to Render upsampler, so an edit stays offline."""
    from huggingface_hub import hf_hub_download, snapshot_download
    from layout import UPSAMPLER_REPOSITORY, UPSAMPLER_REVISION

    for adapter, (card, version, revision, _) in EDIT_EFFECTS.items():
        repository, filename = edit_file(card, version, adapter)
        hf_hub_download(repo_id=repository, filename=filename, revision=revision)
    # Layout to Render reads the official repository whatever model is configured.
    snapshot_download(UPSAMPLER_REPOSITORY, revision=UPSAMPLER_REVISION, allow_patterns=["latent_upsampler/*"])


def edit_weights(edit: dict) -> Path:
    """Only the server's measured effect can select a cached adapter."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    effects = EDIT_EFFECTS
    selected = effects.get(edit["adapter"])
    if selected is None:
        raise ValueError("The CUDA video edit selected an unsupported adapter.")
    card, version, revision, label = selected
    repository, filename = edit_file(card, version, edit["adapter"])
    if (edit["card"], edit["lora_file"]) != (card, filename):
        raise ValueError("The CUDA video edit selected an unsupported adapter.")
    try:
        return Path(
            hf_hub_download(
                repo_id=repository,
                filename=filename,
                revision=revision,
                local_files_only=True,
            )
        )
    except LocalEntryNotFoundError:
        raise ValueError(f"Install the {label} weights from the LTX CUDA setup guide before editing.") from None


def presentation_intervals(container, rate):
    """Yield each frame and its end time, relative to the first displayed frame."""
    if not container.streams.video:
        raise ValueError("The edit clip has no video frames.")
    decoded = iter(container.decode(video=0))
    frame = next(decoded, None)
    if frame is None:
        raise ValueError("The edit clip has no video frames.")
    period = 1 / Fraction(container.streams.video[0].average_rate or rate)
    origin = frame.pts * frame.time_base if frame.pts is not None else 0
    start = origin
    for following in decoded:
        duration = frame.duration * frame.time_base if frame.duration else period
        end = following.pts * following.time_base if following.pts is not None else start + duration
        end = max(start, end)
        yield frame, end - origin
        frame, start = following, end
    duration = frame.duration * frame.time_base if frame.duration else period
    yield frame, start + duration - origin


def edit_frames(encoded: str, width: int, height: int, count: int, frame_rate: float):
    """Sample the source on the output timeline and keep a 1 + 8k prefix for the video VAE."""
    import av
    from PIL import ImageOps

    frames = []
    rate = Fraction(str(frame_rate))
    with av.open(io.BytesIO(base64.b64decode(encoded)), options={"protocol_whitelist": "pipe"}) as container:
        for frame, end in presentation_intervals(container, rate):
            repeat = min(count, ceil(end * rate)) - len(frames)
            if repeat > 0:
                frames.extend([ImageOps.fit(frame.to_image(), (width, height))] * repeat)
            if len(frames) == count:
                break
    if len(frames) < 9:
        raise ValueError("The edit clip must cover at least 9 frames at the output frame rate.")
    usable = 1 + (len(frames) - 1) // 8 * 8
    return frames[:usable]


def shared_components(pipe) -> dict:
    """Give an editor the resident components without a cast.

    from_pipe always casts the new pipeline, to float32 by default. A BF16 cast turned ten
    float32 rotary buffers of the text encoder and the enhancer into BF16, so a later Generate
    with the same seed drew different pixels. The constructor keeps every tensor as loaded.
    """
    return {name: component for name, component in pipe.components.items() if name != "duration_head"}


def run_edit(pipe, edit: dict, arguments: dict):
    weight = edit_weights(edit)
    factor = 2 if edit["adapter"] == "upscale-2x" else 1
    frames = edit_frames(
        edit["clip"],
        arguments["width"] // factor,
        arguments["height"] // factor,
        arguments["num_frames"],
        arguments["frame_rate"],
    )
    if edit["adapter"] == "layout-to-render":
        from layout import layout_edit

        return layout_edit(pipe, edit, arguments, weight, frames, install_adapter, move_by_way_of_memory)
    from diffusers import LTX2InContextPipeline
    from diffusers.pipelines.ltx2.pipeline_ltx2_ic_lora import LTX2ReferenceCondition
    from diffusers.pipelines.ltx2.utils import DISTILLED_SIGMA_VALUES

    editor = LTX2InContextPipeline(**shared_components(pipe))
    try:
        install_adapter(editor, weight, "edit")
        editor.set_adapters("edit", edit["strength"])
        return editor(
            **arguments,
            reference_conditions=[LTX2ReferenceCondition(frames=frames, strength=1.0)],
            reference_downscale_factor=factor,
            sigmas=DISTILLED_SIGMA_VALUES,
            guidance_scale=1.0,
            stg_scale=0.0,
            modality_scale=1.0,
            guidance_rescale=0.0,
            audio_guidance_scale=1.0,
            audio_stg_scale=0.0,
            audio_modality_scale=1.0,
            audio_guidance_rescale=0.0,
        )
    finally:
        # A failed load can install some layers. The next job reuses this transformer.
        editor.unload_lora_weights()


def decode_track(encoded: str, rate: int, limit: int):
    """The track as stereo float samples at the given rate, decoded in memory and only as
    far as the clip. Every track is stereo because the audio VAE's first convolution takes
    two channels."""
    samples = decoded_samples(encoded, rate, limit)
    if samples is None:
        raise ValueError("The audio track holds no sound this child can decode.")
    return samples


def decoded_samples(encoded: str, rate: int, limit: int):
    """The first audio stream as stereo float samples at `rate`, cut to `limit`; None when it
    decodes to no sound."""
    import av
    import numpy as np

    pieces, kept = [], 0
    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=rate)
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                piece = resampled.to_ndarray()
                pieces.append(piece)
                kept += piece.shape[1]
            if kept >= limit:
                break
        else:
            pieces.extend(resampled.to_ndarray() for resampled in resampler.resample(None))
    if not pieces:
        return None
    return np.concatenate(pieces, axis=1)[:, :limit].astype("float32")


def source_track(encoded: str, rate: int, limit: int):
    """The source clip's first audio track as stereo samples at `rate`, cut to `limit`.

    None when the clip has no audio stream, or one that decodes to no sound, so a silent source
    gives a silent result. Layout to Render keeps this track instead of the one the model
    generates, as the Mac runner does.
    """
    import av

    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.audio:
            return None
    return decoded_samples(encoded, rate, limit)


def fitted_track(samples, length: int):
    """The samples padded with silence or cut to `length`, as a tensor the encoder takes."""
    import numpy as np
    import torch

    if samples.shape[1] < length:
        samples = np.pad(samples, ((0, 0), (0, length - samples.shape[1])))
    return torch.from_numpy(np.ascontiguousarray(samples[:, :length]))


def waveform_to_mel(pipe, waveform):
    """The official AudioProcessor front end: torchaudio mel, then the log the VAE reads.

    Its parameters are the audio VAE's, not the vocoder's: the vocoder's own mel runs at hop
    80 for bandwidth extension, while the VAE was trained at hop 160, n_fft 1024.
    """
    import torch
    import torchaudio

    config = pipe.audio_vae.config
    device = pipe.audio_vae.device
    rate = int(config.sample_rate)
    fft_size = int(config.get("n_fft", 1024) or 1024)
    # Reflection padding must be shorter than the decoded track on each side.
    minimum_samples = fft_size // 2 + 1
    if waveform.shape[-1] < minimum_samples:
        duration_ms = minimum_samples * 1000 / rate
        raise ValueError(
            f"LTX-2.5 on CUDA needs at least {minimum_samples} audio samples at {rate} Hz "
            f"after resampling (about {duration_ms:.1f} ms). Use a longer track."
        )
    transform = torchaudio.transforms.MelSpectrogram(
        sample_rate=rate,
        n_fft=fft_size,
        win_length=fft_size,
        hop_length=int(config.mel_hop_length),
        f_min=0.0,
        f_max=rate / 2.0,
        n_mels=int(config.mel_bins),
        window_fn=torch.hann_window,
        center=True,
        pad_mode="reflect",
        power=1.0,
        mel_scale="slaney",
        norm="slaney",
    ).to(device=device)
    signal = torch.from_numpy(waveform)[None].to(device=device)
    mel = torch.log(torch.clamp(transform(signal), min=1e-5))
    return mel.permute(0, 1, 3, 2).contiguous()


def encode_track(pipe, waveform):
    """The track's audio latents, frozen so the video branch cross-attends to it."""
    import torch

    mel = waveform_to_mel(pipe, waveform).to(pipe.audio_vae.dtype)
    with torch.no_grad():
        return pipe.audio_vae.encode(mel).latent_dist.mean


def run(pipe, job: dict) -> dict:
    import torch

    seen = {"count": 0}
    steps = 11 if (job.get("edit") or {}).get("adapter") == "layout-to-render" else DISTILLED_STEPS

    def on_step(_pipe, index, _timestep, callback_kwargs):
        seen["count"] = index + 1
        say(f"step {seen['count']}/{steps}")
        return callback_kwargs

    arguments = {
        "prompt": job["prompt"],
        "height": int(job["height"]),
        "width": int(job["width"]),
        "num_frames": int(job.get("frames", 97)),
        "frame_rate": float(job.get("frame_rate", 24.0)),
        "generator": torch.Generator(device="cpu").manual_seed(int(job["seed"])),
        "output_type": "np",
        "return_dict": False,
        "callback_on_step_end": on_step,
    }
    seconds = arguments["num_frames"] / arguments["frame_rate"]
    track = None
    output_rate = int(pipe.vocoder.config.output_sampling_rate)
    if job.get("audio"):
        # A track is frozen audio conditioning: the video branch cross-attends to the
        # supplied speech, and the clip keeps that track instead of generated sound.
        vae_rate = int(pipe.audio_vae.config.sample_rate)
        arguments["audio_latents"] = encode_track(pipe, decode_track(job["audio"], vae_rate, round(seconds * vae_rate)))
        arguments["freeze_audio"] = True
        track = torch.from_numpy(decode_track(job["audio"], output_rate, round(seconds * output_rate)))
    source = None
    layout = (job.get("edit") or {}).get("adapter") == "layout-to-render"
    if layout and job.get("include_audio", True):
        # Read before the render, so a source whose track cannot be decoded costs no GPU time.
        source = source_track(job["edit"]["clip"], output_rate, round(seconds * output_rate))
    if job.get("enhance"):
        arguments["enable_prompt_enhancement"] = True
    if job.get("references"):
        # The pipeline's own conditioning item: it resizes, re-compresses and encodes the
        # picture, and pins one frame at the index with the strength the run asked for.
        from diffusers.pipelines.ltx2 import LTX2VideoCondition

        arguments["conditions"] = [
            LTX2VideoCondition(
                frames=reference_image(entry["png_base64"]),
                index=int(entry.get("frame_index", 0)),
                strength=float(entry.get("strength", 1.0)),
            )
            for entry in job["references"]
        ]
    result = run_edit(pipe, job["edit"], arguments) if job.get("edit") else pipe(**arguments)
    frames = unpack(result[0])
    audio, audio_sample_rate = None, None
    if layout:
        if source is not None:
            # The clip can be shorter than asked: the source keeps a 1 + 8k prefix of frames.
            audio = fitted_track(source, round(len(frames) / arguments["frame_rate"] * output_rate))
            audio_sample_rate = output_rate
    elif job.get("include_audio", True):
        if track is not None:
            audio, audio_sample_rate = track, output_rate
        else:
            if result[1] is None:
                raise ValueError("LTX-2.5 returned no audio for a clip that requires audio.")
            audio = result[1][0]
            audio_sample_rate = output_rate
    payload = encode(frames, int(arguments["frame_rate"]), audio, audio_sample_rate)
    return {
        "mp4": base64.b64encode(payload).decode("ascii"),
        "seconds": round(len(frames) / arguments["frame_rate"], 3),
        "width": arguments["width"],
        "height": arguments["height"],
        "frames": len(frames),
        "steps": seen["count"] or steps,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--revision", default=None)
    parser.add_argument("--fetch-edit", action="store_true", help="Download the Edit weights, then exit.")
    arguments = parser.parse_args()
    prepare_environment()
    if arguments.fetch_edit:
        fetch_edit_weights()
        return 0
    import torch

    if not torch.cuda.is_available():
        say("CUDA is not available in this environment")
        return 2
    pipe = load(arguments.model, resolved_revision(arguments.model, arguments.revision))
    say("ready")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = {}
        try:
            job = json.loads(line)
            reply = rewrite(pipe, job) if job.get("task") == "rewrite" else run(pipe, job)
            answer({**reply, "request_id": job.get("request_id", "")})
        except Exception as error:  # the parent turns this into a failed job
            answer({"error": f"{type(error).__name__}: {error}", "request_id": job.get("request_id", "")})
        finally:
            # PyTorch keeps a run's peak in its cache. On the DGX Spark a 768 x 768, 241-frame
            # clip left the child holding 99.7 GiB, against 78.2 GiB with this release, and the
            # next clips ran up to 1.7 times slower in the memory that was left.
            torch.cuda.empty_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
