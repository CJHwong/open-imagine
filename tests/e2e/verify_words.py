"""The page's own words: one name per thing, and zh-TW with no stray English.

Run against a stub that offers every backend, so the check can switch models:

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_words.py <port>
"""

import json
import re
import sys

from playwright.sync_api import sync_playwright

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def open_workspace(page, workspace, language="en"):
    page.goto(f"{BASE}/?lang={language}&workspace={workspace}")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.wait_for_timeout(500)


def switch(page, workspace, name, language="en"):
    open_workspace(page, workspace, language)
    if page.locator("#backend-toggle .name").inner_text().strip() == name:
        return
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.innerText.trim() === name"
        " && document.querySelector('#backend-toggle').getAttribute('aria-busy') === 'false'",
        arg=name,
        timeout=60000,
    )
    page.wait_for_timeout(500)


def refusal(page, language):
    """Post a size the model refuses, the way a stale form would, and read the toast."""
    open_workspace(page, "image", language)
    page.locator("#prompt").fill("a red bicycle")
    page.evaluate(
        "() => document.body.addEventListener('htmx:configRequest', event => {"
        " if (event.detail.path === '/generate') event.detail.parameters.size = '13x7'; }, {once: true})"
    )
    page.locator("#go").click()
    page.wait_for_function("document.querySelector('#toasts')?.innerText.trim()", timeout=20000)
    return page.locator("#toasts").inner_text().strip()


def check_refusals(page):
    chinese = refusal(page, "zh-TW")
    check("a refused size reads in zh-TW", "尺寸" in chinese and "Bad form value" not in chinese, chinese)
    english = refusal(page, "en")
    check(
        "a refused size names the field, not 29 values",
        english.startswith("Size has no such choice") and "1024x1024" not in english,
        english,
    )


REFUSAL = """async ([code, values]) => {
  const {refusal} = await import('/page/lib/i18n.js');
  return refusal(code, values, 'ENGLISH');
}"""


def server_refusal():
    """The refusal the server sends for a 61 second clone on AuK Base for CUDA. A Mac stub never
    offers that build, so this runs the server's own controller on its capability record."""
    import base64
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(16000)
        clip.writeframes(b"\0\0" * 8000)
    reference = {"wav_base64": base64.b64encode(buffer.getvalue()).decode()}
    from studio.l1_entities.errors import InvalidSetting
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    try:
        voice_job({"mode": "clone", "text": "Hi", "reference": reference, "seconds": 61}, auk_cuda_capabilities("base"))
    except InvalidSetting as error:
        return error.code, error.values
    raise AssertionError("a 61 second clone on AuK Base for CUDA was not refused")


def nested_refusal():
    """The refusal the server sends for a nested Music sampling field past its range."""
    from studio.l1_entities.errors import InvalidJob
    from studio.l3_interface_adapters.controllers.music_controller import music_job
    from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities

    payload = {"lyrics": "[verse]\nla", "style": "pop", "sampling": {"repetition_penalty": 11}}
    try:
        music_job(payload, yue2_capabilities())
    except InvalidJob as error:
        return error.code, error.values
    raise AssertionError("a repetition penalty of 11 was not refused")


FIELDS = [
    "convert",
    "speed",
    "semitones",
    "decibels",
    "defect",
    "emotion",
    "position",
    "sound",
    "sounds",
    "content",
    "cfg",
]


def auk_note_refusals():
    """The three AuK refusals that hold a limit note: a long reference, a template that makes
    the call too long, and an edit with no seconds on a long reference. They come from the
    server's own controller on the AuK Base CUDA record, which a Mac stub never offers."""
    import base64
    import io
    import wave

    from studio.l1_entities.errors import InvalidJob
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    def reference(seconds):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(8000)
            clip.writeframes(b"\1\0" * int(8000 * seconds))
        return {"wav_base64": base64.b64encode(buffer.getvalue()).decode()}

    bodies = {
        "reference": {"mode": "clone", "text": "Hi", "reference": reference(65)},
        "template": {
            "mode": "edit",
            "template": "Speed",
            "template_values": {"speed": "0.5"},
            "reference": reference(31),
        },
        "edit": {"mode": "edit", "text": "Slow down.", "reference": reference(60.5)},
    }
    refusals = {}
    for name, body in bodies.items():
        try:
            voice_job(body, auk_cuda_capabilities("base"))
        except InvalidJob as error:
            refusals[name] = (error.code, error.values)
    return refusals


