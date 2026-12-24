"""MiniMax H3's page form: the source modes, the track role and the picture labels.

The stub is enough, since this checks what the page draws and sends, not a model. It reads
the H3 record the server publishes and runs the checks that record calls for:

- On the Mac (`minimax_h3` has Extend and Video to audio): the mode switch, the source slot,
  the ending frame, the length check, the bodies each mode sends, and keyframe labels that
  match the plan's `reference_labels`.
- On CUDA (`minimax_h3` reads a track as a reference or as a soundtrack): the role choice, the
  start offset, and the role in the plan and in the run.

    uv run studio --stub --all-backends --port <port>
    (on CUDA: uv run studio --config studio.cuda.toml --stub --all-backends --port <port>)
    uv run --with playwright python tests/e2e/verify_video_sources.py <port>

Add `--remake` when the stub's config holds a Remake table, a [[minimax_h3.loras]] table with
`transformer`. The checks then read Remake from the served record, and a record that lacks it
fails rather than taking a page copy.
"""

import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright
from style_controls import show_controls

BACKEND = "minimax_h3"


def record(failures, condition, case, detail):
    if condition:
        return
    failures.append({"case": case, "detail": detail})
    print("FAIL", json.dumps(failures[-1]), flush=True)


def ffmpeg(*arguments):
    process = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments, "-y"], capture_output=True, text=True, check=False
    )
    if process.returncode:
        raise RuntimeError(process.stderr)


def make_fixtures(folder):
    clip = folder / "source.mp4"
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=512x288:rate=24:duration=4",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(clip),
    )
    long_clip = folder / "long.mp4"
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=512x288:rate=24:duration=8",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(long_clip),
    )
    track = folder / "voice.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=330:duration=6", str(track))
    stills = []
    for name in ("portrait", "street", "sunset"):
        still = folder / f"{name}.png"
        ffmpeg("-f", "lavfi", "-i", "testsrc=size=256x256:rate=1", "-frames:v", "1", str(still))
        stills.append(still)
    return clip, long_clip, track, stills


def post(base, path, body, headers=None):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return response.read()


def h3_generate(base):
    state = json.load(urllib.request.urlopen(base + "/api/v1/state"))
    return state["studio"]["video"]["capabilities"]


def open_form(browser, base, width=1440):
    page = browser.new_context(viewport={"width": width, "height": 1100}).new_page()
    sent = []
    page.on(
        "request",
        lambda request: (
            sent.append((request.url, json.loads(request.post_data or "{}")))
            if request.method == "POST"
            and (request.url.endswith("/video/operations") or request.url.endswith("/videos/plan"))
            else None
        ),
    )
    page.goto(base + "/old?workspace=video")
    show_controls(page)
    page.wait_for_timeout(800)
    return page, sent


def last(sent, suffix):
    bodies = [body for url, body in sent if url.endswith(suffix)]
    return bodies[-1] if bodies else {}


def add(page, *paths):
    page.set_input_files("#video-media-upload", [str(path) for path in paths])
    page.wait_for_timeout(1200)


EVICT_SECONDS = 180


def evict(base, operation_id):
    """Push a public result out of the studio the way time does. The studio keeps 32 public
    operations, so runs past that limit evict the oldest, but it never evicts its newest kept
    result. One image run takes that place first. After it, a run the backend refuses at once
    still counts, and costs no stub time. Zero steps is that run on every image model; one step
    is a real run on a model that takes 1 to 100, such as a stub opened on Qwen-Image-2.1.
    The wait is a clock, not a count of polls: that model's first run takes 40 s on the stub,
    longer than 120 polls of 0.2 s. Those runs go
    through the page's own route under a library no page holds, so no page that opens on this
    studio later reports them as failures."""
    post(base, "/api/v1/operations", {"kind": "image", "prompt": "a dot", "width": 256, "height": 256})
    deadline = time.monotonic() + EVICT_SECONDS
    while time.monotonic() < deadline:
        state = json.load(urllib.request.urlopen(base + "/api/v1/state"))["operations"]
        if not any(one["id"] == operation_id for one in state):
            return
        if any(one.get("status") in ("running", "queued") for one in state):
            time.sleep(0.2)
            continue
        post(
            base,
            "/image/operations",
            {"kind": "image", "prompt": "a dot", "width": 256, "height": 256, "steps": 0},
            {"X-Studio-Library": "evict-suite", "Origin": base},
        )
    raise RuntimeError(f"operation {operation_id} was not evicted")


def source_limit(base, mode_id):
    """The longest source clip the record lets a mode take, in seconds."""
    modes = h3_generate(base)["modes"]
    mode = next(one for one in modes if one["id"] == mode_id)
    return next(kind["max_seconds"] for kind in mode["references"] if kind["kind"] == "source")


def clip_of(folder, frames):
    path = folder / f"clip-{frames}.mp4"
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=512x288:rate=24",
        "-frames:v",
        str(frames),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(path),
    )
    return path


