"""The two things a prepare does for a model whose run starts a script or reads hub weights.

A run never installs a package or downloads a weight. When one did, a first LTX run built 62
packages and a first Rewrite fetched 8 GB of Gemma inside a person's request, and either could
fail there. So a prepare builds each script environment and fetches each repository that the
model's run and its rewriter read, and the run finds them in place.
"""

import base64
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from studio.l1_entities.errors import StudioError
from studio.l1_entities.model_asset import ModelAsset
from studio.l2_use_cases.boundaries.prepare_interrupt_gateway import PrepareInterruptGateway

TAIL_LINES = 6
# The line on which the fetch child names the folder it filled. The hub prints its own
# progress on the same streams, so the answer needs a mark.
FOLDER_MARK = "studio-fetched-folder:"
FETCH_CHILD = f"""
import json, sys
from huggingface_hub import snapshot_download
try:
    folder = snapshot_download(**json.loads(sys.argv[1]))
except Exception as error:
    # One line, because the parent reads the last line under the hub's progress bars.
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    print(f"{{type(error).__name__}}: {{' | '.join(lines)}}", file=sys.stderr)
    sys.exit(1)
print({FOLDER_MARK!r} + folder, flush=True)
"""
# One document over HTTPS, written as base64 so the parent reads bytes and not text.
FETCH_DOCUMENT_CHILD = """
import base64, sys
from urllib.request import urlopen
with urlopen(sys.argv[1], timeout=30) as response:
    sys.stdout.write(base64.b64encode(response.read()).decode("ascii"))
"""


class ProcessGroupInterrupt(PrepareInterruptGateway):
    """The process groups a prepare started, so a Cancel can kill them mid-download.

    One prepare runs at a time, under the engine lock, and every engine child and prepare
    step starts under that same lock. So while the window is open, every group that starts
    belongs to the prepare, and nothing that starts outside the window is ever signalled.
    A group that starts after a stop is killed as it enlists: the stop can land between an
    environment build and the child that uses it.
    """

    def __init__(self, kill: Callable[[int, int], None] = os.killpg):
        self._kill = kill
        self._lock = threading.Lock()
        self._groups: set[int] = set()
        self._open = False
        self._stopped = False

    def open(self) -> None:
        with self._lock:
            self._groups.clear()
            self._open = True
            self._stopped = False

    def close(self) -> None:
        with self._lock:
            self._groups.clear()
            self._open = False
            self._stopped = False

    def interrupt(self) -> None:
        with self._lock:
            if not self._open:
                return
            self._stopped = True
            groups = list(self._groups)
        for group in groups:
            self._signal(group)

    def stopped(self) -> bool:
        """Whether the open prepare was told to stop, for a step that polls instead."""
        with self._lock:
            return self._stopped

    def enlist(self, group: int) -> None:
        with self._lock:
            if not self._open:
                return
            if not self._stopped:
                self._groups.add(group)
                return
        self._signal(group)

    def leave(self, group: int) -> None:
        with self._lock:
            self._groups.discard(group)

    def _signal(self, group: int) -> None:
        # A group that ended on its own is what the stop wanted. macOS answers EPERM for a
        # group whose members exited but are not reaped yet, so every OSError is that case.
        with contextlib.suppress(OSError):
            self._kill(group, signal.SIGKILL)


# The one window the studio's prepares share. The engine lock makes them take turns.
PREPARE_PROCESSES = ProcessGroupInterrupt()


def run_in_group(command: Sequence[str]) -> subprocess.CompletedProcess:
    """Run a command to its end in a process group of its own, which a Cancel can kill.

    `uv sync` and `uv run --script` start Python under uv, and killing uv alone would leave
    that child downloading. The group takes both.
    """
    process = subprocess.Popen(
        list(command), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True
    )
    try:
        PREPARE_PROCESSES.enlist(process.pid)
        stdout, stderr = process.communicate()
    except BaseException:
        # A new session takes the step out of the terminal's group, so a Ctrl-C reaches only
        # the studio. Without this kill, `uv sync` or a download runs on after the studio stops.
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise
    finally:
        PREPARE_PROCESSES.leave(process.pid)
    return subprocess.CompletedProcess(list(command), process.returncode, stdout, stderr)


