"""Build synthetic H3 assets and validate the run_matrix cases without loading an engine.

Run from the repository root with uv run python -m scripts.measure.h3_boundaries NEW_DIRECTORY.
"""

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

from scripts.measure.build_assets import write_manifest
from scripts.measure.run_matrix import load_assets, resolve
from studio.l1_entities.errors import InvalidJob
from studio.l3_interface_adapters.controllers.video_controller import plan_request, video_job
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    flash_capabilities,
    minimax_h3_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES


def fixtures(folder: Path):
    for size in ("512x288", "288x512", "950x288", "288x288"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={size}:rate=24",
                "-frames:v",
                "175",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                str(folder / f"{size}.mp4"),
            ],
            check=True,
        )
    for n in range(3):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={330 + n * 110}:duration=3",
                "-ar",
                "24000",
                str(folder / f"{n}.wav"),
            ],
            check=True,
        )
    for n in range(6):
        Image.new("RGB", (512, 512), (255 - 40 * n, 20, 40 * n)).save(folder / f"{n}.png")


def media(kind, name):
    return {"kind": kind, "name": name, "image" if kind in ("picture", "keyframe") else "data": {"$file": name}}


def cases():
    wide, tall, extreme, square = [
        media("video", f"{size}.mp4") for size in ("512x288", "288x512", "950x288", "288x288")
    ]
    pictures = [media("picture", f"{n}.png") for n in range(6)]
    sounds = [media("audio", f"{n}.wav") for n in range(3)]
    common = {
        "prompt": "Follow the moving pattern.",
        "seed": 42,
        "width": 512,
        "height": 288,
        "num_frames": 73,
        "frame_rate": 24,
        "mode": "generate",
    }
    for name, caps in [("flash", flash_capabilities()), ("base", minimax_h3_cuda_capabilities())]:
        body = {**common, "backend": caps.backend_id}
        single = {**body, "references": [wide]}
        source = {"name": wide["name"], "data": wide["data"]}
        for case, payload in [
            ("control", single),
            ("mixed12", {**body, "references": [wide, tall, extreme, *pictures, *sounds]}),
            ("edit", {**body, "mode": "edit", "source": source, "references": [square, sounds[0], pictures[0]]}),
            ("recover", single),
            ("long", {**body, "num_frames": 175, "references": [wide, extreme]}),
            ("large", {**single, "width": 1280, "height": 704, "num_frames": 175}),
        ]:
            yield {"id": f"h3/{name}/{case}", "kind": "video", "machines": {"cuda": payload}}
    pins = [{**media("keyframe", f"{n}.png"), "frame_index": n * 72, "strength": 1.0} for n in range(2)]
    yield {
        "id": "h3/labels",
        "kind": "video",
        "machines": {
            machine: {
                **common,
                "backend": "minimax_h3",
                "references": [*pins, pictures[-1]],
                "prompt": f"Show the color from <Picture {index}> in the middle.",
            }
            for machine, index in (("mlx", 3), ("cuda", 1))
        },
    }


def build(work: Path):
    work.mkdir()
    folder = work / "assets"
    folder.mkdir()
    fixtures(folder)
    write_manifest(folder, work / "assets.sha256")
    hashes = load_assets(work)
    records = list(cases())
    for case in records:
        for machine, template in case["machines"].items():
            caps = CAPABILITIES if machine == "mlx" else minimax_h3_cuda_capabilities()
            if template["backend"] == "minimax_h3_flash":
                caps = flash_capabilities()
            payload = resolve(template, folder, hashes)
            # Only the plan accepts source_has_audio. All synthetic clips are silent.
            described = {**payload, "source_has_audio": False} if "source" in payload else payload
            plan = plan_request(described, caps.backend_id, caps)
            video_job(payload, caps)
            labels = [item.labels for item in plan.reference_labels]
            print(case["id"], machine, labels)
            if case["id"] == "h3/labels":
                assert labels[-1][0] in payload["prompt"]
            if case["id"].endswith("/long"):
                # Three 175-frame clips are a negative control. Never submit them as a benchmark.
                clips = payload["references"]
                for count, rows in [(124, 17094), (175, 24024)]:
                    refused = {**payload, "num_frames": count, "references": [*clips, clips[0]]}
                    try:
                        plan_request(refused, caps.backend_id, caps)
                    except InvalidJob as error:
                        assert f"{rows} rows" in str(error), str(error)
                    else:
                        raise AssertionError("Revisit the reference budget before running these cases")
    (work / "matrix.jsonl").write_text("".join(json.dumps(row) + "\n" for row in records))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
