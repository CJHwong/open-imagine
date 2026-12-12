#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "transformers==5.24.1",
#   "accelerate==1.16.0",
#   "torchvision==0.29.2",
#   "pillow==13.0.0",
#   "huggingface-hub==2.5.0",
#   "safetensors==0.8.0",
#   "torchao==0.18.0",
#   "fla-core==0.6.1",
#   "einops==0.8.1",
# ]
# [tool.uv]
# index-strategy = "unsafe-best-match"
# extra-index-url = ["https://download.pytorch.org/whl/cu130"]
# ///
"""The Qwen prompt rewriter cards on a CUDA GPU, one JSON job per line.

The same two cards the MLX rewriter loads, through transformers instead of mlx-vlm. The
studio sends the instructions and the request; this child runs the model and returns the
text, so the answer is parsed on the studio side and both machines read it the same way.

One card is resident at a time: a mode maps to its own card and the two do not both fit.

`--quantize fp8` stores every linear layer of the language model, the output head included,
in fp8 and runs them as fp8 matrix multiplies, with the vision tower kept in bf16. Decoding
one token reads every weight, so the card writes about as fast as memory hands it the bytes.
Weight-only int8 and fp8 were both slower than bf16 on the DGX Spark, because they widen each
weight back to bf16 on every token. The multiply is pinned to torch's own fp8 kernels:
torchao's automatic choice takes mslk's when that package is present, and those fail on this
GPU with "cutlass cannot initialize".

An fp8 card is served from a pack: its tensors already in fp8, written by the first load and
read back by every later one, so a load never holds the bf16 card on the device. `fla-core`
gives the card's 24 Gated DeltaNet layers Triton kernels in place of transformers' torch loops.
"""

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

try:  # a script run puts its own folder on the path, and the spec sits there
    import qwen21_rewriter_pack_spec as pack_spec  # ty: ignore[unresolved-import]
except ImportError:  # the studio's tests import this as a package module
    from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_rewriter_pack_spec as pack_spec

PTXAS = Path("/usr/local/cuda/bin/ptxas")
WEIGHTS = "weights.safetensors"
SLICE_ROWS = 8192
"""Rows of one weight quantized at a time. Each row has its own scale, so a slice quantizes as
the whole weight would. The output head has 248,320 rows; quantized whole beside the loaded
card, it took the load to a peak of 25 to 32 GiB on the DGX Spark on 2026-12-07."""


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def answer(document: dict) -> None:
    print(json.dumps(document), flush=True)


def local_snapshot(model: str) -> str:
    """The cached directory of a model id, so the card does not ask the Hub.

    Asking the Hub costs about 13 s per start on this machine even when every file is
    cached. The directory is found in the cache rather than through
    `snapshot_download(local_files_only=True)`, which refuses a partial cache.
    """
    from pathlib import Path

    from huggingface_hub import constants

    root = Path(constants.HF_HUB_CACHE) / f"models--{model.replace('/', '--')}"
    reference = root / "refs" / "main"
    if reference.is_file():
        candidate = root / "snapshots" / reference.read_text().strip()
        if candidate.is_dir():
            return str(candidate)
    return model


def move_by_way_of_memory(module, device: str = "cuda") -> None:
    """Send each weight through ordinary memory before it lands on the device.

    Measured on the DGX Spark: moving safetensors' mmap-backed tensors straight to the
    device ran at 128 MB/s, and the same tensors moved from ordinary memory at 14 GiB/s.
    One group of aliased weights is cloned and moved at a time, so the temporary is one
    tensor rather than the model.
    """
    groups: dict[int, list] = {}
    for tensor in [*module.parameters(), *module.buffers()]:
        groups.setdefault(tensor.data.data_ptr(), []).append(tensor)
    for tensors in groups.values():
        landed = tensors[0].data.clone().to(device)
        for tensor in tensors:
            tensor.data = landed


def prepare_environment() -> None:
    """Use the CUDA ptxas that knows this GPU.

    Triton's bundled ptxas rejects `sm_121a` on the DGX Spark, so fla's kernels do not
    compile with it. CUDA 13.0's own ptxas compiles them.
    """
    if PTXAS.is_file():
        os.environ.setdefault("TRITON_PTXAS_PATH", str(PTXAS))


def fp8_linear(module, name: str) -> bool:
    """A linear layer of the language model or the output head, not of the vision tower."""
    import torch

    return isinstance(module, torch.nn.Linear) and "visual" not in name


