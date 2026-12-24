"""The page's layout on a phone and in the side panel: what fits, what moves, and what a finger hits.

Run against a stub that offers every backend, so the check can switch models. It needs ffmpeg
to build a short clip and a sound:

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_layout.py <port>
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

results = []
page_errors = []
PHONE = {"width": 390, "height": 844}
DESK = {"width": 1440, "height": 1000}


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def new_page(browser, **options):
    page = browser.new_page(**options)
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    return page


def media(folder):
    def ffmpeg(*arguments):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments, "-y"], check=True)

    paths = {name: folder / name for name in ("a.png", "b.png", "walk.mp4", "rain.wav")}
    ffmpeg("-f", "lavfi", "-i", "color=c=red:size=256x256", "-frames:v", "1", str(paths["a.png"]))
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:size=256x256", "-frames:v", "1", str(paths["b.png"]))
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc=size=512x288:rate=24", "-f", "lavfi", "-i", "sine=frequency=440",
        "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(paths["walk.mp4"]),
    )  # fmt: skip
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=4", str(paths["rain.wav"]))
    return {name: str(path) for name, path in paths.items()}


def open_workspace(page, workspace, language="en"):
    page.goto(f"{BASE}/old?lang={language}&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(500)
    # The page reopens a dialog that was open before the reload.
    if page.get_attribute("#theme-toggle", "aria-expanded") == "true":
        page.keyboard.press("Escape")


def switch(page, workspace, name, language="en"):
    open_workspace(page, workspace, language)
    if page.locator("#backend-toggle .name").inner_text().strip() == name:
        return
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.innerText.trim() === name"
        " && document.querySelector('#backend-toggle').getAttribute('aria-busy') === 'false'",
        arg=name,
        timeout=60000,
    )
    page.wait_for_timeout(500)


def controls(page):
    if page.viewport_size["width"] < 900:
        page.locator("#pane-switch button[data-pane=controls]").click()
        page.wait_for_timeout(300)


def check_header(browser):
    """IMG-03, SH-13, AU-19: three models start "Qwen-Image-2.1", so a phone must show the whole name."""
    page = new_page(browser, viewport=PHONE)
    for workspace, name in (
        ("image", "Qwen-Image-2.1-Turbo"),
        ("image", "MiniMax H3-Image"),
        ("video", "HyperFlow H3 Flash"),
    ):
        for language in ("en", "zh-TW"):
            switch(page, workspace, name, language)
            cut = page.evaluate(
                "() => { const n = document.querySelector('#backend-toggle .name'); return n.scrollWidth - n.clientWidth; }"
            )
            check(f"{language} phone header shows all of {name}", cut <= 0, f"{cut}px cut")
    buttons = page.evaluate(
        """() => ['workspace-toggle', 'guide-toggle', 'theme-toggle'].map(id => {
          const button = document.getElementById(id), box = button.getBoundingClientRect();
          const name = button.getAttribute('aria-label') || (button.getAttribute('aria-labelledby') || '').split(' ')
            .map(part => document.getElementById(part)?.textContent.trim()).join(' ').trim();
          return [id, Math.round(box.width), Math.round(box.height), name]; })"""
    )
    check(
        "the phone header's other buttons keep a 44 px target and a name",
        all(width >= 44 and height >= 44 and name for _id, width, height, name in buttons),
        buttons,
    )
    page.close()


NEXT_FIELD = """id => { let node = document.getElementById(id).closest('.field').nextElementSibling;
  while (node && !node.getClientRects().length) node = node.nextElementSibling;
  return Math.round(node.getBoundingClientRect().top); }"""


# Each workspace's prompt is checked on a model that offers Rewrite, so its line is in play.
REWRITE_MODELS = (("image", "prompt", "Qwen-Image-2.1-Turbo"), ("video", "video-prompt", "LTX-2.5"))
PROMPT_HEIGHT = "field => document.getElementById(field).getBoundingClientRect().height"


def check_prompt(browser):
    """V-13, IMG-19: one typed line keeps the next field in view, and the first letter moves nothing."""
    for viewport in (DESK, PHONE):
        page = new_page(browser, viewport=viewport)
        for workspace, field, model in REWRITE_MODELS:
            switch(page, workspace, model)
            controls(page)
            if workspace == "image":
                page.locator("label[for=mode-generate]").click()
            where = f"{workspace} {viewport['width']}px"
            toggle = "#rewrite-toggle" if workspace == "image" else "#video-rewrite-toggle"
            check(f"{where}: {model} offers Rewrite, so its line is in play", page.locator(toggle).is_visible())
            page.locator(f"#{field}").fill("")
            page.locator(f"#{field}").blur()
            page.wait_for_timeout(300)
            empty = page.evaluate(NEXT_FIELD, field)
            page.locator(f"#{field}").type("a")
            page.locator(f"#{field}").blur()
            page.wait_for_timeout(300)
            first = page.evaluate(NEXT_FIELD, field)
            check(f"{where}: the first letter moves nothing below the prompt", first == empty, f"{empty} -> {first}")
            rest = page.evaluate(PROMPT_HEIGHT, field)
            check(f"{where}: a short prompt rests at 112 px after blur", rest == 112, f"{rest}px")
            page.locator(f"#{field}").type(" red bicycle on a quiet street")
            height = page.evaluate(PROMPT_HEIGHT, field)
            check(f"{where}: one typed line leaves the box short", height < 200, f"{height}px")
            page.locator(f"#{field}").fill("A line of words for the box.\n" * 14)
            page.locator(f"#{field}").dispatch_event("input")
            height = page.evaluate(PROMPT_HEIGHT, field)
            check(f"{where}: long text grows the box and stops at 320 px", 300 <= height <= 320, f"{height}px")
        page.close()


CELL_OVER = """() => {
  const cell = document.querySelector('#prompt ~ .control-help-cell');
  if (!cell.getClientRects().length) return null;
  const tallest = Math.max(...[...cell.children].map(line => {
    const words = document.createRange();
    words.selectNodeContents(line);
    const style = getComputedStyle(line);
    // A range measures glyphs, so count its lines and take each at the line's own height.
    const lines = new Set([...words.getClientRects()].map(box => Math.round(box.top))).size;
    return lines * parseFloat(style.lineHeight) + parseFloat(style.marginTop) + parseFloat(style.marginBottom);
  }));
  return cell.getBoundingClientRect().height - tallest;
}"""
ROOM = (
    """id => [document.getElementById(id + '-room').textContent, document.getElementById(id + '-help').textContent]"""
)


def check_rewrite_room(browser, files):
    """The Rewrite line's cell: gone on a model with no Rewrite, and sized by the words it will show."""
    page = new_page(browser, viewport=DESK)
    for workspace, model, cell in (
        ("image", "FLUX3 Image Klein", "#rewrite-toggle-help"),
        ("video", "HyperFlow H3 Flash", "#video-rewrite-toggle-help"),
    ):
        switch(page, workspace, model)
        boxes = page.evaluate(f"() => document.querySelector('{cell}').parentElement.getClientRects().length")
        check(f"{model} has no Rewrite, so its line's cell takes no room", boxes == 0, boxes)
    switch(page, "image", "Qwen-Image-2.1-Turbo")
    page.locator("label[for=mode-generate]").click()
    page.locator("#prompt").fill("")
    over = page.evaluate(CELL_OVER)
    check("the Rewrite line's cell shows, and is no taller than its tallest text", over is not None and over <= 1, over)
    for mode, batch in (("generate", False), ("edit", True)):
        page.locator(f"label[for=mode-{mode}]").click()
        page.locator("#prompt").fill("")
        if batch:
            page.locator("#reference").set_input_files([files["a.png"], files["b.png"]])
            page.wait_for_function("document.querySelectorAll('.thumb').length === 2")
            page.locator("label[for=each-each]").click()
        page.wait_for_timeout(300)
        room = page.evaluate(ROOM, "rewrite-toggle")[0]
        page.locator("#prompt").type("a")
        page.wait_for_timeout(300)
        shown = page.evaluate(ROOM, "rewrite-toggle")[1]
        check(f"{mode}: the empty line is sized by the words the first letter shows", room == shown, [room, shown])
    page.close()


