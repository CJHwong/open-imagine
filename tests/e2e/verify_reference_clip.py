"""Check that a reference clip in Video's References shows a frame, as the source slot does.

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_reference_clip.py <port>

It needs ffmpeg to make a real two-second clip. Before, the tray's clip thumb was a bare
<video> with no poster, so a browser that draws no frame before play showed it blank (V-19).
"""

import contextlib
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


def make_clip():
    clip = Path(tempfile.mkdtemp()) / "street.mp4"
    source = ["-f", "lavfi", "-i", "testsrc=size=256x144:rate=24", "-t", "2", "-pix_fmt", "yuv420p"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *source, str(clip), "-y"], check=True)
    return clip


def poster_of(page):
    return page.evaluate(
        """() => {
          const video = document.querySelector('#video-pictures .video-picture video');
          return video ? video.getAttribute('poster') || '' : null;
        }"""
    )


def clip_case(browser):
    clip = make_clip()
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{BASE}/old?lang=en&workspace=video")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    status = page.evaluate(
        "async () => (await fetch('/video/backend', {method: 'POST', body: new URLSearchParams({backend: 'minimax_h3'})})).status"
    )
    check("the server opens MiniMax H3", status == 200, status)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.locator("#video-media-upload").set_input_files([str(clip)])
    with contextlib.suppress(PlaywrightTimeout):
        page.wait_for_function(
            "() => document.querySelector('#video-pictures .video-picture video')?.getAttribute('poster')",
            timeout=15000,
        )
    poster = poster_of(page)
    check("V-19 a reference clip's thumb carries a frame", bool(poster), poster)
    if poster:
        size = page.evaluate(
            """src => new Promise(resolve => {
              const image = new Image();
              image.onload = () => resolve([image.naturalWidth, image.naturalHeight]);
              image.onerror = () => resolve([0, 0]);
              image.src = src;
            })""",
            poster,
        )
        check("V-19 the frame is a real picture", size[0] > 0 and size[1] > 0, size)
    context.close()


def copied_entry_case(browser):
    """A redraw can copy the tray entry while its frame is still being read, as a sound toggle
    or a stale result does. The frame must still reach the entry with that id."""
    clip = make_clip()
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{BASE}/old?lang=en&workspace=video")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.locator("#video-media-upload").set_input_files([str(clip)])
    page.wait_for_function(
        """() => {
          const studio = document.getElementById('video-studio');
          if (!studio.trayEntries.some(entry => entry.kind === 'video')) return false;
          studio.trayEntries = studio.trayEntries.map(entry => ({...entry}));
          studio.renderPictures();
          return true;
        }""",
        polling=10,
    )
    with contextlib.suppress(PlaywrightTimeout):
        page.wait_for_function(
            "() => document.querySelector('#video-pictures .video-picture video')?.getAttribute('poster')",
            timeout=15000,
        )
    poster = poster_of(page)
    check("V-19 a copied entry still gets its frame", bool(poster), poster)
    context.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    try:
        clip_case(browser)
    except Exception as error:
        check("clip_case runs to the end", False, repr(error))
    try:
        copied_entry_case(browser)
    except Exception as error:
        check("copied_entry_case runs to the end", False, repr(error))
    browser.close()

check("no page raised an error", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
