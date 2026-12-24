"""Check the phone-pairing dialog with a synthetic code and no real credentials.

Run against a stub: `uv run --with playwright python tests/e2e/verify_connect_dialog.py <port>`.
"""

import json
import sys
from itertools import product
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from settings_controls import open_settings

URL = "http://127.0.0.1:" + sys.argv[1]
FAILURES = []
SYNTHETIC_CODE = """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<rect width="256" height="256" fill="white"/>
<path fill="black" d="M24 24h64v64H24zM168 24h64v64h-64zM24 168h64v64H24zM120 120h24v24h-24zM168 168h32v32h-32z"/>
<path fill="white" d="M36 36h40v40H36zM180 36h40v40h-40zM36 180h40v40H36z"/>
</svg>"""


def check(name, condition, detail=None):
    print(("PASS " if condition else "FAIL ") + name, flush=True)
    if not condition:
        FAILURES.append(name)
        if detail is not None:
            print(json.dumps(detail, ensure_ascii=False), flush=True)


def connect_fixture(route):
    path = urlsplit(route.request.url).path
    if path == "/connect/status":
        route.fulfill(json={"available": True, "running": True})
    elif path == "/connect/qr.svg":
        route.fulfill(content_type="image/svg+xml", body=SYNTHETIC_CODE)
    elif path == "/connect/devices":
        route.fulfill(json={"active": 0, "total": 0, "devices": []})
    else:
        route.abort()


class PairingFixture:
    """A first phone pairs: Pair opens an invitation, the phone asks, Allow starts phone access."""

    def __init__(self):
        self.state = "idle"

    def __call__(self, route):
        path = urlsplit(route.request.url).path
        running = self.state == "approved"
        if path == "/connect/status":
            route.fulfill(json={"available": True, "running": running, "hasDevices": running})
        elif path == "/connect/pair/start":
            self.state = "waiting"
            route.fulfill(json={})
        elif path == "/connect/pair/status":
            invitation = {"state": self.state, "invitationId": "invite-1", "expiresIn": 120}
            if self.state == "waiting":
                self.state = "pending"
            if invitation["state"] == "pending":
                invitation.update(requestId="request-1", label="Test phone", fingerprint="0123456789ab")
            route.fulfill(json=invitation)
        elif path == "/connect/pair/approve":
            self.state = "approved"
            route.fulfill(json={})
        elif path in ("/connect/qr.svg", "/connect/pair/qr.svg"):
            route.fulfill(content_type="image/svg+xml", body=SYNTHETIC_CODE)
        elif path == "/connect/devices":
            route.fulfill(json={"active": 0, "total": 0, "devices": []})
        else:
            route.abort()


def verify_first_pairing(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 780}, locale="en")
    context.route("**/connect/**", PairingFixture())
    page = context.new_page()
    try:
        page.goto(URL + "/old?lang=en")
        open_settings(page, "phone")
        page.locator("#settings-phone-open").click()
        page.locator("#connect-pair").click()
        expect(page.locator("#connect-approve")).to_be_visible(timeout=10000)
        page.locator("#connect-approve").click()
        code = page.locator("#connect-qr")
        expect(code).to_be_visible(timeout=3000)
        source = code.get_attribute("src") or ""
        check("after Allow, the reconnect code shows at once", source.startswith("/connect/qr.svg"), source)
    except AssertionError as error:
        check("after Allow, the reconnect code shows at once", False, str(error))
    finally:
        context.close()


def open_pairing(page):
    open_settings(page, "phone")
    page.locator("#settings-phone-open").click()
    expect(page.locator("#connect-dialog")).to_be_visible()
    expect(page.locator("#connect-qr")).to_be_visible()


