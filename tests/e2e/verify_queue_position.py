"""Every waiting surface names the position the API already reports.

Usage: uv run --with playwright python tests/e2e/verify_queue_position.py <port>

The server reports `queue_position` on a queued operation. This checks every
surface that shows it: the model download, an image batch, a video run and a
voice run, plus the cancel each waiting batch offers. The queued records are
mocked, so no second GPU job has to hold the slot.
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

    image_batch = {"queued": True}

    def queued_state(route):
        response = route.fetch()
        state = response.json()
        state["active"] = None
        state["busy"] = False
        operations = [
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
        state["operations"] = operations if image_batch["queued"] else []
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

    image_cancel = {"calls": 0}

    def cancel_image(route):
        image_cancel["calls"] += 1
        image_batch["queued"] = False
        route.fulfill(status=204)

    page.route("**/api/v1/operations/queue-batch/cancel", cancel_image)
    expect(page.locator("#cancel-queued")).to_be_visible()
    page.evaluate("() => { const button = document.getElementById('cancel-queued'); button.click(); button.click(); }")
    expect(page.locator("#strip-note")).not_to_contain_text("position 4", timeout=10000)
    assert not image_batch["queued"], "the queued image cancel route was not called"
    assert image_cancel["calls"] == 1, "a second press sent a second cancel"
    print("PASS a queued image batch can be cancelled from the strip", flush=True)

    page.goto(URL + "/?workspace=video")
    page.wait_for_function('typeof videoStudio !== "undefined" && Boolean(videoStudio)')
    page.evaluate("setPane('preview')")
    video_cancel = {"called": False}

    def cancel_video(route):
        video_cancel["called"] = True
        route.fulfill(status=204)

    page.route("**/api/v1/operations/queue-video/cancel", cancel_video)
    page.evaluate("videoStudio.setQueued(3, 'queue-video')")
    expect(page.locator("#video-render-status strong")).to_contain_text("position 3")
    page.evaluate("videoStudio.openRunDetails()")
    sheet = page.get_by_text("Queue position", exact=True)
    expect(sheet).to_be_visible()
    expect(page.get_by_text("Queued", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(sheet).to_have_count(0)
    print("PASS a queued video run names its position in the run sheet", flush=True)

    page.locator("#video-render-status .video-queue-cancel").click()
    expect(page.locator("#video-render-status .video-queue-cancel")).to_have_text("Stopping…")
    assert video_cancel["called"], "the queued video cancel route was not called"
    print("PASS a queued video run can be cancelled from the placeholder", flush=True)
    page.evaluate("videoStudio.setGenerationProgress(null, 0)")
    expect(page.locator("#video-render-status")).to_have_count(0)

    page.goto(URL + "/?workspace=voice")
    page.wait_for_function(
        "() => typeof voiceStudio !== 'undefined' && Boolean(voiceStudio) && voiceStudio.ready",
        timeout=30000,
    )
    voice = {"status": "queued", "polls": 0}

    def voice_operation(route):
        voice["polls"] += 1
        if voice["status"] == "queued":
            body = {
                "id": "queue-voice",
                "kind": "voice",
                "status": "queued",
                "queue_position": 5,
                "started_at": 0,
                "finished_at": None,
                "progress": {},
            }
        elif voice["status"] == "running":
            body = {
                "id": "queue-voice",
                "kind": "voice",
                "status": "running",
                "started_at": 0,
                "finished_at": None,
                "progress": {"stage": "generating", "step": 1, "total": 2},
            }
        else:
            body = {
                "id": "queue-voice",
                "kind": "voice",
                "status": "succeeded",
                "started_at": 0,
                "finished_at": 1,
                "progress": {"stage": "generating", "step": 2, "total": 2},
            }
        fulfill(route, body)

    page.route("**/api/v1/operations/queue-voice", voice_operation)
    page.evaluate("""() => {
      window.__voiceDone = false;
      voiceStudio.showGeneration = true;
      voiceStudio.busy = true;
      voiceStudio.followOperation('queue-voice').finally(() => { window.__voiceDone = true; });
    }""")
    label = page.locator("#voice-generation .voice-generation-status strong")
    expect(label).to_contain_text("position 5", timeout=10000)
    print("PASS a queued voice run names its position and keeps following", flush=True)
    polls_before = voice["polls"]
    voice["status"] = "running"
    page.wait_for_timeout(900)
    assert voice["polls"] > polls_before, "the voice poll stopped at queued"
    expect(label).not_to_contain_text("position 5")
    print("PASS a queued voice run keeps polling after its turn", flush=True)
    voice["status"] = "succeeded"
    page.wait_for_function("window.__voiceDone === true", timeout=10000)
    page.evaluate("voiceStudio.busy = false")
    assert not errors, errors
    browser.close()
