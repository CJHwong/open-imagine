"""Check what the form keeps after a finished run, in every workspace, with Keep on and off.
Run against a fresh stub that offers every backend, and restart it before each run, because
the check switches the server's models:

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_keep_after_run.py <port>

By the user's decision of 2026-12-12 (D1 option B), a finished run keeps the prompt, the seed,
the Look and the references, so the next run is one press. Settings tuned for one run still
go back to their defaults: the negative, the count, the LoRAs, steps and guidance.
"""

import io
import struct
import sys
import wave
import zlib

from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f": {detail}"), flush=True)
    if not condition:
        failures.append(name)


def png(red, size=8):
    raw = b"".join(b"\x00" + bytes((red, 80, 160)) * size for _ in range(size))
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)),
        (b"IDAT", zlib.compress(raw)),
        (b"IEND", b""),
    ]
    body = b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )
    return b"\x89PNG\r\n\x1a\n" + body


def picture(name, red):
    return {"name": name, "mimeType": "image/png", "buffer": png(red)}


def tone(seconds, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(rate)
        track.writeframes(b"".join(struct.pack("<h", 4000 if (i // 40) % 2 else -4000) for i in range(seconds * rate)))
    return buffer.getvalue()


def use(browser, workspace, backend):
    """Set the server's model for a workspace, the way the model menu does."""
    page = browser.new_page()
    page.goto(f"{BASE}/?lang=en&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    endpoint = {"image": "/backend", "video": "/video/backend", "voice": "/voice/backend", "music": "/music/backend"}
    status = page.evaluate(
        "async ([path, id]) => (await fetch(path, {method: 'POST', body: new URLSearchParams({backend: id})})).status",
        [endpoint[workspace], backend],
    )
    page.close()
    if status != 200:
        raise RuntimeError(f"the {workspace} switch to {backend} answered {status}")


def open_page(browser, workspace, keep, label):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(f"localStorage.setItem('studio-keep', '{'on' if keep else 'off'}')")
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"{label}: {error}"))
    page.goto(f"{BASE}/?lang=en&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(500)
    return context, page


def reload(page):
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)


def reset(page):
    """Press the form's Reset and accept its confirm."""
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.wait_for_timeout(500)


def pick_first_look(page, rows):
    """Pick the first real option of the first Look row. The row's first item is "none"."""
    page.locator(f"{rows} .look-row-toggle").first.click()
    page.locator(f"{rows} .look-menu [role=menuitemradio]:visible").nth(1).click()
    page.keyboard.press("Escape")


IMAGE_STATE = """() => {
  const draft = imageDraft();
  return {prompt: draft.prompt, seed: draft.seed, negative: draft.negative, count: draft.count,
    look: draft.look, loras: draft.loras.length, references: draft.references.length,
    eachText: draft.eachText, steps: draft.params.steps, mode: draft.mode};
}"""


def image_case(browser, keep):
    label = "image keep on" if keep else "image keep off"
    use(browser, "image", "qwen_image_2_1")
    context, page = open_page(browser, "image", keep, label)
    page.locator("label[for=mode-edit]").click()
    page.set_input_files("#reference", [picture("left.png", 30), picture("right.png", 220)])
    page.wait_for_function("() => imageDraft().references.length === 2")
    page.fill("#prompt", "Put the cup on the table.")
    page.evaluate(
        """() => {
          const set = (id, value) => { const node = document.getElementById(id); node.value = value;
            node.dispatchEvent(new Event('input', {bubbles: true})); };
          set('seed', '4242'); set('negative', 'blur'); set('steps', '3');
        }"""
    )
    pick_first_look(page, "#look-rows")
    before = page.evaluate(IMAGE_STATE)
    check(f"{label}: the form holds a Look before the run", bool(before["look"]), before)
    default_steps = page.evaluate("() => String(MODES.edit.params.find(param => param.id === 'steps').default)")
    page.click("#go")
    page.wait_for_function("() => busy()", timeout=15000)
    page.wait_for_function("() => !busy() && !sharedOperation", timeout=60000)
    page.wait_for_timeout(1000)

    def read_and_check(when):
        after = page.evaluate(IMAGE_STATE)
        check(f"{label}: {when} keeps the prompt", after["prompt"] == before["prompt"], after)
        check(f"{label}: {when} keeps the seed", after["seed"] == "4242", after)
        check(f"{label}: {when} keeps the Look", after["look"] == before["look"], (before["look"], after["look"]))
        check(f"{label}: {when} keeps both references", after["references"] == 2, after)
        check(f"{label}: {when} keeps the mode", after["mode"] == "edit", after)
        check(f"{label}: {when} empties the negative", after["negative"] == "", after)
        check(f"{label}: {when} puts steps back to the default", after["steps"] == default_steps, after)
        check(f"{label}: {when} puts the count back to 1", after["count"] == "1", after)
        shown = page.locator("#refs .thumb:not(.import-busy)").count()
        check(f"{label}: {when} shows both references", shown == 2, shown)

    read_and_check("a finished run")
    stage = page.evaluate("() => ({view, result: gallery[0]?.id ?? null})")
    check(f"{label}: the stage shows the run's result", stage["view"] == stage["result"] is not None, stage)
    if keep:
        reload(page)
        read_and_check("a reload after the run")
    reset(page)
    after = page.evaluate(IMAGE_STATE)
    check(
        f"{label}: Reset still empties the seed, the Look and the references",
        after["seed"] == "" and after["look"] == {} and after["references"] == 0 and after["prompt"] == "",
        after,
    )
    context.close()


def each_words_case(browser, keep):
    """Per-image words belong to their pictures, so a run that keeps the pictures keeps them."""
    label = "image each keep on" if keep else "image each keep off"
    use(browser, "image", "qwen_image_2_1")
    context, page = open_page(browser, "image", keep, label)
    page.locator("label[for=mode-edit]").click()
    page.set_input_files("#reference", [picture("left.png", 30), picture("right.png", 220)])
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 2")
    page.locator('#each-choice input[value="1"]').check(force=True)
    page.wait_for_function("() => document.querySelectorAll('#each-rows textarea').length === 2")
    for place, words in ((0, "turn it blue"), (1, "add snow")):
        row = page.locator("#each-rows textarea").nth(place)
        row.fill(words)
        row.dispatch_event("input")
    page.evaluate("() => { const steps = document.getElementById('steps'); steps.value = '3'; }")
    page.wait_for_timeout(400)
    page.click("#go")
    page.wait_for_function("() => busy()", timeout=15000)
    page.wait_for_function("() => !busy() && !sharedOperation", timeout=90000)
    page.wait_for_timeout(1000)
    words = ["turn it blue", "add snow"]

    def rows():
        return page.evaluate(
            "() => ({rows: [...document.querySelectorAll('#each-rows textarea')].map(row => row.value),"
            " pictures: imageDraft().references.length, eachText: Object.values(imageDraft().eachText)})"
        )

    def kept(state):
        return state["rows"] == words and state["pictures"] == 2 and sorted(state["eachText"]) == sorted(words)

    check(f"{label}: a finished run keeps each picture and its own words", kept(rows()), rows())
    if keep:
        reload(page)
        check(f"{label}: a reload after the run keeps each picture and its own words", kept(rows()), rows())
    context.close()


VIDEO_STATE = """() => {
  const draft = videoDraft();
  return {prompt: draft.prompt, seed: draft.seed, look: draft.look,
    stills: draft.assets.imageReferences.length, audio: draft.assets.audio?.name || null};
}"""


def video_case(browser, keep):
    label = "video keep on" if keep else "video keep off"
    use(browser, "video", "ltx_2_5")
    context, page = open_page(browser, "video", keep, label)
    page.fill("#video-prompt", "A paper boat on a pond.")
    page.evaluate(
        "() => { const seed = document.getElementById('video-seed'); seed.value = '1234';"
        " seed.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    page.locator("#video-media-upload").set_input_files([picture("still.png", 90)])
    page.wait_for_function("() => document.getElementById('video-studio').imageReferences.length === 1")
    page.locator("#video-media-upload").set_input_files(
        [{"name": "track.wav", "mimeType": "audio/wav", "buffer": tone(1)}]
    )
    page.wait_for_function("() => document.getElementById('video-studio').audio !== null")
    pick_first_look(page, "#video-look-rows")
    before = page.evaluate(VIDEO_STATE)
    check(f"{label}: the form holds a Look before the run", bool(before["look"]), before)
    page.wait_for_function("() => !document.getElementById('video-generate').disabled", timeout=15000)
    page.click("#video-generate")
    page.wait_for_function("document.body.classList.contains('video-busy')", timeout=15000)
    page.wait_for_function("!document.body.classList.contains('video-busy')", timeout=90000)
    page.wait_for_timeout(1000)

    def read_and_check(when):
        after = page.evaluate(VIDEO_STATE)
        check(f"{label}: {when} keeps the prompt", after["prompt"] == before["prompt"], after)
        check(f"{label}: {when} keeps the seed", after["seed"] == "1234", after)
        check(f"{label}: {when} keeps the Look", after["look"] == before["look"], (before["look"], after["look"]))
        check(f"{label}: {when} keeps the still", after["stills"] == 1, after)
        check(f"{label}: {when} keeps the track", after["audio"] == "track.wav", after)

    read_and_check("a finished run")
    if keep:
        reload(page)
        read_and_check("a reload after the run")
    context.close()


def video_reload_case(browser):
    """With Keep on, a page reloaded during a run finds the run's end through the saved draft,
    and the form that run leaves keeps the media too."""
    label = "video reload during a run"
    use(browser, "video", "ltx_2_5")
    context, page = open_page(browser, "video", True, label)
    page.fill("#video-prompt", "A kite over a beach.")
    page.locator("#video-media-upload").set_input_files([picture("kite.png", 140)])
    page.wait_for_function("() => document.getElementById('video-studio').imageReferences.length === 1")
    page.locator("#video-media-upload").set_input_files(
        [{"name": "wind.wav", "mimeType": "audio/wav", "buffer": tone(1)}]
    )
    page.wait_for_function("() => document.getElementById('video-studio').audio !== null")
    page.wait_for_function("() => !document.getElementById('video-generate').disabled", timeout=15000)
    page.wait_for_timeout(600)
    page.click("#video-generate")
    page.wait_for_function("document.body.classList.contains('video-busy')", timeout=15000)
    page.wait_for_timeout(500)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_function("() => !sharedOperation", timeout=90000)
    page.wait_for_timeout(2000)
    after = page.evaluate(VIDEO_STATE)
    check(f"{label}: the run's end keeps the prompt", after["prompt"] == "A kite over a beach.", after)
    check(f"{label}: the run's end keeps the still", after["stills"] == 1, after)
    check(f"{label}: the run's end keeps the track", after["audio"] == "wind.wav", after)
    context.close()


VOICE_STATE = """() => ({script: voiceStudio.script, seed: String(voiceStudio.seed), count: String(voiceStudio.count),
  reference: voiceStudio.reference?.name || null, takes: voiceStudio.takesCount})"""


def voice_case(browser, keep):
    label = "voice keep on" if keep else "voice keep off"
    use(browser, "voice", "auk_flash")
    context, page = open_page(browser, "voice", keep, label)
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id === 'auk_flash' && !voiceStudio.loading")
    page.locator("label[for=voice-mode-clone]").click()
    page.evaluate(
        "() => { voiceStudio.seed = '4321'; voiceStudio.count = '2'; voiceStudio.setScript('Hello again.'); }"
    )
    page.set_input_files("#voice-reference", {"name": "tone.wav", "mimeType": "audio/wav", "buffer": tone(5)})
    page.wait_for_function("() => voiceStudio.reference && !voiceStudio.referencePending")
    page.wait_for_timeout(300)
    page.wait_for_function("() => !document.getElementById('voice-generate').disabled", timeout=15000)
    page.click("#voice-generate")
    page.wait_for_function("document.getElementById('voice-generate')?.dataset.state === 'busy'", timeout=15000)
    page.wait_for_function("() => !voiceStudio.locked", timeout=60000)
    page.wait_for_timeout(800)

    def read_and_check(when):
        after = page.evaluate(VOICE_STATE)
        check(f"{label}: {when} keeps the script", after["script"] == "Hello again.", after)
        check(f"{label}: {when} keeps the seed", after["seed"] == "4321", after)
        check(f"{label}: {when} keeps the reference", after["reference"] == "tone.wav", after)
        check(f"{label}: {when} puts the take count back to 1", after["count"] == "1", after)
        return after

    after = read_and_check("a finished run")
    if keep:
        reload(page)
        page.wait_for_function("() => !voiceStudio.loading")
        after = read_and_check("a reload after the run")
    page.wait_for_function("() => !document.getElementById('voice-generate').disabled", timeout=15000)
    page.click("#voice-generate")
    page.wait_for_function("document.getElementById('voice-generate')?.dataset.state === 'busy'", timeout=15000)
    page.wait_for_function("() => !voiceStudio.locked", timeout=60000)
    page.wait_for_timeout(800)
    takes = page.evaluate("() => voiceStudio.takesCount")
    check(f"{label}: one more press makes one more take", takes == after["takes"] + 1, (after["takes"], takes))
    context.close()


MUSIC_STATE = """() => ({style: document.getElementById('music-style').value,
  lyrics: document.getElementById('music-lyrics').value, seed: document.getElementById('music-seed').value,
  count: document.getElementById('music-count').value, steps: document.getElementById('music-steps').value,
  mode: document.getElementById('music-mode').value,
  reference: document.getElementById('music-reference-name').textContent.trim(),
  defaultSteps: String(musicStudio.capabilities?.default_steps || 32)})"""


def music_case(browser, keep):
    label = "music keep on" if keep else "music keep off"
    use(browser, "music", "yue_2")
    context, page = open_page(browser, "music", keep, label)
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.locator("#music-style").fill("Lo-fi piano")
    page.locator("#music-genre-toggle").click()
    page.locator("#music-genre-menu [data-music-genre]:visible").nth(1).click()
    page.keyboard.press("Escape")
    page.locator("#music-lyrics").fill("[Verse]\nRain on the window")
    page.locator(".music-advanced-fields").evaluate("node => { node.open = true; }")
    page.locator("#music-seed").fill("99")
    page.locator("#music-count").select_option("2")
    with page.expect_file_chooser() as chosen:
        page.locator("#music-reference-choose").click()
    chosen.value.set_files({"name": "hum.wav", "mimeType": "audio/wav", "buffer": tone(3)})
    page.wait_for_timeout(500)
    before = page.evaluate(MUSIC_STATE)
    check(f"{label}: the Look adds a genre to the style", before["style"] != "Lo-fi piano", before)
    page.click("#music-generate")
    page.wait_for_function("document.getElementById('music-generate').dataset.state === 'busy'", timeout=15000)
    page.wait_for_function("document.getElementById('music-generate').dataset.state === 'idle'", timeout=90000)
    page.wait_for_timeout(1000)

    def read_and_check(when):
        after = page.evaluate(MUSIC_STATE)
        check(f"{label}: {when} keeps the style and its Look", after["style"] == before["style"], after)
        check(f"{label}: {when} keeps the lyrics", after["lyrics"] == before["lyrics"], after)
        check(f"{label}: {when} keeps the seed", after["seed"] == "99", after)
        check(f"{label}: {when} keeps the recording", after["reference"] == "hum.wav", after)
        check(f"{label}: {when} keeps the mode the recording sets", after["mode"] == before["mode"], after)
        check(f"{label}: {when} puts the song count back to 1", after["count"] == "1", after)
        check(f"{label}: {when} puts steps back to the default", after["steps"] == after["defaultSteps"], after)

    read_and_check("a finished run")
    if keep:
        reload(page)
        read_and_check("a reload after the run")
        playable = page.evaluate(
            "async () => { await musicStudio.referenceReady; return Boolean(musicStudio.reference?.blob?.size); }"
        )
        check(f"{label}: the kept recording still has its bytes after a reload", playable, playable)
    reset(page)
    after = page.evaluate(MUSIC_STATE)
    check(
        f"{label}: Reset still empties the style, the lyrics, the seed and the recording",
        after["style"] == "" and after["lyrics"] == "" and after["seed"] == "" and after["reference"] == "",
        after,
    )
    context.close()


def main():
    with sync_playwright() as tool:
        browser = tool.chromium.launch()
        for name, case in (
            ("image keep on", lambda: image_case(browser, True)),
            ("image keep off", lambda: image_case(browser, False)),
            ("image each keep on", lambda: each_words_case(browser, True)),
            ("image each keep off", lambda: each_words_case(browser, False)),
            ("video keep on", lambda: video_case(browser, True)),
            ("video keep off", lambda: video_case(browser, False)),
            ("video reload during a run", lambda: video_reload_case(browser)),
            ("voice keep on", lambda: voice_case(browser, True)),
            ("voice keep off", lambda: voice_case(browser, False)),
            ("music keep on", lambda: music_case(browser, True)),
            ("music keep off", lambda: music_case(browser, False)),
        ):
            try:
                case()
            except Exception as error:
                check(f"{name} runs to the end", False, repr(error))
        browser.close()
    check("no page errors", not errors, errors)
    print(f"{len(failures)} failed" if failures else "all passed", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