def check_source_limits(browser, base, folder, failures):
    """Each source mode shows its record's limit, holds a clip one frame over it, and lets through
    the longest clip within it. The gateway refuses a duration above the limit, with no margin, so
    the page must draw the line on the same frame."""
    for mode in ("extend", "video_to_audio"):
        limit = source_limit(base, mode)
        page, _sent = open_form(browser, base)
        page.locator(f'label[for="video-mode-{mode}"]').click()
        page.wait_for_timeout(400)
        shown = page.locator("#video-media-empty").inner_text()
        named = f"{round(limit, 2):g} s"
        record(failures, named in shown, f"{mode}-limit-from-record", {"limit": limit, "shown": shown})
        button = page.locator("#video-generate")
        within = int(limit * 24 + 1e-9)
        for frames, held in ((within + 1, True), (within, False)):
            clear = page.locator("#video-source-list [data-action=clear-edit-target]")
            if clear.count():
                clear.first.click()
                page.wait_for_timeout(400)
            add(page, clip_of(folder, frames))
            page.fill("#video-prompt", "A quiet street.")
            page.wait_for_timeout(700)
            text = button.inner_text()
            waits = button.is_disabled() and f"up to {named}" in text
            record(failures, waits == held, f"{mode}-holds-past-{limit:.1f}s", {"frames": frames, "button": text})
        page.context.close()


def check_result_length(browser, base, clip, failures):
    """A finished clip's length is the one the studio reports, never its frames over a rounded
    rate. A source run whose rate varies (138 frames at 27.6 fps, reported as 28) is 5.003 s,
    where the division reads 4.93 s. The run is the stub's; the answer carries those facts."""
    page, _sent = open_form(browser, base)
    clip_bytes = clip.read_bytes()

    def finished(route):
        answer = route.fetch()
        document = answer.json()
        if document.get("status") == "succeeded":
            document.update(
                num_frames=138,
                frame_rate=28,
                duration=5.003,
                lora_skips=[{"id": "remake", "skipped": 12, "total": 208, "blocks": [6, 21, 22]}],
            )
        route.fulfill(response=answer, json=document)

    def shared(route):
        answer = route.fetch()
        document = answer.json()
        for operation in document.get("operations") or []:
            if operation.get("kind") == "video" and operation.get("status") == "succeeded":
                operation.update(num_frames=138, frame_rate=28, duration=5.003)
        route.fulfill(response=answer, json=document)

    page.route(re.compile(r".*/api/v1/operations/[0-9a-f]+(\?.*)?$"), finished)
    page.route(re.compile(r".*/api/v1/state(\?.*)?$"), shared)
    page.route(
        "**/api/v1/operations/*/result",
        lambda route: route.fulfill(status=200, content_type="video/mp4", body=clip_bytes),
    )
    page.fill("#video-prompt", "A red ball rolls.")
    page.wait_for_timeout(800)
    page.locator("#video-generate").click()
    page.wait_for_selector("[data-action=toggle-output-menu]", timeout=90000)
    page.wait_for_timeout(1500)
    # The player reads the file's own length once it loads it; what the page keeps and shows
    # about the run, its saved metadata and its details, comes from the report.
    length = page.evaluate("() => document.getElementById('video-studio').clips[0]?.metadata?.duration")
    record(failures, length == 5.003, "result-length-is-reported-not-divided", length)
    # A LoRA the run applied only in part is named beside the result, with its removed blocks.
    facts = page.locator(".video-output-facts").first.inner_text()
    record(
        failures,
        "remake: 12 of 208 layers not applied (blocks 6, 21, 22)" in facts,
        "lora-skip-shown-beside-the-result",
        facts,
    )
    page.context.close()


REMAKE = {
    "id": "remake",
    "label": "Remake",
    "strength": 1,
    "min_strength": 0,
    "max_strength": 2,
    "strength_step": 0.05,
    "recommended": None,
    "trigger": "",
    "hint": "",
    "modes": ["generate"],
    "credit": "Powered by Example",
}


def check_lora_modes(browser, base, clip, failures):
    """A LoRA that names its modes is offered only in them, carries its credit beside its slider
    and beside the clip it made, and a pick survives a trip through another mode. A mode that
    names its source clip offers <Video 1> beside it. No model on this stub declares either yet,
    so the page's copy of the record is changed here."""
    page, _sent = open_form(browser, base)
    page.evaluate(
        """(lora) => {
          const capabilities = STUDIO.video.capabilities;
          capabilities.loras = [lora];
          capabilities.max_loras = 1;
          capabilities.modes.find((mode) => mode.id === 'extend').source_label = true;
        }""",
        REMAKE,
    )
    slider = page.locator('#video-lora-picks [data-lora="remake"]')
    for mode, offered in (("extend", 0), ("generate", 1)):
        page.locator(f'label[for="video-mode-{mode}"]').click()
        page.wait_for_timeout(400)
        record(failures, slider.count() == offered, f"lora-offered-in-{mode}", slider.count())
    record(failures, "Powered by Example" in slider.text_content(), "lora-credit-beside-slider", slider.text_content())
    page.evaluate("() => videoLoraDoor.setPicks('video', [{id: 'remake', strength: 1}])")
    page.locator('label[for="video-mode-extend"]').click()
    page.wait_for_timeout(400)
    add(page, clip)
    # Whether the source carries a label is the plan's answer, which this stub's Extend does not
    # give; verify_video_tray.py checks a source label on the CUDA record through the controller.
    page.locator('label[for="video-mode-video_to_audio"]').click()
    page.wait_for_timeout(400)
    unnamed = page.locator(".video-source-labels").count()
    record(failures, unnamed == 0, "unnamed-source-has-no-label", unnamed)
    page.locator('label[for="video-mode-generate"]').click()
    page.wait_for_timeout(400)
    kept = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, kept == [{"id": "remake", "strength": 1}], "lora-pick-survives-other-modes", kept)
    # A LoRA that adds keyframes and takes the pictures away reshapes the mode it runs in.
    page.evaluate(
        """() => {
          const remake = STUDIO.video.capabilities.loras[0];
          remake.keyframes = [1, 4];
          remake.pictures = false;
          videoLoraDoor.setPicks('video', [{id: 'remake', strength: 1}]);
          syncVideoMode();
        }"""
    )
    page.wait_for_timeout(300)
    shaped = page.evaluate(
        "() => { const mode = videoModeInForce(); return [mode.min_references, mode.max_references, mode.max_pictures]; }"
    )
    record(failures, shaped == [1, 4, 0], "lora-reshapes-its-mode", shaped)
    page.fill("#video-prompt", "A red ball rolls.")
    page.wait_for_timeout(500)
    reason = page.locator("#video-generate").inner_text()
    record(failures, "Keyframes needed: at least 1" in reason, "lora-keyframes-hold-the-run", reason)
    page.evaluate(
        """() => {
          const remake = STUDIO.video.capabilities.loras[0];
          remake.keyframes = [0, 0];
          remake.pictures = true;
          syncVideoMode();
        }"""
    )

    def without_loras(route):
        # The stub offers no LoRA of this name, so the run goes without it.
        body = json.loads(route.request.post_data or "{}")
        body.pop("loras", None)
        route.continue_(post_data=json.dumps(body))

    page.route("**/video/operations", without_loras)
    page.fill("#video-prompt", "A red ball rolls.")
    page.wait_for_timeout(800)
    page.locator("#video-generate").click()
    page.wait_for_selector("[data-action=toggle-output-menu]", timeout=90000)
    page.wait_for_timeout(1000)
    facts = page.locator(".video-output-facts").first.inner_text()
    record(failures, "Powered by Example" in facts, "lora-credit-beside-the-result", facts)
    page.context.close()


