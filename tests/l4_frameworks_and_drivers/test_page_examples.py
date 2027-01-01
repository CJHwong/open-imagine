"""Check that each example on the page has its media files."""

import json
from pathlib import Path

EXAMPLES = Path(__file__).parents[2] / "studio/l4_frameworks_and_drivers/web/app/examples"


def test_the_page_ships_the_media_for_each_example() -> None:
    source = (EXAMPLES / "list.js").read_text()
    entries, _ = json.JSONDecoder().raw_decode(source.split("export const EXAMPLES = ", 1)[1])
    assert entries
    for entry in entries:
        assert (EXAMPLES / entry["file"]).is_file(), entry["file"]
        if "still" in entry:
            assert (EXAMPLES / entry["still"]).is_file(), entry["still"]
