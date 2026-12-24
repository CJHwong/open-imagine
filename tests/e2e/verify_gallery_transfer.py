"""The whole gallery leaves as one gzipped file and returns in a fresh browser.

Run against a fresh `uv run studio --stub --port <port>`. No model is loaded.
Playwright's WebKit cannot store a Blob in IndexedDB here, so this browser-level
round trip uses Chromium; the archive and download lifecycle runs on both in
`verify_gallery_zip64.py`.

uv run --with playwright python tests/e2e/verify_gallery_transfer.py <port>
"""

import base64
import gzip
import hashlib
import io
import json
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

from help_controls import visible_description
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from settings_controls import open_settings

PORT = int(sys.argv[1])
URL = f"http://127.0.0.1:{PORT}"


def png_bytes(color=(200, 80, 40), size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def wav_bytes(stereo, frames=None):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as track:
        track.setnchannels(2 if stereo else 1)
        track.setsampwidth(2)
        track.setframerate(48000)
        frames = frames or (48000 if stereo else 24000)
        track.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


def seed(page, blobs):
    page.evaluate(
        """async ({png, before, thumb, cover, wav, music, clip, source}) => {
          const blob = (data, type) => new Blob(
            [Uint8Array.from(atob(data), value => value.charCodeAt(0))], {type});
          const open = (name, version, stores) => new Promise((resolve, reject) => {
            const request = indexedDB.open(name, version);
            request.onupgradeneeded = () => {
              for (const [store, options] of stores) {
                if (!request.result.objectStoreNames.contains(store)) {
                  request.result.createObjectStore(store, options);
                }
              }
            };
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
          });
          const put = (db, store, value, key) => new Promise((resolve, reject) => {
            const tx = db.transaction(store, 'readwrite');
            key === undefined ? tx.objectStore(store).put(value) : tx.objectStore(store).put(value, key);
            tx.oncomplete = resolve; tx.onerror = () => reject(tx.error);
          });
          const now = Date.now();
          const images = await open('studio', 1, [['images', {keyPath: 'id'}]]);
          await put(images, 'images', {id: 101, number: 1, mode: 'edit', prompt: 'Seeded image',
            typed: 'Seeded image typed', seed: 4294989641, width: 8, height: 8, steps: 1, at: now,
            backend: 'Stub', backendId: 'stub', precision: 'fp16',
            look: {sent: 'Seeded image, cinematic', adds: 'cinematic'},
            negative: 'blur', starred: true, sources: [{role: 'reference', label: '<Picture 1>', id: 'ref-1'}],
            nativeMetadata: {sampler: 'euler', seed: 4294989641},
            png: blob(png, 'image/png'), before: blob(before, 'image/png')});
          images.close();
          const videos = await open('studio-video-gallery', 1, [['clips', {keyPath: 'id'}]]);
          await put(videos, 'clips', {id: 'v-1', name: 'Seeded clip', duration: 1, starred: true,
            metadata: {prompt: 'Seeded clip', width: 8, height: 8, modelName: 'Stub', mode: 'edit',
              seed: 987654321, sources: [{role: 'reference', id: 'ref-v'}]},
            createdAt: now, mp4: blob(clip, 'video/mp4'), thumbnail: blob(thumb, 'image/png')});
          videos.close();
          const voice = await open('studio-voice', 2, [['state', {}], ['media', {}]]);
          await put(voice, 'state', {segments: [{id: 'seg-1', text: 'Seeded take', inScript: false,
            selected: 'take-1', takes: [{id: 'take-1', text: 'Seeded take', createdAt: now, duration: 0.5,
              model: 'Stub', mode: 'clone', seed: 1122334455, peaks: [0.1, 0.2],
              settings: {backend: 'drama_3', mode: 'clone', voice: 'Warm and clear'}, stored: true}]}],
            selectedId: 'take-1', removed: [], cutoff: 0}, 'project');
          await put(voice, 'media', blob(wav, 'audio/wav'), 'take-1');
          voice.close();
          const musicDb = await open('studio-music', 2, [['songs', {keyPath: 'id'}], ['state', {}],
            ['sources', {keyPath: 'id'}], ['links', {keyPath: 'id'}]]);
          await put(musicDb, 'songs', {id: 'song-1', blob: blob(music, 'audio/wav'), title: 'Seeded song',
            seconds: 0.5, seed: 556677889, createdAt: now, score: 'C4 D4',
            settings: {style: 'piano', genre: 'classical', reference_name: 'hum'}, model: 'YuE2',
            metadata: {seed: 556677889, reference_name: 'hum'}, sourceId: 'src-1',
            coverBlob: blob(cover, 'image/png')});
          await put(musicDb, 'sources', {id: 'src-1', blob: blob(source, 'audio/wav'), name: 'hum'});
          musicDb.close();
        }""",
        blobs,
    )


def open_menu(page):
    open_settings(page, "library")


def import_file(page, path, text):
    page.evaluate("document.getElementById('toasts').clear()")
    open_menu(page)
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Import", exact=True).click()
        page.keyboard.press("Escape")
    chooser.value.set_files(path)
    expect(page.locator("#toasts")).to_contain_text(text)


def remove_selected(page, workspace, empty):
    page.locator(f"#media-{workspace}-mode").click()
    gallery = page.locator(f'gallery-browser[workspace="{workspace}"]')
    # The page keeps each workspace's open panel across a reload, so the toggle is
    # pressed only when it is closed and the mode is cleared only when it is on.
    if not gallery.evaluate("el => el.expanded"):
        gallery.locator(".gallery-browse-toggle").click()
    if gallery.evaluate("el => el.selecting"):
        gallery.get_by_role("button", name="Deselect", exact=True).click()
    gallery.get_by_role("button", name="Select", exact=True).click()
    gallery.locator(".gallery-check input").first.check()
    page.once("dialog", lambda dialog: dialog.accept())
    gallery.get_by_role("button", name="Remove 1", exact=True).click()
    page.wait_for_function(empty)
    page.keyboard.press("Escape")


def broken_bundle(path, png, cases):
    """A version 3 archive whose manifest items break one rule each."""
    items = []
    with zipfile.ZipFile(path, "w") as archive:
        for index, case in enumerate(cases):
            item = dict(case["item"])
            if case["role"] is None:
                item["media"] = []
            else:
                name = f"media/{index}.png"
                archive.writestr(name, png)
                item["media"] = [{"role": case["role"], "mime": case["mime"], "file": name, "size": len(png)}]
            items.append(item)
        archive.writestr(
            "gallery.json", json.dumps({"format": "studio-gallery", "version": 3, "exportedAt": 0, "items": items})
        )


def one_image(path, item_id, png, *, exported_at=7, part=None, parts=None, name=None):
    """A small version 3 archive with one image, optionally one part of a split."""
    name = name or f"media/{item_id}.png"
    manifest = {
        "format": "studio-gallery",
        "version": 3,
        "exportedAt": exported_at,
        "items": [
            {
                "workspace": "image",
                "id": item_id,
                "at": 0,
                "record": {"id": item_id, "number": item_id, "at": 0},
                "media": [{"role": "png", "mime": "image/png", "file": name, "size": len(png)}],
            }
        ],
    }
    if part is not None:
        manifest["backup"] = {"part": part, "parts": parts}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(name, png)
        archive.writestr("gallery.json", json.dumps(manifest))


def synthetic_zip(path, stored_sizes):
    """A ZIP whose central directory declares the sizes, with no media bytes."""
    import struct

    directory = bytearray()
    for index, stored in enumerate(stored_sizes):
        name = f"a{index}.png".encode()
        directory += (
            struct.pack(
                "<IHHHHHHIIIHHHHHII",
                0x02014B50,
                20,
                20,
                0,
                0,
                0,
                0,
                0,
                1,
                stored,
                len(name),
                0,
                0,
                0,
                0,
                0,
                0,
            )
            + name
        )
    local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0, 0, 1, 0, 0, 0)
    end = struct.pack(
        "<IHHHHIIH",
        0x06054B50,
        0,
        0,
        len(stored_sizes),
        len(stored_sizes),
        len(directory),
        len(local),
        0,
    )
    path.write_bytes(local + directory + end)


