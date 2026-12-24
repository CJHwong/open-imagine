"""Music workflows on a fresh stub: two outputs, and a recording that switches the engine.

uv run --with playwright python tests/e2e/verify_music_workflows.py <port>
No model is loaded. Transcription exports are fixtures; runtime exports have unit coverage.
"""

import base64
import io
import sys
import wave

from playwright.sync_api import expect, sync_playwright
from tile_words import tile_word_faults


def stored_sources(page):
    """The ids in the Music source store. One id means every song shares one recording."""
    return page.evaluate(
        """async () => {
      const db = await new Promise((resolve, reject) => {
        const request = indexedDB.open('studio-music');
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      const ids = await new Promise((resolve, reject) => {
        const request = db.transaction('sources', 'readonly').objectStore('sources').getAllKeys();
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      db.close();
      return ids;
    }"""
    )


def stored_draft(page):
    """The saved form draft, including the reference pointer."""
    return page.evaluate(
        """async () => {
      const db = await new Promise((resolve, reject) => {
        const request = indexedDB.open('studio-music');
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      const draft = await new Promise((resolve, reject) => {
        const request = db.transaction('state', 'readonly').objectStore('state').get('draft');
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      db.close();
      return draft;
    }"""
    )


def verify_automatic_instrumental(browser, base):
    """Blank words imply instrumental without hiding the optional lyrics editor."""
    page = browser.new_page()
    submitted = []
    page.on(
        "request",
        lambda request: (
            submitted.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/operations")
            else None
        ),
    )

    def metadata(route):
        answer = route.fetch()
        route.fulfill(
            response=answer, json={**answer.json(), "score": 'X:1\nT:Stub planned score\nM:4/4\nL:1/4\nK:C\n"C"CDEF|'}
        )

    page.route("**/operations/*/metadata", metadata)
    page.goto(base + "/old?workspace=music")
    page.locator("#music-style").fill("Gentle acoustic piano")
    expect(page.locator("#music-instrumental")).to_have_count(0)
    expect(page.locator("#music-lyrics")).to_be_visible()
    for count, lyrics, instrumental in [(1, "", True), (2, "  \n\t ", True), (3, "[Verse]\nMorning melody", False)]:
        page.locator("#music-style").fill("Gentle acoustic piano")
        page.locator("#music-lyrics").fill(lyrics)
        expect(page.locator("#music-generate")).to_be_enabled()
        page.locator("#music-generate").click()
        expect(page.locator(".music-song")).to_have_count(count)
        # The run keeps its words, by the user's decisions of 2026-12-11 and 2026-12-12.
        expect(page.locator("#music-style")).to_have_value("Gentle acoustic piano")
        expect(page.locator("#music-lyrics")).to_have_value(lyrics)
        assert submitted[-1]["instrumental"] is instrumental
        expect(page.locator("#music-instrumental")).to_have_count(0)
        expect(page.locator("#music-lyrics")).to_be_visible()
        if count == 2:
            page.reload()
            expect(page.locator(".music-song")).to_have_count(2)
            expect(page.locator("#music-instrumental")).to_have_count(0)
            expect(page.locator("#music-lyrics")).to_be_visible()
            page.locator("#music-studio").evaluate("""studio=>{
              for(const song of studio.songs) song.settings={...song.settings,instrumental:true,lyrics:'Old ignored words'};
            }""")
            bar = page.locator(".music-output-details:not([hidden])")
            bar.get_by_role("button", name="More actions", exact=True).click()
            bar.get_by_role("menuitem", name="Reuse style, lyrics and seed", exact=True).click()
            # Reuse focuses Style in its next animation frame, and a fill before that frame
            # types into Style. Style may hold focus already, so wait out the frame itself.
            page.evaluate("new Promise(resolve => requestAnimationFrame(() => resolve()))")
            expect(page.locator("#music-instrumental")).to_have_count(0)
            expect(page.locator("#music-lyrics")).to_be_visible()
            expect(page.locator("#music-lyrics")).to_have_value("")
            assert page.locator("#music-seed").input_value() == page.locator("#music-studio").evaluate(
                "studio => String(studio.songs.find(song => song.id === studio.selectedId).seed)"
            )
            page.locator("#music-lyrics").fill("Words to replace")
            bar.get_by_role("button", name="More actions", exact=True).click()
            bar.get_by_role("menuitem", name="Use this score", exact=True).click()
            expect(page.get_by_role("dialog", name="ABC score", exact=True)).to_have_count(0)
            expect(page.locator("#music-instrumental")).to_have_count(0)
            expect(page.locator("#music-lyrics")).to_be_visible()
            expect(page.locator("#music-lyrics")).to_have_value("Words to replace")
    # Older drafts could keep words while an explicit instrumental switch was on.
    page.evaluate("""async()=>{
      const {saveMusicDraft}=await import('/page/lib/music-store.js');
      const studio=document.querySelector('#music-studio');
      await saveMusicDraft({...studio.savedDraft(),lyrics:'[Verse]\\nPreviously ignored words',instrumental:true});
    }""")
    page.reload()
    expect(page.locator("#music-instrumental")).to_have_count(0)
    expect(page.locator("#music-lyrics")).to_be_visible()
    expect(page.locator("#music-lyrics")).to_have_value("")
    page.locator("#music-style").fill("Gentle acoustic piano")
    page.locator("#music-generate").click()
    expect(page.locator(".music-song")).to_have_count(4)
    assert submitted[-1]["instrumental"] is True
    page.close()


