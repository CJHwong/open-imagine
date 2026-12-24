"""One number format: lengths and run times in seconds, a clock only on a player, GB on disk.

Run against a stub that offers every backend, so the check can switch models:

    uv run studio --stub --all-backends --port <port>
    uv run --with playwright python tests/e2e/verify_number_format.py <port>
"""

import json
import sys

from playwright.sync_api import sync_playwright

# 12 GiB of weights on disk. The download footer reads it as 12.9 GB, so Settings must too.
DISK_BYTES = 12 * 1024**3

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


HELPERS = """async () => {
  const time = await import('/page/lib/time-format.js');
  return {
    short: time.seconds?.(8.25), whole: time.seconds?.(5), zero: time.seconds?.(0),
    long: time.seconds?.(285), minutes: time.seconds?.(120), roundsUp: time.seconds?.(59.97),
    overLimit: time.seconds?.(346 / 24, 2), limit: time.seconds?.(345 / 24, 2),
    clockShort: time.clock?.(3.4), clockLong: time.clock?.(285), estimate: time.spell(10),
  };
}"""


def helpers(page, language):
    page.goto(f"{BASE}/old?lang={language}&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    return page.evaluate(HELPERS)


def check_helpers(page):
    english = helpers(page, "en")
    expected = {
        "short": "8.3 s",
        "whole": "5 s",
        "zero": "0 s",
        "long": "4 min 45 s",
        "minutes": "2 min",
        "roundsUp": "1 min",
        "clockShort": "0:03",
        "clockLong": "4:45",
        "estimate": "10 s",
    }
    for key, value in expected.items():
        check(f"en length helper {key} reads {value!r}", english.get(key) == value, english.get(key))
    # A 346-frame clip against the 345-frame H3 limit: one decimal read 14.4 s against 14.4 s.
    check(
        "a limit message tells an over-long clip from its limit",
        (english.get("overLimit"), english.get("limit")) == ("14.42 s", "14.38 s"),
        (english.get("overLimit"), english.get("limit")),
    )
    chinese = helpers(page, "zh-TW")
    check("zh-TW length reads 秒, never s", chinese.get("short") == "8.3 秒", chinese.get("short"))
    check("zh-TW long length reads 分 and 秒", chinese.get("long") == "4 分 45 秒", chinese.get("long"))


def switch(page, name):
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    if page.locator("#backend-toggle .name").inner_text().strip() == name:
        return
    page.click("#backend-toggle")
    page.get_by_role("menuitemradio", name=name, exact=True).click()
    page.wait_for_function(
        "name => document.querySelector('#backend-toggle .name')?.innerText.trim() === name"
        " && document.querySelector('#backend-toggle').getAttribute('aria-busy') === 'false'",
        arg=name,
        timeout=60000,
    )


def check_lora_range(page):
    switch(page, "FLUX3 Image Klein")
    page.locator("label[for=mode-edit]").click()
    page.wait_for_timeout(300)
    if page.locator("#advanced").get_attribute("open") is None:
        page.click("#advanced summary")
    notes = page.locator("#lora-picks .lora-field").all_inner_texts()
    check("the Restore LoRA is offered in Edit", bool(notes), notes)
    check(
        "a LoRA range whose ends are equal says nothing",
        all("1.00 to 1.00" not in note and "Suggested 1.0 to 1.0" not in note for note in notes),
        notes,
    )
    check("a strength reads one way, 1.0 and never 1.00", all("1.00" not in note for note in notes), notes)


def check_megapixels(page):
    switch(page, "MiniMax H3-Image")
    page.locator("label[for=mode-generate]").click()
    chips = [text for text in page.locator("tier-sizes button").all_inner_texts() if text.endswith(" MP")]
    largest = max(chips, key=lambda text: float(text.split()[0])) if chips else ""
    page.click("#backend-toggle")
    item = page.get_by_role("menuitemradio", name="MiniMax H3-Image", exact=True)
    description = item.inner_text()
    page.keyboard.press("Escape")
    check(
        "the picker names the largest size the way its chip does",
        bool(largest) and "up to " + largest in description,
        (largest, description),
    )


def check_video(page):
    page.goto(f"{BASE}/old?lang=en&workspace=video")
    page.wait_for_selector("#video-duration-value")
    page.wait_for_function("document.querySelector('#video-duration-value').innerText.trim() !== ''")
    value = page.inner_text("#video-duration-value").strip()
    check("the video length reads like every other length", value.endswith(" s") and "sec" not in value, value)
    presets = page.locator(".video-duration-presets button").all_inner_texts()
    check("the duration presets read in s", all(text.strip().endswith(" s") for text in presets), presets)


def storage_answer(disk_bytes):
    return lambda route: route.fulfill(
        json={
            "available": True,
            "models": [{"id": "qwen_image_2_1", "name": "Qwen-Image-2.1", "workspace": "image"}],
            "assets": [
                {
                    "id": "weights",
                    "name": "Weights",
                    "kind": "weights",
                    "path": "/models/qwen",
                    "bytes": disk_bytes,
                    "models": ["qwen_image_2_1"],
                    "protected": False,
                }
            ],
        }
    )


def check_storage(page):
    page.route("**/model-storage*", storage_answer(DISK_BYTES))
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    page.locator("#theme-toggle").click()
    page.locator("#settings-tab-storage").click()
    page.wait_for_function("!/^[A-Za-z]+…?$/.test(document.querySelector('#settings-storage-total').innerText.trim())")
    total = page.inner_text("#settings-storage-total").strip()
    check("Settings reads disk bytes in GB of 1e9, as the download footer does", total == "12.9 GB", total)
    style = page.evaluate("getComputedStyle(document.querySelector('#settings-storage-total')).fontVariantNumeric")
    check("the storage total draws lining figures, so 0 is not o", "lining-nums" in style, style)
    numbers = page.evaluate("getComputedStyle(document.querySelector('.num')).fontVariantNumeric")
    check("every .num readout draws lining figures", "lining-nums" in numbers, numbers)
    # New York and Georgia have no lining figures, so lining-nums alone still drew 0 as o.
    face = page.evaluate("getComputedStyle(document.querySelector('#settings-storage-total')).fontFamily")
    check("the storage total uses a face that has lining figures", "sans" in face.split(",")[0], face)


def check_storage_rounding(page):
    page.unroute("**/model-storage*")
    page.route("**/model-storage*", storage_answer(999_950_000))
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    # The page reopens a dialog that was open before the reload.
    if page.get_attribute("#theme-toggle", "aria-expanded") != "true":
        page.locator("#theme-toggle").click()
    page.locator("#settings-tab-storage").click()
    page.wait_for_function("!/^[A-Za-z]+…?$/.test(document.querySelector('#settings-storage-total').innerText.trim())")
    total = page.inner_text("#settings-storage-total").strip()
    check("a size rounds before it picks its unit, so 999,950,000 bytes is 1 GB", total == "1 GB", total)


def check_took(page):
    # The server writes the run time into the page as text ("12"), so a fact that tests for a
    # number dropped Took from every fresh image.
    page.goto(f"{BASE}/old?lang=en&workspace=image")
    page.wait_for_selector("#backend-toggle[aria-busy=false]")
    # The page reopens the Settings dialog the storage check left open.
    if page.get_attribute("#theme-toggle", "aria-expanded") == "true":
        page.keyboard.press("Escape")
    page.locator("label[for=mode-generate]").click()
    page.locator("#prompt").fill("a red bicycle")
    page.locator("#go").click()
    page.wait_for_selector("button.danger.preview-secondary-action", timeout=120000)
    facts = page.locator(".facts").first.inner_text()
    check("a fresh run shows how long it took", "Took " in facts, facts.replace("\n", " "))


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1600})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        check_helpers(page)
        check_video(page)
        check_lora_range(page)
        check_megapixels(page)
        check_storage(page)
        check_storage_rounding(page)
        check_took(page)
        check("no page errors", not errors, json.dumps(errors)[:400])
        browser.close()
    print(f"{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


BASE = f"http://127.0.0.1:{int(sys.argv[1])}"

if __name__ == "__main__":
    main()