def fp8_config():
    from torchao.quantization import (  # ty: ignore[unresolved-import]
        Float8DynamicActivationFloat8WeightConfig,
        PerRow,
    )
    from torchao.quantization.quantize_.common.kernel_preference import (  # ty: ignore[unresolved-import]
        KernelPreference,
    )

    return Float8DynamicActivationFloat8WeightConfig(granularity=PerRow(), kernel_preference=KernelPreference.TORCH)


def quantized(weight):
    """torchao's fp8 form of one weight on the device, or the weight itself where torchao
    keeps bf16: it does so for a weight with a side that is not a multiple of 16."""
    import torch
    from torchao.quantization import quantize_  # ty: ignore[unresolved-import]

    rows, columns = weight.shape
    with torch.device("meta"):
        layer = torch.nn.Linear(columns, rows, bias=False)
    layer.weight = torch.nn.Parameter(weight, requires_grad=False)
    quantize_(layer, fp8_config())
    return layer.weight


def fp8_parts(weight):
    """One bf16 weight as fp8 data and scales in ordinary memory, a slice of rows at a time,
    or None where torchao keeps the weight in bf16."""
    import torch

    data, scales = [], []
    for start in range(0, weight.shape[0], SLICE_ROWS):
        piece = quantized(weight[start : start + SLICE_ROWS].clone().to("cuda"))
        if not hasattr(piece, "qdata"):
            return None
        data.append(piece.qdata.cpu())
        scales.append(piece.scale.cpu())
    return torch.cat(data), torch.cat(scales)


def float8_template():
    """A weight quantized now with the card's configuration. A pack stores each weight's
    data and scales; the rest of the fp8 weight is taken from this one, so it is torchao's
    and not a copy written here."""
    import torch

    return quantized(torch.zeros(16, 16, dtype=torch.bfloat16, device="cuda"))


def float8_signature() -> str:
    """The parts of an fp8 weight a pack does not store, as this torchao sets them. A pack
    records them, so a torchao that sets them otherwise rebuilds the pack."""
    template = float8_template()
    return repr((template.mm_config, template.act_quant_kwargs, template.kernel_preference, template.dtype))


def pack_tensors(weights) -> tuple[dict, list[str]]:
    """Every tensor of a card loaded on the CPU, each fp8 layer as its data and scales."""
    layers, tensors = [], {}
    for name, module in weights.named_modules():
        if not fp8_linear(module, name):
            continue
        parts = fp8_parts(module.weight.data)
        if parts is not None:
            layers.append(name)
            tensors[f"{name}.weight.qdata"], tensors[f"{name}.weight.scale"] = parts
    packed = {f"{name}.weight" for name in layers}
    for key, tensor in weights.state_dict().items():
        if key not in packed:
            tensors[key] = tensor.clone().contiguous()
    return tensors, layers


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 24):
            digest.update(block)
    return digest.hexdigest()


def versions() -> dict:
    """The versions a pack depends on. A pack built by another set is not reused."""
    import torch
    import torchao  # ty: ignore[unresolved-import]
    import transformers

    return {"torch": torch.__version__, "torchao": torchao.__version__, "transformers": transformers.__version__}


def expected_manifest(model: str) -> dict:
    """The declared manifest for this card on this machine. `main` has already checked that
    the imported packages are the declared ones, so a pack built here records the same."""
    return pack_spec.expected_manifest(model, pack_spec.source_revision(model))