def check_refusal_words(page):
    open_workspace(page, "image", "zh-TW")
    names = {field: page.evaluate(REFUSAL, ["setting.number", {"setting": field}]) for field in FIELDS}
    raw = [field for field, text in names.items() if field in text]
    check("zh-TW refusals name each setting by its word, not its id", not raw, names)
    check("a cfg refusal names guidance", "引導強度" in names["cfg"], names["cfg"])
    code, values = server_refusal()
    past = page.evaluate(REFUSAL, [code, values])
    check(
        "a zh-TW refusal past the maximum keeps the model's note, translated", "AuK Flash 最長可到 120 秒" in past, past
    )
    edited = page.evaluate(REFUSAL, [code, {**values, "note": values["note"].rstrip(".")}])
    check("the note is found by its key, not by its English words", edited == past, edited)
    below = page.evaluate(REFUSAL, ["setting.min", {**values, "low": "0"}])
    check("a note follows only a refusal past the maximum", "AuK" not in below, below)
    nested = page.evaluate(REFUSAL, list(nested_refusal()))
    check("a nested Music field is named by its word in zh-TW", not latin(nested), nested)
    spaced = page.evaluate(REFUSAL, ["setting.whole", {"setting": "sampling.top_k", "workspace": "music"}])
    check("a Latin setting word keeps a space before the Chinese text", spaced == "Top K 必須是整數。", spaced)
    inherited = page.evaluate(REFUSAL, ["setting.number", {"setting": "constructor"}])
    check("a setting id is not looked up on the object's prototype", "constructor" in inherited, inherited)
    keys = page.evaluate(
        "() => ['label.templatefield.content', 'music.score.playback'].map(key => window.studioI18n.t(key) !== key)"
    )
    check("zh-TW names the content blank and the score player", keys == [True, True], keys)
    for name, (code, values) in auk_note_refusals().items():
        text = page.evaluate(REFUSAL, [code, values])
        check(
            f"the AuK {name} refusal reads in zh-TW with its note translated",
            "AuK Flash" in text and "秒" in text and not latin(re.sub(r"AuK|Flash|CUDA", "", text)),
            text,
        )
    open_workspace(page, "image")
    past = page.evaluate(REFUSAL, list(server_refusal()))
    check(
        "an English refusal past the maximum keeps the model's note",
        past.endswith("AuK Flash takes calls up to 120 seconds and runs much faster."),
        past,
    )


def voice_refusal(page):
    """Run AuK Flash Design with a convert value no form offers, and read the panel."""
    switch(page, "voice", "AuK Flash", "zh-TW")
    voice_mode(page, "design")

    def stale(route):
        body = json.loads(route.request.post_data)
        body["convert"] = "s2t"
        route.continue_(post_data=json.dumps(body))

    page.route("**/voice/operations", stale)
    page.locator("#voice-description").fill("一位三十多歲的女性 語氣平穩")
    page.locator("#voice-text").fill("你好")
    page.locator("#voice-generate").click()
    page.wait_for_selector(".voice-error", timeout=20000)
    page.unroute("**/voice/operations")
    return page.locator(".voice-error").inner_text().strip()


def voice_seed_refusal(page):
    """Run AuK Flash Design with a seed past the largest, the way a stale form would, and read
    the panel. The Voice controller refuses it at the start."""
    switch(page, "voice", "AuK Flash", "zh-TW")
    voice_mode(page, "design")

    def stale(route):
        body = json.loads(route.request.post_data)
        body["seed"] = 2**32
        route.continue_(post_data=json.dumps(body))

    page.route("**/voice/operations", stale)
    page.locator("#voice-description").fill("一位三十多歲的女性 語氣平穩")
    page.locator("#voice-text").fill("你好")
    page.locator("#voice-generate").click()
    page.wait_for_selector(".voice-error", timeout=20000)
    page.unroute("**/voice/operations")
    return page.locator(".voice-error").inner_text().strip()


