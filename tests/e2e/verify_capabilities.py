"""Real-run check that the page follows the backend's capabilities.

It serves the real page and routes on two backends that make no model call:
one with the qwen21 capabilities, and one with a generate mode only, a steps
param only, no Looks and no templates. A last one has the MiniMax H3-Image
capabilities, including the exact first-reference Match option. It needs
no GPU and runs in seconds.

Usage: uv run --with playwright python tests/e2e/verify_capabilities.py
"""

import io
import re
import sys
import threading
from dataclasses import replace
from http.server import ThreadingHTTPServer

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from studio.l1_entities.capabilities import Capabilities, ModeSpec, ParamSpec
from studio.l1_entities.image_estimate import estimate_image
from studio.l1_entities.image_job import ImageResult
from studio.l2_use_cases.boundaries.image_backend_gateway import ImageBackendGateway
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.capabilities import minimax_h3_image_capabilities
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1.capabilities import qwen21_capabilities
from studio.l3_interface_adapters.gateways.image.qwen_runtime.prompt_aids import EDIT_TEMPLATES
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l4_frameworks_and_drivers.main import assemble_studio

TINY = Capabilities(
    backend_id="tiny",
    name="Tiny",
    badge="int4",
    max_batch=2,
    modes=(
        ModeSpec(
            id="generate",
            label="Draw",
            params=(ParamSpec(id="steps", kind="number", default=5, minimum=1, maximum=9, integer=True, step=1),),
            prompt_hint="Tiny prompt hint",
        ),
    ),
)

# A backend that takes one picture and shares qwen21's edit templates, but does not
# declare a region. The page has to keep the draw tool, and the one template whose
# whole point is a mask, away from it, and offer the rest.
PLAIN = Capabilities(
    backend_id="plain",
    name="Plain",
    badge="fp16",
    max_batch=1,
    modes=(
        ModeSpec(
            id="generate",
            label="Draw",
            params=(ParamSpec(id="steps", kind="number", default=6, minimum=1, maximum=9, integer=True, step=1),),
            prompt_hint="Plain prompt hint",
        ),
        ModeSpec(
            id="edit",
            label="Touch up",
            params=(ParamSpec(id="steps", kind="number", default=6, minimum=1, maximum=9, integer=True, step=1),),
            min_references=1,
            max_references=2,
            templates=EDIT_TEMPLATES,
            prompt_hint="Plain edit hint",
        ),
    ),
)


class StubBackendGateway(ImageBackendGateway):
    def __init__(self, capabilities):
        self.caps = capabilities
        self.jobs = []

    def capabilities(self):
        return self.caps

    def load(self):
        pass

    def run(self, job, on_step, should_stop):
        self.jobs.append(job)
        buffer = io.BytesIO()
        Image.new("RGB", (64, 64), "teal").save(buffer, format="PNG")
        return ImageResult(png=buffer.getvalue(), width=64, height=64, seed=job.seed, steps=job.options["steps"])

    def release(self):
        pass


TIMES = "\u00d7"  # the sign the page prints between width and height
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def visible(page, selector):
    return page.locator(selector).first.is_visible()


def seconds(text):
    """The seconds in an estimate such as "about 2 min 45 s"."""
    minutes = re.search(r"(\d+) min", text)
    rest = re.search(r"(\d+) s", text)
    return (int(minutes.group(1)) * 60 if minutes else 0) + (int(rest.group(1)) if rest else 0)


