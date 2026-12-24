"""Check the video form's keyframes and References tray against a fresh stub with every backend:

uv run studio --stub --backend qwen_image_2_1 --all-backends --port <port>
uv run --with playwright python tests/e2e/verify_video_pictures.py <port>

An added image is a picture wherever the model takes pictures, and a keyframe elsewhere. LTX
takes no pictures, so its rail is named Keyframes and every image lands there. A switch moves an
image between the two kinds and keeps it. MiniMax H3 on MLX mixes the kinds, so a switch moves
one image. MiniMax H3 on CUDA takes one kind per run, and a keyframe sits on the first or the
last frame, so a switch moves every image of its kind. The host decides which build the stub
offers under each id, so the checks follow the rules the served mode publishes: a Mac runs
the mixing checks and a CUDA host runs the one-kind checks. Run it on both.
"""

import contextlib
import io
import json
import sys
import urllib.error
import urllib.request
import wave

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = f"http://127.0.0.1:{sys.argv[1]}"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)
    if not ok:
        failures.append(name)


def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.loads(answer.read() or b"null")


def picture(name, colour, size=(64, 36)):
    data = io.BytesIO()
    Image.new("RGB", size, colour).save(data, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": data.getvalue()}


def track():
    data = io.BytesIO()
    with wave.open(data, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\0\0" * 16000)
    return {"name": "voice.wav", "mimeType": "audio/wav", "buffer": data.getvalue()}


def state(page):
    return page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          return {pictures: studio.pictures.map(p => p.name), keyframes: studio.imageReferences.map(r => r.name),
            frames: studio.imageReferences.map(r => r.frameIndex), audio: Boolean(studio.audio) || studio.referenceTrack(),
            error: studio.error || '',
            bytes: Object.fromEntries([...studio.pictures, ...studio.imageReferences].map(i => [i.name, i.base64]))};
        }"""
    )


def brief(page):
    return str({key: value for key, value in state(page).items() if key != "bytes"})


def rules(page):
    return page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          return {mixes: studio.picturesWithKeyframes, ends: studio.keyframesAtEnds, pictures: studio.maxPictures};
        }"""
    )


def switch(page, backend):
    """Switch on the server, then load the page. A switch the page hears mid-way moves the
    form's input epoch, and a file read across it is dropped on purpose. Returns False when
    the server cannot offer the backend, such as MLX on a host that has no MLX stack."""
    try:
        api("/api/v1/videos/backend", {"backend": backend})
    except urllib.error.HTTPError as error:
        if error.code == 503:
            print(f"SKIP {backend}: the server does not offer it on this host", flush=True)
            return False
        raise
    served = api(f"/api/v1/videos/backends/{backend}")
    mode = next(one for one in served.get("capabilities", served)["modes"] if one["id"] == "generate")
    page.goto(BASE + "/old?lang=en")
    page.locator("#media-video-mode").click()
    page.wait_for_function(
        "([keyframes, pictures]) => document.getElementById('video-studio').maxReferences === keyframes"
        " && document.getElementById('video-studio').maxPictures === pictures",
        arg=[mode["max_references"], mode.get("max_pictures", 0)],
        timeout=30000,
    )
    return True


def add(page, *files, kind="pictures", count=None):
    """Add through the one media door, then wait until the kind holds `count` items."""
    before = len(state(page)[kind])
    page.locator("#video-media-upload").set_input_files(list(files))
    page.wait_for_function(
        "([kind, count]) => document.getElementById('video-studio')"
        "[kind === 'pictures' ? 'pictures' : 'imageReferences'].length === count",
        arg=[kind, before + len(files) if count is None else count],
        timeout=10000,
    )


# A track is the soundtrack, or on a model that reads it as a reference, a sound in the tray.
HAS_TRACK = (
    "() => { const s = document.getElementById('video-studio'); return Boolean(s.audio) || s.referenceTrack(); }"
)
CLEAR_TRACK = """() => {
  const s = document.getElementById('video-studio');
  s.clearAudio();
  s.trayEntries.filter(e => e.kind === 'audio').forEach(e => s.removeTrayEntry(e.id));
}"""