def music_refusal(page):
    """Start a song with a step count no form offers, the way a stale form would, and read the
    toast. The server refuses the start at once, so its code travels in the 400 body."""
    open_workspace(page, "music", "zh-TW")

    def stale(route):
        body = json.loads(route.request.post_data)
        body["steps"] = 9
        route.continue_(post_data=json.dumps(body))

    page.route("**/music/operations", stale)
    page.locator("#music-style").fill("輕快的吉他流行樂")
    page.locator("#music-generate").click()
    page.wait_for_function("document.querySelector('#toasts')?.innerText.trim()", timeout=20000)
    page.unroute("**/music/operations")
    return page.locator("#toasts").inner_text().strip()


def form_refusal(page):
    """An image form value the server refuses with no code keeps its English sentence, after
    the page's own words for the prefix."""
    open_workspace(page, "image", "zh-TW")
    page.locator("#prompt").fill("a red bicycle")
    page.evaluate(
        "() => document.body.addEventListener('htmx:configRequest', event => {"
        " if (event.detail.path === '/generate') event.detail.parameters.count = 'two'; }, {once: true})"
    )
    page.locator("#go").click()
    page.wait_for_function("document.querySelector('#toasts')?.innerText.trim()", timeout=20000)
    return page.locator("#toasts").inner_text().strip()


def video_refusal(page):
    """A coded video start refusal, as the server answers one, read from the toast. No video
    refusal carries a code yet, so the answer is faked; this proves the page's path."""
    open_workspace(page, "video", "zh-TW")
    answer = {"error": "steps must be between 1 and 8", "error_code": "setting.range",
              "error_values": {"setting": "steps", "low": "1", "high": "8"}}  # fmt: skip
    page.route("**/video/operations", lambda route: route.fulfill(status=400, json=answer))
    page.fill("#video-prompt", "池塘上的紙船")
    page.dispatch_event("#video-prompt", "input")
    page.wait_for_function("() => !document.getElementById('video-generate').disabled", timeout=10000)
    page.locator("#video-generate").click()
    page.wait_for_function("document.querySelector('#toasts')?.innerText.trim()", timeout=20000)
    page.unroute("**/video/operations")
    return page.locator("#toasts").inner_text().strip()


def uncoded_video_refusal(page):
    """A video start refusal with no code, as an older server or another failure sends it."""
    open_workspace(page, "video", "zh-TW")
    answer = {"error": "The studio could not start this video."}
    page.route("**/video/operations", lambda route: route.fulfill(status=400, json=answer))
    page.fill("#video-prompt", "池塘上的紙船")
    page.dispatch_event("#video-prompt", "input")
    page.wait_for_function("() => !document.getElementById('video-generate').disabled", timeout=10000)
    page.locator("#video-generate").click()
    page.wait_for_function("document.querySelector('#toasts')?.innerText.trim()", timeout=20000)
    page.unroute("**/video/operations")
    return page.locator("#toasts").inner_text().strip()


def check_panel_refusals(page):
    voice = voice_refusal(page)
    check(
        "a coded voice refusal reads in zh-TW on the panel", "中文發音處理" in voice and "must be" not in voice, voice
    )
    seed = voice_seed_refusal(page)
    check("a refused voice seed reads in zh-TW on the panel", "種子" in seed and "must be" not in seed, seed)
    music = music_refusal(page)
    check("a refused music start reads in zh-TW", "音質" in music and "must be" not in music, music)
    video = video_refusal(page)
    check("a coded video start refusal reads in zh-TW", "步數" in video and "must be" not in video, video)
    uncoded = uncoded_video_refusal(page)
    check(
        "a video start refusal with no code shows the server's English",
        "The studio could not start this video." in uncoded,
        uncoded,
    )
    form = form_refusal(page)
    check(
        "a refused form value with no code reads the prefix in zh-TW",
        form.startswith("表單值有誤") and "Bad form value" not in form,
        form,
    )


