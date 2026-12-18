"""A long-lived engine process that answers one JSON job per line.

An engine goes into a child when it cannot live in the server process: another
dependency tree, as every engine here pins its own, or another language. The
child speaks JSON over pipes, not files and not flags. Clips as paths would put
them on disk and the text as an argument would put it in `ps`, and the server
promises neither.

The child stays up between jobs, because building a pipeline costs tens of
seconds and nothing about it depends on the job.

start_new_session puts the child in its own process group, and cancel kills
that whole group. Killing the child alone does not work: a script with a
`uv run` shebang runs as uv, with the interpreter as its child. Killing uv left
the interpreter denoising to the last step, which made cancel look like it did
nothing for 20 seconds.

A job that goes unanswered means the child died. Its stderr is the only account
of why, so the lines that are not steps are kept, and the last few go into the
error. An edit child that never started used to report nothing but "the engine
stopped answering", with `env: uv: No such file or directory` thrown away.

A child that must put a clip on disk puts it in the folder named by
SCRATCH_ENV. This side makes that folder per child and removes it when the
child goes. Cancel kills a child with SIGKILL, so the child's own cleanup never
runs, and a clip it wrote to its own temp folder stayed on disk.

A child marks an error that the job caused with "kind": "input". The client
then gets a refused request, not a server failure. A child marks it "rejected"
instead only when it refused the job before its engine changed state; the studio
then keeps the model loaded, where any other failure frees it.

A child that ends on its own takes its exit code into the error, as EngineExited.
A child can refuse in a way its gateway must tell apart, and its words cannot carry
that: torch printed warnings after an H3 child's refusal, and the message kept only
those. The code is read before the group is killed, because the kill replaces it.

A child prints `ready` on stderr once its engine is loaded. Starting a child
takes no time, but loading takes a minute, and a server that reported itself
ready before that made its first request pay for the load.

A kill returns only once the whole group is gone. SIGKILL ends the `uv` wrapper at
once, but the engine under it stays in the group as a zombie while the kernel unmaps
its model. On the DGX Spark on 2026-12-06 the group read present until the memory was
back and gone one sample later: 1.20 and 1.31 s after a cancel of H3-Image at 2048,
1.63 s for LTX 2.5, whose engine held 78 GiB. The operation had read cancelled at 0.3 s.
Returning at the wrapper's exit let the next request measure the free memory while the
old engine still held it: a 1024 image that fits was refused at 49.2 GiB free after a
cancel, and at 39.9 GiB right after a prepare released LTX 2.5. GROUP_EXIT_BOUND
is about eight times the slowest exit measured. A group still there at the bound is
named on stderr with a note that its memory is not free; admission measures the free
memory itself, so nothing counts that memory as returned.

A job's failure message holds only what the child wrote after that job began. The
child writes its stderr lines before its stdout answer, but two threads read the two
pipes, so the answer can arrive while the reader still holds lines from the same job.
A request that cleared the kept lines and then let the reader file them put one
job's stderr into the next job's error, and that error is the operation's, shown to
whoever can see it: a private job's words in another caller's record. Each line is
therefore placed by its byte offset on the pipe, and a job begins where the reader
has read plus what still waits in the pipe, measured under the lock the reader reads
with. stdout is read the same way, because an engine library may print there, and a
line it printed after one job's answer was read by the next job's request. One case
stays out of reach: a line a child writes about a job after the next one has begun.

A progress handler that raises fails its own job and nothing else. Its error waits in
that job's slot, and the child is killed for it only while that job is the current one.
"""

import contextlib
import fcntl
import json
import math
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable

from studio.l1_entities.errors import Cancelled, InvalidJob, RejectedInput
from studio.l3_interface_adapters.gateways.preparation import PREPARE_PROCESSES

STEP_LINE = re.compile(rb"step (\d+)/(\d+)")
SAID_LINES = 20  # how much of the child's stderr to hold for a failure message
SAID_IN_MESSAGE = 3
READY_LINE = b"ready"
SCRATCH_ENV = "SPEECH_GEN_SCRATCH"
EXIT_GRACE = 5  # seconds a child whose pipes closed gets to end, so its own exit code is read
GROUP_EXIT_BOUND = 15.0  # seconds a killed group gets to leave; see the module note
GROUP_EXIT_POLL = 0.05
READ_SIZE = 65536


class EngineExited(RuntimeError):
    """The engine ended without an answer. `exit_code` is the code it ended with, or None
    when it was still there after EXIT_GRACE."""

    def __init__(self, message: str, exit_code: int | None):
        super().__init__(message)
        self.exit_code = exit_code