def read_stored(page):
    """Every restored record, with a digest of each media Blob, from the stores."""
    return page.evaluate(
        """async () => {
          const open = name => new Promise((resolve, reject) => {
            const request = indexedDB.open(name);
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
          });
          const get = (db, store, key) => new Promise((resolve, reject) => {
            const request = db.transaction(store, 'readonly').objectStore(store).get(key);
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
          });
          const digest = async blob => {
            if (!blob) return null;
            const hash = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
            return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
          };
          const images = await open('studio');
          const image = await get(images, 'images', 101);
          images.close();
          const videos = await open('studio-video-gallery');
          const video = await get(videos, 'clips', 'v-1');
          videos.close();
          const voice = await open('studio-voice');
          const project = await get(voice, 'state', 'project');
          const voiceAudio = await get(voice, 'media', 'take-1');
          voice.close();
          const music = await open('studio-music');
          const song = await get(music, 'songs', 'song-1');
          const source = await get(music, 'sources', 'src-1');
          music.close();
          const take = project.segments[0].takes[0];
          return {
            image: {seed: image.seed, typed: image.typed, look: image.look, negative: image.negative,
              precision: image.precision, starred: image.starred, sources: image.sources,
              nativeMetadata: image.nativeMetadata, mode: image.mode,
              png: await digest(image.png), before: await digest(image.before)},
            video: {name: video.name, starred: video.starred, metadata: video.metadata,
              mp4: await digest(video.mp4), thumbnail: await digest(video.thumbnail)},
            voice: {text: take.text, seed: take.seed, mode: take.mode, settings: take.settings,
              peaks: take.peaks, audio: await digest(voiceAudio)},
            music: {title: song.title, seed: song.seed, score: song.score, settings: song.settings,
              metadata: song.metadata, sourceId: song.sourceId, audio: await digest(song.blob),
              cover: await digest(song.coverBlob), sourceName: source?.name,
              source: await digest(source?.blob)},
          };
        }"""
    )


