"""The video preview's player: its own play button sits on the clip, and a phone's bar is short.

Run against a stub studio that offers MiniMax H3:

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_video_player.py <port>

A source clip in Extend mode is a real clip in the preview, so the player draws its controls
without a GPU run. The checks:

- The page's play button sits over the middle of the paused clip, on top, at 390 and 1440 px.
  `.labeled-action.icon-only` set it to position: relative, and it fell below the content.
- At 390 px the player lists no download, speed, cast or picture-in-picture item, so the browser
  draws no menu button. At 1440 px the desktop bar keeps them.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f": {detail}"), flush=True)
    if not condition:
        failures.append(name)


def make_clip(folder):
    clip = folder / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "testsrc2=size=512x288:rate=24:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(clip), "-y"],
        check=True,
    )  # fmt: skip
    return str(clip)


def open_clip(browser, width, clip):
    page = browser.new_page(viewport={"width": width, "height": 844 if width < 600 else 900})
    page.on("pageerror", lambda error: errors.append(f"{width}: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace=video")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    if page.locator("#backend-toggle .name").inner_text().strip() != "MiniMax H3":
        page.click("#backend-toggle")
        page.get_by_role("menuitemradio", name="MiniMax H3", exact=True).click()
        page.wait_for_function(
            "() => document.querySelector('#backend-toggle .name')?.innerText.trim() === 'MiniMax H3'"
            " && document.querySelector('#backend-toggle').getAttribute('aria-busy') !== 'true'",
            timeout=60000,
        )
    if width < 600:
        page.click("#pane-switch [data-pane=controls]")
    page.locator("label[for=video-mode-extend]").click()
    page.locator("#video-media-upload").set_input_files([clip])
    page.wait_for_function(
        "() => { const video = document.querySelector('#video-preview');"
        " return video && video.readyState >= 2 && video.videoWidth > 0; }",
        timeout=30000,
    )
    if width < 600:
        page.click("#pane-switch [data-pane=preview]")
    page.wait_for_timeout(500)
    return page


PLACEMENT = """() => {
  const video = document.querySelector('#video-preview');
  const button = document.querySelector('.video-play-overlay');
  const clip = video.getBoundingClientRect();
  const box = button.getBoundingClientRect();
  const x = box.x + box.width / 2, y = box.y + box.height / 2;
  const top = document.elementFromPoint(x, y);
  return {
    paused: video.paused, shown: !button.hidden,
    centred: Math.abs(x - (clip.x + clip.width / 2)) < 2 && Math.abs(y - (clip.y + clip.height / 2)) < 2,
    onTop: Boolean(top && button.contains(top)),
    clip: [clip.x, clip.y, clip.width, clip.height].map(Math.round),
    button: [box.x, box.y, box.width, box.height].map(Math.round),
  };
}"""

MENU = """() => {
  const video = document.querySelector('#video-preview');
  return {list: video.getAttribute('controlslist'), pip: video.disablePictureInPicture};
}"""

with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
    clip = make_clip(Path(folder))
    browser = playwright.chromium.launch()
    for width in (390, 1440):
        page = open_clip(browser, width, clip)
        place = page.evaluate(PLACEMENT)
        check(f"{width}: a paused clip shows the play button", place["paused"] and place["shown"], place)
        check(f"{width}: the play button sits on the middle of the clip", place["centred"], place)
        check(f"{width}: nothing covers the play button", place["onTop"], place)
        page.locator(".video-play-overlay").hover()
        shade = page.evaluate("getComputedStyle(document.querySelector('.video-play-overlay')).backgroundColor")
        if width >= 600:
            check(f"{width}: the play button darkens under the pointer", shade == "rgba(0, 0, 0, 0.78)", shade)
        page.locator(".video-play-overlay").click()
        page.wait_for_timeout(1000)
        playing = page.evaluate("() => !document.querySelector('#video-preview').paused")
        check(f"{width}: the play button plays the clip", playing)
        menu = page.evaluate(MENU)
        listed = set((menu["list"] or "").split())
        if width < 600:
            phone = {"nofullscreen", "nodownload", "noplaybackrate", "noremoteplayback"}
            check(f"{width}: the phone bar lists no menu item", listed == phone and menu["pip"], menu)
        else:
            check(f"{width}: the desktop bar keeps its menu", listed == {"nofullscreen"} and not menu["pip"], menu)
        page.close()
    page = open_clip(browser, 1440, clip)
    # Resize one small source through narrow, split and wide layouts. The player
    # fills the inner screen and keeps the clip's shape even above its native size.
    for width, height in [(970, 884), (1180, 994), (2274, 1318), (800, 850), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(150)
        fit = page.evaluate("""() => {
          const video = document.querySelector('#video-preview');
          const screen = video.closest('.video-tv-screen');
          return [video.clientWidth - screen.clientWidth, video.clientHeight - screen.clientHeight,
            video.clientWidth - video.clientHeight * video.videoWidth / video.videoHeight,
            getComputedStyle(video).objectFit];
        }""")
        check(
            f"{width}: the clip fits its frame without cropping",
            max(map(abs, fit[:3])) <= 2 and fit[3] == "contain",
            fit,
        )
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(500)
    menu = page.evaluate(MENU)
    check(
        "a window narrowed to a phone drops the menu items",
        "nodownload" in (menu["list"] or "") and menu["pip"],
        menu,
    )
    page.close()
    browser.close()

check("no page errors", not errors, errors)
print("all passed" if not failures else f"{len(failures)} failed")
sys.exit(1 if failures else 0)
