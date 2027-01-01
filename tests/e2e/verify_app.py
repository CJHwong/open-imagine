"""The page makes, keeps and shows work, and the old page stands at /old.

Usage: uv run --with playwright python tests/e2e/verify_app.py <port> [chrome|chromium|firefox|webkit]

Start the server with `uv run studio --stub --backend qwen_image_2_1 --all-backends --port <port>`.
It needs no GPU. Chromium, Firefox and WebKit
run with the builds that `playwright install` fetched.

The check proves the parts that only a browser on the real server can prove: every module
loads from its own address, a run goes through the API and stays in this browser, a picture
that the old page keeps comes over, and each page leads to the other. The Studio must never see the
prompt of a run from this page, so the check also reads the public state.
"""

import base64
import io
import json
import re
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL = f"http://127.0.0.1:{sys.argv[1]}"
BROWSER = sys.argv[2] if len(sys.argv) > 2 else "chrome"
FINISHED = "#wall .tile[data-id]:not(.waiting)"
PROMPT = "A lighthouse made of folded paper"
EARLIER = "A red kite over a grey sea"
# One row as the old page's `keepImage` writes it, in the old page's own database.
KEEP_EARLIER = """async prompt => {
  const canvas = new OffscreenCanvas(64, 64);
  canvas.getContext('2d').fillRect(0, 0, 64, 64);
  const png = await canvas.convertToBlob();
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open('studio', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('images', {keyPath: 'id'});
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const write = db.transaction('images', 'readwrite');
  write.objectStore('images').put({id: 'verify-earlier', at: Date.now(), prompt, png, width: 64, height: 64});
  await new Promise(resolve => { write.oncomplete = resolve; });
  db.close();
}"""


def launch(playwright):
    if BROWSER == "webkit":
        return playwright.webkit.launch()
    if BROWSER == "firefox":
        return playwright.firefox.launch()
    return playwright.chromium.launch(channel="chrome" if BROWSER == "chrome" else None, args=["--mute-audio"])


# Everything plays, and nothing is heard of it: the checks run beside people.
SILENT = """(() => {
  const real = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'muted'), play = HTMLMediaElement.prototype.play;
  const asked = new WeakMap();
  Object.defineProperty(HTMLMediaElement.prototype, 'muted', {
    configurable: true,
    get() { return asked.get(this) ?? false; },
    set(off) { asked.set(this, off); real.set.call(this, true); },
  });
  HTMLMediaElement.prototype.play = function () { real.set.call(this, true); return play.call(this); };
})()"""


def opened(context, path, problems):
    page = context.new_page()
    page.add_init_script(SILENT)
    page.set_default_timeout(15000)
    page.on("pageerror", lambda error: problems.append(f"{path}: {error}"))
    page.on(
        "response",
        lambda answer: (
            problems.append(f"{answer.status} {answer.url}")
            if answer.status >= 400 and not answer.url.endswith("/api/v1/prompts")
            else None
        ),
    )
    page.goto(URL + path)
    return page


REFUSE_FILES = """const put = IDBObjectStore.prototype.put;
IDBObjectStore.prototype.put = function (row, ...rest) {
  const request = put.call(this, row, ...rest);
  if (row?.blob instanceof Blob) this.transaction.abort();
  return request;
};"""


def check_private_window(browser, problems):
    """A private Safari window refuses every file in its database, and a finished picture never showed."""
    context = browser.new_context(viewport={"width": 1180, "height": 800}, locale="en-US")
    if BROWSER != "webkit":
        context.add_init_script(REFUSE_FILES)
    page = opened(context, "/", problems)
    expect(page.locator("#toast")).to_contain_text("This private window cannot keep files")
    expect(page.locator("#model")).to_contain_text("Qwen")
    page.fill("#text", PROMPT)
    page.click("#make")
    expect(page.locator(FINISHED)).to_have_count(1, timeout=30000)
    page.click("#prefs-open")
    page.click("#prefs-browser")
    expect(page.get_by_role("switch", name="Forget everything when I close this page")).to_be_disabled()
    context.close()
    print("PASS a window that keeps no files says so, and still shows what is made")


def check_make(page):
    expect(page.locator("#model")).to_contain_text("Qwen", timeout=15000)
    page.fill("#text", PROMPT)
    page.click("#make")
    expect(page.locator(FINISHED)).to_have_count(1, timeout=30000)
    page.reload()
    expect(page.locator(FINISHED)).to_have_count(1)
    print("PASS a picture is made and still there after a reload")


def check_earlier_works(context, problems):
    """Both pages share an address, so the works of the old page come over by themselves."""
    page = opened(context, "/old", problems)
    page.evaluate(KEEP_EARLIER, EARLIER)
    page.close()
    page = opened(context, "/", problems)
    expect(page.locator(FINISHED)).to_have_count(2)
    page.reload()
    expect(page.locator(FINISHED)).to_have_count(2)
    page.close()
    print("PASS a work of the old page comes over, once")


# Every record in the databases of the old page, and in the new page's own.
KEPT_ROWS = """async () => {
  const rows = {};
  for (const {name} of await indexedDB.databases()) {
    const db = await new Promise(done => { const request = indexedDB.open(name); request.onsuccess = () => done(request.result); });
    for (const part of db.objectStoreNames) {
      const count = db.transaction(part).objectStore(part).count();
      rows[`${name}/${part}`] = await new Promise(done => { count.onsuccess = () => done(count.result); });
    }
    db.close();
  }
  return rows;
}"""
KEEP_DRAFT = """async () => {
  const db = await new Promise(done => {
    const request = indexedDB.open('studio-drafts', 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains('inputs')) request.result.createObjectStore('inputs');
    };
    request.onsuccess = () => done(request.result);
  });
  const write = db.transaction('inputs', 'readwrite');
  write.objectStore('inputs').put({prompt: 'a secret'}, 'verify');
  await new Promise(done => { write.oncomplete = done; });
  db.close();
}"""


def erase_all(page):
    page.click("#prefs-open")
    page.locator("#prefs [role=tab]", has_text="This browser").click()
    page.click("#kept-clear")
    page.click("#kept-yes")
    expect(page.locator("#toast")).to_contain_text("Everything is erased")


def check_erase(context, problems):
    """Erasing takes the old page's works and drafts too, but never from a sample gallery."""
    old = opened(context, "/old", problems)
    old.evaluate(KEEP_EARLIER, EARLIER)
    old.evaluate(KEEP_DRAFT)
    page = opened(context, "/?full=12", problems)
    erase_all(page)
    rows = page.evaluate(KEPT_ROWS)
    assert rows["studio/images"] == 1 and rows["studio-drafts/inputs"] >= 1, rows
    page.close()
    page = opened(context, "/", problems)
    expect(page.locator(FINISHED).first).to_be_visible()
    page.fill("#text", "Zanzibar umbrella 4471")
    erase_all(page)
    rows = page.evaluate(KEPT_ROWS)
    assert set(rows.values()) == {0}, rows
    assert "umbrella 4471" not in page.evaluate("JSON.stringify(localStorage)")
    page.reload()
    page.wait_for_timeout(800)
    expect(page.locator(FINISHED)).to_have_count(0)
    expect(page.locator("#text")).to_have_value("")
    old.reload()
    old.close()
    page.close()
    print("PASS erasing everything takes what the old page keeps too")


