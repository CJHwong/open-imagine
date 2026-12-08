#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "torch==2.15.0",
#   "diffusers==0.43.0",
#   "transformers==5.24.1",
#   "accelerate==1.16.0",
#   "torchvision==0.29.2",
#   "torchao==0.18.0",
#   "mslk==1.4.0",
#   "huggingface-hub==2.5.0",
#   "pillow==13.0.0",
#   "numpy==2.5.5",
#   "safetensors==0.8.0",
#   "sentencepiece==0.2.3",
#   "protobuf==7.36.2",
#   "av==19.0.2",
#   "hyperflow-h3-flash @ git+https://github.com/Video-Rebirth/hyperflow-h3-flash@dc67ea77de7795a570a41f98dc97e48f66a5828b",
# ]
# [tool.uv]
# index-strategy = "unsafe-best-match"
# extra-index-url = ["https://download.pytorch.org/whl/cu130"]
# ///
"""MiniMax H3 on a CUDA GPU, one JSON job per line.

The pipeline is diffusers' modular `MiniMaxH3Blocks`, which picks its workflow per call from
the inputs: text alone is `t2va`, a first or last frame is `fl2va`, and pictures, with or
without a track, are `ref2va`. The last runs on its own transformer, so the child holds both.

The checkpoint is 62 GiB of each transformer and 63 GiB of encoder in bfloat16, more than the
DGX Spark holds. Every linear lands on the device one at a time and is quantized to NVFP4 W4A4
as it lands, so the bf16 copy is never whole on the device. Measured there on 2026-11-20: the
encoder and both transformers held 56.3 GiB, and free memory never fell under 48.7 GiB while
they loaded, in 133 s from the bf16 files. A pack of the quantized weights would save part of
that load and nothing else, so there is none. Against FP8, NVFP4 ran each step 1.9 to 2.3
times as fast, held 37 GiB less with both transformers, and drew frames with no visible grain
at 512 x 288 and 1024 x 576.

An audio track is a reference, not the clip's soundtrack. The pipeline places a reference
before the clip on its own clock, so the picture is not timed to the track; the sound the
model generates with the frames is conditioned on it, as a voice or a sound to follow. The
clip keeps that generated sound.

The encoder is cut after layer 50, the one H3 reads, and its head is dropped.

With `--flash` the child runs HyperFlow H3 Flash: the same encoder, VAEs and workflows, with
Video Rebirth's two pruned transformers and its sampler, which hands each step its endpoint as
well as its time. The base transformers are not fetched. Flash's low-rank pairs, its per-block
AdaLN projections and its output norm stay in bf16, as its own code keeps them: the last two take
a 16-wide input, which the NVFP4 kernel refused on the DGX Spark on 2026-11-24.
"""

import argparse
import base64
import functools
import io
import json
import math
import os
import re
import sys
import time
from pathlib import Path

PTXAS = Path("/usr/local/cuda/bin/ptxas")
DEFAULT_MODEL = "MiniMaxAI/MiniMax-H3"
DEFAULT_REVISION = "1cc7549f2cf0af8ff2f09b24f3c57303c8aa6317"
"""The release the measurements ran on. `refs/main` is not trusted: on the DGX Spark it still
named an older snapshot that held only the encoder."""
WEIGHTS = (
    "model_index.json",
    "modular_model_index.json",
    "LICENSE",
    "transformer/*",
    "transformer_ref/*",
    "text_encoder/*",
    "vae/*",
    "audio_vae/*",
    "processor/*",
    "tokenizer/*",
    "scheduler/*",
    "audio_scheduler/*",
)
TRANSFORMERS = ("transformer", "transformer_ref")
QUANTIZED = ("text_encoder", *TRANSFORMERS)
SHARED = tuple(pattern for pattern in WEIGHTS if pattern.split("/")[0] not in TRANSFORMERS)
"""What Flash reads from the base release: everything but its transformers."""
SHARED_FOLDERS = ("text_encoder", "vae", "audio_vae")
"""A cached base snapshot without these is fetched again: an interrupted download that left only
the encoder would otherwise fail later, inside the pipeline, without naming the missing files."""
FLASH_MODEL = "VideoRebirthAI/hyperflow-h3-flash"
FLASH_REVISION = "6834923e1a9ca4d15a2349a622b6677bea1404cb"
FLASH_FOLDERS = {"transformer": "fl2va_bf16", "transformer_ref": "ref2va_bf16"}
FLASH_WEIGHTS = (*(f"{folder}/*" for folder in FLASH_FOLDERS.values()), "LICENSE", "NOTICE")
FLASH_SWAPS = {"set_timesteps": 3, "denoiser": 3}
"""The blocks Flash replaces in the three workflows: one timestep step and one denoiser each."""
FLASH_KEPT = ("adaln_proj.", "norm_out.")
"""The fragments end with a dot: `adaln_proj.linear` and `norm_out.linear` are kept, and a name
that merely starts with the word is not."""
MIN_SECONDS = 3.0
"""diffusers refuses a clip under 5 s, a property of its pipeline and not of the weights: the MLX
engine renders 73 frames, 3.04 s, on the same checkpoint. The two duration checks read this
floor from the pipeline and nothing else reads it."""
TEXT_GAIN = 10 ** (6.8 / 20)
"""The Flash text clips measured 6.8 dB quieter than base H3 at seed 7 through the studio; the
picture clips were level. This is the amplitude ratio that matches the base for text."""


def prepare_environment() -> None:
    """Use the CUDA ptxas that knows this GPU, and avoid the chunked downloader.

    Triton's bundled ptxas rejects `sm_121a` on the DGX Spark, and the NVFP4 kernels compile
    through it. Xet delivery stalls on that network where plain HTTPS runs at full speed.
    """
    if PTXAS.is_file():
        os.environ.setdefault("TRITON_PTXAS_PATH", str(PTXAS))
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class Rejected(ValueError):
    """The job's input was refused before the GPU saw any of it. The reply marks it
    "rejected", and the studio keeps the model loaded rather than starting a new child."""


def answer(document: dict) -> None:
    print(json.dumps(document), flush=True)


def _has_weights(folder: Path) -> bool:
    """A folder with its configs but no weight file cannot load. The pinned snapshot on this
    machine kept such a `transformer` folder, and the pipeline failed later with a None module.
    """
    return folder.is_dir() and any(folder.glob("*.safetensors"))


def snapshot(
    model: str, revision: str, patterns: tuple[str, ...] = WEIGHTS, needed: tuple[str, ...] = TRANSFORMERS
) -> str:
    """The pinned release on this machine, fetched once when it is not there.

    A cached snapshot that holds the `needed` folders and their weight files is used without
    asking the Hub, which costs seconds per start.
    """
    from huggingface_hub import constants, snapshot_download

    cached = Path(constants.HF_HUB_CACHE) / f"models--{model.replace('/', '--')}" / "snapshots" / revision
    if all(_has_weights(cached / folder) for folder in needed):
        return str(cached)
    local = Path(model).expanduser()
    if local.is_dir():
        return str(local)
    say(f"fetching {model} at {revision[:12]}")
    return snapshot_download(model, revision=revision, allow_patterns=list(patterns))


