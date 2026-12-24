"""The run sheet, from the shared status bar, in all four workspaces.

The status bar carries one Details action whatever the mode is, and one sheet
shows what the page sent plus the values that move. Run against a fresh stub:

uv run studio --stub --port <port>
uv run --with playwright python tests/e2e/verify_run_sheet.py <port>
"""

import json
import re
import sys

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:" + sys.argv[1]


def check(name, condition, detail=""):
    assert condition, (name, detail)
    print("PASS " + name, flush=True)


def sheet(page):
    page.wait_for_selector("#run-sheet", timeout=8000)
    return page.evaluate("""() => {
      const dialog = document.querySelector('#run-sheet');
      return {
        open: dialog.open,
        title: dialog.querySelector('h2').textContent,
        terms: [...dialog.querySelectorAll('dt')].map(node => node.textContent),
        values: [...dialog.querySelectorAll('dd')].map(node => node.textContent),
      };
    }""")


def row(data, term):
    index = data["terms"].index(term)
    return data["values"][index]


def main():
    with sync_playwright() as tool:
        browser = tool.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        # Music: a real stub run keeps the generating card up while the sheet opens.
        page.goto(BASE + "/old?workspace=music")
        page.wait_for_selector("#music-style", timeout=20000)
        page.fill("#music-style", "Progressive house EDM, 126 BPM")
        page.fill("#music-lyrics", "[Verse]\nMidnight on the wire")
        page.click("#music-generate")
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=15000)
        page.click("#shared-operation-details")
        music = sheet(page)
        check("Music opens one run sheet", music["open"] and music["title"] == "Current task", music)
        check("the style is the sentence that was sent", row(music, "Style") == "Progressive house EDM, 126 BPM")
        check("the lyric keeps its line break", row(music, "Lyrics") == "[Verse]\nMidnight on the wire")
        check("planning and steps are named", row(music, "Planning") == "full" and row(music, "Steps") == "32")
        check("the live block follows the run", row(music, "Status") == "Running", music)
        page.keyboard.press("Escape")
        expect(page.locator("#run-sheet")).to_have_count(0)
        # One operation at a time: the next workspace opens when this run ends.
        page.wait_for_function("document.querySelector('#music-generate')?.dataset.state === 'idle'", timeout=60000)

        # Image, a run another caller started: the page holds the record, and the bar
        # still opens the sheet with what that record carries.
        context.request.post(
            BASE + "/api/v1/operations",
            data=json.dumps(
                {"kind": "image", "prompt": "a shared run image", "size": "512x512", "steps": 8, "count": 1}
            ),
            headers={"Content-Type": "application/json"},
        )
        page.goto(BASE + "/old?workspace=image")
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=20000)
        page.click("#shared-operation-details")
        shared_image = sheet(page)
        check("a shared run opens its sheet from the top bar", shared_image["open"], shared_image)
        check("the shared prompt reaches the sheet", row(shared_image, "Prompt") == "a shared run image", shared_image)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "!document.body.classList.contains('busy') && document.body.dataset.sharedBusy !== 'true'", timeout=60000
        )

        # Image, this page's own run.
        page.wait_for_selector("#prompt", timeout=20000)
        page.fill("#prompt", "a red barn in a field")
        page.click("#go")
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=20000)
        page.click("#shared-operation-details")
        image = sheet(page)
        check("Image opens the sheet from the top bar", image["open"], image)
        check(
            "the prompt and the model are the run's own",
            row(image, "Prompt") == "a red barn in a field" and "QWEN" in row(image, "Model").upper(),
            image,
        )
        check("the steps come from the form", row(image, "Steps") == "8", image)
        page.keyboard.press("Escape")
        page.wait_for_selector(".card", state="detached", timeout=60000)

        # Video: the monitor state is driven, as the media suite does, because the stub
        # clip returns before a render can be watched. The settings travel the way the
        # shared operation sends them, so this covers that path too.
        page.goto(BASE + "/old?workspace=video")
        page.wait_for_selector("#video-prompt", timeout=20000)
        page.evaluate("""() => {
          const studio = document.getElementById('video-studio');
          studio.setGenerationProgress({running: true, stage: 'running', step: 3, total: 8}, 12,
            {width: 1280, height: 720, modelName: 'LTX 2.5', prompt: 'a slow pan over a rainy street',
             mode: 'generate', numFrames: 121, frameRate: 24,
             settings: {prompt: 'a slow pan over a rainy street', width: 1280, height: 720,
               numFrames: 121, frameRate: 24, seed: 42, mode: 'generate'}});
          // A real run shows the shared bar; the driven monitor does not create a record.
          document.getElementById('shared-operation').hidden = false;
        }""")
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=8000)
        page.click("#shared-operation-details")
        video = sheet(page)
        check("Video opens the sheet from the top bar", video["open"], video)
        check(
            "the size, frames and seed are the run's own",
            bool(re.fullmatch(r"1280\s.\s720", row(video, "Size")))
            and row(video, "Frames") == "121"
            and row(video, "Seed") == "42",
            video,
        )
        check("the live step reads the monitor", row(video, "Step") == "3 / 8", video)
        page.keyboard.press("Escape")

        # Voice: a real stub run, started from the form.
        context.request.post(BASE + "/api/v1/voice/backend", data={"backend": "auk_base"})
        page.goto(BASE + "/old?workspace=voice")
        page.wait_for_function("document.getElementById('voice-studio')?.ready")
        page.locator("#voice-text").fill("A calm narrator with a warm, clear voice.")
        # Design mode needs a voice description as well as the script, or Generate stays disabled.
        page.locator("#voice-description").fill("A warm, low voice that speaks slowly.")
        page.locator("#voice-generate").click()
        page.wait_for_selector("#shared-operation-details", state="visible", timeout=15000)
        page.locator("#shared-operation-details").click()
        voice = sheet(page)
        check("Voice opens the sheet from the top bar", voice["open"], voice)
        check(
            "the script is the line that was sent",
            row(voice, "Text to read") == "A calm narrator with a warm, clear voice.",
            voice,
        )
        page.keyboard.press("Escape")

        check("no page errors", not errors, errors)
        print("PASS Run sheet: one sheet, four generating cards, the sent fields and the live step.")
        browser.close()


main()
