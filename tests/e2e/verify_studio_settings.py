"""App-wide memory settings through real controls and HTTP, using CPU stubs only.

Run: uv run --with playwright python tests/e2e/verify_studio_settings.py
"""

import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from settings_controls import open_settings

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded, MemoryEstimateGateway
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1.capabilities import qwen21_capabilities
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l3_interface_adapters.gateways.stub.image_backend_gateway import StubBackendGateway
from studio.l4_frameworks_and_drivers.json_studio_settings_gateway import JsonStudioSettingsGateway
from studio.l4_frameworks_and_drivers.main import assemble_studio


class FixedEstimate(MemoryEstimateGateway):
    def __init__(self, figure):
        self.figure = figure

    def estimate(self, payload, total_memory_gib):
        return self.figure


class OversizedEstimate(MemoryEstimateGateway):
    def estimate(self, payload, total_memory_gib):
        return 512.0


def serve(path, storage=None, estimates=None):
    settings = JsonStudioSettingsGateway(path, True)
    studio = assemble_studio(
        {"qwen_image_2_1": StubBackendGateway(qwen21_capabilities("CPU"))},
        {"qwen_image_2_1": NoPromptRewriterGateway()},
        "qwen_image_2_1",
        ("qwen_image_2_1",),
        settings=settings,
        model_storage=storage,
        memory_estimates=estimates,
        resource_memory_headroom=lambda: (64 * 1024**3, 64 * 1024**3),
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return studio, server


def memory_line(browser, path, figure, locale):
    """The Memory line the page's own Details show for one run, in one language."""
    studio, server = serve(path, estimates=FixedEstimate(figure))
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale=locale)
    page = context.new_page()
    try:
        page.goto(f"http://127.0.0.1:{server.server_port}/old?lang={locale}")
        page.fill("#prompt", "a pear")
        page.click("#go")
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=20000)
        page.click("#shared-operation-details")
        page.wait_for_selector("#run-sheet", timeout=8000)
        return page.evaluate("""() => [...document.querySelectorAll('#run-sheet dt')]
          .map(term => term.textContent + ': ' + term.nextElementSibling.textContent)""")
    finally:
        context.close()
        server.shutdown()
        server.server_close()
        studio.shutdown()


def verify_bounded_and_measured_lines(browser, scratch):
    bounded_en = memory_line(browser, Path(scratch) / "bounded-en.json", Bounded(10.0), "en")
    assert "Memory: Checked against an estimated bound, not a measured run of this setup" in bounded_en, bounded_en
    bounded_zh = memory_line(browser, Path(scratch) / "bounded-zh.json", Bounded(10.0), "zh-TW")
    assert any("依推估的上限檢查記憶體" in row for row in bounded_zh), bounded_zh
    measured = memory_line(browser, Path(scratch) / "measured.json", 10.0, "en")
    assert not any(row.startswith("Memory:") for row in measured), measured
    print(
        "PASS a bounded run says its figure was an estimated bound, in English and Chinese; a measured run has no line"
    )


def verify_known_estimate(context, path):
    studio, server = serve(path, estimates=OversizedEstimate())
    page = context.new_page()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        page.goto(url + "/old")
        open_settings(page, "generation")
        toggle = page.locator("#require-memory-estimate-toggle")
        expect(toggle).to_have_attribute("aria-checked", "true")
        payload = {"kind": "image", "backend": "qwen_image_2_1", "prompt": "a pear", "steps": 1, "seed": 7}
        denied = context.request.post(url + "/api/v1/images/generate", data=payload)
        assert denied.status == 503 and "Not enough memory" in denied.json()["error"], denied.text()
        toggle.click()
        expect(toggle).to_have_attribute("aria-checked", "false")
        allowed = context.request.post(url + "/api/v1/operations", data=payload)
        assert allowed.status == 202, allowed.text()
        status_url = url + allowed.json()["status_url"]
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            operation = context.request.get(status_url).json()
            if operation["status"] in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(0.1)
        assert operation["status"] == "succeeded", operation
        toggle.click()
        expect(toggle).to_have_attribute("aria-checked", "true")
        denied = context.request.post(url + "/api/v1/images/generate", data=payload)
        assert denied.status == 503 and "Not enough memory" in denied.json()["error"], denied.text()
        print("PASS turning checks off runs an oversized measured request; turning checks on blocks it again")
    finally:
        page.close()
        server.shutdown()
        server.server_close()
        studio.shutdown()


