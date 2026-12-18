import os
import resource
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import Cancelled, InvalidJob, RejectedInput
from studio.l3_interface_adapters.gateways import preparation, stdio_child
from studio.l3_interface_adapters.gateways.stdio_child import EngineExited, StdioChild
from tests.support import REPO_ROOT

FAKE_CHILD = REPO_ROOT / "tests/support/voice_fake_child.py"

FAKE = FAKE_CHILD


@pytest.fixture
def child():
    # Through a shell, like the real children run through `uv run`: the engine is
    # a grandchild, and cancel must reach it.
    runner = StdioChild(["/bin/sh", "-c", f'"{sys.executable}" "{FAKE}"; exit $?'])
    yield runner
    runner.stop()


def never():
    return False


NO_UV = [
    sys.executable,
    "-c",
    "import sys; print('env: uv: No such file or directory', file=sys.stderr); sys.exit(127)",
]


@pytest.fixture
def stderr_of():
    """A pipe that holds the given bytes and then ends, as a child's stderr does when it exits."""
    opened = []

    def make(written: bytes) -> SimpleNamespace:
        read_end, write_end = os.pipe()
        os.write(write_end, written)
        os.close(write_end)
        opened.append(os.fdopen(read_end, "rb"))
        return SimpleNamespace(stderr=opened[-1])

    yield make
    for pipe in opened:
        pipe.close()


def test_a_silent_load_has_a_deadline_and_reaps_its_child():
    runner = StdioChild([sys.executable, "-c", "import time; time.sleep(60)"], startup_timeout=0.1)
    started = time.monotonic()
    try:
        runner.ensure()
        assert runner._proc is not None
        pid = runner._proc.pid
        with pytest.raises(RuntimeError, match="loading timed out"):
            runner.wait_ready()
        assert time.monotonic() - started < 3
        assert not runner.running()
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        runner.stop()


def test_a_silent_reply_has_a_deadline_and_releases_the_process_group():
    command = "import sys, time; print('ready', file=sys.stderr, flush=True); sys.stdin.readline(); time.sleep(60)"
    runner = StdioChild([sys.executable, "-c", command], request_timeout=0.1)
    try:
        runner.wait_ready()
        assert runner._proc is not None
        pid = runner._proc.pid
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="request timed out") as failed:
            runner.request({}, lambda *_: None, never)
        assert not isinstance(failed.value, EngineExited)  # a deadline kill is not the engine's own end
        assert time.monotonic() - started < 3
        assert not runner.running()
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        runner.stop()


def test_an_exchange_failure_stops_its_cancel_watcher(child, monkeypatch):
    ended = threading.Event()
    watch = child._watch_cancel

    def track(*arguments):
        try:
            watch(*arguments)
        finally:
            ended.set()

    monkeypatch.setattr(child, "_watch_cancel", track)
    with monkeypatch.context() as patch:
        patch.setattr(child, "_exchange", Mock(side_effect=TypeError("invalid payload")))
        with pytest.raises(TypeError, match="invalid payload"):
            child.request({}, lambda *_: None, never)
        assert ended.wait(1), "the failed request left its watcher running"
    assert child.request({"echo": "next"}, lambda *_: None, never)["echo"] == "next"


@pytest.mark.parametrize("name", ["startup_timeout", "request_timeout"])
@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan")])
def test_engine_deadlines_require_positive_finite_seconds(name, seconds):
    with pytest.raises(ValueError, match="positive finite"):
        StdioChild([], **{name: seconds})


def test_a_failed_cancel_callback_cannot_disable_the_request_deadline():
    runner = StdioChild([sys.executable, "-c", "import time; time.sleep(60)"], request_timeout=0.1)
    try:
        with pytest.raises(ValueError, match="cancel probe failed"):
            runner.request({}, lambda *_: None, Mock(side_effect=ValueError("cancel probe failed")))
        assert not runner.running()
    finally:
        runner.stop()


@pytest.mark.parametrize("callback_error", [False, True])
def test_a_late_cancel_callback_cannot_kill_the_next_request(monkeypatch, callback_error):
    runner = StdioChild([])
    monkeypatch.setattr(runner, "running", lambda: True)
    killed = Mock()
    monkeypatch.setattr(runner, "_kill", killed)
    answered = threading.Event()

    def late_cancel():
        answered.set()
        if callback_error:
            raise ValueError("stale probe")
        return True

    errors = []
    runner._watch_cancel(late_cancel, threading.Event(), answered, threading.Event(), errors)
    killed.assert_not_called()
    assert errors == []


def test_a_job_comes_back_with_its_steps(child):
    steps = []
    reply = child.request({"echo": "hi", "steps": 3}, lambda step, total: steps.append((step, total)), never)
    assert reply["echo"] == "hi"
    time.sleep(0.1)
    assert steps == [(0, 3), (1, 3), (2, 3), (3, 3)]


def test_the_child_stays_up_between_jobs(child):
    first = child.request({"echo": 1}, lambda *_: None, never)
    second = child.request({"echo": 2}, lambda *_: None, never)
    assert first["pid"] == second["pid"]


def test_an_engine_error_is_raised(child):
    with pytest.raises(RuntimeError, match="out of memory"):
        child.request({"error": "out of memory"}, lambda *_: None, never)
    assert child.running()


