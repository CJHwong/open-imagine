"""The two things a prepare does for a model whose run starts a script or reads hub weights.

A run never installs a package or downloads a weight. When one did, a first LTX run built 62
packages and a first Rewrite fetched 8 GB of Gemma inside a person's request, and either could
fail there. So a prepare builds each script environment and fetches each repository that the
model's run and its rewriter read, and the run finds them in place.
"""

import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from studio.l1_entities.errors import StudioError
from studio.l1_entities.model_asset import ModelAsset

TAIL_LINES = 6


def uv_path() -> str:
    """The uv that runs the studio, so a script builds with the same version a run uses."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise StudioError("Put uv on PATH, or set UV to the uv executable that runs the studio.")
    return str(Path(found).absolute())


def run_step(command: Sequence[str], what: str, *, run: Callable = subprocess.run) -> None:
    """Run one prepare step to its end, and name it with uv's or the child's last lines when it fails."""
    result = run(list(command), capture_output=True, text=True)
    if result.returncode:
        tail = " | ".join((result.stderr or "").strip().splitlines()[-TAIL_LINES:])
        raise StudioError(f"Could not {what}: {tail or 'it said nothing'}")


def build_script_environment(script: str | Path, *, run: Callable = subprocess.run) -> None:
    """Build the environment a PEP 723 script declares, without running the script.

    `uv sync --script` writes the environment that `uv run --script` then reuses, so the run
    finds every package in place and can stay offline.
    """
    run_step([uv_path(), "sync", "--script", str(script)], f"build the environment of {Path(script).name}", run=run)


def engine_environment(script: str | Path, python: str = "", label: str = "Engine") -> ModelAsset:
    """The environment uv builds for `script`, asked for with the Python its run passes."""
    return ModelAsset(label, str(script), "environment", python=python)


def fetch_repository(
    repository: str, *, revision: str | None = None, allow_patterns: Sequence[str] | None = None
) -> str:
    """Download a hub repository into the cache, or find it there, and return its folder."""
    from huggingface_hub import snapshot_download

    try:
        return snapshot_download(
            repository, revision=revision, allow_patterns=list(allow_patterns) if allow_patterns else None
        )
    except Exception as error:  # the hub raises many types; the person needs the repository named
        raise StudioError(f"Could not download {repository}: {type(error).__name__}: {error}") from error


def is_hub_repository(value: str) -> bool:
    """A setting that names `owner/name` rather than a folder on this machine."""
    return bool(value) and not value.startswith(("/", "~", ".")) and value.count("/") == 1