def labels(page, expected=None):
    """The tray's labels. They come from the plan, a moment after the form changes, so a check
    that knows what it wants waits for it, and reads what is there when the wait runs out."""
    if expected is not None:
        with contextlib.suppress(Exception):
            page.wait_for_function(
                "(expected) => JSON.stringify([...document.querySelectorAll('#video-pictures .video-picture-label')]"
                ".map(b => b.textContent)) === JSON.stringify(expected)",
                arg=expected,
                timeout=8000,
            )
    return page.locator("#video-pictures .video-picture-label").all_inner_texts()


def press(page, selector):
    """Press a control that may be aria-disabled. Playwright would wait on it; a person can
    still press it, and the press says why."""
    page.locator(selector).first.evaluate("(button) => button.click()")


def empty(page):
    page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          [...studio.trayEntries].forEach(p => studio.removeTrayEntry(p.id));
          [...studio.imageReferences].forEach(r => studio.removeImageReference(r.id));
          studio.clearAudio();
        }"""
    )


def sent_body(page, prompt):
    with page.expect_request(lambda request: request.url.endswith("/video/operations")) as sent:
        page.fill("#video-prompt", prompt)
        page.locator("#video-generate").click()
    body = sent.value.post_data_json
    # A finished run keeps its media, by the user's decision of 2026-12-12, so the form is
    # emptied here, and the next block starts from an empty form.
    page.wait_for_function(
        "() => document.getElementById('video-studio').captureInputEpoch() !== null"
        " && !document.body.classList.contains('video-busy')",
        timeout=60000,
    )
    empty(page)
    return body


SEND_TAKE = """async () => {
  const bytes = 32000, view = new DataView(new ArrayBuffer(44 + bytes));
  const text = (at, word) => [...word].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + bytes, true); text(8, 'WAVEfmt '); view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, bytes, true);
  const voice = document.getElementById('voice-studio');
  const said = [];
  const fail = voice.fail.bind(voice);
  voice.fail = (message) => { said.push(message); fail(message); };
  await voice.useSelection({detail: {action: 'video', blob: new Blob([view.buffer], {type: 'audio/wav'}),
    name: 'take.wav', start: 0, end: 1}});
  voice.fail = fail;
  await new Promise(requestAnimationFrame);
  const toasts = [...document.querySelectorAll('.toast p')].map(p => p.textContent);
  return {said, toasts: said.length ? toasts.filter(text => text === said[0]).length : 0};
}"""


def send_take(page):
    """Send a voice take to Video the way the take's menu does. Returns what Voice said, and how
    many toasts carry that text."""
    page.locator("#media-voice-mode").click()
    page.wait_for_function("() => !document.getElementById('voice-studio').hidden")
    said = page.evaluate(SEND_TAKE)
    page.locator("#media-video-mode").click()
    page.wait_for_function("() => !document.getElementById('video-studio').hidden")
    return said


def check_ltx(page):
    heading = page.locator("#video-reference-tray strong").first.inner_text()
    check("LTX names its rail Keyframes", heading == "Keyframes", heading)
    add(page, picture("first.png", "red"), kind="keyframes")
    check("an image added on LTX is a keyframe", state(page)["pictures"] == [], brief(page))
    check(
        "LTX offers no switch to a picture",
        page.locator("[data-action=keyframe-to-picture], [data-action=picture-to-keyframe]").count() == 0,
    )
    page.locator("#video-media-upload").set_input_files(track())
    page.wait_for_function(HAS_TRACK)
    check("LTX takes a track beside a keyframe", not state(page)["error"], state(page)["error"])


def check_mixing(page):
    """H3 on MLX: keyframes and pictures in one run."""
    add(page, picture("a.png", "red"), picture("b.png", "blue"))
    check("an added image is a picture", state(page)["keyframes"] == [], brief(page))
    check(
        "the tray numbers two pictures",
        labels(page, ["<Picture 1>", "<Picture 2>"]) == ["<Picture 1>", "<Picture 2>"],
        str(labels(page)),
    )
    check("the tray shows itself", page.locator("#video-picture-tray").is_visible())
    add(page, picture("tall.png", "teal", (300, 720)))
    boxes = page.eval_on_selector_all(
        "#video-pictures .video-source-thumb",
        """thumbs => thumbs.map(thumb => {
          const box = thumb.getBoundingClientRect(), image = thumb.querySelector('img').getBoundingClientRect();
          return image.top >= box.top && image.bottom <= box.bottom && image.left >= box.left && image.right <= box.right;
        })""",
    )
    check("a tall picture stays inside its thumbnail", len(boxes) == 3 and all(boxes), str(boxes))
    page.evaluate("() => { const s = document.getElementById('video-studio'); s.removePicture(s.pictures[2].id); }")
    check(
        "a model that mixes the kinds shows no kind choice",
        page.locator("#video-image-kind").is_hidden(),
    )
    original = state(page)["bytes"]["a.png"]
    press(page, "#video-pictures [data-action=picture-to-keyframe]")
    after = state(page)
    check(
        "a switch moves one picture to the timeline and keeps it",
        after["keyframes"] == ["a.png"] and after["pictures"] == ["b.png"] and after["bytes"]["a.png"] == original,
        str({k: after[k] for k in ("keyframes", "pictures")}),
    )
    check(
        "the picture left is numbered after the keyframe",
        labels(page, ["<Picture 2>"]) == ["<Picture 2>"],
        str(labels(page)),
    )
    body = sent_body(page, "<Picture 2> walks in.")
    check(
        "the run sends the keyframe and the picture together",
        [one["name"] for one in body["references"]] == ["a.png"]
        and [one["name"] for one in body["pictures"]] == ["b.png"],
        str(body["references"] and [one["name"] for one in body["references"]]),
    )
    add(page, picture("a.png", "red"), picture("b.png", "blue"))
    press(page, "#video-pictures [data-action=picture-to-keyframe]")
    back = page.locator("#video-references [data-action=keyframe-to-picture]")
    check("the keyframe offers a switch to a picture", back.count() == 1 and back.inner_text().endswith("To picture"))
    press(page, "#video-references [data-action=keyframe-to-picture]")
    check("the switch back makes it a picture again", state(page)["keyframes"] == [], brief(page))
    # A picture and a keyframe may hold the same bytes, and the tray refuses a repeat. The
    # refused switch leaves both kinds as they were.
    empty(page)
    add(page, picture("same.png", "red"))
    press(page, "#video-pictures [data-action=picture-to-keyframe]")
    add(page, picture("same.png", "red"))
    press(page, "#video-references [data-action=keyframe-to-picture]")
    after = state(page)
    check(
        "a refused switch puts both kinds back",
        after["keyframes"] == ["same.png"] and after["pictures"] == ["same.png"] and "already" in after["error"],
        brief(page),
    )


KEYFRAMES = "#video-image-kind [data-kind=keyframe]"
PICTURES = "#video-image-kind [data-kind=picture]"


def pressed(page):
    return page.locator("#video-image-kind [aria-pressed=true]").get_attribute("data-kind")


def check_one_kind(page):
    """H3 on CUDA: one kind per run, keyframes on the ends, and a track that is a reference."""
    check(
        "the kind choice shows, on Pictures",
        page.locator("#video-image-kind").is_visible() and pressed(page) == "picture",
    )
    page.locator("#video-media-upload").set_input_files(track())
    page.wait_for_function(HAS_TRACK)
    press(page, KEYFRAMES)
    check(
        "on an empty form beside a reference track, Keyframes is off and a press says why",
        page.locator(KEYFRAMES).get_attribute("aria-disabled") == "true"
        and pressed(page) == "picture"
        and "keyframes or references, not both" in state(page)["error"],
        state(page)["error"],
    )
    page.evaluate(CLEAR_TRACK)
    press(page, KEYFRAMES)
    page.locator("#video-media-upload").set_input_files(track())
    page.wait_for_function(HAS_TRACK)
    check(
        "a track added after the Keyframes choice turns the choice back to Pictures",
        pressed(page) == "picture" and page.locator(KEYFRAMES).get_attribute("aria-disabled") == "true",
        str(pressed(page)),
    )
    page.evaluate(CLEAR_TRACK)
    check("with the track gone, the choice is Keyframes again", pressed(page) == "keyframe", str(pressed(page)))
    add(page, picture("first.png", "red"), kind="keyframes")
    check("on an empty form the choice sets what the next image becomes", state(page)["pictures"] == [], brief(page))
    check(
        "the count sits beside Media",
        page.inner_text("#video-media-count") == "1 image",
        page.inner_text("#video-media-count"),
    )
    check("the tray drops its own heading", page.locator("#video-reference-tray > .video-reference-head").is_hidden())
    page.evaluate(
        "() => { const s = document.getElementById('video-studio'); s.removeImageReference(s.imageReferences[0].id); }"
    )
    check("an emptied form keeps the last choice", pressed(page) == "keyframe", str(pressed(page)))
    press(page, PICTURES)
    add(page, picture("cube.png", "green"), picture("star.png", "purple"))
    check("an added image is a picture", state(page)["keyframes"] == [], brief(page))
    check(
        "the tray numbers two pictures",
        labels(page, ["<Picture 1>", "<Picture 2>"]) == ["<Picture 1>", "<Picture 2>"],
        str(labels(page)),
    )
    page.fill("#video-prompt", "The cube slides under")
    page.locator("#video-pictures .video-picture-label").nth(1).click()
    prompt = page.input_value("#video-prompt")
    check("a label press puts the label in the prompt", prompt == "The cube slides under <Picture 2>", prompt)
    check(
        "the picture tray drops its own heading",
        page.locator("#video-picture-tray > .video-reference-head").is_hidden(),
    )
    check("a picture row offers no switch of its own", page.locator("#video-pictures .video-kind-switch").count() == 0)
    check("the hint goes once the prompt names a picture", page.locator("#video-picture-tray > .caption").is_hidden())
    page.fill("#video-prompt", "The cube slides under")
    page.dispatch_event("#video-prompt", "input")
    check("the hint comes back when no picture is named", page.locator("#video-picture-tray > .caption").is_visible())
    page.fill("#video-prompt", prompt)
    page.dispatch_event("#video-prompt", "input")
    head = page.locator(KEYFRAMES)

    add(page, picture("table.png", "brown"))
    page.locator("#video-media-upload").set_input_files(track())
    page.wait_for_function(HAS_TRACK)
    check(
        "the track sits in the tray as <Audio 1>",
        labels(page, ["<Picture 1>", "<Picture 2>", "<Picture 3>", "<Audio 1>"])[-1:] == ["<Audio 1>"],
        str(labels(page)),
    )
    check("the soundtrack tray stays hidden", page.locator("#video-audio-tray").is_hidden())
    press(page, KEYFRAMES)
    check(
        "the switch is off beside a reference track and a press says why",
        head.get_attribute("aria-disabled") == "true"
        and state(page)["keyframes"] == []
        and "reference audio" in state(page)["error"],
        state(page)["error"],
    )
    blocked = page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          studio.addImageReference({id: 'video-ref-test', name: 'first.png', src: '', base64: studio.pictures[0].base64});
          return [studio.imageReferences.length, studio.error];
        }"""
    )
    check(
        "a keyframe beside the references is refused with the reason",
        blocked[0] == 0 and "keyframes or references, not both" in blocked[1],
        str(blocked),
    )
    body = sent_body(page, "The cube slides under <Picture 2>")
    check(
        "the run sends the pictures in tray order, the track and no keyframe",
        [one["name"] for one in body["pictures"]] == ["cube.png", "star.png", "table.png"]
        and body["audio"] is not None
        and body["references"] == [],
        str([one["name"] for one in body["pictures"]]),
    )
    plan = api(
        "/api/v1/videos/plan",
        {"backend": "minimax_h3", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24, "picture_count": 2},
    )
    text = api(
        "/api/v1/videos/plan",
        {"backend": "minimax_h3", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24},
    )
    check(
        "a plan with two pictures costs more than text",
        plan["estimate"]["total_seconds"] > text["estimate"]["total_seconds"],
        f"{plan['estimate']['total_seconds']} s against {text['estimate']['total_seconds']} s",
    )

    add(page, picture("cube.png", "green"), picture("star.png", "purple"), picture("table.png", "brown"))
    press(page, KEYFRAMES)
    check(
        "three pictures cannot all be keyframes, and a press says why",
        state(page)["keyframes"] == [] and "2 image" in state(page)["error"],
        state(page)["error"],
    )
    page.evaluate("() => { const s = document.getElementById('video-studio'); s.removePicture(s.pictures[2].id); }")
    original = state(page)["bytes"]
    press(page, KEYFRAMES)
    after = state(page)
    check(
        "the switch moves both pictures to the two ends and keeps them",
        after["pictures"] == []
        and sorted(after["keyframes"]) == ["cube.png", "star.png"]
        and sorted(after["frames"]) == [0, 123]
        and after["bytes"] == original,
        str({k: after[k] for k in ("keyframes", "frames", "error")}),
    )
    page.evaluate(
        "() => { const s = document.getElementById('video-studio'); s.removeImageReference(s.imageReferences[1].id); }"
    )
    moved = page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          studio.assignReferenceFrame(studio.imageReferences[0].id, 100);
          return studio.imageReferences.map(r => r.frameIndex);
        }"""
    )
    check("a keyframe moved past the middle snaps to the last frame", moved == [123], str(moved))
    add(page, picture("first.png", "red"), kind="keyframes", count=2)
    check("an image added beside keyframes takes the free end", sorted(state(page)["frames"]) == [0, 123], brief(page))
    sent = send_take(page)
    check(
        "a voice take sent beside keyframes is refused with the reason, in one toast",
        not state(page)["audio"]
        and len(sent["said"]) == 1
        and "goes with pictures" in sent["said"][0]
        and sent["toasts"] == 1,
        str(sent),
    )
    page.locator("#video-media-upload").set_input_files(track())
    check(
        "a track beside keyframes is refused with the reason",
        not state(page)["audio"] and "goes with pictures" in state(page)["error"],
        state(page)["error"],
    )
    check(
        "a keyframe caption offers no switch of its own",
        page.locator("[data-action=remove-reference]").count() >= 1
        and page.locator("[data-action=keyframe-to-picture]").count() == 0,
    )
    check("the choice reads Keyframes", pressed(page) == "keyframe")
    press(page, PICTURES)
    check("the switch back makes both pictures", len(state(page)["pictures"]) == 2 and not state(page)["keyframes"])
    press(page, KEYFRAMES)
    page.evaluate(
        """() => { const s = document.getElementById('video-studio');
          [...s.imageReferences].forEach(r => s.removeImageReference(r.id)); }"""
    )
    check(
        "a choice pressed with images in place holds once they are removed",
        not state(page)["keyframes"] and pressed(page) == "keyframe",
        str(pressed(page)),
    )


def check_keyframes_only(page, name):
    add(page, picture("first.png", "red"), kind="keyframes")
    check(f"{name}: an added image is a keyframe", state(page)["pictures"] == [], brief(page))
    check(f"{name}: no switch to a picture", page.locator("[data-action=keyframe-to-picture]").count() == 0)


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 850})
    page_errors = []
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    if switch(page, "ltx_2_5"):
        check_ltx(page)
    for backend in ("minimax_h3", "minimax_h3_flash"):
        if not switch(page, backend):
            continue
        served = rules(page)
        print(f"{backend}: {served}", flush=True)
        if not served["pictures"]:
            check_keyframes_only(page, backend)
        elif served["mixes"]:
            check_mixing(page)
        elif served["ends"]:
            check_one_kind(page)
        else:
            check(f"{backend}: the served rules have a check", False, str(served))
    # The stub keeps the model choice, so the next check on this server starts on LTX again.
    api("/api/v1/videos/backend", {"backend": "ltx_2_5"})
    check("no page error", not page_errors, "; ".join(page_errors))
    browser.close()

print("FAILURES:", failures)
sys.exit(1 if failures else 0)