def component(pipe, name: str):
    found = getattr(pipe, name, None)
    return found if found is not None else pipe.components[name]


def move_by_way_of_memory(module, device: str = "cuda") -> None:
    """Send each weight through ordinary memory before it lands on the device.

    safetensors' file-backed tensors reach the device at 0.19 GB/s on the DGX Spark, and the
    same tensors from ordinary memory at 59.6 GB/s. One group of aliased weights is cloned and
    moved at a time, so the host holds one tensor beyond the model.
    """
    groups: dict[int, list] = {}
    for tensor in [*module.parameters(), *module.buffers()]:
        groups.setdefault(tensor.data.data_ptr(), []).append(tensor)
    for tensors in groups.values():
        if tensors[0].data.device.type == device:
            continue
        landed = tensors[0].data.clone().to(device)
        for tensor in tensors:
            tensor.data = landed


def land_in_nvfp4(module, kept: tuple[str, ...] = ()) -> None:
    """Move a module to the device one linear at a time, each quantized to NVFP4 as it lands.

    A bf16 linear whose name contains one of the `kept` fragments lands as it is: the encoder's
    vision tower reads pictures, and the dropped head never runs. What is not a linear follows
    at the end.
    """
    import torch
    from torchao.prototype.mx_formats import NVFP4DynamicActivationNVFP4WeightConfig
    from torchao.quantization import quantize_

    config = NVFP4DynamicActivationNVFP4WeightConfig()
    for name, layer in list(module.named_modules()):
        if not isinstance(layer, torch.nn.Linear) or layer.weight.dtype != torch.bfloat16:
            continue
        if any(part in name for part in kept):
            continue
        move_by_way_of_memory(layer, "cuda")
        quantize_(layer, config)
    move_by_way_of_memory(module, "cuda")


def drop_unread_encoder_parts(pipe) -> None:
    """H3 reads the input of encoder layer 50, so the layers after it and the head never run."""
    import torch

    encoder = component(pipe, "text_encoder")
    del encoder.model.language_model.layers[pipe.text_encoder_layer + 1 :]
    encoder.lm_head = torch.nn.Identity()


def split_decoder_bias(vae) -> None:
    """Add the bias after the multiply in each down projection of the video decoder.

    With the bias fused, cuBLAS sends this one shape, 1797 tokens through 8192 to 2048, to an
    sm80 kernel with 16x16 tiles: 4.45 ms a call at 13.6 TFLOP/s on the DGX Spark, 26 of the
    56 s a 1280x704 decode takes. Without the bias it takes the native kernel at 0.87 ms, and
    the separate add rounds the sum once more in bf16. The decoder's other projections already
    run near 83 TFLOP/s, so they keep the fused bias.
    """
    down = [layer for name, layer in vae.decoder.named_modules() if name.endswith(".ff.net.2")]
    expected = vae.config.decoder_num_layers
    if len(down) != expected:
        raise RuntimeError(f"The video decoder changed: found {len(down)} of {expected} down projections.")
    if any(layer.bias is None for layer in down):
        raise RuntimeError("The video decoder changed: its down projections have no bias.")
    for layer in down:
        layer.forward = functools.partial(_bias_after_multiply, layer)


def _bias_after_multiply(layer, hidden):
    from torch.nn import functional

    # Read the weight at call time: `move_by_way_of_memory` replaces its storage.
    return functional.linear(hidden, layer.weight).add_(layer.bias)


UPSTREAM_AMAX = "tensor_amax = torch.max(torch.abs(input_tensor))"
"""The two-pass amax in torchao 0.18's NVFP4 linear, mm and addmm handlers. `read_amax_once`
replaces it, and refuses to start when a handler no longer carries it."""


def read_amax_once() -> None:
    """Quantize each NVFP4 activation with its per-tensor amax read in one pass.

    torchao writes `abs(x)` whole and reads it back for the max. The infinity norm is the same
    exact maximum in one read: 4.72 ms against 1.58 ms for 12950 rows by 14336 on the DGX Spark,
    byte-equal on NaN, infinity, -0 and subnormals, inside a 15.1 ms NVFP4 linear. The input
    then goes to torchao's own handler, which passes an NVFP4 input through as it is.
    """
    import inspect
    import math

    import torch
    from torchao.prototype.mx_formats import nvfp4_tensor

    tensor = nvfp4_tensor.NVFP4Tensor
    handlers = (nvfp4_tensor.nvfp4_linear, nvfp4_tensor.nvfp4_mm, nvfp4_tensor.nvfp4_addmm)
    if any(UPSTREAM_AMAX not in inspect.getsource(handler) for handler in handlers):
        raise RuntimeError("torchao's NVFP4 handlers changed: the one-pass amax no longer matches them.")
    linear, mm, addmm = handlers

    def quantized(hidden, weight):
        settings = weight.act_quant_kwargs
        amax = torch.linalg.vector_norm(hidden, ord=math.inf)
        return tensor.to_nvfp4(
            hidden,
            block_size=settings.block_size,
            per_tensor_scale=nvfp4_tensor.per_tensor_amax_to_scale(amax),
            is_swizzled_scales=settings.is_swizzled_scales,
            use_triton_kernel=settings.use_triton_kernel,
        )

    def dynamic(hidden, weight) -> bool:
        if isinstance(hidden, tensor) or not isinstance(weight, tensor):
            return False
        return weight.act_quant_kwargs is not None and weight.act_quant_kwargs.use_dynamic_per_tensor_scale

    @tensor.implements([torch.nn.functional.linear, torch.ops.aten.linear.default])
    def _linear(func, types, args, kwargs):
        hidden, weight = args[0], args[1]
        if not dynamic(hidden, weight):
            return linear(func, types, args, kwargs)
        rows = quantized(hidden.view(-1, hidden.shape[-1]), weight)
        result = linear(func, types, (rows, *args[1:]), kwargs)
        return result.reshape(*hidden.shape[:-1], result.shape[-1])

    @tensor.implements([torch.ops.aten.mm.default, torch.ops.aten.matmul.default])
    def _mm(func, types, args, kwargs):
        hidden, weight = args[0], args[1]
        if not dynamic(hidden, weight):
            return mm(func, types, args, kwargs)
        return mm(func, types, (quantized(hidden, weight), *args[1:]), kwargs)

    @tensor.implements([torch.ops.aten.addmm.default])
    def _addmm(func, types, args, kwargs):
        bias, hidden, weight = args[0], args[1], args[2]
        if not dynamic(hidden, weight):
            return addmm(func, types, args, kwargs)
        return addmm(func, types, (bias, quantized(hidden, weight), *args[2:]), kwargs)


