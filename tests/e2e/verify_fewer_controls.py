"""Check that the page shows each control and each fact once. Run against a fresh stub that offers
every backend, and restart it before each run, because the check switches the server's models:

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_fewer_controls.py <port> [--shots <folder>]

What it checks:

- A step count the model fixes reads as text. A slider that cannot move read as a minimum.
- A mode the model lacks keeps its tab, and the reason moves into the tab's tip, so the
  sentence no longer pushes the form down.
- The image viewer offers one button that jumps between Fit and 100%, beside the zoom readout.
  Before, the readout said 100% and a 100% button said it again.
- A source clip's details say "Source clip" once.
- The video References hint names audio references only when a sound is on the form.
- During a run the shared bar shows the percentage once. The plate does not repeat it, and
  on a wide screen the panel adds no notice for the run the bar already names.
- Music's Record line states the recording limit, not the Record link's words again.
- Create score has the score icon, not the Templates icon.

With --shots, each case writes its screenshot to that folder.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from form_controls import fill_steps
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect, sync_playwright
from style_controls import show_controls

BASE = f"http://127.0.0.1:{sys.argv[1]}"
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f": {detail}"), flush=True)
    if not condition:
        failures.append(name)


def shoot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / (name + ".png")))


def ffmpeg(*arguments):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments, "-y"], check=True)


def fixtures(folder):
    paths = {name: folder / name for name in ("a.png", "clip.mp4", "tone.wav")}
    ffmpeg("-f", "lavfi", "-i", "color=c=red:size=256x256", "-frames:v", "1", str(paths["a.png"]))
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=512x288:rate=24:duration=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(paths["clip.mp4"]),
    )  # fmt: skip
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=4", str(paths["tone.wav"]))
    return {name: str(path) for name, path in paths.items()}


def open_page(context, workspace):
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"{workspace}: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    return page


def switch(page, name):
    if page.locator("#backend-toggle .name").inner_text().strip() == name:
        return
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.innerText.trim() === name"
        " && document.querySelector('#backend-toggle').getAttribute('aria-busy') !== 'true'",
        arg=name,
        timeout=60000,
    )
    page.wait_for_timeout(1000)


def open_advanced(page):
    page.evaluate("document.getElementById('advanced').open = true")


def check_fixed_steps(context):
    page = open_page(context, "image")
    switch(page, "Qwen-Image-2.1-Turbo")
    show_controls(page)
    open_advanced(page)
    field = page.locator(".field[data-param=steps]")
    check(
        "IMG-07 a fixed step count draws no slider",
        field.is_visible() and not page.locator("#steps").is_visible(),
        f"field {field.is_visible()}, slider {page.locator('#steps').is_visible()}",
    )
    check(
        "IMG-07 and states the count as text",
        page.locator("#steps-value").inner_text().strip() == "8",
        page.locator("#steps-value").inner_text(),
    )
    sent = page.evaluate("new FormData(document.getElementById('form')).get('steps')")
    check("IMG-07 and the form still sends it", sent == "8", sent)
    page.locator("#advanced").scroll_into_view_if_needed()
    shoot(page, "IMG-07-turbo-fixed-steps")
    switch(page, "Qwen-Image-2.1")
    show_controls(page)
    open_advanced(page)
    check("IMG-07 a model with a step range keeps its slider", page.locator("#steps").is_visible())
    # The helper the other checks use must set a range's value even with Advanced closed,
    # and skip only a count the model fixes.
    page.evaluate("document.getElementById('advanced').open = false")
    fill_steps(page, 3)
    check("fill_steps sets a range with Advanced closed", page.input_value("#steps") == "3", page.input_value("#steps"))
    page.close()


def check_missing_mode(context):
    page = open_page(context, "image")
    switch(page, "Krea 2 Turbo")
    show_controls(page)
    edit = page.locator("label[for=mode-edit]")
    check(
        "IMG-17 the Edit tab stays, disabled",
        edit.is_visible() and page.locator("#mode-edit").is_disabled(),
        f"visible {edit.is_visible()}",
    )
    # The reason stays in the page for a screen reader, in a 1 px box out of the flow.
    box = page.locator("#image-mode-help").bounding_box()
    position = page.locator("#image-mode-help").evaluate("node => getComputedStyle(node).position")
    check(
        "IMG-17 no sentence pushes the form down",
        box is None or (box["height"] <= 1 and position == "absolute"),
        f"{box} {position}",
    )
    described = page.evaluate(
        "document.getElementById(document.querySelector('#image-controls .modes')"
        ".getAttribute('aria-describedby'))?.textContent || ''"
    )
    check("IMG-17 the mode bar still describes the reason", "no edit mode" in described, described)
    edit.hover()
    try:
        page.wait_for_function(
            "() => { const tip = getComputedStyle(document.querySelector('label[for=mode-edit]'), '::after');"
            " return tip.visibility === 'visible' && Number(tip.opacity) > 0.9"
            " && tip.content.includes('no edit mode'); }",
            timeout=3000,
        )
        tipped = True
    except PlaywrightTimeout:
        tipped = False
    tip = edit.evaluate("label => getComputedStyle(label, '::after').content")
    check("IMG-17 the Edit tab's tip carries the reason", tipped, tip)
    shoot(page, "IMG-17-krea-edit-tip")
    page.close()


def check_progress_once(context):
    page = open_page(context, "image")
    switch(page, "Qwen-Image-2.1")
    show_controls(page)
    open_advanced(page)
    fill_steps(page, 40)
    page.locator("#prompt").fill("A run whose progress shows once.")
    page.locator("#go").click()
    try:
        page.wait_for_function(
            "() => { const p = document.getElementById('shared-operation-percent');"
            " return p.textContent && p.textContent !== '0%'; }",
            timeout=30000,
        )
        page.wait_for_timeout(500)
    except PlaywrightTimeout:
        pass
    plate = page.locator(".card .percent").inner_text() if page.locator(".card .percent").count() else ""
    bar = page.locator("#shared-operation-percent").inner_text()
    check("SH-14 the shared bar shows the run's percentage", bar.endswith("%"), bar)
    check("SH-14 the plate does not repeat it", plate.strip() == "", plate)
    notice = page.locator("#panel-notice")
    check("SH-14 on a wide screen the panel adds no run notice", not notice.is_visible(), notice.inner_text())
    # A reason the bar does not name, such as a rewrite in flight, still shows.
    other = page.evaluate(
        """() => { const notice = document.getElementById('panel-notice');
          const part = document.createElement('span'); part.textContent = 'A reason the bar lacks.';
          notice.append(part); const shown = notice.getClientRects().length > 0 && part.getClientRects().length > 0;
          part.remove(); return shown; }"""
    )
    check("SH-14 a reason the bar does not name still shows", other)
    shoot(page, "SH-14-run-desktop")
    page.set_viewport_size({"width": 390, "height": 844})
    show_controls(page)
    page.wait_for_timeout(300)
    check(
        "SH-14 on the phone the panel keeps the run notice",
        notice.is_visible() or not page.evaluate("busy()"),
        notice.inner_text(),
    )
    shoot(page, "SH-14-run-phone-controls")
    page.locator("#shared-operation-cancel").click()
    page.wait_for_function("!busy() && !sharedOperation", timeout=30000)
    page.close()


def make_image(page):
    show_controls(page)
    page.locator("#prompt").fill("A viewer check image.")
    open_advanced(page)
    fill_steps(page, "1")
    page.locator("#go").click()
    expect(page.locator("#image-stage .image-zoom-toggle")).to_be_visible(timeout=30000)
    page.wait_for_function("!busy() && !sharedOperation && !sharedBusy()", timeout=30000)


def settle(page):
    page.locator("#image-viewer").evaluate(
        "async dialog => await Promise.all(dialog.getAnimations().map(animation => animation.finished))"
    )


def viewer_controls(page):
    return page.evaluate(
        """() => [...document.querySelectorAll('#image-viewer .image-zoom-level > *')]
          .filter(node => node.getClientRects().length)
          .map(node => node.tagName + ':' + node.textContent.trim())"""
    )


def check_viewer(context):
    page = open_page(context, "image")
    switch(page, "Qwen-Image-2.1")
    make_image(page)
    page.locator("#image-stage .image-zoom-toggle").click()
    expect(page.locator("#image-viewer")).to_be_visible()
    page.wait_for_function("document.querySelector('.image-viewer-scale')?.textContent.trim().endsWith('%')")
    settle(page)
    shown = viewer_controls(page)
    check(
        "SH-25 a picture that fits at 100% shows its level once",
        sum("100%" in item for item in shown) == 1 and len(shown) == 1,
        shown,
    )
    shoot(page, "SH-25-viewer-fits-at-100")
    # Zoomed in, the button offers Fit. Fit hides it again, so focus moves to the picture.
    page.locator("#image-viewer [data-zoom-action=in]").click()
    page.locator("#image-viewer .image-zoom-level button").click()
    page.wait_for_timeout(200)
    focused = page.evaluate("document.activeElement?.className || document.activeElement?.tagName")
    check("SH-25 Fit that hides its button leaves focus on the picture", "image-viewer-viewport" in focused, focused)
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(300)
    page.locator("#image-stage .image-zoom-toggle").click()
    expect(page.locator("#image-viewer")).to_be_visible()
    settle(page)
    shown = viewer_controls(page)
    buttons = [item for item in shown if item.startswith("BUTTON")]
    check("SH-25 a fitted picture offers one button, to 100%", buttons == ["BUTTON:100%"], shown)
    shoot(page, "SH-25-viewer-fitted-390")
    page.locator("#image-viewer .image-zoom-level button:visible").first.click()
    page.wait_for_timeout(300)
    shown = viewer_controls(page)
    buttons = [item for item in shown if item.startswith("BUTTON")]
    check("SH-25 at 100% the same button offers Fit", buttons == ["BUTTON:Fit"], shown)
    page.locator("#image-viewer .image-zoom-level button:visible").first.click()
    page.wait_for_timeout(300)
    buttons = [item for item in viewer_controls(page) if item.startswith("BUTTON")]
    check("SH-25 and Fit brings the picture back", buttons == ["BUTTON:100%"], buttons)
    page.keyboard.press("Escape")
    page.close()


def check_source_clip(context, files):
    page = open_page(context, "video")
    switch(page, "MiniMax H3")
    page.locator("label[for=video-mode-extend]").click()
    page.locator("#video-media-upload").set_input_files([files["clip.mp4"]])
    page.wait_for_function(
        "() => { const video = document.querySelector('#video-preview');"
        " return video && video.readyState >= 2 && video.videoWidth > 0; }",
        timeout=30000,
    )
    page.wait_for_timeout(500)
    facts = page.locator("#video-output-details .facts").inner_text()
    check("V-14 a source clip's details say Source clip once", facts.count("Source clip") == 1, facts)
    shoot(page, "V-14-source-clip-details")
    page.close()


def hint(page):
    return page.locator("#video-picture-tray > .caption").inner_text()


def check_audio_hint(context, files):
    page = open_page(context, "video")
    switch(page, "MiniMax H3")
    page.locator("label[for=video-mode-generate]").click()
    page.locator("#video-media-upload").set_input_files([files["a.png"]])
    page.wait_for_function("document.getElementById('video-studio').trayEntries.length === 1", timeout=10000)
    check(
        "V-20 with no sound on the form, the hint says nothing of audio",
        "audio reference" not in hint(page),
        hint(page),
    )
    shoot(page, "V-20-h3-pictures-no-sound")
    page.locator("#video-media-upload").set_input_files([files["tone.wav"]])
    page.wait_for_function(
        "() => { const studio = document.getElementById('video-studio');"
        " return studio.audio || studio.trayEntries.some(entry => entry.kind === 'audio'); }",
        timeout=10000,
    )
    page.wait_for_timeout(300)
    check("V-20 with a sound on the form, the hint explains the two roles", "audio reference" in hint(page), hint(page))
    shoot(page, "V-20-h3-pictures-and-sound")
    page.close()


def check_music(context):
    page = open_page(context, "music")
    show_controls(page)
    help_text = page.locator("#music-reference-action-help").inner_text().strip()
    check(
        "AU-18 the Record line states the limit, not the link again",
        help_text != "Record a melody to use as a reference" and any(ch.isdigit() for ch in help_text),
        help_text,
    )
    # A mode label whose words are a bare text node still fades when its mode is disabled,
    # as Voice's and Music's are while a run holds them.
    faded = page.evaluate(
        """() => { const radio = document.getElementById('music-mode-plan'); radio.disabled = true;
          const opacity = Number(getComputedStyle(document.querySelector('label[for=music-mode-plan]')).opacity);
          radio.disabled = false; return opacity; }"""
    )
    check("a disabled mode with bare text still fades", faded < 1, faded)
    icon = page.locator("label[for=music-mode-plan] use").get_attribute("href")
    check("AU-20 Create score has the score icon", icon == "#i-score", icon)
    shoot(page, "AU-18-AU-20-music-generate")
    page.close()


def run(case, *arguments):
    """Run one case, so a case that stops early fails alone and the rest still report."""
    try:
        case(*arguments)
    except (AssertionError, PlaywrightError) as error:
        check(case.__name__ + " ran to the end", False, str(error).splitlines()[0])


with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
    files = fixtures(Path(folder))
    browser = playwright.chromium.launch()
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    for case in (check_fixed_steps, check_missing_mode, check_progress_once, check_viewer, check_music):
        run(case, context)
    for case in (check_source_clip, check_audio_hint):
        run(case, context, files)
    browser.close()

check("no page errors", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed", flush=True)
sys.exit(1 if failures else 0)
