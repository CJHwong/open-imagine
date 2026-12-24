"""The page's one list of model licenses, held against the models and the media that ship."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
APP = ROOT / "studio/l4_frameworks_and_drivers/web/app"
GATEWAYS = ROOT / "studio/l3_interface_adapters/gateways"


def test_every_model_has_a_license_entry() -> None:
    source = (APP / "licenses.js").read_text()
    listed = {name for ids in re.findall(r"ids: \[([^\]]+)\]", source) for name in re.findall(r"'(\w+)'", ids)}
    offered = {
        name
        for kind in ("image", "video", "voice", "music")
        for path in (GATEWAYS / kind).rglob("*.py")
        for name in re.findall(r"backend_id(?:: str)?\s*=\s*\"(\w+)\"", path.read_text())
    }
    assert "minimax_h3_flash" in offered
    assert offered <= listed


def test_the_examples_ship_only_the_three_chosen_clips() -> None:
    """MiniMax H3 made them, and its license limits where they may be shown. A new clip needs its own decision."""
    clips = {path.name for path in (APP / "examples").rglob("*") if path.suffix in {".mp4", ".webm", ".mov"}}
    assert clips == {"boat.mp4", "noodles.mp4", "potter.mp4"}
