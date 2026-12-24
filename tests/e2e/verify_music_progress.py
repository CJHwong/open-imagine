"""Music progress follows each phase; image progress remains monotonic.

Run against a fresh all-backends stub. No model is loaded.
"""

import sys
import time

from playwright.sync_api import expect, sync_playwright

base = f"http://127.0.0.1:{int(sys.argv[1])}"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    state = page.request.get(base + "/api/v1/state").json()
    operation = {
        "id": "music-progress",
        "kind": "music",
        "workspace": "music",
        "status": "running",
        "mode": "cover",
        "model": "YuE2",
        "started_at": time.time(),
        "settings": {},
        "progress": {"stage": "running", "step": 1, "total": 1},
    }
    page.route("**/api/v1/state*", lambda route: route.fulfill(json={**state, "active": operation}))
    page.goto(base + "/old?workspace=music")
    percent = page.locator("#shared-operation-percent")
    detail = page.locator(".music-generation-detail")
    label = page.locator("#shared-operation-label")
    expect(detail).to_contain_text("Current stage · Step 1 / 1")
    expect(label).to_have_text("Generating music")
    expect(percent).to_have_text("")
    expect(page.locator(".music-generation progress:indeterminate")).to_be_visible()
    operation["progress"] = {"stage": "running", "step": 16, "total": 0}
    expect(detail).to_contain_text("16 tokens generated")
    operation["progress"] = {"stage": "running", "step": 1, "total": 32}
    expect(detail).to_contain_text("Current stage · Step 1 / 32")
    expect(percent).to_have_text("")
    operation["progress"] = {"stage": "running", "step": 16, "total": 32}
    expect(detail).to_contain_text("Current stage · Step 16 / 32")
    expect(percent).to_have_text("")
    operation["batch_total"] = 2
    operation["batch_index"] = 2
    operation["progress"] = {"stage": "preparing", "step": 0, "total": 0}
    expect(label).to_have_text("Loading model")
    expect(percent).to_have_text("")
    operation["progress"] = {"stage": "running", "step": 1, "total": 8}
    expect(detail).to_contain_text("Current stage · Step 1 / 8")
    expect(percent).to_have_text("")
    operation.update(id="image-progress", kind="image", workspace="image", mode="edit")
    operation["progress"] = {"stage": "running", "step": 6, "total": 8}
    expect(percent).to_have_text("75%")
    operation["progress"] = {"stage": "running", "step": 1, "total": 8}
    # Observe the next snapshot before checking the percentage.
    operation["model"] = "Next image item"
    expect(page.locator("#shared-operation-detail")).to_contain_text("Next image item")
    expect(percent).to_have_text("75%")
    video = page.locator("#video-studio")
    assert video.evaluate("node => node.generationProgressDetails({step: 1, total: 6}).percent") == 16
    assert video.evaluate("node => node.generationProgressDetails({step: 6, total: 6}).percent") == 99
    browser.close()
print("PASS Music phase progress, unknown token length, cover synthesis, batch reset, and monotonic image progress")