def check_settings(browser):
    """SH-26: the memory switch, the runtime checkbox and the OpenAPI link each take a finger."""
    page = new_page(browser, viewport=PHONE)
    open_workspace(page, "image")
    page.click("#theme-toggle")
    page.locator("#settings-tab-generation").click()
    page.wait_for_timeout(400)
    hit = page.evaluate(
        """() => { const s = document.getElementById('require-memory-estimate-toggle'), r = s.getBoundingClientRect();
          const x = r.left + r.width / 2;
          return [r.top - 9, r.bottom + 9].map(y => document.elementFromPoint(x, y) === s); }"""
    )
    check("the memory switch answers 9 px above and below its track", hit == [True, True], hit)
    page.locator("#settings-tab-storage").click()
    page.wait_for_timeout(400)
    sizes = page.evaluate(
        "() => ['.settings-runtime', '#api-spec'].map(s => Math.round(document.querySelector(s).getBoundingClientRect().height))"
    )
    check("the runtime checkbox's label and the OpenAPI link are 44 px tall", min(sizes) >= 44, sizes)
    page.close()


CONTRAST = """() => {
  const channel = value => { value /= 255; return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4; };
  const luminance = rgb => 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2]);
  const probe = document.createElement('i'); document.body.append(probe);
  const color = name => { probe.style.color = `var(${name})`; return getComputedStyle(probe).color.match(/[\\d.]+/g).map(Number); };
  const text = luminance(color('--text-3'));
  const ratios = ['--chrome', '--chrome-2', '--chrome-3'].map(name => {
    const back = luminance(color(name));
    return Math.round((Math.max(text, back) + 0.05) / (Math.min(text, back) + 0.05) * 100) / 100; });
  probe.remove(); return ratios; }"""


