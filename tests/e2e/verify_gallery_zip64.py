"""A large gallery exports as downloadable, importable archives; no GPU.

The count is the trigger that can be built quickly. The size and offset fields take the
same extra records, and a 4 GB file is not something this suite can make.

Run against `uv run studio --stub --port <port>`.
`uv run --with playwright python tests/e2e/verify_gallery_zip64.py <port> [--webkit]`
"""

import json
import os
import sys
import zipfile

from playwright.sync_api import expect, sync_playwright
from settings_controls import open_settings

COUNT = 65_536
BACKUP_COUNT = 10_001
BASE = f"http://127.0.0.1:{int(sys.argv[1])}"
ENGINE = "webkit" if "--webkit" in sys.argv else "chromium"

with sync_playwright() as playwright:
    browser = getattr(playwright, ENGINE).launch()
    context = browser.new_context(accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(BASE + "/")
    page.wait_for_function('typeof kept !== "undefined"')
    # A timer that revokes the Blob URL is a race with the archive size. Record every
    # revoke, download the archive, then prove the URL lived until the page unload.
    with page.expect_download(timeout=180000) as download:
        written = page.evaluate(
            """async count => {
              const {encodeBundle, saveBundle} = await import('/page/lib/gallery-bundle.js');
              const items = Array.from({length: count}, (_, index) => ({workspace: 'image', id: 'z' + index,
                at: index, record: {id: 'z' + index},
                media: [{role: 'png', blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}]}));
              const started = performance.now();
              const blob = await encodeBundle(items, Date.now());
              window.__zip64 = blob;
              window.__revoked = [];
              const revoke = URL.revokeObjectURL;
              URL.revokeObjectURL = url => { window.__revoked.push(url); return revoke.call(URL, url); };
              window.__downloadUrl = saveBundle(blob, 'zip64-test.zip');
              return {ms: Math.round(performance.now() - started), bytes: blob.size};
            }""",
            COUNT,
        )
    path = download.value.path()
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert len(names) == COUNT + 1, len(names)
        assert archive.testzip() is None
        sample = archive.read(names[-1])
    assert sample == bytes([(COUNT - 1) & 255]), sample
    print(
        f"PASS {ENGINE}: a {COUNT + 1} entry archive is a valid ZIP64 file "
        f"({written['ms']} ms, {os.path.getsize(path) / 1024 / 1024:.1f} MB).",
        flush=True,
    )
    assert page.evaluate("window.__revoked") == [], "the download URL was revoked while it was needed"
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    revoked = page.evaluate("window.__revoked")
    assert page.evaluate("window.__downloadUrl") in revoked, revoked
    print(f"PASS {ENGINE}: the download URL lives until pagehide.", flush=True)

    # Import is bounded to 10,000 entries, so a backup above that count must leave as
    # more than one complete archive. Each part is a standalone bundle Import accepts.
    downloads = []
    context.on("download", downloads.append)
    parts = page.evaluate(
        """async count => {
          const {encodeBackup, saveBundle} = await import('/page/lib/gallery-bundle.js');
          const items = Array.from({length: count}, (_, index) => ({workspace: 'image', id: 'b' + index,
            at: index, record: {id: 'b' + index},
            media: [{role: 'png', blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}]}));
          window.__parts = await encodeBackup(items, Date.now());
          for (const part of window.__parts) saveBundle(part.blob, part.name);
          return window.__parts.map(part => ({name: part.name, size: part.blob.size}));
        }""",
        BACKUP_COUNT,
    )
    page.wait_for_function("window.__parts.length === 2")
    deadline = 0
    while len(downloads) < 2 and deadline < 120:
        page.wait_for_timeout(250)
        deadline += 1
    assert len(downloads) == 2, len(downloads)
    assert parts[0]["name"].endswith("-part-01-of-02.zip"), parts[0]["name"]
    assert parts[1]["name"].endswith("-part-02-of-02.zip"), parts[1]["name"]
    counts = []
    for saved in downloads:
        with zipfile.ZipFile(saved.path()) as archive:
            manifest = json.loads(archive.read("gallery.json"))
            assert manifest["backup"]["parts"] == 2, manifest["backup"]
            assert len(archive.namelist()) <= 10_000, len(archive.namelist())
            assert archive.testzip() is None
            counts.append((manifest["backup"]["part"], len(manifest["items"])))
    assert sorted(counts) == [(1, 9_999), (2, 2)], counts
    print(
        f"PASS {ENGINE}: {BACKUP_COUNT} items leave as 2 importable archives, "
        "the first at exactly the 10,000-entry limit.",
        flush=True,
    )
    # Every part decodes through the same reader Import uses, and names its place.
    decoded = page.evaluate(
        """async () => {
          const {decodeBundle} = await import('/page/lib/gallery-bundle.js');
          return Promise.all(window.__parts.map(async part => {
            const items = await decodeBundle(part.blob);
            return {count: items.length, backup: items.backup};
          }));
        }"""
    )
    assert [part["count"] for part in decoded] == [9_999, 2], decoded
    assert [part["backup"] for part in decoded] == [{"part": 1, "parts": 2}, {"part": 2, "parts": 2}], decoded
    print(f"PASS {ENGINE}: Import reads every part and names its place.", flush=True)

    # The Media menu runs that same split. The page's own Export collects the gallery,
    # saves both archives, and tells the user that every one is needed.
    ui_downloads = []
    context.on("download", ui_downloads.append)
    page.evaluate(
        """() => {
          window.collectStudioBundle = async () => Array.from({length: 10001}, (_, index) => ({
            workspace: 'image', id: 'u' + index, at: index, record: {id: 'u' + index},
            media: [{role: 'png', blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}]}));
        }"""
    )
    page.evaluate("document.getElementById('toasts').clear()")
    open_settings(page, "library")
    page.get_by_role("button", name="Export", exact=True).click()
    page.keyboard.press("Escape")
    deadline = 0
    while len(ui_downloads) < 2 and deadline < 120:
        page.wait_for_timeout(250)
        deadline += 1
    assert len(ui_downloads) == 2, len(ui_downloads)
    names = sorted(download.suggested_filename for download in ui_downloads)
    assert names[0].endswith("-part-01-of-02.zip") and names[1].endswith("-part-02-of-02.zip"), names
    expect(page.locator("#toasts")).to_contain_text("Exported 10001 items in 2 archives")
    print(f"PASS {ENGINE}: the Export menu writes both archives and says so.", flush=True)

    # Export below the limit stays one file with the old name, and an empty
    # gallery still leaves one archive instead of nothing.
    single = page.evaluate(
        """async () => {
          const {encodeBackup} = await import('/page/lib/gallery-bundle.js');
          const items = Array.from({length: 4}, (_, index) => ({workspace: 'image', id: 's' + index,
            at: index, record: {id: 's' + index},
            media: [{role: 'png', blob: new Blob([new Uint8Array([index])], {type: 'image/png'})}]}));
          const parts = await encodeBackup(items, Date.now());
          const empty = await encodeBackup([], Date.now());
          return {parts: parts.map(part => part.name), empty: empty.map(part => part.name)};
        }"""
    )
    assert len(single["parts"]) == 1 and single["parts"][0].startswith("studio-gallery-"), single
    assert "-part-" not in single["parts"][0], single
    assert len(single["empty"]) == 1 and "-part-" not in single["empty"][0], single
    print(f"PASS {ENGINE}: a small or empty gallery stays one archive.", flush=True)

    # Export has no new size limit, but import is capped at 10,000 entries by
    # docs/how-to/work-with-media.md. A hand-built ZIP64-scale archive is still
    # refused on read with the documented remedy.
    refused = page.evaluate(
        """async () => {
          const {decodeBundle} = await import('/page/lib/gallery-bundle.js');
          try { await decodeBundle(window.__zip64); return ''; }
          catch (error) { return error.message; }
        }"""
    )
    assert "import limit" in refused, refused
    print(f"PASS {ENGINE}: an oversized single archive is refused on import.", flush=True)

    # The phone app injects StudioBridge and receives the bytes instead of a browser
    # download. The probe runs for the bridge and for nothing else.
    bridged = context.new_page()
    bridged.on("pageerror", lambda error: errors.append(str(error)))
    bridged.goto(BASE + "/")
    bridged.wait_for_function('typeof kept !== "undefined"')
    bridged.evaluate(
        """() => {
          window.__bridge = []; window.__browserDownloads = 0;
          window.StudioBridge = {postMessage: message => window.__bridge.push(message)};
        }"""
    )
    bridged.on("download", lambda _: bridged.evaluate("window.__browserDownloads = 1"))
    bridged.evaluate(
        """async () => {
          const {encodeFiles, saveBundle} = await import('/page/lib/gallery-bundle.js');
          const blob = await encodeFiles([{name: 'bridge.txt', blob: new Blob(['hello bridge'])}]);
          saveBundle(blob, 'bridge.zip');
        }"""
    )
    bridged.wait_for_function("window.__bridge.some(message => JSON.parse(message).kind === 'end')", timeout=30000)
    transfer = bridged.evaluate(
        """() => {
          const messages = window.__bridge.map(message => JSON.parse(message));
          const chunks = messages.filter(message => message.kind === 'chunk');
          return {kinds: messages.map(message => message.kind),
            name: messages[0]?.name, declared: messages[0]?.bytes,
            received: chunks.reduce((sum, chunk) => sum + atob(chunk.data).length, 0),
            browserDownloads: window.__browserDownloads};
        }"""
    )
    assert transfer["kinds"][0] == "begin" and transfer["kinds"][-1] == "end", transfer
    assert transfer["received"] == transfer["declared"], transfer
    assert transfer["browserDownloads"] == 0, transfer
    print(f"PASS {ENGINE}: the app bridge receives the bytes and no browser download starts.", flush=True)
    assert errors == [], errors
    bridged.close()
    context.close()
    browser.close()
