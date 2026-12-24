"""A large gallery exports as downloadable, importable archives; no GPU.

The count is the trigger that can be built quickly. The size and offset fields take the
same extra records; the size boundary is proved with a Blob whose declared size is the
marker, because a real 4 GB file is not something this suite can make.

Run against `uv run studio --stub --port <port>`.
`uv run --with playwright python tests/e2e/verify_gallery_zip64.py <port> [--webkit|--firefox]`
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
ENGINE = next((name for name in ("webkit", "firefox", "chromium") if f"--{name}" in sys.argv), "chromium")

with sync_playwright() as playwright:
    browser = getattr(playwright, ENGINE).launch()
    context = browser.new_context(accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(BASE + "/old")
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
              // A 60-second timer would pass a short test. Record every timer this
              // call schedules, so the assertion is about the code path and not a wait.
              window.__scheduled = [];
              const timer = window.setTimeout;
              window.setTimeout = function (work, delay, ...args) {
                window.__scheduled.push(delay);
                return timer.call(this, work, delay, ...args);
              };
              window.__downloadUrl = saveBundle(blob, 'zip64-test.zip');
              window.setTimeout = timer;
              return {ms: Math.round(performance.now() - started), bytes: blob.size,
                scheduled: window.__scheduled};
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
    assert written["scheduled"] == [], f"saveBundle scheduled a timer: {written['scheduled']}"
    page.wait_for_timeout(1500)
    assert page.evaluate("window.__revoked") == [], "the download URL was revoked before pagehide"
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    revoked = page.evaluate("window.__revoked")
    assert page.evaluate("window.__downloadUrl") in revoked, revoked
    print(f"PASS {ENGINE}: the download URL lives until pagehide, with no timer.", flush=True)

    # A slow download is a real read from the same URL. 128 MiB takes long enough
    # to still be running while the page keeps working, and it must arrive whole.
    with page.expect_download(timeout=180000) as slow:
        slow_info = page.evaluate(
            """async () => {
              const {saveBundle} = await import('/page/lib/gallery-bundle.js');
              const blob = new Blob([new Uint8Array(128 * 1024 * 1024)], {type: 'application/zip'});
              return {url: saveBundle(blob, 'slow.zip'), bytes: blob.size};
            }"""
        )
    slow_path = slow.value.path()
    assert os.path.getsize(slow_path) == slow_info["bytes"], (os.path.getsize(slow_path), slow_info)
    print(f"PASS {ENGINE}: a slow {slow_info['bytes'] // 1024 // 1024} MiB download arrives whole.", flush=True)

    # A canceled download is the user's own choice. The page keeps working, and
    # the next export starts a fresh download instead of reusing a dead URL.
    with page.expect_download(timeout=180000) as canceled:
        page.evaluate(
            """async () => {
              const {saveBundle} = await import('/page/lib/gallery-bundle.js');
              saveBundle(new Blob([new Uint8Array(128 * 1024 * 1024)]), 'cancel.zip');
            }"""
        )
    canceled.value.cancel()
    with page.expect_download(timeout=180000) as retried:
        retry = page.evaluate(
            """async () => {
              const {saveBundle} = await import('/page/lib/gallery-bundle.js');
              const blob = new Blob([new Uint8Array(1024)], {type: 'application/zip'});
              saveBundle(blob, 'retry.zip');
              return blob.size;
            }"""
        )
    assert os.path.getsize(retried.value.path()) == retry, retry
    assert errors == [], errors
    print(f"PASS {ENGINE}: a canceled download leaves the page ready to retry.", flush=True)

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
    assert [(part["backup"]["part"], part["backup"]["parts"]) for part in decoded] == [(1, 2), (2, 2)], decoded
    assert all(isinstance(part["backup"]["exportedAt"], int) for part in decoded), decoded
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
    expect(page.locator("#toasts")).to_contain_text("Started 2 downloads for 10001 items")
    print(f"PASS {ENGINE}: the Export menu writes both archives and says so.", flush=True)

    # The browser gives the page no event when a download is saved or blocked. A
    # click that produces no download is that block: the toast must name the
    # download and the remedy, not report that the export finished.
    page.evaluate("""() => {
      window.__nativeClick = HTMLAnchorElement.prototype.click;
      HTMLAnchorElement.prototype.click = function () {};
    }""")
    page.evaluate("document.getElementById('toasts').clear()")
    open_settings(page, "library")
    page.get_by_role("button", name="Export", exact=True).click()
    page.keyboard.press("Escape")
    expect(page.locator("#toasts")).to_contain_text("Started 2 downloads")
    expect(page.locator("#toasts")).not_to_contain_text("Exported")
    page.evaluate("() => { HTMLAnchorElement.prototype.click = window.__nativeClick; }")
    print(f"PASS {ENGINE}: a blocked download is not reported as a finished export.", flush=True)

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

    # The manifest estimate used 256 bytes per media reference. A 15.99 MiB
    # manifest with 9,999 one-byte files fits Import's 16 MiB cap, but the old
    # estimate read 17.7 MiB and refused an item that can be restored.
    exact = page.evaluate(
        """async () => {
          const {encodeBackup} = await import('/page/lib/gallery-bundle.js');
          const record = {id: 'big', filler: 'x'.repeat(14 * 1024 * 1024 + 500000)};
          const media = Array.from({length: 9999}, (_, index) => ({role: 'png',
            blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}));
          const parts = await encodeBackup([{workspace: 'image', id: 'big', at: 0,
            record, media}], Date.now());
          return {parts: parts.length, size: parts[0].blob.size};
        }"""
    )
    assert exact["parts"] == 1, exact
    print(f"PASS {ENGINE}: a valid 15.99 MiB manifest is not refused by an estimate.", flush=True)

    # The two import-limit refusals export can raise. The second also proves the
    # final manifest check counts UTF-8 bytes: the CJK record is 5.6M UTF-16 code
    # units but 16.8M UTF-8 bytes, so a `string.length` check would let it through.
    refusals = page.evaluate(
        """async () => {
          const {encodeBackup, encodeBundle} = await import('/page/lib/gallery-bundle.js');
          const {t} = await import('/page/lib/i18n.js');
          const result = {expectedMedia: t('gallery.error.mediaTooLarge'),
            expectedItem: t('gallery.error.backupItemTooLarge')};
          const attempt = async (name, work) => {
            try { await work(); result[name] = 'no error'; }
            catch (error) { result[name] = error.message; }
          };
          const oversized = new Blob([new Uint8Array(1)], {type: 'image/png'});
          Object.defineProperty(oversized, 'size', {value: 2 * 1024 ** 3 + 1});
          await attempt('media', () => encodeBackup([{workspace: 'image', id: 'over', at: 0,
            record: {id: 'over'}, media: [{role: 'png', blob: oversized}]}], Date.now()));
          const many = Array.from({length: 10000}, (_, index) => ({role: 'png',
            blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}));
          await attempt('entries', () => encodeBackup([{workspace: 'image', id: 'many', at: 0,
            record: {id: 'many'}, media: many}], Date.now()));
          const wide = '漢'.repeat(5_600_000);
          await attempt('utf8', () => encodeBundle([{workspace: 'image', id: 'wide', at: 0,
            record: {id: 'wide', prompt: wide}, media: []}], Date.now()));
          return result;
        }"""
    )
    assert refusals["media"] == refusals["expectedMedia"], refusals
    assert refusals["entries"] == refusals["expectedItem"], refusals
    assert refusals["utf8"] == refusals["expectedItem"], refusals
    print(f"PASS {ENGINE}: both oversized backups are refused, and the manifest cap counts UTF-8.", flush=True)

    # A real count of 65,535 in the classic end record is read as the ZIP64 marker.
    # The writer must take the ZIP64 end record at the boundary, not above it.
    boundary = page.evaluate(
        """async () => {
          const {encodeBundle} = await import('/page/lib/gallery-bundle.js');
          const items = Array.from({length: 65535}, (_, index) => ({workspace: 'image',
            id: 'c' + index, at: index, record: {id: 'c' + index},
            media: [{role: 'png', blob: new Blob([new Uint8Array([index & 255])], {type: 'image/png'})}]}));
          const blob = await encodeBundle(items, Date.now());
          const tail = new DataView(await blob.slice(blob.size - 42, blob.size - 22).arrayBuffer());
          return {locator: tail.getUint32(0, true), bytes: blob.size};
        }"""
    )
    assert boundary["locator"] == 0x07064B50, boundary
    print(f"PASS {ENGINE}: 65,535 entries write the ZIP64 locator at the boundary.", flush=True)

    # At 0xFFFFFFFF the 32-bit size field is the ZIP64 marker, not a value. The
    # writer must add the extra at the boundary, or every reader looks for a
    # locator the entry never writes. The declared size is synthetic: no 4 GB
    # file is built, and only the local header is read.
    sizeb = page.evaluate(
        """async () => {
          const {encodeFiles} = await import('/page/lib/gallery-bundle.js');
          const fake = new Blob([new Uint8Array(1)], {type: 'application/octet-stream'});
          Object.defineProperty(fake, 'size', {value: 0xffffffff});
          const blob = await encodeFiles([{name: 'a.bin', blob: fake}], 0);
          const head = new DataView(await blob.slice(0, 30).arrayBuffer());
          return {version: head.getUint16(4, true), extra: head.getUint16(28, true),
            size: head.getUint32(18, true)};
        }"""
    )
    assert sizeb == {"version": 45, "extra": 20, "size": 0xFFFFFFFF}, sizeb
    print(f"PASS {ENGINE}: a 0xFFFFFFFF size writes the ZIP64 extra at the boundary.", flush=True)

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
    bridged.goto(BASE + "/old")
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
          window.__revoked = [];
          const revoke = URL.revokeObjectURL;
          URL.revokeObjectURL = url => { window.__revoked.push(url); return revoke.call(URL, url); };
          window.__bridgeUrl = saveBundle(blob, 'bridge.zip');
        }"""
    )
    bridged.wait_for_function("window.__bridge.some(message => JSON.parse(message).kind === 'end')", timeout=30000)
    bridged.wait_for_function("window.__revoked.includes(window.__bridgeUrl)", timeout=10000)
    transfer = bridged.evaluate(
        """() => {
          const messages = window.__bridge.map(message => JSON.parse(message));
          const chunks = messages.filter(message => message.kind === 'chunk');
          return {kinds: messages.map(message => message.kind),
            name: messages[0]?.name, declared: messages[0]?.bytes,
            received: chunks.reduce((sum, chunk) => sum + atob(chunk.data).length, 0),
            browserDownloads: window.__browserDownloads, revoked: window.__revoked,
            url: window.__bridgeUrl};
        }"""
    )
    assert transfer["kinds"][0] == "begin" and transfer["kinds"][-1] == "end", transfer
    assert transfer["received"] == transfer["declared"], transfer
    assert transfer["browserDownloads"] == 0, transfer
    assert transfer["url"] in transfer["revoked"], transfer
    print(
        f"PASS {ENGINE}: the app bridge receives the bytes, no browser download starts, and its URL is released.",
        flush=True,
    )

    # No archive is evicted when another export starts. The page cannot tell a
    # blocked download that has not read its URL yet from a saved one, so every
    # URL lives until pagehide; the browser frees them on navigation.
    bounded = context.new_page()
    bounded.on("pageerror", lambda error: errors.append(str(error)))
    bounded.goto(BASE + "/old")
    bounded.wait_for_function('typeof kept !== "undefined"')
    retention = bounded.evaluate(
        """async () => {
          const {saveBundle} = await import('/page/lib/gallery-bundle.js');
          const revoked = [];
          const revoke = URL.revokeObjectURL;
          URL.revokeObjectURL = url => { revoked.push(url); return revoke.call(URL, url); };
          window.__revoked = revoked;
          const urls = [];
          for (let index = 0; index < 8; index++) {
            urls.push(saveBundle(new Blob(['group-' + index]), 'group-' + index + '.zip'));
          }
          return {urls, revoked};
        }"""
    )
    assert retention["revoked"] == [], retention
    bounded.evaluate("window.dispatchEvent(new Event('pagehide'))")
    after = bounded.evaluate("window.__revoked")
    assert sorted(after) == sorted(retention["urls"]), (after, retention)
    print(f"PASS {ENGINE}: eight exports keep every URL until pagehide.", flush=True)
    assert errors == [], errors
    bounded.close()
    bridged.close()
    context.close()
    browser.close()
