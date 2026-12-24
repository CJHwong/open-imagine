"""Check when Music streams live, and that the song takes over at the stream position.

uv run --with playwright python tests/e2e/verify_music_streaming.py <port>
The server must run with --stub. The check uses a 2 s fixture so the handoff lands mid-song.
"""

import base64
import io
import json
import math
import struct
import sys
import time
import wave

from playwright.sync_api import sync_playwright

RATE = 48000
DURATION = 2.0
CHUNK_FRAMES = 9600


def fixtures():
    frames = int(RATE * DURATION)
    out = io.BytesIO()
    with wave.open(out, "wb") as track:
        track.setparams((2, 2, RATE, frames, "NONE", "not compressed"))
        samples = b"".join(
            struct.pack("<hh", int(4000 * math.sin(i * 0.05)), int(4000 * math.sin(i * 0.05))) for i in range(frames)
        )
        track.writeframes(samples)
    pcm = base64.b64encode(bytes(CHUNK_FRAMES * 4)).decode()
    lines = [
        json.dumps(
            {
                "type": "audio",
                "start": index * CHUNK_FRAMES,
                "end": (index + 1) * CHUNK_FRAMES,
                "sample_rate": RATE,
                "format": "s16le",
                "pcm": pcm,
            }
        )
        for index in range(frames // CHUNK_FRAMES)
    ]
    lines.append(json.dumps({"type": "end", "status": "succeeded"}))
    return out.getvalue(), ("\n".join(lines) + "\n").encode()


INIT = """
localStorage.setItem('studio-keep', 'off');
window.__plays = [];
document.addEventListener('play', function (event) {
  if (!(event.target instanceof HTMLAudioElement)) return;
  const studio = document.querySelector('music-studio');
  const preview = studio && studio.livePreview;
  window.__plays.push({time: event.target.currentTime, live: preview?.id || null,
    livePosition: preview && studio.livePosition ? studio.livePosition(preview) : null});
}, true);
document.addEventListener('playing', function (event) {
  if (!(event.target instanceof HTMLAudioElement)) return;
  const audio = event.target;
  setTimeout(function () {
    const studio = document.querySelector('music-studio');
    window.__playing = {time: audio.currentTime, live: studio?.livePreview?.id || null};
  }, 0);
}, true);
"""


def open_page(browser, base, wav, stream, autoplay):
    context = browser.new_context()
    context.add_init_script(INIT + f"localStorage.setItem('studio-autoplay', '{autoplay}');")
    page = context.new_page()
    errors = []
    streams = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: streams.append(request.url) if request.url.endswith("/stream") else None)
    page.route(
        "**/api/v1/operations/*/stream",
        lambda route: route.fulfill(status=200, content_type="application/x-ndjson", body=stream),
    )
    page.route(
        "**/api/v1/operations/*/result", lambda route: route.fulfill(status=200, content_type="audio/wav", body=wav)
    )
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities?.streaming)")
    return context, page, errors, streams


def verify_off(browser, base, wav, stream):
    context, page, errors, streams = open_page(browser, base, wav, stream, "off")
    try:
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-generate").click()
        page.wait_for_selector(".music-song", timeout=10000)
        page.wait_for_timeout(500)
        state = page.evaluate("""() => {
          const studio = document.querySelector('music-studio');
          const audio = document.querySelector('.music-song audio');
          return {live: studio.livePreview?.id || null, paused: audio.paused,
            current: audio.currentTime, plays: window.__plays.length};
        }""")
        assert state == {"live": None, "paused": True, "current": 0, "plays": 0}, state
        assert not streams, streams
        assert not errors, errors
        print("PASS autoplay off keeps streaming silent")
    finally:
        context.close()


def verify_on(browser, base, wav, stream):
    context, page, errors, streams = open_page(browser, base, wav, stream, "on")
    try:
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-generate").click()
        page.wait_for_function(
            "document.querySelector('music-studio').livePreview?.segments?.length >= 5", timeout=5000
        )
        page.wait_for_function("Boolean(window.__playing)", timeout=10000)
        page.wait_for_timeout(150)
        state = page.evaluate("""() => {
          const studio = document.querySelector('music-studio');
          const audio = document.querySelector('.music-song audio');
          return {live: studio.livePreview?.id || null, paused: audio.paused, ended: audio.ended,
            current: audio.currentTime, duration: audio.duration,
            plays: window.__plays, playing: window.__playing};
        }""")
        first = state["plays"][0]
        assert first["live"], "The preview must be playing when the song starts"
        assert first["time"] > 0.35, first
        assert first["livePosition"] > 0.35, first
        assert abs(first["time"] - first["livePosition"]) < 0.25, first
        assert state["live"] is None, "The preview must stop after the song starts"
        assert not state["paused"] and not state["ended"] and state["current"] > first["time"], state
        assert abs(state["duration"] - DURATION) < 0.05, state
        assert state["playing"]["live"] is None, state["playing"]
        assert streams, "Autoplay on must fetch the music stream"
        assert not errors, errors
        print("PASS autoplay on streams live and hands the song over at the same position")
    finally:
        context.close()


def verify_toggle_off(browser, base, wav, stream):
    context, page, errors, _ = open_page(browser, base, wav, stream, "on")
    try:
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-generate").click()
        page.wait_for_function(
            "document.querySelector('music-studio').livePreview?.segments?.length >= 5", timeout=5000
        )
        page.locator("#theme-toggle").click()
        page.locator("#settings-tab-library").click()
        page.locator("#autoplay-toggle").click()
        page.wait_for_function("!document.querySelector('music-studio').livePreview", timeout=5000)
        page.wait_for_selector(".music-song", timeout=10000)
        assert not errors, errors
        print("PASS turning autoplay off stops the live stream")
    finally:
        context.close()


def main():
    base = f"http://127.0.0.1:{int(sys.argv[1])}"
    wav, stream = fixtures()
    with sync_playwright() as playwright:
        request = playwright.request.new_context(base_url=base)
        previous = request.get("/api/v1/state").json()["studio"]["music"]["active"]
        assert request.post("/music/backend", form={"backend": "ace_music_v1_flash"}).ok
        browser = playwright.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        try:
            verify_off(browser, base, wav, stream)
            verify_on(browser, base, wav, stream)
            verify_toggle_off(browser, base, wav, stream)
        finally:
            browser.close()
            restore = request.post("/music/backend", form={"backend": previous})
            assert restore.ok and not restore.text().strip(), restore.text()
            for _ in range(40):
                if request.get("/api/v1/state").json()["studio"]["music"]["active"] == previous:
                    break
                time.sleep(0.05)
            request.dispose()


if __name__ == "__main__":
    main()
