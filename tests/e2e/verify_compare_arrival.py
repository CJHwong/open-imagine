"""Check an Edit arriving across a redraw, with a fresh all-backends Turbo stub."""

import sys

from playwright.sync_api import sync_playwright

with sync_playwright() as tool:
    browser = tool.chromium.launch()
    page = browser.new_page(reduced_motion="no-preference")
    page.goto(f"http://127.0.0.1:{sys.argv[1]}/old")
    page.wait_for_function("Boolean(stage && strip && drafts && !drafts.loading())")
    # Reproduce a result arriving and being rendered again before the next paint.
    page.evaluate("""async () => {
      const src = document.createElement('canvas').toDataURL();
      const item = {id: 91, number: 1, mode:'edit', width:300, height:150, src, before:src, seed:'4', prompt:'Edit'};
      gallery.unshift(item);
      view = item.id;
      await renderStage();
      await renderStage();
    }""")
    divider = page.locator("#image-stage .compare-range")
    assert divider.input_value() == "100"
    page.wait_for_function("Number(document.querySelector('.compare-range').value) < 100")
    middle = int(divider.input_value())
    assert 50 < middle < 100
    page.evaluate("renderStage()")
    assert 50 <= int(divider.input_value()) <= middle
    page.wait_for_function("document.querySelector('.compare-range').value === '50'")
    page.evaluate("renderStage()")
    assert divider.input_value() == "50"
    page.emulate_media(reduced_motion="reduce")
    page.evaluate("delete gallery[0].swept; renderStage()")
    assert divider.input_value() == "50"
    browser.close()
print("PASS Compare starts on the original, stops at the midpoint and respects reduced motion")