def main():
    qwen = StubBackendGateway(qwen21_capabilities("bf16"))
    tiny, plain = StubBackendGateway(TINY), StubBackendGateway(PLAIN)
    # None of the three declares a rewriter, and nothing here is about the
    # rewrite toggle, so each gets the absent one. `build_rewriters` gives every
    # visible backend an entry, and so does this.
    h3_image = StubBackendGateway(minimax_h3_image_capabilities())
    backends = {
        "qwen_image_2_1": qwen,
        "tiny": tiny,
        "plain": plain,
        "minimax_h3_image": h3_image,
    }
    rewriters = {backend_id: NoPromptRewriterGateway() for backend_id in backends}
    studio = assemble_studio(backends, rewriters, "qwen_image_2_1", tuple(backends))
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    errors = []
    with sync_playwright() as playwright:
        page = playwright.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())  # the switch warns about the stub run's image
        page.goto(url + "old")
        check("the title is a switch with three backends", not page.is_disabled("#backend-toggle"))
        check("the qwen21 page has both modes", not page.is_disabled("#mode-edit"))
        check(
            "the phone picker offers only declared workspaces",
            page.locator("#workspace-menu button:not([disabled])").evaluate_all(
                "buttons => buttons.map(button => button.dataset.workspace)"
            )
            == ["image"],
        )
        # The form opens on the lowest tier of the shape it opens on, so a prompt can be tried
        # before it is worth a megapixel. The checks about the estimate are about the negative
        # prompt, which doubles the denoise, so they pick the megapixel tier first.
        check(
            "the form opens on the lowest tier",
            page.inner_text("#size-caption") == f"512 {TIMES} 512",
            page.inner_text("#size-caption"),
        )
        page.get_by_role("button", name="1 MP").click()
        page.click("#advanced summary")
        check("guidance shows in generate", visible(page, "#guidance"))
        check("steps start at the spec default", page.input_value("#steps") == "40", page.input_value("#steps"))
        check("guidance is a slider", page.get_attribute("#guidance", "type") == "range")

        page.fill("#prompt", "a lighthouse")
        before = page.inner_text("#go-sub")
        page.fill("#negative", "blur")
        check(
            "a negative prompt raises guidance to what the spec names",
            page.input_value("#guidance") == "2.5",
            page.input_value("#guidance"),
        )
        check(
            "a note says why and what it costs",
            visible(page, "#negative-note") and "twice" in page.inner_text("#negative-note"),
            page.inner_text("#negative-note"),
        )
        after = page.inner_text("#go-sub")
        check("the estimate counts the second pass", seconds(after) >= 1.8 * seconds(before), f"{before} -> {after}")
        page.fill("#negative", "")
        check("clearing it puts guidance back", page.input_value("#guidance") == "1", page.input_value("#guidance"))
        page.fill("#negative", "blur")
        page.evaluate(
            "const g = document.getElementById('guidance'); g.value = 4;"
            " g.dispatchEvent(new Event('input', { bubbles: true }))"
        )
        page.fill("#negative", "")
        check("a guidance set by hand stays", page.input_value("#guidance") == "4", page.input_value("#guidance"))
        blank = page.inner_text("#go-sub")
        check("guidance without a negative runs one pass", seconds(blank) == seconds(before), f"{before} -> {blank}")
        page.fill("#prompt", "")

        # Back to the tier the form opens on, so the checks below read the default.
        page.get_by_role("button", name="0.3 MP").click()
        check("no Clear without a seed", not visible(page, "#clear-seed"))
        page.fill("#seed", "7")
        check("Clear shows with a seed", visible(page, "#clear-seed"))
        page.click("#clear-seed")
        check("Clear empties the seed", page.input_value("#seed") == "" and not visible(page, "#clear-seed"))

        tiers = page.locator("#tier-sizes button").all_inner_texts()
        check("tiers are labeled by megapixels", tiers == ["0.3 MP", "0.6 MP", "1 MP", "1.8 MP"], str(tiers))
        check(
            "the pixel size shows once",
            page.inner_text("#size-caption") == f"512 {TIMES} 512" and not any(TIMES in tier for tier in tiers),
            page.inner_text("#size-caption"),
        )

        rows = page.locator("#look-rows .look-row-toggle")
        check(
            "Look starts open with option menus closed",
            page.locator("#look").evaluate("section => section.open")
            and rows.count() == 8
            and page.locator("#look-rows .look-menu button:visible").count() == 0,
            str(rows.count()),
        )
        rows.filter(has_text="Light").click()
        open_options = page.locator("#look-rows .look-menu button:visible").all_inner_texts()
        check(
            "a dropdown opens only its own options",
            open_options[:2] == ["none", "Soft window light"] and len(open_options) == 6,
            str(open_options),
        )
        # The row is read where the click lands, by the page. A read taken before the click is
        # not that: when the chip is covered at the moment of the click, Playwright scrolls to
        # another alignment and clicks again, and a read from before it measures that scroll
        # (-118 px here, with the page holding the row still). The chip is covered for a moment
        # on purpose, so every run takes that retry.
        overcast = page.locator("#look-rows .look-menu button", has_text="Overcast")
        overcast.evaluate(
            """(chip, row) => {
                 chip.addEventListener('click', () => { window.rowAtClick = row.getBoundingClientRect().top; },
                                       { capture: true, once: true });
                 const box = chip.getBoundingClientRect();
                 const cover = document.createElement('div');
                 cover.style.cssText = 'position: fixed; z-index: 9999; left: ' + box.left + 'px; top: ' + box.top
                   + 'px; width: ' + box.width + 'px; height: ' + box.height + 'px';
                 document.body.append(cover);
                 setTimeout(() => cover.remove(), 150);
               }""",
            rows.filter(has_text="Light").element_handle(),
        )
        overcast.click()
        moved = rows.filter(has_text="Light").bounding_box()["y"] - page.evaluate("window.rowAtClick")
        check("a pick keeps its row under the pointer", abs(moved) <= 1, f"moved {moved:.0f}px")
        check(
            "a pick closes the row and shows in it",
            page.locator("#look-rows .look-menu button:visible").count() == 0
            and "Overcast" in rows.filter(has_text="Light").inner_text(),
        )
        height = round(page.locator("#look").bounding_box()["height"])
        check("closed rows keep Look short", height < 400, f"{height}px for 8 rows")
        tail = page.locator("#look-adds")
        # The prompt's block ends under its Rewrite line, whose cell keeps its height whether or
        # not the line is drawn, so the first letter moves nothing. A model with no Rewrite hides
        # the cell, and a hidden cell has no bottom to measure.
        prompt_end = page.evaluate(
            """() => Math.max(...['#prompt', '#prompt ~ .control-help-cell']
              .map(s => document.querySelector(s)).filter(node => node?.getClientRects().length)
              .map(node => node.getBoundingClientRect().bottom))"""
        )
        tail_box = tail.bounding_box()
        check(
            "the Look text sits right under the prompt",
            visible(page, "#look-adds") and 0 <= tail_box["y"] - prompt_end < 20,
            str(tail_box),
        )
        check(
            "it names the pick and quotes the sentence",
            tail.locator(".chip").all_inner_texts() == ["Overcast \u00d7"] and len(tail.locator("q").inner_text()) > 10,
            tail.inner_text(),
        )
        tail.locator(".chip").click()
        check(
            "its chip unpicks",
            not visible(page, "#look-adds") and "none" in rows.filter(has_text="Light").inner_text(),
        )
        page.evaluate(
            "const g = document.getElementById('guidance'); g.value = 1;"
            " g.dispatchEvent(new Event('input', { bubbles: true }))"
        )
        rows.filter(has_text="Realism").click()
        page.locator("#look-rows .look-menu button", has_text="Real person").click()
        check(
            "Real person raises guidance for its avoid part",
            page.input_value("#guidance") == "2.5" and "airbrushed skin" in tail.locator(".look-avoids").inner_text(),
            f"{page.input_value('#guidance')}, {tail.inner_text()!r}",
        )
        check(
            "the negative field shows what the Look adds",
            page.input_value("#negative") == "" and "airbrushed skin" in page.inner_text("#negative-look"),
            page.inner_text("#negative-look"),
        )
        tail.locator(".chip").click()
        check("unpicking it clears that line", not visible(page, "#negative-look"))
        check("unpicking it puts guidance back", page.input_value("#guidance") == "1", page.input_value("#guidance"))

        page.click("label[for=mode-edit]")
        check("guidance hides in edit", not visible(page, "#guidance"))
        check("edit guidance starts at the spec default", page.input_value("#cfg") == "1", page.input_value("#cfg"))
        page.locator("#cfg").fill("4")
        page.click("label[for=mode-generate]")
        page.click("label[for=mode-edit]")
        check(
            "a chosen edit guidance survives mode switches", page.input_value("#cfg") == "4", page.input_value("#cfg")
        )
        page.locator("#cfg").fill("1")
        check(
            "edit calls its scale Guidance too",
            page.inner_text("label[for=cfg]") == "Guidance" and page.get_attribute("#cfg", "type") == "range",
        )
        check(
            "the edit summary says guidance",
            "guidance" in (page.text_content("#advanced-values") or ""),
            page.text_content("#advanced-values"),
        )
        edits = page.locator("#edit-sizes button").all_inner_texts()
        check("edit sizes use the same labels", edits == ["Match", "0.3 MP", "0.6 MP", "1 MP", "1.8 MP"], str(edits))
        page.click("label[for=mode-generate]")

        rows.filter(has_text="Light").click()
        page.locator("#look-rows .look-menu button", has_text="Overcast").click()
        rows.filter(has_text="Realism").click()
        page.locator("#look-rows .look-menu button", has_text="Real person").click()
        page.fill("#prompt", "a lighthouse")
        page.fill("#negative", "blur")
        page.click("#go")
        page.wait_for_function("document.querySelectorAll('#strip .frame:not(.pending)').length === 1")
        sent = qwen.jobs[-1]
        check(
            "the model gets the Look after the prompt",
            sent.prompt.startswith("a lighthouse. Overcast sky") and "An everyday photo" in sent.prompt,
            sent.prompt,
        )
        check(
            "the negative is the typed one, then the Look's avoid part",
            sent.options["negative"].startswith("blur, beauty filter") and sent.options["guidance"] == 2.5,
            f"{sent.options['negative']!r}, {sent.options['guidance']}",
        )
        check(
            "the caption shows what the model got, the Look muted",
            page.inner_text(".prompt-line") == sent.prompt
            and page.inner_text(".prompt-line .look-said").startswith("Overcast sky"),
            f"{page.inner_text('.prompt-line')!r} vs {sent.prompt!r}",
        )
        # The prompt and the Look stay, by the user's decisions of 2026-12-11 and 2026-12-12,
        # so the next run is one press. The negative tunes one run, so it goes.
        check(
            "a run keeps the prompt and the Look, and empties the negative",
            page.input_value("#prompt") == "a lighthouse"
            and page.input_value("#negative") == ""
            and tail.locator(".chip").all_inner_texts() == [f"Overcast {TIMES}", f"Real person {TIMES}"],
            f"{page.input_value('#prompt')!r}, {tail.inner_text()!r}, {page.input_value('#negative')!r}",
        )
        # Unpicked here, so Reuse prompt has the Look to bring back.
        page.evaluate("formApi.setLook({})")
        check("the Look unpicks", tail.locator(".chip").count() == 0, tail.inner_text())
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Reuse prompt").click()
        check(
            "Reuse prompt brings back the text, the Look and the negative",
            page.input_value("#prompt") == "a lighthouse"
            and tail.locator(".chip").all_inner_texts() == [f"Overcast {TIMES}", f"Real person {TIMES}"]
            and page.input_value("#negative") == "blur",
            f"{page.input_value('#prompt')!r}, {tail.inner_text()!r}, {page.input_value('#negative')!r}",
        )
        page.click("label[for=mode-edit]")
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Reuse prompt").click()
        check(
            "in a mode without that Look, Reuse prompt brings it back as text",
            page.input_value("#prompt") == sent.prompt and not visible(page, "#look-adds"),
            page.input_value("#prompt"),
        )
        page.click("label[for=mode-generate]")

        page.click("#backend-toggle")
        check(
            "the menu marks the current model",
            # The row's name, not the row's text: the text carries the description
            # the picker draws under the name, and the name is pinned on the row.
            page.locator("#backend-menu [aria-checked=true]").get_attribute("aria-label") == "Qwen-Image-2.1",
            page.locator("#backend-menu [aria-checked=true]").inner_text().replace("\n", " ")[:60],
        )
        page.get_by_role("menuitemradio", name="Tiny").click()
        page.wait_for_function("STUDIO.backend.id === 'tiny'")
        check("a switch reloads on the new backend", page.inner_text("h1") == "Tiny", page.inner_text("h1"))
        check("the caret stays with three backends", page.locator("#backend-toggle .icon").is_visible())
        check("an undeclared mode is disabled", page.is_disabled("#mode-edit"))
        # The two built-in modes are the page's own tabs, and their words are translated
        # with the rest of the page. The backend's label names the mode for its own callers.
        check(
            "the built-in modes keep the page's own labels",
            page.inner_text("label[for=mode-generate]").strip() == "Generate",
            page.inner_text("label[for=mode-generate]"),
        )
        check("the prompt hint comes from the spec", page.get_attribute("#prompt", "placeholder") == "Tiny prompt hint")
        check("no templates button without templates", not visible(page, "#templates-toggle"))
        check("no Look without Looks", not visible(page, "#look"))
        check("no size field without a size param", not visible(page, "#size-field"))
        if page.get_attribute("#advanced", "open") is None:
            page.click("#advanced summary")
        check("steps show", visible(page, "#steps"))
        check("guidance hides", not visible(page, "#guidance"))
        check("the negative prompt hides", not visible(page, "#negative"))
        check(
            "steps take the spec range",
            page.get_attribute("#steps", "max") == "9" and page.input_value("#steps") == "5",
            page.input_value("#steps"),
        )
        check(
            "no time estimate without an estimate",
            "about" not in page.inner_text("#go-sub"),
            page.inner_text("#go-sub"),
        )
        page.click("#count-toggle")
        check("the count menu stops at max_batch", page.locator("#count-menu [role=menuitemradio]").count() == 2)
        page.keyboard.press("Escape")
        page.fill("#prompt", "a teal square")
        page.click("#go")
        # A model switch keeps the gallery. An earlier result may finish restoring
        # before or after this run, so wait for this backend's result, not a total.
        page.wait_for_function(
            "!document.body.classList.contains('busy') && gallery.some(entry => entry.backendId === 'tiny')"
        )
        check(
            "a run reaches the tiny backend",
            len(tiny.jobs) == 1 and tiny.jobs[0].options == {"steps": 5},
            str(tiny.jobs[0].options if tiny.jobs else None),
        )
        check("the film edge names the backend", "TINY" in page.inner_text(".stage"))
        # A generate-only backend has no edit mode to switch to. Krea 2 is one: before the
        # stage asked, Edit this checked a disabled radio and the form threw on a missing mode.
        expect(page.get_by_role("button", name="Edit this", exact=True)).to_have_count(0)
        check(
            "a backend with no edit mode offers no Edit this",
            page.get_by_role("button", name="Edit this", exact=True).count() == 0
            and page.get_by_role("button", name="More actions").count() == 1,
        )

        # A backend that shares the templates and takes one picture, but declares no
        # region: the tool, and the one template whose whole point is a mask, stay
        # away, and the rest of the templates are still offered.
        page.click("#backend-toggle")
        page.get_by_role("menuitemradio", name="Plain").click()
        page.wait_for_function("STUDIO.backend.id === 'plain'")
        check(
            "the plain backend keeps the page's own mode labels too",
            page.inner_text("label[for=mode-edit]").strip() == "Edit",
            page.inner_text("label[for=mode-edit]"),
        )
        page.fill("#prompt", "a plain square")
        page.click("#go")
        page.wait_for_function("document.querySelectorAll('#strip .frame:not(.pending)').length >= 1")
        page.locator("#strip .frame").first.click()
        page.get_by_role("button", name="Edit this", exact=True).click()
        # Wait on the state the tool would need, not on the print: the print is there
        # from the previous view, so asserting as soon as it appears would pass
        # before this view has rendered at all.
        page.wait_for_function(
            "() => references.length === 1 && references[0].source === view && references[0].width > 0"
        )
        check(
            "a mode without region_marking offers no brush, on a frame from its own strip",
            page.locator(".shot .region-mark").count() == 0 and page.locator(".region-tools").count() == 0,
            f"{page.locator('.shot .region-mark').count()} canvases",
        )
        # By id: the video workspace has a Templates button of its own, and the image form is
        # hidden rather than absent while the video is in front.
        page.locator("#templates-toggle").click()
        names = " ".join(page.locator("#templates [role=menuitem]").all_inner_texts())
        page.keyboard.press("Escape")
        check(
            "and no template that names a region, while the others are offered",
            "Mark a region" not in names and "Change a color or material" in names,
            names[:60],
        )
        # H3 offers its named sizes in both modes and Match only in Edit.
        page.click("label[for=mode-generate]")
        page.click("#backend-toggle")
        page.get_by_role("menuitemradio", name="MiniMax H3-Image", exact=True).click()
        page.wait_for_function("STUDIO.backend.id === 'minimax_h3_image'")
        shapes = "nodes => nodes.map(node => node.dataset.ratio)"
        options = "nodes => nodes.map(node => node.value)"
        drawn = page.locator("size-chips button").evaluate_all(shapes)
        check("a mode without Match draws no Match chip", "match" not in drawn and "16:9" in drawn, str(drawn))
        page.click("label[for=mode-edit]")
        offered = page.locator("#size option").evaluate_all(options)
        check(
            "the size list follows the mode in use",
            "match" in offered and "1024x1024" in offered and "2560x1440" in offered,
            str(offered),
        )
        # Edit opens on its own default, Match, so a non-square picture is not edited square.
        check(
            "Edit opens on its own size, Match",
            page.input_value("#size") == "match",
            page.input_value("#size"),
        )
        drawn = page.locator("size-chips button").evaluate_all(shapes)
        check("a mode with Match draws the Match chip", "match" in drawn, str(drawn))
        page.locator('size-chips button[data-ratio="match"]').click()
        while page.locator("#thumbs button.remove").count():
            page.locator("#thumbs button.remove").first.click()
        expect(page.locator("#size-caption")).to_have_text("Add the first reference to match its dimensions")
        caption = page.inner_text("#size-caption")
        check(
            "Match asks for the first reference",
            caption == "Add the first reference to match its dimensions",
            caption,
        )
        files = []
        for name, dimensions in (("first.png", (1600, 900)), ("second.png", (512, 512))):
            content = io.BytesIO()
            Image.new("RGB", dimensions, "blue").save(content, format="PNG")
            files.append({"name": name, "mimeType": "image/png", "buffer": content.getvalue()})
        page.set_input_files("#reference", files)
        page.wait_for_function("() => references.length === 2 && references.every(ref => ref.width > 0)")
        expect(page.locator("#size-caption")).to_have_text(f"1600 {TIMES} 900")
        caption = page.inner_text("#size-caption")
        check("Match captions the first reference dimensions", caption == f"1600 {TIMES} 900", caption)
        page.evaluate("""() => {
          document.querySelector('#size option[value=match]').textContent = 'Localized text';
          document.querySelector('#size').dispatchEvent(new Event('change', {bubbles: true}));
        }""")
        expect(page.locator("#size-caption")).to_have_text(f"1600 {TIMES} 900")
        caption = page.inner_text("#size-caption")
        check("Match behavior does not depend on its label", caption == f"1600 {TIMES} 900", caption)
        page.fill("#prompt", "change the color")
        page.evaluate("""() => {
          const count = document.getElementById('count');
          count.value = '1';
          count.dispatchEvent(new Event('change', {bubbles: true}));
        }""")
        mode = minimax_h3_image_capabilities().mode("edit")
        expected = estimate_image(
            mode, mode.parse_options({"size": "match", "steps": "6"}), ((1600, 900), (512, 512)), 1
        )
        shown = seconds(page.inner_text("#go-sub"))
        check(
            "Match browser and plan estimates agree",
            expected.total_seconds is not None and abs(shown - expected.total_seconds) <= 5,
            f"{shown}s and {expected.total_seconds}s",
        )
        page.evaluate("""() => {
          const model = STUDIO.modes.find(mode => mode.id === 'edit').estimate;
          Object.assign(model, {step_cost: 1, exponent: 1, overhead: 0, per_reference: 0, per_reference_ratio: 0});
          document.getElementById('steps').dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        check(
            "Match estimate uses the first reference area",
            seconds(page.inner_text("#go-sub")) == 10,
            page.inner_text("#go-sub"),
        )
        # An engine that attends to every reference pixel: each reference joins the output at its
        # short edge bounded into 1000 to 2000, and pays 2 s. The page and the plan must agree.
        page.evaluate("""() => {
          const model = STUDIO.modes.find(mode => mode.id === 'edit').estimate;
          Object.assign(model, {reference_short_edge: [1000, 2000], per_reference_seconds: 2});
          document.getElementById('steps').dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        attending = replace(
            mode,
            estimate=replace(
                mode.estimate,
                step_cost=1,
                exponent=1,
                overhead=0,
                per_reference=0,
                per_reference_ratio=0,
                fixed_parts=(),
                reference_short_edge=(1000, 2000),
                per_reference_seconds=2,
            ),
        )
        expected = estimate_image(
            attending, attending.parse_options({"size": "match", "steps": "6"}), ((1600, 900), (512, 512)), 1
        )
        shown = seconds(page.inner_text("#go-sub"))
        check(
            "reference pixels and encodes: browser and plan estimates agree",
            expected.total_seconds is not None and abs(shown - expected.total_seconds) <= 1,
            f"{shown}s and {expected.total_seconds}s",
        )
        # One host runs one build of a model, so a second H3-Image entry no longer exists.
        # Switch away and back to prove the form resets on a model change.
        page.click("#backend-toggle")
        page.get_by_role("menuitemradio", name="Qwen-Image-2.1", exact=True).click()
        page.wait_for_function("STUDIO.backend.id === 'qwen_image_2_1'")
        page.click("#backend-toggle")
        page.get_by_role("menuitemradio", name="MiniMax H3-Image", exact=True).click()
        page.wait_for_function("STUDIO.backend.id === 'minimax_h3_image'")
        page.click("label[for=mode-edit]")
        page.locator('size-chips button[data-ratio="match"]').click()
        while page.locator("#thumbs button.remove").count():
            page.locator("#thumbs button.remove").first.click()
        expect(page.locator("#size-caption")).to_have_text("Add the first reference to match its dimensions")
        page.set_input_files("#reference", files)
        page.wait_for_function("() => references.length === 2 && references.every(ref => ref.width > 0)")
        expect(page.locator("#size-caption")).to_have_text(f"1600 {TIMES} 900")
        caption = page.inner_text("#size-caption")
        check(
            "Match captions the first reference dimensions after a model switch",
            caption == f"1600 {TIMES} 900",
            caption,
        )
        page.click("label[for=mode-generate]")
        offered = page.locator("#size option").evaluate_all(options)
        check(
            "the first mode's sizes come back with the mode",
            "match" not in offered and page.input_value("#size") == "1024x1024",
            f"{page.input_value('#size')} of {offered}",
        )
        check("no page errors", not errors, "; ".join(errors))
    server.shutdown()
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