REMAKE_EDIT = {
    **REMAKE,
    "id": "remake_edit",
    "label": "Viggle Remake",
    "hint": "Remakes the clip from painted frames.",
    "modes": ["edit"],
    "credit": "",
    "keyframes": [1, 4],
    "pictures": False,
    "keyframes_as_pictures": True,
}
STYLE_EDIT = {**REMAKE, "id": "style_edit", "label": "Plain style", "modes": ["edit"], "credit": ""}
# A transformer LoRA whose table names no modes. The menu lists an effect only in the modes its
# record names, so this one shows nowhere.
UNSCOPED = {**REMAKE_EDIT, "id": "unscoped_remake", "label": "Unscoped remake", "modes": []}


def remake_offered(capabilities):
    """The LoRAs a record lists in Edit's Effect menu: each one that runs on another transformer,
    which the record marks by naming its keyframes as pictures."""
    return [
        lora
        for lora in capabilities.get("loras") or []
        if lora.get("keyframes_as_pictures") and "edit" in (lora.get("modes") or [])
    ]


def slide(page, lora_id, strength):
    """Move a LoRA's slider in Advanced the way a hand does: its value, then its input event."""
    page.evaluate(
        """([id, strength]) => {
          const slider = document.getElementById('lora-video-' + id);
          slider.value = String(strength);
          slider.dispatchEvent(new Event('input', {bubbles: true}));
        }""",
        [lora_id, strength],
    )
    page.wait_for_timeout(300)


