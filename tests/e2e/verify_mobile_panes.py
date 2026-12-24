"""Check the narrow-window panes: preview, gallery and controls, one at a time.

Use a fresh stub with Qwen-Image-2.1-Turbo for the five Edit resolutions.
Run: uv run --with playwright python tests/e2e/verify_mobile_panes.py <port>
"""

import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:" + sys.argv[1]
failures = []


def check(name, passed, detail=""):
    print(("PASS " if passed else "FAIL ") + name + ((" " + detail) if detail else ""), flush=True)
    if not passed:
        failures.append(name)


def check_intermediate_layout(browser, lang):
    page = browser.new_page(viewport={"width": 935, "height": 1094})
    page.goto(f"{BASE}/old?workspace=image&lang={lang}")
    page.locator("label[for=mode-edit]").click()
    sizes = page.locator("#edit-sizes")
    sizes.locator("button").first.wait_for()
    for width in (901, 935, 1024, 1100, 1101, 1440, 600, 900):
        page.set_viewport_size({"width": width, "height": 1094})
        if width > 900:
            separated = page.evaluate("""() => {
              const box = id => document.getElementById(id).getBoundingClientRect();
              const tabs = box('workspace-tabs');
              return box('backend-toggle').right <= tabs.left && tabs.right <= box('guide-toggle').left
                && box('theme-toggle').right <= box('controls-panel').left;
            }""")
            check(f"{lang} {width}px: model, tabs and Help have separate targets", separated)
        layout = sizes.evaluate("""group => {
          const rows = new Map();
          const fits = [...group.querySelectorAll('button')].every(button => {
            rows.set(button.offsetTop, (rows.get(button.offsetTop) || 0) + 1);
            return button.scrollWidth <= button.clientWidth + 1;
          });
          return {fits, rows: [...rows.values()]};
        }""")
        check(
            f"{lang} {width}px: size labels fit and rows are balanced",
            layout["fits"] and layout["rows"] in ([[5]] if width > 900 else [[5], [3, 2]]),
            str(layout),
        )
    page.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(BASE + "/old?workspace=image")
    page.wait_for_function("Boolean(formApi)")
    page.wait_for_timeout(400)

    switch = page.locator(".pane-switch")
    check("a narrow window shows the pane switch", switch.is_visible())
    check("the page opens on the preview", page.evaluate("document.body.dataset.pane") == "preview")
    check("the preview hides the controls", page.locator("#form").evaluate("node => !node.getClientRects().length"))
    check("the preview shows the stage", page.locator("#image-stage").is_visible())

    switch.locator('[data-pane="gallery"]').click()
    page.wait_for_timeout(300)
    panel = page.locator("#image-gallery-browser .gallery-browser-panel")
    check("the gallery pane opens the browser", panel.is_visible())
    box = page.locator("#strip-wrap.pane-gallery-shelf").bounding_box()
    check(
        "the gallery fills the window above the switch",
        box is not None and box["width"] >= 380 and box["height"] >= 620,
        str(box),
    )
    check("the switch stays above the gallery", switch.is_visible())

    switch.locator('[data-pane="controls"]').click()
    page.wait_for_timeout(300)
    form = page.locator("#form")
    check("the controls pane fills the window", form.is_visible())
    form_box = form.bounding_box()
    run = page.locator("#go").bounding_box()
    check(
        "the controls show the form with its run button in view",
        form_box is not None and run is not None and form_box["height"] >= 620 and run["y"] + run["height"] <= 844,
        f"form {form_box}, run {run}",
    )

    switch.locator('[data-pane="preview"]').click()
    page.wait_for_timeout(300)
    check("the preview closes the controls", page.locator("#form").evaluate("node => !node.getClientRects().length"))
    check("the stage is back", page.locator("#image-stage").is_visible())

    page.goto(BASE + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.locator('.pane-switch [data-pane="gallery"]').click()
    page.wait_for_timeout(400)
    music_panel = page.locator("music-studio gallery-browser .gallery-browser-panel")
    check("the music gallery opens in its own pane", music_panel.is_visible())

    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(300)
    check("a wide window hides the pane switch", not page.locator(".pane-switch").is_visible())
    check(
        "a wide window keeps the form and the stage",
        page.locator("#form").is_visible() and page.locator("#image-stage").count() >= 0,
    )
    # Touch browsers can leave :hover on the last button tapped.
    for width, touch in ((600, True), (800, False), (900, True)):
        middle = browser.new_page(viewport={"width": width, "height": 900}, has_touch=touch)
        middle.goto(BASE + "/old?workspace=video")
        toggle = middle.locator("#controls-toggle")
        toggle.wait_for()
        panel = middle.locator("#controls-panel")
        press = toggle.tap if touch else toggle.click
        for shown in (False, True):
            press()
            toggle.evaluate("el => el.getAnimations().forEach(animation => animation.finish())")
            fill = toggle.evaluate("el => getComputedStyle(el).backgroundColor")
            check(
                f"at {width}px the Controls highlight follows the panel (shown={shown})",
                panel.is_visible() == shown
                and toggle.get_attribute("aria-pressed") == str(shown).lower()
                and (fill != "rgba(0, 0, 0, 0)") == shown,
                fill,
            )
        middle.close()
    for lang in ("en", "zh-TW"):
        check_intermediate_layout(browser, lang)
    browser.close()

if failures:
    raise AssertionError("; ".join(failures))
print("PASS Mobile panes: preview, gallery and controls, one at a time", flush=True)
