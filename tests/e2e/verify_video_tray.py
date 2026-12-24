"""Check the video References tray: pictures, reference clips and audio references in one order.

    uv run studio --stub --backend qwen_image_2_1 --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_video_tray.py <port>

Exercise the served MLX record and the production CUDA record with the same controller.
"""

import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from video_tray_records import multimodal_capabilities, plan_answer, record_json
from voice_helpers import choose_voice_profile

PORT = sys.argv[1]
BASE = f"http://127.0.0.1:{PORT}"
# A run may name the checks it wants, so a mutation proof runs the one check it moves.
ONLY = set(sys.argv[2:])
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


def ffmpeg(*arguments):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments, "-y"], check=True)


def fixtures(folder):
    names = ("a.png", "b.png", "c.png", "walk.mp4", "silent.mp4", "rain.wav", "beat.wav")
    paths = {name: folder / name for name in names}
    for name, colour in (("a.png", "red"), ("b.png", "blue"), ("c.png", "green")):
        ffmpeg("-f", "lavfi", "-i", f"color=c={colour}:size=256x256", "-frames:v", "1", str(paths[name]))
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=512x288:rate=24:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(paths["walk.mp4"]),
    )  # fmt: skip
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(paths["silent.mp4"]),
    )  # fmt: skip
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=4", str(paths["rain.wav"]))
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=5", str(paths["beat.wav"]))
    return {name: str(path) for name, path in paths.items()}


def tray(page):
    return page.evaluate(
        """() => {
          const studio = document.getElementById('video-studio');
          const rows = [...document.querySelectorAll('#video-pictures .video-picture')];
          return {
            entries: studio.trayEntries.map(e => ({id: e.id, kind: e.kind, name: e.name, sound: Boolean(e.withSound)})),
            rows: rows.map(row => ({kind: row.dataset.kind, unused: row.classList.contains('unused'),
              labels: [...row.querySelectorAll('.video-picture-label')].map(b => b.textContent),
              facts: row.querySelector('.video-tray-facts')?.textContent || ''})),
            drive: studio.audio ? studio.audio.name : null,
            hint: document.querySelector('#video-picture-tray > .caption').textContent,
            reason: document.getElementById('video-go-sub').textContent,
            disabled: document.getElementById('video-generate').disabled,
          };
        }"""
    )


def labels(page):
    return [row["labels"] for row in tray(page)["rows"]]


def wait_labels(page, expected, name):
    try:
        page.wait_for_function(
            """(expected) => JSON.stringify([...document.querySelectorAll('#video-pictures .video-picture')]
              .map(row => [...row.querySelectorAll('.video-picture-label')].map(b => b.textContent)))
              === JSON.stringify(expected)""",
            arg=expected,
            timeout=8000,
        )
        check(name, True, str(expected))
    except Exception:
        check(name, False, str(labels(page)))


def add(page, *paths, count):
    page.locator("#video-media-upload").set_input_files(list(paths))
    page.wait_for_function(
        "(count) => document.getElementById('video-studio').trayEntries.length === count", arg=count, timeout=10000
    )


def open_page(browser, record=None):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    sent = []
    capabilities = multimodal_capabilities() if record else None

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        if capabilities is None or body.get("backend") != "minimax_h3":
            route.continue_()
            return
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        sent.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page.route("**/api/v1/videos/plan", plan)
    page.route("**/video/operations", run)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    if record:
        page.evaluate(
            """(record) => {
              STUDIO.video.capabilities = record;
              applyVideoCapabilities();
              videoStudio.setModelCapabilities(record);
              syncVideoMode();
            }""",
            record_json(capabilities),
        )
    page.wait_for_timeout(300)
    return page, sent, errors


def submit(page, sent):
    before = len(sent)
    page.locator("#video-generate").click()
    for _ in range(100):
        if len(sent) > before:
            return sent[-1]
        page.wait_for_timeout(100)
    return None


def record_page(browser, capabilities, plan=None, run=None):
    """A page with the H3 record in front, its plan and run routes set before it loads."""
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    if plan is not None:
        page.route("**/api/v1/videos/plan", plan)
    if run is not None:
        page.route("**/video/operations", run)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    return page, errors


def check_pictures_only(browser, files):
    """MiniMax H3 on MLX as the stub serves it, with pictures alone: no clip switch, and the run
    sends them in the order of the tray."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page, sent, errors = open_page(browser)
    plans = []
    page.on(
        "request",
        lambda request: (
            plans.append(json.loads(request.post_data or "{}")) if request.url.endswith("/videos/plan") else None
        ),
    )
    add(page, files["a.png"], files["b.png"], count=2)
    wait_labels(page, [["<Picture 1>"], ["<Picture 2>"]], "pictures take the plan's labels")
    described = plans[-1] if plans else {}
    check(
        "the plan describes each picture by the size the page decoded, not by a count",
        "picture_count" not in described
        and [sorted(p) for p in described.get("pictures") or []] == [["height", "name", "width"]] * 2
        and all(p["width"] > 0 and p["height"] > 0 for p in described.get("pictures") or []),
        str({k: described.get(k) for k in ("picture_count", "pictures")}),
    )
    state = tray(page)
    check("no sound switch on a picture", page.locator(".video-tray-sound").count() == 0)
    # The record takes audio references too, so the hint says what one is.
    check("the hint keeps its words", state["hint"].startswith("Tap a label to put it in the prompt."), state["hint"])
    page.fill("#video-prompt", "<Picture 1> meets <Picture 2>.")
    body = submit(page, sent)
    check(
        "pictures go in the pictures field",
        body is not None
        and [p["name"] for p in body.get("pictures", [])] == ["a.png", "b.png"]
        and not [r for r in body.get("references", []) if r.get("kind")],
        str(body and {k: body.get(k) for k in ("pictures", "references")})[:300],
    )
    page.locator('#video-pictures [data-action=move-tray-entry][data-step="1"]').first.click()
    prompt = page.locator("#video-prompt")
    expect(prompt).to_have_value("<Picture 2> meets <Picture 1>.")
    page.evaluate("drafts.flushed()")
    page.reload()
    page.wait_for_function("!drafts.loading() && videoStudio.planLabels.size === 2")
    assert [entry["name"] for entry in tray(page)["entries"]] == ["b.png", "a.png"]
    expect(prompt).to_have_value("<Picture 2> meets <Picture 1>.")
    check("no page error (pictures only)", not errors, str(errors))
    page.close()


def check_served_sound_default(browser, files):
    """MiniMax H3 on MLX as the stub serves it: a dropped sound beside a picture is a reference
    for new sound, as on CUDA (decision D3), and its switch still makes it the soundtrack."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page, _sent, errors = open_page(browser)
    add(page, files["a.png"], count=1)
    page.locator("#video-media-upload").set_input_files([files["rain.wav"]])
    page.wait_for_function(
        "() => { const s = document.getElementById('video-studio'); return s.audio || s.trayEntries.length === 2; }",
        timeout=10000,
    )
    state = tray(page)
    check(
        "a dropped sound is a reference on the Mac, as on CUDA",
        state["drive"] is None and [e["kind"] for e in state["entries"]] == ["picture", "audio"],
        str(state["entries"]),
    )
    if state["drive"] is None:
        page.locator('#video-pictures .video-picture[data-kind="audio"] [data-action=sound-to-drive]').click()
        check("its switch still makes it the soundtrack", tray(page)["drive"] == "rain.wav", str(tray(page)["drive"]))
    check("no page error (served sound default)", not errors, str(errors))
    page.close()