def check_remake_effect(browser, base, failures, expect_served):
    """H3 Edit lists Remake in the Effect menu with its keyframe range, and a pick there is the
    same pick as the slider in Advanced. A plain LoRA stays a slider only, and Generate shows no
    menu. A stub whose config has a Remake table serves it; any other stub gets one here."""
    page, _sent = open_form(browser, base)
    served = remake_offered(page.evaluate("() => STUDIO.video.capabilities"))
    # A Remake config whose record lost the mark is a failure, not a reason to test a page copy.
    record(failures, served or not expect_served, "remake-config-served", "no keyframes_as_pictures LoRA on edit")
    # A plain LoRA joins on both paths, so the menu can be caught listing it, and the model takes
    # one LoRA at a time, as H3's tables do.
    page.evaluate(
        """(loras) => {
          const capabilities = STUDIO.video.capabilities;
          capabilities.loras = (capabilities.loras || []).concat(loras);
          capabilities.max_loras = 1;
          syncVideoMode();
          videoLoraDoor.refresh('video');
        }""",
        [STYLE_EDIT, UNSCOPED] if served else [REMAKE_EDIT, STYLE_EDIT, UNSCOPED],
    )
    remake = served[0] if served else REMAKE_EDIT
    # A table that starts its LoRA at 0 starts it off, and the menu runs it at 1.
    picked = [{"id": remake["id"], "strength": remake["strength"] or 1}]
    fewest, most = remake["keyframes"]
    toggle = page.locator("#video-adapters-toggle")
    page.locator('label[for="video-mode-generate"]').click()
    page.wait_for_timeout(400)
    record(failures, toggle.is_hidden(), "remake-no-effect-menu-on-generate", toggle.is_visible())
    page.locator('label[for="video-mode-edit"]').click()
    page.wait_for_timeout(400)
    record(failures, toggle.is_visible(), "remake-effect-menu-on-edit", toggle.is_visible())
    toggle.click()
    menu = page.locator("#video-adapters")
    listed = menu.inner_text()
    record(failures, remake["label"] in listed, "remake-listed-in-effect-menu", listed)
    record(failures, f"{fewest} to {most} keyframes" in listed, "remake-menu-shows-keyframe-range", listed)
    record(failures, "Plain style" not in listed, "plain-lora-not-in-effect-menu", listed)
    record(failures, "Unscoped remake" not in listed, "unscoped-effect-not-in-effect-menu", listed)
    toggle.click()
    # A plain LoRA set first gives way to the effect, and does not come back with No effect.
    slide(page, STYLE_EDIT["id"], 0.7)
    styled = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, styled == [{"id": STYLE_EDIT["id"], "strength": 0.7}], "plain-lora-slider-picks", styled)
    toggle.click()
    menu.get_by_role("menuitem", name=re.compile(re.escape(remake["label"]))).click()
    page.wait_for_timeout(400)
    by_menu = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, by_menu == picked, "remake-menu-sets-pick", by_menu)
    name = page.locator("#video-adapter-name").inner_text()
    record(failures, name == remake["label"], "remake-effect-names-pick", name)
    shown = page.locator("#video-adapters-field").is_visible()
    record(failures, shown, "remake-hint-field-shown", shown)
    hint = page.locator("#video-adapter-hint").inner_text()
    record(failures, f"{fewest} to {most} keyframes" in hint, "remake-hint-shows-keyframe-range", hint)
    toggle.click()
    menu.get_by_role("menuitem", name="No effect").click()
    page.wait_for_timeout(400)
    cleared = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, cleared == [], "remake-menu-clears-pick", cleared)
    name = page.locator("#video-adapter-name").inner_text()
    record(failures, name == "Effect", "remake-effect-name-after-clear", name)
    # The slider in Advanced is the same store: a pick there names the menu too.
    slide(page, remake["id"], picked[0]["strength"])
    by_slider = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, by_slider == by_menu, "remake-slider-and-menu-same-pick", [by_slider, by_menu])
    name = page.locator("#video-adapter-name").inner_text()
    record(failures, name == remake["label"], "remake-slider-pick-names-menu", name)
    # A re-pick of the effect in force keeps the strength the slider set.
    slide(page, remake["id"], 0.4)
    toggle.click()
    menu.get_by_role("menuitem", name=re.compile(re.escape(remake["label"]))).click()
    page.wait_for_timeout(400)
    kept = page.evaluate("() => videoLoraDoor.picks('video')")
    record(failures, kept == [{"id": remake["id"], "strength": 0.4}], "remake-repick-keeps-strength", kept)
    page.context.close()
    return bool(served)


def check_flash_refuses_remake(browser, base, failures):
    """Flash runs no transformer LoRA, so its record lists none and its Edit shows no Effect menu,
    whatever H3 Base offers."""
    post(base, "/api/v1/videos/backend", {"backend": "minimax_h3_flash"})
    try:
        capabilities = h3_generate(base)
        offered = remake_offered(capabilities)
        record(failures, not offered, "flash-record-has-no-remake", offered)
        edit = [mode for mode in capabilities["modes"] if mode["id"] == "edit" and mode.get("page_form", True)]
        if edit:
            page, _sent = open_form(browser, base)
            page.locator('label[for="video-mode-edit"]').click()
            page.wait_for_timeout(400)
            shown = page.locator("#video-adapters-toggle").is_visible()
            record(failures, not shown, "flash-edit-has-no-effect-menu", shown)
            page.context.close()
    finally:
        post(base, "/api/v1/videos/backend", {"backend": BACKEND})


def check_imported_length(browser, base, clip, failures):
    """A finished run another caller started comes in through the shared state, and keeps the
    length it reports. The record is a stand-in that only this page sees: the state answer
    carries it, and its result route answers with a real clip."""
    identity = "f" * 32
    now = time.time()
    record_ = {
        "id": identity,
        "kind": "video",
        "status": "succeeded",
        "source": "api",
        "workspace": "video",
        "mode": "generate",
        "backend": "minimax_h3",
        "model": "MiniMax H3",
        "prompt": "A ball rolls.",
        "width": 512,
        "height": 288,
        "num_frames": 138,
        "frame_rate": 28,
        "duration": 5.003,
        "settings": {},
        "started_at": now - 5,
        "finished_at": now - 1,
        "completed_at": now - 1,
        "result_url": f"/api/v1/operations/{identity}/result",
    }
    page, _sent = open_form(browser, base)
    clip_bytes = clip.read_bytes()

    def shared(route):
        answer = route.fetch()
        document = answer.json()
        document["operations"] = [record_, *(document.get("operations") or [])]
        route.fulfill(response=answer, json=document)

    page.route(re.compile(r".*/api/v1/state(\?.*)?$"), shared)
    page.route(
        f"**/api/v1/operations/{identity}/result",
        lambda route: route.fulfill(status=200, content_type="video/mp4", body=clip_bytes),
    )
    page.wait_for_function(
        f"() => document.getElementById('video-studio').clips.some(c => c.metadata?.operationId === '{identity}')",
        timeout=60000,
    )
    length = page.evaluate(
        f"() => document.getElementById('video-studio').clips.find(c => c.metadata?.operationId === '{identity}')"
        ".metadata.duration"
    )
    record(failures, length == 5.003, "imported-length-is-reported-not-divided", length)
    page.context.close()