def test_a_crash_is_raised_and_the_next_job_restarts_it(child):
    with pytest.raises(RuntimeError, match="stopped answering"):
        child.request({"crash": True}, lambda *_: None, never)
    assert child.request({"echo": "back"}, lambda *_: None, never)["echo"] == "back"


def test_cancel_kills_the_whole_group(child):
    pid = child.request({"echo": 0}, lambda *_: None, never)["pid"]
    started = time.time()
    with pytest.raises(Cancelled, match="stopped at step"):
        child.request({"steps": 50, "pause": 0.1}, lambda *_: None, lambda: time.time() - started > 0.5)
    assert time.time() - started < 2
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not child.running()


def test_a_dead_child_says_what_it_reported_during_the_job(child):
    """The child's stderr is the only account of its death, so the message carries it."""
    with pytest.raises(RuntimeError, match="say no such file"):
        child.request({"say": "no such file", "crash": True}, lambda *_: None, never)


def test_a_failure_does_not_wait_for_a_reason_that_cannot_come():
    """A wrapper can outlive the process it started and hold the pipe open.

    The kill closes that pipe, so the wait for the child's last words ends at
    once. Reading before killing burns the whole timeout instead, every time,
    because the survivor is still holding the other end.
    """
    command = f'( sleep 2; echo "late reason" >&2 ) 1>/dev/null & exec "{sys.executable}" "{FAKE}"'
    runner = StdioChild(["/bin/sh", "-c", command])
    try:
        began = time.time()
        with pytest.raises(RuntimeError, match="stopped answering"):
            runner.request({"crash": True}, lambda *_: None, never)
        assert time.time() - began < 0.9, "the failure waited out the drain timeout"
    finally:
        runner.stop()


def test_the_engine_is_alive_while_its_group_is():
    """A wrapper can outlive the process we started and still hold its pipes."""
    command = f'( sleep 2 ) 1>/dev/null & exec "{sys.executable}" "{FAKE}"'
    runner = StdioChild(["/bin/sh", "-c", command])
    try:
        runner.request({"echo": "one", "exit": True}, lambda *_: None, never)
        time.sleep(0.3)  # let the process we started die, so only the group is left
        assert runner.running(), "the engine left the pipes to its group"
    finally:
        runner.stop()


def test_cancel_reaches_an_engine_whose_wrapper_holds_the_pipes():
    """A survivor on stdout blocks the read, so the cancel has to kill the group.

    sh gives a background job /dev/null for stdin, so without `<&0` nothing held stdin once
    the engine exited. The next write then broke the pipe, and the job failed before the
    cancel, whenever the engine finished exiting first: a loaded machine lost that race.
    """
    command = f'( sleep 5 ) <&0 & exec "{sys.executable}" "{FAKE}"'
    runner = StdioChild(["/bin/sh", "-c", command])
    try:
        runner.request({"echo": "one", "exit": True}, lambda *_: None, never)
        began = time.time()
        with pytest.raises(Cancelled, match="stopped at step"):
            runner.request({"steps": 50, "pause": 0.1}, lambda *_: None, lambda: time.time() - began > 0.5)
        assert time.time() - began < 3
    finally:
        runner.stop()


def test_a_dead_child_does_not_report_the_previous_jobs_log(child):
    """What it said about an earlier job is not the reason this one died."""
    child.request({"say": "all good"}, lambda *_: None, never)
    with pytest.raises(RuntimeError) as raised:
        child.request({"crash": True}, lambda *_: None, never)
    assert "all good" not in str(raised.value)


def _hold_the_reader_until_the_second_job(child, held: str) -> None:
    """Make the reader file `held`, and every line after it, only once the second request
    has reached the child.

    The child writes that line on stderr before its stdout answer, but two threads read
    the two pipes. Holding the stderr side back makes the order that lost a line to the
    next job once in CI happen on every run.
    """
    sent = threading.Event()
    exchange, hear = child._exchange, child._hear
    calls = []

    def exchange_and_mark(payload):
        calls.append(payload)
        if len(calls) == 2:
            sent.set()
        return exchange(payload)

    def hear_late(line, *rest):
        if held.encode() in line:
            assert sent.wait(5), "the next job never sent its request"
        return hear(line, *rest)

    child._exchange, child._hear = exchange_and_mark, hear_late


def test_a_line_filed_after_the_next_job_began_stays_out_of_its_message(child):
    """A private job's stderr must not become the reason another caller's job failed.

    The failure message is the operation's error, and the status route and the page
    show it to whoever can see that operation.
    """
    _hold_the_reader_until_the_second_job(child, "say all good")
    child.request({"say": "all good"}, lambda *_: None, never)
    with pytest.raises(RuntimeError) as raised:
        child.request({"crash": True}, lambda *_: None, never)
    assert "all good" not in str(raised.value)


def test_a_step_filed_after_the_next_job_began_is_not_its_progress(child):
    """The earlier job's steps went to the earlier job; the next one counts its own."""
    _hold_the_reader_until_the_second_job(child, "say all good")
    child.request({"say": "all good", "steps": 5}, lambda *_: None, never)
    totals = []
    last = threading.Event()

    def heard(step, total):
        totals.append(total)
        if (step, total) == (2, 2):
            last.set()

    child.request({"steps": 2}, heard, never)
    # Every earlier line sits before this job's last step on the pipe, so once that
    # step is heard, every late step of the earlier job has been read too.
    assert last.wait(5)
    assert set(totals) == {2}