def verify_cancel_restores_words(browser, base):
    """Run keeps the words it sent and resets the count, and Cancel puts the count back."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.evaluate("document.querySelector('music-studio').setKeeping(false)")
    page.locator("#music-style").fill("Gentle acoustic piano")
    page.locator("#music-lyrics").fill("[Verse]\nMorning melody")
    page.locator(".music-advanced-fields").evaluate("node => { node.open = true; }")
    # Sixteen variations keep the stub busy long enough to stop it.
    page.locator("#music-count").select_option("16")
    page.locator("#music-generate").click()
    expect(page.locator("#music-style")).to_have_value("Gentle acoustic piano")
    expect(page.locator("#music-lyrics")).to_have_value("[Verse]\nMorning melody")
    expect(page.locator("#music-count")).to_have_value("1")
    page.wait_for_function(
        "document.getElementById('music-run-labels').getAttribute('data-state') === 'busy'", timeout=30000
    )
    assert not page.locator("#music-generate").is_enabled(), "The form button must wait while a run goes"
    page.locator("#shared-operation:not([hidden])").wait_for(timeout=10000)
    page.locator("#shared-operation-cancel").click()
    page.wait_for_function(
        "document.getElementById('music-run-labels').getAttribute('data-state') === 'idle'", timeout=30000
    )
    expect(page.locator("#music-style")).to_have_value("Gentle acoustic piano")
    expect(page.locator("#music-lyrics")).to_have_value("[Verse]\nMorning melody")
    expect(page.locator("#music-count")).to_have_value("16")
    page.close()


def verify_failure_restores_inputs(browser, base, audio):
    """A run keeps the words, the seed and the reference, and a failed run puts back the rest."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.evaluate("document.querySelector('music-studio').setKeeping(false)")
    page.locator("#music-style").fill("Gentle acoustic piano")
    page.locator("#music-lyrics").fill("[Verse]\nMorning melody")
    page.locator(".music-advanced-fields").evaluate("node => { node.open = true; }")
    page.locator("#music-seed").fill("99")
    page.locator("#music-steps").select_option("16")
    page.locator("#music-cfg-scale").fill("1.4")
    page.locator("#music-count").select_option("16")
    with page.expect_file_chooser() as chosen:
        page.locator("#music-reference-choose").click()
    chosen.value.set_files({"name": "reference.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
    expect(page.locator("#music-mode")).to_have_value("cover")
    page.locator("#music-generate").click()
    # The run keeps the words, the recording and the seed, by the user's decision of 2026-12-12.
    expect(page.locator("#music-style")).to_have_value("Gentle acoustic piano")
    expect(page.locator("#music-lyrics")).to_have_value("[Verse]\nMorning melody")
    expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
    expect(page.locator("#music-mode")).to_have_value("cover")
    expect(page.locator("#music-seed")).to_have_value("99")
    expect(page.locator("#music-count")).to_have_value("1")
    expect(page.locator("#music-steps")).to_have_value("32")
    expect(page.locator("#music-cfg-scale")).to_have_value("1")
    expect(page.locator("#music-cot")).to_have_value("full")
    expect(page.locator("#music-abc")).to_have_value("")
    page.locator("#music-studio").evaluate(
        """() => {
            const studio = document.querySelector('#music-studio');
            studio.restoreAfterFailure({
                client_id: studio.options.clientId, kind: 'music', status: 'failed'
            });
        }"""
    )
    expect(page.locator("#music-style")).to_have_value("Gentle acoustic piano")
    expect(page.locator("#music-lyrics")).to_have_value("[Verse]\nMorning melody")
    expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
    expect(page.locator("#music-mode")).to_have_value("cover")
    expect(page.locator("#music-seed")).to_have_value("99")
    expect(page.locator("#music-count")).to_have_value("16")
    expect(page.locator("#music-steps")).to_have_value("16")
    expect(page.locator("#music-cfg-scale")).to_have_value("1.4")
    page.locator("#music-generate").click()
    page.wait_for_function(
        "document.getElementById('music-run-labels').getAttribute('data-state') === 'idle'", timeout=30000
    )
    assert errors == [], errors
    page.close()


def verify_score_sheet(browser, base):
    """A score previews as the engraved sheet, wears the staff tile and plays."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.locator("#music-style").fill("Warm piano pop")
    page.locator('label[for="music-mode-plan"]').click()
    page.locator("#music-generate").click()
    expect(page.locator(".music-song.is-score")).to_have_count(1, timeout=30000)
    card = page.locator(".music-song:not([hidden])")
    # The engraver loads as a module, so the sheet arrives after the card.
    # The engraver writes one SVG per line, so the first is the check.
    expect(card.locator(".music-sheet-notes svg").first).to_be_visible(timeout=60000)
    expect(card.locator(".music-song-style")).to_have_count(0)
    assert page.evaluate(
        "() => document.querySelector('.music-strip .music-thumb:not(.music-pending-thumb) + .tile-words .music-thumb-note')"
        ".innerHTML.includes('i-score')"
    ), "A score tile must wear the staff, not the note glyph"
    assert not tile_word_faults(page), tile_word_faults(page)
    assert page.evaluate(
        "() => document.querySelector('gallery-browser[workspace=\"music\"]').items.every(item => item.score)"
    )
    play = card.locator("[data-music-score-play]")
    expect(play).to_have_attribute("aria-pressed", "false")
    play.click()
    expect(play).to_have_attribute("aria-pressed", "true", timeout=30000)
    play.click()
    expect(play).to_have_attribute("aria-pressed", "false")
    assert errors == [], errors
    page.close()
    print("PASS a score previews as the engraved sheet, wears the staff tile and plays")


def verify_reload_cancel_restores(browser, base, audio):
    """A reload during a run keeps the snapshot the submit took, and a cancel puts it back."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.locator("#music-style").fill("Warm piano pop")
    page.locator("#music-lyrics").fill("[Verse]\nA long morning")
    page.locator(".music-advanced-fields").evaluate("node => { node.open = true; }")
    page.locator("#music-seed").fill("99")
    with page.expect_file_chooser() as chosen:
        page.locator("#music-reference-choose").click()
    chosen.value.set_files({"name": "reference.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
    expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
    # A submit waits for the recording's record before it empties the form; this one does too.
    page.wait_for_function("() => Boolean(document.querySelector('music-studio').reference?.sourceId)", timeout=10000)
    # The submit is simulated, because a real run can import while the page reloads and
    # then clears the snapshot for the right reason. The store path is the same one a
    # submit takes: the form empties and the snapshot keeps the recording's id.
    page.evaluate("""() => {
      const studio = document.querySelector('music-studio');
      studio.setOperation({id: 'reload-test', kind: 'music', status: 'running', client_id: 'another-tab'});
      studio.clearInputs();
    }""")
    page.wait_for_function("() => Boolean(sessionStorage.getItem('studio-music-cleared'))", timeout=10000)
    saved = page.evaluate("() => JSON.parse(sessionStorage.getItem('studio-music-cleared'))")
    assert saved["style"] == "Warm piano pop" and saved["lyrics"] == "[Verse]\nA long morning", saved
    assert saved["advanced"]["seed"] == "99", saved["advanced"]
    assert saved["reference"]["sourceId"] and "blob" not in saved["reference"], saved["reference"]
    assert saved["operationId"] == "reload-test", saved
    # A real submit leaves the link that keeps the recording alive until its song lands;
    # without it the startup sweep would rightly remove the unreferenced record.
    page.evaluate(
        """async (source) => {
      const store = await import('/page/lib/music-store.js');
      await store.putMusicLink({id: 'reload-test', sourceId: source.sourceId, name: source.name});
    }""",
        saved["reference"],
    )
    page.reload()
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    # The submit kept the words, so the reloaded draft holds them.
    expect(page.locator("#music-style")).to_have_value("Warm piano pop")
    page.wait_for_function("() => !document.querySelector('music-studio').busy", timeout=30000)
    # The reload's own draft also holds the recording, so it goes first: the cancel below is
    # what has to bring it back, from the snapshot's id.
    page.locator("#music-reference-remove").click()
    expect(page.locator("#music-reference-name")).to_have_text("")
    page.evaluate(
        """(operation) => document.querySelector('music-studio').restoreAfterFailure(operation)""",
        {"id": saved["operationId"], "client_id": "another-tab", "kind": "music", "status": "cancelled"},
    )
    expect(page.locator("#music-style")).to_have_value("Warm piano pop")
    expect(page.locator("#music-lyrics")).to_have_value("[Verse]\nA long morning")
    expect(page.locator("#music-seed")).to_have_value("99")
    expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
    expect(page.locator("#music-mode")).to_have_value("cover")
    restored = page.evaluate(
        """async () => {
      const bytes = new Uint8Array(await document.querySelector('music-studio').reference.blob.arrayBuffer());
      let text = '';
      for (const byte of bytes) text += String.fromCharCode(byte);
      return btoa(text);
    }"""
    )
    assert restored == base64.b64encode(audio.getvalue()).decode()
    assert page.evaluate("() => sessionStorage.getItem('studio-music-cleared')") is None
    assert errors == [], errors
    page.close()
    print("PASS a reload during a run keeps the submit's snapshot, and Cancel puts it back")


def verify_source_across_tabs(browser, base, audio):
    """A song imported by another tab still points at the recording that made it."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    first, second = context.new_page(), context.new_page()
    errors = []
    for page in (first, second):
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/old?workspace=music")
        page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    try:
        # A run's link claims its recording before the song imports, and the form may drop the
        # recording in that time, so the link can be the only claimant for a while. A sweep in any tab must keep that source until the link expires.
        held = second.evaluate("""async () => {
          const store = await import('/page/lib/music-store.js');
          const id = 'held-' + Date.now();
          // The link first: each tab sweeps once when it restores, and the first tab's sweep can
          // land between two writes. A source with no link yet is unclaimed, and goes.
          await store.putMusicLink({id: 'run-' + id, sourceId: id, name: 'held.wav'});
          await store.putMusicSource({id, blob: new Blob([new Uint8Array(16)], {type: 'audio/wav'}), name: 'held.wav'});
          await store.sweepMusicSources();
          const source = await store.musicSource(id);
          const link = await store.musicLink('run-' + id);
          await store.deleteMusicLink('run-' + id);
          await store.sweepMusicSources();
          const gone = await store.musicSource(id);
          return Boolean(source) && Boolean(link) && !gone;
        }""")
        assert held, "A sweep removed the recording an unfinished run will claim"
        # The tab that starts the run hands the import to the other one, as a closed tab would.
        first.evaluate("() => { document.querySelector('music-studio').importSong = async () => {}; }")
        with first.expect_file_chooser() as chosen:
            first.locator("#music-reference-choose").click()
        chosen.value.set_files({"name": "hum.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
        expect(first.locator("#music-reference-name")).to_have_text("hum.wav")
        first.locator("#music-style").fill("Warm piano pop")
        first.locator("#music-generate").click()
        second.wait_for_function(
            "() => document.querySelector('music-studio').songs.some(song => song.sourceId)", timeout=20000
        )
        song = second.evaluate(
            """() => {
          const song = document.querySelector('music-studio').songs.find(item => item.sourceId);
          return {id: song.id, sourceId: song.sourceId};
        }"""
        )
        second.evaluate(
            "id => { const studio = document.querySelector('music-studio'); studio.selectedId = id; studio.renderSongs(); }",
            song["id"],
        )
        card = second.locator(f'.music-output-bars [data-song-id="{song["id"]}"]')
        card.locator("[data-music-more]").click()
        card.get_by_role("menuitem", name="Use the original recording", exact=True).click()
        expect(second.locator("#music-reference-name")).to_have_text("hum.wav")
        restored = second.evaluate(
            """async () => {
          const bytes = new Uint8Array(await document.querySelector('music-studio').reference.blob.arrayBuffer());
          let text = '';
          for (const byte of bytes) text += String.fromCharCode(byte);
          return btoa(text);
        }"""
        )
        assert restored == base64.b64encode(audio.getvalue()).decode()
        assert errors == [], errors
        print("PASS a tab that did not start the run still restores the original recording")
    finally:
        context.close()


# Starts a sweep the moment a write that holds a recording commits, ahead of whatever the
# writer does next. A sweep from another tab can land there, so a recording written apart
# from the record that claims it is removed.
SWEEP_AFTER_SOURCE_WRITE = """(() => {
  const open = IDBDatabase.prototype.transaction;
  IDBDatabase.prototype.transaction = function (stores, mode, ...rest) {
    const tx = open.call(this, stores, mode, ...rest);
    const names = [].concat(stores);
    if (mode === 'readwrite' && names.includes('sources') && !names.includes('links') && window.sweepNext) {
      window.sweepNext = false;
      tx.addEventListener('complete', () => { window.sweeps = (window.sweeps || 0) + 1; window.musicStore.sweepMusicSources(); });
    }
    return tx;
  };
})()"""


def verify_source_survives_sweep(browser, base, audio):
    """A recording and the draft or song that claims it land together, so no sweep splits them."""
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(SWEEP_AFTER_SOURCE_WRITE)
    page = context.new_page()
    try:
        page.goto(base + "/old?workspace=music")
        page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
        page.evaluate(
            "async () => { window.musicStore = await import('/page/lib/music-store.js'); window.sweepNext = true; }"
        )
        page.locator("#music-reference").set_input_files(
            {"name": "hum.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()}
        )
        page.wait_for_function("document.querySelector('music-studio').reference?.sourceId")
        kept = page.evaluate("""async () => {
          const id = document.querySelector('music-studio').reference.sourceId;
          const draft = await window.musicStore.musicDraft();
          return {sweeps: window.sweeps, claimed: draft?.reference?.sourceId === id,
            stored: Boolean(await window.musicStore.musicSource(id))};
        }""")
        assert kept == {"sweeps": 1, "claimed": True, "stored": True}, kept
        page.reload()
        page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
        expect(page.locator("#music-reference-name")).to_have_text("hum.wav")
        # A restored bundle brings each song with its recording, under the same rule. The
        # bundle's song is a copy of a real one, so it carries every field a song has.
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-generate").click()
        expect(page.locator(".music-song")).to_have_count(1)
        imported = page.evaluate(
            """async (bytes) => {
          window.musicStore = await import('/page/lib/music-store.js');
          const studio = document.querySelector('music-studio');
          const [made] = await window.musicStore.musicSongs();
          const {blob, ...record} = made;
          const source = new Blob([Uint8Array.from(atob(bytes), c => c.charCodeAt(0)), 'bundle'], {type: 'audio/wav'});
          const sourceId = await window.musicStore.sourceIdFor(source);
          window.sweeps = 0;
          window.sweepNext = true;
          const result = await studio.restoreBundle([{id: 'bundle-song', record: {...record, sourceId,
            settings: {...record.settings, reference_name: 'bundle.wav'}},
            media: [{role: 'audio', blob}, {role: 'source', blob: source}]}]);
          return {result, sweeps: window.sweeps, stored: Boolean(await window.musicStore.musicSource(sourceId))};
        }""",
            base64.b64encode(audio.getvalue()).decode(),
        )
        assert imported == {"result": {"imported": 1, "skipped": 0}, "sweeps": 1, "stored": True}, imported
    finally:
        context.close()


def verify_reset(browser, base):
    """Reset clears the words, the reference and the workflow, and a refresh agrees."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    dialogs = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
    page.goto(base + "/old?workspace=music")
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.locator("#music-style").fill("Reset probe")
    page.locator("#music-lyrics").fill("[Verse]\nA line to reset")
    page.locator("label[for=music-mode-plan]").click()
    page.wait_for_timeout(500)
    page.get_by_role("button", name="Reset inputs", exact=True).click()
    page.wait_for_timeout(400)
    assert page.input_value("#music-style") == ""
    assert page.input_value("#music-lyrics") == ""
    assert page.locator('input[name="music-workflow"]:checked').get_attribute("value") == "generate"
    assert dialogs and "Reset this workspace's inputs?" in dialogs[-1]
    page.reload()
    page.wait_for_function("Boolean(document.querySelector('music-studio').capabilities)")
    page.wait_for_timeout(900)
    assert page.input_value("#music-style") == ""
    assert page.input_value("#music-lyrics") == ""
    page.close()


def main():
    base = f"http://127.0.0.1:{int(sys.argv[1])}"
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, 24000, 2400, "NONE", "not compressed"))
        wav.writeframes(bytes(4800))
    midi = b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x60MTrk\x00\x00\x00\x04\x00\xff\x2f\x00"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors, submitted = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: (
                submitted.append(request.post_data_json)
                if request.method == "POST" and request.url.endswith("/operations")
                else None
            ),
        )

        def metadata(route):
            answer = route.fetch()
            body = answer.json()
            if body.get("metadata", {}).get("mode") == "transcribe":
                body["metadata"]["artifacts"] = [
                    {
                        "name": "composition.mid",
                        "content_type": "audio/midi",
                        "base64": base64.b64encode(midi).decode(),
                    },
                    {
                        "name": "melody_vocal.mid",
                        "content_type": "audio/midi",
                        "base64": base64.b64encode(midi).decode(),
                    },
                    {
                        "name": "chords.lab",
                        "content_type": "text/plain",
                        "base64": base64.b64encode(b"0.0\t2.0\tC\n").decode(),
                    },
                    {
                        "name": "key.lab",
                        "content_type": "text/plain",
                        "base64": base64.b64encode(b"0.0\t2.0\tC major\n").decode(),
                    },
                    {
                        "name": "beat.lab",
                        "content_type": "text/plain",
                        "base64": base64.b64encode(b"0.0\t1\n").decode(),
                    },
                ]
            route.fulfill(response=answer, json=body)

        page.route("**/operations/*/metadata", metadata)
        page.goto(base + "/old?workspace=music")
        expect(page.locator("#workspace-tabs button")).to_have_text(["Image", "Video", "Voice", "Music"])
        expect(page.locator("#backend-toggle .name")).to_have_text("YuE2")
        expect(page.locator("#music-empty-hint")).to_have_text(
            "Describe the music style. Add lyrics, or leave them blank for instrumental music."
        )
        expect(page.get_by_text("Write a style and lyrics, then generate music.", exact=True)).to_have_count(0)
        expect(page.get_by_role("radiogroup", name="Music mode")).to_have_class("modes")
        expect(page.locator("#music-mode-generate")).to_be_checked()
        expect(page.locator("#music-mode-plan")).to_be_enabled()
        assert page.evaluate("""() => {
          const properties=['display','marginTop','marginBottom','height','gap','fontSize','alignItems','justifyContent'];
          const music=getComputedStyle(document.querySelector('label[for="music-mode-generate"]'));
          const image=getComputedStyle(document.querySelector('label[for="mode-generate"]'));
          return properties.every(property=>music[property]===image[property]);
        }"""), "Music mode labels do not match the shared Image mode styling"
        expect(page.locator("#music-controls select#music-output")).to_have_count(0)
        expect(page.get_by_role("radiogroup", name="Music mode").get_by_role("radio")).to_have_count(2)
        expect(page.locator("#music-controls .music-advanced-fields")).to_have_count(1)
        advanced = page.locator(".music-advanced-fields")
        assert not advanced.evaluate("node=>node.open")
        # The recording is the switch, so its door is always open.
        expect(page.locator(".music-reference-fields")).to_be_visible()
        expect(page.locator("#music-reference-choose")).to_be_visible()
        expect(page.locator(".music-reference-scope")).to_be_hidden()
        expect(page.locator("#music-generate")).to_be_disabled()
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-lyrics").fill("[Verse]\nMorning settles on the street")
        advanced.locator("summary").click()
        page.locator("#music-seed").fill("42")
        page.locator("#music-cfg-scale").fill("9")
        page.locator("#music-steps").select_option("8")
        # Sampling is the engine's own recipe until a field names a value.
        expect(page.locator("#music-temperature")).to_have_value("")
        page.locator("#music-temperature").fill("0.8")
        page.locator("#music-penalty-window").fill("32")
        page.locator("#music-max-tokens").fill("4096")
        page.locator('label[for="music-mode-plan"]').click()
        expect(page.locator("#music-mode")).to_have_value("plan")
        expect(page.locator("#music-go-sub")).to_have_text("about 10 s")
        expect(page.locator("#music-steps")).to_be_hidden()
        page.locator("#music-generate").click()
        expect(page.locator(".music-song.is-score")).to_have_count(1)
        expect(page.locator(".music-song audio")).to_have_count(0)
        expect(page.locator(".music-count")).to_have_text("0 songs, 1 score, kept in this browser.")
        bar = page.locator(".music-output-details:not([hidden])")
        bar.get_by_role("button", name="More actions", exact=True).click()
        expect(bar.get_by_role("menuitem", name="Use this score", exact=True)).to_be_enabled()
        # A score has no recording to send, so the item is absent, not disabled.
        expect(bar.get_by_role("menuitem", name="Use as video audio", exact=True)).to_have_count(0)
        page.keyboard.press("Escape")
        assert submitted[-1]["mode"] == "plan"
        assert submitted[-1]["steps"] == 32 and submitted[-1]["cfg_scale"] == 1
        assert submitted[-1]["sampling"] == {"temperature": 0.8, "penalty_window": 32, "max_tokens": 4096}
        assert "temperature" not in submitted[-1]
        score = page.locator("#music-studio").evaluate("node=>node.songs[0].score")
        assert score.startswith("X:")
        page.reload()
        expect(page.locator("#music-mode")).to_have_value("plan")
        expect(page.locator("#music-mode-plan")).to_be_checked()
        expect(page.locator(".music-song.is-score")).to_have_count(1)
        assert not advanced.evaluate("node=>node.open")
        bar.get_by_role("button", name="More actions", exact=True).click()
        bar.get_by_role("menuitem", name="Use this score", exact=True).click()
        assert advanced.evaluate("node=>node.open"), "Use this score did not reveal Advanced"
        expect(page.get_by_role("dialog", name="ABC score", exact=True)).to_have_count(0)
        expect(page.locator("#music-mode")).to_have_value("plan")
        expect(page.locator("#music-mode-plan")).to_be_checked()
        expect(page.locator("#music-abc")).to_have_value(score)
        page.locator("#music-abc-edit").click()
        editor = page.get_by_role("dialog", name="ABC score", exact=True)
        expect(editor).to_be_visible()
        expect(page.locator("#music-abc")).to_have_value(score)
        expect(page.locator("#music-abc-notation svg").first).to_be_visible(timeout=30000)
        limit = page.locator("#music-studio").evaluate("s => s.capabilities.max_score_characters")
        page.locator("#music-abc").fill(score + "x" * limit)
        expect(page.locator("#music-abc-status")).to_contain_text("The score has")
        expect(page.locator("#music-abc-notation svg")).to_have_count(0)
        expect(page.locator("#music-generate")).to_be_disabled()
        page.locator("#music-abc").fill(score)
        expect(page.locator("#music-abc-notation svg").first).to_be_visible()
        page.keyboard.press("Escape")
        expect(editor).to_be_hidden()
        page.wait_for_function("() => document.activeElement?.id === 'music-abc-edit'", timeout=2000)
        expect(page.locator("#music-abc-preview")).to_have_text(score)
        expect(page.locator("#music-abc-edit")).to_have_text("Edit score")
        page.locator("#music-abc-edit").click()
        expect(editor).to_be_visible()
        page.locator("#music-abc-close").click()
        expect(editor).to_be_hidden()
        expect(page.locator("#music-instrumental")).to_have_count(0)
        # The copy leaves the workflow alone, so the run below picks its own.
        page.locator('label[for="music-mode-generate"]').click()
        expect(page.locator("#music-mode")).to_have_value("generate")
        page.locator("#music-lyrics").fill("")
        expect(page.locator("#music-lyrics")).to_be_visible()
        advanced.evaluate("node=>node.open=true")
        page.locator("#music-seed").fill("42")
        page.locator("#music-steps").select_option("8")
        page.locator("#music-cfg-scale").fill("1.4")
        page.locator("#music-count").select_option("2")
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-generate").click()
        expect(page.locator(".music-song")).to_have_count(3)
        assert submitted[-1]["items"] == [{"seed": 42}, {"seed": 43}]
        assert submitted[-1]["steps"] == 8 and submitted[-1]["cfg_scale"] == 1.4
        assert submitted[-1]["instrumental"] is True and submitted[-1]["abc"] == score
        expect(page.locator(".music-song audio")).to_have_count(2)

        # A recording turns Generate into a cover, in place.
        page.locator("#music-seed").fill("-1")
        page.locator("#music-cfg-scale").fill("9")
        page.locator('label[for="music-mode-generate"]').click()
        page.locator("#music-style").fill("Warm piano pop")
        with page.expect_file_chooser() as chosen:
            page.locator("#music-reference-choose").click()
        chosen.value.set_files({"name": "reference.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
        expect(page.locator("#music-mode")).to_have_value("cover")
        expect(page.locator("#music-go-sub")).to_contain_text("4294967295")
        expect(page.locator("#music-generate")).to_be_disabled()
        page.locator("#music-seed").fill("")
        expect(page.locator("#music-go-sub")).to_have_text("about 20 s")
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        expect(page.locator(".music-reference-preview.video-audios > audio-card > .video-audio")).to_be_visible()
        expect(page.locator("#music-reference-remove.video-audio-remove")).to_be_visible()
        expect(page.locator("#music-reference-choose")).to_be_hidden()
        expect(page.locator(".music-reference-scope")).to_be_visible()
        expect(page.locator(".music-composition-fields").first).to_be_hidden()
        expect(page.locator("#music-abc-edit")).to_be_hidden()
        assert not page.locator("#music-abc-dialog").evaluate("node=>node.open"), (
            "Reference mode opened the score editor"
        )
        expect(page.locator("#music-style")).to_be_visible()
        expect(page.locator("#music-transcription-task")).to_be_visible()
        expect(page.locator("#music-generate")).to_be_enabled()
        with page.expect_file_chooser() as replaced:
            page.locator("#music-reference-replace").click()
        replaced.value.set_files({"name": "reference.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()})
        expect(page.locator("#music-reference-name.video-audio-name")).to_have_text("reference.wav")
        expect(page.locator(".music-reference-preview .video-audio")).to_have_count(1)
        assert page.evaluate("""() => {
          const style=document.querySelector('#music-style');
          const reference=document.querySelector('.music-reference-fields');
          const lyrics=document.querySelector('#music-lyrics');
          return Boolean(style.compareDocumentPosition(reference)&Node.DOCUMENT_POSITION_FOLLOWING)
            && Boolean(reference.compareDocumentPosition(lyrics)&Node.DOCUMENT_POSITION_FOLLOWING);
        }"""), "Cover fields must follow Style, Reference audio, Lyrics in actual DOM order"

        # The two choices are the mode radios; the recording stays the source across them.
        page.locator("#media-voice-mode").click()
        expect(page.locator("#music-studio")).to_be_hidden()
        page.locator("#media-music-mode").click()
        expect(page.locator("#music-studio")).to_be_visible()
        page.reload()
        expect(page.locator("#music-mode")).to_have_value("cover")
        expect(page.locator("#music-mode-generate")).to_be_checked()
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        # The draft points at the one stored record instead of copying the bytes.
        draft = stored_draft(page)
        assert draft["reference"]["sourceId"] and "blob" not in draft["reference"], draft["reference"]
        assert len(stored_sources(page)) == 1
        page.locator("#music-mode-generate").focus()
        page.keyboard.press("ArrowRight")
        expect(page.locator("#music-mode-plan")).to_be_checked()
        expect(page.locator("#music-mode")).to_have_value("transcribe")
        expect(page.locator("#music-go-sub")).to_have_text("about 5 s")
        expect(page.locator("#music-style")).to_be_hidden()
        expect(page.locator("#music-lyrics")).to_be_hidden()
        page.keyboard.press("ArrowLeft")
        expect(page.locator("#music-mode-generate")).to_be_checked()
        expect(page.locator("#music-mode")).to_have_value("cover")
        page.keyboard.press("ArrowRight")
        expect(page.locator("#music-mode-transcribe, #music-mode-cover")).to_have_count(0)
        expect(page.locator("#music-controls audio, #music-controls video")).to_have_count(0)
        page.locator("#music-transcription-task").select_option("full")
        expect(page.locator("#music-generate")).to_be_enabled()
        page.locator("#music-generate").click()
        expect(page.locator(".music-song.is-score")).to_have_count(2)
        assert submitted[-1]["mode"] == "transcribe" and submitted[-1]["transcription_task"] == "full"
        assert base64.b64decode(submitted[-1]["reference_audio"]) == audio.getvalue()
        assert "items" not in submitted[-1]
        assert submitted[-1]["abc"] == ""
        assert submitted[-1]["seed"] is None
        assert submitted[-1]["steps"] == 32 and submitted[-1]["cfg_scale"] == 1
        # The run keeps the recording, by the user's decision of 2026-12-12. It goes here, so
        # the card has to bring it back: the score points at the recording that made it.
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        page.locator("#music-reference-remove").click()
        expect(page.locator("#music-reference-choose")).to_be_visible()
        # No recording, so the engine mode follows the visible choice, which is Compose.
        expect(page.locator("#music-mode")).to_have_value("plan")
        bar.get_by_role("button", name="More actions", exact=True).click()
        bar.get_by_role("menuitem", name="Use the original recording", exact=True).click()
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        # Compose is the visible choice, so the recording makes it a transcription.
        expect(page.locator("#music-mode")).to_have_value("transcribe")
        # A score has no recording, so it offers no artwork.
        expect(bar.get_by_role("button", name="Artwork", exact=True)).to_have_count(0)
        expect(page.get_by_role("dialog", name="ABC score", exact=True)).to_be_hidden()
        bar.locator(".prompt-line").click()
        details = page.get_by_role("dialog", name="Music details", exact=True)
        expect(details).to_be_visible()
        with page.expect_download() as downloaded:
            details.get_by_role("link", name="Download MIDI: Composition", exact=True).click()
        assert downloaded.value.path().read_bytes() == midi
        for label in [
            "Download MIDI: Vocal melody",
            "Download LAB: Chords",
            "Download LAB: Key",
            "Download LAB: Beat",
        ]:
            expect(details.get_by_role("link", name=label, exact=True)).to_be_visible()
        page.get_by_role("button", name="Close music details", exact=True).click()

        # A cover keeps Style and Lyrics and starts from the recording's composition. The
        # recording from the run before is still attached, so the form is ready to reuse it.
        page.locator('label[for="music-mode-generate"]').click()
        expect(page.locator("#music-mode")).to_have_value("cover")
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        page.locator("#music-style").fill("Warm piano pop")
        page.locator("#music-lyrics").fill("[Verse]\nA different morning song")
        advanced.evaluate("node=>node.open=true")
        page.locator("#music-steps").select_option("16")
        page.locator("#music-seed").fill("43")
        page.locator("#music-cfg-scale").fill("0.8")
        page.locator("#music-count").select_option("1")
        page.locator("#music-generate").click()
        expect(page.locator(".music-song")).to_have_count(5)
        assert submitted[-1]["mode"] == "cover" and submitted[-1]["reference_name"] == "reference.wav"
        assert submitted[-1]["abc"] == "" and submitted[-1]["steps"] == 16
        expect(bar.get_by_role("button", name="Artwork", exact=True)).to_be_visible()
        # The cover run keeps the recording and the words. The recording goes here by hand.
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        expect(page.locator("#music-style")).to_have_value("Warm piano pop")
        page.locator("#music-reference-remove").click()
        expect(page.locator("#music-reference-choose")).to_be_visible()
        expect(page.locator("#music-mode")).to_have_value("generate")
        expect(page.locator(".music-reference-scope")).to_be_hidden()
        expect(page.locator("#music-generate")).to_be_enabled()
        expect(page.locator("#music-controls audio, #music-controls video")).to_have_count(0)
        transfer = page.evaluate_handle(
            """encoded=>{
          const file=new File([Uint8Array.from(atob(encoded),byte=>byte.charCodeAt(0))],'dropped.wav',{type:'audio/wav'});
          const transfer=new DataTransfer();transfer.items.add(file);return transfer;
        }""",
            base64.b64encode(audio.getvalue()).decode(),
        )
        page.dispatch_event("#music-reference-drop", "drop", {"dataTransfer": transfer})
        transfer.dispose()
        expect(page.locator("#music-reference-name")).to_have_text("dropped.wav")
        expect(page.locator("#music-mode")).to_have_value("cover")
        expect(page.locator("#music-generate")).to_be_enabled()
        page.locator("#music-reference-remove").click()
        page.locator("#music-reference").set_input_files(
            {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"not audio"}
        )
        expect(page.locator("#music-reference-name")).to_have_text("")
        expect(page.get_by_text("Choose an audio file.", exact=True)).to_be_visible()

        # The recording that made a song comes back from one stored record, not from the
        # rendered song. Every song made from this file points at that one record.
        cover = page.evaluate(
            """() => {
          const song = document.querySelector('music-studio').songs.filter(item => item.sourceId).at(-1);
          return song ? {id: song.id, sourceId: song.sourceId} : null;
        }"""
        )
        assert cover, "The cover must point at the recording that made it"
        page.evaluate(
            "id => { const studio = document.querySelector('music-studio'); studio.selectedId = id; studio.renderSongs(); }",
            cover["id"],
        )
        card = page.locator(f'.music-output-bars [data-song-id="{cover["id"]}"]')
        card.locator("[data-music-more]").click()
        expect(card.get_by_role("menuitem", name="Use the original recording", exact=True)).to_be_visible()
        expect(card.get_by_role("menuitem", name="Use this song", exact=True)).to_be_visible()
        card.get_by_role("menuitem", name="Use the original recording", exact=True).click()
        expect(page.locator("#music-reference-name")).to_have_text("reference.wav")
        expect(page.locator("#music-mode")).to_have_value("cover")
        restored = page.evaluate(
            """async () => {
          const bytes = new Uint8Array(await document.querySelector('music-studio').reference.blob.arrayBuffer());
          let text = '';
          for (const byte of bytes) text += String.fromCharCode(byte);
          return btoa(text);
        }"""
        )
        assert restored == base64.b64encode(audio.getvalue()).decode()
        sources = stored_sources(page)
        assert len(sources) == 1, sources
        assert sources[0] == cover["sourceId"]
        # Clearing the songs leaves the record because the form still holds it; removing
        # the form reference releases the last user.
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#music-clear-all").click()
        expect(page.locator(".music-song")).to_have_count(0)
        assert stored_sources(page) == [cover["sourceId"]]
        page.locator("#music-reference-remove").click()
        page.wait_for_function(
            """() => new Promise(resolve => {
          const open = indexedDB.open('studio-music');
          open.onsuccess = () => {
            const db = open.result;
            const count = db.transaction('sources', 'readonly').objectStore('sources').count();
            count.onsuccess = () => { db.close(); resolve(count.result === 0); };
            count.onerror = () => { db.close(); resolve(false); };
          };
          open.onerror = () => resolve(false);
        })""",
            timeout=5000,
        )
        assert stored_sources(page) == []

        # A generated track can go back in the reference door; a score has no audio and
        # offers no such item. The stub writes no audio, so the cards are drawn by hand.
        page.evaluate("""() => {
          const studio = document.querySelector('music-studio');
          const now = Date.now();
          studio.songs.push({id: 'take-1', seed: 12, blob: new Blob([new Uint8Array(2048)], {type: 'audio/wav'}),
            stub: false, seconds: 8, model: 'yue_2', settings: {style: 'warm analog synth', mode: 'generate'},
            score: '', createdAt: now});
          studio.songs.push({id: 'score-1', seed: 13, blob: new Blob([]), stub: false, seconds: 0, model: 'yue_2',
            settings: {style: 'warm analog synth', mode: 'plan'},
            score: 'X:1\\nT:S\\nM:4/4\\nL:1/4\\nK:C\\nC D E F|', createdAt: now + 1});
          studio.renderSongs();
        }""")
        page.evaluate(
            "() => { const studio = document.querySelector('music-studio'); studio.selectedId = 'score-1'; studio.renderSongs(); }"
        )
        score = page.locator('.music-output-bars [data-song-id="score-1"]')
        score.locator("[data-music-more]").click()
        expect(score.get_by_role("menuitem", name="Use this song", exact=True)).to_have_count(0)
        expect(score.get_by_role("menuitem", name="Use the original recording", exact=True)).to_have_count(0)
        page.evaluate(
            "() => { const studio = document.querySelector('music-studio'); studio.selectedId = 'take-1'; studio.renderSongs(); }"
        )
        take = page.locator('.music-output-bars [data-song-id="take-1"]')
        take.locator("[data-music-more]").click()
        take.get_by_role("menuitem", name="Use this song", exact=True).click()
        expect(page.locator("#music-reference-name")).to_have_text("music-12.wav")
        expect(page.locator("#music-mode")).to_have_value("cover")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator("#music-studio").evaluate("node=>node.scrollWidth<=node.clientWidth")
        assert errors == [], errors
        verify_automatic_instrumental(browser, base)
        verify_cancel_restores_words(browser, base)
        verify_score_sheet(browser, base)
        verify_failure_restores_inputs(browser, base, audio)
        verify_reload_cancel_restores(browser, base, audio)
        verify_source_across_tabs(browser, base, audio)
        verify_source_survives_sweep(browser, base, audio)
        verify_reset(browser, base)
        browser.close()
    print(
        "PASS Music workflows: two outputs, score planning, render/edit, instrumental, advanced settings, "
        "variations, reference-driven cover and transcription, exports, drops, validation, cancel and failure restore."
    )


if __name__ == "__main__":
    main()