def geometry(page):
    return page.locator("#connect-dialog").evaluate("""dialog => {
      const bounds = selector => {
        const rectangle = dialog.querySelector(selector).getBoundingClientRect();
        return {left: rectangle.left, right: rectangle.right, top: rectangle.top,
          bottom: rectangle.bottom, width: rectangle.width, height: rectangle.height,
          middle: rectangle.top + rectangle.height / 2};
      };
      const rectangle = dialog.getBoundingClientRect();
      return {head: bounds('.connect-head'), title: bounds('#connect-title'),
        close: bounds('.connect-head button'), bottom: bounds('#connect-close'),
        dialog: {left: rectangle.left, right: rectangle.right, top: rectangle.top, bottom: rectangle.bottom},
        viewport: {width: innerWidth, height: innerHeight},
        overflow: dialog.scrollWidth > dialog.clientWidth};
    }""")


def verify_case(browser, width, locale):
    context = browser.new_context(viewport={"width": width, "height": 780}, locale=locale)
    context.route("**/connect/**", connect_fixture)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    case = f"{width}px {locale}"
    try:
        page.goto(URL + "/old?lang=" + locale)
        expect(page.locator("html")).to_have_attribute("lang", locale)
        open_pairing(page)
        bounds = geometry(page)
        head, title, close = bounds["head"], bounds["title"], bounds["close"]
        check(case + ": the title and header Close share one row", abs(title["middle"] - close["middle"]) <= 1, bounds)
        check(case + ": header Close follows the title", close["left"] >= title["right"] + 8, bounds)
        check(case + ": header Close stays at the right edge", 12 <= head["right"] - close["right"] <= 20, bounds)
        check(case + ": header Close provides a touch target", close["width"] >= 44 and close["height"] >= 44, bounds)
        check(case + ": the header stays compact", head["height"] <= 80, bounds)
        dialog, viewport = bounds["dialog"], bounds["viewport"]
        check(
            case + ": the dialog fits the viewport",
            dialog["left"] >= 0
            and dialog["right"] <= viewport["width"]
            and dialog["top"] >= 0
            and dialog["bottom"] <= viewport["height"]
            and not bounds["overflow"],
            bounds,
        )
        check(case + ": bottom Close stays inside the dialog", bounds["bottom"]["bottom"] <= dialog["bottom"], bounds)
        if "--screenshots" in sys.argv:
            page.locator("#connect-dialog").screenshot(path=f"/tmp/open-imagine-connect-dialog-{width}-{locale}.png")
        page.locator("#connect-dialog .connect-head button").click()
        expect(page.locator("#connect-dialog")).to_be_hidden()
        check(case + ": header Close closes the dialog", True)
        open_pairing(page)
        page.locator("#connect-close").click()
        expect(page.locator("#connect-dialog")).to_be_hidden()
        check(case + ": bottom Close closes the dialog", True)
        open_pairing(page)
        page.keyboard.press("Escape")
        expect(page.locator("#connect-dialog")).to_be_hidden()
        check(case + ": Escape closes the dialog", True)
        check(case + ": no script errors occur", errors == [], errors)
    finally:
        context.close()


I18N = Path(__file__).resolve().parents[2] / "studio/l4_frameworks_and_drivers/web/i18n"
# What the Android app adds before the page loads: its bridge. It sets the flag after the load.
BRIDGE = "window.PhoneBridge = {postMessage: (m) => (window.__posted = window.__posted || []).push(m)};"
DOT_COLOR = "getComputedStyle(document.querySelector('.settings-phone-app-dot')).backgroundColor"
MODEL_NAME = """() => {
  const name = document.querySelector('#backend-toggle .name');
  return {text: name.textContent, truncated: name.scrollWidth > name.clientWidth};
}"""