def test_a_progress_error_after_the_next_job_began_fails_neither_job(child):
    """The handler runs outside the lock, so it can still be running when its job has
    answered and the next has begun. Its error is its own job's, and the next job keeps
    its child and its result."""
    handling, sent = threading.Event(), threading.Event()
    exchange, calls = child._exchange, []

    def exchange_and_mark(payload):
        calls.append(payload)
        if len(calls) == 2:
            sent.set()
        return exchange(payload)

    def explode(step, total):
        if step == 1:
            handling.set()
            assert sent.wait(5), "the next job never sent its request"
            raise RuntimeError("job one progress failed")

    child._exchange = exchange_and_mark
    first = child.request({"steps": 2, "echo": "one"}, explode, never)
    # The answer can come back before the stderr reader has filed "step 1". Job two
    # would then begin past that line, the reader would drop it as an earlier job's,
    # and the handler this test is about would never run.
    assert handling.wait(5), "job one's handler never ran"
    second = child.request({"steps": 5, "pause": 0.3, "echo": "two"}, lambda *_: None, never)

    assert (first["echo"], second["echo"]) == ("one", "two")
    assert first["pid"] == second["pid"]  # nothing killed the child under the second job


class _HookedSaid(deque):
    """The kept lines, with a hook that runs before each clear or append once armed."""

    def __init__(self, maxlen, *, before_clear=None, before_append=None):
        super().__init__(maxlen=maxlen)
        self.armed = False
        self._before_clear, self._before_append = before_clear, before_append

    def clear(self):
        super().clear()
        if self.armed and self._before_clear:
            self._before_clear()

    def append(self, line):
        if self.armed and self._before_append:
            self._before_append(line)
        super().append(line)


def test_a_line_read_before_the_clear_is_filed_by_the_new_jobs_start(child):
    """The request clears the kept lines and installs its start as one step. A reader
    that files a line between the two would put the earlier job's line in this one's
    message."""
    cleared, filed = threading.Event(), threading.Event()
    child._said = _HookedSaid(stdio_child.SAID_LINES, before_clear=lambda: (cleared.set(), filed.wait(0.5)))
    hear = child._hear

    def hear_after_the_clear(line, *rest):
        if b"say all good" in line:
            assert cleared.wait(5), "the next job never cleared"
            try:
                return hear(line, *rest)
            finally:
                filed.set()
        return hear(line, *rest)

    child._hear = hear_after_the_clear
    child.request({"say": "all good"}, lambda *_: None, never)
    child._said.armed = True
    with pytest.raises(RuntimeError) as raised:
        child.request({"crash": True}, lambda *_: None, never)
    assert "all good" not in str(raised.value)


def test_a_line_checked_against_one_job_is_not_filed_under_the_next(child):
    """The reader checks a line's place and files it as one step. A request that clears
    and installs its start between the two would keep the earlier job's line."""
    started, installed = threading.Event(), threading.Event()

    def append_once_the_next_job_is_in(line):
        if "say all good" in line:
            assert started.wait(5), "the next job never started"
            installed.wait(0.5)

    child._said = _HookedSaid(stdio_child.SAID_LINES, before_append=append_once_the_next_job_is_in)
    child._said.armed = True
    exchange = child._exchange
    calls = []

    def exchange_and_mark(payload):
        calls.append(payload)
        if len(calls) == 2:
            installed.set()
        return exchange(payload)

    child._exchange = exchange_and_mark
    child.request({"say": "all good"}, lambda *_: None, never)
    started.set()
    with pytest.raises(RuntimeError) as raised:
        child.request({"crash": True}, lambda *_: None, never)
    assert "all good" not in str(raised.value)


def test_a_new_child_starts_with_none_of_the_old_ones_words(child):
    """A load that fails names what the new child said, not the last job of the old one."""
    old_pid = child.request({"say": "all good"}, lambda *_: None, never)["pid"]
    child.stop()
    child._command = NO_UV
    with pytest.raises(EngineExited) as raised:
        child.wait_ready()
    assert "all good" not in str(raised.value)
    assert f"pid {old_pid}" not in str(raised.value)


def test_stdout_a_library_printed_after_an_answer_stays_out_of_the_next_message(child):
    """An engine library may print request text on stdout. A line that trails one job's
    answer must not become the reason the next job failed."""
    child.request({"after": "the first job's prompt"}, lambda *_: None, never)
    lines = child._replies
    deadline = time.time() + 5
    while lines.cursor.position() - lines._end < len(b"the first job's prompt\n"):
        assert time.time() < deadline, "the trailing line never reached the pipe"
        time.sleep(0.01)
    with pytest.raises(RuntimeError) as raised:
        child.request({"crash": True}, lambda *_: None, never)
    assert "first job's prompt" not in str(raised.value)


def test_a_pipe_whose_count_cannot_be_read_places_the_job_after_everything(stderr_of, monkeypatch):
    """Without the count, a line from before the job could pass for the job's own."""
    cursor = stdio_child._PipeCursor(stderr_of(b"step 1/2\n").stderr)

    def refuse(*_args):
        raise OSError("the descriptor went away")

    monkeypatch.setattr(stdio_child.fcntl, "ioctl", refuse)
    assert cursor.position() == sys.maxsize


