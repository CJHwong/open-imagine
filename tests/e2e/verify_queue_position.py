"""Every waiting surface names the position the API already reports.

Usage: uv run --with playwright python tests/e2e/verify_queue_position.py <port>

The server reports `queue_position` on a queued operation. This checks the three
places the page shows it: the model download, an image batch and a video run.
The queued records are mocked, so no second GPU job has to hold the slot.
"""

import json
import sys
import urllib.request

from playwright.sync_api import expect, sync_playwright

URL = f"http://127.0.0.1:{sys.argv[1]}"
with urllib.request.urlopen(URL + "/api/v1/studio") as answer:
    studio = json.load(answer)
ACTIVE_IMAGE = studio["image"]["active"]


def fulfill(route, body):
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    readiness = {"missing": True}

    def models(route):
        missing = readiness["missing"]
        fulfill(
            route,
            {
                "models": [
                    {
                        "id": ACTIVE_IMAGE,
                        "workspace": "image",
                        "name": "Queue test model",
                        "state": "missing" if missing else "ready",
                        "bytes": 0,
                        "missing": ["Weights"] if missing else [],
                    }
                ]
            },
        )

    page.route("**/api/v1/models", models)
    page.route(
        "**/api/v1/operations",
        lambda route: fulfill(route, {"id": "queue-prepare"}) if route.request.method == "POST" else route.continue_(),
    )
    page.route(
        "**/api/v1/operations/queue-prepare",
        lambda route: fulfill(
            route,
            {
                "id": "queue-prepare",
                "kind": "prepare",
                "status": "queued",
                "queue_position": 2,
                "started_at": 0,
                "progress": {"stage": "queued"},
            },
        ),
    )
    page.goto(URL + "/?workspace=image")
    page.wait_for_function('typeof kept !== "undefined" && Boolean(kept)')

    button = page.locator("#model-download-button")
    expect(button).to_be_visible()
    button.click()
    expect(button.locator(".main")).to_contain_text("position 2", timeout=10000)
    print("PASS a queued model download names its position", flush=True)

    readiness["missing"] = False
    page.wait_for_function("!document.body.hasAttribute('data-model-missing')", timeout=10000)

    def queued_state(route):
        response = route.fetch()
        state = response.json()
        state["active"] = None
        state["busy"] = False
        state["operations"] = [
            {
                "id": "queue-batch",
                "kind": "image",
                "workspace": "image",
                "mode": "generate",
                "status": "queued",
                "queue_position": 4,
                "started_at": 0,
                "finished_at": None,
                "backend": ACTIVE_IMAGE,
                "model": "Queue test model",
                "width": 512,
                "height": 512,
                "settings": {"seed": "1"},
                "progress": {"running": False, "stage": "queued", "step": 0, "total": 0},
            }
        ]
        route.fulfill(response=response, json=state)

    page.route("**/api/v1/state*", queued_state)
    page.route("**/image/operations", lambda route: fulfill(route, {"id": "queue-batch"}))
    page.locator("#prompt").fill("A queue position test")
    page.locator("#count-toggle").click()
    page.locator("#count-menu button").nth(1).click()
    page.locator("#go").click()
    expect(page.locator("#strip-note")).to_contain_text("position 4", timeout=15000)
    print("PASS a queued image batch names its position in the strip", flush=True)

    page.evaluate("stage.openRunDetails()")
    image_sheet = page.get_by_text("Queue position", exact=True)
    expect(image_sheet).to_be_visible()
    expect(page.get_by_text("Queued", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(image_sheet).to_have_count(0)
    print("PASS a queued image run names its position in the run sheet", flush=True)

    page.wait_for_function('typeof videoStudio !== "undefined" && Boolean(videoStudio)')
    page.evaluate("videoStudio.setQueued(3)")
    expect(page.locator("#video-render-status strong")).to_contain_text("position 3")
    page.evaluate("videoStudio.openRunDetails()")
    sheet = page.get_by_text("Queue position", exact=True)
    expect(sheet).to_be_visible()
    expect(page.get_by_text("Queued", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(sheet).to_have_count(0)
    print("PASS a queued video run names its position in the run sheet", flush=True)

    page.evaluate("videoStudio.setGenerationProgress(null, 0)")
    expect(page.locator("#video-render-status")).to_have_count(0)
    assert not errors, errors
    browser.close()
