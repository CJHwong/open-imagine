"""Every engine script resolves to the versions it was proven with, whenever it is built.

uv builds a script's environment from its PEP 723 header on first use, and again after each
deploy. A range there resolves to whatever is newest that day: a loose `transformers` once
pulled a release that broke H3-Image loading, on a machine where the same header had worked.
"""

import re
import tomllib
from pathlib import Path

import pytest

import studio

STUDIO = Path(studio.__file__).parent
EXACT = re.compile(r"^[A-Za-z0-9_.\-]+(\[[^\]]*\])?==[^,<>=!~*]+$")
COMMIT = re.compile(r"^[A-Za-z0-9_.\-]+ @ git\+\S+@[0-9a-f]{40}(#subdirectory=\S+)?$")
# The PyTorch wheel index publishes no upload times, so `exclude-newer` rejects every
# package uv would take from it. A script that reads that index relies on its exact pins.
PYTORCH_INDEX = "download.pytorch.org"


def scripts() -> list[Path]:
    return sorted(path for path in STUDIO.rglob("*.py") if "\n# /// script\n" in f"\n{path.read_text()}")


def metadata(path: Path) -> dict:
    header = path.read_text().split("# /// script\n", 1)[1].split("\n# ///", 1)[0]
    return tomllib.loads("\n".join(line.removeprefix("# ").removeprefix("#") for line in header.splitlines()))


def test_the_studio_has_engine_scripts():
    assert len(scripts()) >= 18


@pytest.mark.parametrize("path", scripts(), ids=lambda path: path.name)
def test_each_dependency_names_one_version_or_one_commit(path):
    loose = [
        dependency
        for dependency in metadata(path)["dependencies"]
        if not EXACT.match(dependency.split(";")[0].strip()) and not COMMIT.match(dependency.strip())
    ]

    assert loose == []


@pytest.mark.parametrize("path", scripts(), ids=lambda path: path.name)
def test_each_script_off_the_pytorch_index_freezes_its_sub_dependencies(path):
    uv = metadata(path).get("tool", {}).get("uv", {})
    if PYTORCH_INDEX in str(uv):
        assert "exclude-newer" not in uv
        return

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00Z", uv.get("exclude-newer", ""))
