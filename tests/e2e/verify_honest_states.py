"""Check that each control opens on an honest default and that each state says what is true.
Run against a fresh stub that offers every backend, and restart it before each run, because
the check switches the server's models:

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_honest_states.py <port>

Each case below held a default the user did not choose, or a state that said nothing or said
the wrong thing: Edit at 1:1 beside non-square pictures, a Match chip with no picture, one
notice per refused file, a toast over Cancel, a Fast mode switch the user cannot turn off, a
clip the panel never named, a button with no time and no reason, a toast left behind on
another workspace, a grey Music button with no reason, lyrics cut without a word, a duration
that Drama-3 does not have, tabs that looked live during a run, and two reasons for one wait.
"""

import io
import struct
import subprocess
import sys
import tempfile
import wave
import zlib
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f": {detail}"), flush=True)
    if not condition:
        failures.append(name)


def png(red, width=8, height=8):
    raw = b"".join(b"\x00" + bytes((red, 80, 160)) * width for _ in range(height))
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
        (b"IDAT", zlib.compress(raw)),
        (b"IEND", b""),
    ]
    body = b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )
    return b"\x89PNG\r\n\x1a\n" + body


def picture(name, red, width=8, height=8):
    return {"name": name, "mimeType": "image/png", "buffer": png(red, width, height)}


