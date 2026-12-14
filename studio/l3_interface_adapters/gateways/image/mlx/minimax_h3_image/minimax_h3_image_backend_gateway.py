"""Run the pinned h3-image-mlx engine, one owned child per stage, from its own script environment.

A run writes no file. Each stage child takes its inputs on stdin and answers on stdout, and this
gateway holds what one stage hands to the next, so a private run leaves no plaintext on disk.
"""

import io
import json
import math
import os
import shutil
import struct
from pathlib import Path

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.image_job import ImageJob, ImageResult
from studio.l2_use_cases.boundaries.image_backend_gateway import ImageBackendGateway
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.capabilities import (
    EDIT_PIXELS,
    GRID,
    STEP_COUNT,
    minimax_h3_image_capabilities,
)
from studio.l3_interface_adapters.gateways.preparation import build_script_environment

SETUP = "Follow the MiniMax H3-Image setup in docs/how-to/set-up-models.md."
WEIGHT_FILES = (
    "diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors",
    "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "vae/minimax_h3_image_vae_fp16.safetensors",
    "vae/config.json",
    "tokenizer.json",
)
# The engine reads a reference with its short side held between 1024 and 2048 pixels, so a
# long reference costs more pixels than a square one. The measured runs took references of
# 2048 x 2048 at most. A reference of 4:1 at most, sent at that pixel count at most, stays
# inside them: the engine then reads 4096 x 1024 or less. Refuse a longer one before a 27 GB
# encoder loads.
MAX_REFERENCE_RATIO = 4.0
MAX_REFERENCE_PIXELS = 2048 * 2048
# The reference and Match paths stay within the measured 4:1 aspect ratio.
MAX_MATCH_RATIO = 4.0
EVENT = "H3_IMAGE_EVENT "
# What each stage produces, and what it reads from the stages before it. The text and the
# references stages read the reference pictures instead.
PRODUCES = {"text": "embedding", "references": "references", "dit": "latent", "vae": "image"}
READS = {"dit": ("embedding", "references"), "vae": ("latent",)}


def stage_frame(request: dict, blobs: dict[str, bytes]) -> bytes:
    """The stage child's input: an 8-byte length, a JSON header, then the named blobs in order."""
    header = json.dumps({"request": request, "blobs": [[name, len(blob)] for name, blob in blobs.items()]}).encode()
    return b"".join((struct.pack(">Q", len(header)), header, *blobs.values()))


def match_canvas(width: int, height: int) -> tuple[int, int]:
    if max(width, height) > MAX_MATCH_RATIO * min(width, height):
        raise InvalidJob("Match takes a first reference of 4:1 at most. Choose a size.")
    if min(width, height) < 256 or max(width, height) > 4096 or width * height > EDIT_PIXELS:
        raise InvalidJob("Match needs a first reference between 256 and 4096 pixels per side, up to 4 MP.")
    canvas = tuple(max(GRID, round(side / GRID) * GRID) for side in (width, height))
    if canvas[0] * canvas[1] > EDIT_PIXELS:
        raise InvalidJob("Match needs a first reference whose rounded canvas is at most 4 MP.")
    return canvas[0], canvas[1]


def image_size(job: ImageJob) -> tuple[int, int]:
    if job.options["size"] != "match":
        width, height = (int(side) for side in str(job.options["size"]).split("x"))
        return width, height
    first = job.references[0]
    return match_canvas(first.width, first.height)


def reference_png(reference) -> bytes:
    """The reference for the engine in RGB, made smaller when it has more pixels than a measured one.

    Every reference is decoded and written again, so the engine reads one pixel format at
    every size: a palette or alpha input reaches it as RGB."""
    from PIL import Image

    pixels = reference.width * reference.height
    data = io.BytesIO()
    with Image.open(io.BytesIO(reference.png)) as image:
        converted = image.convert("RGB")
        if pixels > MAX_REFERENCE_PIXELS:
            scale = math.sqrt(MAX_REFERENCE_PIXELS / pixels)
            size = (max(1, int(reference.width * scale)), max(1, int(reference.height * scale)))
            converted = converted.resize(size, Image.Resampling.LANCZOS)
        converted.save(data, format="PNG")
    return data.getvalue()


def engine_failure(code, lines):
    recent = list(lines)
    detail = recent[-1] if recent else "no error output"
    return f"MiniMax H3-Image engine exited {code}: {detail}"