def check_contrast(browser):
    """SH-27: the quietest text clears 4.5:1 on every chrome surface of the dark darkroom. The
    finding measured 4.33:1 on a chip and 4.49:1 on a hint, the latter exactly --chrome-3."""
    page = new_page(browser, viewport=DESK, color_scheme="dark")
    # Darkroom saves an empty theme name; the default is Kodak.
    page.add_init_script("localStorage.setItem('studio-theme', '')")
    open_workspace(page, "video")
    theme = page.evaluate("() => document.documentElement.dataset.theme || ''")
    check("the contrast check reads the darkroom theme", theme == "", theme)
    ratios = page.evaluate(CONTRAST)
    check("dark darkroom --text-3 reads at 4.5:1 or more on every chrome surface", min(ratios) >= 4.5, ratios)
    page.close()


def check_reference_remove(browser, files):
    """IMG-20: a reference's remove is a circle on the print's corner, not an empty box under it."""
    page = new_page(browser, viewport=DESK)
    switch(page, "image", "FLUX3 Image Klein")
    page.locator("label[for=mode-edit]").click()
    page.locator("#reference").set_input_files([files["a.png"]])
    page.wait_for_selector(".thumb .remove")
    place = page.evaluate(
        """() => { const image = document.querySelector('.thumb img').getBoundingClientRect();
          const remove = document.querySelector('.thumb .remove').getBoundingClientRect();
          return {dx: Math.round(remove.left + remove.width / 2 - image.right), dy: Math.round(remove.top + remove.height / 2 - image.top),
            width: Math.round(remove.width), height: Math.round(remove.height)}; }"""
    )
    check(
        "the reference remove sits on the print's top-right corner with a 44 px target",
        abs(place["dx"]) <= 12 and abs(place["dy"]) <= 12 and place["width"] >= 44 and place["height"] >= 44,
        place,
    )
    page.locator(".thumb .remove").focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    check(
        "a key press still removes the reference", page.locator(".thumb").count() == 0, page.locator(".thumb").count()
    )
    page.close()


def video_mode(page, mode):
    page.locator(f"label[for=video-mode-{mode}]").click()
    page.wait_for_timeout(600)


def check_video_rows(browser, files):
    """V-15, V-16: a clip's labels stay in view, and a sound's Remove stays on its row."""
    page = new_page(browser, viewport=DESK)
    switch(page, "video", "MiniMax H3")
    video_mode(page, "generate")
    page.locator("#video-media-upload").set_input_files([files["rain.wav"]])
    # A dropped sound is a reference on H3 (decision D3). Its switch makes it the soundtrack, the
    # row this check measures.
    page.locator('#video-pictures .video-picture[data-kind="audio"] [data-action=sound-to-drive]').click()
    page.wait_for_selector("#video-audio-tray .video-audio-remove")
    row = page.evaluate(
        """() => { const remove = document.querySelector('#video-audio-tray .video-audio-remove').getBoundingClientRect();
          const badge = document.querySelector('#video-audio-tray .video-audio-badge').getBoundingClientRect();
          return [Math.round(remove.top), Math.round(badge.top), Math.round(badge.bottom)]; }"""
    )
    check("H3 keeps a sound's Remove on the sound's row", row[1] <= row[0] < row[2], row)
    video_mode(page, "edit")
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_selector(".video-source-list .video-source-labels", state="attached")
    page.wait_for_timeout(500)
    cut = page.evaluate(
        "() => { const l = document.querySelector('.video-source-list'); return l.scrollHeight - l.clientHeight; }"
    )
    check("a source clip's label buttons are not cut off", cut <= 1, f"{cut}px hidden")
    page.close()


EMPTY_BOX = """() => { const box = document.querySelector('.video-output-options');
  const shown = [...box.children].some(child => getComputedStyle(child).display !== 'none');
  return [getComputedStyle(box).display !== 'none', shown]; }"""


def check_output_options(browser, files):
    """V-29: the size box goes when every field in it is hidden, and stays when one shows."""
    page = new_page(browser, viewport=DESK)
    for name in ("MiniMax H3", "LTX-2.5"):
        switch(page, "video", name)
        modes = page.evaluate(
            "() => [...document.querySelectorAll('input[name=video-mode]')].map(input => input.value)"
        )
        for mode in modes:
            video_mode(page, mode)
            if mode != "generate" and page.locator(".video-source-list .video-source").count() == 0:
                page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
                page.wait_for_timeout(1500)
            box, shown = page.evaluate(EMPTY_BOX)
            check(f"{name} {mode}: the size box shows exactly when a field in it shows", box == shown, [box, shown])
    page.close()


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        files = media(Path(folder))
        browser = playwright.chromium.launch()
        check_header(browser)
        check_prompt(browser)
        check_rewrite_room(browser, files)
        check_settings(browser)
        check_contrast(browser)
        check_reference_remove(browser, files)
        check_video_rows(browser, files)
        check_output_options(browser, files)
        check("no page errors", not page_errors, json.dumps(page_errors)[:400])
        browser.close()
    print(f"{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


BASE = f"http://127.0.0.1:{int(sys.argv[1])}"

if __name__ == "__main__":
    main()
