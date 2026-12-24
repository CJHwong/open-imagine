"""Check that the Image Help lists only what the model on screen offers (SH-15).

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_image_guide.py <port>

The Video and Voice Help already follow the model. The Image Help listed every row for every
model and hedged each one with "If available". Krea 2 Turbo only generates, with no Look and no
region marking; Qwen-Image-2.1 edits, marks regions and offers Looks.
"""

import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:" + sys.argv[1]
HEDGES = (
    "If this model offers",
    "If the model supports",
    "When the brush is available",
    "If Edit is available",
    "If Look is available",
)
CASES = [
    (
        "krea_2",
        "Krea 2 Turbo",
        {"Generate"},
        {"Generate or Edit", "Look", "Choose an optional Look", "Mark a region", "The brush", "The wait"},
    ),
    (
        "qwen_image_2_1",
        "Qwen-Image-2.1",
        {
            "Generate or Edit",
            "Look",
            "Choose an optional Look",
            "Mark a region",
            "What to change",
            "The brush",
            "The wait",
        },
        {"Generate"},
    ),
]
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


def help_for(page, model_id, label):
    page.locator("#backend-toggle").click()
    page.get_by_role("menuitemradio", name=label, exact=True).click()
    page.wait_for_function("(id) => STUDIO.backend.id === id", arg=model_id)
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.locator("#guide-toggle").click()
    sheet = page.locator("#guide-sheet")
    sheet.wait_for(state="visible")
    entries = set(sheet.locator("dt").all_inner_texts()) | set(sheet.locator(".guide-steps strong").all_inner_texts())
    texts = sheet.locator("dd").all_inner_texts() + sheet.locator(".guide-steps p").all_inner_texts()
    page.keyboard.press("Escape")
    return entries, texts


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL + "/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    offered = {model["id"] for model in page.request.get(URL + "/api/v1/studio").json()["image"]["backends"]}
    check("the server offers both models", {"krea_2", "qwen_image_2_1"} <= offered, sorted(offered))
    for model_id, label, present, absent in CASES:
        if model_id not in offered:
            continue
        entries, texts = help_for(page, model_id, label)
        check(f"{label}: the Help lists what the model offers", present <= entries, sorted(entries))
        check(f"{label}: the Help leaves out what it does not", not (absent & entries), sorted(absent & entries))
        hedged = [text for text in texts if text.startswith(HEDGES)]
        check(f"{label}: no row hedges with 'if available'", not hedged, hedged)
    check("no page raised an error", not errors, errors)
    browser.close()

print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
