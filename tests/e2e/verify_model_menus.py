"""Check the model menus, the mode order and the ratio chips read alike on every model.

uv run --with playwright python tests/e2e/verify_model_menus.py <port>
Run against a fresh `uv run studio --stub --all-backends --port <port>`. It switches the
Image model to FLUX3 and back to Qwen-Image-2.1-Turbo, the model the stub opens on.
"""

import json
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from studio.l1_entities.model_asset import ModelAsset
from studio.l4_frameworks_and_drivers.model_readiness_gateway import UNFINISHED, FileModelReadinessGateway

URL = "http://127.0.0.1:" + sys.argv[1]
TURBO = "Qwen-Image-2.1-Turbo"
IMAGE_ORDER = [
    "Qwen-Image-2.1",
    TURBO,
    "Qwen-Image-2.1-viggle-turbo",
    "FLUX.2 klein 9B",
    "FLUX3 Image Klein",
    "Krea 2 Turbo",
    "MiniMax H3-Image",
]
VOICE_ORDER = ["AuK", "AuK Flash", "Drama-3"]
VIDEO_MODES = ["generate", "edit", "extend", "video_to_audio"]
RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4"]
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else " " + repr(detail)), flush=True)
    if not condition:
        failures.append(name)


def menu_rows(page):
    page.click("#backend-toggle")
    page.wait_for_selector("#backend-menu [role=menuitemradio]")
    rows = page.locator("#backend-menu [role=menuitemradio]")
    found = [
        {"name": rows.nth(index).get_attribute("aria-label"), "text": rows.nth(index).inner_text()}
        for index in range(rows.count())
    ]
    page.keyboard.press("Escape")
    return found


def pick_model(page, name):
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.textContent.trim() === name",
        arg=name,
        timeout=60000,
    )


