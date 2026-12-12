"""Run against a fresh --stub --backend qwen_image_2_1_turbo --all-backends server."""

import sys
from urllib.parse import parse_qs

from playwright.sync_api import expect, sync_playwright

base = f"http://127.0.0.1:{int(sys.argv[1])}"
with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page()
    page.goto(base)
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
    browser.close()