def main():
    png = png_bytes()
    before = png_bytes((10, 20, 30), (6, 6))
    thumb = png_bytes((30, 60, 90), (5, 5))
    cover = png_bytes((90, 60, 30), (7, 7))
    voice_wav = wav_bytes(False)
    music_wav = wav_bytes(True)
    source_wav = wav_bytes(True, 16000)
    blobs = {
        "png": base64.b64encode(png).decode(),
        "before": base64.b64encode(before).decode(),
        "thumb": base64.b64encode(thumb).decode(),
        "cover": base64.b64encode(cover).decode(),
        "wav": base64.b64encode(voice_wav).decode(),
        "music": base64.b64encode(music_wav).decode(),
        "source": base64.b64encode(source_wav).decode(),
        "clip": base64.b64encode(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64).decode(),
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(URL + "/old")
        page.wait_for_function("Boolean(document.querySelector('music-studio')?.capabilities)")
        seed(page, blobs)
        page.reload()
        page.wait_for_function(
            "gallery.length === 1 && videoStudio.clips.length === 1 "
            "&& document.querySelector('voice-studio').takesCount === 1 "
            "&& document.querySelector('music-studio').songs.length === 1"
        )
        # The menu names the difference: a download gives files, Export gives the
        # restorable archive. The control's visible description states which one it writes.
        assert "Download all media as one ZIP file." in visible_description(page.locator("#download-gallery"))
        page.locator("#image-gallery-browser .gallery-browse-toggle").click()
        page.get_by_role("button", name="Select", exact=True).click()
        page.locator(".gallery-check input").first.check()
        assert "Download selected media as one ZIP file." in visible_description(
            page.get_by_role("button", name="Download 1", exact=True)
        )
        page.get_by_role("button", name="Done", exact=True).click()
        page.locator("#image-gallery-browser .gallery-browse-toggle").click()
        open_menu(page)
        assert visible_description(page.get_by_role("button", name="Export", exact=True)) == (
            "Export the whole gallery as ZIP archives with records and media. Import them in another browser to restore it."
        )
        with page.expect_download(timeout=60000) as download:
            page.get_by_role("button", name="Export", exact=True).click()
            page.keyboard.press("Escape")
        saved = download.value
        assert saved.suggested_filename.startswith("studio-gallery-"), saved.suggested_filename
        assert saved.suggested_filename.endswith(".zip"), saved.suggested_filename
        # Version 3 is a ZIP: gallery.json holds the records, media/ holds the raw
        # files. Nothing is base64, and each file opens on its own.
        with zipfile.ZipFile(saved.path()) as archive:
            manifest = json.loads(archive.read("gallery.json"))
            assert manifest["format"] == "studio-gallery" and manifest["version"] == 3, manifest
            bundle_items = manifest["items"]
            workspaces = sorted(item["workspace"] for item in bundle_items)
            assert workspaces == ["image", "music", "video", "voice"], workspaces
            roles = {item["workspace"]: sorted(entry["role"] for entry in item["media"]) for item in bundle_items}
            assert roles == {
                "image": ["before", "png"],
                "video": ["mp4", "thumbnail"],
                "music": ["audio", "cover", "source"],
                "voice": ["audio"],
            }, roles
            for item in bundle_items:
                for entry in item["media"]:
                    assert entry["file"].startswith("media/"), entry
                    body = archive.read(entry["file"])
                    assert body and len(body) == entry["size"], (entry, len(body))
            assert archive.testzip() is None
        print("PASS gallery export: one ZIP with a manifest and four workspaces of raw media.", flush=True)

        fresh = browser.new_context(viewport={"width": 1440, "height": 1000})
        target = fresh.new_page()
        target.on("pageerror", lambda error: errors.append(str(error)))
        target.goto(URL + "/old")
        target.wait_for_function("Boolean(document.querySelector('music-studio')?.capabilities)")
        # An import usually starts with no images, so the settings menu carries it
        # as well as the gallery browser does.
        open_menu(target)
        with target.expect_file_chooser() as chooser:
            target.get_by_role("button", name="Import", exact=True).click()
            target.keyboard.press("Escape")
        chooser.value.set_files(saved.path())
        expect(target.locator("#toasts")).to_contain_text("Imported 4 items")
        target.wait_for_function(
            "gallery.length === 1 && videoStudio.clips.length === 1 "
            "&& document.querySelector('voice-studio').takesCount === 1 "
            "&& document.querySelector('music-studio').songs.length === 1"
        )
        print("PASS gallery import: every workspace returns in a fresh browser.", flush=True)

        target.reload()
        target.wait_for_function(
            "gallery.length === 1 && videoStudio.clips.length === 1 "
            "&& document.querySelector('voice-studio').takesCount === 1 "
            "&& document.querySelector('music-studio').songs.length === 1"
        )
        print("PASS gallery import survives a reload from the stores.", flush=True)

        # A restore is only complete when the records and every byte come back. Seeds
        # keep full precision, references and native metadata stay text, the before
        # image, thumbnail, cover and source recording each return to their own field.
        restored = read_stored(target)
        assert restored["image"] == {
            "seed": 4294989641,
            "typed": "Seeded image typed",
            "look": {"sent": "Seeded image, cinematic", "adds": "cinematic"},
            "negative": "blur",
            "precision": "fp16",
            "starred": True,
            "mode": "edit",
            "sources": [{"role": "reference", "label": "<Picture 1>", "id": "ref-1"}],
            "nativeMetadata": {"sampler": "euler", "seed": 4294989641},
            "png": hashlib.sha256(png).hexdigest(),
            "before": hashlib.sha256(before).hexdigest(),
        }, restored["image"]
        assert restored["video"]["name"] == "Seeded clip" and restored["video"]["starred"] is True
        assert restored["video"]["metadata"]["seed"] == 987654321
        assert restored["video"]["metadata"]["sources"] == [{"role": "reference", "id": "ref-v"}]
        assert restored["video"]["mp4"] == hashlib.sha256(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64).hexdigest()
        assert restored["video"]["thumbnail"] == hashlib.sha256(thumb).hexdigest()
        assert restored["voice"] == {
            "text": "Seeded take",
            "seed": 1122334455,
            "mode": "clone",
            "peaks": [0.1, 0.2],
            "settings": {"backend": "drama_3", "mode": "clone", "voice": "Warm and clear"},
            "audio": hashlib.sha256(voice_wav).hexdigest(),
        }, restored["voice"]
        assert restored["music"]["title"] == "Seeded song" and restored["music"]["seed"] == 556677889
        assert restored["music"]["score"] == "C4 D4"
        assert restored["music"]["settings"] == {"style": "piano", "genre": "classical", "reference_name": "hum"}
        assert restored["music"]["metadata"] == {"seed": 556677889, "reference_name": "hum"}
        assert restored["music"]["sourceId"] == "src-1" and restored["music"]["sourceName"] == "hum", restored["music"]
        assert restored["music"]["audio"] == hashlib.sha256(music_wav).hexdigest()
        assert restored["music"]["cover"] == hashlib.sha256(cover).hexdigest()
        assert restored["music"]["source"] == hashlib.sha256(source_wav).hexdigest()
        print("PASS a restore keeps records, seeds, references and every media byte.", flush=True)

        # An explicit Import is the user's own choice. The tombstones that hide a deleted
        # item from another tab must not hide it here, and they go with the import.
        remove_selected(target, "image", "gallery.length === 0")
        remove_selected(target, "video", "videoStudio.clips.length === 0")
        # The voice studio skips a take it already holds, so only the image and the clip
        # count as imported here. Its own rule is not this check's subject.
        import_file(target, saved.path(), "Imported")
        target.wait_for_function("gallery.length === 1 && videoStudio.clips.length === 1")
        target.reload()
        target.wait_for_function("gallery.length === 1 && videoStudio.clips.length === 1")
        print("PASS an explicit import brings back what this browser deleted.", flush=True)

        # A malformed record must change nothing: every item is refused before a store
        # is opened, and the toast names the count.
        fuzz = Path(tempfile.mkdtemp()) / "fuzz.zip"
        broken_bundle(
            fuzz,
            png_bytes(),
            [
                {"item": {"workspace": "image", "id": 1001, "at": 0}, "role": "png", "mime": "image/png"},
                {
                    "item": {"workspace": "image", "id": 1002, "at": 0, "record": {"id": 9999}},
                    "role": "png",
                    "mime": "image/png",
                },
                {
                    "item": {"workspace": "unknown", "id": 1003, "at": 0, "record": {"id": 1003}},
                    "role": "png",
                    "mime": "image/png",
                },
                {
                    "item": {"workspace": "image", "id": 1004, "at": 0, "record": {"id": 1004}},
                    "role": "mp4",
                    "mime": "video/mp4",
                },
                {"item": {"workspace": "image", "id": 1005, "at": 0, "record": {"id": 1005}}, "role": None, "mime": ""},
            ],
        )
        import_file(target, fuzz, "Imported 0 items, skipped 5")
        assert target.evaluate("gallery.length") == 1, "a malformed item reached the image store"
        assert target.evaluate("videoStudio.clips.length") == 1, "a malformed item reached the clip store"
        print("PASS a malformed manifest is refused before any store is touched.", flush=True)

        # An item whose file the archive names but does not hold is dropped whole, as
        # the reader always did. It must be counted, or the toast reports a complete
        # import for a record the user lost. This audit starts in its own browser so
        # the counts in the rest of the check stay the same.
        audit = browser.new_context(viewport={"width": 1440, "height": 1000})
        auditor = audit.new_page()
        auditor.on("pageerror", lambda error: errors.append(str(error)))
        auditor.goto(URL + "/old")
        auditor.wait_for_function("Boolean(document.querySelector('music-studio')?.capabilities)")
        missing = Path(tempfile.mkdtemp()) / "missing-media.zip"
        with zipfile.ZipFile(missing, "w") as archive:
            archive.writestr("media/1047.png", png_bytes())
            archive.writestr(
                "gallery.json",
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 3,
                        "exportedAt": 2,
                        "items": [
                            {
                                "workspace": "image",
                                "id": 1046,
                                "at": 0,
                                "record": {"id": 1046},
                                "media": [{"role": "png", "mime": "image/png", "file": "media/absent.png", "size": 10}],
                            },
                            {
                                "workspace": "image",
                                "id": 1047,
                                "at": 0,
                                "record": {"id": 1047},
                                "media": [
                                    {
                                        "role": "png",
                                        "mime": "image/png",
                                        "file": "media/1047.png",
                                        "size": len(png_bytes()),
                                    }
                                ],
                            },
                        ],
                    }
                ),
            )
        import_file(auditor, missing, "Imported 1 items, skipped 1")
        auditor.wait_for_function("gallery.length === 1")
        assert auditor.evaluate("gallery.some(item => item.id === 1046)") is False
        print("PASS an item with missing media is dropped and counted as skipped.", flush=True)

        # A record without an id cannot be keyed in its store. The reader drops it
        # for every workspace and counts it; the voice store used to accept it.
        null_id = Path(tempfile.mkdtemp()) / "null-id.zip"
        with zipfile.ZipFile(null_id, "w") as archive:
            archive.writestr("media/voice.wav", voice_wav)
            archive.writestr(
                "gallery.json",
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 3,
                        "exportedAt": 11,
                        "items": [
                            {
                                "workspace": "voice",
                                "id": None,
                                "at": 0,
                                "record": {"id": None, "text": "No id", "createdAt": 1, "segmentId": "null-segment"},
                                "media": [
                                    {
                                        "role": "audio",
                                        "mime": "audio/wav",
                                        "file": "media/voice.wav",
                                        "size": len(voice_wav),
                                    }
                                ],
                            }
                        ],
                    }
                ),
            )
        import_file(auditor, null_id, "Imported 0 items, skipped 1")
        assert auditor.evaluate("document.querySelector('voice-studio').takesCount") == 0
        print("PASS a record without an id is refused and counted, not stored.", flush=True)

        # A duplicate path and a path outside the archive are refused before a store
        # opens. The same two checks also cover a truncated file and a classic end
        # record whose 65,535 count is the ZIP64 marker with no locator behind it.
        duplicate_path = Path(tempfile.mkdtemp()) / "duplicate-path.zip"
        with zipfile.ZipFile(duplicate_path, "w") as archive:
            archive.writestr("media/a.png", png_bytes())
            archive.writestr("media/a.png", png_bytes())
            archive.writestr(
                "gallery.json",
                json.dumps({"format": "studio-gallery", "version": 3, "exportedAt": 3, "items": []}),
            )
        unsafe_path = Path(tempfile.mkdtemp()) / "unsafe-path.zip"
        with zipfile.ZipFile(unsafe_path, "w") as archive:
            archive.writestr("../escape.png", png_bytes())
            archive.writestr(
                "gallery.json",
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 3,
                        "exportedAt": 4,
                        "items": [
                            {
                                "workspace": "image",
                                "id": 1048,
                                "at": 0,
                                "record": {"id": 1048},
                                "media": [{"role": "png", "mime": "image/png", "file": "../escape.png", "size": 8}],
                            }
                        ],
                    }
                ),
            )
        truncated = Path(tempfile.mkdtemp()) / "truncated.zip"
        one_image(truncated, 1049, png_bytes(), exported_at=5)
        truncated.write_bytes(truncated.read_bytes()[:-8])
        marker = Path(tempfile.mkdtemp()) / "marker.zip"
        one_image(marker, 1050, png_bytes(), exported_at=6)
        raw = bytearray(marker.read_bytes())
        assert raw[-22:-18] == b"PK\x05\x06", raw[-22:]
        raw[-14:-10] = b"\xff\xff\xff\xff"  # counts at end +8 and end +10
        marker.write_bytes(bytes(raw))
        for broken in (duplicate_path, unsafe_path, truncated, marker):
            before = auditor.evaluate("gallery.length")
            import_file(auditor, broken, "not a Studio gallery backup")
            assert auditor.evaluate("gallery.length") == before, broken
        print("PASS duplicate, unsafe, truncated and bad-ZIP64 archives are refused.", flush=True)

        # A duplicate id inside one archive is one write; the second copy is refused
        # and counted. Import the same id again in another archive and it replaces,
        # which the toast names.
        duplicate_id = Path(tempfile.mkdtemp()) / "duplicate-id.zip"
        with zipfile.ZipFile(duplicate_id, "w") as archive:
            for name in ("media/one.png", "media/two.png"):
                archive.writestr(name, png_bytes())
            archive.writestr(
                "gallery.json",
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 3,
                        "exportedAt": 8,
                        "items": [
                            {
                                "workspace": "image",
                                "id": 1051,
                                "at": 0,
                                "record": {"id": 1051},
                                "media": [{"role": "png", "mime": "image/png", "file": "media/one.png", "size": 8}],
                            },
                            {
                                "workspace": "image",
                                "id": 1051,
                                "at": 0,
                                "record": {"id": 1051},
                                "media": [{"role": "png", "mime": "image/png", "file": "media/two.png", "size": 8}],
                            },
                        ],
                    }
                ),
            )
        import_file(auditor, duplicate_id, "Imported 1 items, skipped 1")
        auditor.wait_for_function("gallery.length === 2")
        replacement = Path(tempfile.mkdtemp()) / "replacement.zip"
        one_image(replacement, 1051, png_bytes(), exported_at=9)
        import_file(auditor, replacement, "replaced 1")
        auditor.wait_for_function("gallery.filter(item => item.id === 1051).length === 1")
        print("PASS a duplicate id is refused in one archive and replaced across archives.", flush=True)

        # The reader's byte bounds work from the central directory, so a synthetic
        # archive can declare the size without carrying the bytes.
        per_media = Path(tempfile.mkdtemp()) / "per-media.zip"
        synthetic_zip(per_media, [2 * 1024**3 + 1])
        import_file(auditor, per_media, "exceeds an import limit")
        decoded = Path(tempfile.mkdtemp()) / "decoded.zip"
        synthetic_zip(decoded, [int(1.5 * 1024**3)] * 6)  # 9 GiB, each below 2 GiB
        import_file(auditor, decoded, "exceeds an import limit")
        print("PASS the reader refuses a 2 GiB file and a 9 GiB decoded backup.", flush=True)
        audit.close()

        # The image store and the clip store are separate transactions, so one can fail
        # while the other lands. The toast says how many landed, how many did not, and the
        # same file imported again is the retry.
        remove_selected(target, "image", "gallery.length === 0")
        remove_selected(target, "video", "videoStudio.clips.length === 0")
        target.evaluate("""() => {
          window.__put = IDBObjectStore.prototype.put;
          IDBObjectStore.prototype.put = function (value, key) {
            if (this.name === 'clips') throw new DOMException('Injected write failure', 'QuotaExceededError');
            return window.__put.call(this, value, key);
          };
        }""")
        import_file(target, saved.path(), "1 failed")
        target.wait_for_function("gallery.length === 1 && videoStudio.clips.length === 0")
        target.evaluate("() => { IDBObjectStore.prototype.put = window.__put; }")
        # The image landed before the clip store failed, so this retry replaces it.
        import_file(target, saved.path(), "replaced")
        target.wait_for_function("gallery.length === 1 && videoStudio.clips.length === 1")
        print("PASS a partial import reports its counts and imports again clean.", flush=True)

        # The export pages the two gallery stores. A getAll over either one is made to
        # fail while the gallery leaves, and the archive still arrives whole.
        target.evaluate("""() => {
          window.__getAll = IDBObjectStore.prototype.getAll;
          IDBObjectStore.prototype.getAll = function () {
            if (this.name === 'images' || this.name === 'clips') throw new Error('the export must page');
            return window.__getAll.call(this);
          };
        }""")
        open_menu(target)
        with target.expect_download(timeout=60000) as paged:
            target.get_by_role("button", name="Export", exact=True).click()
            target.keyboard.press("Escape")
        target.evaluate("() => { IDBObjectStore.prototype.getAll = window.__getAll; }")
        with zipfile.ZipFile(paged.value.path()) as archive:
            packed = archive.namelist()
        assert "gallery.json" in packed, packed
        assert len([name for name in packed if name.startswith("media/")]) == 8, packed
        print("PASS the export pages both stores instead of one getAll.", flush=True)

        # Version 1 wrote one JSON object. A file from that build must still land.
        legacy = Path(tempfile.mkdtemp()) / "legacy-v1.json.gz"
        legacy.write_bytes(
            gzip.compress(
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 1,
                        "exportedAt": 0,
                        "items": [
                            {
                                "workspace": "image",
                                "id": 901,
                                "at": 0,
                                "record": {
                                    "id": 901,
                                    "number": 1,
                                    "mode": "generate",
                                    "prompt": "Legacy image",
                                    "seed": 1,
                                    "width": 8,
                                    "height": 8,
                                    "steps": 1,
                                    "at": 0,
                                    "backend": "Stub",
                                    "backendId": "stub",
                                    "precision": "",
                                },
                                "media": [
                                    {"role": "png", "mime": "image/png", "data": base64.b64encode(png_bytes()).decode()}
                                ],
                            }
                        ],
                    }
                ).encode()
            )
        )
        older = browser.new_context(viewport={"width": 1440, "height": 1000})
        reader = older.new_page()
        reader.on("pageerror", lambda error: errors.append(str(error)))
        reader.goto(URL + "/old")
        reader.wait_for_function("Boolean(document.querySelector('music-studio')?.capabilities)")
        open_menu(reader)
        with reader.expect_file_chooser() as chooser:
            reader.get_by_role("button", name="Import", exact=True).click()
            reader.keyboard.press("Escape")
        chooser.value.set_files(legacy)
        expect(reader.locator("#toasts")).to_contain_text("Imported 1 items")
        reader.wait_for_function("gallery.length === 1")
        print("PASS a version 1 bundle still imports.", flush=True)

        # Version 2 wrote line-delimited JSON. It must still land as well.
        version2 = Path(tempfile.mkdtemp()) / "legacy-v2.json.gz"
        item = {
            "workspace": "image",
            "id": 902,
            "at": 0,
            "record": {"id": 902, "number": 2, "at": 0},
            "media": [{"role": "png", "mime": "image/png", "data": base64.b64encode(png_bytes()).decode()}],
        }
        version2.write_bytes(
            gzip.compress(
                (
                    json.dumps({"format": "studio-gallery", "version": 2, "exportedAt": 0})
                    + "\n"
                    + json.dumps(item)
                    + "\n"
                ).encode()
            )
        )
        open_menu(reader)
        with reader.expect_file_chooser() as chooser:
            reader.get_by_role("button", name="Import", exact=True).click()
            reader.keyboard.press("Escape")
        chooser.value.set_files(version2)
        reader.wait_for_function("gallery.length === 2")
        print("PASS a version 2 bundle still imports.", flush=True)

        # A split backup names its part, and Import says that more are needed. The
        # marker is display only: a malformed one is ignored, never shown.
        parted = Path(tempfile.mkdtemp()) / "part-2-of-2.zip"
        with zipfile.ZipFile(parted, "w") as archive:
            name = "media/part.png"
            archive.writestr(name, png_bytes())
            archive.writestr(
                "gallery.json",
                json.dumps(
                    {
                        "format": "studio-gallery",
                        "version": 3,
                        "exportedAt": 0,
                        "backup": {"part": 2, "parts": 2},
                        "items": [
                            {
                                "workspace": "image",
                                "id": 903,
                                "at": 0,
                                "record": {"id": 903, "number": 3, "at": 0},
                                "media": [{"role": "png", "mime": "image/png", "file": name, "size": len(png_bytes())}],
                            }
                        ],
                    }
                ),
            )
        import_file(reader, parted, "part 2 of 2")
        reader.wait_for_function("gallery.length === 3")
        print("PASS an imported part says which archive the user holds.", flush=True)

        # Each part is importable on its own, and the toast names the parts still
        # missing. The record survives a reload, so a later session does not ask
        # the user to remember which archive was already imported.
        first = Path(tempfile.mkdtemp()) / "part-1-of-2.zip"
        one_image(first, 904, png_bytes(), exported_at=0, part=1, parts=2)
        import_file(reader, first, "Every part is imported")
        reader.wait_for_function("gallery.length === 4")
        reader.reload()
        reader.wait_for_function("gallery.length === 4")
        import_file(reader, first, "Every part is imported")
        print("PASS the toast tracks the imported parts across a reload.", flush=True)

        # A fresh export with a fresh identity starts a new missing list: importing
        # its second part first names the first, not the parts of the older export.
        other = Path(tempfile.mkdtemp()) / "new-part-2-of-2.zip"
        one_image(other, 905, png_bytes(), exported_at=10, part=2, parts=2)
        import_file(reader, other, "Missing parts: 1")
        print("PASS a new export keeps its own missing-part list.", flush=True)

        # A scan of many records reads the tombstone list once, not once per record:
        # another tab's write arrives as a storage event and re-reads it a single time.
        target.evaluate("""async () => {
          const open = () => new Promise((resolve, reject) => {
            const request = indexedDB.open('studio', 1);
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
          });
          const database = await open();
          await new Promise((resolve, reject) => {
            const transaction = database.transaction('images', 'readwrite');
            const png = new Blob([new Uint8Array(8)], {type: 'image/png'});
            for (let id = 5000; id < 5064; id++) {
              transaction.objectStore('images').put({id, number: id, at: 1, png});
            }
            transaction.oncomplete = resolve;
            transaction.onerror = () => reject(transaction.error);
          });
          database.close();
          localStorage.setItem('studio-removed-images',
            JSON.stringify(Array.from({length: 2048}, (_, index) => 'gone-' + index)));
          localStorage.setItem('studio-images-cleared-at', '0');
          window.dispatchEvent(new StorageEvent('storage', {key: 'studio-removed-images'}));
          window.__tombstoneReads = 0;
          const getItem = Storage.prototype.getItem;
          Storage.prototype.getItem = function (key) {
            const name = String(key);
            if (name.startsWith('studio-removed-') || name.startsWith('studio-restored-')
              || name.endsWith('-cleared-at')) window.__tombstoneReads += 1;
            return getItem.call(this, key);
          };
          try { await kept.load(); } finally { Storage.prototype.getItem = getItem; }
          localStorage.removeItem('studio-removed-images');
          localStorage.removeItem('studio-images-cleared-at');
        }""")
        reads = target.evaluate("window.__tombstoneReads")
        assert reads <= 6, f"the tombstone list was read {reads} times for 64 records"
        print(f"PASS a 64 record scan reads the tombstones {reads} times, not 64.", flush=True)

        # The same Import and Export controls on a phone-sized page: the menu
        # reaches both, the archive restores, and Export starts a download.
        mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        phone = mobile.new_page()
        phone.on("pageerror", lambda error: errors.append(str(error)))
        phone.goto(URL + "/old")
        phone.wait_for_function("Boolean(document.querySelector('music-studio')?.capabilities)")
        open_menu(phone)
        with phone.expect_file_chooser() as chooser:
            phone.get_by_role("button", name="Import", exact=True).click()
            phone.keyboard.press("Escape")
        chooser.value.set_files(saved.path())
        expect(phone.locator("#toasts")).to_contain_text("Imported 4 items")
        phone.wait_for_function("gallery.length === 1 && videoStudio.clips.length === 1")
        open_menu(phone)
        with phone.expect_download(timeout=60000) as download:
            phone.get_by_role("button", name="Export", exact=True).click()
            phone.keyboard.press("Escape")
        assert download.value.suggested_filename.startswith("studio-gallery-")
        mobile.close()
        print("PASS a phone-sized page imports and exports the gallery.", flush=True)

        assert errors == [], errors
        older.close()
        fresh.close()
        browser.close()


if __name__ == "__main__":
    main()