@pytest.mark.parametrize("chunks", [[b"ab", b"c\nde", b"f"], [b"abc\n", b"def"]])
def test_lines_keep_their_end_offsets_across_reads(stderr_of, chunks):
    """A line split over reads is one line, and an unended last line still counts."""
    lines = stdio_child._Lines(stdio_child._PipeCursor(stderr_of(b"".join(chunks)).stderr))
    assert [lines.next(), lines.next(), lines.next()] == [(b"abc", 4), (b"def", 7), None]


def test_a_group_that_is_gone_is_not_a_live_engine():
    """The group is probed after the leader is reaped, so an empty group reads as dead.

    Reading the process alone is not enough: a wrapper can outlive it holding the
    pipes, and ensure() would start a second model on the GPU beside the first.
    """
    runner = StdioChild([sys.executable, str(FAKE)])
    try:
        pid = runner.request({"echo": "one"}, lambda *_: None, never)["pid"]
        os.killpg(pid, signal.SIGKILL)  # start_new_session makes the group id the leader's pid
        time.sleep(0.2)
        assert not runner.running()
    finally:
        runner.stop()


def test_a_group_that_cannot_be_signalled_is_still_alive(monkeypatch):
    """EPERM means the engine is there and we may not signal it.

    Reading that as dead would make cancel fire with nothing to kill, and
    ensure() would start a second model beside the running one.
    """
    runner = StdioChild([sys.executable, str(FAKE)])
    try:
        runner.request({"echo": "one"}, lambda *_: None, never)
        with monkeypatch.context() as patch:
            patch.setattr(os, "killpg", Mock(side_effect=PermissionError("not mine to signal")))
            assert runner.running()
    finally:
        runner.stop()


def test_a_write_to_a_killed_engine_comes_back_empty():
    """A killed group closes the pipe, so the next exchange answers nothing.

    That answer is what turns into "the engine stopped answering" instead of a
    read that waits for a child that will never write again.
    """
    runner = StdioChild([sys.executable, str(FAKE)])
    try:
        pid = runner.request({"echo": "one"}, lambda *_: None, never)["pid"]
        os.killpg(pid, signal.SIGKILL)
        time.sleep(0.2)
        assert runner._exchange({"echo": "two"}) == b""
    finally:
        runner.stop()


def test_a_child_with_no_pipes_answers_nothing():
    """Before ensure() there is no process to write to, and that is the same as a dead child."""
    runner = StdioChild([sys.executable, str(FAKE)])
    assert runner._exchange({"echo": "one"}) == b""


def test_killing_a_child_that_never_started_has_nothing_to_kill():
    """The group id is taken at spawn. A stop before ensure() has none to kill."""
    runner = StdioChild([sys.executable, str(FAKE)])
    runner._kill()
    assert not runner.running()


def test_a_step_line_read_before_a_handler_is_installed_is_dropped(stderr_of):
    """ensure() starts the stderr reader, and request() installs the handler after it.

    A step line that lands in that gap has nobody to tell, so the reader skips it
    rather than calling None. The prose is kept, because a failure message needs it.
    """
    runner = StdioChild([sys.executable, str(FAKE)])
    runner._watch_steps(stderr_of(b"step 1/4\nenv: uv: No such file or directory\n"), threading.Event())
    assert runner._last_step == 0
    assert list(runner._said) == ["env: uv: No such file or directory"]


def test_draining_a_child_that_never_started_waits_for_no_thread():
    """The join is on the stderr reader, which only exists once ensure() has run.

    request() reaches _drain() only after ensure(), so this guards a child that was
    built and never started: there is no thread, and none of the one-second wait.
    """
    runner = StdioChild([sys.executable, str(FAKE)])
    began = time.time()
    runner._drain()
    assert time.time() - began < 0.5
    assert runner._steps is None


def test_wait_ready_returns_once_the_engine_says_it_is_loaded(child):
    child.wait_ready()
    assert child.running()
    child.wait_ready()  # a loaded child is not waited on again


def test_a_child_that_dies_while_loading_says_why():
    runner = StdioChild(["/bin/sh", "-c", "echo 'weights not found' >&2; exit 1"])
    with pytest.raises(RuntimeError, match=r"stopped while loading\. It last said: weights not found"):
        runner.wait_ready()
    assert not runner.running()


def test_a_line_that_is_not_json_on_stdout_is_not_taken_as_the_reply(child):
    reply = child.request({"noise": "Loading weights...", "echo": 1}, lambda s, t: None, lambda: False)
    assert reply["echo"] == 1
    assert child.request({"echo": 2}, lambda s, t: None, lambda: False)["echo"] == 2  # still in step


def test_a_child_that_dies_after_printing_on_stdout_says_what_it_printed(child):
    with pytest.raises(RuntimeError, match=r"It last said: .*Loading weights"):
        child.request({"noise": "Loading weights...", "crash": True}, lambda s, t: None, lambda: False)


