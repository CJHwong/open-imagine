"""Check song estimates, Unicode and seed bounds on an all-backends stub."""

import sys

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page()
    page.goto(f"http://127.0.0.1:{sys.argv[1]}/old?workspace=music&lang=en")
    style = page.locator("#music-style")
    page.wait_for_function("document.querySelector('#music-studio')?.capabilities")
    maximum = page.locator("#music-studio").evaluate("s => s.capabilities.max_style_characters")
    style.fill("🌸" * maximum)
    expect(style).to_have_value("🌸" * maximum)
    expect(page.locator("#music-generate")).to_be_enabled()
    style.fill("🌸" * maximum + "x")
    expect(page.locator("#music-generate")).to_be_disabled()
    expect(page.locator("#music-go-sub")).to_contain_text("Style has")
    style.fill("Chamber pop")
    page.locator("#music-lyrics").fill("春🌸")
    page.locator(".music-advanced-fields > summary").click()
    page.locator("#music-count").select_option("2")
    seed = page.locator("#music-seed")
    run = page.locator("#music-generate")
    seed.fill("4294967295")
    expect(run).to_be_disabled()
    expect(page.locator("#music-go-sub")).to_contain_text("4294967294")
    seed.fill("4294967294")
    expect(run).to_be_enabled()
    expect(page.locator("#music-lyrics-count")).to_contain_text("2 /")
    expected = page.evaluate("""async () => {
      const {spell} = await import('/page/lib/time-format.js');
      const e = document.querySelector('#music-studio').capabilities.estimate;
      return 'about ' + spell(2*(e.generate_base_seconds + e.generate_seconds_per_lyric_character * 2));
    }""")
    expect(page.locator("#music-go-sub")).to_have_text(expected)
    with page.expect_request("**/music/operations") as request:
        run.click()
    assert request.value.post_data_json["items"] == [{"seed": 4294967294}, {"seed": 4294967295}]
    browser.close()
print("PASS Music seed boundary, Unicode lyrics and two-song estimate")