def check_private():
    with urllib.request.urlopen(URL + "/api/v1/state") as answer:
        assert PROMPT not in json.dumps(json.load(answer))
    print("PASS the public state never names the prompt")


def check_first_run(browser, problems):
    """An empty server asks what to make. A model that no prepare can fetch is not offered."""
    context = browser.new_context(viewport={"width": 1180, "height": 800}, locale="en-US")
    by_hand = True

    def empty(route):
        body = route.fetch().json()
        for model in body["models"]:
            model.update(state="missing", missing=["Weights"], bytes=0)
            if by_hand and model["id"].startswith("minimax_h3"):
                model["setup"] = "Install the pack by hand."
        route.fulfill(json=body)

    context.route("**/api/v1/models", empty)
    page = opened(context, "/", problems)
    expect(page.locator("#setup[open]")).to_be_visible()
    expect(page.locator("#setup label[data-kind=clip] input")).to_be_disabled()
    expect(page.locator("#setup label[data-kind=clip]")).to_contain_text("By hand")
    expect(page.locator("#setup label[data-kind=picture] input")).to_be_checked()
    page.screenshot(path=f"/tmp/verify-app-setup-{BROWSER}.png")
    page.keyboard.press("Escape")
    page.locator("#actions [data-kind=clip]").first.click()
    expect(page.locator("#model")).to_contain_text("LTX")
    context.close()
    context = browser.new_context(viewport={"width": 1180, "height": 800}, locale="en-US")
    by_hand = False
    context.route("**/api/v1/models", empty)
    page = opened(context, "/", problems)
    page.locator("#setup label[data-kind=picture]").click()
    expect(page.locator("#setup-go")).to_be_disabled()
    page.locator("#setup label[data-kind=clip]").click()
    expect(page.locator("#setup label[data-kind=clip] input")).to_be_checked()
    expect(page.locator("#setup-go")).to_be_enabled()
    context.close()
    print("PASS an empty server asks what to make, and offers only what it can fetch")


def check_libraries(page):
    """These load on demand, so a wrong address would show only when a person cuts a clip."""
    for file, name in (("mediabunny.js", "Conversion"), ("abcjs.js", "default")):
        assert page.evaluate("async ([file, name]) => name in await import(`/page/vendor/${file}`)", [file, name]), file
    print("PASS the media and score libraries load")


def check_stop_other(page):
    """One GPU serves every caller, so a person at the page can stop a run that is not theirs."""
    for headers in ({}, {"X-Studio-Private-Key": "somebody-else-0123456789abcdef-0123456789"}):
        body = {"kind": "image", "backend": "qwen_image_2_1", "mode": "generate", "prompt": "Not yours to read"}
        body |= {"size": "1024x1024", "steps": 40}
        sent = page.request.post(URL + "/api/v1/operations", data=body, headers=headers)
        assert sent.ok, sent.text()
        card = page.locator(".theirs")
        expect(card).to_contain_text("Another job is running", timeout=15000)  # an idle page looks every 5 seconds
        assert "Not yours" not in page.content()
        card.get_by_role("button", name="Stop", exact=True).click()
        card.get_by_role("button", name="Stop it for everyone?").click()
        expect(card).to_have_count(0)
        for _ in range(20):
            record = page.request.get(f"{URL}/api/v1/operations/{sent.json()['id']}", headers=headers).json()
            if record["status"] != "stopping":
                break
            page.wait_for_timeout(500)
        assert record["status"] == "cancelled", record["status"]
    print("PASS a run from elsewhere can be stopped, private or not, and its words never show")


def tone(seconds):
    """A quiet WAV file of this length."""
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\x00\x02\x00\xfe" * (4000 * seconds))
    return data.getvalue()


HEARD = "[...document.querySelectorAll('audio')].filter(one => !one.paused).map(one => one.currentTime)"


def check_sounds(context, problems):
    """A sound plays on in its card when it is closed, and a long file is taken for a song."""
    page = opened(context, "/", problems)
    before = page.locator(FINISHED).count()
    files = [
        {"name": name, "mimeType": "audio/wav", "buffer": tone(length)} for name, length in (("Long", 70), ("Short", 5))
    ]
    page.set_input_files("#file", files)
    expect(page.locator(FINISHED)).to_have_count(before + 2)
    song, voice = (page.locator("#wall .tile.sound", has_text=name) for name in ("Long", "Short"))
    expect(song).to_have_attribute("data-kind", "song")
    expect(voice).to_have_attribute("data-kind", "voice")
    song.locator(".open").click()
    page.wait_for_function(f"{HEARD}[0] > 1")
    page.click("#close")
    first = page.evaluate(HEARD)
    page.wait_for_timeout(700)
    later = page.evaluate(HEARD)
    assert len(first) == len(later) == 1 and later[0] > first[0] >= 1, (first, later)
    expect(song.locator(".hear")).to_have_class(re.compile("on"))
    song.locator(".open").click()
    page.wait_for_timeout(300)
    again = page.evaluate(HEARD)
    assert len(again) == 1 and again[0] >= later[0], (later, again)
    page.click("#close")
    song.locator(".hear").click()
    assert page.evaluate(HEARD) == []
    song.locator(".hear").click()
    expect(song.locator(".hear")).to_have_class(re.compile("on"))
    voice.locator(".open").click()
    expect(song.locator(".hear")).not_to_have_class(re.compile("on"))
    page.locator("#play").click()
    page.wait_for_timeout(200)
    page.locator("#sort-sound").click()
    expect(page.locator("#sort-sound")).to_have_text("This is a voice")
    page.click("#close")
    expect(voice).to_have_attribute("data-kind", "song")
    page.close()
    print("PASS a closed sound plays on until it is paused or another is opened, and a sound can be sorted")


def song(seconds, width):
    """A silent 48 kHz stereo WAV, as a music model returns it: `width` bytes a sample."""
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(width)
        out.setframerate(48000)
        out.writeframes(bytes(48000 * 2 * width * seconds))
    return data.getvalue()


