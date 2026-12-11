"""Check the model menus, the mode order and the ratio chips read alike on every model.

uv run --with playwright python tests/e2e/verify_model_menus.py <port>
Run against a fresh `uv run studio --stub --all-backends --port <port>`. It switches the
Image model to FLUX3 and back to Qwen-Image-2.1-Turbo, the model the stub opens on.
"""

import json
import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright
from settings_controls import open_settings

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
RATIOS = ["1:1", "match", "16:9", "9:16", "4:3", "3:4"]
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


def mark_missing(route):
    """The stub holds every model's files. Two models read missing here: FLUX.2 has no
    files, and Krea 2 has a pack on disk that is only out of date."""
    listing = route.fetch().json()
    for model in listing["models"]:
        if model["id"] == "flux_2_klein":
            model.update(state="missing", bytes=0, missing=["FLUX.2 klein 9B weights"])
        if model["id"] == "krea_2":
            model.update(state="missing", missing=["Pack out of date: built for another mflux"])
    route.fulfill(json=listing)


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.route("**/api/v1/models", mark_missing)

    page.goto(URL + "/?workspace=image")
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
    by_name = {row["name"]: row["text"] for row in rows}
    check("SH-11 a model with no files reads Not downloaded", "Not downloaded" in by_name["FLUX.2 klein 9B"], by_name)
    check("SH-11 a model on disk reads no download note", "Not downloaded" not in by_name[TURBO], by_name)
    check(
        "SH-11 a pack that is only out of date reads no download note",
        "Not downloaded" not in by_name["Krea 2 Turbo"],
        by_name,
    )

    pick_model(page, "FLUX3 Image Klein")
    page.wait_for_selector("#size-chips .chip")
    ratios = page.eval_on_selector_all("#size-chips .chip", "chips => chips.map(chip => chip.dataset.ratio)")
    check("IMG-12 FLUX3 orders its ratio chips like every other model", ratios == RATIOS, ratios)
    pick_model(page, TURBO)
    ratios = page.eval_on_selector_all("#size-chips .chip", "chips => chips.map(chip => chip.dataset.ratio)")
    check("IMG-12 Turbo keeps the same order", ratios[: len(RATIOS)] == RATIOS, ratios)

    page.goto(URL + "/?workspace=video")
    page.wait_for_selector("#video-modes input")
    modes = page.eval_on_selector_all("#video-modes input", "inputs => inputs.map(input => input.value)")
    check("SH-12 H3 Flash lists Edit second, as on Spark", modes == VIDEO_MODES, modes)

    page.goto(URL + "/?workspace=voice")
    page.wait_for_selector('input[name="voice-mode"]')
    rows = menu_rows(page)
    check("SH-10 the voice menu puts the full AuK first", [row["name"] for row in rows] == VOICE_ORDER, rows)
    modes = page.eval_on_selector_all('input[name="voice-mode"]', "inputs => inputs.map(input => input.value)")
    check("AU-15 AuK lists the text-only mode first", modes == ["design", "clone", "edit"], modes)
    check("SH-23 AuK opens on its first tab", page.locator('input[name="voice-mode"]').first.is_checked())
    page.locator('label[for="voice-mode-clone"]').click()
    page.fill("#voice-text", "A reset probe")
    page.wait_for_timeout(400)
    open_settings(page, "generation")
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    check("AU-15 a reset returns AuK to the mode it opened on", page.locator("#voice-mode-design").is_checked())

    check("no page errors", not errors, errors)
    browser.close()

print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