def test_a_line_that_only_looks_like_a_reply_is_not_taken_as_one(child):
    """A child answers the id it was sent. A library's log line that happens to be JSON,
    or half a reply, is kept for a failure message, and the job stays in step."""
    reply = child.request({"noise": "{half a reply", "echo": 1}, lambda s, t: None, lambda: False)

    assert reply["echo"] == 1
    # The fake child prints its pid on stderr, and that reader appends to the same
    # deque from another thread. The noise line may be followed by the pid line, so
    # keep the line itself as the check, not its position.
    assert "{half a reply" in list(child._said)
    assert child.request({"echo": 2}, lambda s, t: None, lambda: False)["echo"] == 2


def test_a_json_line_carrying_another_request_id_is_not_the_reply(child):
    reply = child.request(
        {"noise": '{"request_id": "someone-else", "echo": "wrong"}', "echo": 3}, lambda s, t: None, lambda: False
    )

    assert reply["echo"] == 3
    assert child.request({"echo": 4}, lambda s, t: None, lambda: False)["echo"] == 4


def test_an_error_the_job_caused_is_a_refused_request(child):
    with pytest.raises(InvalidJob, match="no speech in this text"):
        child.request({"error": "no speech in this text", "kind": "input"}, lambda s, t: None, lambda: False)


def test_only_a_rejected_job_reads_as_an_input_the_engine_never_touched(child):
    """ "input" can come from inside the engine's run, so it still frees the model;
    "rejected" says the child refused the job before its engine changed state."""
    with pytest.raises(InvalidJob) as error:
        child.request({"error": "no speech in this text", "kind": "input"}, lambda s, t: None, lambda: False)
    assert not isinstance(error.value, RejectedInput)
    engine = child._proc.pid
    with pytest.raises(RejectedInput, match="unreadable track"):
        child.request({"error": "unreadable track", "kind": "rejected"}, lambda s, t: None, lambda: False)
    # The same engine answers the next job: a refusal costs no reload.
    assert child.request({"echo": 5}, lambda s, t: None, lambda: False)["echo"] == 5
    assert child._proc.pid == engine


def scratch_of(runner) -> Path:
    return Path(runner._scratch)


def test_the_scratch_folder_goes_when_the_child_stops(child):
    child.request({"write_scratch": True}, lambda s, t: None, lambda: False)
    folder = scratch_of(child)
    assert (folder / "ref.wav").exists()
    child.stop()
    assert not folder.exists()


def test_the_scratch_folder_goes_when_a_cancel_kills_the_child(child):
    """SIGKILL skips the child's own cleanup, so the clip it wrote must go from here."""
    child.request({"write_scratch": True}, lambda s, t: None, lambda: False)
    folder = scratch_of(child)
    with pytest.raises(Cancelled):
        child.request({"steps": 50, "pause": 0.1}, lambda s, t: None, lambda: True)
    assert not folder.exists()


def test_a_child_that_died_alone_has_its_folder_removed_at_the_next_start(child):
    child.request({"write_scratch": True}, lambda s, t: None, lambda: False)
    folder = scratch_of(child)
    with pytest.raises(RuntimeError):
        child.request({"crash": True}, lambda s, t: None, lambda: False)
    child.ensure()
    assert not folder.exists() and scratch_of(child) != folder


def test_a_progress_callback_that_raises_fails_the_request_with_its_own_error():
    """The callback is the caller's code, and it must not take down the only reader of the
    child's stderr. A chatty engine then fills that pipe and blocks, and the job waits out
    its deadline with no reason to show."""
    # The child sends no answer. A step line and an answer travel on two pipes, so the
    # answer can be read first, and this test would then pass or fail by scheduling.
    command = (
        "import sys, time\n"
        "print('ready', file=sys.stderr, flush=True)\n"
        "sys.stdin.readline()\n"
        "print('step 1/3', file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n"
    )
    runner = StdioChild([sys.executable, "-c", command])

    def explode(*_):
        raise ValueError("progress exploded")

    try:
        runner.wait_ready()
        started = time.monotonic()
        with pytest.raises(ValueError, match="progress exploded"):
            runner.request({}, explode, never)
        assert time.monotonic() - started < 5
        assert not runner.running()
    finally:
        runner.stop()


def test_a_child_that_will_not_be_reaped_still_loses_its_scratch_folder(tmp_path):
    """A wait that raises is a process that did not go. The folder still has to go, and
    the cancel still has to look like a cancel."""
    runner = StdioChild([sys.executable, "-c", "import time; time.sleep(60)"])
    folder = tmp_path / "scratch"
    folder.mkdir()
    runner._proc = Mock()
    runner._proc.wait.side_effect = subprocess.TimeoutExpired("child", 5)
    runner._pgid = 2**22  # no such group: the fallback kill is the path taken
    runner._scratch = str(folder)

    runner._kill()

    assert not folder.exists()


def test_the_stderr_reader_keeps_draining_and_keeps_the_first_callback_error(stderr_of):
    """A second raising callback must not replace the first error, which is the cause, and
    the reader has to reach the end of the pipe either way."""

    class CountingChild(StdioChild):
        kills = 0

        def _kill(self, generation: int | None = None) -> None:
            self.kills += 1

    runner = CountingChild([sys.executable, "-c", "pass"])
    reported = []

    def explode(step, total):
        reported.append(step)
        raise ValueError(f"progress {step}")

    slot = []
    runner._job = (0, explode, slot)

    runner._watch_steps(stderr_of(b"step 1/2\nstep 2/2\n"), threading.Event())

    assert reported == [1, 2]  # the reader kept reading after the first raise
    assert [str(error) for error in slot] == ["progress 1"]
    assert runner.kills == 2


