"""Check that an audio input shows one card in every workspace: play, name, length and remove.

uv run studio --stub --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_audio_card.py <port>

Before, Voice had no length row beside play, Music had play and no length, and the Video
audio slot showed a badge that could not play (AU-09). Each workspace keeps its own limits:
Voice still names the part a model hears.
"""

import base64
import io
import struct
import sys
import wave

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []
errors = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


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


def track(name, seconds):
    return {"name": name, "mimeType": "audio/wav", "buffer": tone(seconds)}


def open_page(context, workspace):
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(f"{workspace}: {error}"))
    page.goto(f"{BASE}/old?lang=en&workspace={workspace}")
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


def card_state(page, panel):
    """What the one card in `panel` offers, read the way a user meets it."""
    return page.evaluate(
        """panel => {
          const cards = document.querySelectorAll(panel + ' audio-card');
          const card = cards[0];
          if (!card) return {cards: 0};
          const play = card.querySelector('.video-audio-badge');
          return {
            cards: cards.length,
            play: play?.tagName === 'BUTTON' ? play.getAttribute('aria-label') : null,
            name: card.querySelector('.video-audio-name')?.innerText || '',
            length: card.querySelector('.audio-card-length')?.innerText || '',
            remove: Boolean(card.querySelector('.video-audio-remove')),
          };
        }""",
        panel,
    )


def becomes_true(page, expression, arg=None, timeout=10000):
    try:
        page.wait_for_function(expression, arg=arg, timeout=timeout)
    except PlaywrightTimeout:
        return False
    return True


def plays(page, panel):
    """Press play and report whether the card turns to Pause, then stop it again."""
    button = page.locator(panel + " audio-card .video-audio-badge").first
    if button.count() == 0 or button.evaluate("node => node.tagName") != "BUTTON":
        return False
    button.click()
    started = becomes_true(
        page,
        "panel => document.querySelector(panel + ' audio-card .video-audio-badge')?.getAttribute('aria-label') === 'Pause'",
        panel,
    )
    if started:
        button.click()
    return started


def same_card(label, state, name, seconds):
    check(f"{label}: one card", state.get("cards") == 1, state)
    check(f"{label}: the card offers play", state.get("play") == "Play", state)
    check(f"{label}: the card names the file", state.get("name", "").startswith(name), state)
    check(f"{label}: the card gives the length", f"{seconds} s" in state.get("length", ""), state)
    check(f"{label}: the card offers remove", state.get("remove") is True, state)


