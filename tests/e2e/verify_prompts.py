"""Real-model check of the Prompt Assistant, with cold and warm latency.

It runs the acceptance flow against a running studio, on the real language models:

    uv run studio --port <port>
    uv run python tests/e2e/verify_prompts.py <port> [report.json] [--allow-dialogue-translation]

The flow: discover the language models and the H3 Prompt Profile, select the text-only
model, Enhance (cold, then warm), Refine, refuse pictures on the text-only model, switch to
the multimodal model, Enhance cold and warm, Enhance with a picture in Ref2VA and I2VA,
and Refine. It loads two models, so it needs a free GPU and about two minutes.

By default the Enhance dialogue check fails when Qwen3 4B translates a quoted line, which
is a recorded model limit. `--allow-dialogue-translation` prints that check as WARN and
keeps the exit status zero. Every other check stays strict.

The picture is the photograph inside docs/images/edit.jpg: an elevator whose doors open on a
beach. The request names neither, so a prompt that names them proves the model read it.
"""

import argparse
import base64
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("port", type=int)
parser.add_argument("report", nargs="?")
parser.add_argument(
    "--allow-dialogue-translation",
    action="store_true",
    help="print the Enhance dialogue check as WARN and exit zero; Qwen3 4B translates the line",
)
args = parser.parse_args()
PORT = str(args.port)
REPORT = Path(args.report) if args.report else None
BASE = f"http://127.0.0.1:{PORT}/api/v1"
TEXT_MODEL = "qwen3_4b_instruct"
VISION_MODEL = "gemma_3_12b"
TARGET = "minimax_h3"
results: list[bool] = []
runs: list[dict] = []


