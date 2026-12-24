"""A run on a model that is not downloaded yet downloads it first, then runs.

Usage: uv run --with playwright python tests/e2e/verify_first_run.py <port>

Start the server with `uv run studio --stub --port <port>`. The stub reads every model as
ready, so this check serves the model list with the model missing until its prepare, which
it mocks, succeeds. A single image is a form post, so the page checks that list before it
sends one. Every other request reads the refusal the real server sends, which this check
also mocks. The run that follows a prepare goes to the stub for real.
"""

import json
import sys
import urllib.request

from playwright.sync_api import expect, sync_playwright

URL = f"http://127.0.0.1:{sys.argv[1]}"
with urllib.request.urlopen(URL + "/api/v1/studio") as answer:
    ACTIVE_IMAGE = json.load(answer)["image"]["active"]
PREPARE_ID = "first-run-prepare"
REFUSAL = {
    "error": f"{ACTIVE_IMAGE} is not downloaded yet.",
    "code": "model_not_ready",
    "backend": ACTIVE_IMAGE,
}


def fulfill(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


class Server:
    """The answers the page reads, with the model missing until its prepare succeeds."""

    def __init__(self, page):
        self.ready = False
        self.prepare = {"status": "queued", "queue_position": 2}
        self.prepares = []
        self.runs = []
        self.cancels = 0
        page.route("**/api/v1/models", self.models)
        page.route("**/api/v1/operations", self.operations)
        page.route(f"**/api/v1/operations/{PREPARE_ID}", self.prepare_status)
        page.route(f"**/api/v1/operations/{PREPARE_ID}/cancel", self.cancel)
        page.route("**/generate", self.image_run)

    def models(self, route):
        model = {"id": ACTIVE_IMAGE, "workspace": "image", "name": "First run model", "bytes": 3 * 10**9}
        model |= {"state": "ready", "missing": []} if self.ready else {"state": "missing", "missing": ["Weights"]}
        fulfill(route, {"models": [model]})

    def operations(self, route):
        if route.request.method != "POST":
            route.continue_()
            return
        self.prepares.append(route.request.post_data_json)
        fulfill(route, {"id": PREPARE_ID}, status=202)

    def prepare_status(self, route):
        if self.prepare["status"] == "gone":
            fulfill(route, {"error": "Unknown operation"}, status=404)
            return
        progress = {"stage": "engine" if self.prepare["status"] == "running" else "queued"}
        fulfill(route, {"id": PREPARE_ID, "kind": "prepare", "started_at": 0, "progress": progress} | self.prepare)

    def cancel(self, route):
        self.cancels += 1
        self.prepare = {"status": "cancelled"}
        route.fulfill(status=204, body="")

    def image_run(self, route):
        self.runs.append(route.request.post_data)
        route.continue_()

    def end(self, status, error=None, ready=None):
        self.ready = status == "succeeded" if ready is None else ready
        self.prepare = {"status": status, "error": error}


def open_page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    server = Server(page)
    page.goto(URL + "/old?workspace=image")
    page.wait_for_function('typeof kept !== "undefined" && Boolean(kept)')
    return page, server, errors


def press_generate(page):
    page.fill("#prompt", "a pear on a table")
    page.dispatch_event("#prompt", "input")
    expect(page.locator("#go")).to_be_enabled()
    page.click("#go")


def check_a_first_run_downloads_then_runs(browser):
    page, server, errors = open_page(browser)
    expect(page.locator("#image-footer")).to_be_visible()
    expect(page.locator("#model-download")).to_be_hidden()
    print("PASS a model that is not downloaded keeps its run button", flush=True)

    press_generate(page)
    progress = page.locator("#model-download-progress")
    expect(progress.locator(".main")).to_contain_text("position 2", timeout=10000)
    expect(progress.locator(".sub")).to_contain_text("3 GB on disk")
    expect(page.locator("#image-footer")).to_be_hidden()
    assert server.prepares == [{"kind": "prepare", "workspace": "image", "backend": ACTIVE_IMAGE}], server.prepares
    print("PASS the press starts the download and shows its queue position", flush=True)

    server.prepare = {"status": "running"}
    expect(progress.locator(".main")).to_contain_text("Downloading", timeout=10000)
    assert server.runs == [], server.runs
    with page.expect_response(lambda answer: answer.url.endswith("/generate"), timeout=20000) as sent:
        server.end("succeeded")
    assert sent.value.status == 200 and 'class="err"' not in sent.value.text(), sent.value.text()[:300]
    assert len(server.runs) == 1 and "prompt=a%20pear%20on%20a%20table" in server.runs[0], server.runs
    expect(page.locator("#image-footer")).to_be_visible()
    expect(page.locator("#model-download")).to_be_hidden()
    assert not errors, errors
    print("PASS the run is sent once the download ends, and the stub renders it", flush=True)
    page.close()


def check_a_cancel_sends_no_run(browser):
    page, server, errors = open_page(browser)
    press_generate(page)
    cancel = page.locator("#model-download .download-cancel")
    expect(cancel).to_be_visible(timeout=10000)
    cancel.click()
    expect(page.locator("#toasts")).to_contain_text("cancelled", timeout=10000)
    assert server.cancels == 1 and server.runs == [], (server.cancels, server.runs)
    expect(page.locator("#image-footer")).to_be_visible()
    assert not errors, errors
    print("PASS a cancelled download sends no run", flush=True)
    page.close()


def check_a_prepare_that_finishes_after_its_cancel_sends_no_run(browser):
    """A load on the studio's own thread cannot be killed, so a prepare can succeed after
    the press. The person said stop: the run waiting on it must not go."""
    page, server, errors = open_page(browser)
    page.unroute(f"**/api/v1/operations/{PREPARE_ID}/cancel")

    def accept_but_finish(route):
        server.cancels += 1
        route.fulfill(status=204, body="")

    page.route(f"**/api/v1/operations/{PREPARE_ID}/cancel", accept_but_finish)
    press_generate(page)
    cancel = page.locator("#model-download .download-cancel")
    expect(cancel).to_be_visible(timeout=10000)
    cancel.click()
    page.wait_for_function("() => document.querySelector('#model-download').cancelledOperation !== ''")
    server.end("succeeded")
    expect(page.locator("#toasts")).to_contain_text("cancelled", timeout=10000)
    page.wait_for_timeout(500)
    assert server.cancels == 1 and server.runs == [], (server.cancels, server.runs)
    assert not errors, errors
    print("PASS a prepare that finishes after its Cancel sends no run", flush=True)
    page.close()


def check_a_run_keeps_the_prepare_it_waits_on(browser):
    """Another tab's prepare of the shown model must not take the footer, or the run would
    settle with that prepare's outcome."""
    page, server, errors = open_page(browser)
    foreign = []
    page.route("**/api/v1/operations/foreign-prepare", lambda route: foreign.append(1) or route.abort())
    press_generate(page)
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    page.unroute("**/api/v1/models")
    page.route(
        "**/api/v1/models",
        lambda route: fulfill(
            route,
            {
                "models": [
                    {
                        "id": ACTIVE_IMAGE,
                        "workspace": "image",
                        "name": "First run model",
                        "bytes": 1,
                        "state": "ready" if server.ready else "preparing",
                        "missing": [],
                        "operation": "foreign-prepare",
                    }
                ]
            },
        ),
    )
    page.wait_for_timeout(3500)
    assert foreign == [], "the page followed another prepare while a run waited on its own"
    with page.expect_response(lambda answer: answer.url.endswith("/generate"), timeout=20000):
        server.end("succeeded")
    assert len(server.runs) == 1, server.runs
    assert not errors, errors
    print("PASS a run keeps the prepare it waits on", flush=True)
    page.close()


def check_a_failed_late_list_read_does_not_wipe_a_newer_list(browser):
    page, _server, errors = open_page(browser)
    unready = page.evaluate(
        """async backend => {
          const download = document.getElementById('model-download');
          const real = window.fetch;
          let fail;
          window.fetch = (url, init) => {
            if (String(url).includes('/api/v1/models') && !fail) {
              return new Promise((resolve, reject) => { fail = () => reject(new TypeError('dropped')); });
            }
            return real(url, init);
          };
          const older = download.refresh();
          await download.refresh();
          fail();
          await older;
          window.fetch = real;
          return download.unready(backend);
        }""",
        ACTIVE_IMAGE,
    )
    assert unready is True, "a late failure wiped the newer list, so a missing model read ready"
    assert not errors, errors
    print("PASS a model list read that fails late does not wipe a newer one", flush=True)
    page.close()


def check_a_failed_download_names_its_reason(browser):
    page, server, errors = open_page(browser)
    press_generate(page)
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    server.end("failed", "401 Client Error: accept the model terms on Hugging Face")
    expect(page.locator("#toasts")).to_contain_text("accept the model terms", timeout=10000)
    assert server.runs == [], server.runs
    expect(page.locator("#image-footer")).to_be_visible()
    assert not errors, errors
    print("PASS a failed download shows its reason and sends no run", flush=True)
    page.close()


def check_a_lost_download_ends_the_wait(browser):
    """A studio restart forgets the prepare. The page must stop waiting on it."""
    page, server, errors = open_page(browser)
    press_generate(page)
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    server.prepare = {"status": "gone"}
    expect(page.locator("#toasts")).to_contain_text("restarted", timeout=10000)
    expect(page.locator("#image-footer")).to_be_visible()
    assert server.runs == [], server.runs
    assert not errors, errors
    print("PASS a download the studio forgot ends the wait and sends no run", flush=True)
    page.close()


def check_a_model_still_missing_is_not_prepared_again(browser):
    page, server, errors = open_page(browser)
    press_generate(page)
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    server.end("succeeded", ready=False)
    expect(page.locator("#toasts")).to_contain_text("still reads as not downloaded", timeout=10000)
    page.wait_for_timeout(3000)
    assert len(server.prepares) == 1 and server.runs == [], (server.prepares, server.runs)
    assert not errors, errors
    print("PASS a prepare that leaves the model missing starts no second one", flush=True)
    page.close()


def check_a_second_press_during_the_download_sends_one_run(browser):
    page, server, errors = open_page(browser)
    press_generate(page)
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    page.focus("#prompt")
    page.keyboard.press("ControlOrMeta+Enter")
    page.keyboard.press("ControlOrMeta+Enter")
    with page.expect_response(lambda answer: answer.url.endswith("/generate"), timeout=20000):
        server.end("succeeded")
    page.wait_for_timeout(3000)
    assert len(server.prepares) == 1 and len(server.runs) == 1, (server.prepares, server.runs)
    assert not errors, errors
    print("PASS presses during the download send the run once", flush=True)
    page.close()


def check_a_refusal_for_another_model_waits_for_nothing(browser):
    """One prepare at a time: a refusal naming a second model does not drop the first."""
    page, server, errors = open_page(browser)
    page.route("**/other-run", lambda route: fulfill(route, REFUSAL | {"backend": "other_model"}, status=409))
    page.route(
        "**/first-run",
        lambda route: fulfill(
            route, REFUSAL if not server.ready else {"ok": True}, status=409 if not server.ready else 200
        ),
    )
    page.evaluate(
        """() => {
          const download = document.getElementById('model-download');
          window.firstAnswer = download.post('/first-run', {method: 'POST', body: '{}'}).then(answer => answer.json());
        }"""
    )
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    other = page.evaluate(
        """() => document.getElementById('model-download')
          .post('/other-run', {method: 'POST', body: '{}'}).then(answer => answer.json())"""
    )
    assert "is downloading" in other["error"] and len(server.prepares) == 1, (other, server.prepares)
    server.end("succeeded")
    first = page.evaluate("() => window.firstAnswer")
    assert first == {"ok": True}, first
    assert not errors, errors
    print("PASS a second model's refusal waits for nothing, and the first run still goes", flush=True)
    page.close()


def check_an_older_model_list_does_not_win(browser):
    page, server, errors = open_page(browser)
    server.ready = True
    unready = page.evaluate(
        """async backend => {
          const download = document.getElementById('model-download');
          const real = window.fetch;
          let release;
          window.fetch = (url, init) => {
            if (String(url).includes('/api/v1/models') && !release) {
              const stale = {models: [{id: backend, workspace: 'image', name: 'x', state: 'missing', bytes: 0, missing: ['Weights']}]};
              return new Promise(resolve => {
                release = () => resolve(new Response(JSON.stringify(stale), {headers: {'Content-Type': 'application/json'}}));
              });
            }
            return real(url, init);
          };
          const older = download.refresh();
          await download.refresh();
          release();
          await older;
          window.fetch = real;
          return download.unready(backend);
        }""",
        ACTIVE_IMAGE,
    )
    assert unready is False, unready
    assert not errors, errors
    print("PASS a model list that answers late does not undo a newer one", flush=True)
    page.close()


def check_two_requests_share_one_download(browser):
    """A rewrite and a run pressed during one download wait on the same prepare."""
    page, server, errors = open_page(browser)
    answers = {"/rewrite": 0}

    def rewrite(route):
        answers["/rewrite"] += 1
        # The rewrite route answers a failure with 200 and a JSON error.
        fulfill(route, REFUSAL if not server.ready else {"prompt": "a longer pear"})

    page.route("**/rewrite", rewrite)
    page.evaluate(
        """() => {
          const download = document.getElementById('model-download');
          window.firstRunAnswers = Promise.all([
            download.post('/rewrite', {method: 'POST', body: new URLSearchParams({prompt: 'a pear'})}),
            download.post('/rewrite', {method: 'POST', body: new URLSearchParams({prompt: 'a pear'})}),
          ]).then(answers => Promise.all(answers.map(answer => answer.json())));
        }"""
    )
    expect(page.locator("#model-download-progress")).to_be_visible(timeout=10000)
    server.end("succeeded")
    answers_after = page.evaluate("() => window.firstRunAnswers")
    assert answers_after == [{"prompt": "a longer pear"}] * 2, answers_after
    assert len(server.prepares) == 1 and answers["/rewrite"] == 4, (server.prepares, answers)
    assert not errors, errors
    print("PASS two refused requests share one download and are each sent again", flush=True)
    page.close()


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    check_a_first_run_downloads_then_runs(browser)
    check_a_cancel_sends_no_run(browser)
    check_a_prepare_that_finishes_after_its_cancel_sends_no_run(browser)
    check_a_failed_download_names_its_reason(browser)
    check_a_lost_download_ends_the_wait(browser)
    check_a_model_still_missing_is_not_prepared_again(browser)
    check_a_second_press_during_the_download_sends_one_run(browser)
    check_a_refusal_for_another_model_waits_for_nothing(browser)
    check_an_older_model_list_does_not_win(browser)
    check_a_failed_late_list_read_does_not_wipe_a_newer_list(browser)
    check_a_run_keeps_the_prepare_it_waits_on(browser)
    check_two_requests_share_one_download(browser)
    browser.close()