def check_multimodal(browser, files):
    page, sent, errors = open_page(browser, record=True)
    add(page, files["a.png"], count=1)
    add(page, files["walk.mp4"], count=2)
    add(page, files["rain.wav"], count=3)
    state = tray(page)
    check(
        "kinds land in the order added",
        [e["kind"] for e in state["entries"]] == ["picture", "video", "audio"],
        str(state["entries"]),
    )
    check("a sound goes to the tray, not the soundtrack", state["drive"] is None)
    check(
        "a clip shows its length and size",
        state["rows"][1]["facts"] == "3 s, 512 \u00d7 288",
        state["rows"][1]["facts"],
    )
    check("a sound shows its length", state["rows"][2]["facts"].startswith("4 s"), state["rows"][2]["facts"])
    wait_labels(page, [["<Picture 1>"], ["<Video 1>"], ["<Audio 1>"]], "each kind numbers on its own")

    rows = page.locator("#video-pictures .video-picture")
    check(
        "each reference is a group named for its file",
        rows.evaluate_all(
            """rows => rows.every(row => row.getAttribute('role') === 'group' &&
            row.getAttribute('aria-label') === row.querySelector('.video-audio-name').textContent)"""
        ),
    )
    for width in (1440, 600):
        page.set_viewport_size({"width": width, "height": 1000})
        sizes = rows.evaluate_all("""rows => rows.map(row => {
          const arrows = row.querySelector('.video-tray-move').getBoundingClientRect();
          const remove = row.querySelector('.video-audio-remove').getBoundingClientRect();
          return [Math.round(remove.right - arrows.right), row.scrollWidth - row.clientWidth,
            Math.min(...[...row.querySelectorAll('button')].map(button => button.offsetHeight))];
        })""")
        check(
            f"at {width}px the arrows align with Remove and every action has room",
            all(abs(dx) <= 1 and overflow <= 1 and height >= 44 for dx, overflow, height in sizes),
            str(sizes),
        )
    page.set_viewport_size({"width": 1440, "height": 1000})
    sound = rows.nth(1).locator(".video-tray-sound")
    check(
        "the clip starts with its sound off",
        sound.get_attribute("role") == "switch" and sound.get_attribute("aria-checked") == "false",
    )
    sound.focus()
    sound.press("Space")
    check("the clip shows that its sound is on", sound.get_attribute("aria-checked") == "true")
    wait_labels(
        page,
        [["<Picture 1>"], ["<Audio 1>", "<Video 1>"], ["<Audio 2>"]],
        "a clip's own sound takes an Audio label before its Video label",
    )

    check("focus stays on the sound switch after relabelling", sound.evaluate("el => document.activeElement === el"))
    add(page, files["silent.mp4"], count=4)
    switches = page.locator(".video-tray-sound")
    check("a silent clip cannot send its sound", switches.nth(1).is_disabled())

    page.fill("#video-prompt", "<Picture 1> dances like <Video 1> to <Audio 2>, then <Video 2>.")
    # Move the sound above the walking clip from the keyboard: focus its Up arrow, press Enter.
    up = page.locator('#video-pictures .video-picture[data-kind="audio"] [data-action=move-tray-entry][data-step="-1"]')
    up.focus()
    # A plan can return between Tab and Enter, rebuilding the row.
    kept = page.evaluate("""() => {
      const before = document.activeElement.dataset;
      document.getElementById('video-studio').renderPictures();
      const after = document.activeElement.dataset;
      return before.action === 'move-tray-entry' && after.action === before.action
        && after.entryId === before.entryId && after.step === '-1';
    }""")
    check("a plan refresh keeps the focused arrow", kept)
    page.keyboard.press("Enter")
    order = [e["kind"] for e in tray(page)["entries"]]
    check("Enter on Up moves the entry", order == ["picture", "audio", "video", "video"], str(order))
    focused = page.evaluate("() => document.activeElement?.dataset?.action")
    check("the focus stays on the moved entry's arrow", focused == "move-tray-entry", str(focused))
    wait_labels(
        page,
        [["<Picture 1>"], ["<Audio 1>"], ["<Audio 2>", "<Video 1>"], ["<Video 2>"]],
        "the labels follow the new order",
    )
    page.wait_for_function("() => document.getElementById('video-prompt').value.includes('to <Audio 1>')", timeout=8000)
    prompt = page.input_value("#video-prompt")
    check(
        "the prompt's label moves with its sound",
        prompt == "<Picture 1> dances like <Video 1> to <Audio 1>, then <Video 2>.",
        prompt,
    )

    body = submit(page, sent)
    listed = [r for r in (body or {}).get("references", []) if r.get("kind")]
    check(
        "the run lists every entry in the tray's order",
        [(r["kind"], r.get("name"), r.get("with_sound")) for r in listed]
        == [
            ("picture", "a.png", None),
            ("audio", "rain.wav", None),
            ("video", "walk.mp4", True),
            ("video", "silent.mp4", False),
        ],
        str([(r["kind"], r.get("name"), r.get("with_sound")) for r in listed]),
    )
    check("listed entries carry their bytes", all(r.get("image") or r.get("data") for r in listed))
    check("pictures do not also go in the pictures field", not (body or {}).get("pictures"))
    check("a sound in the tray is not the soundtrack", not (body or {}).get("audio"))

    # The picture goes; the prompt's <Picture 1> named it, so the hint flags it.
    page.locator('#video-pictures .video-picture[data-kind="picture"] [data-action=remove-picture]').click()
    page.wait_for_function(
        "() => document.querySelector('#video-picture-tray > .caption').textContent.includes('<Picture 1>')",
        timeout=8000,
    )
    check("a label whose entry went is flagged", "<Picture 1>" in tray(page)["hint"], tray(page)["hint"])

    # The sound's switch makes it the soundtrack, which the run sends in `audio` as a drive.
    page.locator('#video-pictures .video-picture[data-kind="audio"] [data-action=sound-to-drive]').click()
    state = tray(page)
    check(
        "the switch moves the sound to the soundtrack",
        state["drive"] == "rain.wav" and [e["kind"] for e in state["entries"]] == ["video", "video"],
        str(state["entries"]),
    )
    page.fill("#video-prompt", "<Video 1> in the rain.")
    body = submit(page, sent)
    audio = (body or {}).get("audio") or {}
    check(
        "the soundtrack goes as a drive",
        audio.get("role") == "drive" and audio.get("name") == "rain.wav",
        str({k: audio.get(k) for k in ("role", "name")}),
    )

    # A mode that takes no clips keeps them, marked, and holds the run.
    page.locator('label[for="video-mode-video_to_audio"]').click()
    page.wait_for_timeout(500)
    state = tray(page)
    check("a mode that takes no clips keeps them", len(state["entries"]) == 2, str(state["entries"]))
    check("each kept clip is marked unused", all(row["unused"] for row in state["rows"]), str(state["rows"]))
    page.locator('label[for="video-mode-generate"]').click()
    page.wait_for_timeout(500)
    check("back in Generate the clips are used again", not any(row["unused"] for row in tray(page)["rows"]))
    check("no page error (multimodal)", not errors, str(errors))
    page.close()


def check_model_switch(browser, files):
    """A switch to a model that takes no clips keeps them, says why, and holds the run until
    the person removes them."""
    page, _sent, errors = open_page(browser, record=True)
    add(page, files["walk.mp4"], count=1)
    add(page, files["a.png"], count=2)
    page.fill("#video-prompt", "A walk.")
    api("/api/v1/videos/backend", {"backend": "ltx_2_5"})
    page.wait_for_function("() => STUDIO.video.backend.id === 'ltx_2_5'", timeout=30000)
    page.wait_for_timeout(800)
    state = tray(page)
    check("the clip and picture stay after the switch", len(state["entries"]) == 2, str(state["entries"]))
    check("they are marked unused", all(row["unused"] for row in state["rows"]), str(state["rows"]))
    check("the run waits on them", state["disabled"] and "not used" in state["reason"], state["reason"])
    # A press that takes the focus off the prompt redraws the rewrite help above the tray and
    # moves the button under the pointer (a fault older than the tray), so the prompt lets go first.
    page.locator("#video-prompt").evaluate("(prompt) => prompt.blur()")
    page.wait_for_timeout(300)
    page.locator("[data-action=remove-unused-inputs]").click()
    page.wait_for_timeout(500)
    state = tray(page)
    check("one press removes every unused input", not state["entries"], str(state["entries"]))
    check("the run is free again", not state["disabled"], state["reason"])
    check("no page error (model switch)", not errors, str(errors))
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page.close()


def source_labels(page, expected, name):
    try:
        page.wait_for_function(
            """(expected) => JSON.stringify([...document.querySelectorAll('.video-source-labels .video-picture-label')]
              .map(b => b.textContent)) === JSON.stringify(expected)""",
            arg=expected,
            timeout=10000,
        )
        check(name, True, str(expected))
    except Exception:
        check(name, False, str(page.locator(".video-source-labels .video-picture-label").all_inner_texts()))


