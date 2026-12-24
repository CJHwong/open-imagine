"""The page keeps the accessibility fixes a screen reader and a keyboard depend on.

Usage: uv run --with playwright python tests/e2e/verify_accessibility.py <port>

Run it against `uv run studio --stub --all-backends --port <port>`. It needs no GPU.

It checks the structure (one main landmark, plain nav landmarks), that a named control
says what it shows, the contrast of the text that once failed in some theme, that a run
holds the panel for the keyboard and a screen reader as well as for the mouse, and that
a key on a reference's remove button removes it.
"""

import io
import itertools
import json
import sys
import urllib.request

from PIL import Image
from playwright.sync_api import sync_playwright
from tile_words import tile_word_faults

BASE = f"http://127.0.0.1:{sys.argv[1]}"
THEMES = ("kodak", "leica", "polaroid", None)
results = []


def check(name, passed, detail=""):
    results.append((name, passed))
    print(("PASS " if passed else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def picture(name):
    data = io.BytesIO()
    Image.new("RGB", (64, 48), "teal").save(data, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": data.getvalue()}


def idle():
    with urllib.request.urlopen(BASE + "/api/v1/state") as answer:
        return not json.load(answer)["busy"]


def wait_idle(page):
    for _ in range(120):
        if idle():
            break
        page.wait_for_timeout(500)
    page.wait_for_function("() => !document.body.classList.contains('busy')", timeout=60000)


def set_theme(page, theme):
    page.evaluate(
        "theme => theme ? document.documentElement.setAttribute('data-theme', theme)"
        " : document.documentElement.removeAttribute('data-theme')",
        theme,
    )
    page.wait_for_timeout(700)


# A name given by aria-label or aria-labelledby must hold the words the control shows,
# so a person who says what they see reaches it. Gallery frames are left out: their
# number and length are not a label. Neither is a text with no letters, such as the count's `x1`,
# which no one can say, and which axe skips for the same reason.
MISNAMED = """() => {
  const words = text => text.replace(/\\s+/g, ' ').trim().toLowerCase();
  const named = [...document.querySelectorAll('button[aria-label], button[aria-labelledby], [role=button][aria-label]')];
  return named.filter(control => control.offsetParent && !control.closest('.frame, [hidden], [inert]'))
    .filter(control => !control.classList.contains('frame'))
    .map(control => {
      const ids = control.getAttribute('aria-labelledby');
      const name = ids ? ids.split(' ').map(id => document.getElementById(id)?.textContent || '').join(' ')
        : control.getAttribute('aria-label');
      return [control.id || control.className, words(name), words(control.innerText)];
    })
    .filter(([, name, shown]) => /\\p{L}/u.test(shown) && !name.includes(shown));
}"""

# The contrast of a text over the box that paints behind it, with its own and its
# ancestors' opacity folded in, as WCAG 2 computes it.
CONTRAST = """selector => {
  const node = document.querySelector(selector);
  const rgb = value => value.match(/[\\d.]+/g).map(Number);
  let alpha = 1, box = node;
  for (let e = node; e && e !== document.documentElement; e = e.parentElement) alpha *= Number(getComputedStyle(e).opacity);
  while (box && rgb(getComputedStyle(box).backgroundColor)[3] === 0) box = box.parentElement;
  const back = rgb(getComputedStyle(box || document.body).backgroundColor).slice(0, 3);
  const front = rgb(getComputedStyle(node).color);
  const mixed = front.slice(0, 3).map((value, i) => value * alpha * (front[3] ?? 1) + back[i] * (1 - alpha * (front[3] ?? 1)));
  const light = c => c.map(v => v / 255).map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const [high, low] = [light(mixed), light(back)].sort((a, b) => b - a);
  return Math.round((high + .05) / (low + .05) * 100) / 100;
}"""


def check_structure(page):
    check("the page has exactly one main landmark", page.locator("main").count() == 1)
    inside = page.evaluate(
        "() => ['#image-stage', '#strip-wrap', '.topbar'].map(s => Boolean(document.querySelector(s)?.closest('main')))"
    )
    check("the stage, the strip and the top bar sit inside main", all(inside), str(inside))
    roles = page.evaluate(
        "() => ['#workspace-tabs', '#pane-switch'].map(s => document.querySelector(s).getAttribute('role'))"
    )
    check("the workspace tabs and the view switch stay nav landmarks", roles == [None, None], str(roles))


def check_names(page, where):
    wrong = page.evaluate(MISNAMED)
    check(f"{where}: every named control says what it shows", not wrong, str(wrong[:4]))


def check_contrast(page, selectors, where):
    low = []
    for theme in THEMES:
        set_theme(page, theme)
        for selector in selectors:
            ratio = page.evaluate(CONTRAST, selector)
            if ratio < 4.5:
                low.append((theme, selector, ratio))
    set_theme(page, "kodak")
    check(f"{where} reaches 4.5:1 in every theme", not low, str(low))


def check_hold(page):
    page.fill("#prompt", "A quiet harbour at dawn.")
    held = "#tier-sizes button, input[name=mode]"
    before = page.eval_on_selector_all(
        held, "nodes => nodes.map(n => [n.getAttribute('aria-disabled'), n.getAttribute('tabindex')])"
    )
    page.click("#go")
    page.wait_for_function("() => document.getElementById('form').dataset.panelHeld === 'true'", timeout=10000)
    during = page.eval_on_selector_all(
        held,
        "nodes => nodes.map(n => [n.getAttribute('aria-disabled'), n.getAttribute('tabindex') === '-1'])",
    )
    check(
        "a run marks each held control unavailable, and keeps the keys off the ones readonly cannot hold",
        len(during) > 2 and all(state == ["true", True] for state in during),
        str(during[:4]),
    )
    prompt = page.locator("#prompt")
    check(
        "the running prompt is editable and announced as available",
        prompt.is_editable()
        and prompt.get_attribute("aria-disabled") != "true"
        and prompt.evaluate("el => el.tabIndex >= 0"),
    )
    prompt.fill("A quieter harbour at sunset.")
    door = page.locator("#refs-empty")
    chooser = []
    page.on("filechooser", lambda opened: chooser.append(opened))
    door.focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    check(
        "during a run the reference door is unavailable and Enter on it opens no chooser",
        door.get_attribute("aria-disabled") == "true" and door.get_attribute("tabindex") == "-1" and not chooser,
        f"{door.get_attribute('aria-disabled')} {door.get_attribute('tabindex')} {len(chooser)} choosers",
    )
    wait_idle(page)
    page.wait_for_function("() => !document.getElementById('form').dataset.panelHeld", timeout=60000)
    check("words typed during the run survive completion", prompt.input_value() == "A quieter harbour at sunset.")
    after = page.eval_on_selector_all(
        held, "nodes => nodes.map(n => [n.getAttribute('aria-disabled'), n.getAttribute('tabindex')])"
    )
    check("the end of the run puts each control back as it was", after == before, f"{before[:3]} then {after[:3]}")


def check_reference_keys(page):
    check("the reference zone is not a button around buttons", page.locator("#refs").get_attribute("role") is None)
    check(
        "the empty zone is the button that adds a picture",
        page.locator("#refs-empty").get_attribute("role") == "button",
    )
    page.set_input_files("#reference", [picture("kept.png")])
    page.get_by_role("img", name="kept.png").wait_for(state="visible", timeout=10000)
    chooser = []
    page.on("filechooser", lambda opened: chooser.append(opened))
    page.locator("#refs-note").focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    check(
        "with a picture in, Enter on the replace note opens the chooser", len(chooser) == 1, f"{len(chooser)} choosers"
    )
    chooser.clear()
    page.locator(".thumb .remove").focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    check(
        "Enter on a reference's remove button removes it and opens no chooser",
        page.get_by_role("img", name="kept.png").count() == 0 and not chooser,
        f"{page.get_by_role('img', name='kept.png').count()} left, {len(chooser)} choosers",
    )


def check_skip_link(page, where):
    # The image prompt takes focus on load, so a Tab from there would start mid-page. The
    # link must be the first stop for someone who starts at the top.
    first = page.evaluate(
        """() => [...document.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')]
          .find(node => node.tabIndex >= 0 && !node.disabled && node.getClientRects().length)?.id"""
    )
    page.keyboard.press("Shift")
    page.locator("#skip-to-controls").focus()
    box = page.locator("#skip-to-controls").bounding_box()
    check(
        f"{where}: the skip link is the first stop and shows when focused",
        first == "skip-to-controls" and box and box["y"] >= 0,
        f"first {first}, {box}",
    )
    page.keyboard.press("Enter")
    state = page.evaluate(
        "() => [document.activeElement?.id, document.body.dataset.pane, document.getElementById('controls-panel').getBoundingClientRect().width > 0]"
    )
    check(
        f"{where}: the skip link puts focus on the controls, in view",
        state[0] == "controls-panel" and state[2] and (where != "phone" or state[1] == "controls"),
        str(state),
    )
    page.keyboard.press("Tab")
    inside = page.evaluate("() => Boolean(document.activeElement?.closest('#controls-panel'))")
    check(f"{where}: the next Tab after the skip link lands in the controls", inside)


def check_selected_frame_ring(page):
    page.keyboard.press("Shift")
    page.locator(".frame.selected").first.focus()
    ring = page.evaluate("() => getComputedStyle(document.querySelector('.frame.selected .still')).outlineStyle")
    check("the selected frame shows a focus ring when the keyboard reaches it", ring == "solid", ring)


def check_music_heading(page):
    page.goto(BASE + "/old?lang=en&workspace=music")
    page.wait_for_timeout(1500)
    page.fill("#music-style", "warm piano pop")
    page.fill("#music-lyrics", "[Verse]\nA quiet harbour.")
    page.wait_for_function("() => !document.querySelector('#music-generate').disabled", timeout=30000)
    page.click("#music-generate")
    page.locator(".music-song-title").first.wait_for(state="attached", timeout=60000)
    wait_idle(page)
    levels = page.evaluate(
        "() => [...document.querySelectorAll('h1, h2, h3, h4')].filter(h => h.offsetParent).map(h => Number(h.tagName[1]))"
    )
    jumps = [pair for pair in itertools.pairwise(levels) if pair[1] > pair[0] + 1]
    check("music headings step down one level at a time", not jumps, f"levels {levels}")
    check_names(page, "music")
    page.emulate_media(reduced_motion="reduce")
    behaviors = page.evaluate("""async () => {
      const seen = [], original = Element.prototype.scrollIntoView;
      Element.prototype.scrollIntoView = function (options) { seen.push(options?.behavior); };
      const studio = document.getElementById('music-studio');
      studio.useReference(studio.songs[0]);
      await new Promise(resolve => setTimeout(resolve, 300));
      Element.prototype.scrollIntoView = original;
      return seen;
    }""")
    page.emulate_media(reduced_motion="no-preference")
    check(
        "a music scroll jumps, not glides, when motion is reduced",
        behaviors and "smooth" not in behaviors,
        str(behaviors),
    )


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(BASE + "/old?lang=en&workspace=image")
    page.wait_for_function('typeof kept !== "undefined" && Boolean(kept)')
    check_skip_link(page, "desktop")
    page.goto(BASE + "/old?lang=en&workspace=image")
    page.wait_for_function('typeof kept !== "undefined" && Boolean(kept)')
    check_structure(page)
    check_names(page, "image")
    check_reference_keys(page)
    check_hold(page)
    check_names(page, "image after a run")
    check_selected_frame_ring(page)
    words = tile_word_faults(page)
    check("an image tile draws its words outside its button, in place", not words, str(words))
    # A disabled button is exempt from the contrast rule, and an emptied prompt disables
    # Generate, so the line is measured on a button that can run, with no pointer over it.
    page.fill("#prompt", "A second take.")
    page.mouse.move(0, 0)
    check_contrast(page, ["#go .sub:not([hidden])", "#strip-note"], "the Generate line and the gallery note")
    page.goto(BASE + "/old?lang=en&workspace=video")
    page.wait_for_timeout(1500)
    check_names(page, "video")
    check_music_heading(page)
    # Between the phone and desktop widths the controls can be switched off.
    page.set_viewport_size({"width": 800, "height": 900})
    page.goto(BASE + "/old?lang=en&workspace=image")
    page.wait_for_timeout(1500)
    page.click("#controls-toggle")
    page.wait_for_function("() => document.body.dataset.controls === 'hidden'")
    check_skip_link(page, "middle width, controls off")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(BASE + "/old?lang=en&workspace=image")
    page.wait_for_timeout(1500)
    check_names(page, "phone")
    page.goto(BASE + "/old?lang=en&workspace=image")
    page.wait_for_timeout(1500)
    check_skip_link(page, "phone")
    check("no page error", not errors, str(errors[:2]))
    browser.close()

failed = [name for name, passed in results if not passed]
print(f"{len(results) - len(failed)}/{len(results)} passed" + (f" FAILED: {', '.join(failed)}" if failed else ""))
sys.exit(1 if failed else 0)