def _tail(text: str | None) -> str:
    return " | ".join((text or "").strip().splitlines()[-TAIL_LINES:])


def uv_path() -> str:
    """The uv that runs the studio, so a script builds with the same version a run uses."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise StudioError("Put uv on PATH, or set UV to the uv executable that runs the studio.")
    return str(Path(found).absolute())


def run_step(command: Sequence[str], what: str, *, run: Callable = run_in_group) -> None:
    """Run one prepare step to its end, and name it with uv's or the child's last lines when it fails."""
    result = run(list(command))
    if result.returncode:
        raise StudioError(f"Could not {what}: {_tail(result.stderr) or 'it said nothing'}")


def build_script_environment(script: str | Path, *, run: Callable = run_in_group) -> None:
    """Build the environment a PEP 723 script declares, without running the script.

    `uv sync --script` writes the environment that `uv run --script` then reuses, so the run
    finds every package in place and can stay offline.
    """
    run_step([uv_path(), "sync", "--script", str(script)], f"build the environment of {Path(script).name}", run=run)


def engine_environment(script: str | Path, python: str = "", label: str = "Engine") -> ModelAsset:
    """The environment uv builds for `script`, asked for with the Python its run passes."""
    return ModelAsset(label, str(script), "environment", python=python)


def fetch_repository(
    repository: str,
    *,
    revision: str | None = None,
    allow_patterns: Sequence[str] | None = None,
    local_dir: str | Path | None = None,
    run: Callable = run_in_group,
) -> str:
    """Download a hub repository into the cache, or find it there, and return its folder.

    The download runs in a child of the studio's own Python, not in the studio, so a Cancel
    can kill it: a thread inside the studio cannot be stopped. The child inherits the
    environment, and with it the hub token and the cache location.
    """
    arguments: dict = {
        "repo_id": repository,
        "revision": revision,
        "allow_patterns": list(allow_patterns) if allow_patterns else None,
    }
    if local_dir is not None:
        arguments["local_dir"] = str(local_dir)
    result = run([sys.executable, "-c", FETCH_CHILD, json.dumps(arguments)])
    if result.returncode:
        # The hub draws its progress bars on stderr, so only the child's last line is the error.
        last = (result.stderr or "").strip().splitlines()[-1:] or ["it said nothing"]
        raise StudioError(f"Could not download {repository}: {last[0]}")
    for line in reversed((result.stdout or "").splitlines()):
        if line.startswith(FOLDER_MARK):
            return line[len(FOLDER_MARK) :]
    raise StudioError(f"Could not download {repository}: the download named no folder")


def fetch_document(url: str, *, run: Callable = run_in_group) -> bytes:
    """Read one HTTPS document in a child of the studio's own Python, so a Cancel can kill it.

    A prompt request reads the guide from disk only. A guide that is not cached is fetched
    during prepare, in this child, never on the request thread.
    """
    result = run([sys.executable, "-c", FETCH_DOCUMENT_CHILD, url])
    if result.returncode:
        raise StudioError(f"Could not fetch {url}: {_tail(result.stderr) or 'it said nothing'}")
    try:
        return base64.b64decode(result.stdout or "", validate=True)
    except ValueError as error:
        raise StudioError(f"Could not fetch {url}: the download was not readable: {error}") from error


def cached_snapshot(repository: str, allow_patterns: Sequence[str] | None = None) -> str:
    """The folder of a hub repository that a prepare fetched, found without the network.

    An engine handed a repository id lists the whole repository and downloads what is not in
    the cache, inside the run. Handed this folder, it reads only what is there. Pass the
    patterns the prepare fetched: without them the hub checks the cache against the whole
    repository, and a prepare that skipped files on purpose never reads complete.
    """
    from huggingface_hub import snapshot_download

    try:
        return snapshot_download(
            repository, local_files_only=True, allow_patterns=list(allow_patterns) if allow_patterns else None
        )
    except Exception as error:  # the hub raises many types; the person needs the fix
        raise StudioError(
            f"{repository} is not in the hub cache. Prepare the model first: {type(error).__name__}"
        ) from error


def is_hub_repository(value: str) -> bool:
    """A setting that names `owner/name` rather than a folder on this machine."""
    return bool(value) and not value.startswith(("/", "~", ".")) and value.count("/") == 1