def check_source_sound(browser, files):
    """MiniMax H3 on MLX names an Edit source's sound <Audio 1> only when the source has sound.
    The page reads the clip and tells the plan, and the served plan names the labels."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    for clip, expected in (("silent.mp4", ["<Video 1>"]), ("walk.mp4", ["<Audio 1>", "<Video 1>"])):
        page, _sent, errors = open_page(browser)
        page.locator('label[for="video-mode-edit"]').click()
        page.wait_for_timeout(300)
        bodies = []

        def heard(request, bodies=bodies):
            if request.url.endswith("/videos/plan"):
                bodies.append(json.loads(request.post_data or "{}"))

        page.on("request", heard)
        page.locator("#video-media-upload").set_input_files([files[clip]])
        source_labels(page, expected, f"an Edit source {clip} is named {expected}")
        told = [body.get("source_has_audio") for body in bodies if "source_has_audio" in body]
        check(f"the plan is told whether {clip} has sound", told[-1:] == [clip == "walk.mp4"], str(told))
        check(f"no page error ({clip})", not errors, str(errors))
        page.close()


def check_full_tray(browser, files, folder):
    page, _, errors = open_page(browser)
    for i, name in enumerate(["a.png"] * 6 + ["silent.mp4", "rain.wav"] * 3):
        path = folder / ("Long location name 風景森林 " * 4 + str(i) + name)
        path.write_bytes(Path(files[name]).read_bytes())
        add(page, str(path), count=i + 1)
    page.wait_for_function("videoStudio.planLabels.size === 12 && !videoStudio.planError")
    preview = page.locator(".video-tray-video .video-tray-play").first
    preview.click()
    page.wait_for_function("videoStudio.trayPlayer?.currentTime > 0")
    assert page.evaluate("""() => {
      const v = videoStudio, player = v.trayPlayer;
      v.renderLabels();
      return player.isConnected && !player.paused && player === v.trayPlayer;
    }""")
    preview.click()
    expect(preview).to_have_attribute("aria-pressed", "false")
    for width in (970, 390, 280):
        page.set_viewport_size({"width": width, "height": 844})
        if width == 390:
            page.locator(".pane-switch [data-pane=controls]").click()
        rows = page.locator("#video-pictures .video-picture")
        expect(rows.first).to_be_visible()
        assert rows.evaluate_all("""rows => rows.length === 12 && rows.every(row => {
          const title = row.querySelector('.video-audio-name');
          return title.scrollWidth <= title.clientWidth + 1 && title.textContent === title.title
            && row.scrollWidth <= row.clientWidth + 1 && row.offsetHeight < 150
            && [...row.querySelectorAll('button')].every(b => b.offsetHeight >= 44);
        })"""), width
    check("12 mixed references fit at desktop and phone widths", not errors, str(errors))
    page.close()


def check_hidden_keyframes(browser, files):
    """H3 on CUDA hides keyframes from its vision tower beside pictures, so the plan names the
    picture <Picture 1> and the keyframes take no label."""
    page, _sent, errors = open_page(browser, record=True)
    add(page, files["a.png"], files["b.png"], count=2)
    page.locator("#video-pictures [data-action=picture-to-keyframe]").first.click()
    page.wait_for_timeout(300)
    wait_labels(page, [["<Picture 1>"]], "the picture beside a keyframe is <Picture 1>")
    shown = page.locator(".video-keyframe-labels:visible .video-picture-label").count()
    check("the keyframe takes no label beside a picture", shown == 0, str(shown))
    # Restore the Mac numbering, then switch to the CUDA plan. Only the listed picture
    # still has a name. The old keyframe token needs a warning even after a second plan.
    state = page.evaluate("""() => {
      const v = videoStudio, snapshot = v.inputSnapshot();
      const key = snapshot.imageReferences[0].id, picture = snapshot.tray[0].id;
      snapshot.planLabels = [[key,['<Picture 1>']], [picture,['<Picture 2>']]];
      v.restoreInputs(snapshot);
      const prompt = document.querySelector('#video-prompt');
      prompt.value = 'Move <Picture 2> past <Picture 1>';
      const order = {keyframes:[key],media:[picture]};
      const plan = [{kind:'picture',labels:['<Picture 1>']}];
      v.setPlanLabels(order, plan);
      v.setPlanLabels(order, plan);
      return [prompt.value,v.labelFlags];
    }""")
    assert state == ["Move <Picture 1> past <Picture 1>", ["<Picture 1>"]], state
    check("no page error (keyframes)", not errors, str(errors))
    page.close()


def check_keyframe_label_owners(browser, files):
    """Three stills added A, B, C land on frames 0, 72 and 36. The runtime packs timed stills
    by frame, so the middle still is <Picture 2>. A label taken from insertion order gives the
    middle still <Picture 3> and the last still <Picture 2>, so an instruction written against
    the visible label changes another still."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page, _sent, errors = open_page(browser, record=True)
    page.evaluate(
        """() => {
          const d = document.getElementById('video-duration');
          d.value = '73';
          d.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    add(page, files["a.png"], files["b.png"], count=2)
    page.locator("#video-media-upload").set_input_files([files["c.png"]])
    page.wait_for_function("() => videoStudio.trayEntries.length === 3", timeout=10000)
    for _ in range(3):
        page.locator("#video-pictures [data-action=picture-to-keyframe]").nth(0).click()
        page.wait_for_timeout(200)
    page.wait_for_function("() => videoStudio.imageReferences.length === 3", timeout=10000)
    page.wait_for_function("() => videoStudio.planLabels.size >= 3", timeout=8000)
    state = page.evaluate(
        """() => {
          const v = videoStudio;
          const labels = new Map(v.planLabels);
          const byFrame = [...v.imageReferences].sort((a, b) => a.frameIndex - b.frameIndex);
          return {
            held: v.imageReferences.map(r => [r.name, r.frameIndex]),
            shown: Object.fromEntries(v.imageReferences.map(r => [r.name, labels.get(r.id) || []])),
            expected: Object.fromEntries(byFrame.map((r, index) => [r.name, ['<Picture ' + (index + 1) + '>']])),
          };
        }"""
    )
    check(
        "each still keeps the frame its spread gave it",
        [frame for _, frame in state["held"]] == [0, 72, 36],
        str(state["held"]),
    )
    check("a keyframe label names the still the runtime numbers", state["shown"] == state["expected"], str(state))
    page.locator(".video-keyframe-labels .video-picture-label[aria-label*='c.png']").first.click()
    inserted = page.input_value("#video-prompt")
    check("naming the middle still inserts its runtime label", inserted == "<Picture 2>", inserted)
    check("no page error (keyframe owners)", not errors, str(errors))
    page.close()


def check_plan_before_submit(browser, files):
    """A reorder moves the labels. A press inside the plan's debounce would send the old label,
    which now names another still. The run waits for the plan it just asked for, then sends one
    request whose words name the still the person wrote them for."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    hold = {"next": False}
    fail = {"next": False}
    held = []
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        if fail["next"]:
            fail["next"] = False
            route.fulfill(status=500, content_type="application/json", body='{"error": "plan failed"}')
            return
        if hold["next"]:
            hold["next"] = False
            held.append((route, body))
            return
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page.route("**/api/v1/videos/plan", plan)
    page.route("**/video/operations", run)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    page.evaluate(
        """() => {
          const d = document.getElementById('video-duration');
          d.value = '73';
          d.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    add(page, files["a.png"], files["b.png"], count=2)
    page.locator("#video-media-upload").set_input_files([files["c.png"]])
    page.wait_for_function("() => videoStudio.trayEntries.length === 3", timeout=10000)
    for _ in range(3):
        page.locator("#video-pictures [data-action=picture-to-keyframe]").nth(0).click()
        page.wait_for_timeout(200)
    page.wait_for_function("() => videoStudio.imageReferences.length === 3", timeout=10000)
    page.wait_for_function("() => videoStudio.planLabels.size >= 3", timeout=8000)
    ids = page.evaluate("() => Object.fromEntries(videoStudio.imageReferences.map(r => [r.name, r.id]))")
    page.fill("#video-prompt", "Make <Picture 3> the sky.")
    # Hold the plan the reorder asks for, so the press lands inside the debounce.
    hold["next"] = True
    page.evaluate(
        """([cId, bId]) => {
          const v = document.getElementById('video-studio');
          v.assignReferenceFrame(cId, 71);
          v.assignReferenceFrame(bId, 36);
          v.assignReferenceFrame(cId, 72);
        }""",
        [ids["c.png"], ids["b.png"]],
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(900)
    check(
        "a press inside the plan's debounce waits for the plan", not operations and len(held) == 1, str(len(operations))
    )
    if held:
        route, body = held.pop()
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))
    for _ in range(60):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    check(
        "the run sends once, with the label moved to its still",
        len(operations) == 1 and sent.get("prompt") == "Make <Picture 2> the sky.",
        str(sent.get("prompt")),
    )
    # A failed plan leaves the labels stale. The press asks again, the retry answers, and the
    # run sends the label the retry moved. The prompt still names the still the person meant.
    page.wait_for_function("() => videoRunState === 'idle'", timeout=5000)
    fail["next"] = True
    page.evaluate(
        """([cId, bId]) => {
          const v = document.getElementById('video-studio');
          v.assignReferenceFrame(bId, 71);
          v.assignReferenceFrame(cId, 36);
          v.assignReferenceFrame(bId, 72);
        }""",
        [ids["c.png"], ids["b.png"]],
    )
    page.wait_for_function("() => videoPlanStale === true", timeout=8000)
    stale_text = page.locator("#video-go-sub").text_content() or ""
    check("a failed plan says the labels are not current", "labels are not current" in stale_text, stale_text)
    page.locator("#video-generate").click()
    for _ in range(80):
        if len(operations) == 2:
            break
        page.wait_for_timeout(100)
    retried = operations[1] if len(operations) > 1 else {}
    check(
        "the press retries the plan and sends the moved label",
        len(operations) == 2 and retried.get("prompt") == "Make <Picture 3> the sky.",
        str(retried.get("prompt")),
    )
    check("no page error (plan before submit)", not errors, str(errors))
    page.close()


def check_plan_held_past_wait(browser, files):
    """A reorder asks for a new plan. A press while that plan is held must wait, say it is
    waiting, and post nothing until the plan answers for the new order. The old code posted at
    3.05 s with the new order and the old prompt labels."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    hold = {"on": False}
    held = []
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        if hold["on"]:
            hold["on"] = False
            held.append((route, body))
            return
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page.route("**/api/v1/videos/plan", plan)
    page.route("**/video/operations", run)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    page.evaluate(
        """() => {
          const d = document.getElementById('video-duration');
          d.value = '73';
          d.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    page.fill("#video-prompt", "Make <Picture 1> the sky.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending", timeout=8000)
    hold["on"] = True
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    page.wait_for_function("() => videoPlanPending === true", timeout=5000)
    for _ in range(40):
        if held:
            break
        page.wait_for_timeout(50)
    check("the reorder asks the plan for the new order", len(held) == 1, str(len(held)))
    page.locator("#video-generate").click()
    # The press must still wait after the old 3 s bound, with the run button enabled for the
    # way out and the line saying how to take it. The old code posted at 3.05 s.
    page.wait_for_timeout(3500)
    waiting = page.evaluate(
        """() => ({pending: videoPlanPending, waiting: videoSubmitWaiting,
          disabled: document.getElementById('video-generate').disabled,
          sub: document.getElementById('video-go-sub').textContent})"""
    )
    locked = page.evaluate(
        """() => ({tabs: ['media-image-mode', 'media-video-mode', 'media-voice-mode', 'media-music-mode']
            .every((id) => document.getElementById(id).disabled),
          backend: document.getElementById('backend-toggle').disabled})"""
    )
    check(
        "a held plan keeps the press from posting, with a waiting state and a way out",
        not operations
        and waiting["pending"]
        and waiting["waiting"]
        and not waiting["disabled"]
        and "Press again to stop" in waiting["sub"]
        and locked["tabs"]
        and locked["backend"],
        str({"operations": len(operations), "state": waiting, "locked": locked}),
    )
    # A second press stops the wait and posts nothing. The route it abandoned stays unanswered.
    page.locator("#video-generate").click()
    page.wait_for_function("() => !videoSubmitWaiting && !videoPlanPending", timeout=5000)
    stopped = page.evaluate(
        """() => ({error: videoStudio.error, waiting: videoSubmitWaiting,
          pending: videoPlanPending, sub: document.getElementById('video-go-sub').textContent})"""
    )
    check(
        "a second press stops the wait and posts nothing",
        not operations and not stopped["waiting"] and not stopped["pending"] and not stopped["error"],
        str({"operations": len(operations), "state": stopped}),
    )
    held.clear()
    # The next press asks again. This time the plan answers, and the run sends the moved label.
    hold["on"] = True
    page.locator("#video-generate").click()
    page.wait_for_function("() => videoPlanPending === true", timeout=5000)
    for _ in range(40):
        if held:
            break
        page.wait_for_timeout(50)
    check("the stopped wait is asked again on the next press", len(held) == 1, str(len(held)))
    if held:
        route, body = held.pop()
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    check(
        "once the plan answers, the run sends the new order with the moved label",
        len(operations) == 1
        and sent.get("prompt") == "Make <Picture 2> the sky."
        and [p.get("name") for p in sent.get("pictures") or []] == ["b.png", "a.png"],
        str(
            {
                "count": len(operations),
                "prompt": sent.get("prompt"),
                "pictures": [p.get("name") for p in sent.get("pictures") or []],
            }
        ),
    )
    check("no page error (held plan)", not errors, str(errors))
    page.close()


def check_press_aborts_on_model_change(browser, files):
    """A model switch in another tab changes the form under a waiting press. The press must
    end without posting; the tabs and the model picker are disabled for a local switch."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    hold = {"on": False}

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        if hold["on"]:
            return  # The answer never comes; the switch must end the wait.
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    operations = []

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page, errors = record_page(browser, capabilities, plan=plan, run=run)
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    page.fill("#video-prompt", "Make <Picture 1> the sky.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending && videoPlanReady()", timeout=8000)
    hold["on"] = True
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    page.wait_for_function("() => videoPlanPending === true", timeout=5000)
    page.locator("#video-generate").click()
    page.wait_for_function("() => videoSubmitWaiting === true", timeout=3000)
    # Another tab switches the model. The press's form is no longer the form in front.
    page.evaluate("""() => { STUDIO.video.backend = {...STUDIO.video.backend, id: 'ltx_2_5'}; }""")
    page.wait_for_function("() => !videoSubmitWaiting", timeout=5000)
    state = page.evaluate(
        """() => ({waiting: videoSubmitWaiting, pending: videoPlanPending,
          stale: videoPlanStale, sub: document.getElementById('video-go-sub').textContent})"""
    )
    check(
        "a model switch ends the waiting press without posting",
        not operations and not state["waiting"] and state["stale"],
        str({"operations": len(operations), "state": state}),
    )
    check("no page error (model switch during wait)", not errors, str(errors))
    page.close()


def check_plan_request_timeout(browser, files):
    """A plan route that never answers must not hold every later press. The request gives up,
    the flag clears and the labels go stale, and a later press asks again and sends the run."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    hold = {"on": False}
    asked = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        asked.append(body)
        if hold["on"]:
            return  # MUTATION-style: this route never answers.
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    operations = []

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page, errors = record_page(browser, capabilities, plan=plan, run=run)
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    page.fill("#video-prompt", "Make <Picture 1> the sky.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending", timeout=8000)
    hold["on"] = True
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    page.wait_for_function("() => videoPlanPending === true", timeout=5000)
    page.locator("#video-generate").click()
    # The request bound is 15 s. Before it, the press waits; after it, the flag clears and the
    # labels are stale, so the next press can ask again.
    page.wait_for_function("() => !videoPlanPending && videoPlanStale && !videoSubmitWaiting", timeout=25000)
    timed = page.evaluate(
        """() => ({waiting: videoSubmitWaiting, pending: videoPlanPending, stale: videoPlanStale,
          sub: document.getElementById('video-go-sub').textContent})"""
    )
    check(
        "a stalled plan request clears its flag and goes stale instead of holding every press",
        not operations and not timed["waiting"] and not timed["pending"] and timed["stale"],
        str({"operations": len(operations), "state": timed}),
    )
    hold["on"] = False
    asked_before = len(asked)
    page.locator("#video-generate").click()
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    check(
        "a later press asks the plan again and sends the moved label",
        len(operations) == 1
        and sent.get("prompt") == "Make <Picture 2> the sky."
        and [p.get("name") for p in sent.get("pictures") or []] == ["b.png", "a.png"]
        and len(asked) > asked_before,
        str(
            {
                "count": len(operations),
                "prompt": sent.get("prompt"),
                "pictures": [p.get("name") for p in sent.get("pictures") or []],
                "asked": len(asked) - asked_before,
            }
        ),
    )
    check("no page error (plan timeout)", not errors, str(errors))
    page.close()


def check_order_guard_audio(browser, files):
    """The soundtrack read happens after requestPayload read the tray. With no label in the
    prompt, the guard after that read is the only one that can catch a move during it; the run
    must rebuild in the new order."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page, errors = record_page(browser, capabilities, plan=plan, run=run)
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    page.fill("#video-prompt", "Make it daytime.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending && videoPlanReady()", timeout=8000)
    page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const original = v.audioPayload.bind(v);
          v.audioPayload = async (...args) => {
            await new Promise((r) => setTimeout(r, 1200));
            return original(...args);
          };
        }"""
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(250)
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    check(
        "a move during the soundtrack read rebuilds the body in the new order",
        len(operations) == 1 and [p.get("name") for p in sent.get("pictures") or []] == ["b.png", "a.png"],
        str(
            {
                "count": len(operations),
                "prompt": sent.get("prompt"),
                "pictures": [p.get("name") for p in sent.get("pictures") or []],
            }
        ),
    )
    check("no page error (order guard audio)", not errors, str(errors))
    page.close()


def check_order_guard_listed(browser, files):
    """The listed references are read last. With no label in the prompt, the guard after that
    read is the only one that can catch a move during it; the run must rebuild in the new
    order rather than send the order the read captured."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page, errors = record_page(browser, capabilities, plan=plan, run=run)
    add(page, files["a.png"], files["b.png"], count=2)
    add(page, files["walk.mp4"], count=3)
    page.wait_for_function("() => videoStudio.planLabels.size === 3", timeout=8000)
    page.fill("#video-prompt", "Make it daytime.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending && videoPlanReady()", timeout=8000)
    page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const original = v.listedReferences.bind(v);
          // The read captures its order first and settles slowly, as a slow byte read does.
          v.listedReferences = async (...args) => {
            const result = await original(...args);
            await new Promise((r) => setTimeout(r, 1200));
            return result;
          };
        }"""
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(250)
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    listed = [entry.get("name") for entry in sent.get("references") or []]
    check(
        "a move during the listed read rebuilds the body in the new order",
        len(operations) == 1 and listed == ["b.png", "a.png", "walk.mp4"],
        str({"count": len(operations), "prompt": sent.get("prompt"), "references": listed}),
    )
    check("no page error (order guard listed)", not errors, str(errors))
    page.close()


def check_order_guard_source(browser, files):
    """A source run reads its clip bytes after the old code posted. A source change during that
    read must rebuild the body with the new clip, not post the old bytes and geometry."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page, errors = record_page(browser, capabilities, plan=plan, run=run)
    page.locator('label[for="video-mode-extend"]').click()
    page.wait_for_timeout(300)
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_function("() => videoStudio.clips.some((one) => one.kind === 'source')", timeout=10000)
    # The source's sound fact arrives asynchronously and is part of its identity. Let it land,
    # or its change alone would rebuild and hide the move under test.
    page.wait_for_function(
        "() => { const c = videoStudio.clips.find((one) => one.id === videoStudio.editTargetId);"
        " return c && c.hasAudio !== undefined; }",
        timeout=8000,
    )
    page.fill("#video-prompt", "Continue the shot.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending", timeout=8000)
    page.evaluate(
        """() => {
          const real = window.fetch;
          window.fetch = async (url, ...rest) => {
            if (String(url).startsWith('blob:')) await new Promise((r) => setTimeout(r, 1200));
            return real(url, ...rest);
          };
        }"""
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(250)
    page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const first = v.clips.find((one) => one.id === v.editTargetId);
          const second = {...first, id: 'source-second', name: 'second', width: 288, height: 512, duration: 2};
          v.clips = v.clips.concat(second);
          v.editTargetId = second.id;
          v.announceSelection();
        }"""
    )
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    source = sent.get("source") or {}
    check(
        "a source change during the source read rebuilds the body with the new clip",
        len(operations) == 1 and str(source.get("name", "")).startswith("second"),
        str({"count": len(operations), "source": source.get("name")}),
    )
    check("no page error (order guard source)", not errors, str(errors))
    page.close()


def check_order_key_identity(browser, files):
    """The plan's order key carries the source identity and each clip's sound flag, so a form
    whose source or sound changed is not served by an answer for the old form."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page, errors = record_page(browser, capabilities)
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    key = page.evaluate("() => videoPlanOrderKey()")
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    moved = page.evaluate("() => videoPlanOrderKey()")
    check("the order key changes when the tray order moves", key != moved)
    page.locator('label[for="video-mode-edit"]').click()
    page.wait_for_timeout(300)
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_function("() => videoStudio.clips.some((one) => one.kind === 'source')", timeout=10000)
    first = page.evaluate("() => videoPlanOrderKey()")
    page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const first = v.clips.find((one) => one.id === v.editTargetId);
          const second = {...first, id: 'key-second', width: 288, height: 512};
          v.clips = v.clips.concat(second);
          v.editTargetId = second.id;
          v.announceSelection();
        }"""
    )
    second = page.evaluate("() => videoPlanOrderKey()")
    check("the order key changes when the source clip changes", first != second, f"{first[:80]} -> {second[:80]}")
    page.locator('label[for="video-mode-generate"]').click()
    page.wait_for_timeout(300)
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_function("() => videoStudio.trayEntries.some((one) => one.kind === 'video')", timeout=10000)
    before = page.evaluate("() => videoPlanOrderKey()")
    page.evaluate("""() => { const v = document.getElementById('video-studio');
        v.toggleTraySound(v.trayEntries.find((one) => one.kind === 'video').id); }""")
    after = page.evaluate("() => videoPlanOrderKey()")
    check("the order key changes when a clip's sound switch changes", before != after)
    check("no page error (order key identity)", not errors, str(errors))
    page.close()


def check_media_cap_boundaries(browser):
    """The caps compare in decoded bytes at the boundary: equal passes, one byte over refuses.
    The budget sums the items the run sends, and checks the source clip and the drive track."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page, errors = record_page(browser, capabilities)
    result = page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const mb = 1024 * 1024;
          const size = (bytes, name) => ({name, size: bytes, file: {size: bytes}, kind: 'video'});
          v.maxAudioMegabytes = 1;
          v.maxClipMegabytes = 1;
          v.maxMediaMegabytes = 2;
          v.budgetsMedia = true;
          v.needsClip = false;
          v.takesClip = false;
          v.driveKind = {kind: 'audio', role: 'drive'};
          v.trayKinds = {video: {kind: 'video'}, audio: null, picture: null};
          v.trayEntries = [];
          v.imageReferences = [];
          v.audio = null;
          v.driveUnused = () => '';
          v.slotSound = () => null;
          const exact = {name: 'exact.wav', size: mb, file: {size: mb}};
          const over = {name: 'over.wav', size: mb + 1, file: {size: mb + 1}};
          v.audio = exact;
          const audioExact = v.mediaSizeBlock();
          v.audio = over;
          const audioOver = v.mediaSizeBlock();
          v.audio = null;
          v.takesClip = true;
          v.clips = [size(mb, 'exact.mp4')];
          v.editTargetId = v.clips[0].id;
          const clipExact = v.mediaSizeBlock();
          v.clips = [size(mb + 1, 'over.mp4')];
          v.editTargetId = v.clips[0].id;
          const clipOver = v.mediaSizeBlock();
          v.takesClip = false;
          const clipIgnored = v.mediaSizeBlock();
          // The budget is the limit under test here, so the per-item clip cap is lifted.
          v.maxClipMegabytes = 4;
          v.trayEntries = [size(mb, 'a.mp4'), size(mb, 'b.mp4')];
          const sumExact = v.mediaSizeBlock();
          v.trayEntries = [size(mb, 'a.mp4'), size(mb + 1, 'b.mp4')];
          const sumOver = v.mediaSizeBlock();
          return {audioExact, audioOver, clipExact, clipOver, clipIgnored, sumExact, sumOver};
        }"""
    )
    check(
        "the audio cap passes at its bound and refuses one byte over",
        result["audioExact"] == "" and "larger than 1 MB" in result["audioOver"],
        str(result),
    )
    check(
        "the clip cap passes at its bound and refuses one byte over",
        result["clipExact"] == "" and "larger than 1 MB" in result["clipOver"],
        str(result),
    )
    check(
        "a clip the mode does not send is not refused",
        result["clipIgnored"] == "",
        str(result),
    )
    check(
        "the media budget sums the items the run sends and refuses one byte over",
        result["sumExact"] == "" and "add up to more than 2 MB" in result["sumOver"],
        str(result),
    )
    # A base64 still decodes to three quarters of each group less its padding. The old page
    # rounded the product down, which read up to two bytes over and refused a run on the budget.
    still = base64.b64encode(b"x" * (1024 * 1024 - 3)).decode("ascii")
    exact = page.evaluate(
        """(b64) => {
          const v = document.getElementById('video-studio');
          v.trayEntries = [];
          v.audio = null;
          v.clips = [];
          v.editTargetId = null;
          v.needsClip = false;
          v.takesClip = false;
          v.budgetsMedia = true;
          v.maxReferences = 1;
          v.maxMediaMegabytes = 1048573.5 / 1048576;
          v.imageReferences = [{id: 'still', base64: b64, frameIndex: 0}];
          return v.mediaSizeBlock();
        }""",
        still,
    )
    check("a base64 still exactly on the budget is not refused", exact == "", exact)
    check("no page error (media boundaries)", not errors, str(errors))
    page.close()


def check_media_caps_hidden(browser, files):
    """The pages' caps look at what the run sends. An edit's hidden legacy track and a
    generate form's leftover target clip are not in the body, so neither is refused."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page, errors = record_page(browser, capabilities)
    page.locator('label[for="video-mode-edit"]').click()
    page.wait_for_timeout(300)
    hidden = page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const mb = 1024 * 1024;
          v.maxAudioMegabytes = 1;
          v.maxClipMegabytes = 1;
          v.maxMediaMegabytes = 1;
          v.budgetsMedia = false;
          v.audio = {name: 'legacy.wav', size: 40 * mb, file: {size: 40 * mb}};
          return {needsClip: v.needsClip, block: v.mediaSizeBlock()};
        }"""
    )
    check(
        "an edit with a hidden legacy oversized track is not refused",
        hidden["needsClip"] and hidden["block"] == "",
        str(hidden),
    )
    page.locator('label[for="video-mode-generate"]').click()
    page.wait_for_timeout(300)
    leftover = page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          const mb = 1024 * 1024;
          v.maxClipMegabytes = 1;
          v.maxMediaMegabytes = 1;
          v.budgetsMedia = true;
          v.trayEntries = [];
          v.imageReferences = [];
          v.audio = null;
          v.clips = v.clips.concat({id: 'legacy-target', kind: 'source', name: 'legacy.mp4',
            size: 40 * mb, file: {size: 40 * mb}});
          v.editTargetId = 'legacy-target';
          return {takesClip: v.takesClip, block: v.mediaSizeBlock()};
        }"""
    )
    check(
        "a generate form with a leftover over-cap target clip is not refused",
        not leftover["takesClip"] and leftover["block"] == "",
        str(leftover),
    )
    check("no page error (hidden media)", not errors, str(errors))
    page.close()