def build_pipeline(path: str, flash: bool = False):
    """The three workflows with the drive steps in each, and Flash's two blocks when `flash` is
    set, built before the pipeline: `init_pipeline` copies the blocks, so a change on a built
    pipeline does not reach the blocks it runs. Built this way the base pipeline has the same
    class, components, config and block tree as `ModularPipeline.from_pretrained`, checked on
    the DGX Spark on 2026-12-07. `_swap` is not Flash's public surface, so the count it reports
    is checked against the one this child was measured with."""
    from diffusers.modular_pipelines.minimax_h3 import MiniMaxH3Blocks

    blocks = MiniMaxH3Blocks()
    if flash:
        from hyperflow_h3_flash.blocks import _swap

        counts = {"set_timesteps": 0, "denoiser": 0}
        _swap(blocks, counts)
        if counts != FLASH_SWAPS:
            raise RuntimeError(f"HyperFlow H3 Flash replaced {counts} blocks, where this child expects {FLASH_SWAPS}.")
    insert_drive_steps(blocks, *drive_steps())
    insert_keyframe_steps(blocks)
    insert_reference_keyframe_steps(blocks)
    return blocks.init_pipeline(path)


DRIVE_WORKFLOWS = 3
"""`t2va`, `fl2va` and `ref2va`: each runs its own denoise sequence, and each takes the drive."""


def insert_drive_steps(blocks, hold, release) -> None:
    """Put `hold` before the timestep plan and `release` before the rows are unpacked, in each
    workflow's denoise sequence. The plan reads the count of held rows, and the unpacking drops
    that many leading audio rows, so the count goes back to the references' own after the loop."""
    sequences = []

    def visit(container) -> None:
        steps = getattr(container, "sub_blocks", None) or {}
        if "set_timesteps" in steps and "after_denoise" in steps:
            steps.insert("hold_drive", hold(), list(steps).index("set_timesteps"))
            steps.insert("release_drive", release(), list(steps).index("after_denoise"))
            sequences.append(container)
            return
        for block in list(steps.values()):
            visit(block)

    visit(blocks)
    if len(sequences) != DRIVE_WORKFLOWS:
        raise RuntimeError(f"The pipeline has {len(sequences)} denoise sequences, where this child expects 3.")