def check_sound_switch(browser, base, clip, failures):
    """The sound switch shows where the mode's record lets a run leave the sound out. A choice
    made there stays on the switch through a mode that keeps its sound, and that mode's run
    sends its sound on. Run it last: it selects another model."""
    capable = [
        one["id"] for one in json.load(urllib.request.urlopen(base + "/api/v1/state"))["studio"]["video"]["backends"]
    ]
    for backend in capable:
        post(base, "/api/v1/videos/backend", {"backend": backend})
        modes = h3_generate(base)["modes"]
        silent = next((mode for mode in modes if mode["can_skip_audio"]), None)
        keeps = next((mode for mode in modes if not mode["can_skip_audio"] and mode["page_form"]), None)
        if silent is None or keeps is None:
            continue
        page, sent = open_form(browser, base)
        page.locator("#video-advanced > summary").click()
        switch = page.locator("#video-audio-field")
        shown = {}
        for mode in modes:
            if not mode["page_form"]:
                continue
            page.locator(f'label[for="video-mode-{mode["id"]}"]').click()
            page.wait_for_timeout(400)
            shown[mode["id"]] = switch.is_visible()
        record(
            failures,
            shown == {mode["id"]: mode["can_skip_audio"] for mode in modes if mode["page_form"]},
            f"{backend}-sound-switch-from-record",
            shown,
        )
        page.locator(f'label[for="video-mode-{silent["id"]}"]').click()
        page.wait_for_timeout(300)
        page.locator("#video-audio-track").click()
        page.locator(f'label[for="video-mode-{keeps["id"]}"]').click()
        page.wait_for_timeout(300)
        page.locator(f'label[for="video-mode-{silent["id"]}"]').click()
        page.wait_for_timeout(300)
        kept = page.locator("#video-audio-track").get_attribute("aria-pressed")
        record(failures, kept == "false", f"{backend}-sound-choice-survives-a-mode", kept)
        page.locator(f'label[for="video-mode-{keeps["id"]}"]').click()
        add(page, clip)
        page.fill("#video-prompt", "A quiet street.")
        page.wait_for_timeout(1500)
        # An effect that waits for a style image sends no plan, so take the first that runs.
        # The menu fills as it opens.
        toggle = page.locator("#video-adapters-toggle")
        effects = page.locator("#video-adapters [role=menuitem]")
        index = 0
        while toggle.is_visible() and last(sent, "/videos/plan").get("mode") != keeps["id"]:
            toggle.click()
            page.wait_for_timeout(300)
            if index >= effects.count():
                toggle.click()
                break
            effects.nth(index).click()
            page.wait_for_timeout(1500)
            index += 1
        plan = last(sent, "/videos/plan")
        record(
            failures,
            plan.get("mode") == keeps["id"] and plan.get("include_audio") is True,
            f"{backend}-kept-sound-is-sent",
            {"mode": plan.get("mode"), "include_audio": plan.get("include_audio")},
        )
        page.context.close()
        return
    record(
        failures, False, "sound-switch-model", "no model has a mode that can leave its sound out and one that keeps it"
    )