def staging_directory(directory: Path) -> Path:
    """An empty folder beside the pack in use, where a new one is assembled. The name carries
    this process, so two studios preparing the same card never delete each other's work."""
    staging = directory.with_name(f"{directory.name}.building-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    staging.mkdir(parents=True)
    return staging


def recover(directory: Path) -> None:
    """Put a valid pack back when a previous publish died between its two renames."""
    previous = directory.with_name(directory.name + ".old")
    if not directory.exists() and previous.is_dir():
        previous.rename(directory)


@contextlib.contextmanager
def pack_lock(directory: Path):
    """One builder per pack. A second studio waits, then uses what the first built.

    A lock left by a process that died is taken over: its pid no longer runs.
    """
    lock = directory.with_name(directory.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                holder = int(lock.read_text().strip() or "0")
            except (OSError, ValueError):
                holder = 0
            if holder and not running(holder):
                lock.unlink(missing_ok=True)
                continue
            if not holder and time.time() - lock.stat().st_mtime > 60:
                # A lock with no pid that nobody has touched for a minute is a leftover.
                lock.unlink(missing_ok=True)
                continue
            time.sleep(5)
    try:
        os.write(descriptor, str(os.getpid()).encode())
        yield
    finally:
        os.close(descriptor)
        lock.unlink(missing_ok=True)


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def publish(staging: Path, directory: Path) -> None:
    """Swap a finished pack in, and never leave half of one under the published name."""
    previous = directory.with_name(directory.name + ".old")
    shutil.rmtree(previous, ignore_errors=True)
    if directory.exists():
        directory.rename(previous)
    staging.rename(directory)
    shutil.rmtree(previous, ignore_errors=True)


def read_manifest(directory: Path) -> dict | None:
    path = directory / "pack.json"
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        # Half a manifest is an interrupted write, not a pack. Absent means build one.
        say(f"{path} cannot be read, so the pack is built again")
        return None
    if not isinstance(manifest, dict):
        say(f"{path} is not a pack manifest, so the pack is built again")
        return None
    return manifest


def pack_state(directory: Path, expected: dict) -> str | None:
    """Why this pack cannot be used, or None when it can. A load checks the manifest and the
    size. The digest costs a full read, so a prepare checks it and a load does not."""
    manifest = read_manifest(directory)
    if manifest is None:
        return "there is no readable pack"
    if any(manifest.get(key) != value for key, value in expected.items()):
        return "the pack was made for another card, version or revision"
    files = manifest.get("files")
    weights = directory / WEIGHTS
    if not isinstance(files, dict) or not weights.is_file() or weights.stat().st_size != files.get(WEIGHTS):
        return f"{WEIGHTS} is missing or the wrong size"
    return None


def quarantine(directory: Path) -> None:
    """Move a pack that will not load out of the way, so a new one can be built."""
    aside = directory.with_name(f"{directory.name}.corrupt-{int(time.time())}")
    try:
        directory.rename(aside)
        say(f"moved the pack that would not load to {aside.name}")
    except OSError as error:
        say(f"could not move the pack aside ({error}), so the build writes over it")


def verify_pack(directory: Path) -> bool:
    """Read the whole pack and compare it with the digest its build recorded. A pack that
    differs is moved aside, so the load that follows builds it again. True when it moved."""
    manifest = read_manifest(directory)
    weights = directory / WEIGHTS
    if manifest is None or not weights.is_file():
        return False
    if file_digest(weights) != manifest.get("sha256"):
        say(f"{WEIGHTS} does not match the digest its build recorded")
        quarantine(directory)
        return True
    return False


def write_pack(tensors: dict, directory: Path, manifest: dict) -> None:
    """Write the tensors and their manifest beside the pack in use, then swap them in."""
    from safetensors.torch import save_file

    staging = staging_directory(directory)
    weights = staging / WEIGHTS
    save_file(tensors, str(weights))
    manifest = {**manifest, "files": {WEIGHTS: weights.stat().st_size}, "sha256": file_digest(weights)}
    (staging / "pack.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    publish(staging, directory)


def build_pack(model: str, directory: Path, expected: dict) -> None:
    """Quantize the bf16 card one slice of one weight at a time and write the pack. The card
    stays on the CPU, so the device holds one slice."""
    import torch
    from transformers import Qwen3_5ForConditionalGeneration

    started = time.time()
    weights = Qwen3_5ForConditionalGeneration.from_pretrained(
        local_snapshot(model), torch_dtype=torch.bfloat16, device_map="cpu"
    )
    tensors, layers = pack_tensors(weights)
    del weights
    write_pack(tensors, directory, {**expected, "layers": layers, "float8_tensor": float8_signature()})
    torch.cuda.empty_cache()
    say(f"built the pack of {model} with {len(layers)} fp8 layers in {time.time() - started:.1f}s")


def empty_card(model: str):
    """The card's shapes and no weights, with the generation settings its folder names."""
    import torch
    from accelerate import init_empty_weights  # ty: ignore[unresolved-import]
    from transformers import AutoConfig, GenerationConfig, Qwen3_5ForConditionalGeneration

    snapshot = local_snapshot(model)
    with init_empty_weights():
        weights = Qwen3_5ForConditionalGeneration._from_config(
            AutoConfig.from_pretrained(snapshot), torch_dtype=torch.bfloat16
        )
    # `from_pretrained` reads these. Built from its config alone, the card would carry the
    # default end tokens, and `stop_tokens` reads them.
    weights.generation_config = GenerationConfig.from_pretrained(snapshot)
    return weights


def landed(tensor):
    """One tensor read from the pack, on the device, by way of ordinary memory.

    safetensors hands back tensors on the file's memory map. Sent from there straight to the
    device, a pack loaded in 57 s on the DGX Spark on 2026-12-08, cold or warm: about 190 MB/s,
    the rate `move_by_way_of_memory` describes for the same path.
    """
    return tensor.clone().to("cuda")


def serve_pack(model: str, directory: Path, manifest: dict):
    """The card from its pack, each tensor read and sent to the device on its own."""
    import torch
    from safetensors import safe_open
    from torchao.quantization import Float8Tensor  # ty: ignore[unresolved-import]

    if manifest.get("float8_tensor") != float8_signature():
        raise ValueError("the pack was written by a torchao that builds fp8 weights otherwise")
    weights = empty_card(model)
    template = float8_template()
    layers = manifest["layers"]
    packed = {f"{name}.weight.{part}" for name in layers for part in ("qdata", "scale")}
    plain = {}
    with safe_open(str(directory / WEIGHTS), framework="pt") as handle:
        for name in layers:
            data = landed(handle.get_tensor(f"{name}.weight.qdata"))
            scale = landed(handle.get_tensor(f"{name}.weight.scale"))
            weight = Float8Tensor(
                data,
                scale,
                block_size=[1, data.shape[1]],
                mm_config=template.mm_config,
                act_quant_kwargs=template.act_quant_kwargs,
                kernel_preference=template.kernel_preference,
                dtype=template.dtype,
            )
            weights.get_submodule(name).weight = torch.nn.Parameter(weight, requires_grad=False)
        for key in handle.keys():  # noqa: SIM118  # a safetensors handle is not a mapping
            if key not in packed:
                plain[key] = landed(handle.get_tensor(key))
    missing, unexpected = weights.load_state_dict(plain, strict=False, assign=True)
    absent = set(missing) - {f"{name}.weight" for name in layers}
    if absent or unexpected:
        raise ValueError(f"the pack does not fit the card: missing {sorted(absent)}, unexpected {sorted(unexpected)}")
    for module in weights.modules():
        # A buffer a state dict leaves out, such as the rotary frequencies, was built on the CPU.
        for key, buffer in module._buffers.items():
            if buffer is not None:
                module._buffers[key] = buffer.to("cuda")
    weights.eval()
    return weights


def load_packed(model: str, root: Path, build: bool = False):
    """The fp8 card from its pack. Only a prepare passes build: a run that finds no usable
    pack fails and asks for one, because a build lowers free memory by 36 GiB."""
    import torch

    directory = pack_spec.pack_folder(root, model)
    expected = expected_manifest(model)
    attempt = 0
    while True:
        attempt += 1
        recover(directory)
        reason = pack_state(directory, expected)
        if reason is not None and not build:
            raise RuntimeError(f"{reason}; a prepare builds the fp8 pack")
        if reason is not None:
            with pack_lock(directory):
                # Another studio may have published a pack while this one waited.
                recover(directory)
                if pack_state(directory, expected) is not None:
                    say(f"{reason}, so the pack is built")
                    build_pack(model, directory, expected)
        try:
            return serve_pack(model, directory, read_manifest(directory) or {})
        except torch.cuda.OutOfMemoryError:
            # Short of memory says nothing about the pack, so it stays where it is.
            raise
        except Exception as error:
            # A pack that will not load is a cache fault. A prepare moves it aside and
            # builds once; a second failure raises with nothing left to try.
            if attempt == 2 or not build:
                raise
            say(f"the pack did not load ({error}), so it is built again")
            quarantine(directory)


def load(model: str, quantize: str = "bf16", root: Path | None = None, build: bool = False):
    import torch
    from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration

    started = time.time()
    processor = AutoProcessor.from_pretrained(local_snapshot(model))
    if quantize == "fp8":
        if root is None:
            raise SystemExit("fp8 needs --pack-dir, where the packed cards are kept")
        weights = load_packed(model, root, build)
    else:
        weights = Qwen3_5ForConditionalGeneration.from_pretrained(
            local_snapshot(model), torch_dtype=torch.bfloat16, device_map="cpu"
        )
        move_by_way_of_memory(weights, "cuda")
    torch.cuda.synchronize()
    say(f"loaded {model} as {quantize} in {time.time() - started:.1f}s")
    return processor, weights


def resident(
    state: dict, role: str, models: dict, quantize: str = "bf16", root: Path | None = None, build: bool = False
) -> dict:
    """The card this role needs, loading it when the other card is the one held."""
    import torch

    if state.get("role") == role:
        return state
    if state:
        say(f"swapping {state['role']} for {role}")
        state["processor"] = None
        state["model"] = None
        torch.cuda.empty_cache()
    processor, model = load(models[role], quantize, root, build)
    return {"role": role, "processor": processor, "model": model}


def reference_image(encoded: str):
    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(encoded))) as found:
        return found.convert("RGB")


def stop_tokens(processor, model) -> list[int]:
    """Every token that ends the card's answer.

    The cards' generation config names only `<|endoftext|>`, while a chat turn ends with
    `<|im_end|>`, the tokenizer's own end token. Stopping at the first alone let the card
    finish its JSON, close the turn, and write an invented next turn until it emitted
    `<|endoftext|>` or ran into the token limit: on the DGX Spark on 2026-11-19, one
    reference and a one-line request ran to 3,448 and 4,096 tokens, about six minutes,
    for an answer of about 300.
    """
    configured = model.generation_config.eos_token_id
    ends = configured if isinstance(configured, list) else [configured]
    return sorted({processor.tokenizer.eos_token_id, *(end for end in ends if end is not None)})


ANSWER_OPENING = '{"rewritten_prompt": "'
"""The first words of every answer the cards are told to write, written for them.

Without them the I2I card sometimes reasoned in plain prose before its JSON: a poster
request ran to 2,590 and 4,020 tokens, 172 s and 266 s at fp8. With them the same request
took 359 and 290 tokens, and twelve sampled rewrites took 332 s against 711 s, every one
parsed. A thinking turn opens with its thinking block instead, so it is left alone.
"""


@contextlib.contextmanager
def sampling_seed(seed: int | None):
    """Seed the draws of one job, then put the child's random state back.

    transformers 5.24.1 samples with `torch.multinomial` and no generator, so a draw reads the
    global random state of the device. This child stays resident between rewrites, so a
    seed set and left behind would make every later unseeded rewrite follow from it. Only
    the device the child samples on is seeded, and the fork restores that device's state
    when the job ends, and when it raises. A job with no seed leaves the state alone.
    """
    import torch

    if seed is None:
        yield
        return
    with torch.random.fork_rng(devices=[torch.cuda.current_device()]):
        torch.cuda.manual_seed(seed)
        yield


def generate(state: dict, job: dict) -> dict:
    import torch

    processor, model = state["processor"], state["model"]
    images = [reference_image(encoded) for encoded in job.get("references") or []]
    content = [{"type": "image"} for _ in images] + [{"type": "text", "text": job["user"]}]
    messages = [
        {"role": "system", "content": job["system"]},
        {"role": "user", "content": content},
    ]
    thinking = bool(job.get("enable_thinking", False))
    opening = "" if thinking else ANSWER_OPENING
    text = processor.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=thinking,
    )
    text += opening
    inputs = processor(text=[text], images=images or None, return_tensors="pt").to("cuda")
    with torch.inference_mode(), sampling_seed(job.get("seed")):
        written = model.generate(
            **inputs,
            eos_token_id=stop_tokens(processor, model),
            max_new_tokens=int(job.get("max_tokens", 16384)),
            do_sample=True,
            temperature=float(job.get("temperature", 1.0)),
            top_p=float(job.get("top_p", 0.95)),
            top_k=int(job.get("top_k", 20)),
        )
    answer = processor.batch_decode(written[:, inputs["input_ids"].shape[1] :], skip_special_tokens=True)[0]
    return {"text": opening + answer}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate-model", default="Qwen/Qwen-Image-2.1-PE-T2I")
    parser.add_argument("--edit-model", default="Qwen/Qwen-Image-2.1-PE-I2I")
    parser.add_argument("--quantize", default="bf16", choices=["bf16", "fp8"])
    parser.add_argument("--pack-dir", default="")
    arguments = parser.parse_args()
    prepare_environment()
    import torch

    if not torch.cuda.is_available():
        say("CUDA is not available in this environment")
        return 2
    root = Path(arguments.pack_dir).expanduser() if arguments.pack_dir else None
    if arguments.quantize == "fp8":
        mismatch = pack_spec.version_mismatch(versions())
        if mismatch:
            say(f"an fp8 pack needs the declared packages: {mismatch}")
            return 2
    models = {"generate": arguments.generate_model, "edit": arguments.edit_model}
    state: dict = {}
    say("ready")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = {}
        try:
            job = json.loads(line)
            role = job["role"]
            if role not in models:
                raise ValueError(f"the rewriter does not serve {role}")
            build = bool(job.get("verify_pack")) and root is not None and arguments.quantize == "fp8"
            if build and verify_pack(pack_spec.pack_folder(root, models[role])) and state.get("role") == role:
                # The card in memory came from the pack just moved aside; load the rebuild.
                state = {}
            state = resident(state, role, models, arguments.quantize, root, build)
            answer({**generate(state, job), "request_id": job.get("request_id", "")})
        except Exception as error:  # the parent turns this into a failed job
            answer({"error": f"{type(error).__name__}: {error}", "request_id": job.get("request_id", "")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