def _answers(line: bytes, request_id: str) -> bool:
    """Whether this line is the answer to the request that carried `request_id`."""
    try:
        reply = json.loads(line)
    except ValueError:
        return False
    return isinstance(reply, dict) and reply.get("request_id") == request_id


class _PipeCursor:
    """How many bytes of one child's pipe, stderr or stdout, its reader has taken off it."""

    def __init__(self, pipe):
        self._stderr = pipe  # held, so its descriptor cannot close and be reused under the reader
        self._lock = threading.Lock()
        self._taken = 0

    def take(self) -> tuple[int, bytes]:
        """The next bytes the child wrote, and their offset. Empty once the pipe has closed.

        poll, not select: select refuses a descriptor at 1024 or above, and a server that
        holds that many files would read every child's stderr as already closed.
        """
        if self._stderr.closed:
            return self._taken, b""
        waiting = select.poll()
        waiting.register(self._stderr.fileno(), select.POLLIN)
        try:
            waiting.poll()
            with self._lock:
                start = self._taken
                chunk = os.read(self._stderr.fileno(), READ_SIZE)
                self._taken += len(chunk)
        except OSError:
            return self._taken, b""  # the pipe was closed under the reader: the same as its end
        return start, chunk

    def position(self) -> int:
        """The offset of the next byte the child writes. Every byte before it was written by now."""
        with self._lock:
            if self._stderr.closed:
                return self._taken  # a closed pipe holds nothing more
            try:
                raw = fcntl.ioctl(self._stderr.fileno(), termios.FIONREAD, b"\0\0\0\0")
            except OSError:
                # The count is unknown, so the job begins after anything the pipe could
                # still hold: a lost line is the safe side of a line in the wrong message.
                return sys.maxsize
        return self._taken + int.from_bytes(raw, sys.byteorder)


class _Lines:
    """The lines on one child's pipe, each with the offset just past its end.

    A line not yet ended grows in place, and the search for its end resumes where the
    last one stopped, so a long answer costs one pass, not one per read.
    """

    def __init__(self, cursor: _PipeCursor):
        self.cursor = cursor
        self._pending = bytearray()
        self._searched = 0
        self._end = 0  # the offset of the first pending byte

    def next(self) -> tuple[bytes, int] | None:
        """The next line and the offset just past it, or None once the pipe has ended."""
        while True:
            newline = self._pending.find(b"\n", self._searched)
            if newline >= 0:
                return self._cut(newline + 1, newline)
            self._searched = len(self._pending)
            _start, chunk = self.cursor.take()
            if not chunk:
                return self._cut(len(self._pending), len(self._pending)) if self._pending else None
            self._pending += chunk

    def _cut(self, used: int, length: int) -> tuple[bytes, int]:
        line = bytes(self._pending[:length])
        del self._pending[:used]
        self._searched = 0
        self._end += used
        return line, self._end


