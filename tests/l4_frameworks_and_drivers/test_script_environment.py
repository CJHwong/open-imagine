import subprocess

import pytest

from studio.l1_entities.errors import StudioError
from studio.l4_frameworks_and_drivers import script_environment
from studio.l4_frameworks_and_drivers.script_environment import environment_gap, is_built

# Each report is what uv 0.13.8 wrote, on the DGX Spark or the Mac, for that state.
UNCHANGED = """Would use script environment at: /home/me/.cache/uv/environments-v2/eng-d020e1625c5f805f
Resolved 1 package in 0.91ms
Checked 1 package in 0.05ms
Would make no changes"""
CUDA_REINSTALL = """Would use script environment at: .cache/uv/environments-v2/ltx25-cuda-child-4e67175cca1719f9
Resolved 80 packages in 11ms
Would uninstall 1 package
Would install 1 package
 ~ nvidia-cusparselt-cu13==0.8.1"""
EDITED = """Would use script environment at: /home/me/.cache/uv/environments-v2/eng-d020e1625c5f805f
Resolved 1 package in 0.95ms
Would uninstall 1 package
Would install 1 package
 - six==1.16.0
 + six==1.17.0"""
NEW_PATH = """Would create script environment at: .cache/uv/environments-v2/qwen21-cuda-child-e3f9ebabf5f359af
Resolved 75 packages in 10ms
Would install 75 packages
 + accelerate==1.16.0"""
UNDER_UV_RUN = (
    "warning: `VIRTUAL_ENV=.venv` does not match the script environment path "
    "`/Users/me/.cache/uv/environments-v2/auk-child-88ee847c02d06459` and will be ignored; use "
    "`--active` to target the active environment instead\n" + UNCHANGED
)
# uv 0.13.17 moved the advice of the same warning to a line of its own.
UNDER_UV_RUN_WITH_HINT = (
    "warning: `VIRTUAL_ENV=.venv` does not match the script environment path "
    "`/Users/me/.cache/uv/environments-v2/auk-child-88ee847c02d06459` and will be ignored\n"
    "  hint: Use `--active` to target the active environment instead\n" + UNCHANGED
)
OFFLINE = """Would use script environment at: /home/me/.cache/uv/environments-v2/eng-d020e1625c5f805f
error: No solution found when resolving dependencies"""


def answer(code, report, seen=None):
    def run(command, **_):
        if seen is not None:
            seen.append(command)
        return subprocess.CompletedProcess(command, code, "", report)

    return run


@pytest.mark.parametrize("report", [UNCHANGED, CUDA_REINSTALL, UNDER_UV_RUN, UNDER_UV_RUN_WITH_HINT])
def test_an_environment_uv_would_not_change_is_built(report):
    assert is_built(report)


@pytest.mark.parametrize("report", [EDITED, NEW_PATH, "", "Some line a newer uv writes"])
def test_an_environment_uv_would_create_or_change_or_cannot_read_is_not_built(report):
    assert not is_built(report)


def test_the_check_asks_uv_offline_for_a_dry_run_with_the_run_s_python(monkeypatch):
    monkeypatch.setattr(script_environment, "uv_path", lambda: "/bin/uv")
    seen = []

    assert environment_gap("/s/child.py", "3.12", run=answer(0, CUDA_REINSTALL, seen)) is None
    assert environment_gap("/s/child.py", run=answer(0, UNCHANGED, seen)) is None
    assert seen == [
        ["/bin/uv", "sync", "--python", "3.12", "--script", "/s/child.py", "--dry-run", "--offline"],
        ["/bin/uv", "sync", "--script", "/s/child.py", "--dry-run", "--offline"],
    ]


def test_a_gap_reads_not_built_for_a_new_path_and_uv_s_own_line_otherwise(monkeypatch):
    monkeypatch.setattr(script_environment, "uv_path", lambda: "/bin/uv")

    assert environment_gap("/s/child.py", run=answer(0, NEW_PATH)) == "not built"
    assert environment_gap("/s/child.py", run=answer(0, EDITED)) == EDITED.splitlines()[0]
    assert environment_gap("/s/child.py", run=answer(1, OFFLINE)) == OFFLINE.splitlines()[0]
    assert environment_gap("/s/child.py", run=answer(2, "")) == "uv exited 2"


def test_a_missing_uv_is_the_gap(monkeypatch):
    def missing():
        raise StudioError("uv is not on this machine")

    monkeypatch.setattr(script_environment, "uv_path", missing)

    assert environment_gap("/s/child.py") == "uv is not on this machine"


@pytest.mark.parametrize("under_uv_run", [UNDER_UV_RUN, UNDER_UV_RUN_WITH_HINT])
def test_uv_s_warning_about_the_studio_s_own_environment_is_not_the_reason(monkeypatch, under_uv_run):
    monkeypatch.setattr(script_environment, "uv_path", lambda: "/bin/uv")
    warned = under_uv_run.replace(UNCHANGED, NEW_PATH)

    assert environment_gap("/s/child.py", run=answer(0, under_uv_run)) is None
    assert environment_gap("/s/child.py", run=answer(0, warned)) == "not built"
