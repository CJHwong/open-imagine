"""Shared Music form spacing and style dropdowns, against a fresh CPU-only stub.

uv run --with playwright python tests/e2e/verify_music_styles.py <port>
"""

import sys

from playwright.sync_api import expect, sync_playwright
from style_controls import open_style_section, pick_style, show_controls, style_menu


def verify_descriptions(page, rows, style):
    descriptions = {}
    for row in rows.all():
        style.fill("My own warm piano")
        for index in range(style_menu(page, row).locator('[role="menuitemradio"]').count() - 1):
            row.locator(".look-row-toggle").click()
            option = style_menu(page, row).get_by_role("menuitemradio").nth(index + 1)
            label = option.inner_text()
            option.click()
            parts = style.input_value().split(", ")
            assert len(parts) == 2 and parts[0] == "My own warm piano"
            sentence = parts[1]
            assert sentence.endswith(".") and 8 <= len(sentence.split()) <= 25, (label, sentence)
            assert "," not in sentence
            expect(row.locator(".look-pick")).to_have_text(label)
            expect(style_menu(page, row).locator('[aria-checked="true"]')).to_have_count(1)
            descriptions[label] = sentence
        row.locator(".look-row-toggle").click()
        style_menu(page, row).get_by_role("menuitemradio").first.click()
        expect(style).to_have_value("My own warm piano")
    return descriptions


def look_row(page, name):
    return page.locator(f'#music-style-presets .look-row:has([data-row="{name}"])')


def verify_warnings(page, style):
    """Wordless is gone, and the form names what Style cannot honour without changing it."""
    lyrics = page.locator("#music-lyrics")
    warning = page.locator("#music-style-warning")
    genre = page.locator("#music-genre-presets")
    assert "music-style-warning" in style.get_attribute("aria-describedby").split()
    expect(warning).to_have_attribute("aria-live", "polite")
    vocals = look_row(page, "Vocals")
    vocals.locator(".look-row-toggle").click()
    names = style_menu(page, vocals).get_by_role("menuitemradio").all_inner_texts()
    style_menu(page, vocals).get_by_role("menuitemradio").first.click()
    assert len(names) == 8 and "Wordless vocals" not in names, names
    old_draft = "My own warm piano, wordless vocals"
    style.fill(old_draft)
    expect(vocals.locator(".look-pick")).to_have_text("none")
    # A Vocals pick once removed the old preset's words as a phrase of its own row.
    pick_style(page, vocals, "Falsetto")
    expect(vocals.locator(".look-pick")).to_have_text("Falsetto")
    assert style.input_value().startswith(old_draft + ", "), style.input_value()
    pick_style(page, vocals, "none")
    expect(style).to_have_value(old_draft)

    lyrics.fill("")
    style.fill("My own warm piano")
    pick_style(page, look_row(page, "Language"), "English")
    with_language = style.input_value()
    expect(warning).to_have_text("The language preset has no effect without lyrics.")
    lyrics.fill("[Verse]\nMorning melody")
    expect(warning).to_have_text("")
    lyrics.fill("")
    expect(warning).to_have_text("The language preset has no effect without lyrics.")
    expect(style).to_have_value(with_language)

    style.fill("My own warm piano")
    lyrics.fill("[Verse]\nMorning melody")
    pick_style(page, genre, "Pop")
    pick_style(page, look_row(page, "Instruments"), "Drums")
    expect(warning).to_have_text("")
    pick_style(page, genre, "Plainchant")
    clash = style.input_value()
    expect(warning).to_have_text("Plainchant and Drums ask for opposite things. Style keeps both.")
    assert "without a drum groove" in clash and "kick and snare" in clash, clash
    pick_style(page, genre, "Ambient")
    pick_style(page, look_row(page, "Tempo"), "Driving")
    expect(warning).to_have_text("Ambient and Driving ask for opposite things. Style keeps both.")
    lyrics.fill("")
    style.fill("My own warm piano")
    expect(warning).to_have_text("")


