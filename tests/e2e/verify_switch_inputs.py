"""Check that a model switch keeps the user's inputs. Run against a fresh stub that offers
every backend, and restart it before each run, because the check switches the server's models:

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_switch_inputs.py <port>

A switch reloads the page. Before, every Image and Video input stayed with the model it was
typed on, so the next model opened empty; with Keep off, Voice and Music lost everything.
The words, the seed, the pictures, the mode and the shape now cross the switch. Steps,
guidance and the negative stay with each model. A picture the next model cannot take stays
on the form or waits for a model that takes it, and a notice says so. Each case runs with
Keep on and with Keep off, which carries the inputs in this tab's sessionStorage alone.
"""

import base64
import io
import json
import os
import struct
import sys
import wave
import zlib

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f": {detail}"), flush=True)
    if not condition:
        failures.append(name)


def png(red, size=8, noise=False):
    """A small PNG, or a large one of noise that no compressor shrinks."""
    raw = b"".join(b"\x00" + (os.urandom(size * 3) if noise else bytes((red, 80, 160)) * size) for _ in range(size))
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)),
        (b"IDAT", zlib.compress(raw)),
        (b"IEND", b""),
    ]
    body = b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)) for kind, data in chunks
    )
    return b"\x89PNG\r\n\x1a\n" + body