def check_long_reference(context, problems):
    """A song over the server's 32 MiB goes as MP3, and one that still does not fit is refused with its length."""
    page = opened(context, "/", problems)
    sent, folder = [], tempfile.TemporaryDirectory()

    def answer(route):
        if route.request.method != "POST":
            return route.fallback()
        sent.append(route.request.post_data_json)
        return route.fulfill(status=400, json={"error": "Read by the check."})

    context.route("**/api/v1/operations", answer)  # any open tab may be the one that does the work
    file = Path(folder.name) / "Large.wav"  # on disk: Playwright takes at most 50 MB from memory
    file.write_bytes(song(210, 3))
    page.set_input_files("#file", file)
    tile = page.locator("#wall .tile.sound", has_text="Large")
    expect(tile).to_have_count(1)
    tile.locator(".open").click()
    page.get_by_role("button", name="Write out the notes").first.click()
    page.click("#make")
    expect(page.get_by_text("Read by the check.").first).to_be_visible(timeout=30000)
    problems[:] = [one for one in problems if not one.startswith("400 ")]
    assert len(sent) == 1, len(sent)
    if BROWSER != "firefox":  # Playwright gives no body this large from it
        raw = base64.b64decode(sent[0]["reference_audio"])
        assert raw.startswith(b"ID3") and 5_000_000 < len(raw) < 5_100_000, (raw[:4], len(raw))
    refused = page.evaluate("""async () => {
      const {fitSound, writeWav} = await import('/page/app/sound.js');
      return fitSound(writeWav([new Float32Array(48000 * 70)], 48000), 1048576).then(() => '', error => error.message);
    }""")
    assert refused == "This recording is 1:10 long, and at most 0:43 fits in 1 MiB. Trim it, then try again.", refused
    page.get_by_role("button", name="Start from scratch").click()  # the box is kept for the next page
    page.close()
    context.unroute("**/api/v1/operations", answer)
    folder.cleanup()  # the page reads the file until here
    print("PASS a large reference goes as MP3, and one that is too long says how much fits")


REEL = "X:1\r\nT:Paper Boat\r\nM:4/4\r\nL:1/4\r\nQ:1/4=90\r\nK:G\r\nGABc|dcBA|GABc|d4|]\r\n"


def check_score_file(context, problems):
    """An ABC file becomes a score named after its tune, and its notes are what a new song is asked for with."""
    page = opened(context, "/", problems)
    sent = []

    def answer(route):
        if route.request.method != "POST":
            return route.fallback()
        sent.append(route.request.post_data_json)
        return route.fulfill(status=400, json={"error": "Read by the score check."})

    context.route("**/api/v1/operations", answer)
    for text, why in (("Dear diary", "There are no ABC notes in that file."), (REEL * 2, "That file holds 2 tunes.")):
        page.set_input_files("#file", {"name": "bad.txt", "mimeType": "text/plain", "buffer": text.encode()})
        expect(page.get_by_text(why).first).to_be_visible()
    page.set_input_files("#file", {"name": "boat.abc", "mimeType": "", "buffer": REEL.encode()})
    tile = page.locator("#wall .tile.sound", has_text="Paper Boat")
    expect(tile).to_have_count(1)
    expect(tile.locator(".length")).to_have_text("Score")
    expect(page.locator("#actions")).to_contain_text("New song from its notes")
    page.fill("#text", "Slow piano")
    page.click("#make")
    expect(page.get_by_text("Read by the score check.").first).to_be_visible(timeout=30000)
    problems[:] = [one for one in problems if not one.startswith("400 ")]
    assert len(sent) == 1 and sent[0]["mode"] == "generate", sent
    assert sent[0]["abc"] == REEL.replace("\r\n", "\n").strip() and sent[0]["style"].startswith("Slow piano"), sent
    assert sent[0]["duration"] == 11, sent  # 4 bars of 4/4 at 90 beats a minute
    page.get_by_role("button", name="Start from scratch").click()
    page.close()
    context.unroute("**/api/v1/operations", answer)
    print("PASS an ABC file becomes a score, and a new song follows its notes")


HEADED = "X:1\nM:4/4\nL:1/4\nK:C\n"
# The words of a score, and the lyrics a person would write for them.
WORDS = (
    ("CDEF|\n", ""),
    ("CDEF|\nw: * * _\n", ""),
    (
        "CDEF|\nw: Row, row your boat, gent-ly down__ *\nCDEF|\nw: mer-ri-ly~so well\\-known % note\n",
        "[Verse]\nRow, row your boat, gently down\nmerrily so well-known",
    ),
    (
        "CDEF|\nw: 1.~One here\nw: 2.~Two here\nGABc|\nw: one more\nw: two more\n",
        "[Verse]\nOne here\none more\n\n[Verse]\nTwo here\ntwo more",
    ),
    ("CDEF|\nw: sing hal-le-\nGABc|\nw: lu-jah _ now\n", "[Verse]\nsing hallelujah now"),
    ("CDEF|\nw: \u6211 \u7684 \u5fc3 love you\n", "[Verse]\n\u6211\u7684\u5fc3 love you"),
    ("V:Ins\nCDEF|\nw: ah ah\nV:Vocal\ncdef|\nw: the real words\n", "[Verse]\nthe real words"),
    ("% Verse 1\nCDEF|\nw: a b\n% Chorus\nGABc|\nw: c d\n", "[Verse]\na b\n\n[Chorus]\nc d"),
    (
        "CDEF|\nw: one two\n+: three\nW:2. Second verse\nW:\nW:Chorus:\nW:La la\n",
        "[Verse]\none two three\n\n[Verse]\nSecond verse\n\n[Chorus]\nLa la",
    ),
)


def check_score_words(context, problems):
    """The words of a score go into empty Lyrics, and never over the lyrics a person wrote."""
    page = opened(context, "/", problems)
    read = page.evaluate(
        "async scores => { const {wordsIn} = await import('/score.js'); return scores.map(wordsIn); }",
        [HEADED + notes for notes, _ in WORDS],
    )
    assert read == [words for _, words in WORDS], read
    lyrics = page.locator("#lyrics")

    def add(name, words):
        text = f"X:1\nT:{name}\nM:4/4\nL:1/4\nK:C\nCDEF|\nw: {words}\n"
        page.set_input_files("#file", {"name": "sung.abc", "mimeType": "", "buffer": text.encode()})
        expect(page.locator("#wall .tile.sound", has_text=name)).to_have_count(1)

    add("First sung", "gent-ly down")
    expect(lyrics).to_have_value("[Verse]\ngently down")
    expect(page.get_by_text("The words of the score are in Lyrics.")).to_be_visible()
    page.get_by_role("button", name="Start from scratch").click()
    page.locator("#actions [data-kind=song]").first.click()
    lyrics.fill("My own line")
    add("Second sung", "an-oth-er song")
    expect(page.get_by_text("Your own lyrics are kept.")).to_be_visible()
    expect(lyrics).to_have_value("My own line")
    page.get_by_role("button", name="Use its words").click()
    expect(lyrics).to_have_value("[Verse]\nanother song")
    page.locator("#wall .tile.sound", has_text="First sung").locator(".open").click()
    page.get_by_role("button", name="New song from its notes").last.click()
    expect(lyrics).to_have_value("[Verse]\ngently down")
    lyrics.fill("")
    page.get_by_role("button", name="Start from scratch").click()
    page.locator("#actions [data-kind=picture]").first.click()
    page.close()
    print("PASS the words of a score go into Lyrics, and a person's own lyrics stay")


