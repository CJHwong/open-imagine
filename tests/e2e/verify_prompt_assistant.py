"""UI check of the Prompt Assistant, against the stub and a faked prompt route. No model and no GPU.

The page is the real page, and the language model is faked by Playwright: the check
owns the answers of `/api/v1/prompts`, so Enhance, Refine, Apply, Discard, a stale
answer and an unavailable studio are all reachable without weights. The generation
model is the studio's own Video default, which `studio.toml` sets to H3 Flash.

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_prompt_assistant.py <port>
    uv run --with playwright python tests/e2e/verify_prompt_assistant.py <port> --headed

The checks bind to the panel ids, the accessible names of its buttons, its own state
elements, and the request bodies the page posts. None is a styling-only class.
"""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PORT = sys.argv[1]
URL = f"http://127.0.0.1:{PORT}/"
HEADED = "--headed" in sys.argv
results: list[tuple[str, bool]] = []

DESCRIPTION = {
    "selected": "qwen3_4b_instruct",
    "models": [
        {
            "id": "qwen3_4b_instruct",
            "name": "Qwen3 4B Instruct",
            "operations": ["enhance", "refine"],
            "inputs": ["text"],
            "max_images": 0,
            "max_output_tokens": 1536,
            "engine": "mlx",
            "resident_gib": 4.2,
            "stays_resident": True,
            "loaded": False,
        },
        {
            "id": "gemma_4_e4b",
            "name": "Gemma 4 E4B",
            "operations": ["enhance", "refine"],
            "inputs": ["text", "image"],
            "max_images": 9,
            "max_output_tokens": 1536,
            "engine": "mlx",
            "resident_gib": 6.3,
            "stays_resident": True,
            "loaded": False,
        },
    ],
    "profiles": [
        {
            "id": "minimax_h3",
            "name": "MiniMax H3 prompt writing",
            "target_models": ["minimax_h3", "minimax_h3_flash"],
            "default_mode": "t2va",
            "image_mode": "ref2va",
            "modes": [
                {
                    "id": "t2va",
                    "label": "text to video with audio",
                    "documents": ["SKILL.md"],
                    "images": "",
                    "min_images": 0,
                    "max_images": 0,
                },
                {
                    "id": "ref2va",
                    "label": "full-reference video with audio",
                    "documents": ["SKILL.md"],
                    "images": "a reference picture",
                    "min_images": 1,
                    "max_images": 9,
                },
            ],
        },
    ],
}

RESULT = {
    "prompt": "summary: A rain-soaked night market glows under neon signs.\n\n"
    "integrated_multimodal_description: A vendor flips noodles in a smoking wok.\n\n"
    "overall_soundscape: Rain on metal and sizzling oil.",
    "note": "Expanded the request into the guide's sections.",
    "warning": 'The quoted line "Two more minutes!" did not survive.',
    "language_model": "qwen3_4b_instruct",
    "cold_start": False,
    "changed_sections": [{"name": "overall_soundscape", "text": "Rain on metal and sizzling oil."}],
    "diff": "- rain\n+ rain on metal",
}


def check(name, passed, detail=""):
    results.append((name, bool(passed)))
    print(("PASS " if passed else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def hold_route(store, route):
    store.append(route)


def install_routes(page, state):
    """The faked prompt API. The specific routes are registered last, so they win."""
    page.route(
        "**/api/v1/prompts",
        lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(state["description"])),
    )
    page.route("**/api/v1/prompts/model", lambda route: model_answer(route, state))
    page.route("**/api/v1/prompts/enhance", lambda route: prompt_answer(route, state, "enhance"))
    page.route("**/api/v1/prompts/refine", lambda route: prompt_answer(route, state, "refine"))


def model_answer(route, state):
    body = json.loads(route.request.post_data or "{}")
    state["posted_models"].append(body)
    state["description"] = {**DESCRIPTION, "selected": body.get("model", DESCRIPTION["selected"])}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(state["description"]))


def prompt_answer(route, state, operation):
    body = json.loads(route.request.post_data or "{}")
    state["posted"].append({"operation": operation, **body})
    if state["answer"] == "hold":
        hold_route(state["held"], route)
        return
    if state["answer"] == "error":
        route.fulfill(
            status=503,
            content_type="application/json",
            body=json.dumps({"error": "The studio offers no language model."}),
        )
        return
    route.fulfill(status=200, content_type="application/json", body=json.dumps(RESULT))