def main():
    base = f"http://127.0.0.1:{int(sys.argv[1])}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width, height in [(1440, 1000), (390, 844)]:
            page = browser.new_page(viewport={"width": width, "height": height})
            errors = []
            page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
            page.goto(base + "/old?workspace=music")
            show_controls(page)
            style = page.locator("#music-style")
            expect(style).to_be_visible()
            assert page.evaluate("""() => {
              const pairs = [
                ['#music-controls', '#image-controls'],
                ['#music-style', '#prompt'],
                ['label[for="music-style"]', 'label[for="prompt"]'],
                ['#music-style', '#video-prompt']
              ];
              const properties=['paddingTop','paddingRight','paddingBottom','paddingLeft',
                'marginTop','marginBottom','borderRadius','fontSize'];
              return pairs.every(([a,b])=>{
                const left=getComputedStyle(document.querySelector(a));
                const right=getComputedStyle(document.querySelector(b));
                return properties.every(property=>left[property]===right[property]);
              });
            }"""), "Music fields must inherit the shared form spacing and typography"
            expect(page.locator("#music-controls .music-advanced-fields")).to_have_count(1)
            look = page.locator('#music-controls details:has(look-rows[data-form="music"])')
            expect(look).to_have_count(1)
            open_style_section(page, "#music-style-presets")
            rows = page.locator("#music-genre-presets, #music-style-presets .look-row")
            expect(rows.first).to_be_visible()
            assert rows.count() >= 3
            descriptions = verify_descriptions(page, rows, style)
            style.fill("My own warm piano")
            row = rows.first
            row.locator(".look-row-toggle").click()
            option = style_menu(page, row).get_by_role("menuitemradio").nth(1)
            label = option.inner_text()
            option.click()
            added = style.input_value()
            assert added.startswith("My own warm piano") and added != "My own warm piano"
            expect(row.locator(".look-pick")).to_have_text(label)
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio").first.click()
            expect(style).to_have_value("My own warm piano")
            # Keyboard selection follows the same button behavior as pointer selection.
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio").nth(1).focus()
            page.keyboard.press("Enter")
            expect(style).to_have_value(added)
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio").first.click()

            # Each preset row permits one choice without changing other rows or custom text.
            for index in range(rows.count()):
                current = rows.nth(index)
                current.locator(".look-row-toggle").click()
                first = style_menu(page, current).get_by_role("menuitemradio").nth(1)
                first.click()
                before = style.input_value().split(", ")
                current.locator(".look-row-toggle").click()
                second = style_menu(page, current).get_by_role("menuitemradio").nth(2)
                second_label = second.inner_text()
                second.click()
                expect(current.locator(".look-pick")).to_have_text(second_label)
                current.locator(".look-row-toggle").click()
                expect(style_menu(page, current).locator('[aria-checked="true"]')).to_have_count(1)
                expect(style_menu(page, current).get_by_role("menuitemradio").nth(1)).to_have_attribute(
                    "aria-checked", "false"
                )
                expect(style_menu(page, current).get_by_role("menuitemradio").nth(2)).to_have_attribute(
                    "aria-checked", "true"
                )
                assert len(style.input_value().split(", ")) == len(before)
                assert style.input_value().startswith("My own warm piano")
                style_menu(page, current).get_by_role("menuitemradio").first.click()
                expect(current.locator(".look-pick")).to_have_text("none")
                assert len(style.input_value().split(", ")) == len(before) - 1
            expect(style).to_have_value("My own warm piano")
            style.fill("My own warm piano, pop, rock, dreamy")
            expect(row.locator(".look-pick")).to_have_text("Pop")
            row.locator(".look-row-toggle").click()
            expect(style_menu(page, row).locator('[aria-checked="true"]')).to_have_count(1)
            style_menu(page, row).get_by_role("menuitemradio", name="Rock", exact=True).click()
            expect(style).to_have_value("My own warm piano, dreamy, " + descriptions["Rock"])
            expect(row.locator(".look-pick")).to_have_text("Rock")
            expect(rows.nth(1).locator(".look-pick")).to_have_text("Dreamy")
            style.fill("My own warm piano, " + descriptions["Rock"].upper() + ", POP, dreamy")
            expect(row.locator(".look-pick")).to_have_text("Pop")
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio", name="Rock", exact=True).click()
            expect(style).to_have_value("My own warm piano, dreamy, " + descriptions["Rock"])
            expect(rows.nth(1).locator(".look-pick")).to_have_text("Dreamy")
            maximum = page.locator("#music-studio").evaluate("s => s.capabilities.max_style_characters")
            full = "x" * (maximum - len(", pop")) + ", pop"
            style.fill(full)
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio", name="Rock", exact=True).click()
            expect(style).to_have_value(full)
            expect(row.locator(".look-pick")).to_have_text("Pop")
            expect(page.get_by_text("The style is too long to add another preset.", exact=True)).to_be_visible()
            style.fill("My own warm piano")
            row.locator(".look-row-toggle").click()
            style_menu(page, row).get_by_role("menuitemradio").nth(1).click()
            page.locator("#music-studio").evaluate("studio=>studio.storageQueue")
            page.reload()
            show_controls(page)
            expect(style).to_have_value(added)
            style.fill("Completely rewritten by hand")
            look = page.locator('#music-controls details:has(look-rows[data-form="music"])')
            open_style_section(page, "#music-style-presets")
            expect(look.locator(".look-pick.picked")).to_have_count(0)
            verify_warnings(page, style)
            page.locator('label[for="music-mode-plan"]').click()
            expect(page.locator("#music-empty-hint")).to_have_text(
                "Describe the style to create a score. Add lyrics if the score includes vocals."
            )
            expect(
                page.get_by_text("Make a new performance from the reference composition.", exact=True)
            ).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            page.close()
        browser.close()
    print(
        "PASS all preset descriptions, single selection, legacy drafts, mixed sentences, length limit, editing, keyboard, persistence, no wordless preset and style warnings at desktop/mobile"
    )


if __name__ == "__main__":
    main()