def check_cut_song(context, problems):
    """A song that reached the model's limit is kept, and its window says the ending may be missing."""
    page = opened(context, "/", problems)

    def stopped(route):
        details = route.fetch().json()
        details["metadata"]["cut_short"] = ["singing"]
        route.fulfill(json=details)

    context.route("**/metadata", stopped)
    page.set_input_files("#file", {"name": "cut.abc", "mimeType": "", "buffer": REEL.encode()})
    expect(page.locator("#actions")).to_contain_text("New song from its notes")
    page.fill("#text", "A song cut short")
    page.click("#make")
    song = page.locator(f"{FINISHED}[data-kind=song]", has_text="A song cut short").locator(".open")
    song.first.click(timeout=30000)
    expect(page.locator("#story [role=note]")).to_have_text(
        "This song reached the length limit of the model, so its ending may be missing."
    )
    page.goto(URL)
    page.get_by_role("button", name="Start from scratch").click()
    page.close()
    context.unroute("**/metadata", stopped)
    print("PASS a song that reached the limit is kept and says so")


# Each lyric, what the counter shows for it, and whether a model that takes 2,500, or 800 in Chinese, sings it.
LYRICS = (
    ("a" * 2500, "2,500 of 2,500", True),
    ("a" * 2501, "2,501 of 2,500", False),
    ("\u6b4c" * 800, "800 of 800", True),
    ("\u6b4c" * 801, "801 of 800", False),
    ("\u6b4c" * 700 + "a" * 312, "800 of 800", True),
    ("\u6b4c" * 700 + "a" * 313, "801 of 800", False),
    ("a" * 2000 + "\u6b4c" * 160, "2,500 of 2,500", True),
    ("a" * 2000 + "\u6b4c" * 161, "2,504 of 2,500", False),
)