def voice_case(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "auk_flash":
        switch(page, "AuK Flash")
    page.locator("label[for=voice-mode-clone]").click()
    page.set_input_files("#voice-reference", track("voice-take.wav", 6))
    page.wait_for_function("() => voiceStudio.reference && !voiceStudio.referencePending")
    page.wait_for_timeout(300)
    same_card("voice", card_state(page, "#voice-controls"), "voice-take.wav", 6)
    check("voice: play turns to Pause", plays(page, "#voice-controls"))
    page.locator("#voice-controls audio-card .video-audio-remove").click()
    gone = becomes_true(page, "() => !document.querySelector('#voice-controls audio-card') && !voiceStudio.reference")
    check("voice: remove takes the reference off", gone)
    context.close()


def music_case(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'on')")
    page = open_page(context, "music")
    page.wait_for_function("() => document.getElementById('music-reference')")
    page.locator("#music-reference").set_input_files(track("hum.wav", 5))
    page.wait_for_function("() => musicStudio.reference")
    page.wait_for_timeout(800)
    same_card("music", card_state(page, "#music-controls"), "hum.wav", 5)
    check("music: play turns to Pause", plays(page, "#music-controls"))
    page.wait_for_timeout(800)
    page.reload()
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_function("() => musicStudio?.reference", timeout=15000)
    page.wait_for_timeout(1000)
    state = card_state(page, "#music-controls")
    check("music keep on: the length comes back after a reload", "5 s" in state.get("length", ""), state)
    page.locator("#music-controls audio-card .video-audio-remove").click()
    gone = becomes_true(page, "() => !musicStudio.reference")
    check("music: remove takes the reference off", gone)
    context.close()


def paste(page, name, seconds):
    page.evaluate(
        """([name, data]) => {
          const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
          const transfer = new DataTransfer();
          transfer.items.add(new File([bytes], name, {type: 'audio/wav'}));
          document.dispatchEvent(new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true}));
        }""",
        [name, base64.b64encode(tone(seconds)).decode()],
    )


def drop(page, selector, name, seconds):
    page.evaluate(
        """([selector, name, data]) => {
          const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
          const transfer = new DataTransfer();
          transfer.items.add(new File([bytes], name, {type: 'audio/wav'}));
          const target = document.querySelector(selector);
          target.dispatchEvent(new DragEvent('dragover', {dataTransfer: transfer, bubbles: true, cancelable: true}));
          target.dispatchEvent(new DragEvent('drop', {dataTransfer: transfer, bubbles: true, cancelable: true}));
        }""",
        [selector, name, base64.b64encode(tone(seconds)).decode()],
    )


def music_paste_case(browser):
    """AU-11: Music takes a pasted audio file and a file dropped anywhere on its panel, as Voice
    does. A paste reaches the document, so only the workspace on screen takes it."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "music")
    page.wait_for_function("() => document.getElementById('music-reference')")
    paste(page, "pasted.wav", 3)
    taken = becomes_true(page, "() => musicStudio.reference?.name === 'pasted.wav'")
    check("music: a pasted audio file becomes the reference", taken, page.evaluate("() => musicStudio.reference?.name"))
    page.evaluate("() => musicStudio.setReference(null)")
    page.wait_for_function("() => !musicStudio.reference")
    drop(page, "#music-style", "dropped.wav", 3)
    taken = becomes_true(page, "() => musicStudio.reference?.name === 'dropped.wav'")
    check(
        "music: a file dropped on the panel becomes the reference",
        taken,
        page.evaluate("() => musicStudio.reference?.name"),
    )
    page.evaluate("() => musicStudio.setReference(null)")
    page.wait_for_function("() => !musicStudio.reference")
    context.close()

    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script("localStorage.setItem('studio-keep', 'off')")
    page = open_page(context, "voice")
    page.wait_for_function("() => voiceStudio?.capabilities?.backend_id")
    if page.evaluate("() => voiceStudio.capabilities.backend_id") != "auk_flash":
        switch(page, "AuK Flash")
    page.locator("label[for=voice-mode-clone]").click()
    paste(page, "for-voice.wav", 3)
    becomes_true(page, "() => voiceStudio.reference && !voiceStudio.referencePending")
    leaked = page.evaluate("() => musicStudio.reference?.name || ''")
    check("voice: a paste in Voice leaves Music alone", leaked == "", leaked)
    context.close()


def video_case(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = open_page(context, "video")
    if page.locator("#backend-toggle .name").inner_text().strip() != "LTX-2.5":
        switch(page, "LTX-2.5")
    page.locator("#video-media-upload").set_input_files(track("score.wav", 4))
    page.wait_for_function("() => document.getElementById('video-studio').audio !== null")
    page.wait_for_timeout(800)
    same_card("video", card_state(page, "#video-audio-tray"), "score.wav", 4)
    check("video: play turns to Pause", plays(page, "#video-audio-tray"))
    # The soundtrack plays in a detached player, so leaving Video must stop it, as leaving
    # Voice or Music stops theirs.
    page.locator("#video-audio-tray audio-card .video-audio-badge").click()
    page.wait_for_function("() => document.getElementById('video-studio').slotPlaying()")
    page.locator("#media-image-mode").click()
    page.wait_for_function("() => document.getElementById('media-image-mode').getAttribute('aria-pressed') === 'true'")
    playing = page.evaluate("() => document.getElementById('video-studio').slotPlaying()")
    check("video: leaving Video stops the soundtrack", not playing)
    page.locator("#media-video-mode").click()
    page.wait_for_function("() => document.getElementById('media-video-mode').getAttribute('aria-pressed') === 'true'")
    page.locator("#video-audio-tray audio-card .video-audio-remove").click()
    gone = becomes_true(page, "() => document.getElementById('video-studio').audio === null")
    check("video: remove takes the track off", gone)
    context.close()


with sync_playwright() as tool:
    browser = tool.chromium.launch()
    for case in (voice_case, music_case, music_paste_case, video_case):
        try:
            case(browser)
        except Exception as error:
            check(f"{case.__name__} runs to the end", False, repr(error))
    browser.close()

check("no page raised an error", not errors, errors)
print(f"{len(failures)} failed" if failures else "all passed")
sys.exit(1 if failures else 0)