def open_video(page):
    page.locator("#media-video-mode").click()
    page.wait_for_timeout(700)


def box(page):
    return page.locator("#video-prompt")


def panel(page):
    return page.locator("#pa-video")


def apply_button(page):
    return panel(page).get_by_role("button", name="Apply")


def type_prompt(page, text):
    box(page).fill(text)
    box(page).dispatch_event("input")


def fresh(browser, state):
    page = browser.new_page(viewport={"width": 1280, "height": 1000})
    page.on("pageerror", lambda error: state["errors"].append(str(error)))
    install_routes(page, state)
    page.goto(URL + "old", wait_until="networkidle")
    page.wait_for_timeout(700)
    open_video(page)
    return page


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not HEADED)

        state = {
            "description": DESCRIPTION,
            "posted": [],
            "posted_models": [],
            "held": [],
            "answer": "immediate",
            "errors": [],
        }
        page = fresh(browser, state)

        # 1. The controls sit beside both prompt boxes. The Video panel offers the
        #    writing-model chooser because two models are offered.
        check(
            "controls: Enhance and Refine beside the video prompt",
            page.get_by_role("button", name="Enhance").count() >= 1
            and page.get_by_role("button", name="Refine").count() >= 1,
        )
        check("models: the chooser appears for two models", panel(page).locator(".pa-models").is_visible())
        check("models: both ids are listed", panel(page).locator(".pa-models option").count() == 2)

        # 1b. Unit-level: the image labels stay parallel to the images, and an unknown
        #     label omits the field. The page's server rejects the field on this branch,
        #     so this reads the builder and never posts it.
        ordered = page.evaluate("""() => window.promptAssistantImageLabels([
            {base64: 'a', label: '<Picture 3>'}, {base64: 'b', label: '<Picture 1>'}])""")
        check("labels: known labels keep the images' order", ordered == ["<Picture 3>", "<Picture 1>"], ordered)
        partial = page.evaluate("""() => window.promptAssistantImageLabels([
            {base64: 'a', label: '<Picture 3>'}, {base64: 'b'}])""")
        check("labels: one unknown label omits the field", partial is None, partial)
        duplicate = page.evaluate("""() => window.promptAssistantImageLabels([
            {base64: 'a', label: '<Picture 1>'}, {base64: 'b', label: '<Picture 1>'}])""")
        check("labels: a duplicate omits the field", duplicate is None, duplicate)
        empty = page.evaluate("() => window.promptAssistantImageLabels([])")
        check("labels: no images means no field", empty is None, empty)
        labeled = page.evaluate("""() => window.promptAssistantAttachImages({}, [
            {base64: 'a', label: '<Picture 3>'}, {base64: 'b', label: '<Picture 1>'}])""")
        check(
            "labels: the payload carries image_labels parallel to images",
            labeled.get("images") == ["a", "b"] and labeled.get("image_labels") == ["<Picture 3>", "<Picture 1>"],
            labeled,
        )
        unlabeled = page.evaluate("""() => window.promptAssistantAttachImages({}, [
            {base64: 'a'}, {base64: 'b'}])""")
        check(
            "labels: an unlabeled tray sends no image_labels",
            unlabeled.get("images") == ["a", "b"] and "image_labels" not in unlabeled,
            unlabeled,
        )

        # 2. A model switch posts the choice and takes the answer's selection.
        panel(page).locator(".pa-models select").select_option("gemma_4_e4b")
        page.wait_for_timeout(500)
        check(
            "models: a switch posts the chosen id",
            bool(state["posted_models"]) and state["posted_models"][-1].get("model") == "gemma_4_e4b",
        )
        check(
            "models: the chooser shows the answer's selection",
            panel(page).locator(".pa-models select").input_value() == "gemma_4_e4b",
        )

        # 3. Enhance opens a preview and sends the request's own fields. The draft
        #    prompt is unchanged until Apply.
        type_prompt(page, "A street food vendor in a rainy night market.")
        original = box(page).input_value()
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(900)
        sent = state["posted"][-1]
        check(
            "enhance: the panel shows the suggestion",
            panel(page).locator("textarea[readonly]").input_value() == RESULT["prompt"],
        )
        check(
            "enhance: the note and the warning are shown",
            panel(page).get_by_text(RESULT["note"]).is_visible()
            and panel(page).get_by_text(RESULT["warning"]).is_visible(),
        )
        check(
            "enhance: changed sections and diff render when present",
            panel(page).locator(".pa-changed").is_visible() and panel(page).locator(".pa-diff").is_visible(),
        )
        check("enhance: the draft prompt is unchanged before Apply", box(page).input_value() == original)
        check(
            "enhance: the body names the profile and the mode",
            sent.get("profile") == "minimax_h3" and sent.get("target_mode") == "t2va",
            sent,
        )
        check(
            "enhance: the body names the selected writing model", sent.get("model") == "gemma_4_e4b", sent.get("model")
        )
        check(
            "enhance: the body carries the clip's duration",
            isinstance(sent.get("duration_seconds"), (int, float)) and sent["duration_seconds"] > 0,
            sent.get("duration_seconds"),
        )
        check("enhance: the body sends no target_model beside the profile", "target_model" not in sent)

        # 4. Apply writes the preview into the draft.
        apply_button(page).click()
        page.wait_for_timeout(400)
        check("apply: the answer becomes the draft prompt", box(page).input_value() == RESULT["prompt"])
        check("apply: the preview closes", not panel(page).locator(".pa-result").is_visible())

        # 5. Discard leaves the draft as it is.
        type_prompt(page, "A second request, kept.")
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(700)
        panel(page).get_by_role("button", name="Discard").click()
        page.wait_for_timeout(300)
        check("discard: the draft keeps its own words", box(page).input_value() == "A second request, kept.")

        # 6. Refine opens a short instruction input and sends it.
        page.get_by_role("button", name="Refine").first.click()
        page.wait_for_timeout(200)
        check("refine: the instruction input opens", page.locator("#pa-instruction-video").is_visible())
        page.locator("#pa-instruction-input-video").fill("Change the rain to snow.")
        page.locator("#pa-instruction-input-video").press("Enter")
        page.wait_for_timeout(700)
        check(
            "refine: the instruction travels in the body",
            state["posted"][-1].get("operation") == "refine"
            and state["posted"][-1].get("instruction") == "Change the rain to snow.",
        )

        # 7. Escape closes the preview and returns focus to the prompt.
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check("escape: the preview closes", not panel(page).locator(".pa-result").is_visible())
        check(
            "escape: focus returns to the prompt",
            page.evaluate("document.activeElement && document.activeElement.id") == "video-prompt",
        )

        # 8. A stale answer: the prompt changes while the request runs. Apply is not
        #    offered; Discard and Request again are.
        state["answer"] = "hold"
        type_prompt(page, "A request that will go stale.")
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(400)
        check("busy: the Cancel control shows while the request runs", panel(page).locator(".pa-busy").is_visible())
        type_prompt(page, "The prompt changed while it ran.")
        page.wait_for_timeout(150)
        state["held"][-1].fulfill(status=200, content_type="application/json", body=json.dumps(RESULT))
        page.wait_for_timeout(500)
        check("stale: the answer is marked stale", panel(page).locator(".pa-stale").is_visible())
        check("stale: Apply is not offered", not apply_button(page).is_visible())
        check("stale: Request again is offered", panel(page).get_by_role("button", name="Request again").is_visible())
        check("stale: the draft is not overwritten", box(page).input_value() == "The prompt changed while it ran.")
        state["answer"] = "immediate"

        # 9. Cancel aborts the fetch and releases the busy state.
        state["answer"] = "hold"
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(400)
        panel(page).get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(500)
        check("cancel: the busy state is released", not panel(page).locator(".pa-busy").is_visible())
        check(
            "cancel: focus returns to the prompt",
            page.evaluate("document.activeElement && document.activeElement.id") == "video-prompt",
        )
        page.close()

        # 10. An unavailable studio: the answer's own words are shown.
        state2 = {
            "description": DESCRIPTION,
            "posted": [],
            "posted_models": [],
            "held": [],
            "answer": "error",
            "errors": [],
        }
        page = fresh(browser, state2)
        type_prompt(page, "A prompt with no language model.")
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(600)
        check(
            "unavailable: the route's message is readable",
            panel(page).get_by_role("status").inner_text() == "The studio offers no language model.",
        )
        check("unavailable: the draft is untouched", box(page).input_value() == "A prompt with no language model.")
        page.close()

        # 10b. A real tray picture: the payload builder takes the label the plan gave
        #      the picture and sends one label per attached image. The branch's own
        #      server rejects the field, so the request is built and read, not posted.
        state4 = {
            "description": DESCRIPTION,
            "posted": [],
            "posted_models": [],
            "held": [],
            "answer": "immediate",
            "errors": [],
        }
        page = fresh(browser, state4)
        page.set_input_files("#video-media-upload", str(Path(__file__).resolve().parents[2] / "docs/images/edit.jpg"))
        type_prompt(page, "A person walks through this door.")
        page.wait_for_function("() => typeof videoPlanReady === 'function' && videoPlanReady()", timeout=10000)
        page.select_option("#pa-model-video", "gemma_4_e4b")
        page.wait_for_timeout(700)
        built = page.evaluate("""() => {
            const id = document.querySelector('#pa-model-video').value;
            const profile = {id: 'minimax_h3', target_models: ['minimax_h3_flash'],
              modes: [{id: 't2va'}, {id: 'ref2va'}, {id: 'i2va'}, {id: 'fl2va'}, {id: 'l2va'}]};
            const description = {selected: id, models: [{id, inputs: ['text', 'image'], max_images: 9}],
              profiles: [profile]};
            return promptAssistantPayload('video', 'enhance', '', description, profile);
        }""")
        summary = {"images": len(built.get("images", [])), "image_labels": built.get("image_labels")}
        check(
            "labels: the builder pairs a real tray image with its plan label",
            len(built.get("images", [])) == 1 and built.get("image_labels") == ["<Picture 1>"],
            summary,
        )
        check(
            "labels: the labels and the images are parallel",
            len(built.get("image_labels", [])) == len(built.get("images", [])),
            summary,
        )
        page.close()

        # 10c. One model: the chooser is hidden, and Refine still opens its row.
        one_model = {**DESCRIPTION, "selected": "gemma_4_e4b", "models": [DESCRIPTION["models"][1]]}
        state5 = {
            "description": one_model,
            "posted": [],
            "posted_models": [],
            "held": [],
            "answer": "immediate",
            "errors": [],
        }
        page = fresh(browser, state5)
        check("models: the chooser is hidden for one model", not panel(page).locator(".pa-models").is_visible())
        page.get_by_role("button", name="Refine").first.click()
        page.wait_for_timeout(200)
        check("refine: the instruction row opens with one model", page.locator("#pa-instruction-video").is_visible())
        page.close()

        # 11. A phone width: the controls are reachable and the panel does not overflow.
        page = browser.new_page(viewport={"width": 390, "height": 844})
        state3 = {
            "description": DESCRIPTION,
            "posted": [],
            "posted_models": [],
            "held": [],
            "answer": "immediate",
            "errors": [],
        }
        install_routes(page, state3)
        page.goto(URL + "old", wait_until="networkidle")
        page.wait_for_timeout(900)
        if page.locator("#workspace-toggle").is_visible():
            page.locator("#workspace-toggle").click()
            page.wait_for_timeout(200)
            page.locator('#workspace-menu [data-workspace="video"]').click()
            page.wait_for_timeout(600)
        else:
            open_video(page)
        page.locator('.pane-switch [data-pane="controls"]').click()
        page.wait_for_timeout(400)
        type_prompt(page, "A phone-sized prompt.")
        check("phone: Enhance is reachable", page.get_by_role("button", name="Enhance").first.is_visible())
        page.get_by_role("button", name="Enhance").first.click()
        page.wait_for_timeout(800)
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        check("phone: the panel does not overflow the window", overflow <= 1, overflow)
        check(
            "phone: the preview is readable",
            panel(page).locator("textarea[readonly]").input_value() == RESULT["prompt"],
        )
        check(
            "no page errors",
            not state["errors"] + state2["errors"] + state3["errors"] + state4["errors"] + state5["errors"],
            state["errors"] + state2["errors"] + state3["errors"] + state4["errors"] + state5["errors"],
        )
        browser.close()

    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
