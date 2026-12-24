"""Check the Voice count: several takes in one run, as Music makes several songs (AU-16).

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_voice_count.py <port>

The voice API takes a batch, and each model declares max_batch, but the page offered one take
per run. The count select offers 1 to max_batch. A set seed s gives the takes s, s+1, and so
on. The button's estimate counts the takes, and each result lands as one take.
"""

import json
import re
import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:" + sys.argv[1]
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


def open_voice(browser, backend):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.context.request.post(URL + "/api/v1/voice/backend", data={"backend": backend})
    page.goto(URL + "/old?lang=en&workspace=voice")
    page.wait_for_function(
        "(id) => document.getElementById('voice-studio')?.capabilities?.backend_id === id", arg=backend
    )
    return page


def seconds_in(text):
    found = re.search(r"about (\d+) (s|min)", text)
    if not found:
        return 0
    return int(found.group(1)) * (60 if found.group(2) == "min" else 1)


def takes(page):
    return page.locator(".voice-clip[data-take-id]").count()


def run_batch(page, label, count, seed):
    sent = []
    page.on(
        "request",
        lambda request: (
            sent.append(json.loads(request.post_data or "{}"))
            if request.url.endswith("/voice/operations") and request.method == "POST"
            else None
        ),
    )
    before = takes(page)
    page.locator("#voice-generate").click()
    page.wait_for_function(
        "(want) => document.querySelectorAll('.voice-clip[data-take-id]').length >= want",
        arg=before + count,
        timeout=60000,
    )
    body = sent[-1] if sent else {}
    seeds = [item.get("seed") for item in body.get("items", [])]
    check(f"{label}: the run sends {count} items", len(body.get("items", [])) == count, body.get("items"))
    check(f"{label}: the seeds count up from {seed}", seeds == [seed + index for index in range(count)], seeds)
    check(f"{label}: each result lands as one take", takes(page) == before + count, takes(page))


def seed_case(browser):
    """A seed that does not fit every take is refused on the page, and nothing is sent. The
    server takes 0 to 4294967295, so the last take's seed must fit too."""
    page = open_voice(browser, "auk_flash")
    posts = []
    page.on(
        "request",
        lambda request: (
            posts.append(request.url)
            if request.url.endswith("/voice/operations") and request.method == "POST"
            else None
        ),
    )
    page.locator(".voice-advanced summary").click()
    page.locator("#voice-text").fill("The first sentence.")
    page.locator("#voice-description").fill("A calm, low voice.")
    for seed, count in (("-1", "1"), ("-1", "2"), ("4294967295", "2"), ("5.5", "2")):
        page.locator("#voice-seed").fill(seed)
        page.locator("#voice-count").select_option(count)
        page.wait_for_timeout(200)
        refused = page.locator("#voice-generate").is_disabled()
        sub = page.locator("#voice-go-sub").inner_text().strip()
        check(f"seed {seed} with {count} takes is refused on the page", refused and "seed" in sub.lower(), sub)
    page.locator("#voice-generate").click(force=True)
    page.keyboard.press("Control+Enter")
    page.wait_for_timeout(500)
    check("a refused seed sends nothing", not posts, posts)
    page.locator("#voice-seed").fill("4294967294")
    page.locator("#voice-count").select_option("2")
    page.wait_for_timeout(200)
    check("seed 4294967294 with 2 takes fits", not page.locator("#voice-generate").is_disabled())
    page.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()

    page = open_voice(browser, "auk_flash")
    page.locator(".voice-advanced summary").click()
    offered = page.locator("#voice-count option").evaluate_all("nodes => nodes.map(node => node.value)")
    check("AuK: the count offers 1 to its max_batch of 16", offered == ["1", "2", "4", "8", "16"], offered)
    page.locator("#voice-text").fill("The first sentence. The second sentence.")
    page.locator("#voice-description").fill("A calm, low voice.")
    page.locator("#voice-seconds").fill("20")
    page.locator("#voice-seconds").dispatch_event("change")
    page.locator("#voice-seed").fill("5")
    page.wait_for_function("() => /^about /.test(document.getElementById('voice-go-sub').innerText)")
    one = page.locator("#voice-go-sub").inner_text().strip()
    page.locator("#voice-count").select_option("4")
    page.wait_for_function("() => /^4 takes/.test(document.getElementById('voice-go-sub').innerText)", timeout=5000)
    four = page.locator("#voice-go-sub").inner_text().strip()
    check("AuK: the button names the takes", four.startswith("4 takes, about "), four)
    check(
        "AuK: the estimate counts the takes",
        seconds_in(four) >= 4 * seconds_in(one) - 4 and seconds_in(one) > 0,
        f"{one} then {four}",
    )
    run_batch(page, "AuK", 4, 5)
    page.wait_for_function("() => !document.getElementById('voice-studio').busy", timeout=30000)
    check("AuK: a finished run puts the count back to 1", page.locator("#voice-count").input_value() == "1")
    page.close()

    page = open_voice(browser, "drama_3")
    page.locator(".voice-advanced summary").click()
    page.locator("#voice-text").fill("The first sentence. The second sentence.")
    page.locator("#voice-seed").fill("9")
    page.locator("#voice-count").select_option("2")
    page.wait_for_function("() => !document.getElementById('voice-generate').disabled")
    run_batch(page, "Drama 3", 2, 9)
    page.close()

    seed_case(browser)
    browser.close()

check("no page raised an error", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
