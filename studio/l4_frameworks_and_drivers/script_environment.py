"""Ask uv whether an engine script's environment is built, without building it.

uv keeps one environment per script path, so a deploy into a new directory starts with none,
and a header change leaves the old one behind. A dry run offline answers both in about 10 ms.
"""

import subprocess

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways.preparation import uv_path

READY_PREFIX = "Would use script environment"
CHANGES = (" + ", " - ")
ADVICE = ("warning:", "hint:")


def environment_gap(script: str, python: str = "", *, run=subprocess.run) -> str | None:
    """Why the run of `script` would have to build its environment first, or None when it
    would not. The reason is uv's own first line, so a reworded uv shows up as a label."""
    try:
        launcher = uv_path()
    except StudioError as error:
        return str(error)
    command = [launcher, "sync", *(("--python", python) if python else ()), "--script", script]
    result = run([*command, "--dry-run", "--offline"], capture_output=True, text=True)
    report = "\n".join(_without_warnings(result.stderr or ""))
    if result.returncode == 0 and is_built(report):
        return None
    first = report.splitlines()[0] if report else f"uv exited {result.returncode}"
    return "not built" if first.startswith("Would create") else first


def is_built(report: str) -> bool:
    """uv names the environment first, then each package it would change. A `~` line is a
    reinstall at the same version, which uv reports for some CUDA wheels on every sync, so
    it does not count as a change."""
    lines = _without_warnings(report)
    if not lines or not lines[0].startswith(READY_PREFIX):
        return False
    return not any(line.startswith(CHANGES) for line in lines)


def _without_warnings(report: str) -> list[str]:
    """uv's report, less its warnings. A studio started by `uv run` has `VIRTUAL_ENV` set, and
    uv warns on every script sync that it ignores it. From 0.13.17, uv puts the advice of
    that warning on an indented `hint:` line of its own."""
    return [line for line in report.strip().splitlines() if not line.lstrip().startswith(ADVICE)]