def uv_launcher() -> str:
    """The uv that runs the studio, so a child's script environment uses the same version.

    The parent uv exports its own path as UV. A server started another way falls back to PATH.
    """
    launcher = os.environ.get("UV") or shutil.which("uv")
    if not launcher:
        raise InvalidJob(
            "MiniMax H3-Image needs uv on PATH. Install uv, or add it to PATH, and start the server with it. " + SETUP
        )
    return launcher


class MinimaxH3ImageBackendGateway(ImageBackendGateway):
    def __init__(self, model_dir: str, execute_process):
        self._model_dir = model_dir
        self._execute = execute_process

    def capabilities(self):
        return minimax_h3_image_capabilities()

    def load(self):
        # Readiness only: each stage child loads its own weights inside run.
        if not all((Path(self._model_dir) / name).is_file() for name in WEIGHT_FILES):
            raise InvalidJob(f"MiniMax H3-Image weights are missing. {SETUP}")

    def prepare(self):
        """Check the weights, then build the stage child's environment, which a run reads offline."""
        self.load()
        build_script_environment(Path(__file__).with_name("minimax_h3_image_child.py"))

    def release(self):
        # No resident worker: execute waits for each stage child to exit, and the exit frees its weights.
        pass

    def run(self, job, on_step, should_stop):
        from PIL import Image

        if should_stop():
            raise Cancelled("MiniMax H3-Image stopped")
        launcher = uv_launcher()
        self.load()
        for reference in job.references:
            if max(reference.width, reference.height) > MAX_REFERENCE_RATIO * min(reference.width, reference.height):
                raise InvalidJob("A reference is too narrow for MiniMax H3-Image. Crop it to 4:1 at most.")
        width, height = image_size(job)
        on_step(0, STEP_COUNT)
        pending = ""

        def consume(chunk):
            nonlocal pending
            pending += chunk
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                if line.startswith(EVENT):
                    # Progress only: a line that does not parse must not end a run that still works.
                    try:
                        event = json.loads(line.removeprefix(EVENT))
                        step = event["step"] if event["type"] == "step" else None
                    except (ValueError, KeyError, TypeError):
                        continue
                    if step is not None:
                        on_step(step, STEP_COUNT)
            pending = pending[-16384:]

        pictures = {f"reference-{index}": reference_png(reference) for index, reference in enumerate(job.references)}
        # The engine's own request fields, without its list of reference paths: the pictures
        # travel beside the request. "auto" lets the engine pick the kernel and the resident
        # transformer from the machine, as its command line does.
        request = {
            "prompt": job.prompt,
            "models": self._model_dir,
            "width": width,
            "height": height,
            "seed": job.seed,
            "backend": "auto",
            "dit_mode": "auto",
        }
        child = str(Path(__file__).with_name("minimax_h3_image_child.py"))
        held: dict[str, bytes] = {}
        for stage in ("text", *(("references",) if pictures else ()), "dit", "vae"):
            # A tensor leaves this process once the stage that reads it holds it.
            blobs = {name: held.pop(name) for name in READS[stage] if name in held} if stage in READS else pictures
            received = bytearray()
            self._execute(
                [launcher, "run", "--script", child, stage],
                cancelled=should_stop,
                consume=consume,
                # The stage runs on the script environment's Python, so no external binary
                # comes from PATH. The launcher is absolute.
                environment={"HF_HUB_OFFLINE": "1"},
                timeout_seconds=1500,
                failure_message=engine_failure,
                input_bytes=stage_frame(request, blobs),
                consume_output=received.extend,
            )
            if should_stop():
                raise Cancelled("MiniMax H3-Image stopped")
            if not received:
                # Name the stage that failed, before the next one fails on an empty input.
                raise InvalidJob(f"MiniMax H3-Image engine returned nothing from its {stage} stage.")
            held[PRODUCES[stage]] = bytes(received)
        png = held["image"]
        try:
            with Image.open(io.BytesIO(png)) as image:
                image.load()
                if image.format != "PNG" or image.size != (width, height):
                    raise InvalidJob("MiniMax H3-Image engine returned an unexpected image format or size.")
                if job.options["size"] == "match":
                    first = job.references[0]
                    if image.size != (first.width, first.height):
                        resized = image.resize((first.width, first.height), Image.Resampling.LANCZOS)
                        data = io.BytesIO()
                        resized.save(data, format="PNG")
                        png = data.getvalue()
                        width, height = first.width, first.height
        except (OSError, SyntaxError, ValueError) as error:
            # PIL raises any of the three for bytes that are not a whole picture.
            raise InvalidJob("MiniMax H3-Image engine returned an unexpected image format or size.") from error
        return ImageResult(png, width, height, job.seed, STEP_COUNT)
