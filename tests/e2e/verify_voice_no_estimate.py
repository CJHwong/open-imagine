"""Check that the Voice run button gives a time estimate, or says why it has none (SH-16).

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_voice_no_estimate.py <port>

Image, Video and Music put an estimate under the run button. Voice put "One continuous clip"
there whenever it had no figure, so a person could not tell a missing estimate from a fact
about the clip. AuK has no measured seconds per character, so automatic length has no figure.
"""

import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:" + sys.argv[1]
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


def open_voice(browser, backend):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.on("pageerror", lambda error: errors.append(str(error)))
    status = page.context.request.post(URL + "/api/v1/voice/backend", data={"backend": backend}).status
    check(f"the server opens {backend}", status in (200, 204), status)
    page.goto(URL + "/?lang=en&workspace=voice")
    page.wait_for_function(
        "(id) => document.getElementById('voice-studio')?.capabilities?.backend_id === id", arg=backend
    )
    return page


def subtitle(page):
    return page.locator("#voice-go-sub").inner_text().strip()


errors = []
with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = open_voice(browser, "auk_flash")
    page.locator("#voice-text").fill("The first sentence. The second sentence.")
    page.locator("#voice-description").fill("A calm, low voice.")
    page.wait_for_function("() => !document.getElementById('voice-generate').disabled")
    text = subtitle(page)
    check(
        "AuK, automatic length: the button says why it has no estimate",
        text == "No estimate for automatic length",
        text,
    )
    page.locator(".voice-advanced summary").click()
    page.locator("#voice-seconds").fill("8")
    page.locator("#voice-seconds").dispatch_event("change")
    page.wait_for_function("() => /^about /.test(document.getElementById('voice-go-sub').innerText)")
    text = subtitle(page)
    check("AuK, a set length: the button gives the estimate", text.startswith("about "), text)
    page.close()

    page = open_voice(browser, "drama_3")
    page.locator("#voice-text").fill("The first sentence. The second sentence.")
    page.wait_for_function("() => !document.getElementById('voice-generate').disabled")
    text = subtitle(page)
    check("Drama 3: the button gives the estimate from the text", text.startswith("about "), text)
    page.close()
    browser.close()

check("no page raised an error", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
