"""Run against a fresh --stub --backend qwen_image_2_1_turbo --all-backends server."""

import sys
from urllib.parse import parse_qs

from playwright.sync_api import expect, sync_playwright

base = f"http://127.0.0.1:{int(sys.argv[1])}"
with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page()
    page.goto(base + "/old")
    page.locator("#prompt").fill("A red apple")
    advanced = page.locator("#advanced > summary")
    advanced.click()
    seed = page.locator("#seed")
    seed.fill("7")
    expect(seed).to_have_accessible_description("")
    advanced.click()
    page.locator("#go").click()
    edit = page.get_by_role("button", name="Edit this", exact=True)
    edit.wait_for(timeout=30000)
    page.wait_for_function("!busy() && !sharedOperation")
    expect(seed).to_have_value("7")
    edit.click()
    expect(page.locator("#thumbs .thumb")).to_have_count(1)
    expect(seed).to_have_value("")
    warning = page.locator("#seed-replay")
    expect(warning).to_be_hidden()
    advanced.click()
    seed.fill("007")
    advanced.click()
    expect(warning).to_be_visible()
    expect(page.locator("#go")).to_be_enabled()
    page.locator("#seed-randomize").click()
    expect(seed).to_have_value("")
    expect(warning).to_be_hidden()
    edit.click()
    expect(seed).to_have_value("")
    advanced.click()
    seed.fill("42")
    edit.click()
    expect(seed).to_have_value("42")
    expect(warning).to_be_hidden()
    seed.fill("7")
    expect(warning).to_be_visible()
    page.locator("#thumbs .remove").first.click()
    expect(warning).to_be_hidden()
    print(
        "PASS Turbo keeps Generate, clears matching and empty Edit seeds, allows a manual override and a different seed"
    )
    # A different model's result does not share the same noise space.
    page.evaluate("editThis({...gallery[0], backendId: 'other'})")
    expect(page.locator("#thumbs .thumb")).to_have_count(1)
    expect(seed).to_have_value("7")
    expect(warning).to_be_hidden()
    edit.click()
    expect(seed).to_have_value("")
    page.evaluate("""() => {
      const draw = crypto.getRandomValues.bind(crypto);
      crypto.getRandomValues = values => values instanceof Uint32Array && values.length === 1
        ? values.fill(window.testDraw ?? 7) : draw(values);
    }""")
    with page.expect_request("**/generate") as single:
        page.locator("#go").click()
    assert parse_qs(single.value.post_data)["seed"] == ["8"]
    page.wait_for_function("!busy() && !sharedOperation && gallery.length === 2", timeout=30000)
    expect(seed).to_have_value("")
    seed.fill("7")
    expect(warning).to_be_visible()
    with page.expect_request("**/generate") as manual:
        page.locator("#go").click()
    assert parse_qs(manual.value.post_data)["seed"] == ["7"]
    page.wait_for_function("!busy() && !sharedOperation && gallery.length === 3", timeout=30000)
    seed.fill("6")
    expect(warning).to_be_hidden()
    page.locator("#count-toggle").click()
    page.get_by_role("menuitemradio", name="2 images", exact=True).click()
    expect(warning).to_be_visible()
    page.locator("#seed-randomize").click()
    page.evaluate("window.testDraw = 6")
    with page.expect_request("**/image/operations") as batch:
        page.locator("#go").click()
    assert [item["seed"] for item in batch.value.post_data_json["items"]] == ["8", "9"]
    page.wait_for_function("!busy() && !sharedOperation && gallery.length === 5", timeout=45000)
    print("PASS single and batch collisions, explicit seed override and cross-model references")
    # One result per reference interleaves the references. Seed 7 at offset 1
    # is safe for reference 0, but seed 7 at offset 0 must move.
    page.evaluate("referFrom({...gallery[0], seed:'91'})")
    expect(page.locator("#thumbs .thumb")).to_have_count(2)
    page.locator("label[for=each-each]").click()
    seed.fill("6")
    expect(warning).to_be_hidden()
    seed.fill("7")
    expect(warning).to_be_visible()
    assert (
        page.evaluate("""() => {
      window.testDraw = 7;
      const args = {seed:'', count:formApi.imageCount()};
      formApi.avoidSeedReplay(args);
      return args.seed;
    }""")
        == "8"
    )
    large = "9007199254740993"
    page.evaluate("seed => editThis({...gallery[0], seed})", large)
    expect(page.locator("#thumbs .thumb")).to_have_count(1)
    seed.fill("9007199254740992")
    expect(warning).to_be_hidden()
    seed.fill("00" + large)
    expect(warning).to_be_visible()
    page.evaluate("strip.drop(gallery[0].id)")
    page.evaluate("drafts.flushed()")
    page.goto(base + "/old?lang=zh-TW")
    expect(page.locator("#thumbs .thumb")).to_have_count(1)
    assert page.evaluate("imageDraft().references.map(r=>[r.sourceBackend,r.sourceSeed])") == [
        ["qwen_image_2_1_turbo", large]
    ]
    expect(warning).to_be_visible()
    expect(warning).to_contain_text("過度銳化")
    print("PASS per-reference order, large decimal seeds and retained provenance after removal and reload")
    if page.evaluate("STUDIO.backends.some(model => model[0] === 'qwen_image_2_1')"):
        for name, backend in [("Qwen-Image-2.1", "qwen_image_2_1"), ("Qwen-Image-2.1-Turbo", "qwen_image_2_1_turbo")]:
            page.locator("#backend-toggle").click()
            page.get_by_role("menuitemradio", name=name, exact=True).click()
            page.wait_for_function("id => STUDIO.backend.id === id && !drafts.loading()", arg=backend)
            expect(page.locator("#thumbs .thumb")).to_have_count(1)
            assert page.evaluate("imageDraft().references[0].sourceSeed") == large
            if backend == "qwen_image_2_1":
                expect(warning).to_be_hidden()
            else:
                expect(warning).to_be_visible()
        print("PASS Turbo provenance follows model switches and warns only on Turbo")
    # A public API seed is returned as a JSON integer. Verify its entire journey
    # through the gallery and back into an edit, including the low bit.
    response = page.request.post(
        base + "/api/v1/operations",
        data={
            "kind": "image",
            "prompt": "A blue square",
            "size": "512x512",
            "seed": large,
        },
    )
    assert response.status == 202, response.text()
    operation = response.json()["id"]
    page.wait_for_function("id => gallery.some(entry => entry.operationId === id)", arg=operation)
    result = page.request.get(base + "/api/v1/operations/" + operation + "/result")
    assert result.json()["images"][0]["seed"] == int(large)
    assert page.evaluate("id => String(gallery.find(entry => entry.operationId === id).seed)", operation) == large
    print("PASS an explicit public API seed reaches the gallery without rounding")
    browser.close()
