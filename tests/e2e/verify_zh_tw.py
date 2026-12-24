"""Walk the zh-TW controls on a fresh --stub --all-backends server. Pass its port."""

import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:" + sys.argv[1]
# Units, notation, sampling controls and literal tokens that the models consume.
ALLOWED = re.compile(
    r"\b(?:ABC|BPM|Top [KP])\b|<Picture \d+>|\[(?:whispers|Intro|Verse|Pre-Chorus|Chorus|Bridge|Instrumental|Outro)\]"
)


def inspect(page, state, models):
    text = page.evaluate("""() => {
      const visible = [...document.querySelectorAll('[placeholder],[title],[aria-label]')]
        .filter(el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible');
      return [document.body.innerText, ...visible.flatMap(el =>
        ['placeholder','title','aria-label'].map(key => el.getAttribute(key)))].join('\\n');
    }""")
    for model in sorted(models, key=len, reverse=True):
        text = text.replace(model, "")
    words = set(re.findall(r"[a-zA-Z]{3,}", ALLOWED.sub("", text)))
    print(state, sorted(words), flush=True)
    return words


def walk(page, workspace):
    page.goto(f"{BASE}/old?lang=zh-TW&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    assert page.locator("html").get_attribute("lang") == "zh-TW"
    toggle = page.locator("#backend-toggle")
    models = [toggle.locator(".name").inner_text().strip()]
    if toggle.is_visible() and toggle.is_enabled():
        toggle.click()
        models = page.locator("#backend-menu [role=menuitemradio]").evaluate_all(
            "rows => rows.map(row => row.getAttribute('aria-label'))"
        )
        page.keyboard.press("Escape")
    assert models
    found = set()
    for model in models:
        if toggle.locator(".name").inner_text().strip() != model:
            toggle.click()
            page.get_by_role("menuitemradio", name=model, exact=True).click()
            page.wait_for_function(
                "name => document.querySelector('#backend-toggle .name').textContent.trim() === name", arg=model
            )
        page.wait_for_timeout(300)
        prefix = "" if workspace == "image" else workspace + "-"
        labels = page.locator(f'label[for^="{prefix}mode-"]:visible')
        modes = labels.evaluate_all("nodes => nodes.filter(node => !node.control.disabled).map(node => node.htmlFor)")
        for mode in modes or [None]:
            if mode:
                page.locator(f'label[for="{mode}"]').click()
            page.evaluate("() => document.querySelectorAll('details').forEach(el => {if(el.offsetWidth) el.open=true})")
            page.wait_for_timeout(250)
            found.update(inspect(page, (workspace, model, mode), models))
    return found


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    errors = []
    unknown = set()
    for name in ("image", "video", "voice", "music"):
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        page.on("pageerror", lambda error: errors.append(str(error)))
        unknown.update(walk(page, name))
        page.close()
    browser.close()
    assert not errors, errors
    assert not unknown, sorted(unknown)
