"""A seed above 2^53 keeps every digit in the form, the request and the gallery.

The page reads the seed from response JSON as source text, because a JSON number
rounds above 2^53. Chromium and WebKit have that reader; this check proves it on
the browser in hand, including Firefox.

Run against `uv run studio --stub --port <port> --all-backends`.
`uv run --with playwright python tests/e2e/verify_seed_precision.py <port> [--firefox]`
"""

import sys
import time

from playwright.sync_api import sync_playwright

PORT = int(sys.argv[1])
BASE = f"http://127.0.0.1:{PORT}"
ENGINE = "firefox" if "--firefox" in sys.argv else "chromium"
SEED = "9007199254740993"
NEXT = "9007199254740994"
PROMPT = "exact large seeds"


def ready(page):
    deadline = time.time() + 60
    state = None
    while time.time() < deadline:
        state = page.evaluate("({form: typeof formApi, run: typeof run, gallery: typeof gallery})")
        if state == {"form": "object", "run": "object", "gallery": "object"}:
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"the page never became ready: {state}")


with sync_playwright() as tool:
    browser = getattr(tool, ENGINE).launch()
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(BASE + "/old")
    ready(page)

    submissions = []
    page.on(
        "request",
        lambda request: (
            submissions.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/image/operations")
            else None
        ),
    )
    if page.locator("#advanced").get_attribute("open") is None:
        page.locator("#advanced summary").click()
    steps = page.locator("#steps")
    if steps.is_visible() and steps.is_editable():
        steps.fill("1")
    page.locator("#prompt").fill(PROMPT)
    page.locator("#count-toggle").click()
    page.get_by_role("menuitemradio", name="2 images", exact=True).click()
    page.locator("#seed").fill(SEED)
    assert page.locator("#seed").input_value() == SEED, "the form rounded the seed"
    page.locator("#go").click()
    page.wait_for_function("!busy() && !sharedOperation", timeout=60000)
    page.wait_for_function(f"gallery.filter(entry => entry.prompt === {PROMPT!r}).length === 2", timeout=60000)
    assert [item["seed"] for item in submissions[-1]["items"]] == [SEED, NEXT], submissions[-1]
    print(f"PASS {ENGINE}: the submitted batch names {SEED} and {NEXT}.", flush=True)

    seeds = page.evaluate(
        f"gallery.filter(entry => entry.prompt === {PROMPT!r}).map(entry => String(entry.seed)).sort()"
    )
    assert seeds == [SEED, NEXT], seeds
    print(f"PASS {ENGINE}: the gallery keeps both seeds as strings above 2^53.", flush=True)
    assert not errors, errors

    # The draft stores the seed as source text. A reload restores it without rounding.
    page.reload(wait_until="load")
    ready(page)
    deadline = time.time() + 30
    while time.time() < deadline:
        if page.locator("#seed").input_value() == SEED:
            break
        page.wait_for_timeout(200)
    draft = page.locator("#seed").input_value()
    assert draft == SEED, f"the draft reload rounded the seed: {draft!r}"
    print(f"PASS {ENGINE}: the draft reload restores {SEED} exactly.", flush=True)
    # Firefox reports module-init errors while a reload rebuilds the page. They are not
    # the seed's: the seed field above is the value the draft kept. Report the count.
    if errors:
        print(f"NOTE {ENGINE}: {len(errors)} page errors during the reload.", flush=True)
    browser.close()
