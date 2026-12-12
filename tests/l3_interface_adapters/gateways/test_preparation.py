import inspect
import json
import os
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways import preparation


def finished(code=0, stderr="", stdout=""):
    return SimpleNamespace(returncode=code, stderr=stderr, stdout=stdout)


def test_a_step_that_succeeds_raises_nothing_and_captures_its_output():
    seen = []

    preparation.run_step(
        ["uv", "sync"], "build it", run=lambda command, **options: seen.append((command, options)) or finished()
    )

    assert seen == [(["uv", "sync"], {})]


def test_a_step_runs_in_the_group_a_cancel_can_kill_by_default():
    for function in (preparation.run_step, preparation.build_script_environment, preparation.fetch_repository):
        assert inspect.signature(function).parameters["run"].default is preparation.run_in_group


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


def fetched(folder="/cache/snapshot", noise="Fetching 3 files: 100%"):
    return finished(stdout=f"{noise}\n{preparation.FOLDER_MARK}{folder}\n")


def test_a_repository_is_fetched_by_a_child_of_this_python_at_its_revision_and_patterns():
    commands = []

    found = preparation.fetch_repository(
        "owner/model",
        revision="abc",
        allow_patterns=("a/*", "b.json"),
        run=lambda command: commands.append(command) or fetched(),
    )

    assert found == "/cache/snapshot"
    ((python, flag, script, arguments),) = commands
    assert (python, flag, script) == (sys.executable, "-c", preparation.FETCH_CHILD)
    assert json.loads(arguments) == {"repo_id": "owner/model", "revision": "abc", "allow_patterns": ["a/*", "b.json"]}


def test_a_repository_without_patterns_fetches_everything():
    commands = []

    preparation.fetch_repository("owner/model", run=lambda command: commands.append(command) or fetched())

    assert json.loads(commands[0][3]) == {"repo_id": "owner/model", "revision": None, "allow_patterns": None}


def test_a_repository_can_be_fetched_into_a_folder_of_its_own(tmp_path):
    commands = []

    preparation.fetch_repository(
        "owner/model", local_dir=tmp_path, run=lambda command: commands.append(command) or fetched(str(tmp_path))
    )

    assert json.loads(commands[0][3])["local_dir"] == str(tmp_path)


def test_a_failed_download_names_the_repository_and_the_childs_last_words():
    with pytest.raises(StudioError, match=r"Could not download owner/model: ConnectionError: no route"):
        preparation.fetch_repository(
            "owner/model", run=lambda command: finished(1, "progress\nConnectionError: no route")
        )


def test_a_killed_download_that_said_nothing_says_so():
    with pytest.raises(StudioError, match=r"Could not download owner/model: it said nothing"):
        preparation.fetch_repository("owner/model", run=lambda command: finished(-9, ""))


def test_a_download_that_names_no_folder_is_a_failure():
    with pytest.raises(StudioError, match=r"Could not download owner/model: the download named no folder"):
        preparation.fetch_repository("owner/model", run=lambda command: finished(stdout=None))


def test_the_fetch_child_downloads_with_the_arguments_and_marks_the_folder(tmp_path):
    hub = tmp_path / "huggingface_hub.py"
    hub.write_text(
        "def snapshot_download(**arguments):\n"
        "    if arguments['repo_id'] == 'bad/repo':\n"
        "        raise OSError('Repository Not Found for url.\\n\\nCheck the name.')\n"
        "    print('Fetching 3 files')\n"
        "    return '/cache/' + arguments['repo_id']\n"
    )
    environment = {**os.environ, "PYTHONPATH": str(tmp_path)}
    import subprocess

    def child(repository):
        arguments = json.dumps({"repo_id": repository})
        return subprocess.run(
            [sys.executable, "-c", preparation.FETCH_CHILD, arguments],
            capture_output=True,
            text=True,
            env=environment,
            check=False,
        )

    good = child("owner/model")
    assert good.returncode == 0
    assert good.stdout.splitlines()[-1] == preparation.FOLDER_MARK + "/cache/owner/model"
    bad = child("bad/repo")
    assert bad.returncode == 1
    assert bad.stderr.strip() == "OSError: Repository Not Found for url. | Check the name."


class Kills:
    def __init__(self, gone=()):
        self.signalled = []
        self._gone = set(gone)

    def __call__(self, group, number):
        self.signalled.append((group, number))
        if group in self._gone:
            raise ProcessLookupError(group)


def test_a_stop_kills_every_group_the_open_prepare_started():
    kills = Kills(gone={12})
    window = preparation.ProcessGroupInterrupt(kills)
    window.open()
    window.enlist(11)
    window.enlist(12)
    window.enlist(13)
    window.leave(13)

    window.interrupt()

    assert sorted(kills.signalled) == [(11, signal.SIGKILL), (12, signal.SIGKILL)]
    assert window.stopped()


