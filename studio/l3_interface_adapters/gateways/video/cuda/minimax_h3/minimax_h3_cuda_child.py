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
import contextlib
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
picture clips were level. This is the amplitude ratio that matches the base for text. A run with
a source or listed media gets none: on Spark on 2026-12-11 a Flash edit without it read -22.1
LUFS against -41.5 on Base, and picture + clip -29.6 against -33.8, already the louder side."""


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


DRIVE_PAST_END = "drive_past_end"
DRIVE_SILENT = "drive_silent"
DRIVE_UNREADABLE = "drive_unreadable"
"""Why a drive track was refused. The child sends only the reason, and the gateway words it
from the job's own start, so the Mac and CUDA read the same."""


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
    hold, pin, release, decode = source_steps()
    insert_source_steps(blocks, hold, pin, release)
    insert_history_steps(blocks, *history_steps())
    blocks.sub_blocks["decode"].sub_blocks["video"] = decode()
    return blocks.init_pipeline(path)


DRIVE_WORKFLOWS = 3
"""`t2va`, `fl2va` and `ref2va`: each runs its own denoise sequence, and each takes the drive."""


def denoise_sequences(blocks) -> list:
    """Each workflow's denoise sequence: the steps from the timestep plan to the unpacking."""
    sequences = []

    def visit(container) -> None:
        steps = getattr(container, "sub_blocks", None) or {}
        if "set_timesteps" in steps and "after_denoise" in steps:
            sequences.append(steps)
            return
        for block in list(steps.values()):
            visit(block)

    visit(blocks)
    if len(sequences) != DRIVE_WORKFLOWS:
        raise RuntimeError(f"The pipeline has {len(sequences)} denoise sequences, where this child expects 3.")
    return sequences


def insert_drive_steps(blocks, hold, release) -> None:
    """Put `hold` before the timestep plan and `release` before the rows are unpacked, in each
    workflow's denoise sequence. The plan reads the count of held rows, and the unpacking drops
    that many leading audio rows, so the count goes back to the references' own after the loop."""
    for steps in denoise_sequences(blocks):
        steps.insert("hold_drive", hold(), list(steps).index("set_timesteps"))
        steps.insert("release_drive", release(), list(steps).index("after_denoise"))


def insert_source_steps(blocks, hold, pin, release) -> None:
    """Put `hold` before the timestep plan, `pin` right after it, and `release` before the rows
    are unpacked, in each workflow's denoise sequence."""
    for steps in denoise_sequences(blocks):
        steps.insert("hold_source", hold(), list(steps).index("set_timesteps"))
        steps.insert("pin_source", pin(), list(steps).index("set_timesteps") + 1)
        steps.insert("release_source", release(), list(steps).index("after_denoise"))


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
            latent_height, latent_width, patch_size = rest[2], rest[3], rest[5]
            # A Remake run lets these rows go part way through; it reads how many there are here.
            grid, _ = spatial_grid(latent_height, latent_width, patch_size[1], patch_size[2])
            PINS["rows"] = count * len(grid)
            if not count:
                return packed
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
            ]

        def __call__(self, components, state):
            components, state = super().__call__(components, state)
            # The anchors and keyframes are this step's outputs, which a block state does not read
            # back, so they are merged on the pipeline state.
            timed = [(f"frame:{frame}", image) for image, frame in state.get("timed_keyframes") or ()]
            if timed:
                entries = sorted(
                    [*zip(state.get("keyframe_anchors"), state.get("keyframes"), strict=True), *timed],
                    key=lambda entry: anchor_order(entry[0]),
                )
                state.set("keyframe_anchors", tuple(anchor for anchor, _ in entries))
                state.set("keyframes", [image for _, image in entries])
            return components, state

    return TimedResize


def set_picture_edge(pipe, edge: int) -> None:
    """The short edge of a `ref2va` picture for this run, in place of diffusers' 2048
    (before_encoder.py:222). The pipe is resident, so every run sets it."""
    pipe.update_components(reference_image_short_edge=edge)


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


ROPE_SPATIAL_SCALE = 32.0
ROPE_FRAME_RESCALE = 5.0 / 3.0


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


ALIGNMENT_PREFIXES = ("for the target video", "how the reference pictures")


def aligned_prompt(prompt: str, anchors: list[str], frames: int) -> str:
    """The prompt opened by MiniMax's sentence that says when each keyframe falls, when a keyframe
    sits inside the clip. MiniMax's prompt guide writes the sentence for a first and last frame
    (MiniMax-H3 199b7d0e, skills/h3-prompt-writing/references/base-en.txt:23-31), and the Mac
    engine extends it to a keyframe on any frame (minimax-h3-mlx 63893b3f, generate_staged.py,
    `alignment_line`); this is the Mac's sentence. A clip on its ends alone keeps its prompt, so
    it runs as it did before. The guide's dash is the model's own text and stays as it is."""
    if all(anchor in ("first", "last") for anchor in anchors):
        return prompt
    if prompt.lstrip().lower().startswith(ALIGNMENT_PREFIXES):
        return prompt
    shots = [int(number) for number in re.findall(r"\[Shot (\d+)\]", prompt)]
    final_shot = max(shots) if shots else 1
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


FROZEN_TIMESTEP = 1.0
"""The time of a source picture's rows: clean, as the MLX engine holds them (FROZEN_VIDEO_TIMESTEP
at minimax-h3-mlx 63893b3). The keyframe level, 0.999, is the plan's own for conditioning rows."""


