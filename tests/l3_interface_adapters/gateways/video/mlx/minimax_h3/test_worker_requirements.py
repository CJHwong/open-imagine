"""Check that dependency updates reach the H3 worker environment."""

import tomllib
from pathlib import Path

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import worker


def test_worker_dependencies_match_engine_requirements():
    worker_path = Path(worker.__file__)
    script = worker_path.read_text()
    header = script.split("# /// script\n", 1)[1].split("\n# ///", 1)[0]
    metadata = tomllib.loads("\n".join(line.removeprefix("# ") for line in header.splitlines()))
    requirements = [
        line
        for line in worker_path.with_name("engine-requirements.txt").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert metadata["dependencies"] == requirements