def test_a_late_kill_does_not_signal_the_engine_that_replaced_its_child(monkeypatch):
    """A cancel watcher can outlive its job by a second. By then the instance may have
    started another child, and the old watcher must not kill that one."""
    runner = StdioChild(["engine"])
    first = Mock()
    first.wait.return_value = 0
    runner._proc, runner._pgid, runner._generation = first, 4242, 1
    signalled = []
    monkeypatch.setattr(os, "killpg", lambda pgid, _number: signalled.append(pgid))

    runner._generation = 2  # a new child is now the one this instance runs
    runner._kill(1)

    assert signalled == []
    assert first.kill.call_count == 0


def test_a_late_cleanup_removes_only_its_own_child_folder(tmp_path):
    """The folder is captured with the process, so a late kill cannot delete the folder
    the engine in use reads its clips from."""
    runner = StdioChild(["engine"])
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    runner._scratch = str(new)

    runner._remove_scratch(str(old))

    assert not old.exists()
    assert new.is_dir()
    assert runner._scratch == str(new)


@pytest.mark.parametrize("written", [b"step 7/9\n", b"step 7/9"], ids=["ended line", "unended last line"])
def test_the_reader_of_a_replaced_child_reports_nothing_to_the_next_job(stderr_of, written):
    """A step reader outlives its child by a moment. Its lines belong to the job that
    started it, and must not reach the handler the next job installed."""
    runner = StdioChild(["engine"])
    runner._generation = 2
    seen = []
    runner._job = (0, lambda step, total: seen.append(step), [])

    runner._watch_steps(stderr_of(written), threading.Event(), 1)

    assert seen == []


def test_a_spawn_that_fails_removes_its_scratch_folder(monkeypatch, tmp_path):
    """A Popen that raises leaves a folder nothing owns, and repeated attempts pile up."""
    runner = StdioChild(["engine"])
    created = []

    def make(*_args, **_options):
        folder = tmp_path / f"scratch-{len(created)}"
        folder.mkdir()
        created.append(folder)
        return folder

    monkeypatch.setattr("tempfile.mkdtemp", make)
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=FileNotFoundError("no engine")))

    with pytest.raises(FileNotFoundError, match="no engine"):
        runner.ensure()

    assert created and not created[0].exists()
    assert runner._scratch is None


def test_a_child_that_ends_while_loading_carries_its_own_exit_code():
    """A gateway reads why a child refused from its exit code. Its words can scroll past
    the last few lines a message keeps, behind a library's warnings."""
    runner = StdioChild(["/bin/sh", "-c", "echo 'no pack' >&2; echo w1 >&2; echo w2 >&2; echo w3 >&2; exit 3"])
    with pytest.raises(
        EngineExited, match=r"^the engine stopped while loading\. It last said: w1 \| w2 \| w3$"
    ) as failed:
        runner.wait_ready()
    assert failed.value.exit_code == 3
    assert not runner.running()


def test_a_child_that_ends_before_answering_carries_its_own_exit_code():
    """A run starts the child itself, without a wait for it to load, so the same code has to
    arrive through a request."""
    runner = StdioChild(["/bin/sh", "-c", "echo 'no pack' >&2; echo w1 >&2; exit 3"])
    with pytest.raises(EngineExited, match=r"^the engine stopped answering\. It last said: no pack \| w1$") as failed:
        runner.request({}, lambda *_: None, never)
    assert failed.value.exit_code == 3
    assert not runner.running()


def test_a_child_that_closes_its_pipes_but_lingers_has_no_exit_code(monkeypatch):
    monkeypatch.setattr(stdio_child, "EXIT_GRACE", 0.1)
    runner = StdioChild(["/bin/sh", "-c", "exec 2>&-; exec sleep 30"])
    started = time.monotonic()
    with pytest.raises(EngineExited, match="stopped while loading") as failed:
        runner.wait_ready()
    assert failed.value.exit_code is None
    assert time.monotonic() - started < 3
    assert not runner.running()


def test_a_child_already_stopped_by_another_thread_has_no_exit_code():
    """A release stops the child from its own thread, so a request that then reads no answer
    finds no process to read a code from."""
    runner = StdioChild(["/bin/sh", "-c", "exit 3"])
    assert runner._exit_code() is None


def test_a_stop_of_the_prepare_kills_a_child_that_is_still_loading_and_ends_the_wait(monkeypatch):
    """A child downloads its weights before it says ready. The stop ends it then, not an
    hour later, and the wait for it ends at once instead of at the load deadline."""
    window = preparation.ProcessGroupInterrupt()
    monkeypatch.setattr(stdio_child, "PREPARE_PROCESSES", window)
    runner = StdioChild([sys.executable, "-c", "import time; time.sleep(60)"], startup_timeout=30)
    window.open()
    runner.ensure()
    group = runner._pgid
    assert group is not None

    started = time.monotonic()
    threading.Timer(0.2, window.interrupt).start()
    with pytest.raises(EngineExited):
        runner.wait_ready()

    assert time.monotonic() - started < 10
    with pytest.raises(ProcessLookupError):
        os.killpg(group, 0)
    window.close()