def test_a_group_that_starts_after_the_stop_is_killed_as_it_enlists():
    kills = Kills()
    window = preparation.ProcessGroupInterrupt(kills)
    window.open()
    window.interrupt()

    window.enlist(21)

    assert kills.signalled == [(21, signal.SIGKILL)]


def test_nothing_outside_a_prepare_is_ever_signalled():
    kills = Kills()
    window = preparation.ProcessGroupInterrupt(kills)
    window.enlist(31)  # before any prepare
    window.interrupt()
    window.open()
    window.enlist(32)
    window.close()
    window.enlist(33)  # after the prepare ended

    window.interrupt()

    assert kills.signalled == []
    assert not window.stopped()


def test_a_new_prepare_forgets_the_last_one_and_its_stop():
    kills = Kills()
    window = preparation.ProcessGroupInterrupt(kills)
    window.open()
    window.enlist(41)
    window.interrupt()
    window.open()

    window.enlist(42)

    assert kills.signalled == [(41, signal.SIGKILL)]
    assert not window.stopped()


def test_a_step_runs_to_its_end_and_hands_back_its_output():
    result = preparation.run_in_group([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr)"])

    assert (result.returncode, result.stdout, result.stderr) == (0, "out\n", "err\n")


def test_a_stop_kills_a_running_step_and_the_child_it_started(tmp_path, monkeypatch):
    """uv starts Python under it: killing uv's pid alone would leave the download going."""
    window = preparation.ProcessGroupInterrupt()
    monkeypatch.setattr(preparation, "PREPARE_PROCESSES", window)
    grandchild = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(grandchild)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(60)\n"
    )
    window.open()
    outcome = {}
    step = threading.Thread(
        target=lambda: outcome.update(result=preparation.run_in_group([sys.executable, "-c", script]))
    )
    started = time.monotonic()
    step.start()
    while not grandchild.exists() or not grandchild.read_text():
        assert time.monotonic() - started < 20, "the step never started its child"
        time.sleep(0.02)

    window.interrupt()
    step.join(10)

    assert not step.is_alive()
    assert outcome["result"].returncode == -signal.SIGKILL
    pid = int(grandchild.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.02)
    else:
        raise AssertionError(f"the step's child {pid} outlived the stop")
    window.close()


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


def test_the_folder_line_is_found_under_whatever_the_child_printed_after_it():
    noisy = finished(stdout=f"{preparation.FOLDER_MARK}/cache/snapshot\nwarning: a late line\n")

    assert preparation.fetch_repository("owner/model", run=lambda command: noisy) == "/cache/snapshot"


def test_a_cached_snapshot_is_found_without_the_network(monkeypatch):
    calls = []

    def download(repository, **options):
        calls.append((repository, options))
        return "/cache/snapshot"

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))

    assert preparation.cached_snapshot("owner/model") == "/cache/snapshot"
    assert preparation.cached_snapshot("owner/model", ("a/*",)) == "/cache/snapshot"
    assert calls == [
        ("owner/model", {"local_files_only": True, "allow_patterns": None}),
        ("owner/model", {"local_files_only": True, "allow_patterns": ["a/*"]}),
    ]


def test_a_repository_missing_from_the_cache_asks_for_a_prepare(monkeypatch):
    class LocalEntryNotFoundError(Exception):
        pass

    def download(repository, **options):
        raise LocalEntryNotFoundError("outgoing traffic has been disabled")

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))

    with pytest.raises(StudioError, match=r"owner/model is not in the hub cache\. Prepare the model first"):
        preparation.cached_snapshot("owner/model")


def test_a_ctrl_c_during_a_step_kills_the_step_and_its_child(tmp_path, monkeypatch):
    """The step runs in a session of its own, so the terminal's Ctrl-C reaches only the studio."""
    grandchild = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(grandchild)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(60)\n"
    )
    real = subprocess.Popen.communicate

    def interrupted(process, *arguments, **options):
        started = time.monotonic()
        while not grandchild.exists() or not grandchild.read_text():
            assert time.monotonic() - started < 20, "the step never started its child"
            time.sleep(0.02)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        preparation.run_in_group([sys.executable, "-c", script])
    monkeypatch.setattr(subprocess.Popen, "communicate", real)

    assert gone(int(grandchild.read_text()))


def gone(pid, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


def test_a_stop_goes_on_to_the_next_group_when_macos_refuses_one():
    """killpg on a group of unreaped zombies raises EPERM on macOS."""
    signalled = []

    def kill(group, number):
        signalled.append(group)
        if group == 1:
            raise PermissionError(1, "Operation not permitted")

    window = preparation.ProcessGroupInterrupt(kill)
    window.open()
    window.enlist(1)
    window.enlist(2)

    window.interrupt()

    assert sorted(signalled) == [1, 2]
