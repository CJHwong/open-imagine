# ruff: noqa: RUF001
"""The run-time figure beside the voice button, for AuK at an automatic length.

AuK fits its speech into a length it computes from the script: Han characters and English
words at their own rates. The page reads those rates from the capability record, so an
automatic Design or Clone shows a figure, and a Chinese script reads longer than an English
one of the same character count. No model, no GPU.

    uv run --with playwright python tests/e2e/verify_voice_automatic_estimate.py
"""

import json
import math
import threading
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from studio.l1_entities.voice_capabilities import SpeechRate
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import estimate_seconds
from studio.l4_frameworks_and_drivers.config import load_config
from studio.l4_frameworks_and_drivers.main import IMAGE_BACKEND_FACTORIES, create_studio

VOICE = "A calm woman in her thirties, clear and warm, at a steady pace."
ENGLISH = (
    "The morning train leaves from platform three at seven. Please keep your ticket ready. "
    "Coffee and tea are served in the second carriage, and the journey takes two hours."
)
CHINESE = "今天早上的列車將從三號月台出發，請準備好您的車票。第二節車廂提供咖啡和茶，前往海邊的車程大約兩個小時。" * 5


@contextmanager
def stub():
    config = load_config(
        Path(__file__).resolve().parents[2] / "studio.toml",
        backend="qwen_image_2_1",
        visible=tuple(IMAGE_BACKEND_FACTORIES),
    )
    studio = create_studio(config, stub=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        studio.shutdown()
        thread.join()


def spell(seconds):
    """The page's own rounding, from lib/time-format.js."""
    if seconds < 90:
        return str(max(5, math.floor(seconds / 5 + 0.5) * 5)) + " s"
    minutes = int(seconds // 60)
    rest = math.floor((seconds % 60) / 15 + 0.5) * 15
    if rest and rest < 60:
        return str(minutes) + " min " + str(rest) + " s"
    return str(minutes + (1 if rest else 0)) + " min"


def served_design_estimate(base):
    """The Design estimate this studio publishes: MLX or CUDA, whichever the host built."""
    with urllib.request.urlopen(base + "/api/v1/voice/capabilities") as reply:
        record = json.load(reply)
    assert record["backend_id"] == "auk_flash", record["backend_id"]
    return next(mode["estimate"] for mode in record["modes"] if mode["id"] == "design")


def about(estimate, audio_seconds, takes=1):
    return "about " + spell(takes * (estimate["overhead"] + estimate["rtf"] * audio_seconds))


checks = []


def check(label, value, detail=""):
    assert value, label + (" " + str(detail) if detail else "")
    checks.append(label)
    print("PASS", label, ("(" + str(detail) + ")") if detail else "", flush=True)


def caption(page):
    page.wait_for_timeout(400)
    return page.inner_text("#voice-go-sub").strip()


with stub() as base, sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="en-US").new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    estimate = served_design_estimate(base)
    rate = SpeechRate(**estimate["speech_rate"])
    check(
        "the published rate is the engine's own length rule",
        all(rate.seconds(text) == estimate_seconds(text) for text in (ENGLISH, CHINESE, "Hi")),
    )
    page.goto(base + "/old?workspace=voice")
    page.wait_for_selector("#voice-text")
    page.fill("#voice-description", VOICE)

    page.fill("#voice-text", ENGLISH)
    figure = caption(page)
    check("an automatic English design shows its figure", figure == about(estimate, rate.seconds(ENGLISH)), figure)

    english = figure
    page.fill("#voice-text", CHINESE)
    figure = caption(page)
    check(
        "an automatic Chinese design reads Han at its own rate",
        figure == about(estimate, rate.seconds(CHINESE)),
        figure,
    )
    check("the two languages read apart, as the engine sizes them", figure != english, (english, figure))
    page.click("details.voice-advanced > summary")
    page.fill("#voice-seconds", "60")
    figure = caption(page)
    check("a chosen length wins over the script", figure == about(estimate, 60), figure)

    page.fill("#voice-seconds", "0")
    page.select_option("#voice-count", "2")
    figure = caption(page)
    check(
        "two automatic takes cost twice one", figure.endswith(about(estimate, rate.seconds(CHINESE), takes=2)), figure
    )

    check("no page errors", not errors, errors)
    browser.close()

print(len(checks), "checks passed")