class StdioChild:
    def __init__(self, command: list[str], *, startup_timeout: float = 1800, request_timeout: float = 3600):
        if any(not math.isfinite(timeout) or timeout <= 0 for timeout in (startup_timeout, request_timeout)):
            raise ValueError("engine deadlines must be positive finite seconds")
        self._command = command
        self._startup_timeout = startup_timeout
        self._request_timeout = request_timeout
        self._proc = None
        self._pgid = None
        # Where the current job's stderr begins, who hears its steps, and where a handler
        # error waits for it. One tuple, so the reader never pairs one job's start with
        # another job's handler or slot.
        self._job: tuple[int, Callable[[int, int], None] | None, list[BaseException]] = (0, None, [])
        self._on_event: Callable[[dict], None] | None = None
        self._last_step = 0
        self._said: deque[str] = deque(maxlen=SAID_LINES)
        self._cursor: _PipeCursor | None = None
        self._replies: _Lines | None = None
        self._reply_start = 0  # where the current job's stdout begins
        self._steps = None
        self._ready = threading.Event()
        self._loaded = False
        self._scratch = None
        # Bumped for each child this instance starts. A watcher can outlive its job by
        # up to a second, and the generation is what keeps it off the next engine.
        self._generation = 0
        # Generation and process ownership move together, so a stale watcher can never
        # check the generation and then capture the child that replaced it.
        self._lifecycle = threading.RLock()

    def running(self) -> bool:
        """Whether the engine is still there, its group included.

        The child starts a session, so its process group is the engine. A wrapper
        can outlive the process we started while still holding the pipes, and
        reading the process alone would call that engine dead: cancel never
        fires, a read blocks with nothing to interrupt it, and ensure() starts a
        second model on the GPU beside the first.
        """
        proc, pgid = self._proc, self._pgid
        if proc is None or pgid is None:
            return False
        proc.poll()  # reap the leader: its zombie alone would hold the group open
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True  # it is there, we just may not signal it
        return True

    def ensure(self) -> None:
        with self._lifecycle:
            if self.running():
                return
            self._remove_scratch()  # a child that died alone left its folder
            if self._pgid is not None:
                # Nor may its group stay in a prepare's window: the id can be reused.
                PREPARE_PROCESSES.leave(self._pgid)
            self._generation += 1
            self._scratch = tempfile.mkdtemp(prefix="speech-gen-")
            try:
                self._proc = subprocess.Popen(
                    self._command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    env={**os.environ, SCRATCH_ENV: self._scratch},
                )
            except BaseException:
                # A spawn that failed leaves a folder nothing owns.
                self._remove_scratch()
                raise
            # Taken while the leader is alive: start_new_session makes it the group
            # leader, so the id is its pid. Looking it up at kill time fails when the
            # leader died first, and then a wrapper that outlived it is never killed.
            # Set before the watcher starts, so no other thread reads a stale id.
            self._pgid = self._proc.pid
            # A child that starts inside a prepare is its download too: a Cancel kills it.
            PREPARE_PROCESSES.enlist(self._pgid)
            self._ready = threading.Event()
            self._loaded = False
            # The new pipe counts from zero, and the old child's words are not this one's.
            self._job = (0, None, [])
            self._said.clear()
            self._cursor = _PipeCursor(self._proc.stderr)
            self._replies = _Lines(_PipeCursor(self._proc.stdout))
            self._steps = threading.Thread(
                target=self._watch_steps,
                args=(self._proc, self._ready, self._generation, self._cursor),
                daemon=True,
            )
            self._steps.start()

    def wait_ready(self) -> None:
        """Start the child if it is not running, and block until its engine is loaded.

        A child that ends before it says `ready` ends the wait, and its last words
        go into the error.
        """
        self.ensure()
        if not self._ready.wait(self._startup_timeout):
            self.stop()
            self._drain()
            raise RuntimeError("the engine loading timed out" + self._last_words())
        if not self._loaded:
            exit_code = self._exit_code()
            self.stop()
            raise EngineExited("the engine stopped while loading" + self._last_words(), exit_code)

    def stop(self) -> None:
        """Kill the child and wait, up to GROUP_EXIT_BOUND, for its memory to come back."""
        if self._proc is None:
            return
        self._kill()
        self._proc = None

    def request(
        self,
        payload: dict,
        on_step: Callable[[int, int], None],
        should_stop: Callable[[], bool],
        on_event: Callable[[dict], None] | None = None,
    ) -> dict:
        """Send one job and wait for its answer.

        Raises Cancelled when should_stop() turned true and the child was killed,
        and RuntimeError when the child reports an error or dies.
        """
        cursor, replies, generation = self._cursor, self._replies, self._generation
        start = cursor.position() if cursor is not None else 0
        reply_start = replies.cursor.position() if replies is not None else 0
        self.ensure()
        slot: list[BaseException] = []
        # One step against the reader's filing, so no line it read before the job began
        # lands after the clear.
        with self._lifecycle:
            if self._generation != generation:
                # A child started for this job: all it says, its load included, is this job's.
                start = reply_start = 0
            else:
                self._said.clear()  # a job's reason is what the child says about that job
            generation = self._generation
            self._job = (start, on_step, slot)
            self._reply_start = reply_start
            self._on_event = on_event
        self._last_step = 0
        killed = threading.Event()
        answered = threading.Event()
        timed_out = threading.Event()
        watcher_errors = []
        watcher = threading.Thread(
            target=self._watch_cancel,
            args=(should_stop, killed, answered, timed_out, watcher_errors, generation),
            daemon=True,
        )
        watcher.start()

        def deliver(event: dict) -> None:
            if on_event is None:
                return
            try:
                on_event(event)
            except BaseException as error:
                slot.append(error)
                raise

        self._on_event = deliver
        try:
            answer = self._exchange(payload)
        except BaseException:
            self.stop()
            self._drain()
            raise
        finally:
            answered.set()
            self._on_event = None
            watcher.join(timeout=1)
        if watcher_errors:
            self.stop()
            self._drain()
            raise watcher_errors[0]
        if slot:
            # The callback that reports progress raised. That is the request's failure,
            # not a dead engine: the kill it caused must not hide the original error. A
            # callback that raises after the child has answered cannot fail that answer,
            # because the two pipes are read by different threads and the answer is whole
            # by the time it is read.
            self.stop()
            self._drain()
            raise slot[0]
        if timed_out.is_set():
            self.stop()
            self._drain()
            raise RuntimeError("the engine request timed out" + self._last_words())
        # Only a kill counts as a cancel. A cancel that lands after the answer
        # keeps the finished clip and the warm child.
        if killed.is_set():
            # The watcher's kill may still be waiting for the group; the cancel ends after it.
            watcher.join(GROUP_EXIT_BOUND + EXIT_GRACE + 1)
            self._proc = None  # the kill took the engine with it
            self._drain()  # so no reader is left to append to the next job's message
            raise Cancelled(f"stopped at step {self._last_step}")
        if not answer:
            exit_code = self._exit_code()
            self.stop()
            self._drain()
            raise EngineExited("the engine stopped answering" + self._last_words(), exit_code)
        # `_read_reply` returns only a line that parsed as a JSON object answering this
        # request, so this parse cannot fail. A line that is not an answer is kept for the
        # failure message instead, and the reply behind it is still the one read.
        reply = json.loads(answer)
        if "error" in reply:
            if reply.get("kind") == "rejected":
                raise RejectedInput(reply["error"])
            if reply.get("kind") == "input":
                raise InvalidJob(reply["error"])
            raise RuntimeError(reply["error"])
        return reply

    def _exit_code(self) -> int | None:
        """The code the child ended with. Its pipes close a moment before a `uv run` wrapper
        exits, so it gets EXIT_GRACE to end before the kill that would replace the code."""
        proc = self._proc
        if proc is None:
            return None
        try:
            return proc.wait(timeout=EXIT_GRACE)
        except subprocess.TimeoutExpired:
            return None

    def _exchange(self, payload: dict) -> bytes:
        proc, replies = self._proc, self._replies
        if proc is None or proc.stdin is None or replies is None:
            return b""  # the same answer as a dead child
        request_id = uuid.uuid4().hex
        try:
            proc.stdin.write(json.dumps({**payload, "request_id": request_id}).encode() + b"\n")
            proc.stdin.flush()
            return self._read_reply(replies, request_id, self._on_event)
        except (BrokenPipeError, OSError):
            return b""

    def _read_reply(self, replies: _Lines, request_id: str, on_event: Callable[[dict], None] | None = None) -> bytes:
        """The line that answers this request, or b"" when the child is gone.

        A child echoes the id it was sent, and only that line is an answer. An engine
        library may print on stdout: mlx-audio prints its load notes there, and a log
        line that happened to be JSON was taken as the reply, which failed the job and
        put every later reply one job out of step. Anything else is kept for a failure
        message instead, if it was written after this job began. A request-scoped event
        line carries the id and an `event` key; it is delivered before the final answer.
        """
        while True:
            read = replies.next()
            if read is None:
                return b""
            line, end = read
            if _answers(line, request_id):
                reply = json.loads(line)
                if isinstance(reply.get("event"), dict):
                    if on_event is not None:
                        on_event(reply["event"])
                    continue
                return line
            if end > self._reply_start:
                self._said.append(line.decode("utf-8", "replace").strip())

    def _watch_steps(self, proc, ready: threading.Event, generation: int | None = None, cursor=None) -> None:
        """Turn the child's step lines into progress, for the child's whole life.

        Everything else it prints is kept for the moment a job goes unanswered,
        because that is where the child says what went wrong.
        """
        lines = _Lines(cursor if cursor is not None else _PipeCursor(proc.stderr))
        while (read := lines.next()) is not None:
            if not self._hear(*read, ready, generation):
                return  # this child was replaced; its lines are not this job's
        ready.set()  # the child has gone: a wait for it to load ends here

    def _hear(self, line: bytes | bytearray, end: int, ready: threading.Event, generation: int | None) -> bool:
        """File one stderr line that ends at byte `end`. False once its child was replaced."""
        # One step with ensure(), which replaces the child, so a line read from the old
        # child is filed before the new one clears the kept lines, or not at all.
        with self._lifecycle:
            if generation is not None and generation != self._generation:
                return False
            if line.strip() == READY_LINE:
                self._loaded = True
                ready.set()
                return True
            job = self._job
            job_start, on_step, slot = job
            if end <= job_start:
                return True  # written before this job began: an earlier job's, whoever reads it now
            match = STEP_LINE.search(line)
            if match is None:
                self._said.append(line.decode("utf-8", "replace").strip())
                return True
        # The handler runs outside the lock: it is the caller's code. It was taken with the
        # check, so it is this line's job's handler even if the next job has begun.
        if on_step is None:
            return True
        self._last_step = int(match.group(1))
        try:
            on_step(self._last_step, int(match.group(2)))
        except BaseException as error:
            # A callback that raises must not take down the only reader of the
            # child's stderr. A chatty engine then fills that pipe and blocks,
            # and the job waits out its deadline with no reason to show. Keep
            # reading, stop the child, and let the request raise this error. The error is
            # its own job's; a job that has already ended keeps its answer and its child.
            with self._lifecycle:
                if not slot:
                    slot.append(error)
                current = self._job is job
            if current:
                self._kill(generation)
        return True

    def _drain(self) -> None:
        """Read out what the child left in the pipe, after the kill closed it.

        The kill comes first because a wrapper can outlive the process we started
        and hold the pipe open: only the group kill reaches it. When that kill
        lands, nothing written before it is lost, since a killed group cannot
        write again and the kernel keeps the buffer readable. When it does not
        land, this bound is what stops the read from waiting forever.
        """
        if self._steps is not None:
            self._steps.join(timeout=1.0)

    def _last_words(self) -> str:
        """What the child said before it went quiet, for the failure message."""
        said = [line for line in list(self._said) if line]  # a copy: the reader may still file a line
        if not said:
            return ""
        return ". It last said: " + " | ".join(said[-SAID_IN_MESSAGE:])

    def _watch_cancel(self, should_stop, killed, answered, timed_out, errors, generation: int | None = None) -> None:
        """Cancel means kill. There is no polite way to interrupt the engine.

        The watch ends with the job. The child outlives it, and a watcher left
        polling an idle child used to kill it on the next cancel of anything.
        """
        deadline = time.monotonic() + self._request_timeout
        while not answered.is_set() and self.running():
            try:
                cancel_requested = should_stop()
            except BaseException as error:
                if answered.is_set():
                    return
                errors.append(error)
                self._kill(generation)
                return
            if answered.is_set():
                return
            if cancel_requested:
                killed.set()
                self._kill(generation)
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out.set()
                self._kill(generation)
                return
            answered.wait(min(0.4, remaining))

    def _kill(self, generation: int | None = None) -> None:
        """Kill the child and anything it started, by the group id taken at spawn.

        A watcher can outlive the job that started it by up to a second. A kill that
        names an older generation is a no-op, so it can neither signal the engine that
        replaced its child nor remove that engine's scratch folder.
        """
        with self._lifecycle:
            if generation is not None and generation != self._generation:
                return
            proc, pgid, scratch = self._proc, self._pgid, self._scratch
        if proc is None or pgid is None:
            return
        try:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()  # the group is already gone
            # A process that will not be reaped must not turn a cancel into an exception
            # of its own, and its scratch folder has to go whether or not it is reaped.
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=5)
            _await_group_exit(pgid)
        finally:
            PREPARE_PROCESSES.leave(pgid)
            self._remove_scratch(scratch)

    def _remove_scratch(self, scratch: str | None = None) -> None:
        """Remove one child's folder, and any clip in it. The child is gone, or about to start.

        The folder is named by the caller when it belongs to a child that may already
        have been replaced, so removing it cannot touch the engine in use.
        """
        folder = self._scratch if scratch is None else scratch
        if folder is None:
            return
        with contextlib.suppress(FileNotFoundError):  # already gone meets the goal
            shutil.rmtree(folder)
        if self._scratch == folder:
            self._scratch = None


def _await_group_exit(pgid: int) -> None:
    """Wait for every process of the group to leave, up to GROUP_EXIT_BOUND."""
    deadline = time.monotonic() + GROUP_EXIT_BOUND
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return
        except OSError:
            pass  # it is there, we just may not signal it
        if time.monotonic() >= deadline:
            print(
                f"[engine] process group {pgid} outlived its kill by {GROUP_EXIT_BOUND:g}s; "
                f"left: {_group_members(pgid)}; its memory is not free",
                file=sys.stderr,
                flush=True,
            )
            return
        time.sleep(GROUP_EXIT_POLL)


def _group_members(pgid: int) -> str:
    """The pids still in the group, read from ps, which both macOS and Linux carry."""
    try:
        listing = subprocess.run(["ps", "-A", "-o", "pid=,pgid="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError) as error:
        return f"unknown ({type(error).__name__})"
    members = [fields[0] for fields in (line.split() for line in listing.splitlines()) if fields[1:] == [str(pgid)]]
    return " ".join(members) or "none listed"
