"""Exercise both H3 plan contracts and the existing benchmark asset resolver, without a model."""

import json
import shutil

import pytest

from scripts.measure.h3_boundaries import build, cases
from scripts.measure.run_matrix import load_assets, resolve
from studio.l3_interface_adapters.controllers.video_controller import plan_request
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import minimax_h3_cuda_capabilities
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES


def test_two_pins_and_a_picture_use_the_same_assets_but_different_names():
    pair = next(row["machines"] for row in cases() if row["id"] == "h3/labels")
    assert pair["cuda"]["references"] == pair["mlx"]["references"]
    for machine, caps, expected in (
        ("cuda", minimax_h3_cuda_capabilities(), ["<Picture 1>"]),
        ("mlx", CAPABILITIES, ["<Picture 1>", "<Picture 2>", "<Picture 3>"]),
    ):
        payload = pair[machine]
        plan = plan_request(
            {**payload, "references": [], "reference_count": 2, "picture_count": 1}, caps.backend_id, caps
        )
        assert [label for entry in plan.reference_labels for label in entry.labels] == expected
        assert expected[-1] in payload["prompt"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg builds the synthetic video fixtures")
def test_the_boundary_manifest_resolves_and_repeats_the_control_without_an_engine(tmp_path):
    work = tmp_path / "campaign"
    build(work)
    hashes = load_assets(work)
    rows = [json.loads(line) for line in (work / "matrix.jsonl").read_text().splitlines()]
    requests = {row["id"]: resolve(row["machines"]["cuda"], work / "assets", hashes) for row in rows}
    assert len(requests) == len(rows) == 13
    for variant in ("base", "flash"):
        assert requests[f"h3/{variant}/control"] == requests[f"h3/{variant}/recover"]
        assert len(requests[f"h3/{variant}/mixed12"]["references"]) == 12
        assert "source_has_audio" not in requests[f"h3/{variant}/edit"]