def drive_steps():
    """The two steps that hold a soundtrack in the clip's own audio rows.

    diffusers' scheduler step writes only the audio rows after `num_condition_audio_rows`, and the
    timestep plan pins those leading rows at t = 1, clean; Flash's plan pins them at t = r = 1. The
    layout already puts the clip's audio rows on the clip's clock, after any reference sound. So
    the soundtrack, encoded the way a reference soundtrack is, replaces the drawn noise of those
    rows, and the count of held rows grows to cover them. The noise is still drawn first, so a seed
    keeps its picture noise. On the DGX Spark on 2026-12-07, with the real blocks and a stub
    transformer, the held rows left the loop bit-identical and every step planned them at t = 1.
    """
    import torch
    from diffusers.modular_pipelines import ComponentSpec, InputParam, ModularPipelineBlocks, OutputParam

    class HoldDriveAudio(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def expected_components(self):
            return [ComponentSpec("audio_vae")]

        @property
        def inputs(self):
            return [
                InputParam("drive_audio", description="A (2, samples) float32 soundtrack to hold."),
                InputParam("audio_latents", required=True),
                InputParam("num_audio_latents", required=True),
                InputParam("num_condition_audio_rows", default=0),
            ]

        @property
        def intermediate_outputs(self):
            return [
                OutputParam("audio_latents"),
                OutputParam("num_condition_audio_rows"),
                OutputParam("num_reference_audio_rows"),
            ]

        @torch.no_grad()
        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            block_state.num_reference_audio_rows = block_state.num_condition_audio_rows
            if block_state.drive_audio is not None:
                rows = drive_rows(components.audio_vae, block_state.drive_audio, block_state.num_audio_latents)
                block_state.audio_latents[block_state.num_condition_audio_rows :] = rows.to(block_state.audio_latents)
                block_state.num_condition_audio_rows = block_state.audio_latents.shape[0]
            self.set_block_state(state, block_state)
            return components, state

    class ReleaseDriveAudio(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [InputParam("num_reference_audio_rows", default=0)]

        @property
        def intermediate_outputs(self):
            return [OutputParam("num_condition_audio_rows")]

        @torch.no_grad()
        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            block_state.num_condition_audio_rows = block_state.num_reference_audio_rows
            self.set_block_state(state, block_state)
            return components, state

    return HoldDriveAudio, ReleaseDriveAudio


def drive_rows(audio_vae, waveform, latents: int):
    """A (2, samples) soundtrack as `latents` channel-major rows per channel, encoded as diffusers'
    reference encoder encodes a reference soundtrack: the posterior mean, normalized in float32.
    It is silence-padded or cut to whole latents first, as the MLX engine does."""
    import numpy as np
    import torch

    want = latents * audio_vae.hop_length
    wave = np.pad(waveform, ((0, 0), (0, max(0, want - waveform.shape[1]))))[:, :want]
    wave = np.ascontiguousarray(np.clip(wave, -1.0, 1.0)[:, None], dtype=np.float32)
    device = next(audio_vae.parameters()).device
    with torch.no_grad():
        posterior = audio_vae.encode(torch.from_numpy(wave).to(device), return_dict=False)[0]
    found = posterior.mode().float().cpu().numpy()[..., :latents].transpose(0, 2, 1)
    settings = audio_vae.config
    mean = np.asarray(settings.latents_mean, dtype=np.float32).reshape(1, 1, -1)
    spread = np.asarray(settings.latents_std, dtype=np.float32).reshape(1, 1, -1)
    rows = ((found - mean) / spread).reshape(-1, settings.latent_channels)
    return torch.from_numpy(np.ascontiguousarray(rows))


KEYFRAME_SELECTORS = 4
"""The four switches that pick a workflow from the inputs: media preparation, the text encoder,
the VAE encoder and the denoise sequence. Each picks `fl2va` on a first or last frame only."""
KEYFRAME_LAYOUTS = 2
"""The `t2va` and `fl2va` layout steps, one class. `t2va` anchors nothing, so the patch is inert there."""


def insert_keyframe_steps(blocks) -> None:
    """Let `fl2va` take a keyframe on any frame of the clip, not only on its ends.

    diffusers' `fl2va` already carries a list of keyframes through the vision presentation, the
    keyframe encode, the conditioning noise and the per-row timesteps. Three places tie it to the
    ends: the switches, which see only `image` and `last_image`; the resize step, which builds the
    anchors from those two; and the layout, which places only "first" and "last". This adds a
    `timed_keyframes` input to all three. A clip without one runs exactly as before."""
    selectors, layouts, resizes = [], [], []

    def visit(container) -> None:
        steps = getattr(container, "sub_blocks", None) or {}
        if list(getattr(container, "block_trigger_inputs", ())) == ["references", "image", "last_image"]:
            take_timed_keyframes(container)
            selectors.append(container)
            # The VAE encoder's switch names its keyframe branch "keyframes" too; only the resize
            # step is replaced.
            if type(steps.get("keyframes")).__name__ == "MiniMaxH3ResizeStep":
                steps["keyframes"] = timed_resize(type(steps["keyframes"]))()
                resizes.append(steps["keyframes"])
        for block in list(steps.values()):
            if type(block).__name__ == "MiniMaxH3PrepareLayoutStep":
                block.build_packed_sequence = timed_layout(type(block).build_packed_sequence)
                layouts.append(block)
            visit(block)

    visit(blocks)
    found = (len(selectors), len(resizes), len(layouts))
    if found != (KEYFRAME_SELECTORS, 1, KEYFRAME_LAYOUTS):
        raise RuntimeError(
            f"The pipeline has {found[0]} workflow switches, {found[1]} keyframe resize steps and {found[2]} "
            f"keyframe layouts, where this child expects {KEYFRAME_SELECTORS}, 1 and {KEYFRAME_LAYOUTS}."
        )


def insert_reference_keyframe_steps(blocks) -> None:
    """Let `ref2va` take keyframes beside its references, by the rule of Viggle Remake
    (Viggle/Viggle-Remake@7e5be143, inference/sample.py, Apache-2.0): each keyframe is encoded
    after the references and packed right before the target audio, on the target's clock at its
    pixel frame times 5/3. The vision tower does not see it, so the prompt's <Picture n> names
    the pictures only. Viggle lets its keyframes go at 1 - t = 0.9 for its LoRA; here they hold
    for every step, as `fl2va` holds its keyframes. A run without `reference_keyframes` packs as
    before."""
    encoders, layouts = [], []

    def visit(container) -> None:
        steps = getattr(container, "sub_blocks", None) or {}
        for name, block in list(steps.items()):
            kind = type(block).__name__
            if kind == "MiniMaxH3Ref2VAReferenceEncoderStep":
                steps[name] = keyframed_references(type(block))()
                encoders.append(steps[name])
            elif kind == "MiniMaxH3Ref2VAPrepareLayoutStep":
                steps[name] = keyframed_reference_layout(type(block))()
                layouts.append(steps[name])
            else:
                visit(block)

    visit(blocks)
    if (len(encoders), len(layouts)) != (1, 1):
        raise RuntimeError(
            f"The pipeline has {len(encoders)} reference encoders and {len(layouts)} reference layouts, "
            "where this child expects one of each."
        )


def keyframed_references(encode):
    """diffusers' reference encoder, then each keyframe encoded the way `fl2va` encodes one."""
    from diffusers.modular_pipelines import InputParam
    from diffusers.modular_pipelines.minimax_h3.encoders import encode_vae_condition

    class KeyframedReferences(encode):
        @property
        def inputs(self):
            return [*super().inputs, InputParam("reference_keyframes", description="(image, frame) pairs.")]

        def __call__(self, components, state):
            import numpy as np
            import torch

            components, state = super().__call__(components, state)
            keyframes = state.get("reference_keyframes") or ()
            if keyframes:
                encoded = [
                    encode_vae_condition(
                        components.vae,
                        torch.from_numpy(np.array(image))
                        .to(components._execution_device)
                        .permute(2, 0, 1)[None, :, None],
                        components.pixel_mean,
                        components.pixel_std,
                        components.keyframe_encode_seed,
                    )
                    for image, _ in keyframes
                ]
                state.set("condition_latents", [*state.get("condition_latents"), *encoded])
            return components, state

    return KeyframedReferences


def keyframed_reference_layout(layout):
    """diffusers' `ref2va` layout over the references, with the keyframe blocks spliced in."""

    class KeyframedReferenceLayout(layout):
        frames: tuple[int, ...] = ()

        def __call__(self, components, state):
            self.frames = tuple(frame for _, frame in state.get("reference_keyframes") or ())
            return super().__call__(components, state)

        def build_ref2va_packed_sequence(self, text_token_tags, references, condition_latents, *rest):
            build = layout.build_ref2va_packed_sequence
            count = len(self.frames)
            plain = condition_latents[: len(condition_latents) - count]
            packed = build(text_token_tags, references, plain, *rest)
            if not count:
                return packed
            latent_height, latent_width, patch_size = rest[2], rest[3], rest[5]
            return splice_keyframes(
                packed, self.frames, text_token_tags.shape[0], latent_height, latent_width, patch_size, rest[8]
            )

    return KeyframedReferenceLayout


def splice_keyframes(packed, frames, text, latent_height, latent_width, patch_size, video_tag):
    """Viggle's splice: the keyframe blocks go in at the first target audio row, each at the
    target's rotary origin plus its pixel frame times 5/3, and count as conditioning rows."""
    import numpy as np
    import torch

    position_ids, tags, video_indices, audio_indices, text_indices, video_rows, audio_rows = packed
    position_ids, tags = position_ids.numpy(), tags.numpy()
    video_indices, audio_indices = video_indices.numpy(), audio_indices.numpy()
    start = text + video_rows + audio_rows
    origin = float(position_ids[start, 0])
    grid, _ = spatial_grid(latent_height, latent_width, patch_size[1], patch_size[2])
    blocks = []
    for frame in frames:
        block = np.zeros((len(grid), 3), dtype=np.float64)
        block[:, 0] = origin + frame * ROPE_FRAME_RESCALE
        block[:, 1:] = grid
        blocks.append(block)
    added = len(grid) * len(frames)
    position_ids = np.concatenate([position_ids[:start], *blocks, position_ids[start:]])
    tags = np.concatenate([tags[:start], np.full(added, video_tag, dtype=tags.dtype), tags[start:]])
    video_indices = np.concatenate(
        [
            video_indices[video_indices < start],
            np.arange(start, start + added),
            video_indices[video_indices >= start] + added,
        ]
    )
    audio_indices = np.where(audio_indices >= start, audio_indices + added, audio_indices)
    arrays = [torch.from_numpy(array) for array in (position_ids, tags, video_indices, audio_indices)]
    return (*arrays, text_indices, video_rows + added, audio_rows)


def take_timed_keyframes(selector) -> None:
    """Make one workflow switch pick the keyframe branch on a timed keyframe as well."""
    original = selector.select_block
    branch = "keyframes" if "keyframes" in selector.sub_blocks else "fl2va"

    def select_block(**kwargs):
        chosen = original(**kwargs)
        if chosen is None and kwargs.get("timed_keyframes"):
            return branch
        return chosen

    selector.select_block = select_block
    selector.block_trigger_inputs = [*selector.block_trigger_inputs, "timed_keyframes"]


def timed_resize(resize):
    """diffusers' resize step, then each timed keyframe placed among the first and last frames by
    its frame. The child fits a timed keyframe to the canvas before it gets here."""
    from diffusers.modular_pipelines import InputParam

    class TimedResize(resize):
        @property
        def inputs(self):
            return [
                *super().inputs,
                InputParam("timed_keyframes", description="(image, frame) pairs, fitted to the canvas."),
                InputParam("keyframe_pictures", description="Pictures beside the keyframes, at their own size."),
            ]

        def __call__(self, components, state):
            components, state = super().__call__(components, state)
            # The anchors and keyframes are this step's outputs, which a block state does not read
            # back, so they are merged on the pipeline state.
            timed = [(f"frame:{frame}", image) for image, frame in state.get("timed_keyframes") or ()]
            pictures = state.get("keyframe_pictures") or ()
            if timed or pictures:
                entries = sorted(
                    [*zip(state.get("keyframe_anchors"), state.get("keyframes"), strict=True), *timed],
                    key=lambda entry: anchor_order(entry[0]),
                )
                # The pictures follow the keyframes, so the vision presentation numbers them
                # after the keyframes, as the Mac does, and each is encoded at its own size.
                ratio = components.vae_spatial_compression_ratio
                entries += [(f"picture:{image.size[1] // ratio}x{image.size[0] // ratio}", image) for image in pictures]
                state.set("keyframe_anchors", tuple(anchor for anchor, _ in entries))
                state.set("keyframes", [image for _, image in entries])
            return components, state

    return TimedResize


RELEASED_PICTURE_EDGE = 2048
"""The short edge diffusers puts a `ref2va` picture on (before_encoder.py:222)."""


def set_picture_edge(pipe, edge: int) -> None:
    """The short edge of a `ref2va` picture for this run. The pipe is resident, so every run sets it."""
    pipe.update_components(reference_image_short_edge=edge)


def keyframed(job: dict) -> bool:
    return bool(job.get("first") or job.get("last") or job.get("keyframes"))


def reference_picture(image, edge: int):
    """A picture on its own canvas: `edge` on its short side, both sides on the 32-pixel grid,
    within 1:4 and 4:1. The Mac engine's rule (minimax-h3-mlx 63893b3f, reference.py), which is
    diffusers' `ref2va` rule at the reference edge a reference clip takes too."""
    from PIL import Image

    width, height = image.size
    if max(width, height) > 4 * min(width, height):
        raise ValueError(f"A picture must be within 1:4 and 4:1, got {width}x{height}.")
    scale = edge / min(width, height)
    size = (max(32, round(width * scale / 32) * 32), max(32, round(height * scale / 32) * 32))
    return image if image.size == size else image.resize(size, Image.Resampling.LANCZOS)


def anchor_order(anchor: str) -> float:
    if anchor == "first":
        return float("-inf")
    if anchor == "last":
        return float("inf")
    return float(anchor.split(":", 1)[1])


def timed_layout(build):
    """diffusers' layout, with each "frame:<i>" block moved from the first frame's rotary time to
    pixel frame i's: the text length plus i times 5/3, the clock every generated latent frame sits
    on. This is the rule of Phosphene's packing.py (2923645a, lines 431-445) and of the Mac engine
    (minimax-h3-mlx 63893b3f, packing.py). The ends keep diffusers' own anchors, so a first and
    last frame clip packs bit for bit as before."""
    from diffusers.modular_pipelines.minimax_h3.before_denoise import _ROPE_FRAME_RESCALE

    def build_packed_sequence(
        text_token_tags,
        num_latent_frames,
        latent_height,
        latent_width,
        num_audio_latents,
        patch_size,
        audio_channels,
        audio_tag,
        video_tag,
        keyframe_anchors=(),
    ):
        if any(anchor.startswith("picture:") for anchor in keyframe_anchors):
            return picture_layout(
                text_token_tags,
                num_latent_frames,
                latent_height,
                latent_width,
                num_audio_latents,
                patch_size,
                audio_channels,
                audio_tag,
                video_tag,
                keyframe_anchors,
            )
        plain = tuple("first" if anchor.startswith("frame:") else anchor for anchor in keyframe_anchors)
        packed = build(
            text_token_tags,
            num_latent_frames,
            latent_height,
            latent_width,
            num_audio_latents,
            patch_size,
            audio_channels,
            audio_tag,
            video_tag,
            plain,
        )
        rows = (latent_height // patch_size[1]) * (latent_width // patch_size[2])
        start = text_token_tags.shape[0]
        for index, anchor in enumerate(keyframe_anchors):
            if anchor.startswith("frame:"):
                frame = int(anchor.split(":", 1)[1])
                packed[0][start + index * rows : start + (index + 1) * rows, 0] = start + frame * _ROPE_FRAME_RESCALE
        return packed

    return build_packed_sequence


def picture_layout(
    text_token_tags,
    num_latent_frames,
    latent_height,
    latent_width,
    num_audio_latents,
    patch_size,
    audio_channels,
    audio_tag,
    video_tag,
    keyframe_anchors,
):
    """The `fl2va` layout with pictures beside the keyframes, as tensors."""
    import numpy as np
    import torch

    position_ids, token_tags, video_indices, audio_indices, condition_rows = picture_positions(
        text_token_tags.numpy(),
        num_latent_frames,
        latent_height,
        latent_width,
        num_audio_latents,
        patch_size,
        audio_channels,
        audio_tag,
        video_tag,
        keyframe_anchors,
    )
    text_indices = np.arange(len(text_token_tags))
    tensors = [
        torch.from_numpy(array) for array in (position_ids, token_tags, video_indices, audio_indices, text_indices)
    ]
    return (*tensors, condition_rows, 0)


ROPE_SPATIAL_SCALE = 32.0
ROPE_FRAME_RESCALE = 5.0 / 3.0
ROPE_FRAMES_PER_LATENT = (1, 4, 4, 4, 4)


def picture_positions(
    text_tags,
    num_latent_frames,
    latent_height,
    latent_width,
    num_audio_latents,
    patch_size,
    audio_channels,
    audio_tag,
    video_tag,
    anchors,
):
    """The rows of a keyframe run with pictures, by the rule of the Mac engine (minimax-h3-mlx
    63893b3f, packing.py `build_packed_sequence` with `reference_grids`) and of Phosphene's
    packing.py (2923645a). Each picture takes one integer rotary slot after the text, on its own
    spatial grid, and the keyframes, the sound and the clip start after the pictures.

    One difference from the Mac: the rows are [text | keyframes | pictures | sound | clip], where
    the Mac packs the pictures before the keyframes. diffusers encodes and presents its keyframe
    list in one order, and the Mac presents the keyframes first too. Attention is full over every
    row with no mask, so the row order changes only the order the conditioning noise is drawn in,
    and the Mac's MLX generator draws other noise anyway."""
    import numpy as np

    _, patch_height, patch_width = patch_size
    text = len(text_tags)
    grids = [picture_grid(anchor) for anchor in anchors]
    pictures = sum(grid is not None for grid in grids)
    frame_rows = (latent_height // patch_height) * (latent_width // patch_width)
    blocks = [frame_rows if grid is None else (grid[0] // patch_height) * (grid[1] // patch_width) for grid in grids]
    condition_rows = sum(blocks)
    audio_start = text + condition_rows
    video_start = audio_start + num_audio_latents * audio_channels
    length = video_start + num_latent_frames * frame_rows
    media_origin = float(text + pictures)
    target_origin = media_origin

    positions = np.zeros((length, 3), dtype=np.float64)
    positions[:text, 0] = np.arange(text, dtype=np.float64)
    frame_grid, width_grid = spatial_grid(latent_height, latent_width, patch_height, patch_width)
    cursor, slot = text, 0
    for anchor, grid, count in zip(anchors, grids, blocks, strict=True):
        rows = slice(cursor, cursor + count)
        cursor = rows.stop
        if grid is None:
            positions[rows, 0] = target_origin + anchor_time(anchor, num_latent_frames)
            positions[rows, 1:] = frame_grid
            continue
        positions[rows, 0] = float(text + slot)
        positions[rows, 1:] = spatial_grid(grid[0], grid[1], patch_height, patch_width)[0]
        slot += 1
    audio_rows = slice(audio_start, video_start)
    positions[audio_rows, 0] = np.tile(target_origin + np.arange(num_audio_latents, dtype=np.float64), audio_channels)
    positions[audio_rows, 2] = np.repeat(
        [width_grid[0], width_grid[-1]], [num_audio_latents, num_audio_latents * (audio_channels - 1)]
    )
    positions[video_start:, 0] = np.repeat(latent_times(num_latent_frames, target_origin), frame_rows)
    positions[video_start:, 1:] = np.tile(frame_grid, (num_latent_frames, 1))

    video_indices = np.concatenate([np.arange(text, audio_start), np.arange(video_start, length)])
    audio_indices = np.arange(audio_start, video_start)
    tags = np.empty(length, dtype=np.int64)
    tags[:text] = text_tags
    tags[audio_indices] = audio_tag
    tags[video_indices] = video_tag
    return positions, tags, video_indices, audio_indices, condition_rows


def picture_grid(anchor: str) -> tuple[int, int] | None:
    """The latent (height, width) a "picture:<h>x<w>" anchor names, or None for a keyframe."""
    if not anchor.startswith("picture:"):
        return None
    height, width = anchor.split(":", 1)[1].split("x")
    return int(height), int(width)


def spatial_grid(height: int, width: int, patch_height: int, patch_width: int):
    """The (h, w) rotary cells of one latent frame, each axis centred and scaled by 32 over the
    frame's own area, and the width axis. numpy's linspace, as diffusers and the Mac build it."""
    import numpy as np

    area = np.sqrt(height * width)

    def axis(size: int, patch: int):
        ratio = size / area
        left = (1.0 - ratio) / 2.0
        return np.linspace(left, left + ratio, size // patch, endpoint=False) * ROPE_SPATIAL_SCALE

    rows, columns = np.meshgrid(axis(height, patch_height), axis(width, patch_width), indexing="ij")
    return np.stack([rows.reshape(-1), columns.reshape(-1)], axis=-1), axis(width, patch_width)


def latent_spans(num_latent_frames: int):
    import numpy as np

    spans = np.ones(num_latent_frames, dtype=np.float64) * ROPE_FRAME_RESCALE
    for offset in range(len(ROPE_FRAMES_PER_LATENT)):
        spans[offset :: len(ROPE_FRAMES_PER_LATENT)] *= ROPE_FRAMES_PER_LATENT[offset]
    return spans


def latent_times(num_latent_frames: int, origin: float):
    """The rotary time of each generated latent frame: the spans summed in order from `origin`."""
    import numpy as np

    return origin + np.concatenate([np.zeros(1), np.cumsum(latent_spans(num_latent_frames)[:-1])])


def anchor_time(anchor: str, num_latent_frames: int) -> float:
    """A keyframe's rotary time after the media origin. The last frame's span is summed pairwise,
    as diffusers and the released code sum it."""
    if anchor == "first":
        return 0.0
    if anchor == "last":
        return float(latent_spans(num_latent_frames).sum()) - ROPE_FRAME_RESCALE
    return int(anchor.split(":", 1)[1]) * ROPE_FRAME_RESCALE


ALIGNMENT_PREFIXES = ("for the target video", "how the reference pictures")


def aligned_prompt(prompt: str, anchors: list[str], frames: int, ends_too: bool = False) -> str:
    """The prompt opened by MiniMax's sentence that says when each keyframe falls, when a keyframe
    sits inside the clip. MiniMax's prompt guide writes the sentence for a first and last frame
    (MiniMax-H3 199b7d0e, skills/h3-prompt-writing/references/base-en.txt:23-31), and the Mac
    engine extends it to a keyframe on any frame (minimax-h3-mlx 63893b3f, generate_staged.py,
    `alignment_line`); this is the Mac's sentence. A clip on its ends alone keeps its prompt, so
    it runs as it did before, unless `ends_too`: pictures beside keyframes are new here, so they
    take the Mac's rule whole, the sentence for any keyframe but a lone first frame. The guide's
    dash is the model's own text and stays as it is."""
    opened_by_ends = ends_too and any(anchor != "first" for anchor in anchors)
    if all(anchor in ("first", "last") for anchor in anchors) and not opened_by_ends:
        return prompt
    if prompt.lstrip().lower().startswith(ALIGNMENT_PREFIXES):
        return prompt
    shots = [int(number) for number in re.findall(r"\[Shot (\d+)\]", prompt)]
    final_shot = max(shots) if shots else 1
    if anchors == ["last"]:
        line = (
            f"How the reference pictures align with the target video — <Picture 1> (from [Shot {final_shot}]) "
            f"aligns with the {anchor_seconds('last', frames):.2f}-second mark of the target video."
        )
        return f"{line}\n\n{prompt.lstrip()}"
    parts = [
        f"Picture {index} (from Shot {1 if anchor == 'first' else final_shot}) aligns with the "
        f"{anchor_seconds(anchor, frames):.2f}-second mark of the target video"
        for index, anchor in enumerate(anchors, 1)
    ]
    line = "How the reference pictures align with the target video — " + "; ".join(parts) + "."
    return f"{line}\n\n{prompt.lstrip()}"


def anchor_seconds(anchor: str, frames: int) -> float:
    if anchor == "first":
        return 0.0
    if anchor == "last":
        return frames / 24
    return int(anchor.split(":", 1)[1]) / 24


def land_flash_transformer(pipe, name: str, path: str) -> None:
    import torch
    from hyperflow_h3_flash.transformer import (
        HyperFlowH3FlashTransformer3DModel,
        LowRankLinear,
        set_lowrank_rank_multiple,
    )

    model = HyperFlowH3FlashTransformer3DModel.from_pretrained(
        path, subfolder=FLASH_FOLDERS[name], torch_dtype=torch.bfloat16
    )
    # Flash's own loader pads each rank to a multiple of 8, which it measured as the fastest.
    set_lowrank_rank_multiple(model, 8)
    pairs = tuple(f"{part}." for part, layer in model.named_modules() if isinstance(layer, LowRankLinear))
    pipe.update_components(**{name: model})
    land_in_nvfp4(model, kept=(*pairs, *FLASH_KEPT))


def allow_short_clips(pipe) -> None:
    """Lower the pipeline's duration floor to `MIN_SECONDS`, for this pipeline only."""

    class ShortClips(type(pipe)):
        min_duration = MIN_SECONDS

    pipe.__class__ = ShortClips


def load(model: str, revision: str, flash: bool = False):
    import torch

    started = time.time()
    read_amax_once()
    if flash:
        pipe = build_pipeline(snapshot(model, revision, SHARED, SHARED_FOLDERS), flash=True)
        weights = snapshot(FLASH_MODEL, FLASH_REVISION, FLASH_WEIGHTS, tuple(FLASH_FOLDERS.values()))
    else:
        pipe = build_pipeline(snapshot(model, revision))
    allow_short_clips(pipe)
    small = [name for name in pipe.component_names if name not in QUANTIZED]
    pipe.load_components(names=small, dtype=torch.bfloat16, device_map="cpu")
    for name in ("vae", "audio_vae"):
        move_by_way_of_memory(component(pipe, name))
    split_decoder_bias(component(pipe, "vae"))
    # One large component at a time, quantized as it lands, so the bf16 copy on the host is
    # one component and never two.
    pipe.load_components(names=["text_encoder"], dtype=torch.bfloat16, device_map="cpu")
    drop_unread_encoder_parts(pipe)
    land_in_nvfp4(component(pipe, "text_encoder"), kept=("visual", "lm_head"))
    say(f"encoder on the device in {time.time() - started:.1f}s")
    for name in TRANSFORMERS:
        if flash:
            land_flash_transformer(pipe, name, weights)
        else:
            pipe.load_components(names=[name], dtype=torch.bfloat16, device_map="cpu")
            land_in_nvfp4(component(pipe, name))
        component(pipe, name).register_forward_pre_hook(count_step)
        say(f"{name} on the device in {time.time() - started:.1f}s")
    torch.cuda.synchronize()
    say(f"loaded {FLASH_MODEL if flash else model} in {time.time() - started:.1f}s")
    return pipe


def picture(encoded: str):
    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(encoded))) as found:
        return found.convert("RGB")


def fitted(image, width: int, height: int):
    """Cover-crop a keyframe to the canvas. The pipeline stretches the still that sets the
    canvas, so a 4:3 photo on a 16:9 clip came out a third wider."""
    from PIL import Image, ImageOps

    return ImageOps.fit(image, (width, height), Image.Resampling.LANCZOS)


def decode_track(encoded: str, rate: int, limit: int, start: int = 0):
    """The track as stereo float samples at the audio VAE's rate, decoded in memory, from sample
    `start` and only as far as `limit` samples after it: the pipeline cuts a reference to the
    clip's length anyway, and a drive covers the clip and no more.

    A track PyAV cannot read, or one with no sound from its start, refuses the job. Decoding runs
    on the CPU, before the audio VAE or the pipeline touches the GPU, so the loaded model is as
    it was. Any other failure, a missing library among them, stays an engine failure."""
    import av

    try:
        return _decoded(av, encoded, rate, limit, start)
    except (ValueError, av.FFmpegError) as error:
        raise Rejected(f"{type(error).__name__}: {error}") from None


def _decoded(av, encoded: str, rate: int, limit: int, start: int):
    import numpy as np

    pieces, kept = [], 0
    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=rate)
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                pieces.append(resampled.to_ndarray())
                kept += pieces[-1].shape[1]
            if kept >= start + limit:
                break
        else:
            pieces.extend(resampled.to_ndarray() for resampled in resampler.resample(None))
    track = np.concatenate(pieces, axis=1)[:, start : start + limit] if pieces else None
    if track is None or track.shape[1] == 0:
        if kept and start:
            raise ValueError(f"The soundtrack ends before its start, {start / rate:g} s in.")
        raise ValueError("The audio track holds no sound this child can decode.")
    return track.astype("float32")


def drive_track(pipe, job: dict, frames: int):
    """The soundtrack a clip follows, from its offset, silence-padded to the clip's length: the
    rows the pipeline holds and the sound the clip carries are the same samples."""
    import numpy as np

    rate = int(pipe.audio_sampling_rate)
    offset = float(job.get("audio_drive_offset", 0.0))
    if offset < 0:
        raise ValueError("The soundtrack offset must not be negative.")
    length = round(frames / 24 * rate)
    track = decode_track(job["audio_drive"], rate, length, round(offset * rate))
    return np.pad(track, ((0, 0), (0, length - track.shape[1])))


def media_references(pipe, listed: list[dict], frames: int) -> list:
    """The references in the order the model reads them: pictures, reference clips with or
    without their own soundtrack, and audio references. The prompt numbers each kind on its own,
    as <Picture n>, <Video n> and <Audio n>. Every clip and track is decoded here, in memory."""
    import torch
    from diffusers.modular_pipelines.minimax_h3 import (
        MiniMaxH3AudioReference,
        MiniMaxH3ImageReference,
        MiniMaxH3VideoReference,
    )

    rate = int(pipe.audio_sampling_rate)
    length = round(frames / 24 * rate)
    references = []
    for entry in listed:
        if entry["kind"] == "picture":
            references.append(MiniMaxH3ImageReference(image=picture(entry["png"])))
        elif entry["kind"] == "audio":
            track = decode_track(entry["data"], rate, length)
            references.append(MiniMaxH3AudioReference(audio=torch.from_numpy(track), sample_rate=rate))
        else:
            clip, fps = decode_clip(entry["data"], frames)
            sound = None
            if entry.get("sound"):
                sound = torch.from_numpy(decode_track(entry["data"], rate, length))
            references.append(
                MiniMaxH3VideoReference(
                    frames=clip, fps=fps, audio=sound, sample_rate=rate if sound is not None else None
                )
            )
    return references


def decode_clip(encoded: str, frames: int):
    """A reference clip's frames as (count, height, width, 3) uint8 and the rate it carries,
    decoded in memory, upright, and only as far as the clip being made lasts: the pipeline
    resamples a reference to 24 fps and cuts it to the clip's length anyway. The rotation is
    diffusers' own rule from `_decode_video_file`."""
    import av
    import numpy as np

    pictures, rotation = [], 0.0
    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.video:
            raise ValueError("A reference clip holds no video this child can decode.")
        stream = container.streams.video[0]
        fps = float(stream.average_rate or stream.guessed_rate or 0)
        if fps <= 0:
            raise ValueError("A reference clip names no frame rate.")
        wanted = int(np.ceil(frames / 24 * fps)) + 1
        for frame in container.decode(stream):
            rotation = frame.rotation
            pictures.append(frame.to_ndarray(format="rgb24"))
            if len(pictures) >= wanted:
                break
    if not pictures:
        raise ValueError("A reference clip holds no frame this child can decode.")
    clip = np.stack(pictures)
    turns = round(rotation / 90.0) % 4
    if turns:
        clip = np.ascontiguousarray(np.rot90(clip, k=-turns, axes=(1, 2)))
    return clip, fps


def probe_clips(job: dict) -> dict:
    """Each clip's frame count on the model's clock, for the studio's length check before a run.
    It reads no weights, so a child started with --probe answers it as well as a loaded one."""
    rate = float(job.get("rate", 24))
    return {"clips": [probe_clip(entry, rate) for entry in job["clips"]]}


def probe_clip(entry: dict, rate: float) -> dict:
    """One clip's frames after diffusers' resample onto `rate` (before_encoder.py, the slot of
    frame i is floor(i * rate / fps + 0.5)), counted before any cut to the window."""
    import av

    try:
        count, fps = count_frames(entry["data"])
    except (av.FFmpegError, ValueError, OSError):
        return {"index": entry["index"], "error": "unreadable"}
    frames = count if fps == rate else math.floor(count * rate / fps + 0.5)
    return {"index": entry["index"], "frames": frames, "rate": rate}


def count_frames(encoded: str) -> tuple[int, float]:
    """The decoded frame count of a clip and the rate it carries, read in memory."""
    import av

    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.video:
            raise ValueError("no video")
        stream = container.streams.video[0]
        fps = float(stream.average_rate or stream.guessed_rate or 0)
        if fps <= 0:
            raise ValueError("no rate")
        count = sum(1 for _ in container.decode(stream))
    if not count:
        raise ValueError("no frame")
    return count, fps


REFERENCE_AREA = 1344 / 768
"""diffusers' canvas rule caps the area at 768 x 1344 for a 768 short edge; a smaller edge keeps
that shape of cap."""


def set_reference_edge(pipe, edge: int) -> None:
    """The short edge a reference clip is put on. diffusers puts a clip on its own canvas by the
    rule the clip being made follows when it names no size, 768 by default, whatever size the
    clip being made has. The child always names the size, so this rule reaches reference clips
    and nothing else."""
    pipe.update_components(canvas_short_edge=edge, canvas_max_pixels=int(edge * edge * REFERENCE_AREA))


STEP = {"count": 0, "total": 0}
"""The run in progress. The modular blocks take no step callback, and a guidance-distilled
step is one transformer call, so a hook on each transformer counts the steps. The job names
how many calls its steps make, because base diffusers and Flash count steps differently."""


def count_step(*_) -> None:
    STEP["count"] += 1
    say(f"step {STEP['count']}/{STEP['total']}")


def encode(frames, audio, rate: int | None) -> bytes:
    import tempfile

    from diffusers.utils.export_utils import encode_video

    with tempfile.TemporaryDirectory(prefix="h3-cuda-", dir=os.environ.get("SPEECH_GEN_SCRATCH")) as scratch:
        target = Path(scratch) / "clip.mp4"
        encode_video(frames, fps=24, output_path=str(target), audio=audio, audio_sample_rate=rate)
        return target.read_bytes()


def run(pipe, job: dict, flash: bool = False) -> dict:
    import torch

    steps = int(job["steps"])
    frames = int(job["frames"])
    STEP.update(count=0, total=int(job["forwards"]))
    say("step 0/0")
    arguments = {
        "prompt": job["prompt"],
        "height": int(job["height"]),
        "width": int(job["width"]),
        "num_frames": frames,
        "num_inference_steps": steps,
        "generator": torch.Generator().manual_seed(int(job["seed"])),
        "output": ["videos", "audio", "sampling_rate"],
    }
    width, height = arguments["width"], arguments["height"]
    drive = drive_track(pipe, job, frames) if job.get("audio_drive") else None
    if drive is not None:
        arguments["drive_audio"] = drive
    if job.get("references"):
        arguments["references"] = media_references(pipe, job["references"], frames)
        set_reference_edge(pipe, int(job["reference_edge"]))
        set_picture_edge(pipe, RELEASED_PICTURE_EDGE)
    elif job.get("pictures") and not keyframed(job):
        from diffusers.modular_pipelines.minimax_h3 import MiniMaxH3AudioReference, MiniMaxH3ImageReference

        # The prompt names these as <Picture 1> on, and the track as <Audio 1>, in this order.
        set_picture_edge(pipe, int(job.get("reference_edge", RELEASED_PICTURE_EDGE)))
        references = [MiniMaxH3ImageReference(image=picture(encoded)) for encoded in job["pictures"]]
        if job.get("audio"):
            rate = int(pipe.audio_sampling_rate)
            track = decode_track(job["audio"], rate, round(frames / 24 * rate))
            references.append(MiniMaxH3AudioReference(audio=torch.from_numpy(track), sample_rate=rate))
        arguments["references"] = references
        # Keyframes beside the references ride the `ref2va` layout, each fitted to the canvas.
        timed = [
            (fitted(picture(entry["png"]), width, height), int(entry["frame"]))
            for entry in job.get("reference_keyframes", ())
        ]
        if timed:
            arguments["reference_keyframes"] = timed
    else:
        # The still that sets the canvas is the first, or the last when it is alone. The
        # pipeline crops the other one of a pair itself, by the released arithmetic.
        if job.get("first"):
            arguments["image"] = fitted(picture(job["first"]), width, height)
        if job.get("last"):
            last = picture(job["last"])
            arguments["last_image"] = last if job.get("first") else fitted(last, width, height)
        # A keyframe inside the clip is fitted here, as the still that sets the canvas is.
        timed = [
            (fitted(picture(entry["png"]), width, height), int(entry["frame"])) for entry in job.get("keyframes", ())
        ]
        if timed:
            arguments["timed_keyframes"] = timed
        # Pictures beside keyframes run on the keyframe workflow, each on its own canvas.
        pictures = [
            reference_picture(picture(encoded), int(job["reference_edge"])) for encoded in job.get("pictures", ())
        ]
        if pictures:
            arguments["keyframe_pictures"] = pictures
        if timed or pictures:
            anchors = ["first"] * bool(job.get("first")) + [
                f"frame:{frame}" for _, frame in sorted(timed, key=lambda e: e[1])
            ]
            anchors += ["last"] * bool(job.get("last"))
            arguments["prompt"] = aligned_prompt(job["prompt"], anchors, frames, ends_too=bool(pictures))
    result = pipe(**arguments)
    video = result["videos"][0]
    rate = int(result["sampling_rate"])
    sound = result["audio"][0] if job.get("include_audio", True) else None
    if drive is not None and sound is not None:
        # The clip carries the soundtrack it followed, not the audio VAE's copy of it.
        sound = torch.from_numpy(drive)
    elif (
        flash
        and sound is not None
        and not (job.get("pictures") or job.get("first") or job.get("last") or job.get("audio"))
    ):
        sound = sound * TEXT_GAIN
    payload = encode(video, sound, rate if sound is not None else None)
    width, height = video[0].size
    return {
        "mp4": base64.b64encode(payload).decode("ascii"),
        "width": width,
        "height": height,
        "frames": len(video),
        "steps": STEP["count"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--revision", default=DEFAULT_REVISION)
    parser.add_argument("--flash", action="store_true")
    parser.add_argument("--probe", action="store_true", help="Answer clip probes only, with no weights loaded.")
    arguments = parser.parse_args()
    prepare_environment()
    if arguments.probe:
        say("ready")
        return serve(refuse_run)
    import torch

    if not torch.cuda.is_available():
        say("CUDA is not available in this environment")
        return 2
    pipe = load(arguments.model, arguments.revision, arguments.flash)
    say("ready")
    # A run's peak stays in PyTorch's cache otherwise, and the next run has less room.
    return serve(lambda job: run(pipe, job, arguments.flash), after=torch.cuda.empty_cache)


def refuse_run(job: dict) -> dict:
    raise RuntimeError("This child was started with --probe and runs no clip.")


def serve(handle, after=lambda: None) -> int:
    """Answer one JSON request per line: a probe, or whatever `handle` does with it."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = {}
        try:
            job = json.loads(line)
            reply = probe_clips(job) if job.get("type") == "probe" else handle(job)
            answer({**reply, "request_id": job.get("request_id", "")})
        except Rejected as error:
            answer({"error": str(error), "kind": "rejected", "request_id": job.get("request_id", "")})
        except Exception as error:  # the parent turns this into a failed job
            answer({"error": f"{type(error).__name__}: {error}", "request_id": job.get("request_id", "")})
        finally:
            after()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