def test_every_child_offers_its_group_to_the_prepare_window_as_it_starts(monkeypatch):
    enlisted = []
    monkeypatch.setattr(
        stdio_child, "PREPARE_PROCESSES", SimpleNamespace(enlist=enlisted.append, leave=lambda group: None)
    )
    runner = StdioChild([sys.executable, "-c", "import time; time.sleep(60)"])
    runner.ensure()
    try:
        assert enlisted == [runner._pgid]  # the window keeps it only while a prepare is open
    finally:
        runner.stop()


def test_a_child_that_died_alone_leaves_the_prepare_window_when_it_is_replaced(monkeypatch):
    """A dead group's id can be reused by an unrelated process before the prepare ends."""
    joined, left = [], []
    monkeypatch.setattr(stdio_child, "PREPARE_PROCESSES", SimpleNamespace(enlist=joined.append, leave=left.append))
    runner = StdioChild([sys.executable, "-c", "pass"])
    runner.ensure()
    first = runner._pgid
    assert runner._proc is not None
    runner._proc.wait(10)

    runner.ensure()
    try:
        assert first in left
        assert joined == [first, runner._pgid]
    finally:
        runner.stop()


def tear_down_slowly(monkeypatch, seconds: float) -> list[float]:
    """The group probe answers alive for `seconds` after the SIGKILL, as a CUDA engine does.

    SIGKILL ends the wrapper at once, but the engine's exit unmaps tens of GiB first, and
    until then its group is still there. Only the probe is slowed; the kill is real.
    """
    killed_at: list[float] = []
    real = os.killpg

    def killpg(pgid: int, sig: int) -> None:
        if sig == signal.SIGKILL:
            killed_at.append(time.monotonic())
        elif sig == 0 and killed_at and time.monotonic() - killed_at[0] < seconds:
            return
        real(pgid, sig)

    monkeypatch.setattr(os, "killpg", killpg)
    return killed_at


def test_a_cancel_ends_only_once_the_engine_group_is_gone(monkeypatch):
    """The next request is admitted on the memory it measures, so the old engine must be out."""
    runner = StdioChild([sys.executable, str(FAKE)])
    try:
        runner.request({"echo": "one"}, lambda *_: None, never)
        # Longer than the second the request used to give its cancel watcher.
        killed_at = tear_down_slowly(monkeypatch, 1.5)
        began = time.monotonic()
        with pytest.raises(Cancelled):
            runner.request({"steps": 50, "pause": 0.1}, lambda *_: None, lambda: time.monotonic() - began > 0.3)
        assert time.monotonic() - killed_at[0] >= 1.5
        assert time.monotonic() - began < 4
    finally:
        runner.stop()


def test_a_release_ends_only_once_the_engine_group_is_gone(monkeypatch):
    runner = StdioChild([sys.executable, str(FAKE)])
    runner.request({"echo": "one"}, lambda *_: None, never)
    killed_at = tear_down_slowly(monkeypatch, 0.6)

    runner.stop()

    assert time.monotonic() - killed_at[0] >= 0.6


def test_a_group_that_outlives_the_bound_is_named_and_not_called_free(monkeypatch, capsys):
    """At the bound the release gives up waiting, names who is left, and says the memory is not back."""
    runner = StdioChild(["/bin/sh", "-c", f'"{sys.executable}" "{FAKE}"; exit $?'])
    runner.request({"echo": "one"}, lambda *_: None, never)
    pgid = runner._pgid
    assert pgid is not None
    real = os.killpg
    monkeypatch.setattr(stdio_child, "GROUP_EXIT_BOUND", 0.3)
    monkeypatch.setattr(os, "killpg", lambda group, sig: None if sig == signal.SIGKILL else real(group, sig))
    try:
        began = time.monotonic()
        runner.stop()
        assert time.monotonic() - began < 6
        said = capsys.readouterr().err
        assert f"group {pgid}" in said
        assert str(pgid) in said.split("left:")[1]
        assert "memory is not free" in said
    finally:
        real(pgid, signal.SIGKILL)


def test_a_group_we_may_not_signal_is_waited_for_as_present(monkeypatch, capsys):
    monkeypatch.setattr(stdio_child, "GROUP_EXIT_BOUND", 0.1)
    monkeypatch.setattr(os, "killpg", Mock(side_effect=PermissionError("not mine to signal")))

    stdio_child._await_group_exit(424242)

    assert "group 424242" in capsys.readouterr().err


def test_the_survivor_list_says_when_ps_cannot_answer(monkeypatch):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=OSError("no ps")))

    assert stdio_child._group_members(424242) == "unknown (OSError)"


def test_the_survivor_list_says_when_nobody_is_left():
    assert stdio_child._group_members(2**30) == "none listed"


def test_a_job_begins_after_every_byte_already_written(stderr_of):
    """Bytes still in the pipe were written before the job began, so they are not its."""
    cursor = stdio_child._PipeCursor(stderr_of(b"step 1/2\n").stderr)
    assert cursor.position() == len(b"step 1/2\n")
    assert cursor.take() == (0, b"step 1/2\n")
    assert cursor.position() == len(b"step 1/2\n")


