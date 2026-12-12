"""Small opt-in smoke test through the owned child and pinned local weights."""

import io
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageStat

from studio.l1_entities.image_job import ImageJob, ReferenceImage
from studio.l1_entities.lora import Lora, LoraUse
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.flux3_backend_gateway import Flux3BackendGateway
from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
from studio.l4_frameworks_and_drivers.subprocess_runner import SubprocessRunner

MODEL_DIR = Path.home() / "Library/Caches/models/flux3-image-klein"
RESTORE = Path.home() / "Library/Caches/models/flux3-loras/klein-restore/flux-3-image-klein-restore.safetensors"


@pytest.mark.live
@pytest.mark.skipif(not MODEL_DIR.is_dir() or shutil.which("uv") is None, reason="FLUX3 setup or uv is not installed")
def test_real_generate_and_reference_edit():
    backend = Flux3BackendGateway(str(MODEL_DIR), 8, "int8", SubprocessRunner().execute)
    references = ()
    try:
        for mode, color in [("generate", "red"), ("edit", "blue")]:
            progress = []
            result = backend.run(
                ImageJob(
                    mode,
                    f"A studio product photograph of a single {color} ceramic teapot centered on a pale wooden table. "
                    "Its rounded glossy body has a curved spout to the left and a loop handle to the right. "
                    "Soft daylight enters from the left, with a plain cream wall and subtle shadows. "
                    "The entire teapot is visible in a square frame, realistic ceramic texture, no text.",
                    7,
                    {"size": "512x512", "steps": 16},
                    references,
                ),
                lambda *values, progress=progress: progress.append(values),
                lambda: False,
            )
            with Image.open(io.BytesIO(result.png)) as image:
                assert image.format == "PNG" and image.size == (512, 512)
                assert max(ImageStat.Stat(image.convert("RGB")).stddev) > 10
            assert progress[0] == (0, 16) and progress[-1] == (16, 16)
            references = (ReferenceImage(result.png, result.width, result.height),)
    finally:
        backend.release()


@pytest.mark.live
@pytest.mark.skipif(
    not MODEL_DIR.is_dir() or shutil.which("uv") is None or not RESTORE.is_file(),
    reason="FLUX3 Restore or uv is not installed",
)
def test_real_edit_loads_the_restore_lora():
    table = LoraFiles((LoraFile(Lora("restore", "Restore photo"), str(RESTORE), ("edit",)),), 1)
    backend = Flux3BackendGateway(str(MODEL_DIR), 8, "int8", SubprocessRunner().execute, loras=table)
    reference = io.BytesIO()
    Image.radial_gradient("L").convert("RGB").resize((512, 512)).save(reference, format="PNG")
    try:
        result = backend.run(
            ImageJob(
                "edit",
                "A soft grey sphere. Restore the photo: remove blur, noise and compression artifacts and recover "
                "sharp, natural detail, keeping the same composition, people and colors.",
                7,
                {"size": "match", "steps": 4},
                (ReferenceImage(reference.getvalue(), 512, 512),),
                loras=(LoraUse("restore", 1.0),),
            ),
            lambda *values: None,
            lambda: False,
        )
        with Image.open(io.BytesIO(result.png)) as image:
            assert image.format == "PNG" and image.size == (512, 512)
    finally:
        backend.release()