def main():
    errors = []
    with tempfile.TemporaryDirectory(prefix="studio-settings-check-") as scratch, sync_playwright() as playwright:
        path = Path(scratch) / "settings.json"
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="en")
        verify_bounded_and_measured_lines(browser, scratch)
        studio, server = serve(path)
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/old")
            open_settings(page, "generation")
            toggle = page.locator("#require-memory-estimate-toggle")
            expect(toggle).to_be_enabled()
            expect(toggle).to_have_attribute("aria-checked", "true")
            payload = {"kind": "image", "backend": "qwen_image_2_1", "prompt": "a pear", "steps": 1, "seed": 7}
            unchecked = context.request.post(url + "/api/v1/operations", data=payload)
            assert unchecked.status == 202 and unchecked.json()["memory_check"] == "unmeasured", unchecked.text()
            print("PASS strict default runs an unmeasured operation and marks it unchecked")
            status_url = url + unchecked.json()["status_url"]
            for _ in range(200):
                if context.request.get(status_url).json()["status"] not in ("running", "stopping"):
                    break
                time.sleep(0.05)
            page.keyboard.press("Escape")
            # The page's own run carries the studio's answer into its Details.
            page.fill("#prompt", "a pear")
            page.click("#go")
            page.wait_for_selector("#shared-operation-details", state="visible", timeout=20000)
            page.click("#shared-operation-details")
            page.wait_for_selector("#run-sheet", timeout=8000)
            sheet = page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('#run-sheet dt')]
              .map(term => [term.textContent, term.nextElementSibling.textContent]))""")
            assert "unchecked" in sheet.get("Memory", ""), sheet
            print("PASS the page's Details say an unmeasured run went unchecked")
            page.keyboard.press("Escape")
            page.wait_for_function("!document.body.classList.contains('busy')", timeout=60000)
            open_settings(page, "generation")
            toggle.click()
            expect(toggle).to_have_attribute("aria-checked", "false")
            assert context.request.get(url + "/api/v1/settings").json()["require_memory_estimate"] is False
            allowed = context.request.post(url + "/api/v1/operations", data=payload)
            assert allowed.status == 202 and "memory_check" not in allowed.json(), allowed.text()
            print("PASS the real UI toggle changes API admission for another caller")
            # A second page reads the server policy rather than a browser-local preference.
            second = context.new_page()
            second.goto(url + "/old")
            open_settings(second, "generation")
            expect(second.locator("#require-memory-estimate-toggle")).to_have_attribute("aria-checked", "false")
            print("PASS another page sees the app-wide setting")
            # Failed writes must not make the control claim the setting changed.
            second.route(
                "**/api/v1/settings",
                lambda route: (
                    route.fulfill(status=503, json={"error": "test save failure"})
                    if route.request.method == "POST"
                    else route.continue_()
                ),
            )
            second.click("#require-memory-estimate-toggle")
            expect(second.get_by_text("test save failure", exact=False)).to_be_visible()
            expect(second.locator("#require-memory-estimate-toggle")).to_have_attribute("aria-checked", "false")
            print("PASS a failed save leaves the current policy intact")
            second.close()
            page.close()
        except BaseException:
            browser.close()
            raise
        finally:
            server.shutdown()
            server.server_close()
            studio.shutdown()
        studio, server = serve(path)
        try:
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/old")
            open_settings(page, "generation")
            toggle = page.locator("#require-memory-estimate-toggle")
            expect(toggle).to_be_enabled()
            expect(toggle).to_have_attribute("aria-checked", "false")
            toggle.click()
            expect(toggle).to_have_attribute("aria-checked", "true")
            assert JsonStudioSettingsGateway(path).require_memory_estimate() is True
            print("PASS app settings survive a server restart and can be enabled again")
            page.set_viewport_size({"width": 390, "height": 844})
            open_settings(page, "generation")
            toggle.scroll_into_view_if_needed()
            bounds = toggle.bounding_box()
            assert bounds and bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= 390, bounds
            print("PASS the memory control fits a phone-sized viewport")
            assert not errors, errors
        finally:
            server.shutdown()
            server.server_close()
            studio.shutdown()
        try:
            verify_known_estimate(context, path)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