def test_a_pipe_closed_under_the_reader_reads_as_its_end(stderr_of):
    """A closed pipe ends the reader the way an exited child does, and holds nothing more."""
    stderr = stderr_of(b"step 1/2\n").stderr
    cursor = stdio_child._PipeCursor(stderr)
    stderr.close()
    assert cursor.take() == (0, b"")
    assert cursor.position() == 0


def test_a_child_that_replaces_a_dead_one_reports_only_its_own_load(child):
    """A new child's load failure names what that child said, and nothing the old one said.

    Its stderr counts from zero, so the old job's place on the old pipe must not hide it,
    and the old job's lines must not become the reason the new one failed to load.
    """
    child.request({"say": "all good " + "x" * 500}, lambda *_: None, never)
    child.request({"echo": "the second job begins far along the old pipe"}, lambda *_: None, never)
    child.stop()
    child._command = NO_UV
    with pytest.raises(EngineExited) as raised:
        child.wait_ready()
    assert "No such file or directory" in str(raised.value)
    assert "all good" not in str(raised.value)


def test_a_job_that_starts_a_new_child_keeps_all_that_child_said(child):
    """The job began on the old pipe's count, but the new child's words are all this job's."""
    child.request({"say": "all good " + "x" * 500}, lambda *_: None, never)
    child.stop()
    child._command = NO_UV
    with pytest.raises(EngineExited) as raised:
        child.request({"echo": "one"}, lambda *_: None, never)
    assert "No such file or directory" in str(raised.value)


def test_a_read_that_fails_ends_the_reader_like_a_closed_pipe(stderr_of, monkeypatch):
    cursor = stdio_child._PipeCursor(stderr_of(b"step 1/2\n").stderr)

    def refuse(*_args):
        raise OSError("the descriptor went away")

    monkeypatch.setattr(stdio_child.os, "read", refuse)
    assert cursor.take() == (0, b"")


def test_a_pipe_at_a_descriptor_past_1024_is_still_read():
    """select refuses a descriptor at 1024 or above, and read a busy server's child as closed."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    high = 1100
    if hard != resource.RLIM_INFINITY and hard <= high:
        pytest.skip(f"this host allows only {hard} open files")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, high + 1), hard))
    read_end, write_end = os.pipe()
    try:
        os.dup2(read_end, high)
        os.write(write_end, b"step 1/2\n")
        with os.fdopen(high, "rb") as stderr:
            assert stdio_child._PipeCursor(stderr).take() == (0, b"step 1/2\n")
    finally:
        os.close(read_end)
        os.close(write_end)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_request_events_are_delivered_before_the_final_answer(child):
    """A request-scoped event line reaches its handler but is not the answer."""
    seen = []
    child._reply_start = 0
    cursor = cast(
        Any,
        _ReplyCursor(
            [
                b'{"request_id":"rid","event":{"type":"audio","start":0}}\n',
                b'{"request_id":"rid","ok":true}\n',
            ]
        ),
    )
    replies = stdio_child._Lines(cursor)
    result = child._read_reply(replies, "rid", lambda event: seen.append(event))
    assert result == b'{"request_id":"rid","ok":true}' and seen == [{"type": "audio", "start": 0}]


class _ReplyCursor:
    def __init__(self, lines):
        self._lines = list(lines)
        self._taken = 0

    def take(self):
        if not self._lines:
            return self._taken, b""
        line = self._lines.pop(0)
        start = self._taken
        self._taken += len(line)
        return start, line

    def position(self):
        return self._taken + sum(len(line) for line in self._lines)


def test_event_callback_failure_raises_and_stops_child(child, monkeypatch):
    def exchange(payload):
        child._on_event({"type": "audio"})
        return b'{"ok": true}'

    monkeypatch.setattr(child, "_exchange", exchange)
    monkeypatch.setattr(child, "stop", lambda: None)
    monkeypatch.setattr(child, "_drain", lambda: None)

    def broken(event):
        raise RuntimeError("handler broke")

    with pytest.raises(RuntimeError, match="handler broke"):
        child.request({"say": "x"}, lambda *_: None, lambda: False, broken)


def test_event_line_is_skipped_when_no_handler_is_given(child):
    child._reply_start = 0
    cursor = cast(
        Any,
        _ReplyCursor([b'{"request_id":"rid","event":{"type":"audio"}}\n', b'{"request_id":"rid","ok":true}\n']),
    )
    replies = stdio_child._Lines(cursor)
    assert child._read_reply(replies, "rid") == b'{"request_id":"rid","ok":true}'


def test_request_with_no_event_handler_ignores_child_events(child, monkeypatch):
    def exchange(payload):
        child._on_event({"type": "audio"})
        return b'{"ok": true}'

    monkeypatch.setattr(child, "_exchange", exchange)
    assert child.request({"say": "x"}, lambda *_: None, lambda: False) == {"ok": True}


def test_second_event_callback_failure_keeps_the_first_error(child, monkeypatch):
    def exchange(payload):
        child._on_event({"type": "one"})
        child._on_event({"type": "two"})
        return b'{"ok": true}'

    monkeypatch.setattr(child, "_exchange", exchange)
    monkeypatch.setattr(child, "stop", lambda: None)
    monkeypatch.setattr(child, "_drain", lambda: None)

    def broken(event):
        raise RuntimeError("handler broke")

    with pytest.raises(RuntimeError, match="handler broke"):
        child.request({"say": "x"}, lambda *_: None, lambda: False, broken)