def source_steps():
    """The steps that keep a source clip's picture in the clip's own video rows, so only its sound
    is generated: video to audio.

    The hold writes the encoded picture over the drawn noise of the target video rows and counts
    them as conditioning, so the scheduler step leaves them as they are. The noise is still drawn
    first, so a seed keeps its sound noise. The plan gives conditioning rows the keyframe level,
    and the pin moves the picture's rows to t = 1, with r = 1 on Flash. It does not move
    `video_timestep` itself: the plan gives that to the text rows as well, and the MLX engine
    leaves them on the schedule. The release puts the count back before the rows are unpacked.
    Without a source the four steps change nothing.
    """
    import torch
    from diffusers.modular_pipelines import InputParam, ModularPipelineBlocks, OutputParam
    from diffusers.modular_pipelines.minimax_h3.decoders import MiniMaxH3VideoDecodeStep

    class HoldSourceVideo(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [
                InputParam("source_video_rows", description="The source picture as packed video rows."),
                InputParam("latents", required=True),
                InputParam("num_condition_video_rows", default=0),
            ]

        @property
        def intermediate_outputs(self):
            return [
                OutputParam("latents"),
                OutputParam("num_condition_video_rows"),
                OutputParam("num_keyframe_video_rows"),
            ]

        @torch.no_grad()
        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            block_state.num_keyframe_video_rows = block_state.num_condition_video_rows
            rows = block_state.source_video_rows
            if rows is not None:
                kept = block_state.num_condition_video_rows
                if rows.shape[0] != block_state.latents.shape[0] - kept:
                    raise ValueError(
                        f"The source encodes to {rows.shape[0]} rows, where the clip has "
                        f"{block_state.latents.shape[0] - kept}."
                    )
                block_state.latents[kept:] = rows.to(block_state.latents)
                block_state.num_condition_video_rows = block_state.latents.shape[0]
            self.set_block_state(state, block_state)
            return components, state

    class PinSourceVideo(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [
                InputParam("source_video_rows"),
                InputParam("row_timestep_plan", required=True),
                InputParam("video_indices", required=True),
                InputParam("num_keyframe_video_rows", default=0),
            ]

        @property
        def intermediate_outputs(self):
            return [OutputParam("row_timestep_plan")]

        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            if block_state.source_video_rows is not None:
                target = block_state.video_indices[block_state.num_keyframe_video_rows :].cpu().numpy()
                block_state.row_timestep_plan = [pinned_plan(entry, target) for entry in block_state.row_timestep_plan]
            self.set_block_state(state, block_state)
            return components, state

    class ReleaseSourceVideo(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [InputParam("num_keyframe_video_rows", default=0)]

        @property
        def intermediate_outputs(self):
            return [OutputParam("num_condition_video_rows")]

        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            block_state.num_condition_video_rows = block_state.num_keyframe_video_rows
            self.set_block_state(state, block_state)
            return components, state

    class SkipSourceDecode(MiniMaxH3VideoDecodeStep):
        """The video decode, skipped when the picture is the source's: the delivery copies the
        source's own frames, so a decode would only cost time and memory."""

        @property
        def inputs(self):
            return [*super().inputs, InputParam("source_video_rows")]

        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            if block_state.source_video_rows is None:
                return super().__call__(components, state)
            block_state.videos = None
            self.set_block_state(state, block_state)
            return components, state

    return HoldSourceVideo, PinSourceVideo, ReleaseSourceVideo, SkipSourceDecode


def pinned_plan(entry, target):
    """One step of the row timestep plan with the `target` rows at t = 1.

    A base step is `(timesteps, indices)`; a Flash step is `(timesteps, endpoints, indices)`. Each
    row's values are read back, the target rows are set to 1 in every column, and the rows are
    made unique again as tuples, sorted, the way both planners reduce them."""
    import numpy as np
    import torch

    *columns, indices = entry
    found = indices.cpu().numpy()
    rows = np.stack([column.cpu().numpy()[found] for column in columns], axis=1)
    rows[target] = FROZEN_TIMESTEP
    unique, inverse = np.unique(rows, axis=0, return_inverse=True)
    device = indices.device
    pinned = [torch.from_numpy(np.ascontiguousarray(unique[:, index])).to(device) for index in range(len(columns))]
    return (*pinned, torch.from_numpy(inverse.reshape(-1)).to(device))


HISTORY_FRAMES = 17
"""An extend carries the 17 source frames before the source's last one: one whole clip of the
video VAE, as the MLX engine carries them (`CONTEXT_FRAME_STEP` at minimax-h3-mlx 63893b3). A
source of 17 frames or fewer carries none."""
ROPE_FRAME = 5.0 / 3.0
ROPE_FRAMES_PER_LATENT = (1, 4, 4, 4, 4)
ROPE_SPATIAL = 32
AUDIO_LATENTS_PER_SECOND = 40


def rope_span(latents: int) -> float:
    """The rotary time `latents` video latents span, summed pairwise as the release sums it."""
    import numpy as np

    spans = np.ones(latents, dtype=np.float64) * ROPE_FRAME
    for offset, frames in enumerate(ROPE_FRAMES_PER_LATENT):
        spans[offset :: len(ROPE_FRAMES_PER_LATENT)] *= frames
    return float(spans.sum())


def rope_times(latents: int, origin: float):
    """The rotary time of each of `latents` video latents, the first at `origin`."""
    import numpy as np

    spans = np.array(
        [ROPE_FRAME * ROPE_FRAMES_PER_LATENT[index % len(ROPE_FRAMES_PER_LATENT)] for index in range(latents)],
        dtype=np.float64,
    )
    return origin + np.concatenate([np.zeros(1, dtype=np.float64), np.cumsum(spans[:-1])])


def rope_axis(size: int, patch: int, area: float):
    import numpy as np

    ratio = size / area
    left = (1.0 - ratio) / 2.0
    return np.linspace(left, left + ratio, size // patch, endpoint=False) * ROPE_SPATIAL


def anchor_time(anchor: str, latents: int, origin: float) -> float:
    """Where a keyframe sits on the clock: "first", "last", or "frame:i", pixel frame i."""
    if anchor == "first":
        return origin
    if anchor == "last":
        return origin + rope_span(latents) - ROPE_FRAME
    return origin + int(anchor.split(":")[1]) * ROPE_FRAME


def carried_layout(text: int, layout: dict, anchors: tuple, carried: dict) -> dict:
    """The packed layout of a window that carries a source's tail, `[text | carried picture |
    keyframes | carried sound | sound | picture]`, as the MLX engine builds it
    (`build_packed_sequence` at minimax-h3-mlx 63893b3). diffusers' own layout has no carried rows.

    `layout` holds the window's `frames`, `height` and `width` in latents, its `audio` latents,
    its `patch` and its audio `channels`. `carried` holds the carried picture's `frames` in
    latents, the carried sound's `audio` latents, and its `offset`: the carried sound starts with
    the carried picture, that many latents later when its span is not a whole number of latents.
    The carried rows sit on the clock just before the window, so every time in the window moves
    later by their span. Positions are float64."""
    import numpy as np

    _, patch_h, patch_w = layout["patch"]
    channels = layout["channels"]
    per_frame = (layout["height"] // patch_h) * (layout["width"] // patch_w)
    history = carried["frames"] * per_frame
    condition_video = history + len(anchors) * per_frame
    condition_audio = carried["audio"] * channels
    audio_condition_start = text + condition_video
    audio_start = audio_condition_start + condition_audio
    video_start = audio_start + layout["audio"] * channels
    length = video_start + layout["frames"] * per_frame
    origin = float(text)
    target = origin + (rope_span(carried["frames"]) if carried["frames"] else 0.0)

    area = np.sqrt(layout["height"] * layout["width"])
    across = rope_axis(layout["width"], patch_w, area)
    down, over = np.meshgrid(rope_axis(layout["height"], patch_h, area), across, indexing="ij")
    grid = np.stack([down.reshape(-1), over.reshape(-1)], axis=-1)
    positions = np.zeros((length, 3), dtype=np.float64)
    positions[:text, 0] = np.arange(text, dtype=np.float64)
    if history:
        positions[text : text + history, 0] = np.repeat(rope_times(carried["frames"], origin), per_frame)
        positions[text : text + history, 1:] = np.tile(grid, (carried["frames"], 1))
    for index, anchor in enumerate(anchors):
        start = text + history + index * per_frame
        positions[start : start + per_frame, 0] = anchor_time(anchor, layout["frames"], target)
        positions[start : start + per_frame, 1:] = grid
    for start, count, at in (
        (audio_condition_start, carried["audio"], origin + carried["offset"]),
        (audio_start, layout["audio"], target),
    ):
        stop = start + count * channels
        positions[start:stop, 0] = np.tile(at + np.arange(count, dtype=np.float64), channels)
        positions[start:stop, 2] = np.concatenate(
            [np.full(count, across[0]), np.full(count * (channels - 1), across[-1])]
        )
    positions[video_start:, 0] = np.repeat(rope_times(layout["frames"], target), per_frame)
    positions[video_start:, 1:] = np.tile(grid, (layout["frames"], 1))
    return {
        "positions": positions,
        "video": np.concatenate([np.arange(text, audio_condition_start), np.arange(video_start, length)]),
        "audio": np.arange(audio_condition_start, video_start),
        "condition_video": condition_video,
        "condition_audio": condition_audio,
    }


def history_steps():
    """The three steps that carry a source's tail into an extend's window, in the `fl2va`
    workflow: the layout with the carried rows placed, the carried picture put first among the
    conditioning latents, and the carried sound put before the window's own audio rows.

    The carried picture is noised to the keyframe level and held there, as a keyframe is. The
    carried sound counts as conditioning audio, which the plan holds clean at t = 1 and the
    scheduler step never writes, as the MLX engine holds it. The layout is the one `fl2va` layout:
    without carried rows or a moved last keyframe it is `timed_layout` over diffusers' own, so a
    keyframe on any frame packs as before, and the other two steps change nothing. With carried
    rows it places every anchor itself, a keyframe inside the clip on the same clock."""
    import torch
    from diffusers.modular_pipelines import InputParam, ModularPipelineBlocks, OutputParam
    from diffusers.modular_pipelines.minimax_h3.before_denoise import MiniMaxH3PrepareLayoutStep

    timed = timed_layout(MiniMaxH3PrepareLayoutStep.build_packed_sequence)

    class CarriedLayout(MiniMaxH3PrepareLayoutStep):
        def __init__(self):
            super().__init__()
            self.carried = {"frames": 0, "audio": 0, "offset": 0.0, "last": None}

        @property
        def inputs(self):
            return [
                *super().inputs,
                InputParam("history_latents", description="The carried picture's conditioning latents."),
                InputParam("history_audio_rows", description="The carried sound as channel-major rows."),
                InputParam("history_audio_offset", default=0.0),
                InputParam("last_frame", description="The window frame a last keyframe anchors, if not its last."),
            ]

        @torch.no_grad()
        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            latents, rows = block_state.history_latents, block_state.history_audio_rows
            self.carried = {
                "frames": 0 if latents is None else int(latents.shape[2]),
                "audio": 0 if rows is None else int(rows.shape[0]) // components.audio_channels,
                "offset": float(block_state.history_audio_offset or 0.0),
                "last": block_state.last_frame,
            }
            return super().__call__(components, state)

        def build_packed_sequence(
            self,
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
            carried = self.carried
            arguments = (
                text_token_tags,
                num_latent_frames,
                latent_height,
                latent_width,
                num_audio_latents,
                patch_size,
                audio_channels,
                audio_tag,
                video_tag,
            )
            if not carried["frames"] and not carried["audio"] and carried["last"] is None:
                return timed(*arguments, keyframe_anchors)
            last = carried["last"]
            anchors = tuple(
                f"frame:{last}" if anchor == "last" and last is not None else anchor for anchor in keyframe_anchors
            )
            text = int(text_token_tags.shape[0])
            window = {
                "frames": num_latent_frames,
                "height": latent_height,
                "width": latent_width,
                "audio": num_audio_latents,
                "patch": patch_size,
                "channels": audio_channels,
            }
            layout = carried_layout(text, window, anchors, carried)
            video = torch.from_numpy(layout["video"])
            audio = torch.from_numpy(layout["audio"])
            tags = torch.empty(layout["positions"].shape[0], dtype=torch.long)
            tags[:text] = text_token_tags.to(torch.long)
            tags[audio] = audio_tag
            tags[video] = video_tag
            return (
                torch.from_numpy(layout["positions"]),
                tags,
                video,
                audio,
                torch.arange(text),
                layout["condition_video"],
                layout["condition_audio"],
            )

    class PrependHistory(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [InputParam("history_latents"), InputParam("condition_latents", required=True)]

        @property
        def intermediate_outputs(self):
            return [OutputParam("condition_latents")]

        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            if block_state.history_latents is not None:
                block_state.condition_latents = [block_state.history_latents, *block_state.condition_latents]
            self.set_block_state(state, block_state)
            return components, state

    class HoldHistoryAudio(ModularPipelineBlocks):
        model_name = "minimax-h3"

        @property
        def inputs(self):
            return [InputParam("history_audio_rows"), InputParam("audio_latents", required=True)]

        @property
        def intermediate_outputs(self):
            return [OutputParam("audio_latents")]

        def __call__(self, components, state):
            block_state = self.get_block_state(state)
            rows = block_state.history_audio_rows
            if rows is not None:
                block_state.audio_latents = torch.cat([rows.to(block_state.audio_latents), block_state.audio_latents])
            self.set_block_state(state, block_state)
            return components, state

    return CarriedLayout, PrependHistory, HoldHistoryAudio


def insert_history_steps(blocks, layout, prepend, hold) -> None:
    """Put the carried layout in place of the `fl2va` layout, `prepend` before its conditioning
    is noised, and `hold` after its noise is packed around the keyframes. It runs after
    `insert_keyframe_steps`, whose check counts diffusers' own layout class, and the carried
    layout takes over that step's timing for `fl2va`."""
    steps = blocks.sub_blocks["denoise"].sub_blocks["fl2va"].sub_blocks
    steps["prepare_layout"] = layout()
    steps.insert("prepend_history", prepend(), list(steps).index("prepare_condition_latents"))
    steps.insert("hold_history_audio", hold(), list(steps).index("prepare_latents_fl2va") + 1)


def history_latents(pipe, frames):
    """The carried frames as conditioning latents: one clip of the video VAE with all five of its
    latents, the posterior sampled under the keyframe seed and rounded through float16, as
    diffusers encodes a keyframe and the MLX engine encodes carried history
    (`encode_video_rows(sample=True)`). diffusers' own encode drops the last three latents of a
    clip, which a window needs and carried history does not."""
    import torch
    from diffusers.models.autoencoders.vae import DiagonalGaussianDistribution

    vae = component(pipe, "vae")
    device = next(vae.parameters()).device
    shape = (1, -1, 1, 1, 1)
    with torch.no_grad():
        pixels = torch.from_numpy(frames).to(device).permute(3, 0, 1, 2)[None].float().div(255.0)
        pixels = (pixels - torch.tensor(pipe.pixel_mean, device=device).view(shape)) / torch.tensor(
            pipe.pixel_std, device=device
        ).view(shape)
        posterior = DiagonalGaussianDistribution(vae._encode_clip(pixels))
        del pixels
        seed = torch.Generator().manual_seed(pipe.keyframe_encode_seed)
        latents = posterior.sample(generator=seed).to(torch.float16).float().cpu()
    mean = torch.tensor(vae.config.latents_mean).view(shape)
    spread = torch.tensor(vae.config.latents_std).view(shape)
    return (latents - mean) / spread


def frame_samples(frames: int, rate: int) -> int:
    """The sample at which 24 fps frame `frames` starts."""
    return round(frames / 24 * rate)


def fit(wave, length: int):
    """`wave` cut or silence-padded to `length` samples."""
    import numpy as np

    kept = wave[:, :length]
    return np.pad(kept, ((0, 0), (0, length - kept.shape[1])))


def source_sound(encoded: str, source: dict, rate: int):
    """A source's own sound at `rate`, on its picture's clock: the sound before the first picture
    frame is dropped and a later start keeps its silence. A source with no sound, or none from its
    first picture on, gives silence, as the MLX engine pads it; an unreadable one is refused as a
    drive is."""
    import numpy as np

    silence = np.zeros((2, 0), dtype=np.float32)
    if not source["has_sound"]:
        return silence
    try:
        return decode_track(
            encoded, rate, round((source["duration"] + 1) * rate), round(source["picture_start"] * rate)
        )
    except Rejected as error:
        if str(error) == DRIVE_UNREADABLE:
            raise
        return silence


def carried_sound(pipe, sound, frames: int) -> dict:
    """The sound of the carried frames and the window's first frame, as conditioning rows: whole
    1/40 s latents that end where the first frame ends, so the first one starts a fraction of a
    latent late (`--extend-from` at minimax-h3-mlx 63893b3)."""
    rate = int(pipe.audio_sampling_rate)
    audio_vae = component(pipe, "audio_vae")
    heard = fit(sound, frame_samples(frames, rate))[:, -frame_samples(HISTORY_FRAMES + 1, rate) :]
    units = heard.shape[1] / rate * AUDIO_LATENTS_PER_SECOND
    latents = math.floor(units + 1e-6)
    tail = heard[:, heard.shape[1] - latents * audio_vae.hop_length :]
    return {"history_audio_rows": drive_rows(audio_vae, tail, latents), "history_audio_offset": units - latents}


TICKS = 120000
"""The clock of an extended clip, in ticks per second: 24, 25, 30 and their 1000/1001 rates each
land on whole ticks, so a variable-rate source keeps every frame's time exactly."""


COLOURS = (1, 1, 6, 1)
"""What a clip's picture stream says of its colours, in H.264's own numbers: BT.709 primaries and
transfer, the BT.601 matrix that turned the RGB frames into YUV, and limited range. A browser reads
a clip that names none as BT.709, so its colours shift."""


def extend_pictures(data: bytes, new, width: int, height: int) -> tuple[bytes, int]:
    """The source's frames at their own times from its first frame, each cover-cropped onto the
    canvas, then the `new` frames at 24 fps from the end of the source's last frame, as one
    variable-rate H.264 stream with no B-frames. Each source frame goes to the encoder as it is
    decoded. The end is the last frame's time plus its own duration, or one frame at the stated
    rate when the file records none. Returns the picture-only MP4 and that end, in ticks."""
    from fractions import Fraction

    import av

    target, end = io.BytesIO(), 0
    with av.open(target, "w", format="mp4") as output:
        stream = output.add_stream("libx264", rate=24, options={"crf": "18", "bf": "0"})
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        colours = stream.codec_context
        colours.color_primaries, colours.color_trc, colours.colorspace, colours.color_range = COLOURS
        stream.codec_context.time_base = Fraction(1, TICKS)

        def write(image, ticks: int) -> None:
            frame = av.VideoFrame.from_image(image)
            frame.pts, frame.time_base = ticks, Fraction(1, TICKS)
            for packet in stream.encode(frame):
                output.mux(packet)

        with av.open(io.BytesIO(data)) as source:
            picture = source.streams.video[0]
            origin = None
            for frame in source.decode(picture):
                if frame.pts is None:
                    continue
                time_at = Fraction(frame.pts) * frame.time_base
                origin = time_at if origin is None else origin
                ticks = round((time_at - origin) * TICKS)
                write(fitted(frame.to_image(), width, height), ticks)
                length = frame.duration * frame.time_base if frame.duration else 1 / picture.average_rate
                end = max(end, ticks + round(length * TICKS))
        for index, image in enumerate(new):
            write(image, end + round(index * TICKS / 24))
        for packet in stream.encode(None):
            output.mux(packet)
    return target.getvalue(), end


def extend(pipe, job: dict) -> dict:
    """Extend, as the MLX engine extends (`--extend-from` at minimax-h3-mlx 63893b3): the source's
    last frame anchors the window's first frame, the 17 frames before it and their sound ride as
    carried rows before the window, and the window's frames after its first are the new frames.
    A last keyframe anchors the clip's last new frame.

    The clip is every source frame at its own time, then the new frames from the end of the
    source. Its sound is the source's own up to one frame before that end, then the generated
    sound from that frame on: the engine fades the source's sound into the window over the frame
    before the seam, so that frame's sound is the generated one."""
    import numpy as np
    import torch
    from PIL import Image

    data = base64.b64decode(job["source"])
    source = read_source(job["source"], job["canvas"], float(job["max_seconds"]))
    frames, added = source["frames"], int(job["extend_frames"])
    window = window_frames(added + 1)
    rate = int(pipe.audio_sampling_rate)
    sound = source_sound(job["source"], source, rate)
    arguments = {
        "prompt": job["prompt"],
        "height": source["height"],
        "width": source["width"],
        "num_frames": window,
        "num_inference_steps": int(job["steps"]),
        "generator": torch.Generator().manual_seed(int(job["seed"])),
        "image": Image.fromarray(frames[-1]),
        "output": ["videos", "audio", "sampling_rate"],
    }
    if job.get("last"):
        # The pipeline crops a follower to the first still's canvas itself, by the released arithmetic.
        arguments["last_image"] = picture(job["last"])
        if added != window - 1:
            arguments["last_frame"] = added
    if len(frames) > HISTORY_FRAMES:
        arguments["history_latents"] = history_latents(pipe, frames[-HISTORY_FRAMES - 1 : -1])
        arguments.update(carried_sound(pipe, sound, len(frames)))
    STEP.update(count=0, total=int(job["forwards"]))
    say("step 0/0")
    result = pipe(**arguments)
    made = int(result["sampling_rate"])
    overlap = round(made / 24)
    generated = result["audio"][0].float().cpu().numpy()
    pictures, end = extend_pictures(data, result["videos"][0][1 : added + 1], source["width"], source["height"])
    head = fit(sound, round(end / TICKS * made) - overlap)
    tail = fit(generated, overlap + frame_samples(added, made))
    delivered = mux_sound(pictures, np.concatenate([head, tail], axis=1), made, end / TICKS + added / 24)
    return {
        "mp4": base64.b64encode(delivered).decode("ascii"),
        "width": int(source["width"]),
        "height": int(source["height"]),
        "frames": int(source["picture_frames"]) + added,
        "steps": STEP["count"],
    }


COPYABLE_CODECS = frozenset({"h264", "hevc", "av1", "vp9", "mpeg4"})
"""The picture codecs an MP4 carries as they are. A video-to-audio clip keeps the source's own
packets, so a source in another codec is refused by name rather than re-encoded."""


def source_canvas(width: int, height: int, canvas: dict[str, int]) -> tuple[int, int]:
    """The canvas the model reads a source on: its own size on the grid, as the MLX backend reads
    it. A source past this host's largest side or area is fitted inside both with its ratio
    kept: the short side is scaled and floored onto the grid, and the long side follows the
    ratio from it, floored too. The copy is a fit, cropped by less than one grid step on the
    long side. The model reads only this copy; the delivered clip keeps the source's own
    picture. A source too small for the model is refused."""
    step, low, high, most = (int(canvas[name]) for name in ("step", "min", "max", "most_pixels"))
    sides = tuple(max(step, round(side / step) * step) for side in (width, height))
    if max(sides) > high or sides[0] * sides[1] > most:
        scale = min(high / max(width, height), math.sqrt(most / (width * height)))
        short, long = sorted((width, height))
        fitted_short = max(step, math.floor(short * scale / step) * step)
        fitted_long = max(step, math.floor(fitted_short * long / short / step) * step)
        sides = (fitted_long, fitted_short) if width >= height else (fitted_short, fitted_long)
    if min(sides) < low:
        raise Rejected(
            f"This run takes a source clip of at least {low} pixels a side on the model's canvas; "
            f"this one is {width} x {height}."
        )
    return sides


def read_source(encoded: str, canvas: dict[str, int], max_seconds: float) -> dict:
    """A source clip decoded in memory: its picture facts, and its frames at 24 fps on the canvas.

    The frame shown at each 24 fps instant is the one the source shows then, so a 30 fps source
    drops frames and a 20 fps source repeats them, and no frame is blended. Anything PyAV cannot
    read, and any clip past `max_seconds`, is refused before the GPU sees it."""
    import av

    try:
        return _read_source(av, base64.b64decode(encoded), canvas, max_seconds)
    except (ValueError, av.FFmpegError) as error:
        if isinstance(error, Rejected):
            raise
        raise Rejected(f"The source clip cannot be read: {type(error).__name__}: {error}") from None


def _read_source(av, data: bytes, canvas: dict[str, int], max_seconds: float) -> dict:
    import numpy as np

    with av.open(io.BytesIO(data)) as container:
        if not container.streams.video:
            raise Rejected("The source clip has no picture.")
        stream = container.streams.video[0]
        codec = stream.codec_context.name
        if codec not in COPYABLE_CODECS:
            raise Rejected(f"The source clip's picture is {codec}, which an MP4 cannot carry as it is.")
        size = (stream.codec_context.width, stream.codec_context.height)
        width, height = source_canvas(*size, canvas)
        rate = float(stream.average_rate or 0)
        times, lasting, frames = [], [], []
        for frame in container.decode(stream):
            if frame.time is None:
                continue
            times.append(float(frame.time))
            lasting.append(float(frame.duration * frame.time_base) if frame.duration else 0.0)
            frames.append(np.asarray(fitted(frame.to_image(), width, height)))
        origin = file_origin(container)
        has_sound = bool(container.streams.audio)
    if len(frames) < 2:
        raise Rejected("The source clip has fewer than two frames.")
    order = np.argsort(times, kind="stable")
    start = min(times)
    last = lasting[order[-1]] or (1 / rate if rate else 0.0) or (max(times) - start) / (len(times) - 1)
    times = np.asarray(times)[order] - start
    # The picture ends when its last frame ends: its own duration, or one frame at the stated rate.
    duration = float(times[-1] + last)
    if duration > max_seconds:
        raise Rejected(f"This run takes a source clip of at most {max_seconds:g} s; this one is {duration:.2f} s.")
    count = max(1, round(duration * 24))
    shown = np.searchsorted(times, np.arange(count) / 24 + 1e-6, side="right") - 1
    return {
        "frames": np.stack([frames[order[index]] for index in shown]),
        "width": width,
        "height": height,
        "duration": duration,
        "fps": rate or (len(times) - 1) / float(times[-1]),
        "picture_width": size[0],
        "picture_height": size[1],
        "picture_frames": len(times),
        # Where the picture starts on the file's clock, which a sound track is read on.
        "picture_start": start - (start if origin is None else origin),
        "has_sound": has_sound,
    }


def window_frames(count: int) -> int:
    """The shortest `17n + 5` clip, of at least `MIN_SECONDS`, that holds `count` frames."""
    least = max(count, int(MIN_SECONDS * 24))
    return 17 * max(4, -(-(least - 5) // 17)) + 5


def held_window(frames, length: int):
    """The source frames as a clip of `length` frames, the last one repeated to fill it."""
    import numpy as np

    if len(frames) > length:
        raise Rejected(f"The source clip runs {len(frames)} frames at 24 fps, past the {length} this run takes.")
    return np.concatenate([frames, np.repeat(frames[-1:], length - len(frames), axis=0)])


def source_rows(pipe, frames):
    """The source picture as the clip's video rows: the video VAE's posterior mean, normalized and
    packed, as the MLX engine holds a picture (`sample=False`). The keyframe encoder samples and
    rounds to float16, which suits an anchor that is noised anyway, not a picture kept as it is."""
    import torch
    from diffusers.modular_pipelines.minimax_h3.before_denoise import patchify_video_latents

    vae = component(pipe, "vae")
    device = next(vae.parameters()).device
    shape = (1, -1, 1, 1, 1)
    with torch.no_grad():
        pixels = torch.from_numpy(frames).to(device).permute(3, 0, 1, 2)[None].float().div(255.0)
        pixels = (pixels - torch.tensor(pipe.pixel_mean, device=device).view(shape)) / torch.tensor(
            pipe.pixel_std, device=device
        ).view(shape)
        latents = vae.encode(pixels, return_dict=False)[0].mode().float()
        del pixels
        mean = torch.tensor(vae.config.latents_mean, device=device).view(shape)
        spread = torch.tensor(vae.config.latents_std, device=device).view(shape)
        return patchify_video_latents((latents - mean) / spread, pipe.patch_size)


def mux_sound(data: bytes, sound, rate: int, duration: float) -> bytes:
    """The source's own picture packets, copied, and `sound` as the new AAC track: a conventional
    MP4 with its index first, written in memory. The packets keep their times from the picture's
    first frame, which becomes time 0, and the sound starts there and lasts as long as the
    picture. Every sample goes to the encoder; the muxer's edit list skips the encoder's priming,
    so nothing is cut by hand. A clip that starts late, such as a remux of a transport stream at
    1.4 s, would otherwise keep the priming in front of its picture.

    The muxer's `faststart` reopens the file by name, which a memory buffer has none of, so the
    clip is written twice: once to learn the size of its index, then with that much room kept
    before the media for the index to land in."""
    import numpy as np

    want = round(duration * rate)
    wave = np.zeros((2, want), dtype=np.float32)
    kept = np.asarray(sound, dtype=np.float32)[:, :want]
    wave[:, : kept.shape[1]] = np.clip(kept, -1.0, 1.0)
    first = _muxed(data, wave, rate, {})
    index = next(size for kind, size in mp4_boxes(first) if kind == b"moov")
    return _muxed(data, wave, rate, {"moov_size": str(index + 4096)})


def _muxed(data: bytes, wave, rate: int, options: dict) -> bytes:
    import av

    target = io.BytesIO()
    with av.open(io.BytesIO(data)) as source, av.open(target, "w", format="mp4", options=options) as output:
        picture = source.streams.video[0]
        copied = output.add_stream_from_template(picture)
        track = output.add_stream("aac", rate=rate, layout="stereo")
        frame = av.AudioFrame.from_ndarray(wave, format="fltp", layout="stereo")
        frame.sample_rate, frame.pts = rate, 0
        shift = picture.start_time or 0
        for packet in source.demux(picture):
            if packet.dts is None:
                continue
            packet.pts, packet.dts, packet.stream = packet.pts - shift, packet.dts - shift, copied
            output.mux(packet)
        for packet in (*track.encode(frame), *track.encode(None)):
            output.mux(packet)
    return target.getvalue()


def mp4_boxes(data: bytes) -> list[tuple[bytes, int]]:
    """The kind and size of each top-level box of an MP4, in file order."""
    boxes, at = [], 0
    while at + 8 <= len(data):
        size = int.from_bytes(data[at : at + 4], "big")
        if size == 1:
            size = int.from_bytes(data[at + 8 : at + 16], "big")
        boxes.append((data[at + 4 : at + 8], size or len(data) - at))
        at += boxes[-1][1]
    return boxes


def picture_packets(data: bytes) -> list[tuple[float, bytes]]:
    """Each picture packet of a clip, in the order it stores them: its time from the picture's
    start, to the microsecond, and its bytes."""
    import av

    with av.open(io.BytesIO(data)) as clip:
        picture = clip.streams.video[0]
        start = picture.start_time or 0
        return [
            (round(float((packet.pts - start) * packet.time_base), 6), bytes(packet))
            for packet in clip.demux(picture)
            if packet.dts is not None
        ]


def checked_mux(data: bytes, delivered: bytes) -> None:
    """The delivered clip carries the source's picture packets unchanged, each at its own time from
    the picture's start, and one sound track."""
    import av

    with av.open(io.BytesIO(delivered)) as clip:
        tracks = len(clip.streams.audio)
    if tracks != 1:
        raise RuntimeError(f"The clip carries {tracks} sound tracks, where it should carry its new one.")
    if picture_packets(delivered) != picture_packets(data):
        raise RuntimeError("The clip's picture packets differ from the source's.")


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
    land_encoder(pipe)
    say(f"encoder on the device in {time.time() - started:.1f}s")
    for name in TRANSFORMERS:
        if flash:
            land_flash_transformer(pipe, name, weights)
            component(pipe, name).register_forward_pre_hook(count_step)
        else:
            land_transformer(pipe, name)
        say(f"{name} on the device in {time.time() - started:.1f}s")
    torch.cuda.synchronize()
    say(f"loaded {FLASH_MODEL if flash else model} in {time.time() - started:.1f}s")
    return pipe


def land_encoder(pipe) -> None:
    """The encoder, cut after the layer H3 reads and quantized to NVFP4 as it lands. The vision
    tower and the dropped head stay in bf16."""
    import torch

    pipe.load_components(names=["text_encoder"], dtype=torch.bfloat16, device_map="cpu")
    drop_unread_encoder_parts(pipe)
    land_in_nvfp4(component(pipe, "text_encoder"), kept=("visual", "lm_head"))


def land_transformer(pipe, name: str, nvfp4: bool = True) -> None:
    """A base transformer on the device, quantized to NVFP4 as it lands or left in bf16, with
    the hook that counts its steps."""
    import torch

    pipe.load_components(names=[name], dtype=torch.bfloat16, device_map="cpu")
    model = component(pipe, name)
    if nvfp4:
        land_in_nvfp4(model)
    else:
        move_by_way_of_memory(model)
    model.register_forward_pre_hook(count_step)


def free(pipe, name: str) -> None:
    """Drop a component and hand its memory back."""
    import gc

    import torch

    pipe.register_components(**{name: None})
    gc.collect()
    torch.cuda.empty_cache()


RESIDENT: dict[str, str | None] = {"weights": "nvfp4"}
"""The base child's transformers: "nvfp4", both of them as `load` lands them, "bf16", FL2VA
alone, or None while a switch has not landed them all. Remake runs on bf16 FL2VA, which NVFP4 costs about 0.28 of motion correlation against
its source. bf16 FL2VA (62 GiB) beside the encoder, both NVFP4 transformers and a run does not
fit in the DGX Spark's memory, so a Remake job frees both and the encoder leaves after it
encodes, as Viggle's `inference/sample.py` frees its encoder before the pipeline loads."""


def reside(pipe, weights: str) -> None:
    """Hold the transformers a job runs on, and the encoder. Switching frees the held pair
    before the other lands; the LoRA hooks sat on the freed modules, so they go too."""
    if RESIDENT["weights"] != weights:
        started = time.time()
        remove_loras()
        # A land that raises leaves the slots part freed, so the next job must switch again.
        RESIDENT["weights"] = None
        for name in TRANSFORMERS:
            free(pipe, name)
        names = ("transformer",) if weights == "bf16" else TRANSFORMERS
        for name in names:
            land_transformer(pipe, name, nvfp4=weights == "nvfp4")
        RESIDENT["weights"] = weights
        say(f"{weights} transformers on the device in {time.time() - started:.1f}s")
    if getattr(pipe, "text_encoder", None) is None:
        started = time.time()
        land_encoder(pipe)
        say(f"encoder on the device in {time.time() - started:.1f}s")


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
    `start` of the file and only as far as `limit` samples after it: the pipeline cuts a
    reference to the clip's length anyway, and a drive covers the clip and no more.

    The samples sit on the file's own clock, which starts at the earliest first sample of any of
    its streams, as on the Mac. A sound that starts later keeps that silence in front, and an
    offset counts from that start. An AAC encoder's lead-in never counts as sound: see `priming`.

    A track PyAV cannot read, one with no sound, or one that ends before its start refuses the
    job with the reason alone. Decoding runs on the CPU, before the audio VAE or the pipeline
    touches the GPU, so the loaded model is as it was. Any other failure, a missing library among them, stays an engine failure."""
    import av

    try:
        return _decoded(av, encoded, rate, limit, start)
    except Rejected:
        raise
    except (ValueError, av.FFmpegError) as error:
        # FFmpeg's own words go to the log; the person sees one fixed sentence.
        say(f"The drive track could not be read: {type(error).__name__}: {error}")
        raise Rejected(DRIVE_UNREADABLE) from None


def priming(stream) -> float:
    """The seconds of lead-in at the front of a stream that its decoder still hands out.

    An AAC encoder puts one frame of lead-in before the sound. When the file's edit list says so,
    FFmpeg sets the stream's `initial_padding` and its decoder drops the lead-in itself. When the
    edit list does not, as in a file whose sound starts late or that has no edit list, the
    decoder keeps it, and its first frame's time is the lead-in's time, 32 ms early at 32 kHz.

    One frame, `frame_size` (1024) samples, is an assumption about the encoder: FFmpeg's primes
    1024, Apple's 2112. A bare ADTS track or an m4a with no edit list from an Apple encoder
    therefore starts 1088 samples of its own rate late, 25 ms at 44.1 kHz. Nothing in such a
    file names its encoder reliably, so the child does not guess."""
    context = stream.codec_context
    if stream.type != "audio" or context.name != "aac" or context.initial_padding:
        return 0.0
    return context.frame_size / context.sample_rate


def file_origin(container) -> float | None:
    """The file's start: the earliest first sample of any of its streams, lead-in trimmed. None
    when no stream records its start, as in a bare ADTS track."""
    starts = [
        float(stream.start_time * stream.time_base) + priming(stream)
        for stream in container.streams
        if stream.start_time is not None
    ]
    return min(starts, default=None)


def _decoded(av, encoded: str, rate: int, limit: int, start: int):
    import numpy as np

    pieces, kept, lead, cut = [], 0, None, 0
    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.audio:
            # A file with no sound stream, such as a silent clip, holds no sound to decode.
            raise Rejected(DRIVE_SILENT)
        origin = file_origin(container)
        stream = container.streams.audio[0]
        primed = priming(stream)
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=rate)
        for frame in container.decode(stream):
            if lead is None:
                # Where the first sound sample sits on the file's clock, in samples.
                first = None if frame.time is None else frame.time + primed
                origin = first if origin is None else origin
                lead = 0 if first is None else round((first - origin) * rate)
                cut = round(primed * rate)
            for resampled in resampler.resample(frame):
                pieces.append(resampled.to_ndarray())
                kept += pieces[-1].shape[1]
            if lead + kept - cut >= start + limit:
                break
        else:
            pieces.extend(resampled.to_ndarray() for resampled in resampler.resample(None))
    if not pieces:
        raise Rejected(DRIVE_SILENT)
    sound = np.concatenate(pieces, axis=1)[:, cut:]
    placed = np.pad(sound, ((0, 0), (lead, 0))) if lead > 0 else sound[:, -lead:]
    track = placed[:, start : start + limit]
    if track.shape[1] == 0:
        raise Rejected(DRIVE_PAST_END if start else DRIVE_SILENT)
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
    frame i is floor(i * rate / fps + 0.5)), counted before any cut to the window, with its
    upright size and whether it carries sound, for the studio's memory check. A sound, of kind
    audio, gives its length instead."""
    import av

    if entry.get("kind") == "audio":
        try:
            return {"index": entry["index"], "seconds": sound_seconds(entry["data"], entry.get("longest"))}
        except (av.FFmpegError, ValueError, OSError):
            return {"index": entry["index"], "error": "unreadable"}
    try:
        count, fps, width, height, sound = count_frames(entry["data"])
    except (av.FFmpegError, ValueError, OSError):
        return {"index": entry["index"], "error": "unreadable"}
    frames = count if fps == rate else math.floor(count * rate / fps + 0.5)
    return {
        "index": entry["index"],
        "frames": frames,
        "rate": rate,
        "width": width,
        "height": height,
        "has_audio": sound,
    }


def sound_seconds(encoded: str, longest: float | None = None) -> float:
    """A sound's length as its decoded frames count it, read in memory. A container's own
    duration is not used: an MP3's is a guess from its bit rate. With `longest`, it stops one
    second past that, the window the Mac's probe reads, so a long track costs no long decode."""
    import av

    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.audio:
            raise ValueError("no sound")
        stream = container.streams.audio[0]
        rate = stream.rate or stream.codec_context.sample_rate
        if not rate:
            raise ValueError("no sound")
        enough = None if longest is None else (longest + 1) * rate
        samples = 0
        for frame in container.decode(stream):
            samples += frame.samples
            if enough is not None and samples > enough:
                break
    if not samples:
        raise ValueError("no sound")
    return samples / rate


def count_frames(encoded: str) -> tuple[int, float, int, int, bool]:
    """The decoded frame count of a clip, the rate it carries, its upright width and height, and
    whether it holds sound, read in memory. A quarter turn swaps the sides, as `decode_clip` turns
    the frames."""
    import av

    width = height = 0
    with av.open(io.BytesIO(base64.b64decode(encoded))) as container:
        if not container.streams.video:
            raise ValueError("no video")
        stream = container.streams.video[0]
        fps = float(stream.average_rate or stream.guessed_rate or 0)
        if fps <= 0:
            raise ValueError("no rate")
        sound = bool(container.streams.audio)
        count = 0
        for frame in container.decode(stream):
            if not count:
                height, width = frame.to_ndarray(format="rgb24").shape[:2]
                if round(frame.rotation / 90.0) % 2:
                    width, height = height, width
            count += 1
    if not count:
        raise ValueError("no frame")
    return count, fps, width, height, sound


REFERENCE_AREA = 1344 / 768
"""diffusers' canvas rule caps the area at 768 x 1344 for a 768 short edge; a smaller edge keeps
that shape of cap."""


def set_reference_edge(pipe, edge: int, pixels: int | None = None) -> None:
    """The short edge a reference clip is put on, and the most pixels it keeps. diffusers puts a
    clip on its own canvas by the rule the clip being made follows when it names no size, 768 by
    default, whatever size the clip being made has. The child always names the size, so this rule
    reaches reference clips and nothing else. An edit's source takes the same edge and area rule;
    Remake sends the size of the clip it makes, so its source keeps the output's canvas."""
    area = pixels if pixels is not None else int(edge * edge * REFERENCE_AREA)
    pipe.update_components(canvas_short_edge=edge, canvas_max_pixels=area)


ADAPTERS: dict = {"key": (), "handles": [], "partitions": {}}
"""The LoRAs on the transformers now: the picks they came from, the hooks that add them, and
which partitions each pick targets. A job with the same picks keeps them."""


def lora_pairs(path: str) -> dict[str, dict]:
    """The file's modules under diffusers' names, each with its `A.weight` and `B.weight`.
    diffusers converts the file: it de-interleaves a fused qkv, names the AdaLN projections,
    folds the alphas in, and prefixes each name with the partition it targets. A file already in
    diffusers' names comes back unprefixed, and diffusers' own loader puts it on `transformer`."""
    from diffusers.loaders.lora_pipeline import MiniMaxH3LoraLoaderMixin

    state = MiniMaxH3LoraLoaderMixin.lora_state_dict(path)
    state = state[0] if isinstance(state, tuple) else state
    pairs: dict[str, dict] = {}
    for key, tensor in state.items():
        name, _, tag = key.rpartition(".lora_")
        if name.partition(".")[0] not in TRANSFORMERS:
            name = f"transformer.{name}"
        pairs.setdefault(name, {})[tag] = tensor
    return pairs


def _removed_block(model, name: str) -> bool:
    """Whether `name` sits in a block that the model replaced with a pass-through, as Flash
    does with the blocks it removed."""
    parts = name.split(".")
    if parts[0] != "transformer_blocks" or len(parts) < 2 or not parts[1].isdigit():
        return False
    blocks = model.transformer_blocks
    index = int(parts[1])
    return index < len(blocks) and type(blocks[index]).__name__ == "DroppedBlock"


def lora_hook(down, up, scale: float):
    """Add `scale * B(A x)` to the module's output. The pair stays in bf16 beside a module of
    any kind: an NVFP4 linear, a bf16 one, or Flash's low-rank pair."""
    import torch.nn.functional as F

    def hook(_module, args, output):
        low = F.linear(F.linear(args[0].to(down.dtype), down), up)
        return output + (scale * low).to(output.dtype)

    return hook


def lora_dtype(module):
    """bf16 beside an NVFP4 or bf16 layer. A layer kept in float32, as H3's `proj_in` and
    `proj_out` are, takes its pair in float32 too, as Remake's file stores them."""
    import torch

    weight = getattr(module, "weight", None)
    return torch.float32 if isinstance(weight, torch.Tensor) and weight.dtype == torch.float32 else torch.bfloat16


REMOVED = object()
"""The target of a LoRA part that sits in a block the model removed."""


def _target(pipe, module_name: str):
    """The module a LoRA part lands on, `REMOVED` for a block the model removed, or None."""
    partition, _, inner = module_name.partition(".")
    model = getattr(pipe, partition, None) if partition in TRANSFORMERS else None
    if model is None:
        return None
    try:
        return model.get_submodule(inner)
    except AttributeError:
        return REMOVED if _removed_block(model, inner) else None


def attach_lora(pipe, pick: dict, handles: list) -> dict:
    """Hook one LoRA onto the partitions it targets. Every part lands on a module or in a block
    the model removed; anything else refuses the job before a hook goes on."""

    name = pick["id"]
    try:
        pairs = lora_pairs(pick["path"])
    except Exception:
        # A read or parse error names the file, and a private pick's path must reach no caller.
        raise Rejected(f"LoRA {name} could not be read. No clip was made.") from None
    targets = {
        module_name: _target(pipe, module_name)
        for module_name, pair in pairs.items()
        if {"A.weight", "B.weight"} <= set(pair)
    }
    if not targets:
        raise Rejected(f"LoRA {name} holds no layer that H3 can load. H3 reads lora_A and lora_B weights.")
    # A missing layer and a layer of another shape refuse alike, as on the Mac. A part in
    # a removed block does not refuse: it counts in the total and is reported as skipped.
    unmatched = len(pairs) - len(targets)
    unmatched += sum(
        1
        for module_name, target in targets.items()
        if target is None or (target is not REMOVED and not _fits(target, pairs[module_name]))
    )
    if unmatched:
        # The gateway words this refusal with the studio's `lora_unfit`, so it gets the values only.
        raise Rejected(json.dumps({"lora_unfit": [name, unmatched, len(pairs)]}))
    blocks = set()
    for module_name, target in targets.items():
        if target is REMOVED:
            blocks.add(int(module_name.split(".")[2]))
            continue
        pair = pairs[module_name]
        device = next(target.parameters()).device
        dtype = lora_dtype(target)
        down = pair["A.weight"].to(device, dtype)
        up = pair["B.weight"].to(device, dtype)
        handles.append(target.register_forward_hook(lora_hook(down, up, float(pick["scale"]))))
    removed = sum(1 for target in targets.values() if target is REMOVED)
    partitions = sorted({module_name.partition(".")[0] for module_name in targets})
    return {
        "id": name,
        "skipped": removed,
        "total": len(targets),
        "blocks": sorted(blocks),
        "partitions": partitions,
    }


def _fits(module, pair: dict) -> bool:
    """Whether the pair's input and output widths are the module's. Flash keeps a module's name
    where it changed its shape: its per-block AdaLN projection reads a 16-wide input, where the
    base one reads 2688, so a base LoRA's AdaLN part has nowhere to go on Flash."""
    widths = (getattr(module, "in_features", None), getattr(module, "out_features", None))
    return widths == (pair["A.weight"].shape[1], pair["B.weight"].shape[0])


def remove_loras() -> None:
    for handle in ADAPTERS["handles"]:
        handle.remove()
    ADAPTERS.update(key=(), handles=[], partitions={})


def _stamp(path: str) -> tuple[int, int] | None:
    """The file's modification time and size, so a file replaced at the same path is read again."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size


def apply_loras(pipe, picks: list[dict], partition: str) -> list[dict]:
    """Put the job's LoRAs on the transformers, keeping them when the picks are the last job's.

    A LoRA runs on the partition its file targets, as diffusers routes it: a picture job runs
    `transformer_ref`, any other job `transformer`. A pick that does not target the job's
    partition refuses the job."""
    key = tuple((pick["id"], pick["path"], float(pick["scale"]), _stamp(pick["path"])) for pick in picks)
    if key != ADAPTERS["key"]:
        remove_loras()
        reports, handles = [], []
        try:
            for pick in picks:
                reports.append(attach_lora(pipe, pick, handles))
        except BaseException:
            for handle in handles:
                handle.remove()
            raise
        ADAPTERS.update(key=key, handles=handles, partitions={report["id"]: report for report in reports})
    reports = list(ADAPTERS["partitions"].values())
    for report in reports:
        if partition not in report["partitions"]:
            workflow = "a clip with pictures" if partition == "transformer_ref" else "a clip without pictures"
            raise Rejected(f"LoRA {report['id']} was not trained for {workflow}. Remove it or change the inputs.")
    return [{key: report[key] for key in ("id", "skipped", "total", "blocks")} for report in reports]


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
        return labelled(target.read_bytes())


def labelled(data: bytes) -> bytes:
    """The same clip with `COLOURS` in its picture stream. diffusers' `encode_video` takes no colour
    setting, so this copies every packet and rewrites the stream header alone: nothing is encoded
    again."""
    import av

    primaries, transfer, matrix, _ = COLOURS
    names = f"colour_primaries={primaries}:transfer_characteristics={transfer}:matrix_coefficients={matrix}"
    target = io.BytesIO()
    with av.open(io.BytesIO(data)) as source, av.open(target, "w", format="mp4") as output:
        copies = {stream.index: output.add_stream_from_template(stream) for stream in source.streams}
        picture = source.streams.video[0]
        copied = copies[picture.index]
        header = av.bitstream.BitStreamFilterContext(f"h264_metadata={names}:video_full_range_flag=0", picture, copied)
        for packet in source.demux():
            if packet.dts is None:
                continue
            if packet.stream.index != picture.index:
                packet.stream = copies[packet.stream.index]
                output.mux(packet)
                continue
            for ready in header.filter(packet) or ():
                ready.stream = copied
                output.mux(ready)
        for ready in header.filter(None) or ():
            ready.stream = copied
            output.mux(ready)
    return target.getvalue()


def score(pipe, job: dict) -> dict:
    """Video to audio: the source's picture held in the clip's video rows, its first frame shown
    as the first frame too, as the MLX engine shows it, and the sound generated. The clip is the
    source's own picture stream with the new sound."""
    import torch

    data = base64.b64decode(job["source"])
    source = read_source(job["source"], job["canvas"], float(job["max_seconds"]))
    frames = held_window(source["frames"], window_frames(len(source["frames"])))
    STEP.update(count=0, total=int(job["forwards"]))
    say("step 0/0")
    from PIL import Image

    result = pipe(
        prompt=job["prompt"],
        height=source["height"],
        width=source["width"],
        num_frames=len(frames),
        num_inference_steps=int(job["steps"]),
        generator=torch.Generator().manual_seed(int(job["seed"])),
        image=Image.fromarray(frames[0]),
        source_video_rows=source_rows(pipe, frames),
        output=["audio", "sampling_rate"],
    )
    sound = result["audio"][0].float().cpu().numpy()
    delivered = mux_sound(data, sound, int(result["sampling_rate"]), source["duration"])
    checked_mux(data, delivered)
    return {
        "mp4": base64.b64encode(delivered).decode("ascii"),
        "width": int(source["picture_width"]),
        "height": int(source["picture_height"]),
        "frames": int(source["picture_frames"]),
        "frame_rate": source["fps"],
        "steps": STEP["count"],
    }


REMAKE_SIGMAS = {
    "swap": [1, 0.990476, 0.965243, 0.923077, 0.8, 0.631579, 0],
}
"""Viggle Remake's six-step swap grid, `inference/sample.py` at `7e5be143`, in the video stream's sigma."""


def stream_sigmas(grid: list[float], shift: float) -> list[float]:
    """A grid in the video stream's sigma, as the stream with this shift runs it. Viggle turns
    each video sigma back into its unshifted time, then shifts that time by the stream's own shift."""
    times = [sigma / (12 - 11 * sigma) for sigma in grid]
    return [shift * time / (1 + (shift - 1) * time) for time in times]


@contextlib.contextmanager
def remade(pipe, job: dict):
    """Run one job as Remake asks, and put the pipeline back after it.

    `ref_transformer: "fl2va"` puts the FL2VA transformer, the one that carries the job's LoRA
    hooks, in the picture slot, as Viggle loads Remake. It is the same module, so FL2VA stays in
    memory once. `sigmas` names a Viggle grid that replaces both schedules. Yields the partition
    the job's LoRAs run on."""
    stock = pipe.transformer_ref
    swapped = job.get("ref_transformer") == "fl2va"
    schedulers = ((pipe.scheduler, 12.0), (pipe.audio_scheduler, 3.0)) if job.get("sigmas") else ()
    restore = None
    decode = None
    try:
        if swapped:
            pipe.transformer_ref = pipe.transformer
        if job.get("presentation") == "text":
            from diffusers.modular_pipelines.minimax_h3.encoders import MiniMaxH3Ref2VATextEncoderStep

            restore = MiniMaxH3Ref2VATextEncoderStep, MiniMaxH3Ref2VATextEncoderStep.__call__
            released = job.get("weights") == "bf16"
            MiniMaxH3Ref2VATextEncoderStep.__call__ = present_text_and_release if released else present_text
        if job.get("weights") == "bf16":
            from diffusers.modular_pipelines.minimax_h3.decoders import MiniMaxH3VideoDecodeStep

            decode = MiniMaxH3VideoDecodeStep, MiniMaxH3VideoDecodeStep.__call__
            MiniMaxH3VideoDecodeStep.__call__ = handed_back_first(decode[1])
        for scheduler, shift in schedulers:
            grid = stream_sigmas(REMAKE_SIGMAS[job["sigmas"]], shift)
            stock_set = scheduler.set_timesteps
            scheduler.set_timesteps = functools.partial(_fixed_grid, stock_set, grid)
        pictures = job.get("pictures") or job.get("references")
        yield "transformer" if swapped or not pictures else "transformer_ref"
    finally:
        pipe.transformer_ref = stock
        for scheduler, _ in schedulers:
            vars(scheduler).pop("set_timesteps", None)
        if restore is not None:
            step, present = restore
            step.__call__ = present
        if decode is not None:
            step, stock_decode = decode
            step.__call__ = stock_decode


def handed_back_first(stock):
    """The video decode, after the cache is handed back. A bf16 FL2VA run ends its forwards with
    about 23 GiB in PyTorch's cache, and the decode's own peak on top of it took the DGX Spark to
    6.7 GiB available, the run's floor."""

    def decode_with_room(self, components, state):
        hand_back()
        return stock(self, components, state)

    return decode_with_room


def present_text_and_release(self, components, state):
    """The text-only presentation, then the encoder off the device: a bf16 FL2VA run has no
    room for it, and the next job lands it again."""
    components, state = present_text(self, components, state)
    free(components, "text_encoder")
    return components, state


def present_text(self, components, state):
    """Viggle's text-only presentation of a `ref2va` request (`inference/sample.py` at `7e5be143`):
    each reference's label, a video's one "<s seconds>" per vision block, then the prompt, each
    piece tokenized on its own. The conditioner reads no pixels; Remake was trained on this."""
    import torch
    from diffusers.modular_pipelines.minimax_h3.encoders import get_qwen3vl_prompt_embeds

    block_state = self.get_block_state(state)
    segments, counts = [], {"image": 0, "video": 0, "audio": 0}
    patch = components.processor.video_processor.temporal_patch_size
    for reference in block_state.normalized_references:
        if reference.has_audio:
            counts["audio"] += 1
            segments.append(f"<Audio {counts['audio']}>: ")
        if reference.kind == "image":
            counts["image"] += 1
            segments.append(f"<Picture {counts['image']}>: ")
        elif reference.kind == "video":
            counts["video"] += 1
            _, stamps = self._sample_video_condition_frames(
                reference.frames, components.fps, self.video_sample_fps, patch
            )
            segments += [f"<Video {counts['video']}>: ", *[f"<{stamp:.1f} seconds>" for stamp in stamps]]
    segments.append(block_state.prompt)
    tokenizer = components.tokenizer
    token_ids = [token for segment in segments for token in tokenizer(segment, add_special_tokens=False)["input_ids"]]
    block_state.prompt_embeds = get_qwen3vl_prompt_embeds(
        components.text_encoder,
        components.processor,
        token_ids,
        text_encoder_layer=components.text_encoder_layer,
        device=components._execution_device,
        dtype=components.text_encoder.dtype,
    )
    block_state.text_token_tags = torch.full((len(token_ids),), components.text_tag, dtype=torch.long)
    self.set_block_state(state, block_state)
    return components, state


def _fixed_grid(set_timesteps, grid, *_args, **keywords):
    return set_timesteps(sigmas=grid, device=keywords.get("device"))


PINS: dict = {"rows": 0, "until": None}
"""The keyframe pins of the `ref2va` run in progress: the rows the layout spliced in for them, and
the noise level below which they let go. No level holds them for every step."""


def install_pin_release() -> None:
    """Route diffusers' `ref2va` denoiser through `release_pins`, as Viggle patches it, reading
    the run's pins from PINS. Installing twice changes nothing."""
    from diffusers.modular_pipelines.minimax_h3.denoise import MiniMaxH3Ref2VALoopDenoiser

    stock = MiniMaxH3Ref2VALoopDenoiser.__call__
    if getattr(stock, "releases_pins", False):
        return

    def call(self, components, block_state, i, t):
        return release_pins(stock, PINS["rows"], PINS["until"])(self, components, block_state, i, t)

    call.releases_pins = True
    MiniMaxH3Ref2VALoopDenoiser.__call__ = call


def release_pins(denoise, pinned_rows: int, until: float | None):
    """Viggle's `kf_release`: a denoiser step that holds the keyframe pins while the noise is at
    least `until`, and below it runs the step without their rows. The pins are the last
    `pinned_rows` conditioning video rows, packed right before the target audio. Their velocity
    comes back as zeros, which the scheduler never reads for a conditioning row."""
    import torch

    def step(self, components, state, index, t):
        if not pinned_rows or until is None or 1 - float(t) >= until:
            return denoise(self, components, state, index, t)
        conditioning = state.num_condition_video_rows
        fields = state.denoiser_input_fields
        video, audio = fields["video_indices"], fields["audio_indices"]
        low, high = int(video[conditioning - pinned_rows]), int(video[conditioning - 1]) + 1
        keep = torch.ones(fields["position_ids"].shape[0], dtype=torch.bool, device=video.device)
        keep[low:high] = False
        plan = list(state.row_timestep_plan)
        plan[index] = (plan[index][0], plan[index][1][keep])
        full = state.latents, fields, state.row_timestep_plan
        state.latents = torch.cat([state.latents[: conditioning - pinned_rows], state.latents[conditioning:]])
        state.denoiser_input_fields = dict(
            fields,
            position_ids=fields["position_ids"][keep],
            token_tags=fields["token_tags"][keep],
            video_indices=torch.cat([video[: conditioning - pinned_rows], video[conditioning:] - pinned_rows]),
            audio_indices=audio - pinned_rows * (audio >= high),
        )
        state.row_timestep_plan = plan
        components, state = denoise(self, components, state, index, t)
        state.latents, state.denoiser_input_fields, state.row_timestep_plan = full
        prediction = state.noise_pred
        zeros = prediction.new_zeros(1, pinned_rows, prediction.shape[2])
        state.noise_pred = torch.cat(
            [prediction[:, : conditioning - pinned_rows], zeros, prediction[:, conditioning - pinned_rows :]], 1
        )
        return components, state

    return step


def run(pipe, job: dict, flash: bool = False) -> dict:
    import torch

    if not flash:
        reside(pipe, job.get("weights", "nvfp4"))
    if job.get("source"):
        # A source run applies no LoRA. The last job's hooks stay on the transformer until a job
        # takes them off, and only apply_loras did, so an extend after a LoRA run ran with it.
        if job.get("loras"):
            raise Rejected("An H3 extend or video-to-audio run takes no LoRAs.")
        remove_loras()
        return extend(pipe, job) if job.get("extend_frames") else score(pipe, job)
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
    # Keyframes beside pictures or listed references ride the `ref2va` layout, each fitted to the
    # canvas. Remake lists its source clip and painted frames, and pins each painted frame too.
    timed = [
        (fitted(picture(entry["png"]), width, height), int(entry["frame"]))
        for entry in job.get("reference_keyframes", ())
    ]
    if timed:
        arguments["reference_keyframes"] = timed
    if job.get("references"):
        arguments["references"] = media_references(pipe, job["references"], frames)
        pixels = job.get("reference_pixels")
        set_reference_edge(pipe, int(job["reference_edge"]), int(pixels) if pixels is not None else None)
        set_picture_edge(pipe, int(job["picture_edge"]))
    elif job.get("pictures"):
        from diffusers.modular_pipelines.minimax_h3 import MiniMaxH3AudioReference, MiniMaxH3ImageReference

        # The prompt names these as <Picture 1> on, and the track as <Audio 1>, in this order.
        set_picture_edge(pipe, int(job["picture_edge"]))
        references = [MiniMaxH3ImageReference(image=picture(encoded)) for encoded in job["pictures"]]
        if job.get("audio"):
            rate = int(pipe.audio_sampling_rate)
            track = decode_track(job["audio"], rate, round(frames / 24 * rate))
            references.append(MiniMaxH3AudioReference(audio=torch.from_numpy(track), sample_rate=rate))
        arguments["references"] = references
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
            anchors = ["first"] * bool(job.get("first")) + [
                f"frame:{frame}" for _, frame in sorted(timed, key=lambda e: e[1])
            ]
            anchors += ["last"] * bool(job.get("last"))
            arguments["prompt"] = aligned_prompt(job["prompt"], anchors, frames)
    # Pictures and reference clips run the `ref2va` workflow, on `transformer_ref`, unless the
    # job's LoRA asks for the FL2VA transformer there.
    PINS["until"] = job.get("pins_until")
    if PINS["until"] is not None:
        install_pin_release()
    with remade(pipe, job) as partition:
        loras = apply_loras(pipe, job.get("loras", []), partition)
        result = pipe(**arguments)
    video = result["videos"][0]
    rate = int(result["sampling_rate"])
    # The decoded audio is a few MB on the device, inside a cached block the size of the denoise's
    # peak. While it lives, the cache cannot hand that block back, so it comes off the device first.
    sound = result["audio"][0].cpu() if job.get("include_audio", True) else None
    if drive is not None and sound is not None:
        # The clip carries the soundtrack it followed, not the audio VAE's copy of it.
        sound = torch.from_numpy(drive)
    elif (
        flash
        and sound is not None
        and not any(job.get(field) for field in ("pictures", "first", "last", "keyframes", "audio", "references"))
    ):
        sound = sound * TEXT_GAIN
    release_run(result, arguments)
    payload = encode(video, sound, rate if sound is not None else None)
    width, height = video[0].size
    return {
        "mp4": base64.b64encode(payload).decode("ascii"),
        "width": width,
        "height": height,
        "frames": len(video),
        "steps": STEP["count"],
        "loras": loras,
    }


def release_run(*held: dict) -> None:
    """Empty what a run still holds, then hand its memory back before the mp4 is made on the CPU,
    from the same unified memory. After a bf16 Remake on the DGX Spark this handed back 23.5 GiB of
    PyTorch's cache, and the available memory rose from 8.1 to 31.3 GiB."""
    for mapping in held:
        mapping.clear()
    hand_back()


def hand_back() -> None:
    """Collect, so a cycle lets go of its tensors, then hand PyTorch's cache back."""
    import gc

    import torch

    gc.collect()
    torch.cuda.empty_cache()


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