def latin(text):
    """A run of three Latin letters, the mark of English left on a zh-TW page."""
    return any(len(word) >= 3 for word in "".join(c if c.isascii() and c.isalpha() else " " for c in text).split())


def voice_mode(page, mode):
    page.locator(f"label[for=voice-mode-{mode}]").click()
    page.wait_for_timeout(300)


def check_voice(page):
    switch(page, "voice", "AuK Flash", "zh-TW")
    for mode in ("clone", "design"):
        voice_mode(page, mode)
        hint = page.locator("#voice-text").get_attribute("placeholder") or ""
        check(f"zh-TW AuK Flash {mode} placeholder has no English", hint and not latin(hint), hint)
    summary = page.locator("#voice-controls summary .values").first.inner_text()
    check("zh-TW voice summary joins with 、", "、" in summary and ", " not in summary, summary)
    switch(page, "voice", "AuK Flash")
    voice_mode(page, "design")
    hint = page.locator("#voice-text").get_attribute("placeholder") or ""
    check("the Design placeholder names the Voice description field", "under voice" not in hint, hint)
    voice_mode(page, "clone")
    reference = page.locator("#voice-controls").inner_text()
    check("Voice calls its reference Reference audio, as Music does", "Reference audio" in reference, "")
    voice_mode(page, "edit")
    page.evaluate("document.querySelector('voice-studio').selectTemplate('Insert words')")
    page.wait_for_timeout(300)
    labels = [text.split("\n")[0] for text in page.locator(".voice-template-field").all_inner_texts()]
    check("English Edit template fields carry labels, not ids", labels == ["Words", "Before this phrase"], labels)
    same = page.evaluate(
        "() => { const t = window.studioI18n.t; return [t('label.param.temperature') === t('music.field.temperature'),"
        " t('label.param.max_tokens') === t('music.field.max_tokens')]; }"
    )
    check("Voice and Music name temperature and the token limit one way", same == [True, True], same)


def check_music(page):
    open_workspace(page, "music", "zh-TW")
    mark = page.locator(".music-empty .video-empty-mark").inner_text().strip()
    check("zh-TW music mark is translated", mark == "音樂", mark)
    open_workspace(page, "music")
    page.locator("label[for=music-mode-plan]").click()
    page.wait_for_timeout(500)
    verb = page.locator("#music-run-labels .idle-label").inner_text().strip()
    check("Music's run button names Create score in that mode", verb == "Create score", verb)


def video_mode(page, mode):
    page.locator(f"label[for=video-mode-{mode}]").click()
    page.wait_for_timeout(500)


def run_label(page):
    return page.locator("#video-run-labels .idle-label").inner_text().strip()


def check_video(page):
    switch(page, "video", "MiniMax H3")
    video_mode(page, "generate")
    hint = page.locator("#video-prompt").get_attribute("placeholder")
    check(
        "H3 Generate keeps its own placeholder in English",
        hint == "Describe the scene, the motion and the sound.",
        hint,
    )
    check("H3 Generate's verb is Generate video", run_label(page) == "Generate video", run_label(page))
    video_mode(page, "edit")
    check("H3 Edit's verb is Edit video", run_label(page) == "Edit video", run_label(page))
    add = page.locator('#video-source-panel [data-action="add-media"]').first.get_attribute("aria-label")
    check("H3 Edit does not ask for an ending frame", add != "Add ending frame", add)
    video_mode(page, "extend")
    add = page.locator('#video-source-panel [data-action="add-media"]').first.get_attribute("aria-label")
    check("Extend still asks for its ending frame", add == "Add ending frame", add)
    reason = page.locator("#video-go-sub").inner_text().strip()
    check("Extend's run reason uses the panel's words", reason == "Add the source clip", reason)
    switch(page, "video", "LTX-2.5")
    video_mode(page, "generate")
    check("LTX Generate's verb is Generate video", run_label(page) == "Generate video", run_label(page))
    video_mode(page, "edit")
    check("LTX Edit's verb is Edit video", run_label(page) == "Edit video", run_label(page))
    head = page.locator("#video-source-panel .video-source-panel-head strong").inner_text().strip()
    zone = page.locator("#video-media-empty").inner_text()
    check("LTX Edit names its clip as H3 does", head == "Source clip" and "Add the source clip" in zone, (head, zone))
    switch(page, "video", "MiniMax H3", "zh-TW")
    video_mode(page, "generate")
    hint = page.locator("#video-prompt").get_attribute("placeholder")
    check("zh-TW H3 Generate placeholder is its own", hint == "描述場景、動作與聲音。", hint)
    heading = page.locator('[data-i18n="page.video.rendering"]').text_content().strip()
    check("zh-TW Fast mode heading is not the Generate tab's word", heading not in ("", "生成"), heading)