def check_reorder_during_settle(browser, files):
    """The tray stays live while the press awaits the older-result check. A move in that
    window must reach the run with the labels the plan moves for it, not the labels it had at
    the press. The old code posted the new order with the old prompt."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    operations = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    def run(route):
        operations.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held by the check"}))

    page.route("**/api/v1/videos/plan", plan)
    page.route("**/video/operations", run)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    add(page, files["a.png"], files["b.png"], count=2)
    page.wait_for_function("() => videoStudio.planLabels.size === 2", timeout=8000)
    page.fill("#video-prompt", "Make <Picture 1> the sky.")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !videoPlanPending", timeout=8000)
    # Model a slow expired-result fetch: the tray is live for its whole length.
    page.evaluate(
        """() => {
          const v = document.getElementById('video-studio');
          v.settleResults = async () => {
            await new Promise((resolve) => setTimeout(resolve, 1500));
            return false;
          };
        }"""
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(250)
    page.evaluate(
        "() => { const v = document.getElementById('video-studio'); v.moveTrayEntry(v.trayEntries[0].id, 1); }"
    )
    for _ in range(80):
        if operations:
            break
        page.wait_for_timeout(100)
    sent = operations[0] if operations else {}
    state = tray(page)
    check(
        "a move during the result check keeps the new order and moves the label",
        len(operations) == 1
        and sent.get("prompt") == "Make <Picture 2> the sky."
        and [p.get("name") for p in sent.get("pictures") or []] == ["b.png", "a.png"]
        and [entry["name"] for entry in state["entries"]] == ["b.png", "a.png"]
        and labels(page) == [["<Picture 1>"], ["<Picture 2>"]],
        str(
            {
                "count": len(operations),
                "prompt": sent.get("prompt"),
                "pictures": [p.get("name") for p in sent.get("pictures") or []],
                "labels": labels(page),
            }
        ),
    )
    check("no page error (reorder during settle)", not errors, str(errors))
    page.close()


def check_media_size_caps(browser, files, folder):
    """The page reads the model's advertised caps. A track past the audio cap and a source
    clip past the clip cap are refused before the upload, and a run past the media budget says
    so before the press. The old page read none of the three."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    big = folder / "too-big.wav"
    if not big.exists():
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=405", "-ac", "1", str(big))
    check(
        "the check track is past the record's audio cap",
        big.stat().st_size > capabilities.max_audio_megabytes * 1024 * 1024,
        f"{big.stat().st_size} bytes",
    )
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route(
        "**/video/operations",
        lambda route: route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "held"})),
    )
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    add(page, files["a.png"], count=1)
    # The picture's read clears `importingImage` before its intake clears the error. Let the
    # intake finish, or its clear wipes the track's refusal.
    page.wait_for_function("() => !videoStudio.importingImage", timeout=5000)
    page.wait_for_timeout(500)
    page.locator("#video-media-upload").set_input_files([str(big)])
    page.wait_for_timeout(800)
    state = page.evaluate(
        "() => ({error: videoStudio.error, tray: videoStudio.trayEntries.length, audio: Boolean(videoStudio.audio)})"
    )
    cap = f"{capabilities.max_audio_megabytes:g}"
    check(
        "a track past the audio cap is refused before upload, and the cap is the record's",
        state["tray"] == 1 and not state["audio"] and f"larger than {cap} MB" in state["error"],
        str(state),
    )
    # The budget is the record's too: lower it on the page's copy and the button says why.
    page.evaluate(
        """() => {
          STUDIO.video.capabilities = {...STUDIO.video.capabilities, max_media_megabytes: 0.0001};
          videoStudio.setModelCapabilities(STUDIO.video.capabilities);
          syncVideoGenerateButton();
        }"""
    )
    budget = page.evaluate(
        """() => ({block: videoStudio.mediaSizeBlock(),
          sub: document.getElementById('video-go-sub').textContent})"""
    )
    check(
        "a run past the media budget says so before the press",
        "add up to more than 0.0001 MB" in budget["block"] and "add up to more than 0.0001 MB" in budget["sub"],
        str(budget),
    )
    # The clip cap is the record's as well, on the source door an edit uses.
    page.evaluate(
        """() => {
          STUDIO.video.capabilities = {...STUDIO.video.capabilities,
            max_clip_megabytes: 0.001, max_media_megabytes: 64};
          videoStudio.setModelCapabilities(STUDIO.video.capabilities);
        }"""
    )
    page.locator('label[for="video-mode-edit"]').click()
    page.wait_for_timeout(300)
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_timeout(800)
    clip = page.evaluate(
        "() => ({error: videoStudio.error, sources: videoStudio.clips.filter((one) => one.kind === 'source').length})"
    )
    check(
        "a source clip past the clip cap is refused before upload",
        clip["sources"] == 0 and "larger than 0.001 MB" in clip["error"],
        str(clip),
    )
    check("no page error (media caps)", not errors, str(errors))
    page.close()


