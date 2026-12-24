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


def test_the_examples_ship_no_clip() -> None:
    """MiniMax H3 results may not be shown in some countries, and this repository is public."""
    clips = [path.name for path in (APP / "examples").rglob("*") if path.suffix in {".mp4", ".webm", ".mov"}]
    assert clips == []
