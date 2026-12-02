import sys
from types import SimpleNamespace

import pytest

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways import preparation


def finished(code=0, stderr=""):
    return SimpleNamespace(returncode=code, stderr=stderr)


def test_a_step_that_succeeds_raises_nothing_and_captures_its_output():
    seen = []

    preparation.run_step(
        ["uv", "sync"], "build it", run=lambda command, **options: seen.append((command, options)) or finished()
    )

    assert seen == [(["uv", "sync"], {"capture_output": True, "text": True})]


def test_a_failed_step_names_the_work_and_carries_its_last_lines():
    lines = "\n".join(f"line {number}" for number in range(10))

    with pytest.raises(StudioError) as error:
        preparation.run_step(["uv"], "build the engine", run=lambda command, **options: finished(1, lines))

    assert str(error.value) == "Could not build the engine: line 4 | line 5 | line 6 | line 7 | line 8 | line 9"


@pytest.mark.parametrize("stderr", ["", None])
def test_a_failed_step_that_said_nothing_says_so(stderr):
    with pytest.raises(StudioError, match="Could not fetch it: it said nothing"):
        preparation.run_step(["uv"], "fetch it", run=lambda command, **options: finished(2, stderr))


def test_a_script_environment_builds_with_uv_sync_and_never_runs_the_script(monkeypatch, tmp_path):
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    script = tmp_path / "child.py"
    commands = []

    preparation.build_script_environment(script, run=lambda command, **options: commands.append(command) or finished())

    assert commands == [["/opt/uv/bin/uv", "sync", "--script", str(script)]]


def test_a_failed_environment_build_names_the_script(monkeypatch):
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    with pytest.raises(StudioError, match=r"Could not build the environment of worker\.py: no wheel"):
        preparation.build_script_environment(
            "/somewhere/worker.py", run=lambda command, **options: finished(1, "no wheel")
        )


def test_uv_is_the_one_that_runs_the_studio_made_absolute(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UV", "bin/uv")

    assert preparation.uv_path() == str(tmp_path / "bin" / "uv")


def test_uv_falls_back_to_path(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(preparation.shutil, "which", lambda name: "/usr/local/bin/uv" if name == "uv" else None)

    assert preparation.uv_path() == "/usr/local/bin/uv"


def test_no_uv_refuses_with_the_fix(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(preparation.shutil, "which", lambda name: None)

    with pytest.raises(StudioError, match="Put uv on PATH, or set UV"):
        preparation.uv_path()


def fake_hub(monkeypatch, download):
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))


def test_a_repository_is_fetched_at_its_revision_and_patterns(monkeypatch):
    calls = []
    fake_hub(monkeypatch, lambda repository, **options: calls.append((repository, options)) or "/cache/snapshot")

    found = preparation.fetch_repository("owner/model", revision="abc", allow_patterns=("a/*", "b.json"))

    assert found == "/cache/snapshot"
    assert calls == [("owner/model", {"revision": "abc", "allow_patterns": ["a/*", "b.json"]})]


def test_a_repository_without_patterns_fetches_everything(monkeypatch):
    calls = []
    fake_hub(monkeypatch, lambda repository, **options: calls.append(options) or "/cache/snapshot")

    preparation.fetch_repository("owner/model")

    assert calls == [{"revision": None, "allow_patterns": None}]


def test_a_failed_download_names_the_repository(monkeypatch):
    def refuse(repository, **options):
        raise ConnectionError("no route")

    fake_hub(monkeypatch, refuse)

    with pytest.raises(StudioError, match=r"Could not download owner/model: ConnectionError: no route"):
        preparation.fetch_repository("owner/model")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("owner/name", True),
        ("", False),
        ("/abs/path", False),
        ("~/models/x", False),
        ("./x/y", False),
        ("plain", False),
        ("a/b/c", False),
    ],
)
def test_only_owner_slash_name_reads_as_a_hub_repository(value, expected):
    assert preparation.is_hub_repository(value) is expected


def test_an_engine_environment_is_the_script_and_the_python_its_run_asks_for():
    from studio.l1_entities.model_asset import ModelAsset
    from studio.l3_interface_adapters.gateways.preparation import engine_environment

    assert engine_environment("/s/child.py", "3.12") == ModelAsset(
        "Engine", "/s/child.py", "environment", python="3.12"
    )
    assert engine_environment("/s/worker.py", label="Rewriter engine").python == ""