def check_stale_plan_is_dropped(browser, files):
    """Two plans are in flight for different forms. The newer answer must own the labels and
    the figure, even when the older answer arrives last."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    capabilities = multimodal_capabilities()
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    hold = {"next": 0}
    held = []

    def plan(route):
        body = json.loads(route.request.post_data or "{}")
        if hold["next"] > 0:
            hold["next"] -= 1
            held.append((route, body))
            return
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))

    page.route("**/api/v1/videos/plan", plan)
    page.goto(BASE + "/old?lang=en")
    page.evaluate("() => document.getElementById('media-video-mode').click()")
    page.wait_for_function(
        "() => document.getElementById('video-studio')?.setPictureRules && typeof STUDIO !== 'undefined' && STUDIO.video"
    )
    page.evaluate(
        """(record) => {
          STUDIO.video.capabilities = record;
          applyVideoCapabilities();
          videoStudio.setModelCapabilities(record);
          syncVideoMode();
        }""",
        record_json(capabilities),
    )
    page.evaluate(
        """() => {
          const d = document.getElementById('video-duration');
          d.value = '73';
          d.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    add(page, files["a.png"], count=1)
    page.locator("#video-pictures [data-action=picture-to-keyframe]").first.click()
    page.wait_for_function("() => videoStudio.imageReferences.length === 1", timeout=10000)
    page.wait_for_function("() => videoStudio.planLabels.size === 1", timeout=8000)
    hold["next"] = 2
    page.evaluate(
        """() => {
          const d = document.getElementById('video-duration');
          d.value = '121';
          d.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    page.wait_for_timeout(700)
    add(page, files["b.png"], count=1)
    page.locator("#video-pictures [data-action=picture-to-keyframe]").first.click()
    page.wait_for_function("() => videoStudio.imageReferences.length === 2", timeout=10000)
    page.wait_for_timeout(700)
    check("both forms asked the plan", len(held) == 2, str(len(held)))
    for route, body in reversed(held):  # the newer answer lands first
        status, document = plan_answer(body, capabilities)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(document))
    page.wait_for_timeout(500)
    state = page.evaluate(
        """() => ({
          labels: videoStudio.planLabels.size,
          buttons: document.querySelectorAll('.video-keyframe-labels .video-picture-label').length,
        })"""
    )
    check(
        "the newer plan owns both labels after the older one lands",
        state["labels"] == 2 and state["buttons"] == 2,
        str(state),
    )
    check("no page error (stale plan)", not errors, str(errors))
    page.close()


def served_kinds(mode_id):
    """The reference kinds the served MiniMax H3 record declares on one mode."""
    with urllib.request.urlopen(BASE + "/api/v1/state", timeout=30) as answer:
        modes = json.load(answer)["studio"]["video"]["capabilities"]["modes"]
    mode = next((one for one in modes if one["id"] == mode_id), {"references": []})
    return {kind["kind"] for kind in mode.get("references") or []}


skipped = []


def needs_clips(mode_id, name):
    """Whether the served record takes reference clips on this mode. Until h3c/mlx reaches main,
    MLX H3 declares none, and the check says so instead of passing."""
    if "video" in served_kinds(mode_id):
        return True
    print(f"SKIP {name}: the served MLX H3 {mode_id} declares no reference clips", flush=True)
    skipped.append(name)
    return False


def reads_results(name):
    """Whether the served studio reads earlier results by id and keeps a run's `references`
    record. Until h3c/reuse reaches main it does neither, and the check says so instead of
    passing."""
    with urllib.request.urlopen(BASE + "/api/v1/openapi.json", timeout=30) as answer:
        if b'"result_id"' in answer.read():
            return True
    print(f"SKIP {name}: the served studio reads no earlier result by id", flush=True)
    skipped.append(name)
    return False


def check_edit_extras(browser, files):
    """MiniMax H3 on MLX Edit as the stub serves it: the first clip is the source, in the Source
    panel; a second clip and a picture join the tray as references, and never the source."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    if not needs_clips("edit", "edit extras"):
        return
    page, sent, errors = open_page(browser)
    page.locator('label[for="video-mode-edit"]').click()
    page.wait_for_timeout(300)
    page.locator("#video-media-upload").set_input_files([files["walk.mp4"]])
    page.wait_for_function("() => videoStudio.editTargetId !== null && videoStudio.editTargetId !== ''")
    # A test can hand the input any file, so the chooser's own filter is read: a person picks
    # through it, and it has to offer every kind the tray takes beside the source.
    offered = page.locator("#video-media-upload").get_attribute("accept").split(",")
    check(
        "with its source in, Edit's chooser offers a clip, a picture and a sound",
        all(kind in offered for kind in (".mp4", ".png", ".wav")),
        ",".join(offered),
    )
    page.locator("#video-media-upload").set_input_files([files["silent.mp4"]])
    page.wait_for_function("() => videoStudio.trayEntries.length === 1", timeout=10000)
    page.locator("#video-media-upload").set_input_files([files["a.png"]])
    page.wait_for_function("() => videoStudio.trayEntries.length === 2", timeout=10000)
    kinds = page.evaluate("() => videoStudio.trayEntries.map(e => e.kind)")
    check("an Edit's extra clip and picture join the tray", kinds == ["video", "picture"], str(kinds))
    source_labels(page, ["<Audio 1>", "<Video 1>"], "the source keeps the first labels")
    wait_labels(page, [["<Video 2>"], ["<Picture 1>"]], "the extras number after the source")
    page.fill("#video-prompt", "Put <Picture 1> into <Video 1> as in <Video 2>.")
    body = submit(page, sent) or {}
    listed = [e.get("kind") for e in body.get("references") or [] if e.get("kind")]
    check(
        "the run sends the source apart and the extras in order",
        bool(body.get("source")) and listed == ["video", "picture"],
        str({"source": bool(body.get("source")), "listed": listed}),
    )
    check("no page error (edit)", not errors, str(errors))
    page.close()


def check_gallery_doors(browser, files):
    """The Gallery's doors into the tray, on MiniMax H3 on MLX as the stub serves it: a finished
    clip goes in as a reference clip by its operation id, a voice take as the role its Generate
    does not take by default, and an image as a picture."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    if not needs_clips("generate", "gallery doors"):
        return
    page, sent, errors = open_page(browser)
    plans = []

    def heard(request, plans=plans):
        if request.url.endswith("/videos/plan"):
            plans.append(json.loads(request.post_data or "{}"))

    page.on("request", heard)
    clip = base64.b64encode(Path(files["walk.mp4"]).read_bytes()).decode("ascii")
    page.evaluate(
        """async (data) => {
          const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
          await videoStudio.addGeneratedClip(new Blob([bytes], {type: 'video/mp4'}),
            {operationId: 'op-gallery', duration: 3, prompt: 'A walk.', backend: 'minimax_h3'});
        }""",
        clip,
    )
    page.locator("[data-action=toggle-output-menu]").click()
    door = page.locator("#video-output-menu").get_by_role("menuitem", name="Use as video reference", exact=True)
    check("a finished clip offers Use as video reference", door.count() == 1)
    door.click()
    page.wait_for_function("() => videoStudio.trayEntries.some(e => e.kind === 'video')")
    entry = page.evaluate("() => videoStudio.trayEntries.map(e => ({kind: e.kind, resultId: e.resultId}))")
    check(
        "the clip joins the tray by its operation id",
        entry == [{"kind": "video", "resultId": "op-gallery"}],
        str(entry),
    )
    page.fill("#video-prompt", "<Video 1> walks on.")
    wait_labels(page, [["<Video 1>"]], "the reused clip takes the plan's label")
    planned = [e for body in plans for e in body.get("references") or [] if e.get("kind") == "video"]
    check(
        "the plan names the result, with no bytes",
        bool(planned)
        and planned[-1].get("result_id") == "op-gallery"
        and "bytes" not in planned[-1]
        and "data" not in planned[-1],
        str(planned[-1:]),
    )
    body = submit(page, sent) or {}
    listed = [e for e in body.get("references") or [] if e.get("kind") == "video"]
    check(
        "the run names the result and carries no bytes or name",
        listed == [{"kind": "video", "result_id": "op-gallery", "with_sound": False}],
        str(listed),
    )
    role = page.evaluate("() => videoAudioRole()")
    # A dropped track is a reference on both machines (D3), so the other door is the soundtrack.
    check("a model that takes a track in two roles offers the other one", role == "drive", role)
    check("an image can go in as a picture here", page.evaluate("() => videoTakesPictures()") is True)
    check("no page error (gallery)", not errors, str(errors))
    page.close()

    # A voice take, through its own menu.
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    voice = context.new_page()
    voice_errors = []
    voice.on("pageerror", lambda error: voice_errors.append(str(error)))
    context.request.post(BASE + "/api/v1/voice/backend", data={"backend": "auk_base"})
    voice.goto(BASE + "/old?workspace=voice&lang=en")
    voice.wait_for_function("document.getElementById('voice-studio').capabilities.modes.length === 3")
    choose_voice_profile(voice)
    voice.locator("#voice-text").fill("A take for the tray.")
    voice.locator("#voice-generate").click()
    voice.wait_for_function(
        "document.getElementById('voice-studio').takesCount === 1 && !document.getElementById('voice-studio').locked"
    )
    voice.wait_for_function("document.getElementById('voice-audio-preview').duration > .3")
    voice.locator("#voice-track-toggle").click()
    other = voice.locator("#voice-selected-video-role")
    check(
        "the voice menu offers the other role by name",
        other.count() == 1 and other.inner_text() == "Use as soundtrack in Video",
        other.all_inner_texts(),
    )
    other.click()
    voice.wait_for_function("() => document.getElementById('media-video-mode').getAttribute('aria-pressed') === 'true'")
    voice.wait_for_function("() => Boolean(videoStudio.audio)", timeout=10000)
    held = voice.evaluate("() => ({drive: Boolean(videoStudio.audio), sounds: videoStudio.trayEntries.length})")
    check("the take lands in the soundtrack, not the tray", held == {"drive": True, "sounds": 0}, str(held))
    check("no page error (voice)", not voice_errors, str(voice_errors))
    context.close()

    # A song, through its own menu. The stub marks a song a stub, which offers no send, so the
    # metadata says otherwise, as verify_music.py does.
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    music = context.new_page()
    music_errors = []
    music.on("pageerror", lambda error: music_errors.append(str(error)))

    def real_song(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "stub": False})

    music.route("**/operations/*/metadata", real_song)
    music.goto(BASE + "/old?workspace=music&lang=en")
    music.locator("#music-style").fill("English, warm piano pop, 88 BPM")
    music.locator("#music-generate").click()
    music.locator(".music-song").first.wait_for(timeout=60000)
    door = music.locator(".music-output-details [data-music-send-role=drive]")
    door.wait_for(state="attached", timeout=10000)
    check(
        "the music menu offers the other role by name",
        door.inner_text() == "Use as soundtrack in Video",
        door.inner_text(),
    )
    door.evaluate("(button) => button.click()")
    music.wait_for_function("() => Boolean(videoStudio.audio)", timeout=10000)
    check("the song lands in the soundtrack", music.evaluate("() => videoStudio.trayEntries.length") == 0)
    check("no page error (music)", not music_errors, str(music_errors))
    context.close()

    # An image result, through the stage's More menu.
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    image = context.new_page()
    image_errors = []
    image.on("pageerror", lambda error: image_errors.append(str(error)))
    image.goto(BASE + "/old?lang=en")
    image.locator("#prompt").fill("A blue ceramic cup on a table")
    image.locator("#go").click()
    # The stage draws its menu again when the run settles, so the press waits for that.
    image.locator("#go[data-state='busy']").wait_for(state="visible", timeout=30000)
    image.locator("#go[data-state='idle']").wait_for(state="visible", timeout=60000)
    image.get_by_role("button", name="More actions", exact=True).wait_for(timeout=60000)
    image.get_by_role("button", name="More actions", exact=True).click()
    picture_door = image.get_by_role("menuitem", name="Use as picture in Video", exact=True)
    keyframe_door = image.get_by_role("menuitem", name="Use as video reference", exact=True)
    check(
        "the image menu offers a picture door beside the keyframe door",
        picture_door.count() == 1 and keyframe_door.count() == 1,
    )
    picture_door.click()
    image.wait_for_function("() => videoStudio.pictures.length === 1", timeout=10000)
    check("the image lands as a picture", image.evaluate("() => videoStudio.imageReferences.length") == 0)
    check("no page error (image)", not image_errors, str(image_errors))
    context.close()


def check_heading(browser, files):
    """Every track slot reads Soundtrack, including modes with no audio references."""
    heading = "() => document.querySelector('#video-audio-tray .video-audio-head').innerText"
    api("/api/v1/videos/backend", {"backend": "ltx_2_5"})
    page, _sent, errors = open_page(browser)
    page.locator("#video-media-upload").set_input_files([files["rain.wav"]])
    page.wait_for_function("() => Boolean(videoStudio.audio)")
    shown = page.evaluate(heading)
    check(
        "LTX shows Soundtrack and its hint",
        shown == "Soundtrack\nUse this audio, trimmed to the selected duration",
        shown,
    )
    check("no page error (LTX heading)", not errors, str(errors))
    page.close()
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page, _sent, errors = open_page(browser, record=True)
    # The patched record reads a sound as a reference by default, so the sound's own switch
    # moves it to the slot.
    page.locator("#video-media-upload").set_input_files([files["beat.wav"]])
    page.wait_for_function("() => videoStudio.trayEntries.some(e => e.kind === 'audio')")
    page.locator("[data-action=sound-to-drive]").click()
    page.wait_for_function("() => Boolean(videoStudio.audio)")
    shown = page.evaluate(heading)
    check("a mode with audio references names the slot Soundtrack", shown.startswith("Soundtrack\n"), shown)
    page.close()


def operation(body):
    """Start an operation, wait for it, and return its document."""
    request = urllib.request.Request(
        BASE + "/api/v1/operations", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=60) as answer:
        started = json.load(answer)
    for _ in range(240):
        with urllib.request.urlopen(BASE + "/api/v1/operations/" + started["id"], timeout=30) as answer:
            document = json.load(answer)
        if document.get("status") in ("succeeded", "failed", "cancelled"):
            return document
        time.sleep(0.5)
    return document


def check_restore(browser, files):
    """A finished run's record brings its media back: a keyframe, a picture and a soundtrack it
    named by result come back by their ids, the next run names them the same way, and an upload,
    whose bytes the studio never keeps, is counted as left out."""
    if not reads_results("restore"):
        return
    image = operation({"kind": "image", "prompt": "A red teapot."})
    batch = operation({"kind": "image", "prompt": "A blue cup.", "items": [{"seed": 1}, {"seed": 2}]})
    voice = operation(
        {
            "kind": "voice",
            "backend": "auk_base",
            "mode": "design",
            "text": "A short line for the clip.",
            "voice": "A calm, clear voice.",
            "seconds": 0,
            "convert": "off",
            "seed": 7,
        }
    )
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    upload = base64.b64encode(Path(files["b.png"]).read_bytes()).decode("ascii")
    run = operation(
        {
            "kind": "video",
            "backend": "minimax_h3",
            "mode": "generate",
            "prompt": "<Picture 1> walks to <Picture 2>.",
            "width": 512,
            "height": 288,
            "num_frames": 73,
            "frame_rate": 24,
            "references": [
                # A frame away from the first proves the record's frame holds. MLX H3 fixes strength at 1.
                {"result_id": image["id"], "frame_index": 24, "strength": 1.0},
                {"kind": "picture", "result_id": batch["id"], "item": 2},
                {"kind": "picture", "name": "b.png", "image": upload},
            ],
            "audio": {"result_id": voice["id"], "role": "drive", "start_seconds": 0.5},
        }
    )
    record = run.get("references") or []
    check("the run keeps a record of its media", len(record) == 4, json.dumps(record)[:300])
    page, sent, errors = open_page(browser)
    page.wait_for_function(
        "id => videoStudio.clips.some(c => c.metadata?.operationId === id)", arg=run["id"], timeout=20000
    )
    kept = page.evaluate(
        "id => videoStudio.clips.find(c => c.metadata.operationId === id).metadata.keptMedia", run["id"]
    )
    check("the page marks a run it takes in as keeping a record", kept is True, str(kept))
    page.evaluate("id => videoStudio.selectClip?.('video-operation-' + id)", run["id"])
    page.evaluate(
        """data => videoStudio.addPicture({id: 'held', name: 'held.png', src: 'data:image/png;base64,' + data,
          base64: data})""",
        upload,
    )
    page.wait_for_function("() => videoStudio.pictures.length === 1")
    page.locator("[data-action=toggle-output-menu]").click()
    page.locator("#video-output-menu").get_by_role("menuitem", name="Use this run's media again").click()
    page.wait_for_function(
        "() => videoStudio.imageReferences.length === 1 && videoStudio.pictures.length === 1", timeout=15000
    )
    page.wait_for_function("() => Boolean(videoStudio.audio)", timeout=15000)
    held = page.evaluate(
        """() => ({keyframe: videoStudio.imageReferences.map(r => [r.resultId, r.frameIndex, r.strength]),
          picture: videoStudio.pictures.map(p => [p.resultId, p.item]), drive: [videoStudio.audio.resultId, videoStudio.audioStart],
          error: videoStudio.error})"""
    )
    check(
        "the run's results come back by their ids, in place of the form's own",
        held["keyframe"] == [[image["id"], 24, 1]]
        and held["picture"] == [[batch["id"], 2]]
        and held["drive"] == [voice["id"], 0.5],
        str(held),
    )
    check(
        "the message names what the run's media replaced, then the upload left out",
        held["error"].startswith("This run's media replaced the 1 input the form held. 1 medium could not come back"),
        held["error"],
    )
    page.fill("#video-prompt", "<Picture 1> walks again.")
    body = submit(page, sent) or {}
    keyframes = [e for e in body.get("references") or [] if "frame_index" in e]
    pictures = [
        e
        for e in (body.get("pictures") or []) + (body.get("references") or [])
        if e.get("kind") == "picture" or ("frame_index" not in e and "kind" not in e)
    ]
    audio = body.get("audio") or {}
    check(
        "the next run names them by result, with no bytes",
        [(set(e), e.get("frame_index"), e.get("strength")) for e in keyframes]
        == [({"result_id", "frame_index", "strength"}, 24, 1)]
        and [(e.get("result_id"), e.get("item")) for e in pictures] == [(batch["id"], 2)]
        and "image" not in pictures[0]
        and audio.get("result_id") == voice["id"]
        and "data" not in audio
        and audio.get("start_seconds") == 0.5,
        json.dumps({"keyframes": keyframes, "pictures": pictures, "audio": audio})[:400],
    )
    check("no page error (restore)", not errors, str(errors))
    page.close()
    check_restore_chain(browser, files, run["id"])
    check_restore_kept(browser, files, run["id"])
    check_expired_result(browser, files)
    check_restore_clips(browser, files, run["id"])


def gallery_clip(page, files, operation_id, minutes_ago, kept, name="walk.mp4"):
    """Put a studio clip in the Gallery, made some minutes ago, whose run kept a record or not."""
    clip = base64.b64encode(Path(files[name]).read_bytes()).decode("ascii")
    page.evaluate(
        """async ([data, id, minutes, kept]) => {
          const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
          await videoStudio.addGeneratedClip(new Blob([bytes], {type: 'video/mp4'}),
            {operationId: id, duration: 3, prompt: 'A walk.', backend: 'minimax_h3', keptMedia: kept,
             createdAt: Date.now() - minutes * 60000});
        }""",
        [clip, operation_id, minutes_ago, kept],
    )


def output_menu(page, clip_id):
    """The menu items of one Gallery clip."""
    page.evaluate("id => videoStudio.selectClip?.(id)", clip_id)
    page.locator("[data-action=toggle-output-menu]").click()
    items = page.locator("#video-output-menu [role=menuitem]").all_inner_texts()
    page.keyboard.press("Escape")
    return items


def check_restore_door(browser, files):
    """The restore door shows only while the run's record can be there: on a clip whose run kept
    one, and for the ten minutes the studio keeps it. Otherwise it is hidden, not a dead end."""
    page, _sent, errors = open_page(browser)
    door = "Use this run's media again"
    shown = {}
    for name, minutes, kept in (("fresh", 1, True), ("none", 1, False), ("old", 11, True)):
        gallery_clip(page, files, "door-" + name, minutes, kept)
        shown[name] = door in output_menu(page, "video-operation-door-" + name)
    check(
        "the restore door shows only on a run that kept a record, within ten minutes",
        shown == {"fresh": True, "none": False, "old": False},
        str(shown),
    )
    check("no page error (restore door)", not errors, str(errors))
    page.close()


def check_expired_result(browser, files):
    """A clip whose result the studio no longer holds goes as the bytes the page has, in the plan
    and in the run, so the plan describes the body the run sends, and the studio takes the run.
    A plan never reads a result, so the plan was never refused on it; what changes is what the
    plan describes. The page asks once about an
    id it learned is gone, however often the form changes. The studio answers an expired result and one it never made with the
    same 404, so a clip named by an id it never made stands in for one twenty minutes old. A
    fresh clip goes by its id with no check."""
    page, sent, errors = open_page(browser)
    fresh_id = "fresh0000"
    looked = []
    page.on(
        "request",
        lambda request: (
            looked.append(request.url.rsplit("/", 1)[1])
            if request.method == "GET" and "/api/v1/operations/" in request.url
            else None
        ),
    )
    for operation_id, minutes, name in ((fresh_id, 1, "walk.mp4"), ("expired0000", 20, "silent.mp4")):
        gallery_clip(page, files, operation_id, minutes, True, name)
        page.evaluate("id => videoStudio.useClipAsReference('video-operation-' + id)", operation_id)
    page.wait_for_function("() => videoStudio.trayEntries.filter(e => e.kind === 'video').length === 2")
    plans = []

    def planned(response):
        if response.url.endswith("/videos/plan"):
            plans.append((response.status, json.loads(response.request.post_data or "{}")))

    page.on("response", planned)
    for words in ("<Video 1> meets <Video 2>.", "<Video 1> walks to <Video 2>.", "<Video 1> meets <Video 2>."):
        page.fill("#video-prompt", words)
        page.wait_for_timeout(1200)
    last = plans[-1] if plans else (None, {})
    named = [e.get("result_id") for e in last[1].get("references") or [] if e.get("kind") == "video"]
    check(
        "an expired result is planned as the bytes the run sends, and the plan is clean",
        last[0] == 200 and named == [fresh_id, None] and not page.evaluate("() => videoStudio.planError"),
        str({"status": last[0], "named": named, "error": page.evaluate("() => videoStudio.planError")}),
    )
    check(
        "the page asks once about a result it learned is gone",
        looked.count("expired0000") == 1,
        str(looked),
    )
    body = submit(page, sent) or {}
    listed = [(e.get("result_id"), "data" in e) for e in body.get("references") or [] if e.get("kind") == "video"]
    check(
        "an expired result goes as bytes, a fresh one by its id unchecked",
        listed == [(fresh_id, False), (None, True)] and "expired0000" in looked and fresh_id not in looked,
        str({"listed": listed, "looked": looked}),
    )
    expired = next((e for e in body.get("references") or [] if e.get("kind") == "video" and "data" in e), None)
    if expired is None:
        check("the studio takes that run, with no 400", False, "the page sent no bytes to run")
        page.close()
        return
    started = urllib.request.Request(
        BASE + "/api/v1/operations",
        data=json.dumps(
            {
                "kind": "video",
                "backend": "minimax_h3",
                "mode": "generate",
                "prompt": "<Video 1> walks.",
                "width": 512,
                "height": 288,
                "num_frames": 73,
                "frame_rate": 24,
                "references": [expired],
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(started, timeout=60) as answer:
            status = answer.status
            finish(json.load(answer)["id"])
    except urllib.error.HTTPError as error:
        status = error.code
    check("the studio takes that run, with no 400", status == 202, str(status))
    check("no page error (expired result)", not errors, str(errors))
    page.close()


def check_expired_keyframe(browser, files):
    """A keyframe that names a result the studio no longer holds goes as its bytes, in the plan
    and in the run, on the stub alone: no other lane has to land for a page to hold one. The
    studio answers an expired result and one it never made with the same 404."""
    api("/api/v1/videos/backend", {"backend": "minimax_h3"})
    page, sent, errors = open_page(browser)
    looked, plans = [], []
    page.on(
        "request",
        lambda request: (
            looked.append(request.url.rsplit("/", 1)[1])
            if request.method == "GET" and "/api/v1/operations/" in request.url
            else None
        ),
    )
    page.on(
        "response",
        lambda response: (
            plans.append((response.status, response.request.post_data or ""))
            if response.url.endswith("/videos/plan")
            else None
        ),
    )
    data = base64.b64encode(Path(files["a.png"]).read_bytes()).decode("ascii")
    page.evaluate(
        """data => videoStudio.addImageReference({id: 'old-frame', name: 'old.png', base64: data,
          src: 'data:image/png;base64,' + data, resultId: 'expired0000'})""",
        data,
    )
    for words in ("<Picture 1> turns.", "<Picture 1> turns slowly.", "<Picture 1> turns."):
        page.fill("#video-prompt", words)
        page.wait_for_timeout(1200)
    last = plans[-1] if plans else (None, "")
    check(
        "an expired keyframe is planned as bytes, once asked, and the plan is clean",
        last[0] == 200
        and "expired0000" not in last[1]
        and looked.count("expired0000") == 1
        and not page.evaluate("() => videoStudio.planError"),
        str({"status": last[0], "looked": looked, "error": page.evaluate("() => videoStudio.planError")}),
    )
    body = submit(page, sent) or {}
    keyframes = body.get("references") or []
    check(
        "the run sends the expired keyframe's bytes",
        len(keyframes) == 1 and "image" in keyframes[0] and "result_id" not in keyframes[0],
        str([sorted(e) for e in keyframes]),
    )
    status = None
    if len(keyframes) == 1:
        started = urllib.request.Request(
            BASE + "/api/v1/operations",
            data=json.dumps(
                {
                    "kind": "video",
                    "backend": "minimax_h3",
                    "mode": "generate",
                    "prompt": "<Picture 1> turns.",
                    "width": 512,
                    "height": 288,
                    "num_frames": 73,
                    "frame_rate": 24,
                    "references": keyframes,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(started, timeout=60) as answer:
                status = answer.status
                finish(json.load(answer)["id"])
        except urllib.error.HTTPError as error:
            status = error.code
    check("the studio takes that run, with no 400 (keyframe)", status == 202, str(status))
    check("no page error (expired keyframe)", not errors, str(errors))
    page.close()


def finish(operation_id):
    """Wait for a run to end, so the next check can switch the model."""
    for _ in range(240):
        with urllib.request.urlopen(BASE + "/api/v1/operations/" + operation_id, timeout=30) as answer:
            if json.load(answer).get("status") in ("succeeded", "failed", "cancelled"):
                return
        time.sleep(0.5)


def check_ltx_soundtrack_body(browser, files):
    """An LTX soundtrack goes in the body LTX always got: a name and its data, with no role, since
    LTX reads a track one way only."""
    api("/api/v1/videos/backend", {"backend": "ltx_2_5"})
    page, sent, errors = open_page(browser)
    page.locator("#video-media-upload").set_input_files([files["rain.wav"]])
    page.wait_for_function("() => Boolean(videoStudio.audio)")
    page.fill("#video-prompt", "Rain on a tin roof at night.")
    body = submit(page, sent) or {}
    audio = body.get("audio") or {}
    check("an LTX soundtrack carries no role", sorted(audio) == ["data", "name"], str(sorted(audio)))
    check("no page error (LTX soundtrack)", not errors, str(errors))
    page.close()


def check_ltx_plan_gate(browser):
    """LTX asks for no plan before its form is ready, as main did: not on an empty prompt, and
    not in Edit with no clip. A ready form asks once more."""
    api("/api/v1/videos/backend", {"backend": "ltx_2_5"})
    page, _sent, errors = open_page(browser)
    plans = []
    page.on("request", lambda request: plans.append(request.url) if request.url.endswith("/videos/plan") else None)
    page.wait_for_timeout(1500)
    empty = len(plans)
    page.evaluate("() => chooseVideoMode('edit')")
    page.wait_for_timeout(1500)
    edit = len(plans) - empty
    page.evaluate("() => chooseVideoMode('generate')")
    page.fill("#video-prompt", "A red sailboat crosses calm water.")
    page.wait_for_timeout(1500)
    ready = len(plans) - empty - edit
    check(
        "LTX plans only a ready form",
        empty == 0 and edit == 0 and ready >= 1,
        str({"empty prompt": empty, "edit with no clip": edit, "ready": ready}),
    )
    check("no page error (LTX plan gate)", not errors, str(errors))
    page.close()


def still_held(name):
    """A route that answers an operation the studio still holds."""
    return lambda route: route.fulfill(json={"id": name, "status": "succeeded"})


def recorded(page, operation_id, record, results):
    """Serve a recorded run to the page: its record, and each named result from a fixture."""
    page.route(
        "**/api/v1/operations/" + operation_id,
        lambda route: route.fulfill(json={"id": operation_id, "status": "succeeded", "references": record}),
    )

    def result(route):
        name = route.request.url.split("/operations/")[1].split("/")[0]
        if name not in results:
            route.fulfill(status=404, json={"error": "no such operation"})
        elif isinstance(results[name], dict):
            route.fulfill(json=results[name])
        else:
            path = Path(results[name])
            route.fulfill(body=path.read_bytes(), content_type="video/mp4" if path.suffix == ".mp4" else "audio/wav")

    for name in results:
        page.route(f"**/api/v1/operations/{name}/**", result)
        # The studio still holds each result, so a check before the run finds it.
        page.route(f"**/api/v1/operations/{name}", still_held(name))


def check_restore_kept(browser, files, operation_id):
    """A run whose media cannot come back, here an upload, an entry that is no record at all and
    a result the studio no longer holds, leaves the form as it was: the person's picture stays,
    and the message counts all three."""
    page, _sent, errors = open_page(browser)
    record = [
        {"field": "pictures", "position": 0, "kind": "picture", "origin": "upload"},
        None,
        {"field": "pictures", "position": 1, "kind": "picture", "origin": "result", "id": "gone"},
    ]
    recorded(page, operation_id, record, {})
    add(page, files["a.png"], count=1)
    page.evaluate("id => videoStudio.restoreReferences(id)", operation_id)
    held = page.evaluate("() => ({pictures: videoStudio.pictures.map(p => p.name), error: videoStudio.error})")
    check(
        "a run whose media are gone leaves the form's own",
        held["pictures"] == ["a.png"] and held["error"].startswith("3 media could not come back"),
        str(held),
    )
    check("no page error (restore kept)", not errors, str(errors))
    page.close()


def check_restore_clips(browser, files, operation_id):
    """Clips and a reference sound come back by their ids, each clip with its sound as the run
    had it, and the next run names them the same way."""
    page, sent, errors = open_page(browser)
    record = [
        {"field": "references", "position": 0, "kind": "video", "origin": "result", "id": "walk", "with_sound": True},
        {"field": "references", "position": 1, "kind": "video", "origin": "result", "id": "quiet", "with_sound": False},
        {"field": "references", "position": 2, "kind": "audio", "origin": "result", "id": "rain"},
    ]
    recorded(
        page, operation_id, record, {"walk": files["walk.mp4"], "quiet": files["walk.mp4"], "rain": files["rain.wav"]}
    )
    page.evaluate("id => videoStudio.restoreReferences(id)", operation_id)
    held = page.evaluate(
        "() => ({tray: videoStudio.trayEntries.map(e => [e.kind, e.resultId, Boolean(e.withSound)]),"
        " error: videoStudio.error})"
    )
    check(
        "clips and a sound come back by their ids, each clip with its sound",
        held["tray"] == [["video", "walk", True], ["video", "quiet", False], ["audio", "rain", False]]
        and not held["error"],
        str(held),
    )
    page.fill("#video-prompt", "<Video 1> and <Video 2> in the rain.")
    body = submit(page, sent) or {}
    listed = [(e.get("kind"), e.get("result_id"), e.get("with_sound")) for e in body.get("references") or []]
    check(
        "the next run names the clips and the sound by result",
        listed == [("video", "walk", True), ("video", "quiet", False), ("audio", "rain", None)]
        and not any("data" in e for e in body.get("references") or []),
        str(listed),
    )
    check("no page error (restore clips)", not errors, str(errors))
    page.close()


def check_restore_chain(browser, files, operation_id):
    """A run that made several images, an edit's chain, names one of them by `item` with no
    batch around it, as the studio reads it for a run. The restore takes that image, not the
    first, and does not look for a batch item route. The page reads a recorded chain here, since
    the stub makes a chain only through a multi-reference edit."""
    first, second = (base64.b64encode(Path(files[name]).read_bytes()).decode("ascii") for name in ("a.png", "b.png"))
    page, _sent, errors = open_page(browser)
    record = [{"field": "pictures", "position": 0, "kind": "picture", "origin": "result", "id": "chain", "item": 2}]
    routes = []
    page.route(
        "**/api/v1/operations/" + operation_id,
        lambda route: route.fulfill(json={"id": operation_id, "status": "succeeded", "references": record}),
    )

    def chain(route):
        routes.append(route.request.url.split("/operations/")[1])
        if route.request.url.endswith("/chain/result"):
            route.fulfill(json={"images": [{"png_base64": first}, {"png_base64": second}]})
        else:
            route.fulfill(status=404, json={"error": "no such item"})

    page.route("**/api/v1/operations/chain/**", chain)
    page.evaluate("id => videoStudio.restoreReferences(id)", operation_id)
    held = page.evaluate("() => videoStudio.pictures.map(p => [p.base64.length, p.resultId, p.item])")
    check(
        "a chain's image comes back by its place, from the run's own result",
        held == [[len(second), "chain", 2]] and routes == ["chain/result"],
        str({"held": held, "routes": routes}),
    )
    check("no page error (restore chain)", not errors, str(errors))
    page.close()


def run_check(name, function, *arguments):
    if ONLY and name not in ONLY:
        return
    function(*arguments)


with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
    files = fixtures(Path(folder))
    browser = playwright.chromium.launch()
    run_check("check_pictures_only", check_pictures_only, browser, files)
    run_check("check_served_sound_default", check_served_sound_default, browser, files)
    run_check("check_multimodal", check_multimodal, browser, files)
    run_check("check_model_switch", check_model_switch, browser, files)
    run_check("check_source_sound", check_source_sound, browser, files)
    run_check("check_full_tray", check_full_tray, browser, files, Path(folder))
    run_check("check_hidden_keyframes", check_hidden_keyframes, browser, files)
    run_check("check_keyframe_label_owners", check_keyframe_label_owners, browser, files)
    run_check("check_plan_before_submit", check_plan_before_submit, browser, files)
    run_check("check_plan_held_past_wait", check_plan_held_past_wait, browser, files)
    run_check("check_press_aborts_on_model_change", check_press_aborts_on_model_change, browser, files)
    run_check("check_plan_request_timeout", check_plan_request_timeout, browser, files)
    run_check("check_reorder_during_settle", check_reorder_during_settle, browser, files)
    run_check("check_order_guard_audio", check_order_guard_audio, browser, files)
    run_check("check_order_guard_listed", check_order_guard_listed, browser, files)
    run_check("check_order_guard_source", check_order_guard_source, browser, files)
    run_check("check_order_key_identity", check_order_key_identity, browser, files)
    run_check("check_media_size_caps", check_media_size_caps, browser, files, Path(folder))
    run_check("check_media_cap_boundaries", check_media_cap_boundaries, browser)
    run_check("check_media_caps_hidden", check_media_caps_hidden, browser, files)
    run_check("check_stale_plan_is_dropped", check_stale_plan_is_dropped, browser, files)
    run_check("check_heading", check_heading, browser, files)
    run_check("check_edit_extras", check_edit_extras, browser, files)
    run_check("check_gallery_doors", check_gallery_doors, browser, files)
    run_check("check_restore_door", check_restore_door, browser, files)
    run_check("check_expired_keyframe", check_expired_keyframe, browser, files)
    run_check("check_ltx_plan_gate", check_ltx_plan_gate, browser)
    run_check("check_ltx_soundtrack_body", check_ltx_soundtrack_body, browser, files)
    run_check("check_restore", check_restore, browser, files)
    browser.close()

print("SKIPPED:", skipped, flush=True)
print("FAILURES:", failures, flush=True)
sys.exit(1 if failures else 0)