def check_image(page):
    switch(page, "image", "FLUX3 Image Klein")
    page.locator("label[for=mode-generate]").click()
    page.wait_for_timeout(300)
    sub = page.locator("#refs-sub").inner_text().strip()
    label = page.locator("#reference-field .generate-only").inner_text().strip()
    check(
        "FLUX3 Generate takes two pictures and says so",
        sub == "Choose up to 2 images." and label == "Starting images",
        (sub, label),
    )
    page.locator("#count-toggle").click()
    help_text = page.locator("#count-help").inner_text()
    page.keyboard.press("Escape")
    check("Generate's count help says nothing of Edit", "Edit each" not in help_text, help_text)
    note = page.evaluate(
        "() => [...document.querySelectorAll('#image-controls .look-note span')]"
        ".filter(span => getComputedStyle(span).display !== 'none').map(span => span.textContent).join(' ')"
    )
    check("Generate's Look note says nothing of marked areas", "marked areas" not in note, note)
    switch(page, "image", "FLUX3 Image Klein", "zh-TW")
    page.locator("label[for=mode-edit]").click()
    page.wait_for_timeout(300)
    if page.locator("#advanced").get_attribute("open") is None:
        page.click("#advanced summary")
    lora = page.locator("#lora-picks .lora-field").first.inner_text()
    check(
        "zh-TW LoRA reads in zh-TW", "修復相片" in lora and "關閉" in lora and not latin(lora.replace("LoRA", "")), lora
    )
    seed = page.evaluate("window.studioI18n.t('video.output.seed', {seed: 7})")
    check("zh-TW video seed fact reads like the image one", seed == "種子 7", seed)


def check_finished_run(page):
    open_workspace(page, "image", "zh-TW")
    page.locator("label[for=mode-generate]").click()
    page.locator("#prompt").fill("a red bicycle")
    page.locator("#go").click()
    page.wait_for_selector("button.danger.preview-secondary-action", timeout=120000)
    shown = page.evaluate(
        "() => [...document.querySelectorAll('button.danger.preview-secondary-action .control-label')]"
        ".some(label => getComputedStyle(label).display !== 'none')"
    )
    check("Image's Remove is an icon, as in Video, Voice and Music", not shown, shown)
    gallery = page.locator('gallery-browser[workspace="image"]')
    gallery.locator(".gallery-browse-toggle").click()
    card = gallery.locator(".gallery-card .gallery-card-mode:visible").first
    card.wait_for(state="visible")
    mode = card.inner_text().strip()
    check("zh-TW gallery card names its mode in zh-TW", bool(mode) and not latin(mode), mode)


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1600})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        for step in STEPS:
            step(page)
        check("no page errors", not errors, json.dumps(errors)[:400])
        browser.close()
    print(f"{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


STEPS = [
    check_refusals,
    check_refusal_words,
    check_panel_refusals,
    check_voice,
    check_music,
    check_video,
    check_image,
    check_finished_run,
]
BASE = f"http://127.0.0.1:{int(sys.argv[1])}"

if __name__ == "__main__":
    main()
