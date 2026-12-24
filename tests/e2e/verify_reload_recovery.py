"""A reload keeps the page working: the gallery returns and a batch takes the operations route.

Firefox restores a form field's value on reload. The form draws itself before the region
module is ready, and its draw asks the region handle the run blocker's questions. The
page's fallback region handle must answer them. When it does not, the form's configure
throws, `formApi` and `run` stay null, the store's ready handler throws, and the page
shows these four faults:

  - the strip stays empty although the kept images are still in the browser
  - a count-2 Generate goes to the legacy `/generate` route
  - `run.snapshotInputs` throws because `run` is null
  - the module ready handlers report page errors as they read a null handle

This check drives what a user sees after a reload: the kept frames return to the strip,
the page reports no error, and a count-2 Generate posts to `/image/operations`.

Run against `uv run studio --stub --port <port> --all-backends`.
`uv run --with playwright python tests/e2e/verify_reload_recovery.py <port> [--firefox|--webkit]`

Chromium is the default. The defect showed on Firefox because only Firefox restores the
form field, so run this check on both engines.
"""

import sys
import time

from playwright.sync_api import sync_playwright

PORT = int(sys.argv[1])
BASE = f"http://127.0.0.1:{PORT}"
ENGINE = "firefox" if "--firefox" in sys.argv else "webkit" if "--webkit" in sys.argv else "chromium"
PROMPT = "reload recovery"


# The gallery keeps each image as a Blob in IndexedDB, so a reload can restore it. WebKit on
# this host refuses to store a Blob there ("Error preparing Blob/File data to be stored in
# object store"), so the reload-gallery part of this check cannot run on it. The guard says so
# instead of reading a platform limit as a page fault.
CAN_STORE_BLOBS = """
async () => {
  let db;
  try {
    db = await new Promise((resolve, reject) => {
      const request = indexedDB.open('studio-reload-probe', 1);
      request.onupgradeneeded = () => request.result.createObjectStore('s');
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    await new Promise((resolve, reject) => {
      const transaction = db.transaction('s', 'readwrite');
      transaction.objectStore('s').put(new Blob(['x'], {type: 'image/png'}), 'k');
      transaction.oncomplete = resolve;
      transaction.onabort = () => reject(transaction.error);
    });
    return true;
  } catch (error) {
    return false;
  } finally {
    try { db?.close(); indexedDB.deleteDatabase('studio-reload-probe'); } catch (error) {}
  }
}
"""


def ready(page, seconds=20):
    """Wait until the form and the run handles exist, and return what the page published.

    `typeof null` is "object", so this asks whether each handle is there, not only its
    type. A null `formApi` or `run` is exactly the fault this check guards.
    """
    deadline = time.time() + seconds
    state = None
    while time.time() < deadline:
        state = page.evaluate("({form: Boolean(formApi), run: Boolean(run), gallery: Array.isArray(gallery)})")
        if state == {"form": True, "run": True, "gallery": True}:
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"{ENGINE}: the page never became ready after the reload: {state}")


def frames(page):
    """The kept frames the strip draws, which is what a user counts."""
    return page.locator("#strip .frame").count()


def wait_for_frames(page, count, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if frames(page) == count:
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"{ENGINE}: the strip drew {frames(page)} frames, expected {count}")


def set_steps(page):
    panel = page.locator("#advanced")
    if panel.get_attribute("open") is None:
        page.locator("#advanced summary").click()
    steps = page.locator("#steps")
    if steps.is_visible() and steps.is_editable():
        steps.fill("2")
    if page.locator("#advanced").get_attribute("open") is not None:
        page.locator("#advanced summary").click()


def set_count(page, count):
    toggle = page.locator("#count-toggle")
    toggle.scroll_into_view_if_needed()
    toggle.click()
    page.get_by_role("menuitemradio", name=f"{count} images", exact=True).click()


def run_batch(page, prompt):
    # The count goes first. The prompt grows as it is typed and moves the controls
    # below it; a click whose target moves between the press and the release raises
    # no click event in WebKit. With the count set first, the menu is stable.
    set_count(page, 2)
    page.locator("#prompt").fill(prompt)
    page.dispatch_event("#prompt", "input")
    page.wait_for_timeout(400)
    page.locator("#go").scroll_into_view_if_needed()
    page.locator("#go").click()
    # The button carries the run state, and it reads busy until the batch ends.
    page.locator("#go[data-state='busy']").wait_for(state="visible", timeout=30000)
    page.locator("#go[data-state='idle']").wait_for(state="visible", timeout=120000)


with sync_playwright() as tool:
    browser = getattr(tool, ENGINE).launch()
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    errors = []
    posts = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "request",
        lambda request: (
            posts.append(request.url)
            if request.method == "POST"
            and (request.url.endswith("/generate") or request.url.endswith("/image/operations"))
            else None
        ),
    )

    page.goto(BASE + "/old", wait_until="load")
    ready(page)
    if not page.evaluate(CAN_STORE_BLOBS):
        print(
            f"NOTE {ENGINE}: this browser cannot store a Blob in IndexedDB, "
            "so the gallery cannot survive a reload here.",
            flush=True,
        )
        browser.close()
        raise SystemExit(0)
    set_steps(page)
    run_batch(page, PROMPT)
    wait_for_frames(page, 2)
    assert posts == [f"{BASE}/image/operations"], f"{ENGINE}: the first batch used {posts}"
    print(f"PASS {ENGINE}: the first batch kept 2 frames and used {posts[-1]}.", flush=True)

    errors.clear()
    posts.clear()
    page.reload(wait_until="load")
    ready(page)
    wait_for_frames(page, 2)
    print(f"PASS {ENGINE}: the reload drew the 2 kept frames again.", flush=True)

    toasts = page.locator("toast-host .toast").all_inner_texts()
    assert not any("could not keep the input settings" in text for text in toasts), toasts
    assert not errors, errors
    print(f"PASS {ENGINE}: the reload reported no page error.", flush=True)

    run_batch(page, PROMPT)
    wait_for_frames(page, 4)
    assert posts == [f"{BASE}/image/operations"], f"{ENGINE}: the batch after the reload used {posts}"
    assert not errors, errors
    print(f"PASS {ENGINE}: the batch after the reload used {posts[-1]} and kept 4 frames.", flush=True)

    browser.close()