def tone(seconds=3, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(rate)
        track.writeframes(b"".join(struct.pack("<h", 4000 if (i // 40) % 2 else -4000) for i in range(seconds * rate)))
    return buffer.getvalue()


def use(browser, workspace, backend):
    """Set the server's model for a workspace, the way the model menu does."""
    page = open_page(browser, workspace)
    endpoint = {"image": "/backend", "video": "/video/backend", "voice": "/voice/backend", "music": "/music/backend"}
    status = page.evaluate(
        "async ([path, id]) => (await fetch(path, {method: 'POST', body: new URLSearchParams({backend: id})})).status",
        [endpoint[workspace], backend],
    )
    page.close()
    if status != 200:
        raise RuntimeError(f"the {workspace} switch to {backend} answered {status}")


def open_page(browser, workspace, width=1440, height=1000, mobile=False):
    page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
    page.on("pageerror", lambda error: errors.append(f"{workspace}: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    return page


def toasts(page):
    return page.eval_on_selector_all(
        "#toasts .toast", "nodes => nodes.map(node => node.querySelector('p').textContent.trim())"
    )


def click_radio(page, selector):
    page.evaluate("selector => document.querySelector(selector).click()", selector)


def size_value(page):
    return page.eval_on_selector("#size", "select => select.value")


def ratio_chips(page):
    return page.eval_on_selector_all("size-chips button", "nodes => nodes.map(node => node.dataset.ratio)")


def edit_size_case(browser):
    use(browser, "image", "flux_3_klein")
    page = open_page(browser, "image")
    page.click("size-chips button[data-ratio='3:4']")
    generate_pick = size_value(page)
    click_radio(page, "#mode-edit")
    page.set_input_files("#reference", [picture("tall.png", 10, 8, 16), picture("wide.png", 30, 16, 8)])
    page.wait_for_timeout(600)
    check("IMG-02 Edit opens at Match beside non-square pictures", size_value(page) == "match", size_value(page))
    page.click("size-chips button[data-ratio='16:9']")
    edit_pick = size_value(page)
    click_radio(page, "#mode-generate")
    check("IMG-02 Generate gets back the size picked in Generate", size_value(page) == generate_pick, size_value(page))
    click_radio(page, "#mode-edit")
    check("IMG-02 Edit keeps the size picked in Edit", size_value(page) == edit_pick, size_value(page))
    page.close()

    use(browser, "image", "qwen_image_2_1")
    page = open_page(browser, "image")
    click_radio(page, "#mode-edit")
    resolution = page.eval_on_selector("#resolution", "select => select.value")
    check("IMG-02 Qwen Edit still opens its resolution at Match", resolution == "match", resolution)
    page.close()


def match_chip_case(browser):
    use(browser, "image", "qwen_image_2_1_turbo")
    page = open_page(browser, "image")
    check("IMG-11 Generate offers no Match chip without a picture", "match" not in ratio_chips(page), ratio_chips(page))
    page.close()
    use(browser, "image", "krea_2")
    page = open_page(browser, "image")
    offered = page.evaluate("Array.from(document.getElementById('size').options).some(o => o.value === 'match')")
    if offered:
        check(
            "IMG-11 Generate hides Match on Krea before a starting picture",
            "match" not in ratio_chips(page),
            ratio_chips(page),
        )
        page.set_input_files("#reference", [picture("start.png", 40, 8, 16)])
        page.wait_for_timeout(300)
        check(
            "IMG-11 Generate shows Match once a starting picture is in", "match" in ratio_chips(page), ratio_chips(page)
        )
        page.click("size-chips button[data-ratio='match']")
        hidden = page.locator("tier-sizes").is_hidden() and size_value(page) == "match"
        check("IMG-11 Match hides the sizes, because the shape is not a choice then", hidden, size_value(page))
    page.close()


def one_notice_case(browser):
    use(browser, "image", "flux_3_klein")
    page = open_page(browser, "image")
    click_radio(page, "#mode-edit")
    page.set_input_files("#reference", [picture(f"photo-{index}.png", 20 * index) for index in range(1, 6)])
    page.wait_for_timeout(600)
    shown = toasts(page)
    check("IMG-13 a drop over the limit gives one notice", len(shown) == 1, shown)
    page.close()


def toast_over_bar_case(browser):
    use(browser, "image", "qwen_image_2_1")
    page = open_page(browser, "image", 390, 844, mobile=True)
    page.locator('.pane-switch [data-pane="controls"]').tap()
    page.evaluate("document.getElementById('steps').value = '40'")
    page.fill("#prompt", "A red fox in snow.")
    page.evaluate("showToast('error', 'A long refusal that names every size. '.repeat(12))")
    page.locator("#go").tap()
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    page.wait_for_timeout(400)
    toast_top = page.evaluate("document.getElementById('toasts').getBoundingClientRect().top")
    bar_bottom = page.evaluate("document.getElementById('shared-operation').getBoundingClientRect().bottom")
    check(
        "IMG-04 a toast shown before a run moves below the run bar",
        toast_top >= bar_bottom,
        f"{toast_top} < {bar_bottom}",
    )
    try:
        page.locator("#shared-operation-cancel").tap(timeout=3000)
        tapped = True
    except Exception as error:
        tapped = False
        print(error)
    check("IMG-04 Cancel takes a tap while the toast is up", tapped)
    if not tapped:
        page.evaluate("document.getElementById('shared-operation-cancel').click()")
    page.wait_for_function("!busy() && !sharedOperation", timeout=20000)
    page.close()


def fast_mode_case(browser):
    use(browser, "video", "minimax_h3")
    page = open_page(browser, "video")
    page.evaluate("document.getElementById('video-fast-mode').click()")
    click_radio(page, "input[name=video-mode][value=extend]")
    page.wait_for_timeout(200)
    field_hidden = page.evaluate("document.getElementById('video-fast-field').hidden")
    check("V-2 Extend shows no Fast mode switch", field_hidden)
    summary = page.evaluate("document.getElementById('video-seed-summary').textContent")
    check("V-2 Extend's Advanced summary leaves out Fast mode", "Fast mode" not in summary, summary)
    click_radio(page, "input[name=video-mode][value=generate]")
    page.wait_for_timeout(200)
    pressed = page.get_attribute("#video-fast-mode", "aria-pressed")
    check("V-2 Generate keeps the Fast mode choice", pressed == "true", pressed)
    page.close()


def video_words_case(browser):
    use(browser, "video", "minimax_h3")
    page = open_page(browser, "video")
    title = page.inner_text("#video-media-empty strong")
    hint = page.inner_text("#video-media-empty span")
    check("V-27 H3 Generate's empty panel names clips", "clip" in title.lower(), title)
    check("V-27 H3 Generate's hint names video files", "video" in hint.lower(), hint)
    stage = page.text_content("#video-preview-content-root")
    check(
        "SH-19 the empty Video stage in Generate asks for a prompt",
        "prompt" in stage.lower() and "source video" not in stage,
        stage,
    )
    click_radio(page, "input[name=video-mode][value=edit]")
    page.wait_for_timeout(200)
    stage = page.text_content("#video-preview-content-root")
    check("SH-19 the empty Video stage in Edit still asks for a clip", "clip" in stage.lower(), stage)
    page.close()

    use(browser, "video", "ltx_2_5")
    page = open_page(browser, "video")
    title = page.inner_text("#video-media-empty strong")
    check("V-27 LTX Generate's empty panel keeps its words", title == "Add an image reference or audio", title)
    page.close()


def no_estimate_case(browser):
    """A reference clip on H3 has no measured time, so the real plan answers "unavailable"."""
    clip = Path(tempfile.mkdtemp()) / "clip.mp4"
    source = ["-f", "lavfi", "-i", "testsrc=size=256x144:rate=24", "-t", "2", "-pix_fmt", "yuv420p"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *source, str(clip), "-y"], check=True)
    use(browser, "video", "minimax_h3")
    page = open_page(browser, "video")
    plans = []
    page.on("response", lambda response: plans.append(response) if response.url.endswith("/videos/plan") else None)
    page.fill("#video-prompt", "A city at night.")
    page.locator("#video-media-upload").set_input_files([str(clip)])
    page.wait_for_timeout(3000)
    estimate = plans[-1].json()["estimate"] if plans else {}
    check("V-21 the plan for a reference clip has no estimate", estimate.get("basis") == "unavailable", estimate)
    sub = page.inner_text("#video-generate .sub")
    check("V-21 the run button says there is no estimate", "estimate" in sub.lower(), sub)
    check("V-21 the run button names why", "reference clip" in sub.lower(), sub)
    page.close()


def toast_leaves_case(browser):
    page = open_page(browser, "image")
    page.evaluate("showToast('info', 'Saved to the image gallery.')")
    page.evaluate("showToast('error', 'The image did not load.')")
    page.click("#media-video-mode")
    page.wait_for_timeout(300)
    shown = toasts(page)
    check("SH-28 a workspace's toasts leave with it", not shown, shown)
    page.close()


def music_case(browser):
    use(browser, "music", "yue_2")
    page = open_page(browser, "music")
    sub = page.inner_text("#music-generate .sub")
    check("AU-04 empty Music names the missing input", "style" in sub.lower(), sub)
    limit = page.evaluate("STUDIO.music.capabilities.max_lyrics_characters")
    page.fill("#music-style", "Lo-fi piano, 80 BPM")
    page.fill("#music-lyrics", "la " * (limit // 3 + 1))
    kept = len(page.input_value("#music-lyrics"))
    check("AU-05 lyrics over the limit stay whole", kept > limit, f"{kept} of {limit}")
    count = page.evaluate("document.getElementById('music-lyrics-count')?.textContent || ''")
    check("AU-05 a count shows against the limit", f"{limit:,}" in count or str(limit) in count, count)
    sub = page.inner_text("#music-generate .sub")
    check(
        "AU-05 the run waits and says the lyrics are too long",
        page.is_disabled("#music-generate") and "lyrics" in sub.lower(),
        sub,
    )
    page.fill("#music-lyrics", "[Verse]\nRain on the window")
    page.click("#music-generate")
    page.wait_for_function("document.getElementById('music-generate').dataset.state === 'busy'", timeout=15000)
    sub = page.inner_text("#music-generate .sub")
    check("AU-04 Music says it is generating during its own run", "generating" in sub.lower(), sub)
    page.wait_for_function("document.getElementById('music-generate').dataset.state === 'idle'", timeout=60000)
    page.close()


def voice_case(browser):
    use(browser, "voice", "drama_3")
    page = open_page(browser, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id === 'drama_3'")
    summary = page.text_content("#voice-controls details.voice-advanced summary")
    check("AU-22 Drama-3's Advanced summary names no duration", "duration" not in summary.lower(), summary)
    page.close()

    use(browser, "voice", "auk_flash")
    page = open_page(browser, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id === 'auk_flash'")
    page.locator("label[for=voice-mode-design]").click()
    page.evaluate(
        "() => { voiceStudio.setScript('Hello from the stub.'); voiceStudio.voice = 'A calm, low voice.'; voiceStudio.requestUpdate(); }"
    )
    page.wait_for_timeout(300)
    if page.is_enabled("#voice-generate"):
        page.click("#voice-generate")
        page.wait_for_function("document.getElementById('voice-generate')?.dataset.state === 'busy'", timeout=15000)
        sub = page.inner_text("#voice-go-sub")
        check("AU-04 Voice says it is generating during its own run", "another task" not in sub.lower(), sub)
        page.wait_for_function("document.getElementById('voice-generate')?.dataset.state === 'idle'", timeout=60000)
    else:
        check("AU-04 Voice's run starts", False, page.inner_text("#voice-go-sub"))
    page.close()


def run_lock_case(browser):
    use(browser, "image", "qwen_image_2_1")
    page = open_page(browser, "image")
    page.evaluate("document.getElementById('steps').value = '40'")
    page.fill("#prompt", "A blue cup on a table.")
    page.click("#go")
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    tab = page.evaluate("""(() => {
      const tab = document.getElementById('media-video-mode');
      return {disabled: tab.disabled, title: tab.title, opacity: Number(getComputedStyle(tab).opacity)};
    })()""")
    check("D2 a tab looks disabled during a run", tab["disabled"] and tab["opacity"] < 1, tab)
    check("D2 a disabled tab's title names the run", "Generating image" in tab["title"], tab)
    notice = page.inner_text("#panel-notice")
    check(
        "SH-03 the panel gives one reason during this tab's run",
        notice == "Wait for image generation to finish.",
        notice,
    )
    other = open_page(browser, "image")
    other.wait_for_function("Boolean(sharedOperation)", timeout=10000)
    other.wait_for_timeout(300)
    notice = other.inner_text("#panel-notice")
    check(
        "SH-03 another tab gives one reason for the same run", notice == "Wait for image generation to finish.", notice
    )
    other.close()
    page.click("#shared-operation-cancel")
    page.wait_for_function("!busy() && !sharedOperation", timeout=20000)
    title = page.get_attribute("#media-video-mode", "title") or ""
    check("D2 the tab's title clears after the run", title == "", title)
    page.close()


def operation_count(page):
    return page.evaluate("async () => (await (await fetch('/api/v1/state')).json()).operations.length")


def prompt_case(browser, keep):
    """D1: the prompt stays through a run and after it, and takes typing while the run goes."""
    label = "keep on" if keep else "keep off"
    use(browser, "image", "qwen_image_2_1")
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(f"localStorage.setItem('studio-keep', '{'on' if keep else 'off'}')")
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"prompt {label}: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.evaluate("document.getElementById('steps').value = '40'")
    page.fill("#prompt", "A blue cup on a table.")
    page.click("#go")
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    check(
        f"D1 {label}: the prompt stays in the box during a run",
        page.input_value("#prompt") == "A blue cup on a table.",
        page.input_value("#prompt"),
    )
    before = operation_count(page)
    page.click("#prompt")
    page.keyboard.press("End")
    page.keyboard.type(" Morning light.")
    typed = page.input_value("#prompt")
    check(f"D1 {label}: the prompt takes typing during a run", typed == "A blue cup on a table. Morning light.", typed)
    shade = page.evaluate("""(() => {
      let node = document.getElementById('prompt'), shade = 1;
      while (node) { shade *= Number(getComputedStyle(node).opacity); node = node.parentElement; }
      return shade;
    })()""")
    check(f"D1 {label}: the prompt that takes typing does not look held", shade == 1, shade)
    page.keyboard.press("Control+Enter")
    page.keyboard.press("Meta+Enter")
    page.wait_for_timeout(500)
    check(f"D1 {label}: a key press during a run starts no second run", operation_count(page) == before)
    page.click("#shared-operation-cancel")
    page.wait_for_function("!busy() && !sharedOperation", timeout=20000)
    page.wait_for_timeout(300)
    kept = page.input_value("#prompt")
    check(
        f"D1 {label}: Cancel keeps the words typed during the run",
        kept == "A blue cup on a table. Morning light.",
        kept,
    )

    page.evaluate("document.getElementById('steps').value = '2'")
    page.click("#go")
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    page.fill("#prompt", "A green cup on a table.")
    page.wait_for_function("!busy() && !sharedOperation", timeout=30000)
    page.wait_for_timeout(800)
    kept = page.input_value("#prompt")
    check(f"D1 {label}: a finished run leaves the newest prompt in the box", kept == "A green cup on a table.", kept)
    if keep:
        page.reload()
        page.wait_for_selector("#backend-toggle[aria-busy=false]")
        page.wait_for_timeout(800)
        kept = page.input_value("#prompt")
        check("D1 keep on: the kept draft holds the prompt after a reload", kept == "A green cup on a table.", kept)

    page.click("#rewrite-toggle")
    page.wait_for_function("document.getElementById('prompt').readOnly", timeout=5000)
    check(f"D1 {label}: a rewrite still holds the prompt", True)
    page.wait_for_function("!document.getElementById('prompt').readOnly", timeout=30000)
    context.close()


def video_prompt_case(browser):
    use(browser, "video", "ltx_2_5")
    page = open_page(browser, "video")
    page.fill("#video-prompt", "Waves at dusk.")
    page.click("#video-generate")
    page.wait_for_function("document.body.classList.contains('video-busy')", timeout=15000)
    page.wait_for_function("!document.body.classList.contains('video-busy')", timeout=60000)
    page.wait_for_timeout(800)
    kept = page.input_value("#video-prompt")
    check("D1 a finished video run keeps its prompt", kept == "Waves at dusk.", kept)
    page.close()


def run_words_reload_case(browser):
    """D1: with Keep on, the words typed during a run are saved as they are typed, so a reload
    during the run brings them back. No input may be lost on a reload."""
    use(browser, "image", "qwen_image_2_1")
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'on')")
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"run words reload: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.evaluate("document.getElementById('steps').value = '40'")
    page.fill("#prompt", "A red kite.")
    page.click("#go")
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    page.click("#prompt")
    page.keyboard.press("End")
    page.keyboard.type(" Over the sea.")
    page.wait_for_timeout(1000)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    kept = page.input_value("#prompt")
    check("D1 keep on: words typed during a run come back after a reload", kept == "A red kite. Over the sea.", kept)
    if page.locator("#shared-operation-cancel").is_visible():
        page.click("#shared-operation-cancel")
    page.wait_for_function("!busy() && !sharedOperation", timeout=30000)
    context.close()


def shade_of(page, element_id):
    return page.evaluate(
        """id => {
          let node = document.getElementById(id), shade = 1;
          while (node) { shade *= Number(getComputedStyle(node).opacity); node = node.parentElement; }
          return shade;
        }""",
        element_id,
    )


def other_client_case(browser):
    """D1: during another client's run, this tab's form is inert, so its prompt cannot take
    typing. It must look held: a prompt that reads as live but takes no keys is a lie."""
    use(browser, "image", "qwen_image_2_1")
    owner = open_page(browser, "image")
    owner.evaluate("document.getElementById('steps').value = '40'")
    owner.fill("#prompt", "A blue cup on a table.")
    owner.click("#go")
    owner.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    for workspace, box in (("image", "prompt"), ("video", "video-prompt")):
        other = open_page(browser, workspace)
        other.wait_for_function("Boolean(sharedOperation) && document.getElementById('form').inert", timeout=10000)
        other.wait_for_timeout(300)
        shade = shade_of(other, box)
        check(f"D1 {workspace}: another client's run dims this tab's prompt", shade < 1, shade)
        other.close()
    owner.click("#shared-operation-cancel")
    owner.wait_for_function("!busy() && !sharedOperation", timeout=20000)
    owner.close()


def keep_mid_run_case(browser):
    """D1: Keep turned on during a run keeps the words typed in that run across a reload."""
    use(browser, "image", "qwen_image_2_1")
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(
        "if (!sessionStorage.getItem('seeded')) { localStorage.setItem('studio-keep', 'off'); sessionStorage.setItem('seeded', '1'); }"
    )
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"keep mid run: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.evaluate("document.getElementById('steps').value = '40'")
    page.fill("#prompt", "A red kite.")
    page.click("#go")
    page.wait_for_selector("#shared-operation:not([hidden])", timeout=15000)
    page.click("#prompt")
    page.keyboard.press("End")
    page.keyboard.type(" Over the sea.")
    page.evaluate("setKeep(true)")
    page.wait_for_timeout(1000)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    kept = page.input_value("#prompt")
    check("D1 Keep turned on during a run keeps that run's words", kept == "A red kite. Over the sea.", kept)
    if page.locator("#shared-operation-cancel").is_visible():
        page.click("#shared-operation-cancel")
    page.wait_for_function("!busy() && !sharedOperation", timeout=30000)
    context.close()


def main():
    with sync_playwright() as tool:
        browser = tool.chromium.launch()
        for case in (
            edit_size_case,
            match_chip_case,
            one_notice_case,
            toast_over_bar_case,
            fast_mode_case,
            video_words_case,
            no_estimate_case,
            toast_leaves_case,
            music_case,
            voice_case,
            run_lock_case,
            lambda browser: prompt_case(browser, True),
            lambda browser: prompt_case(browser, False),
            run_words_reload_case,
            other_client_case,
            keep_mid_run_case,
            video_prompt_case,
        ):
            try:
                case(browser)
            except Exception as error:
                check(f"{case.__name__} runs to the end", False, repr(error))
        browser.close()
    check("no page errors", not errors, errors)
    print(f"{len(failures)} failed" if failures else "all passed", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