def tone(seconds, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(rate)
        frames = bytearray()
        for index in range(int(seconds * rate)):
            frames += struct.pack("<h", int(8000 * ((index // 40) % 2 * 2 - 1)))
        track.writeframes(bytes(frames))
    return buffer.getvalue()


def picture(name, red, size=8, noise=False):
    return {"name": name, "mimeType": "image/png", "buffer": png(red, size, noise)}


errors = []


def open_page(context, workspace, lang="en"):
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"{workspace}: {error}"))
    page.goto(f"{BASE}/old?lang={lang}&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    return page


def switch(page, name):
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.innerText.trim() === name"
        " && document.querySelector('#backend-toggle').getAttribute('aria-busy') !== 'true'",
        arg=name,
        timeout=60000,
    )
    page.wait_for_timeout(1500)


def toasts(page):
    return page.locator("#toasts").inner_text()


def becomes_true(page, expression, timeout, arg=None):
    """Wait for `expression` to hold, and report whether it did, so a check fails rather than
    stopping the whole run."""
    try:
        page.wait_for_function(expression, arg=arg, timeout=timeout)
    except PlaywrightTimeout:
        return False
    return True


def toast_shows(page, text, timeout):
    """A toast leaves after a few seconds, so a check that samples once can miss it. During a
    reload the page has no toast box yet, which reads as no toast."""
    return becomes_true(
        page, "text => (document.getElementById('toasts')?.innerText || '').includes(text)", timeout, text
    )


def image_state(page):
    return page.evaluate(
        """() => ({
          mode: document.getElementById('mode-edit').checked ? 'edit' : 'generate',
          prompt: document.getElementById('prompt').value,
          seed: document.getElementById('seed').value,
          steps: document.getElementById('steps').value,
          negative: document.getElementById('negative').value,
          size: document.getElementById('size').value,
          references: document.querySelectorAll('#refs .thumb:not(.import-busy)').length,
          runDisabled: document.getElementById('go').disabled,
          reason: document.getElementById('go-sub').innerText,
        })"""
    )


def fill(page, selector, value):
    page.fill(selector, value)
    page.dispatch_event(selector, "input")


def open_advanced(page):
    if page.locator("#advanced").get_attribute("open") is None:
        page.click("#advanced summary")


def rewrite_refused(page):
    """Press Rewrite and report whether it stayed blocked and sent nothing to the rewriter."""
    sent = []

    def watch(request):
        if request.url.endswith("/rewrite"):
            sent.append(request.url)

    page.on("request", watch)
    button = page.locator("#rewrite-toggle")
    shown = button.is_visible()
    blocked = button.get_attribute("aria-disabled") == "true"
    if shown:
        # A blocked button reads as disabled to Playwright, so the press is forced to prove
        # that the click handler refuses it as well.
        button.click(force=True)
    page.wait_for_timeout(800)
    page.remove_listener("request", watch)
    return {"shown": shown, "blocked": blocked, "sent": len(sent)}


def image_cases(browser, keep):
    label = "keep on" if keep else "keep off"
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(f"localStorage.setItem('studio-keep', '{'on' if keep else 'off'}')")
    page = open_page(context, "image")
    if page.locator("#backend-toggle .name").inner_text().strip() != "Qwen-Image-2.1":
        switch(page, "Qwen-Image-2.1")
    page.locator("label[for=mode-generate]").click()
    fill(page, "#prompt", "a red bicycle by a blue wall")
    open_advanced(page)
    fill(page, "#seed", "4242")
    fill(page, "#steps", "30")
    fill(page, "#negative", "blurry")
    page.set_input_files("#reference", [picture("start.png", 10)])
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 1")
    page.wait_for_timeout(600)

    # Krea keeps a draft of its own from here on, with this starting image in it.
    switch(page, "Krea 2 Turbo")
    open_advanced(page)
    state = image_state(page)
    check(f"image {label}: the starting image crosses the switch", state["references"] == 1, state)
    check(f"image {label}: the prompt crosses the switch", state["prompt"] == "a red bicycle by a blue wall", state)
    check(f"image {label}: the seed crosses the switch", state["seed"] == "4242", state)
    check(f"image {label}: steps stay with the model they were set on", state["steps"] != "30", state)

    switch(page, "Qwen-Image-2.1")
    open_advanced(page)
    state = image_state(page)
    check(f"image {label}: the prompt returns", state["prompt"] == "a red bicycle by a blue wall", state)
    if keep:
        check(f"image {label}: the model's own steps return", state["steps"] == "30", state)
        check(f"image {label}: the model's own negative returns", state["negative"] == "blurry", state)

    # Edit with three pictures, then a model whose Edit takes two.
    page.locator("#refs button.remove").first.click()
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb').length === 0")
    page.locator("label[for=mode-edit]").click()
    fill(page, "#prompt", "make it night")
    page.set_input_files("#reference", [picture("one.png", 200), picture("two.png", 120), picture("three.png", 40)])
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 3")
    page.wait_for_timeout(600)

    switch(page, "FLUX3 Image Klein")
    state = image_state(page)
    check(f"image {label}: Edit stays Edit on a model that has it", state["mode"] == "edit", state)
    check(f"image {label}: every picture stays on the form", state["references"] == 3, state)
    check(
        f"image {label}: the run waits for one picture to go",
        state["runDisabled"] and "Remove 1" in state["reason"],
        state,
    )
    check(f"image {label}: a notice names the limit", "at most 2" in toasts(page), toasts(page))

    switch(page, "Krea 2 Turbo")
    state = image_state(page)
    check(f"image {label}: a model with no Edit opens in Generate", state["mode"] == "generate", state)
    check(f"image {label}: the Edit images stay on the form", state["references"] == 3, state)
    check(
        f"image {label}: the Edit images hold the run, so none becomes a starting image",
        state["runDisabled"] and "Remove 3 Edit images" in state["reason"],
        state,
    )
    check(f"image {label}: a notice says the Edit images wait", "for a model with Edit" in toasts(page), toasts(page))
    check(f"image {label}: the words still cross", state["prompt"] == "make it night", state)
    page.set_input_files("#reference", [picture("late.png", 70)])
    page.wait_for_timeout(600)
    check(f"image {label}: no picture joins the held Edit images", image_state(page)["references"] == 3)
    if keep:
        # The held images live in the model's draft, not only in this page.
        page.reload()
        page.wait_for_selector("#backend-toggle[aria-busy=false]")
        page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 3")
        check(f"image {label}: the held Edit images survive a reload", image_state(page)["references"] == 3)

    switch(page, "Qwen-Image-2.1")
    state = image_state(page)
    check(
        f"image {label}: Edit and its three pictures come back",
        state["mode"] == "edit" and state["references"] == 3,
        state,
    )

    if not keep:
        # A picture too large for sessionStorage stays behind, and the notice names it.
        page.evaluate("() => { window.confirm = () => true; document.getElementById('clear-reference').click(); }")
        page.set_input_files("#reference", picture("large-noise.png", 0, size=1600, noise=True))
        page.wait_for_function("() => [...document.querySelectorAll('#refs .thumb:not(.import-busy)')].length >= 1")
        page.wait_for_timeout(600)
        switch(page, "FLUX3 Image Klein")
        check(f"image {label}: a picture too large to carry is named", "large-noise.png" in toasts(page), toasts(page))
        # The whole record failed to fit, so the notice blames no single file's size.
        notice = toasts(page)
        check(
            f"image {label}: the notice says the files could not be carried",
            "could not be carried" in notice and "too large" not in notice,
            notice,
        )
        check(
            f"image {label}: the words still cross past a large picture", image_state(page)["prompt"] == "make it night"
        )
    context.close()


def video_cases(browser, keep):
    label = "keep on" if keep else "keep off"
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(f"localStorage.setItem('studio-keep', '{'on' if keep else 'off'}')")
    page = open_page(context, "video")
    if page.locator("#backend-toggle .name").inner_text().strip() != "LTX-2.5":
        switch(page, "LTX-2.5")
    fill(page, "#video-prompt", "a paper boat on a pond")
    page.evaluate(
        "() => { const seed = document.getElementById('video-seed'); seed.value = '1234'; seed.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    page.locator('.video-ratios button[data-ratio="16:9"]').click()
    page.locator("[data-duration-frames]").last.click()
    page.locator("#video-media-upload").set_input_files([picture("still.png", 90)])
    page.wait_for_function("() => document.getElementById('video-studio').imageReferences.length === 1")
    page.locator("#video-media-upload").set_input_files(
        [{"name": "track.wav", "mimeType": "audio/wav", "buffer": tone(1)}]
    )
    page.wait_for_function("() => document.getElementById('video-studio').audio !== null")
    seconds = page.evaluate(
        "() => Number(document.getElementById('video-duration').value) / STUDIO.video.capabilities.frame_rate"
    )
    page.wait_for_timeout(600)
    switch(page, "MiniMax H3")
    state = page.evaluate(
        """() => ({prompt: document.getElementById('video-prompt').value, seed: document.getElementById('video-seed').value,
          ratio: document.querySelector('.video-ratios button[aria-pressed=true]')?.dataset.ratio,
          stills: document.getElementById('video-studio').imageReferences.length,
          audio: document.getElementById('video-studio').audio?.name || null,
          frames: Number(document.getElementById('video-duration').value),
          presets: [...document.querySelectorAll('[data-duration-frames]')].map(button => Number(button.dataset.durationFrames)),
          rate: STUDIO.video.capabilities.frame_rate})"""
    )
    check(f"video {label}: the prompt crosses the switch", state["prompt"] == "a paper boat on a pond", state)
    check(f"video {label}: the seed crosses the switch", state["seed"] == "1234", state)
    check(f"video {label}: the shape crosses the switch", state["ratio"] == "16:9", state)
    check(
        f"video {label}: the still and the track cross the switch",
        state["stills"] == 1 and state["audio"] == "track.wav",
        state,
    )
    longest = page.evaluate("() => STUDIO.video.capabilities.max_frames / STUDIO.video.capabilities.frame_rate")
    check(
        f"video {label}: the length is the same, or the model's longest",
        abs(state["frames"] / state["rate"] - min(seconds, longest)) < 0.5,
        (seconds, longest, state),
    )
    switch(page, "LTX-2.5")
    check(f"video {label}: the prompt returns", page.input_value("#video-prompt") == "a paper boat on a pond")
    back = page.evaluate(
        "() => ({stills: document.getElementById('video-studio').imageReferences.length, audio: Boolean(document.getElementById('video-studio').audio)})"
    )
    check(f"video {label}: the still and the track return", back == {"stills": 1, "audio": True}, back)
    context.close()


def voice_cases(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "auk_flash":
        switch(page, "AuK Flash")
    page.locator("label[for=voice-mode-clone]").click()
    page.evaluate("() => { voiceStudio.seed = '4321'; voiceStudio.setScript('Hello from the switch.'); }")
    page.set_input_files("#voice-reference", {"name": "tone-20s.wav", "mimeType": "audio/wav", "buffer": tone(20)})
    page.wait_for_function("() => voiceStudio.reference && !voiceStudio.referencePending")
    switch(page, "Drama-3")
    page.wait_for_function("() => voiceStudio.capabilities.backend_id === 'drama_3'")
    page.wait_for_timeout(800)
    state = page.evaluate(
        "() => ({seed: voiceStudio.seed, script: voiceStudio.script, duration: voiceStudio.reference?.duration})"
    )
    check("voice keep off: the seed crosses the switch", str(state["seed"]) == "4321", state)
    check("voice keep off: the script crosses the switch", "Hello from the switch." in state["script"], state)
    check("voice keep off: the reference stays whole on Drama-3", abs((state["duration"] or 0) - 20) < 0.2, state)
    card = page.locator(".voice-reference-card")
    check("voice: Drama-3 names the part it uses", card.count() > 0 and "First 15 s" in card.inner_text())
    switch(page, "AuK")
    duration = page.evaluate("() => voiceStudio.reference?.duration")
    check(
        "voice: the reference is whole again after Drama-3 (AU-02)",
        duration is not None and abs(duration - 20) < 0.2,
        duration,
    )
    switch(page, "Drama-3")
    page.wait_for_function("() => voiceStudio.capabilities.backend_id === 'drama_3' && voiceStudio.reference")
    page.evaluate(
        "() => { voiceStudio.reference = {...voiceStudio.reference, clipTranscript: 'hello'}; voiceStudio.requestUpdate(); }"
    )
    with page.expect_request(
        lambda request: request.url.endswith("/voice/operations") and request.method == "POST"
    ) as sent:
        page.evaluate("() => voiceStudio.generate()")
    reference = sent.value.post_data_json.get("reference") or {}
    with wave.open(io.BytesIO(base64.b64decode(reference.get("wav_base64", "")))) as track:
        sent_seconds = track.getnframes() / track.getframerate()
    check("voice: Drama-3 receives only the first 15 s (AU-02)", abs(sent_seconds - 15) < 0.1, sent_seconds)
    check(
        "voice: Drama-3 receives the words of the part it hears", sent.value.post_data_json.get("ref_text") == "hello"
    )
    page.wait_for_function("() => !voiceStudio.locked", timeout=60000)
    context.close()


def voice_template_case(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "auk_flash":
        switch(page, "AuK Flash")
    name = page.evaluate(
        """() => { const mode = voiceStudio.capabilities.modes.find(one => one.id === 'edit');
          voiceStudio.mode = 'edit'; const template = mode.templates[0]; voiceStudio.templateName = template.name;
          voiceStudio.persist(true); return template.name; }"""
    )
    page.wait_for_timeout(800)
    switch(page, "AuK")
    page.wait_for_function("() => voiceStudio.capabilities.backend_id === 'auk_base'")
    kept = page.evaluate("() => ({mode: voiceStudio.mode, template: voiceStudio.templateName})")
    check(
        "voice: the Edit template survives AuK Flash to AuK (AU-08)", kept == {"mode": "edit", "template": name}, kept
    )
    context.close()


def each_text_case(browser):
    """Per-image words belong to their images, so they cross the switch with them."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image")
    if page.locator("#backend-toggle .name").inner_text().strip() != "Qwen-Image-2.1":
        switch(page, "Qwen-Image-2.1")
    page.locator("label[for=mode-edit]").click()
    page.set_input_files("#reference", [picture("left.png", 30), picture("right.png", 220)])
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 2")
    page.locator('#each-choice input[value="1"]').check(force=True)
    page.wait_for_function("() => document.querySelectorAll('#each-rows textarea').length === 2")
    for place, words in ((0, "turn it blue"), (1, "add snow")):
        row = page.locator("#each-rows textarea").nth(place)
        row.fill(words)
        row.dispatch_event("input")
    page.wait_for_timeout(400)
    switch(page, "Qwen-Image-2.1-Turbo")
    rows = page.evaluate("() => [...document.querySelectorAll('#each-rows textarea')].map(row => row.value)")
    check("image keep off: each image's own words cross the switch", rows == ["turn it blue", "add snow"], rows)
    context.close()


def refused_switch_case(browser):
    """A refused switch leaves the page where it was, and a later reload with Keep off is empty."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    page.evaluate("() => { voiceStudio.seed = '777'; voiceStudio.setScript('Words that Keep off must not keep.'); }")
    page.route(
        "**/voice/backend",
        lambda route: route.fulfill(status=200, body="<p>The model is busy.</p>", content_type="text/html"),
    )
    other = "Drama-3" if page.evaluate("() => voiceStudio.capabilities.backend_id") != "drama_3" else "AuK"
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=other, exact=True).click()
    page.wait_for_function("() => document.getElementById('toasts').innerText.includes('The model is busy.')")
    page.wait_for_timeout(500)
    page.unroute("**/voice/backend")
    page.reload()
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    page.wait_for_timeout(1000)
    script = page.evaluate("() => voiceStudio.script")
    check("voice keep off: a refused switch leaves nothing for a later reload", script == "", script)
    context.close()


def oversized_drama_case(browser):
    """A recording too long to keep whole is cut for Drama-3, and its words go with the cut."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "drama_3":
        switch(page, "Drama-3")
    page.locator("label[for=voice-mode-clone]").click()
    kept = page.evaluate(
        """async () => {
          const {waveBytes} = await import('/page/lib/voice-audio.js');
          const blob = waveBytes(new Float32Array(400 * 24000).map((_, i) => Math.sin(i * 0.05) * 0.5), 24000);
          await voiceStudio.chooseReference(blob, {name: 'long.wav', transcript: 'Words of the whole recording.'});
          return {duration: voiceStudio.reference?.duration, transcript: voiceStudio.referenceTranscript};
        }"""
    )
    check(
        "voice: a cut Drama-3 reference drops the words of the whole recording",
        kept["duration"] is not None and abs(kept["duration"] - 15) < 0.1 and kept["transcript"] == "",
        kept,
    )
    context.close()


def long_auk_reference_case(browser):
    """AuK keeps a reference past its limit and uses its first part, as Drama-3 does (AU-03)."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "auk_base":
        switch(page, "AuK")
    page.locator("label[for=voice-mode-clone]").click()
    state = page.evaluate(
        """async () => {
          const {waveBytes} = await import('/page/lib/voice-audio.js');
          const limit = voiceStudio.capabilities.max_seconds;
          const blob = waveBytes(new Float32Array(Math.round((limit + 10) * 24000)).map((_, i) => Math.sin(i * 0.05) * 0.5), 24000);
          await voiceStudio.chooseReference(blob, {name: 'long-auk.wav'});
          voiceStudio.setScript('A short line.');
          await voiceStudio.updateComplete;
          return {limit, duration: voiceStudio.reference?.duration, error: voiceStudio.error,
            card: document.querySelector('.voice-reference-card')?.innerText || ''};
        }"""
    )
    check(
        "voice: AuK keeps a reference past its limit whole (AU-03)",
        state["duration"] is not None and abs(state["duration"] - state["limit"] - 10) < 0.1 and not state["error"],
        state,
    )
    check("voice: AuK names the part it uses", f"First {state['limit']:g} s" in state["card"], state)
    with page.expect_request(
        lambda request: request.url.endswith("/voice/operations") and request.method == "POST"
    ) as sent:
        page.locator("#voice-generate").click()
    reference = sent.value.post_data_json.get("reference") or {}
    with wave.open(io.BytesIO(base64.b64decode(reference.get("wav_base64", "")))) as track:
        sent_seconds = track.getnframes() / track.getframerate()
    check("voice: AuK receives only its limit", abs(sent_seconds - state["limit"]) < 0.1, sent_seconds)
    # The run holds the one GPU queue, and the next case needs it free.
    page.wait_for_function("() => !voiceStudio.locked", timeout=180000)
    context.close()


def other_model(page):
    """The name of an image model this page is not on."""
    current = page.locator("#backend-toggle .name").inner_text().strip()
    return "FLUX.2 klein 9B" if current != "FLUX.2 klein 9B" else "Krea 2 Turbo"


def pending_switch_case(browser):
    """While the switch request is out, the form takes no input, so no words miss the record."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image")
    held = []
    page.route("**/backend", lambda route: held.append(route) if route.request.method == "POST" else route.continue_())
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=other_model(page), exact=True).click()
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(100)
    inert = page.evaluate("() => document.getElementById('controls-panel').inert")
    check("image: the form takes no input while a switch is pending", bool(held) and inert, (len(held), inert))
    if held:
        held[0].fulfill(status=200, body="<p>The model is busy.</p>", content_type="text/html")
    page.wait_for_function("() => !document.getElementById('controls-panel').inert", timeout=10000)
    check("image: the form takes input again after a refused switch", True)
    context.close()


def hung_stash_case(browser):
    """A draft restore that never ends cannot hold the switch request past the switch time limit."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(
        "localStorage.setItem('studio-keep', 'on');StorageManager.prototype.persisted = () => new Promise(() => {});"
    )
    page = open_page(context, "video")
    page.evaluate("() => { globalThis.STUDIO_SWITCH_TIMEOUT_MS = 1500; }")
    sent = []
    page.on("request", lambda request: sent.append(request.url) if request.url.endswith("/video/backend") else None)
    current = page.locator("#backend-toggle .name").inner_text().strip()
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name="LTX-2.5" if current != "LTX-2.5" else "MiniMax H3", exact=True).click()
    # The switch reloads the page, so a notice on the old page would vanish unread. The page
    # the user lands on says that the inputs stayed behind.
    noticed = toast_shows(page, "did not carry", 15000)
    check("video keep on: a hung draft restore still sends the switch request", len(sent) == 1, sent)
    check("video keep on: the next page says the inputs did not carry", noticed)
    context.close()


def failed_request_case(browser):
    """A request that fails on the network may still have switched the server, so the record
    stays for the reload. A refusal leaves the page where it was, so the record goes."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image")
    fill(page, "#prompt", "a lighthouse at night")
    page.route("**/backend", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=other_model(page), exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('backend-toggle').getAttribute('aria-busy') !== 'true'", timeout=40000
    )
    page.wait_for_timeout(300)
    kept = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:image') !== null")
    check("image keep off: a network failure keeps the carried record", kept)
    page.unroute("**/backend")
    page.route(
        "**/backend",
        lambda route: (
            route.fulfill(status=200, body="<p>The model is busy.</p>", content_type="text/html")
            if route.request.method == "POST"
            else route.continue_()
        ),
    )
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=other_model(page), exact=True).click()
    page.wait_for_function("() => document.getElementById('toasts').innerText.includes('The model is busy.')")
    page.wait_for_timeout(500)
    dropped = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:image') === null")
    check("image keep off: a refused switch drops the carried record", dropped)
    context.close()


def music_case(browser):
    """Mac offers one music model, so this drives the carry the switch uses and reloads."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "music")
    page.wait_for_function("() => document.getElementById('music-style')")
    fill(page, "#music-style", "warm jazz trio")
    # The seed sits in the folded settings; the value is what the draft reads.
    page.evaluate(
        "() => { const seed = document.getElementById('music-seed'); seed.value = '1234'; seed.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    backend = page.evaluate("() => STUDIO.music.backend.id")
    page.evaluate(f"() => musicStudio.stashForSwitch?.({json.dumps(backend)})")
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    check("music keep off: the style crosses the reload", page.input_value("#music-style") == "warm jazz trio")
    check("music keep off: the seed crosses the reload", page.input_value("#music-seed") == "1234")
    left = page.evaluate("() => Object.keys(sessionStorage).filter(key => key.startsWith('studio-switch-carry:'))")
    check("music keep off: the carried record is deleted on read", left == [], left)
    context.close()


def voice_failed_request_case(browser):
    """A voice switch that failed on the network leaves its record for the reload. The page that
    opens is still on the old model, so it must drop the record, not adopt the other model's."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "drama_3":
        switch(page, "Drama-3")
    page.evaluate("() => voiceStudio.setScript('Words for the other model.')")
    page.route("**/voice/backend", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name="AuK Flash", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('backend-toggle').getAttribute('aria-busy') !== 'true'", timeout=40000
    )
    page.wait_for_timeout(300)
    kept = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:voice') !== null")
    check("voice keep off: a network failure keeps the carried record", kept)
    page.unroute("**/voice/backend")
    page.evaluate("() => voiceStudio.setScript('')")
    page.reload()
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id === 'drama_3' && !voiceStudio.loading")
    page.wait_for_timeout(1000)
    script = page.evaluate("() => voiceStudio.script")
    check("voice keep off: a record for another model stays out of this one", script == "", script)
    left = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:voice')")
    check("voice keep off: the record for another model is deleted on read", left is None, left)
    context.close()


def music_other_model_case(browser):
    """A music record written for another model stays out of the model the page opens on."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "music")
    page.wait_for_function("() => document.getElementById('music-style')")
    fill(page, "#music-style", "a record for another model")
    page.evaluate("() => musicStudio.stashForSwitch?.('another_model')")
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    style = page.input_value("#music-style")
    check("music keep off: a record for another model stays out of this one", style == "", style)
    left = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:music')")
    check("music keep off: the record for another model is deleted on read", left is None, left)
    context.close()


def reset_after_failed_switch_case(browser):
    """A switch whose answer was lost may have moved the server, so its record waits for the
    reload. A Reset after it empties the form, so it must drop that record too."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image")
    fill(page, "#prompt", "words the user reset")

    def lose_answer(route):
        if route.request.method != "POST":
            route.continue_()
            return
        route.fetch()
        route.abort()

    page.route("**/backend", lose_answer)
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=other_model(page), exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('backend-toggle').getAttribute('aria-busy') !== 'true'", timeout=40000
    )
    page.wait_for_timeout(300)
    page.unroute("**/backend")
    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.wait_for_timeout(500)
    left = page.evaluate("() => sessionStorage.getItem('studio-switch-carry:image')")
    check("image keep off: Reset drops the carried record", left is None, left)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    prompt = page.input_value("#prompt")
    check("image keep off: a reload after Reset keeps the form empty", prompt == "", prompt)
    context.close()


PASTE_TARGETS = {
    "image": ("/backend", "image/png", "pasted.png", "() => document.querySelectorAll('#refs .thumb').length"),
    "voice": ("/voice/backend", "audio/wav", "pasted.wav", "() => voiceStudio.reference ? 1 : 0"),
    "video": (
        "/video/backend",
        "image/png",
        "pasted.png",
        "() => document.getElementById('video-studio').imageReferences.length",
    ),
}


def paste_file(page, mime, name, body):
    page.evaluate(
        """([mime, name, data]) => {
          const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
          const transfer = new DataTransfer();
          transfer.items.add(new File([bytes], name, {type: mime}));
          document.dispatchEvent(new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true}));
        }""",
        [mime, name, base64.b64encode(body).decode()],
    )


def paste_during_switch_case(browser, workspace):
    """The form is inert while a switch is out, but a paste goes to the document, which inert
    does not cover. A file pasted then would miss the record, so the page refuses it."""
    endpoint, mime, name, count = PASTE_TARGETS[workspace]
    body = tone(2) if mime.startswith("audio/") else png(200)
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, workspace)
    # LTX-2.5 takes a pasted picture in the mode it opens in; an earlier case may have left
    # the server on a video model that takes none, and then no paste could prove anything.
    if workspace == "video" and page.locator("#backend-toggle .name").inner_text().strip() != "LTX-2.5":
        switch(page, "LTX-2.5")
    page.wait_for_timeout(1000)
    before = page.evaluate(count)
    held = []
    page.route(
        "**" + endpoint, lambda route: held.append(route) if route.request.method == "POST" else route.continue_()
    )
    page.click("#backend-toggle")
    page.locator("#backend-menu [role=menuitemradio][aria-checked=false]").first.click()
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(100)
    paste_file(page, mime, name, body)
    page.wait_for_timeout(1000)
    during = page.evaluate(count)
    check(
        f"{workspace}: a paste while a switch is pending adds nothing",
        bool(held) and during == before,
        (len(held), before, during),
    )
    if held:
        held[0].fulfill(status=200, body="<p>The model is busy.</p>", content_type="text/html")
    page.wait_for_function("() => !document.getElementById('controls-panel').inert", timeout=10000)
    page.wait_for_timeout(500)
    paste_file(page, mime, "after-" + name, tone(3) if mime.startswith("audio/") else png(90))
    added = becomes_true(page, f"() => ({count})() > {during}", 10000)
    check(f"{workspace}: a paste after the refused switch adds the file", added)
    context.close()


def rewrite_blocked_case(browser):
    """A switch keeps every picture, so the form can hold more than this mode takes. The run
    waits for the user to choose, and Rewrite sends the same pictures, so it waits too."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image")
    if page.locator("#backend-toggle .name").inner_text().strip() != "Qwen-Image-2.1":
        switch(page, "Qwen-Image-2.1")
    page.locator("label[for=mode-edit]").click()
    fill(page, "#prompt", "make it night")
    files = [picture(f"{index}.png", 40 + index * 30) for index in range(5)]
    page.set_input_files("#reference", files)
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb:not(.import-busy)').length === 5")
    page.wait_for_timeout(600)
    switch(page, "MiniMax H3-Image")
    state = image_state(page)
    check("image: MiniMax Edit holds one picture too many", state["runDisabled"] and state["references"] == 5, state)
    refused = rewrite_refused(page)
    check(
        "image: Rewrite waits for the extra Edit picture to go",
        refused == {"shown": True, "blocked": True, "sent": 0},
        refused,
    )

    switch(page, "Qwen-Image-2.1")
    page.locator("#refs button.remove").first.click()
    page.wait_for_function("() => document.querySelectorAll('#refs .thumb').length === 4")
    page.locator("label[for=mode-generate]").click()
    page.wait_for_timeout(300)
    while page.locator("#refs button.remove").count() > 1:
        page.locator("#refs button.remove").first.click()
        page.wait_for_timeout(200)
    switch(page, "MiniMax H3-Image")
    state = image_state(page)
    check("image: MiniMax Generate takes no starting image", state["runDisabled"] and state["references"] == 1, state)
    refused = rewrite_refused(page)
    check(
        "image: Rewrite waits for the starting image to go",
        refused == {"shown": True, "blocked": True, "sent": 0},
        refused,
    )
    context.close()


FAILING_CARRY_STORAGE = """
(() => {
  const setItem = Storage.prototype.setItem;
  let calls = 0;
  Storage.prototype.setItem = function (key, value) {
    if (String(key).startsWith('studio-switch-carry:') && this === sessionStorage) {
      calls += 1;
      if (calls === 1) throw new Error('first-failure');
      if (calls === 2) throw new DOMException('the storage is full', 'QuotaExceededError');
    }
    return setItem.call(this, key, value);
  };
})();
"""


def failed_note_case(browser, lang):
    """The record fails with a named error, and the note about it then hits a full storage.
    The second error must not hide the first, which is the one that says why. The notice is
    written in the page's own language, so a zh-TW page shows no English error."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "image", lang)
    warnings = []
    page.on("console", lambda message: warnings.append(message.text) if message.type == "warning" else None)
    fill(page, "#prompt", "words that will not fit")
    page.evaluate(FAILING_CARRY_STORAGE)
    page.click("#backend-toggle")
    page.locator("#backend-menu [role=menuitemradio][aria-checked=false]").first.click()
    toast_shows(page, "did not carry" if lang == "en" else "沒有帶到", 20000)
    notice = toasts(page)
    expected = "the form could not be saved" if lang == "en" else "無法儲存表單"
    check(f"image keep off {lang}: the notice says the form could not be saved", expected in notice, notice)
    check(f"image keep off {lang}: the notice holds no raw error", "first-failure" not in notice, notice)
    named = any("first-failure" in line for line in warnings)
    check(f"image keep off {lang}: the full storage does not hide the first error", named, warnings)
    context.close()


DRAFT_STORE = """(action) => new Promise((resolve, reject) => {
  const request = indexedDB.open('studio-drafts', 1);
  request.onupgradeneeded = () => request.result.createObjectStore('inputs');
  request.onerror = () => reject(request.error);
  request.onsuccess = () => {
    const transaction = request.result.transaction('inputs', 'readwrite');
    const store = transaction.objectStore('inputs');
    const day = 24 * 60 * 60 * 1000;
    if (action === 'seed') {
      store.put({id: 'image', updatedAt: Date.now() - 2 * day, backend: 'krea_2', inputs: {prompt: 'old'}, dropped: []}, 'carry:image:closed-tab');
      store.put({id: 'image', updatedAt: Date.now(), backend: 'krea_2', inputs: {prompt: 'new'}, dropped: []}, 'carry:image:sibling-tab');
    }
    const keys = store.getAllKeys();
    transaction.oncomplete = () => { request.result.close(); resolve(keys.result.filter(key => String(key).startsWith('carry:'))); };
    transaction.onerror = () => reject(transaction.error);
  };
})"""


def old_carry_sweep_case(browser):
    """A Keep-on record whose tab closed before the next page read it stays in the shared
    database. The page deletes such records after a day, and never a sibling tab's fresh one."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'on')")
    page = open_page(context, "image")
    page.evaluate(DRAFT_STORE, "seed")
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(1500)
    keys = page.evaluate(DRAFT_STORE, "read")
    check("keep on: a carry record a day old is deleted on page start", "carry:image:closed-tab" not in keys, keys)
    check("keep on: a sibling tab's fresh carry record stays", "carry:image:sibling-tab" in keys, keys)
    context.close()


def stale_note_case(browser):
    """A failed stash leaves a note for the model it was going to. The user then switches to
    another model, and that stash succeeds. The note names a model the page is not on, so it
    goes, and the new record is judged on its own model."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'on')")
    page = open_page(context, "image")
    if page.locator("#backend-toggle .name").inner_text().strip() != "Qwen-Image-2.1":
        switch(page, "Qwen-Image-2.1")
    fill(page, "#prompt", "old words")
    page.wait_for_timeout(500)
    page.evaluate(
        """() => {
          const put = IDBObjectStore.prototype.put;
          IDBObjectStore.prototype.put = function (value, key) {
            if (String(key).startsWith('carry:')) {
              IDBObjectStore.prototype.put = put;
              this.transaction.abort();
              return null;
            }
            return put.call(this, value, key);
          };
        }"""
    )
    page.route("**/backend", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name="FLUX.2 klein 9B", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('backend-toggle').getAttribute('aria-busy') !== 'true'", timeout=40000
    )
    page.wait_for_timeout(300)
    page.unroute("**/backend")
    note = page.evaluate("() => JSON.parse(sessionStorage.getItem('studio-switch-carry:image') || 'null')")
    check(
        "image keep on: the failed stash leaves a note for FLUX.2", (note or {}).get("backend") == "flux_2_klein", note
    )
    fill(page, "#prompt", "fresh words")
    page.wait_for_timeout(500)
    switch(page, "MiniMax H3-Image")
    prompt = page.input_value("#prompt")
    check("image keep on: a stale note for another model keeps the new record", prompt == "fresh words", prompt)
    check("image keep on: a stale note shows no notice", "did not carry" not in toasts(page), toasts(page))
    context.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    for keep in (True, False):
        image_cases(browser, keep)
        video_cases(browser, keep)
    voice_cases(browser)
    voice_template_case(browser)
    each_text_case(browser)
    refused_switch_case(browser)
    oversized_drama_case(browser)
    long_auk_reference_case(browser)
    pending_switch_case(browser)
    hung_stash_case(browser)
    failed_request_case(browser)
    music_case(browser)
    voice_failed_request_case(browser)
    music_other_model_case(browser)
    reset_after_failed_switch_case(browser)
    for workspace in PASTE_TARGETS:
        paste_during_switch_case(browser, workspace)
    rewrite_blocked_case(browser)
    failed_note_case(browser, "en")
    failed_note_case(browser, "zh-TW")
    old_carry_sweep_case(browser)
    stale_note_case(browser)
    browser.close()

check("no page raised an error", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