def readiness_labels():
    """The labels the server's own readiness gateway writes, read off a scratch folder.

    A missing file reads as its bare label. A pack on disk that is out of date, an engine
    environment uv has not built, a pack a run refused and an unfinished prepare each read
    otherwise, and none of them is a download the first run makes."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for name in ("pack", "rewriter"):
            (root / name).mkdir()
            (root / name / "pack.json").write_text('{"mflux": "old"}', encoding="utf-8")
        (root / "child.py").write_text("", encoding="utf-8")
        expected = lambda: {"mflux": "new"}  # noqa: E731
        bundles = {
            "weights": (ModelAsset("Weights", str(root / "absent")),),
            "pack": (ModelAsset("Pack", str(root / "pack"), "pack", expected=expected),),
            "rewriter": (ModelAsset("Generate rewriter pack", str(root / "rewriter"), "pack", expected=expected),),
            "engine": (ModelAsset("Engine", str(root / "child.py"), "environment"),),
        }
        gateway = FileModelReadinessGateway(bundles, root / "hub", environment_gap=lambda *_: "not built")
        gateway.mark_unprepared("pack")
        gateway.mark_unfinished("engine")
        return {backend: list(gateway.readiness(backend).missing) for backend in bundles}


LABELS = readiness_labels()
assert LABELS["engine"] == ["Engine (not built)", UNFINISHED], LABELS
assert LABELS["rewriter"][0].startswith("Generate rewriter pack out of date ("), LABELS
MISSING = {
    # No files at all.
    "flux_2_klein": LABELS["weights"],
    # A pack on disk that is out of date, once by its manifest and once by a refused run.
    "krea_2": LABELS["pack"],
    # The CUDA Turbo rewriter pack names its mode before "pack out of date".
    "qwen_image_2_1": LABELS["rewriter"],
    # Weights on disk, an engine environment uv has not built yet.
    "minimax_h3_image": LABELS["engine"],
    # An environment to build and a file to download: the download wins.
    "viggle_turbo": LABELS["engine"] + LABELS["weights"],
}
NOT_DOWNLOADED = {"FLUX.2 klein 9B", "Qwen-Image-2.1-viggle-turbo"}
answer_list = {"fail": False}


def mark_missing(route):
    """The stub holds every model's files, so the listing takes the gateway's own labels."""
    if answer_list["fail"]:
        route.fulfill(status=500, body="down")
        return
    listing = route.fetch().json()
    for model in listing["models"]:
        if model["workspace"] == "image" and model["id"] in MISSING:
            model.update(state="missing", missing=MISSING[model["id"]])
    route.fulfill(json=listing)


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.route("**/api/v1/models", mark_missing)

    page.goto(URL + "/old?workspace=image")
    page.wait_for_function("document.querySelector('#backend-toggle')?.getAttribute('aria-busy') === 'false'")
    # The menu redraws when the model list arrives; a page that never marks a model times out here.
    try:
        page.wait_for_function(
            "[...document.querySelectorAll('#backend-menu [role=menuitemradio]')]"
            ".some(row => row.textContent.includes('Not downloaded'))",
            timeout=10000,
        )
    except PlaywrightTimeout:
        print("no row read Not downloaded within 10 s", flush=True)
    rows = menu_rows(page)
    check("SH-10 the image menu keeps each family together", [row["name"] for row in rows] == IMAGE_ORDER, rows)
    check("SH-11 no menu row ends on the engine", not [row for row in rows if "Runs on" in row["text"]], rows)
    marked = {row["name"] for row in rows if "Not downloaded" in row["text"]}
    check("SH-11 only a model with a file to download reads Not downloaded", marked == NOT_DOWNLOADED, marked)

    answer_list["fail"] = True
    page.evaluate("document.getElementById('model-download').refresh()")
    page.wait_for_timeout(600)
    rows = menu_rows(page)
    marked = {row["name"] for row in rows if "Not downloaded" in row["text"]}
    check("SH-11 a failed read of the model list drops the old marks", not marked, marked)
    answer_list["fail"] = False

    pick_model(page, "FLUX3 Image Klein")
    page.wait_for_selector("#size-chips .chip")
    ratios = page.eval_on_selector_all("#size-chips .chip", "chips => chips.map(chip => chip.dataset.ratio)")
    check("IMG-12 FLUX3 orders its ratio chips like every other model", ratios == RATIOS, ratios)
    pick_model(page, TURBO)
    ratios = page.eval_on_selector_all("#size-chips .chip", "chips => chips.map(chip => chip.dataset.ratio)")
    check("IMG-12 Turbo keeps the same order", ratios == [*RATIOS, "3:2", "2:3"], ratios)

    page.goto(URL + "/old?workspace=video")
    page.wait_for_selector("#video-modes input")
    modes = page.eval_on_selector_all("#video-modes input", "inputs => inputs.map(input => input.value)")
    check("SH-12 H3 Flash lists Edit second, as on Spark", modes == VIDEO_MODES, modes)

    page.goto(URL + "/old?workspace=voice")
    page.wait_for_selector('input[name="voice-mode"]')
    rows = menu_rows(page)
    check("SH-10 the voice menu puts the full AuK first", [row["name"] for row in rows] == VOICE_ORDER, rows)
    modes = page.eval_on_selector_all('input[name="voice-mode"]', "inputs => inputs.map(input => input.value)")
    check("AU-15 AuK lists the text-only mode first", modes == ["design", "clone", "edit"], modes)
    check("SH-23 AuK opens on its first tab", page.locator('input[name="voice-mode"]').first.is_checked())
    page.locator('label[for="voice-mode-clone"]').click()
    page.fill("#voice-text", "A reset probe")
    page.wait_for_timeout(400)
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.wait_for_timeout(400)
    check("AU-15 a reset returns AuK to the mode it opened on", page.locator("#voice-mode-design").is_checked())
    # A model may open on a mode other than its first tab; the reset follows the record.
    page.evaluate(
        "() => { const studio = document.getElementById('voice-studio');"
        " studio.capabilities = {...studio.capabilities, default_mode: 'clone'}; }"
    )
    page.fill("#voice-text", "A second reset probe")
    page.wait_for_timeout(400)
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.wait_for_timeout(400)
    check("AU-15 a reset returns to the record's default mode", page.locator("#voice-mode-clone").is_checked())

    note = page.evaluate("() => document.getElementById('voice-studio').capabilities?.loading?.note || ''")
    check("AU-06 the Mac AuK Flash names its own download, not the CUDA 18 GB", "18 GB" not in note and note, note)
    page.goto(URL + "/old?workspace=voice&lang=zh-TW")
    page.wait_for_selector('input[name="voice-mode"]')
    note = page.evaluate("() => document.getElementById('voice-studio').capabilities?.loading?.note || ''")
    check("AU-06 the note reads in Chinese, for this build", "快取" in note and "18 GB" not in note, note)
    page.goto(URL + "/old?workspace=voice&lang=en")
    page.wait_for_selector('input[name="voice-mode"]')

    check("no page errors", not errors, errors)
    browser.close()

print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