def check(name, passed, detail=""):
    results.append(bool(passed))
    print(("PASS " if passed else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def warn(name, passed, detail=""):
    """A known model limit: print it, keep the exit status unaffected."""
    print(("PASS " if passed else "WARN ") + name + (f"  ({detail})" if detail else ""), flush=True)


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    # The server checks that a POST comes from its own page.
    request.add_header("Origin", f"http://127.0.0.1:{PORT}")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            status, document = response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        status, document = error.code, json.loads(error.read() or b"{}")
    return status, document, time.perf_counter() - started


def picture() -> str:
    with Image.open(Path(__file__).parents[2] / "docs/images/edit.jpg") as screenshot:
        photo = screenshot.convert("RGB").crop((70, 95, 1117, 683))
    written = io.BytesIO()
    photo.save(written, format="PNG")
    return "data:image/png;base64," + base64.b64encode(written.getvalue()).decode()


def run(label, operation, body):
    status, document, wall = call("POST", f"/prompts/{operation}", body)
    entry = {"label": label, "status": status, "http_seconds": round(wall, 3), **document}
    runs.append(entry)
    if status == 200:
        timings = document["timings"]
        tokens = document["tokens"]
        print(
            f"  {label}: {'cold' if document['cold_start'] else 'warm'} http {wall:.2f}s total {timings['total_seconds']}s"
            f" load {timings['load_seconds']}s ttft {timings['prefill_seconds']}s decode {timings['generate_seconds']}s"
            f" tokens in {tokens['prompt']} (cached {tokens['cached_prompt']}) out {tokens['generated']}",
            flush=True,
        )
    return status, document


REQUEST = (
    "A street food vendor in a rainy night market flips noodles in a wok; steam and neon. "
    'She says "Two more minutes!" to a customer.'
)

status, studio, _ = call("GET", "/prompts")
check("discover: GET /prompts answers", status == 200, status)
ids = [model["id"] for model in studio.get("models", [])]
check("discover: both language models are registered", {TEXT_MODEL, VISION_MODEL} <= set(ids), ids)
inputs = {model["id"]: model["inputs"] for model in studio.get("models", [])}
check("discover: the text model reads text only", inputs.get(TEXT_MODEL) == ["text"], inputs.get(TEXT_MODEL))
check("discover: the vision model reads pictures", "image" in inputs.get(VISION_MODEL, []), inputs.get(VISION_MODEL))
profiles = {profile["id"]: profile for profile in studio.get("profiles", [])}
check("profile: minimax_h3 covers the H3 target", TARGET in profiles.get("minimax_h3", {}).get("target_models", []))

status, selected, switch_seconds = call("POST", "/prompts/model", {"model": TEXT_MODEL})
check("select: the text model", status == 200 and selected.get("selected") == TEXT_MODEL, f"{switch_seconds:.3f}s")

status, cold = run(
    "qwen enhance t2va #1", "enhance", {"prompt": REQUEST, "target_model": TARGET, "duration_seconds": 8}
)
check("enhance text: 200 and a prompt", status == 200 and len(cold.get("prompt", "")) > 200, status)
check("enhance text: the first request is a cold start", cold.get("cold_start") is True)
check(
    "profile: the prompt keeps the guide's fields",
    "integrated_multimodal_description" in cold.get("prompt", "") and "overall_soundscape" in cold.get("prompt", ""),
)
dialogue_check = warn if args.allow_dialogue_translation else check
dialogue_check("enhance text: the dialogue stays in its own words", "Two more minutes!" in cold.get("prompt", ""))
# Each warm request is another request: mlx-vlm reuses a prefix only when the new input is
# longer than the cached part, so an identical repeat would read everything again.
WARM_REQUESTS = {
    2: "A lighthouse keeper climbs the spiral stairs at dusk; wind howls outside.",
    3: "Two kids race paper boats down a flooded street after a summer storm.",
}
for index, other in WARM_REQUESTS.items():
    status, warm = run(
        f"qwen enhance t2va #{index}", "enhance", {"prompt": other, "target_model": TARGET, "duration_seconds": 8}
    )
    check(f"enhance text #{index}: a warm start", status == 200 and warm.get("cold_start") is False)
    check(
        f"enhance text #{index}: the guide prefix came from the cache",
        warm.get("tokens", {}).get("cached_prompt", 0) > 1000,
        warm.get("tokens"),
    )

INSTRUCTION = "Change the rain to light snow. Keep everything else the same."
status, refined = run(
    "qwen refine", "refine", {"prompt": cold.get("prompt", ""), "instruction": INSTRUCTION, "target_model": TARGET}
)
check("refine: 200 and a prompt", status == 200 and refined.get("prompt"), status)
check("refine: the change is made", "snow" in refined.get("prompt", "").lower())
before = {line.strip() for line in cold.get("prompt", "").splitlines() if line.strip()}
after = {line.strip() for line in refined.get("prompt", "").splitlines() if line.strip()}
kept = len(before & after) / max(1, len(before))
# Refine reads Enhance's answer, so its own dialogue is the reference, whatever language Enhance wrote.
spoken = re.findall(r"<d>.*?</d>", cold.get("prompt", ""))
check(
    "refine: the dialogue is kept word for word",
    bool(spoken) and all(line in refined.get("prompt", "") for line in spoken),
    spoken,
)
print(f"  refine kept {kept:.0%} of the lines word for word", flush=True)

photo = picture()
status, refused = run(
    "qwen picture refused",
    "enhance",
    {"prompt": "A person walks through this door.", "target_model": TARGET, "images": [photo]},
)
check("modality: the text model refuses a picture with 400", status == 400, refused.get("error"))
check("modality: the refusal names a model that reads pictures", VISION_MODEL in refused.get("error", ""))

status, selected, switch_seconds = call("POST", "/prompts/model", {"model": VISION_MODEL})
check("switch: the vision model", status == 200 and selected.get("selected") == VISION_MODEL, f"{switch_seconds:.3f}s")
loaded = {model["id"]: model["loaded"] for model in selected.get("models", [])}
check("switch: the text model is freed", loaded.get(TEXT_MODEL) is False, loaded)

status, gemma_cold = run(
    "gemma enhance t2va #1", "enhance", {"prompt": REQUEST, "target_model": TARGET, "duration_seconds": 8}
)
check(
    "switch: the vision model's first request is a cold start", status == 200 and gemma_cold.get("cold_start") is True
)
status, gemma_warm = run(
    "gemma enhance t2va #2", "enhance", {"prompt": WARM_REQUESTS[2], "target_model": TARGET, "duration_seconds": 8}
)
check("switch: then a warm start", status == 200 and gemma_warm.get("cold_start") is False)

status, ref = run(
    "gemma enhance ref2va 1 picture",
    "enhance",
    {"prompt": "A person walks through this door.", "target_model": TARGET, "images": [photo], "duration_seconds": 6},
)
check("multimodal: Ref2VA with a picture answers 200", status == 200, ref.get("error"))
check("multimodal: the mode is picked from the picture", ref.get("target_mode") == "ref2va")
text = ref.get("prompt", "").lower()
check("multimodal: the prompt names what only the picture shows", "elevator" in text or "lift" in text, text[:160])
check("multimodal: Ref2VA keeps its guide's sections", "subject_definitions" in text and "retention_analysis" in text)
check("multimodal: the picture keeps its label", "<picture 1>" in text)

status, i2va = run(
    "gemma enhance i2va 1 picture",
    "enhance",
    {
        "prompt": "The doors close slowly and the elevator hums.",
        "target_model": TARGET,
        "target_mode": "i2va",
        "images": [photo],
        "duration_seconds": 6,
    },
)
check("multimodal: I2VA with a first frame answers 200", status == 200, i2va.get("error"))
check("multimodal: I2VA starts with the first-frame instruction", "0.00 seconds" in i2va.get("prompt", ""))

status, t2va_pic = run(
    "gemma t2va picture refused",
    "enhance",
    {"prompt": REQUEST, "target_model": TARGET, "target_mode": "t2va", "images": [photo]},
)
check("modality: T2VA refuses a picture even on the vision model", status == 400, t2va_pic.get("error"))

status, gemma_refined = run(
    "gemma refine",
    "refine",
    {"prompt": gemma_cold.get("prompt", ""), "instruction": INSTRUCTION, "target_model": TARGET},
)
check("refine on the vision model: 200", status == 200 and "snow" in gemma_refined.get("prompt", "").lower(), status)

passed = sum(results)
print(f"\n{passed}/{len(results)} checks passed", flush=True)
if REPORT is not None:
    REPORT.write_text(json.dumps({"checks": [passed, len(results)], "runs": runs}, indent=2, ensure_ascii=False))
sys.exit(0 if all(results) else 1)