def check_lyric_count(context, problems):
    """The counter of both song pages shows the limit for the script of the lyric, and Make holds to it."""
    page = context.new_page()
    page.set_default_timeout(15000)
    page.on("pageerror", lambda error: problems.append(f"lyric count: {error}"))

    def two_limits(route):
        record = route.fetch().json()
        route.fulfill(
            json={
                **record,
                "max_lyrics_characters": 2500,
                "max_dense_lyrics_characters": 800,
                "max_text_characters": None,
            }
        )

    page.route("**/api/v1/music/backends/*", two_limits)
    page.goto(URL + "/old?workspace=music")
    page.wait_for_function("document.querySelector('#music-studio')?.capabilities")
    page.evaluate("""() => {
      const studio = document.querySelector('#music-studio');
      studio.capabilities = {...studio.capabilities, max_lyrics_characters: 2500, max_dense_lyrics_characters: 800};
    }""")
    for lyric, shown, sings in LYRICS:
        page.locator("#music-lyrics").evaluate(
            "(box, text) => { box.value = text; box.dispatchEvent(new Event('input', {bubbles: true})); }", lyric
        )
        counter = page.locator("#music-lyrics-count")
        expect(counter).to_have_text(shown.replace(" of ", " / "))
        assert counter.evaluate("one => one.classList.contains('is-over')") != sings, (shown, sings)
    page.locator("#music-lyrics").evaluate(
        "box => { box.value = ''; box.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    page.goto(URL)
    page.click('#actions button:has-text("Song")')
    page.fill("#text", "Slow piano")
    for lyric, shown, sings in LYRICS:
        page.fill("#lyrics", lyric)
        expect(page.locator("#song-help .count")).to_have_text(shown)
        limit = shown.split(" of ")[1]
        expect(page.get_by_text(f"The lyrics can have {limit} characters.")).to_have_count(0 if sings else 1)
    page.fill("#lyrics", "")
    expect(page.locator("#song-help .count")).to_have_text("")
    page.locator("#actions [data-kind=picture]").first.click()
    page.close()
    print("PASS the lyric counter shows the limit for the script of the lyric, on both pages")


HEAD = "X:1\nM:4/4\nL:1/4\nQ:1/4=120\n"
# What each tune is: its text, the bars it is written in, the seconds it plays for, and whether it splits in two tracks.
TUNES = {
    "two voices": (HEAD + "V:Vocal\nV:Ins\nK:C\nV:Vocal\naaaa|aaaa|\nV:Ins\nA,A,A,A,|A,A,A,A,|\n", 2, 4, True),
    "voices on the line": (HEAD + "V:1\nV:2\nK:C\n[V:1]aaaa|aaaa|\n[V:2]A,A,A,A,|A,A,A,A,|\n", 2, 4, True),
    "chord names": (HEAD + 'K:C\n"Am"aaaa|"Am"aaaa|\n', 2, 4, True),
    "repeats": (HEAD + 'K:C\n|:"Am"aaaa|"Am"aaaa:|\n|:"C"cccc|"C"cccc:|\n', 4, 16, True),
    "long rests": (HEAD + "V:Vocal\nV:Ins\nK:C\nV:Vocal\naaaa|aaaa|\nV:Ins\nZ2|\n", 2, 4, True),
    "melody only": (HEAD + "K:C\naaaa|aaaa|\n", 2, 4, False),
}
# The strength of the sound with each switch, from the player's own output.
HEAR = """(() => {
  const compressor = AudioContext.prototype.createDynamicsCompressor;
  AudioContext.prototype.createDynamicsCompressor = function () {
    const made = compressor.call(this), ear = this.createAnalyser();
    ear.fftSize = 16384;
    made.connect(ear);
    window.pitches = () => {
      const levels = new Float32Array(ear.frequencyBinCount), at = hertz => Math.round(hertz / this.sampleRate * ear.fftSize);
      ear.getFloatFrequencyData(levels);
      return [880, 220].map(hertz => Math.max(...levels.slice(at(hertz) - 2, at(hertz) + 3)) > -60);
    };
    return made;
  };
})()"""


def check_score_player(context, problems):
    """A score plays its melody, its accompaniment, or both, and is as long as its notes with their repeats."""
    page = context.new_page()
    page.set_default_timeout(15000)
    page.on("pageerror", lambda error: problems.append(f"score player: {error}"))
    page.add_init_script(HEAR)
    page.goto(URL)
    page.wait_for_selector("#make")
    window = page.locator("dialog.window")
    for name, (abc, bars, seconds, splits) in TUNES.items():
        timed = page.evaluate(
            "async abc => { const {bars, seconds} = (await import('/score.js')).timing(abc); return [bars, seconds]; }",
            abc,
        )
        assert timed == [bars, seconds], (name, timed)
        page.evaluate("abc => document.dispatchEvent(new CustomEvent('score', {detail: {abc}}))", abc)
        expect(window.locator(".paper svg").first).to_be_visible()
        expect(window.locator(".sheet-play output")).to_have_text(f"0:00 / 0:{seconds:02}")
        expect(window.locator(".tracks")).to_be_visible(visible=splits)
        if name == "two voices":
            sung, rest = (window.get_by_role("button", name=label) for label in ("Vocal melody", "Accompaniment"))
            window.get_by_role("button", name="Repeat").click()
            window.get_by_role("button", name="Play the notes").click()
            page.wait_for_function("window.pitches?.().join() === 'true,true'")
            rest.click()
            page.wait_for_function("window.pitches().join() === 'true,false'")
            sung.click()
            rest.click()
            page.wait_for_function("window.pitches().join() === 'false,true'")
        window.get_by_role("button", name="Close").click()
    page.close()
    print("PASS a score plays its melody, its accompaniment or both, and knows its length")


# A grey clip of so many seconds, put in the file box as a person would.
ADD_CLIP = """async seconds => {
  const {nothing} = await import('/page/app/cut.js'), box = document.getElementById('file'), all = new DataTransfer();
  all.items.add(new File([await nothing(seconds * 24)], `Clip of ${seconds}.mp4`, {type: 'video/mp4'}));
  box.files = all.files;
  box.dispatchEvent(new Event('change'));
}"""
LONG = """async data => {
  const {read, bytes} = await import('/page/app/media.js');
  return (await read(bytes(data, 'video/mp4'), 'clip')).seconds;
}"""
# What one request may carry: noise is the hardest thing to make small.
FITTED = """async () => {
  const {pictures64, shrink} = await import('/page/app/media.js'), {fit, trim} = await import('/page/app/cut.js');
  const {fitVoice, writeWav} = await import('/page/app/sound.js');
  const canvas = new OffscreenCanvas(1600, 1600), pen = canvas.getContext('2d'), noise = pen.createImageData(1600, 1600);
  for (let at = 0; at < noise.data.length; at += 65536) crypto.getRandomValues(noise.data.subarray(at, at + 65536));
  for (let at = 3; at < noise.data.length; at += 4) noise.data[at] = 255;
  pen.putImageData(noise, 0, 0);
  const png = await canvas.convertToBlob(), many = Array(10).fill(png), sent = await pictures64(many);
  const few = await pictures64([png]), small = await shrink(png, 1e6), sides = [0, 1].map(() => new Float32Array(48000 * 100));
  const {nothing} = await import('/page/app/cut.js'), clip = await fit(await nothing(96), [1280, 720], 96);
  const wide = await trim(clip, [0, 4], 300000), voice = writeWav(sides, 48000);
  return {png: png.size, sent: sent.reduce((sum, one) => sum + one.length, 0), few: few[0].length, small: small.size, wide: wide.size,
    same: await fitVoice(voice, voice.size) === voice};
}"""


def check_limits(context, problems):
    """A clip or a recording that is too long shows which part is used before Make, and only that part is sent."""
    page = opened(context, "/", problems)
    sent = []

    def answer(route):
        if route.request.method != "POST":
            return route.fallback()
        sent.append(route.request.post_data_json)
        return route.fulfill(status=400, json={"error": "Read by the limits check."})

    def made(words=""):
        before = len(sent)
        page.fill("#text", words)
        page.wait_for_timeout(800)  # the page takes two presses within 0.7 s for one, and Chromium is that quick
        page.click("#make")
        for _ in range(150):
            if len(sent) > before:
                return sent[-1]
            page.wait_for_timeout(200)
        raise AssertionError("Nothing was sent.")

    context.route("**/api/v1/operations", answer)
    fits, span = page.locator("#fits"), page.locator("#span")
    page.evaluate(ADD_CLIP, 12)
    act = page.locator("#actions button")
    act.filter(has_text="Give it sound").click()
    most = page.evaluate("""async () => (await (await fetch('/api/v1/videos/backends/minimax_h3_flash')).json())
      .modes.find(mode => mode.id === 'video_to_audio').references[0].max_seconds""")
    expect(fits).to_have_text(re.compile(f"at most {round(most, 1):g} s"))
    expect(span).to_have_text(f"0.0 to {most:.1f} s")
    page.locator("#to").focus()
    page.keyboard.press("End")  # the other handle follows, so the part never grows past the limit
    expect(span).to_have_text(f"{12 - most:.1f} to 12.0 s")
    assert abs(page.evaluate(LONG, made("Rain")["source"]["data"]) - most) < 0.06
    act.filter(has_text="Trim").click()
    expect(fits).to_be_hidden()
    act.filter(has_text="Change it").click()
    body = made("Make it snow")
    assert body["num_frames"] / 24 <= page.evaluate(LONG, body["source"]["data"]) + 0.03, body["num_frames"]
    act.filter(has_text="New clip with this").click()
    expect(fits).to_have_text(re.compile(r"Only [\d.]+ s of Clip of 12 is used\."))
    page.get_by_role("button", name="Start from scratch").click()
    problems[:] = [one for one in problems if not one.startswith("400 ")]
    size = page.evaluate(FITTED)
    limit = 93 * 1024 * 1024
    assert size["png"] * 10 * 4 / 3 > limit > size["sent"], size
    assert size["few"] >= size["png"] and size["small"] <= 1_000_000 and size["wide"] <= 300_000 and size["same"], size
    page.close()
    context.unroute("**/api/v1/operations", answer)
    print("PASS a long clip shows the part that is used, and large files are made to fit")


def check_kinds(page):
    """H3 Flash has no rewriter of its own, so only the Prompt Assistant can offer it one."""
    page.route("**/api/v1/prompts", lambda route: route.fulfill(status=503, json={"error": "No language model."}))
    for kind, model in (("clip", "H3"), ("voice", "AuK"), ("song", "ACE")):
        page.locator(f"#actions [data-kind={kind}]").first.click()
        expect(page.locator("#model")).to_contain_text(model)
        expect(page.locator("#help-words")).to_be_hidden()
    page.locator("#actions [data-kind=picture]").first.click()
    expect(page.locator("#help-words")).to_be_visible()
    page.unroute("**/api/v1/prompts")
    page.reload()
    page.locator("#actions [data-kind=clip]").first.click()
    expect(page.locator("#help-words")).to_be_visible()
    print("PASS each kind opens on its default model, and a rewrite shows only where there is one")


def check_licenses(page):
    """The song controls credit ACE Music. Settings links to the model licenses and credits."""
    page.click('#actions button:has-text("Song")')
    expect(page.locator("#credit")).to_have_text("ACE Music")
    assert page.locator("#credit").get_attribute("href") == "https://acemusic.ai"
    page.click('#actions button:has-text("Picture")')
    expect(page.locator("#credit")).to_be_hidden()
    page.click("#prefs-open")
    page.click("#prefs-licenses")
    panel = page.locator("#prefs-part")
    expect(panel.get_by_role("link", name="Model licenses on GitHub")).to_have_attribute(
        "href", "https://github.com/CJHwong/open-imagine/blob/main/docs/reference/model-licenses.md"
    )
    for credit in ("Powered by MiniMax H3", "Powered by MiniMax-H3-Image", "Built with Fish Audio", "ACE Music"):
        expect(panel.get_by_role("link", name=credit, exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    print("PASS Settings links to model licenses and credits, and the song controls credit ACE Music")


def check_way_back(page):
    page.click("#prefs-open")
    page.click("#prefs-browser")
    page.get_by_role("button", name="Open the old page").click()
    page.wait_for_url(URL + "/old")
    page.locator("[aria-controls=settings-dialog]").first.click()
    page.locator("#settings-tab-appearance").click()
    page.get_by_role("link", name="Open the new page").click()
    page.wait_for_url(URL + "/")
    expect(page.locator(FINISHED)).to_have_count(2)
    print("PASS a person can go to the old page and come back")


def check_open_song(browser, problems):
    """Long lyrics stay in their page as it folds, and the panel beside a work has two even tabs and no cross."""
    context = browser.new_context(viewport={"width": 1180, "height": 800}, locale="en-US")
    first_line = "Paper boats on Harbour Street"

    def longer(route):
        route.fulfill(
            content_type="text/javascript", body=route.fetch().text().replace(first_line, "\\n".join([first_line] * 60))
        )

    context.route("**/examples/list.js", longer)
    page = opened(context, "/?full=12", problems)
    page.locator(f"{FINISHED}[data-kind=song] .open").first.click()
    page.wait_for_timeout(500)
    tabs = [page.locator(f"#tab-{name}").bounding_box()["width"] for name in ("settings", "details")]
    # A length that every tile inherits restyles the whole page at each change, and the way back then starts late.
    passed_on = page.evaluate("""() => {
      const [body, scroll, tile] = ['body', '#scroll', '#wall .tile'].map(part => getComputedStyle(document.querySelector(part)));
      const holders = {'--side': body, '--box-high': body, '--box': scroll};
      return Object.keys(holders).filter(name => holders[name].getPropertyValue(name) === tile.getPropertyValue(name));
    }""")
    assert passed_on == [], passed_on
    assert abs(tabs[0] - tabs[1]) < 2 and sum(tabs) > 300, tabs
    expect(page.locator("#panel-close")).to_be_hidden()
    page.click("#about")
    expect(page.locator("#panel")).to_be_hidden()
    top, tall, whole = page.evaluate("""() => {
      document.querySelector('#show .lyrics').scrollTop = 400;
      document.getElementById('close').click();
      const list = document.querySelector('.unfolding .lyrics');
      return [list.scrollTop, list.offsetHeight, list.scrollHeight];
    }""")
    assert top == 400 and tall < 800 < whole, (top, tall, whole)
    context.close()
    print("PASS long lyrics fold with their page, and the panel's tabs are even")


def check_message(browser, problems):
    """A message leaves the buttons under it free, and its own button still works."""
    for width in (1180, 390):
        context = browser.new_context(viewport={"width": width, "height": 800}, locale="en-US")
        page = opened(context, "/", problems)
        over, under, pressed = page.evaluate("""async () => {
          const {toast} = await import('/base.js'), note = document.getElementById('toast');
          let pressed = 0;
          toast('A message that is long enough to lie over some of the buttons', 'Undo', () => { pressed += 1; });
          await new Promise(done => setTimeout(done, 400));
          const box = note.getBoundingClientRect(), own = note.querySelector('button').getBoundingClientRect();
          const bar = document.getElementById('bar').getBoundingClientRect();
          const over = box.top < bar.bottom && box.bottom > bar.top;
          const under = document.elementFromPoint(box.left + 20, box.top + box.height / 2)?.id;
          document.elementFromPoint(own.left + own.width / 2, own.top + own.height / 2).click();
          return [over, under, pressed];
        }""")
        assert not over and under != "toast" and pressed == 1, (width, over, under, pressed)
        context.close()
    print("PASS a message leaves the buttons under it free")


def check_moving_examples(browser, problems):
    context = browser.new_context(viewport={"width": 1180, "height": 900}, locale="en-US")
    page = opened(context, "/", problems)
    clips = page.locator(".example video")
    expect(clips).to_have_count(3)
    for index in range(3):
        clips.nth(index).scroll_into_view_if_needed()
        page.wait_for_function("at => document.querySelectorAll('.example video')[at].currentTime > 0.2", arg=index)
    context.close()
    print("PASS the clip examples move")


def check_phone_bar_stays(browser, problems):
    """The bar and the row of the works stay in place while a long gallery scrolls under them."""
    context = browser.new_context(viewport={"width": 390, "height": 800}, locale="en-US")
    page = opened(context, "/", problems)
    page.locator("#text").fill(PROMPT)
    page.locator("#make").click()
    page.locator('#places [data-place="wall"]').click()
    expect(page.locator(FINISHED).first).to_be_visible(timeout=30_000)
    expect(page.locator("#mine #pick")).to_be_visible()
    page.evaluate("document.getElementById('walls').style.minHeight = '3000px'")
    page.evaluate("document.getElementById('scroll').scrollTop = 900")
    page.wait_for_function("document.getElementById('scroll').scrollTop === 900")
    bar, row = (page.locator(name).bounding_box() for name in ("#bar", "#mine"))
    assert bar["y"] == 0, f"the bar left the top of the screen: {bar}"
    assert abs(row["y"] - bar["height"]) <= 1, f"the row of the works is not below the bar: {row}, {bar}"
    # The wall counts from the top of the scrolled area. Counted from the page, the month would change late.
    wall = page.evaluate("document.getElementById('walls').offsetTop")
    assert wall < bar["height"], f"the wall still counts the bar: {wall}"
    context.close()
    print("PASS the bar stays at the top of a phone while the gallery scrolls")


def phone(browser, problems, width, works=1):
    """A touch screen with works in its gallery."""
    context = browser.new_context(
        viewport={"width": width, "height": 800}, has_touch=True, is_mobile=True, locale="en-US"
    )
    page = opened(context, "/", problems)
    for made in range(works):
        if page.locator('#places [data-place="make"]').is_visible():
            page.locator('#places [data-place="make"]').tap()
        page.fill("#text", f"{PROMPT} {made}")
        page.locator("#make").tap()
        page.wait_for_function(
            "made => document.querySelectorAll('#wall .tile[data-id]').length > made", arg=made, timeout=30_000
        )
    if page.locator('#places [data-place="wall"]').is_visible():
        page.locator('#places [data-place="wall"]').tap()
    expect(page.locator(FINISHED).first).to_be_visible(timeout=30_000)
    return context, page


OPEN = """() => [document.body.classList.contains('picking') && 'picked', document.body.dataset.place === 'make' && 'make',
  document.body.classList.contains('staged') && 'viewer', !document.getElementById('brush').hidden && 'marker',
  document.body.classList.contains('staged') && document.body.classList.contains('paneled') && 'details',
  document.querySelector('dialog[open]')?.id, document.querySelector(':popover-open:not(#tip)')?.id].filter(Boolean).join()"""


def check_phone_back(browser, problems):
    """Back closes one open thing for each press, the last one first, and only then leaves the page."""
    context, page = phone(browser, problems, 390)
    make, tile = '#places [data-place="make"]', f"{FINISHED} .open"
    walks = [
        (["#when"], ["periods", ""]),
        (["#pick"], ["picked", ""]),
        ([tile, "#about"], ["viewer,details", "viewer", ""]),
        ([tile, "#mark"], ["viewer,marker", "viewer", ""]),
        ([make, "#panel-model"], ["make,menu", "make", ""]),
        ([make, "#prefs-open"], ["make,prefs", "make", ""]),
    ]
    for presses, left in walks:
        for press in presses:
            page.locator(press).first.tap()
        for step, want in enumerate(left):
            if step:
                page.evaluate("history.back()")
            page.wait_for_function(f"want => ({OPEN})() === want", arg=want)
            depth = len([one for one in want.split(",") if one])
            page.wait_for_function("depth => (history.state?.layers || 0) === depth", arg=depth)
    # A search is one of them, and Back writes no entry of its own while it clears the words.
    page.locator("#find").evaluate(
        "node => { node.value = 'paper'; node.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    page.wait_for_function("history.state?.layers === 1")
    page.evaluate(
        "window.wrote = 0; const push = history.pushState; history.pushState = function (...given) { wrote++; return push.apply(this, given); }; history.back()"
    )
    page.wait_for_function("!document.getElementById('find').value && !history.state?.layers")
    page.wait_for_timeout(200)
    assert page.evaluate("wrote") == 0, "Back wrote an entry while it cleared the search"
    # What is closed by its own button takes its entry along, so Back never has a press that does nothing.
    page.locator(tile).first.tap()
    page.locator("#about").tap()
    page.locator("#panel-close").tap()
    page.locator("#close").tap()
    page.wait_for_function("!history.state?.layers")
    context.close()
    print("PASS Back on a phone closes one open thing for each press")


def check_phone_gallery(browser, problems):
    """Nothing lies on the works of a touch screen, and what acts on picked ones can be pressed."""
    context, page = phone(browser, problems, 390, works=2)
    page.locator(f"{FINISHED} .open").first.tap()
    page.wait_for_timeout(400)
    assert page.locator("#zoom").evaluate("node => getComputedStyle(node).opacity") == "0"
    page.locator("#close").tap()
    page.wait_for_function("!document.body.classList.contains('staged')")
    page.wait_for_timeout(400)
    for button in (".use", ".star"):
        seen = page.locator(f"#wall {button}").evaluate_all(
            "nodes => nodes.map(node => getComputedStyle(node).opacity)"
        )
        assert seen == ["0", "0"], f"{button} lies on a work: {seen}"
    corner = page.locator(f"{FINISHED} .use").first.bounding_box()
    page.touchscreen.tap(corner["x"] + corner["width"] / 2, corner["y"] + corner["height"] / 2)
    expect(page.locator("#stage")).to_be_visible()  # the corner opens the work, as the rest of it does
    page.locator("#mark").tap()
    page.set_viewport_size({"width": 344, "height": 800})
    crowded = page.locator("#stage-bar").evaluate("""bar => {
      const boxes = [...bar.querySelectorAll('button, a, input')].filter(node => node.checkVisibility()).map(node => node.getBoundingClientRect());
      return boxes.some((one, at) => one.right > innerWidth + 1 || boxes.slice(at + 1).some(two => one.right > two.left + 1 && two.right > one.left + 1));
    }""")
    assert not crowded, "the marker's tools lie over each other"
    page.locator("#close").tap()
    page.wait_for_function("!document.body.classList.contains('staged')")
    page.locator("#pick").tap()
    page.locator(f"{FINISHED} .open").first.tap()
    for width in (344, 750, 1180):
        page.set_viewport_size({"width": width, "height": 800})
        covered = page.locator(
            "#picked button"
        ).evaluate_all("""nodes => nodes.filter(node => {
          const box = node.getBoundingClientRect(); return !node.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)); }).map(node => node.textContent)""")
        assert not covered, f"at {width} these cannot be pressed: {covered}"
    context.close()
    print("PASS nothing lies on the works of a phone, and picked works can be saved and removed")


def check_carry_out(browser, problems):
    """In the phone app a held picture leaves with the finger, and a hold without a move is the menu."""
    context = browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True, locale="en-US")
    page = opened(context, "/", problems)
    page.fill("#text", PROMPT)
    page.click("#make")
    page.locator('#places [data-place="wall"]').click()
    expect(page.locator(FINISHED)).to_have_count(1, timeout=30000)
    page.evaluate("""() => {
      window.went = [];
      window.StudioClipboard = {
        offer: async (base64, name) => { went.push(`offer ${atob(base64).slice(1, 4)} ${name.split('.').pop()}`); },
        drag: async () => { went.push('drag'); },
      };
    }""")
    box = page.locator(FINISHED).bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + 60
    finger = context.new_cdp_session(page)

    def touch(kind, *spots):
        finger.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": a, "y": b} for a, b in spots]})

    menu = page.locator("#context")
    touch("touchStart", (x, y))
    expect(menu).to_be_visible()
    touch("touchEnd")
    page.wait_for_function("went.length === 1")
    expect(menu).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()

    page.evaluate("went.length = 0")
    touch("touchStart", (x, y))
    expect(menu).to_be_visible()
    touch("touchStart", (x, y), (x + 60, y + 60))
    for step in range(1, 5):
        touch("touchMove", (x - 8 * step, y), (x + 60 + 8 * step, y + 60))
    page.wait_for_timeout(300)
    touch("touchEnd")
    assert "drag" not in page.evaluate("went"), "a second finger takes the picture away"

    page.evaluate("went.length = 0")
    touch("touchStart", (x, y))
    expect(menu).to_be_visible()
    for step in range(1, 5):
        touch("touchMove", (x + 8 * step, y + 8 * step))
    page.wait_for_function("went.includes('drag')")
    expect(menu).to_be_hidden()
    touch("touchEnd")
    assert page.evaluate("went") == ["offer PNG png", "drag"], page.evaluate("went")

    # Android's drop and its answer to the drag come by two roads, so the answer can be first.
    page.evaluate("""() => {
      const files = new DataTransfer();
      files.items.add(new File(['x'], 'copy.png', {type: 'image/png'}));
      document.querySelector('#box').dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: files}));
    }""")
    expect(page.locator("#wall .tile[data-id].used")).to_have_count(1)
    expect(page.locator("#wall .tile[data-id]")).to_have_count(1)  # the work itself, and no second copy
    context.close()
    print("PASS a held picture leaves with the finger, and a hold alone opens the menu")


def check_unfolded(browser, problems):
    """On an unfolded phone the box is one row while the gallery scrolls, and whole when it is pressed."""
    context, page = phone(browser, problems, 750)
    # A short gallery: the smaller box must not change how far it scrolls, or the box opens and closes in turn.
    page.evaluate("""() => { document.activeElement.blur(); window.flips = 0; let was = false;
      new MutationObserver(() => { const now = document.body.classList.contains('slim'); if (now !== was) { was = now; flips++; } }).observe(document.body, {attributes: true}); }""")
    for high in (920, 980) if BROWSER != "webkit" else ():  # a phone of WebKit takes no wheel
        page.set_viewport_size({"width": 750, "height": high})
        page.evaluate("document.getElementById('scroll').scrollTop = 0")
        page.wait_for_timeout(300)
        page.evaluate("flips = 0")
        page.mouse.move(300, 300)
        for _ in range(14):
            page.mouse.wheel(0, 40)
            page.wait_for_timeout(50)
        assert page.evaluate("flips") == 1, f"the box opens and closes in turn on a screen of {high} px"
    page.set_viewport_size({"width": 750, "height": 800})
    page.evaluate(
        "document.getElementById('scroll').scrollTop = 0; document.getElementById('walls').style.minHeight = '3000px'"
    )
    page.wait_for_function("!document.body.classList.contains('slim')")
    whole = page.locator("#box").bounding_box()["height"]
    page.evaluate("document.getElementById('scroll').scrollTop = 600")
    page.wait_for_function("document.body.classList.contains('slim')")
    assert page.locator("#box").bounding_box()["height"] < whole * 0.6
    page.locator("#text").tap()
    page.wait_for_function("!document.body.classList.contains('slim')")
    # Back at the top with the words still in hand, the box stays whole after a look at a work.
    page.evaluate("document.getElementById('scroll').scrollTop = 0")
    page.locator(f"{FINISHED} .open").first.tap()
    page.wait_for_function("document.body.classList.contains('staged')")
    page.locator("#close").tap()
    page.wait_for_function("!document.body.classList.contains('staged')")
    page.wait_for_function("!document.body.classList.contains('slim')")
    page.evaluate("document.activeElement.blur(); document.getElementById('scroll').scrollTop = 700")
    page.wait_for_function("document.body.classList.contains('slim')")
    page.evaluate("document.getElementById('scroll').scrollTop = 0")
    page.wait_for_function("!document.body.classList.contains('slim')")
    context.close()
    print("PASS an unfolded phone gives the screen to the gallery while it scrolls")


def check_phone_app(browser, problems):
    """The phone app adds these three to the page. Its own listener refuses the pairing routes."""
    context = browser.new_context(viewport={"width": 390, "height": 800}, locale="en-US")
    context.add_init_script("window.told = []; window.PhoneBridge = {postMessage: word => told.push(word)};")
    context.route("**/connect/**", lambda route: route.fulfill(status=403, body="forbidden"))
    page = opened(context, "/", problems)
    page.evaluate("document.documentElement.dataset.phoneApp = 'reachable'")
    page.evaluate("""() => {
      window.StudioClipboard = {read: async () => [{name: 'dot.png', mime: 'image/png', base64:
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='}]};
      dispatchEvent(new Event('studio-clipboard-changed'));
      dispatchEvent(new Event('studio-clipboard-changed'));
    }""")
    expect(page.locator("#paste")).to_have_count(1)
    assert page.evaluate("async () => (await (await import('./import.js')).pasted())[0].size") > 60
    page.evaluate("async () => (await import('./settings.js')).open('phone')")
    page.get_by_role("button", name="Connection options").click()
    # Without the page's key the app gets a 404 for its private jobs, and shows no notice.
    assert page.evaluate("told.includes(`key ${localStorage.studioKey}`)"), "the app does not get the page's key"
    told = page.evaluate("told.filter(word => !word.startsWith('key '))")  # a failure prints this list
    assert any(re.fullmatch("bars #[0-9a-f]{6} #[0-9a-f]{6}", word) for word in told), told
    assert told[-1] == "connection", told
    page.evaluate("document.documentElement.style.setProperty('--safe-top', '30px')")
    assert page.locator("#bar").evaluate("node => getComputedStyle(node).paddingTop") == "30px", (
        "the page does not read the inset that the app sets"
    )
    page.reload()
    page.fill("#text", PROMPT)
    page.click("#make")
    expect(page.locator(FINISHED)).to_have_count(1, timeout=30000)
    endings = page.evaluate("told.filter(word => word.startsWith('ended '))")
    assert len(endings) == 1, endings
    assert re.fullmatch("ended [0-9a-f]{32} succeeded", endings[0]), endings
    # Android's WebView takes a picture for the clipboard, reports success and copies nothing.
    page.evaluate("window.StudioClipboard = {write: async base64 => { window.copied = base64; }}")
    page.locator(FINISHED).click(button="right")
    page.get_by_text("Copy picture", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Picture copied.")
    assert base64.b64decode(page.evaluate("copied")).startswith(b"\x89PNG"), "the app gets no picture to copy"
    page.locator(FINISHED).click(button="right")
    expect(page.get_by_text("Share", exact=True)).to_have_count(0)  # an older app would save the file instead
    page.keyboard.press("Escape")
    page.evaluate("""() => {
      window.parts = [];
      window.StudioBridge = {postMessage: word => parts.push(JSON.parse(word))};
      window.StudioClipboard.shares = true;
    }""")
    page.locator(FINISHED).click(button="right")
    page.get_by_text("Share", exact=True).click()
    page.wait_for_function("parts.at(-1)?.kind === 'end'")
    first = page.evaluate("parts[0]")
    assert first["share"] is True and first["mime"] == "image/png" and first["name"].endswith(".png"), first
    context.close()
    print("PASS the phone app gets its connection button, its paste, and the ending of a run")


def main():
    problems: list[str] = []
    with sync_playwright() as playwright:
        browser = launch(playwright)
        view = {"viewport": {"width": 1180, "height": 800}, "locale": "en-US"}
        if BROWSER == "webkit":  # its other windows are private ones
            context = playwright.webkit.launch_persistent_context(tempfile.mkdtemp(), **view)
        else:
            context = browser.new_context(**view)
        page = opened(context, "/", problems)
        check_make(page)
        check_private_window(browser, problems)
        check_private()
        check_earlier_works(context, problems)
        check_stop_other(page)
        check_kinds(page)
        check_libraries(page)
        check_licenses(page)
        check_way_back(page)
        check_sounds(context, problems)
        check_long_reference(context, problems)
        check_score_file(context, problems)
        check_score_words(context, problems)
        check_cut_song(context, problems)
        check_lyric_count(context, problems)
        check_limits(context, problems)
        check_score_player(context, problems)
        check_phone_app(browser, problems)
        check_phone_bar_stays(browser, problems)
        if BROWSER != "firefox":  # it has no touch screen to stand in for a phone
            check_phone_back(browser, problems)
            check_phone_gallery(browser, problems)
            check_unfolded(browser, problems)
        if BROWSER in ("chrome", "chromium"):  # the touches come over its own protocol, and Android's WebView is one
            check_carry_out(browser, problems)
        check_open_song(browser, problems)
        check_erase(context, problems)
        check_message(browser, problems)
        check_moving_examples(browser, problems)
        check_first_run(browser, problems)
        chinese = browser.new_context(viewport={"width": 390, "height": 800}, locale="zh-TW")
        phone = opened(chinese, "/", problems)
        expect(phone.locator("#places")).to_contain_text("製作")
        assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print("PASS a phone gets the Chinese page, and nothing is wider than the screen")
        browser.close()
    assert not problems, problems
    print("PASS no page error and no missing file")


main()