def verify_phone_app(browser, width, locale, in_app, touch=None):
    words = json.loads((I18N / f"{locale}.json").read_text(encoding="utf-8"))
    # A phone is a touch screen at phone width. A narrow window on the host is not.
    touch = width < 600 if touch is None else touch
    context = browser.new_context(viewport={"width": width, "height": 780}, locale=locale, has_touch=touch)
    if in_app:
        context.add_init_script(BRIDGE)
    page = context.new_page()
    case = f"{width}px {locale} {'in the app' if in_app else 'in a browser'}{'' if touch == (width < 600) else ', no touch'}"
    try:
        page.goto(URL + "/old?lang=" + locale)
        page.wait_for_function("!document.querySelector('#backend-toggle').disabled")
        if in_app:
            page.evaluate("document.documentElement.dataset.phoneApp = 'reachable'")
        name = page.evaluate(MODEL_NAME)
        check(case + ": the model name shows in full", not name["truncated"], name)
        check(case + ": the header holds no phone control", page.locator(".topbar #phone-connection").count() == 0)
        open_settings(page, "phone")
        pair = page.locator("#settings-panel-phone .settings-card:has(#settings-phone-open)")
        check(case + ": one pairing card exists", pair.count() == 1, pair.count())
        # The pairing code stays on a computer: never in the app, and not on a touch phone.
        phone = width < 600 and touch
        if in_app or phone:
            check(case + ": the pairing card is hidden", pair.is_hidden())
        else:
            check(case + ": the pairing card shows", pair.is_visible())
        local = page.locator("#settings-phone-local")
        if phone and not in_app:
            check(case + ": a phone browser says where pairing happens", local.is_visible())
            check(case + ": in the page's language", local.inner_text() == words["connect.local"], local.inner_text())
        else:
            check(case + ": no host-computer line", local.is_hidden())
        row = page.locator("#settings-phone-app")
        if not in_app:
            check(case + ": the app's connection row is absent", row.is_hidden())
            return
        check(case + ": the app's connection row shows", row.is_visible())
        state = page.locator("#settings-phone-app-state")
        expect(state).to_have_text(words["settings.phoneAppReachable"])
        check(case + ": the row says the studio answers", True)
        dot = page.evaluate(DOT_COLOR)
        check(case + ": the row's dot is green", dot == "rgb(59, 107, 74)", dot)
        # The dialog opens with a scale animation, which shrinks every box it measures.
        page.wait_for_function("document.getAnimations().length === 0")
        options = page.locator("#settings-phone-app-options")
        box = options.bounding_box()
        check(case + ": Options gives a 44 px target", box["width"] >= 44 and box["height"] >= 44, box)
        check(case + ": Options is in the page's language", options.inner_text() == words["settings.phoneAppOptions"])
        options.click()
        check(case + ": Options opens the app's sheet", page.evaluate("window.__posted") == ["connection"])
        page.evaluate("document.documentElement.dataset.phoneApp = 'reconnecting'")
        expect(state).to_have_text(words["settings.phoneAppReconnecting"])
        check(case + ": the row follows an outage", True)
        dot = page.evaluate(DOT_COLOR)
        check(case + ": the row's dot turns amber", dot == "rgb(154, 107, 47)", dot)
        page.evaluate("document.documentElement.dataset.phoneApp = 'unreachable'")
        expect(state).to_have_text(words["settings.phoneAppUnreachable"])
        check(case + ": the row says when recovery gives up", True)
        dot = page.evaluate(DOT_COLOR)
        check(
            case + ": the row's dot leaves amber when recovery gives up",
            dot not in ("rgb(59, 107, 74)", "rgb(154, 107, 47)"),
            dot,
        )
    except Exception as error:
        check(case + ": the phone app row", False, str(error))
    finally:
        context.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    try:
        # A phone never opens the pairing dialog, so its layout is checked at desktop width.
        for locale in ("en", "zh-TW"):
            verify_case(browser, 1440, locale)
        verify_first_pairing(browser)
        for locale, in_app in product(("en", "zh-TW"), (False, True)):
            verify_phone_app(browser, 390, locale, in_app)
        verify_phone_app(browser, 1440, "en", True)
        verify_phone_app(browser, 1440, "en", False)
        verify_phone_app(browser, 550, "en", False, touch=False)
    finally:
        browser.close()

if FAILURES:
    raise SystemExit(f"{len(FAILURES)} pairing-dialog checks failed")