def check_mac(browser, base, fixtures, failures):
    clip, long_clip, _track, stills = fixtures
    # An extend starts at the record's default length: 73 frames on the Mac, 124 on CUDA.
    default_frames = h3_generate(base)["default_frames"]
    page, sent = open_form(browser, base)
    modes = page.locator("#video-modes input").evaluate_all("inputs => inputs.map(input => input.value)")
    # The record decides the list: the stub adds an edit that takes its own size, which a
    # real record offers only once its gateway runs one.
    on_form = [mode["id"] for mode in h3_generate(base)["modes"] if mode.get("page_form", True)]
    record(
        failures,
        modes == on_form and {"generate", "extend", "video_to_audio"} <= set(modes),
        "mac-modes",
        modes,
    )
    boxes = page.locator("#video-modes label").evaluate_all(
        "labels => labels.map(label => label.getBoundingClientRect().top)"
    )
    record(failures, len(set(round(top) for top in boxes)) == 1, "mac-modes-one-row", boxes)

    page.locator('label[for="video-mode-extend"]').click()
    add_button = page.locator("#video-source-panel button.pill[data-action=add-media]")
    record(failures, not add_button.is_visible(), "extend-add-waits-for-source", "visible before a source")
    record(
        failures,
        f"{source_limit(base, 'extend'):.1f}" in page.locator("#video-media-empty").inner_text(),
        "extend-limit-shown",
        page.locator("#video-media-empty").inner_text(),
    )
    add(page, long_clip)
    page.fill("#video-prompt", "The camera keeps moving forward.")
    page.wait_for_timeout(600)
    button = page.locator("#video-generate")
    record(
        failures,
        button.is_disabled() and f"{source_limit(base, 'extend'):.1f}" in button.inner_text(),
        "extend-long-source-waits",
        button.inner_text(),
    )
    page.locator("#video-source-list [data-action=clear-edit-target]").first.click()
    page.wait_for_timeout(400)
    add(page, clip)
    record(
        failures,
        add_button.is_visible() and add_button.inner_text().strip() == "Add ending frame",
        "extend-add-names-ending-frame",
        add_button.inner_text(),
    )
    accept = page.locator("#video-media-upload").get_attribute("accept")
    record(failures, ".mp4" not in accept and ".png" in accept, "extend-door-takes-images", accept)
    add(page, stills[2])
    page.fill("#video-prompt", "The camera keeps moving forward.")
    page.wait_for_timeout(900)
    run_label = next(mode["run_label"] for mode in h3_generate(base)["modes"] if mode["id"] == "extend")
    record(failures, button.inner_text().strip().startswith(run_label), "extend-run-label", button.inner_text())
    plan = last(sent, "/videos/plan")
    record(
        failures,
        plan.get("mode") == "extend" and "width" not in plan and plan.get("num_frames") == default_frames,
        "extend-plan-body",
        plan,
    )
    # The ending frame was placed at the default length. A longer run moves it to the new last frame.
    page.evaluate(
        """() => {
          const length = document.getElementById('video-duration');
          length.value = length.max;
          length.dispatchEvent(new Event('input', {bubbles: true}));
        }"""
    )
    page.wait_for_timeout(900)
    button.click()
    page.wait_for_timeout(2500)
    run = last(sent, "/video/operations")
    absent = [name for name in ("width", "height", "frame_rate", "clip", "audio") if name in run]
    record(
        failures,
        not absent and run.get("source", {}).get("data") and run.get("num_frames", 0) > default_frames,
        "extend-run-body",
        {"absent_broken": absent, "keys": sorted(run)},
    )
    ending = (run.get("references") or [{}])[0].get("frame_index")
    record(
        failures,
        ending == run.get("num_frames", 0) - 1,
        "extend-ending-frame-follows-length",
        {"ending": ending, "num_frames": run.get("num_frames")},
    )
    page.context.close()

    page, sent = open_form(browser, base)
    # A keyframe left from Generate stays on the rail, marked unused, and the form waits. A
    # form that is not ready asks for no plan, as on main. Once the person removes the unused
    # keyframe, the plan counts what the run sends: no keyframe.
    add(page, stills[0])
    page.locator("#video-pictures .video-picture").first.locator("button", has_text="Keyframe").click()
    page.wait_for_timeout(400)
    left = page.evaluate("() => document.getElementById('video-studio').imageReferences.length")
    page.locator('label[for="video-mode-video_to_audio"]').click()
    add(page, clip)
    page.fill("#video-prompt", "Rain on a tin roof.")
    page.wait_for_timeout(900)
    blocked = [body for url, body in sent if url.endswith("/videos/plan") and body.get("mode") == "video_to_audio"]
    record(
        failures,
        not page.locator("#video-source-panel button.pill[data-action=add-media]").is_visible(),
        "v2a-no-add",
        "an Add button in Video to audio",
    )
    record(
        failures,
        not page.locator("#video-duration").is_visible() and not page.locator("#video-fast-field").is_visible(),
        "v2a-no-length-or-fast",
        "a length or Fast mode control in Video to audio",
    )
    # The keyframe is kept and marked, and the run waits until it goes: one press removes it.
    marked = page.locator("#video-references .video-tray-unused").is_visible()
    record(failures, marked and page.locator("#video-generate").is_disabled(), "v2a-keyframe-kept-and-marked", marked)
    page.locator("#video-references [data-action=remove-unused-inputs]").click()
    page.wait_for_timeout(900)
    plan = last(sent, "/videos/plan")
    record(
        failures,
        left == 1 and not blocked and plan.get("mode") == "video_to_audio" and plan.get("reference_count") == 0,
        "v2a-plan-counts-what-the-run-sends",
        {"left": left, "blocked plans": len(blocked), "plan": plan},
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(2500)
    run = last(sent, "/video/operations")
    absent = [name for name in ("width", "height", "frame_rate", "num_frames", "clip", "audio") if name in run]
    record(
        failures,
        not absent and run.get("source") and not run.get("references"),
        "v2a-run-body",
        {"absent_broken": absent, "keys": sorted(run)},
    )
    page.context.close()

    # A clip this page made goes by its result id. When the studio no longer holds that run it
    # answers 404, and the page sends the clip's bytes instead. The stub answers a result with
    # JSON, which the page keeps as a stub clip with no bytes, so the result route answers with a
    # real clip here; the run, its id and its expiry are the stub's own.
    page, sent = open_form(browser, base)
    clip_bytes = clip.read_bytes()
    served = []

    def real_clip(route):
        if served:
            route.continue_()
            return
        served.append(route.request.url)
        route.fulfill(status=200, content_type="video/mp4", body=clip_bytes)

    page.route("**/api/v1/operations/*/result", real_clip)
    statuses = []
    page.on(
        "response",
        lambda response: statuses.append(response.status) if response.url.endswith("/video/operations") else None,
    )
    page.fill("#video-prompt", "A red ball rolls.")
    page.wait_for_timeout(800)
    page.locator("#video-generate").click()
    page.wait_for_selector("[data-action=toggle-output-menu]", timeout=90000)
    page.wait_for_timeout(1500)
    made = json.load(urllib.request.urlopen(base + "/api/v1/state"))["operations"]
    made = [one for one in made if one.get("kind") == "video" and one.get("status") == "succeeded"]
    gone = max(made, key=lambda one: one.get("finished_at") or 0)["id"]
    evict(base, gone)
    # The page follows every run, so it went to Image for the eviction. A reload in the same
    # browser comes back to Video with the clip still in its gallery.
    page.goto(base + "/old?workspace=video")
    show_controls(page)
    page.wait_for_selector("[data-action=toggle-output-menu]", timeout=30000)
    page.click("[data-action=toggle-output-menu]")
    page.get_by_role("menuitem", name="Use for Video to audio").click()
    page.wait_for_timeout(1000)
    page.fill("#video-prompt", "Rain on a tin roof.")
    page.wait_for_timeout(900)
    page.locator("#video-generate").click()
    page.wait_for_timeout(3000)
    runs = [body for url, body in sent if url.endswith("/video/operations")][1:]
    sources = [body.get("source") or {} for body in runs]
    record(
        failures,
        len(sources) == 2
        and sources[0] == {"result_id": gone}
        and bool(sources[1].get("data"))
        and statuses[-2] == 404
        and 200 <= statuses[-1] < 300,
        "result-id-falls-back-to-bytes",
        {"sources": [sorted(source) for source in sources], "statuses": statuses},
    )
    for _ in range(30):
        video = [
            one
            for one in json.load(urllib.request.urlopen(base + "/api/v1/state"))["operations"]
            if one.get("kind") == "video"
        ]
        if all(one.get("status") in ("succeeded", "failed", "cancelled") for one in video):
            break
        page.wait_for_timeout(1000)
    newest = max(
        (
            one
            for one in json.load(urllib.request.urlopen(base + "/api/v1/state"))["operations"]
            if one.get("kind") == "video"
        ),
        key=lambda one: one.get("finished_at") or 0,
    )
    record(failures, newest.get("status") == "succeeded", "result-id-fallback-run-succeeds", newest.get("status"))
    page.context.close()


def check_keyframe_labels(browser, base, stills, failures):
    """Two keyframes and a picture: the tray draws the labels the plan names, and both follow the
    record. An engine that numbers keyframes beside pictures calls the picture <Picture 3>. One
    that hides them from its vision tower there, as H3 on CUDA does, calls it <Picture 1>."""
    generate = h3_generate(base)["modes"][0]
    numbered = generate.get("numbered_keyframes") and generate.get("numbered_keyframes_beside_pictures", True)
    expected = ["<Picture 1>", "<Picture 2>", "<Picture 3>"] if numbered else ["<Picture 1>"]
    page, sent = open_form(browser, base)
    add(page, *stills)
    for _ in range(2):
        page.locator("#video-pictures .video-picture").first.locator("button", has_text="Keyframe").click()
        page.wait_for_timeout(400)
    page.fill("#video-prompt", "<Picture 1> walks toward the gate.")
    page.wait_for_timeout(900)
    # The keyframe row stays in the tray when it names nothing, hidden, so only a shown row counts.
    tray = page.locator(
        ".video-keyframe-labels:visible .video-picture-label, #video-pictures .video-picture-label"
    ).all_inner_texts()
    # The page's own plan body, which describes the one picture left beside the keyframes.
    labels = json.loads(post(base, "/api/v1/videos/plan", last(sent, "/videos/plan")))
    named = [label for group in labels.get("reference_labels", []) for label in group["labels"]]
    record(failures, tray == named == expected, "keyframe-labels-match-plan", {"tray": tray, "plan": named})
    # The other branch, a record that hides its keyframes beside pictures, is the plan's own
    # answer now: verify_video_tray.py checks it on the CUDA record, through the controller.
    page.context.close()


def check_audio_roles(browser, base, fixtures, failures):
    """A model whose Generate takes a track in two roles: a sound lands where the record's
    default_audio_role puts it, the tray sound as a reference or the Soundtrack slot as a drive,
    and a switch on each moves it. The plan names the role the run will use."""
    _clip, _long, track, stills = fixtures
    default = h3_generate(base)["modes"][0].get("default_audio_role") or "drive"
    page, sent = open_form(browser, base)
    add(page, stills[0], stills[1])
    add(page, track)
    page.wait_for_timeout(400)
    held = page.evaluate(
        "() => { const s = document.getElementById('video-studio');"
        " return {drive: Boolean(s.audio), sounds: s.trayEntries.filter(e => e.kind === 'audio').length}; }"
    )
    landed = "drive" if held["drive"] else "reference" if held["sounds"] == 1 else "nowhere"
    record(failures, landed == default, "track-lands-by-default-role", {"default": default, "held": held})
    page.fill("#video-prompt", "<Picture 1> sings along.")
    page.wait_for_timeout(900)
    plan = last(sent, "/videos/plan")
    sounds = [entry for entry in plan.get("references") or [] if entry.get("kind") == "audio"]
    planned = "reference" if sounds else plan.get("audio_role")
    record(failures, planned == default, "plan-names-default-role", plan)
    other = "sound-to-drive" if default == "reference" else "drive-to-sound"
    page.locator(f"[data-action={other}]").first.click()
    page.wait_for_timeout(900)
    plan = last(sent, "/videos/plan")
    sounds = [entry for entry in plan.get("references") or [] if entry.get("kind") == "audio"]
    moved = "reference" if sounds else plan.get("audio_role")
    record(failures, moved not in (default, None), "switch-moves-the-track", plan)
    page.context.close()


def check_keyframe_track(browser, base, fixtures, failures):
    """A keyframe is neither a picture nor a clip, so a track beside keyframes alone stays a
    drive: the move to a reference is refused, and the drive keeps its offset."""
    _clip, _long, track, stills = fixtures
    # A model that takes one kind of image per run asks what the next image becomes. A model that
    # runs pictures beside keyframes takes the still as a picture, and its switch moves it to the
    # timeline. The record says which, so the check reads it.
    mixes = bool(h3_generate(base)["modes"][0].get("pictures_with_keyframes"))
    page, sent = open_form(browser, base)
    if not mixes:
        page.locator("[data-action=choose-image-kind][data-kind=keyframe]").click()
    add(page, stills[0])
    if mixes:
        page.locator("#video-pictures [data-action=picture-to-keyframe]").first.click()
        page.wait_for_timeout(300)
    kinds = page.evaluate(
        "() => { const studio = document.getElementById('video-studio');"
        " return [studio.imageReferences.length, studio.pictures.length]; }"
    )
    record(failures, kinds == [1, 0], "still-is-keyframe", f"keyframes and pictures {kinds}")
    add(page, track)
    page.wait_for_timeout(400)
    drive = page.evaluate("() => Boolean(document.getElementById('video-studio').audio)")
    record(failures, drive, "keyframe-track-is-a-drive", "the track did not land in the Soundtrack slot")
    move = page.locator("[data-action=drive-to-sound]")
    record(
        failures,
        move.count() == 1 and move.get_attribute("aria-disabled") == "true",
        "keyframe-keeps-the-soundtrack",
        "the move to a reference stays open beside a keyframe",
    )
    page.fill("#video-audio-start", "1.5")
    page.fill("#video-prompt", "She sings along to the track.")
    page.wait_for_timeout(900)
    record(
        failures,
        last(sent, "/videos/plan").get("audio_role") == "drive",
        "keyframe-plan-drive",
        last(sent, "/videos/plan"),
    )
    page.locator("#video-generate").click()
    page.wait_for_timeout(2500)
    audio = last(sent, "/video/operations").get("audio") or {}
    record(
        failures,
        audio.get("role") == "drive" and audio.get("start_seconds") == 1.5,
        "keyframe-run-drive",
        {key: value for key, value in audio.items() if key != "data"},
    )
    page.context.close()


def check_frame_caps(browser, base, failures):
    """A mode with fewer frames than the model stops the length there, hides the presets past it,
    and moves a longer pick down to it. Generate then gets the model's whole range back."""
    capabilities = h3_generate(base)
    capped = [
        mode
        for mode in capabilities["modes"]
        if mode.get("page_form", True)
        and (mode.get("max_frames") or capabilities["max_frames"]) < capabilities["max_frames"]
    ]
    read = """() => {
      const length = document.getElementById('video-duration');
      return {max: Number(length.max), value: Number(length.value),
        label: document.getElementById('video-duration-value').textContent,
        shown: [...document.querySelectorAll('[data-duration-frames]')].filter(b => !b.hidden)
          .map(b => Number(b.dataset.durationFrames))};
    }"""
    for mode in capped:
        most = mode["max_frames"]
        for width in (1440, 280):
            page, _sent = open_form(browser, base, width)
            if width < 600:
                # A phone shows the form under its own tab.
                page.get_by_role("button", name="Controls").click()
            page.evaluate(
                """() => {
                  const length = document.getElementById('video-duration');
                  length.value = length.max;
                  length.dispatchEvent(new Event('input', {bubbles: true}));
                }"""
            )
            page.locator(f'label[for="video-mode-{mode["id"]}"]').click()
            page.wait_for_timeout(500)
            seen = page.evaluate(read)
            seconds = f"{most / capabilities['frame_rate']:.1f}"
            record(
                failures,
                seen["max"] == most == seen["value"] and seconds in seen["label"] and max(seen["shown"]) <= most,
                f"{mode['id']}-length-stops-at-{most}-{width}",
                seen,
            )
            page.locator('label[for="video-mode-generate"]').click()
            page.wait_for_timeout(500)
            seen = page.evaluate(read)
            record(
                failures,
                seen["max"] == capabilities["max_frames"] and max(seen["shown"]) > most,
                f"generate-length-back-to-{capabilities['max_frames']}-{width}",
                seen,
            )
            page.context.close()
    return bool(capped)


def main():
    base = f"http://127.0.0.1:{sys.argv[1]}"
    expect_remake = "--remake" in sys.argv[2:]
    post(base, "/api/v1/videos/backend", {"backend": BACKEND})
    capabilities = h3_generate(base)
    # The Mac checks drive the source modes on the form. A record can offer extend to the API
    # alone, as H3 on CUDA does, and then the form has no extend to press.
    mode_ids = [mode["id"] for mode in capabilities["modes"] if mode.get("page_form", True)]
    generate = capabilities["modes"][0]
    roles = [kind["role"] for kind in generate["references"] if kind["kind"] == "audio"]
    failures = []
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        fixtures = make_fixtures(Path(folder))
        browser = playwright.chromium.launch()
        ran = []
        if "extend" in mode_ids:
            check_mac(browser, base, fixtures, failures)
            check_source_limits(browser, base, Path(folder), failures)
            check_lora_modes(browser, base, fixtures[0], failures)
            ran.append("mac")
        if len(roles) > 1:
            check_audio_roles(browser, base, fixtures, failures)
            check_keyframe_track(browser, base, fixtures, failures)
            ran.append("roles")
        if generate.get("pictures_with_keyframes") and generate.get("numbered_keyframes"):
            check_keyframe_labels(browser, base, fixtures[3], failures)
            ran.append("labels")
        if check_frame_caps(browser, base, failures):
            ran.append("frame-cap")
        if "edit" in mode_ids:
            served = check_remake_effect(browser, base, failures, expect_remake)
            ran.append("remake-served" if served else "remake")
            # Only a served Remake table can show Flash leaving it out.
            if served:
                check_flash_refuses_remake(browser, base, failures)
                ran.append("flash-no-remake")
        check_result_length(browser, base, fixtures[0], failures)
        check_imported_length(browser, base, fixtures[0], failures)
        check_sound_switch(browser, base, fixtures[0], failures)
        browser.close()
    record(failures, bool(ran), "h3-record", f"no H3 source mode and no track role on {BACKEND}")
    print(json.dumps({"ran": ran, "failures": len(failures)}))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
