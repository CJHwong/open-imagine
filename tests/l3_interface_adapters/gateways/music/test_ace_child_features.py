"""Streaming, retake, loop-depth and in-memory fork tests for both ACE children."""

import base64
import json
from argparse import Namespace
from pathlib import Path
from threading import RLock
from time import perf_counter
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash import ace_music_cuda_child as cuda_child
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash import ace_music_mlx_child as mlx_child

CHILDREN = [pytest.param(mlx_child, id="mlx"), pytest.param(cuda_child, id="cuda")]


class FakeTimeline:
    def __init__(self, committed=0):
        self.committed = committed
        self.retake = False

    def fork(self, frame, pcm):
        branch = FakeTimeline(frame * 1920)
        branch.retake = True
        return branch


class FakeSessionBase:
    counter = 0

    def __init__(self, root, options):
        FakeSessionBase.counter += 1
        self.id = f"session-{FakeSessionBase.counter}"
        self.directory = Path(root)
        self.options = options
        self.events = []
        self.lock = RLock()
        self.started = perf_counter()
        self.first_pcm = False
        self.status = "created"
        self.state = None
        self.timeline = FakeTimeline()


class FakePipeline:
    def __init__(self, action):
        self.action = action
        self.closed = False

    def run(self, session):
        self.action(session)

    def close(self):
        self.closed = True


class FakeWorker:
    def __init__(self, pipeline, bits=4):
        self.bits = bits
        self._pipeline = pipeline
        self.pipeline_calls = []
        self.sessions = {}

    def pipeline(self, mode="generate", depth=2):
        self.pipeline_calls.append((mode, depth))
        self.mode = mode
        self.depth = depth
        return self._pipeline

    def remember(self, session):
        self.sessions[session.id] = session

    def session(self, token):
        return self.sessions.get(token)


def job(**values):
    return {
        "style": "Warm piano",
        "lyrics": "[Verse]\nhello",
        "seed": 7,
        "cot": "full",
        "abc": "",
        "mode": "generate",
        "instrumental": False,
        "steps": 16,
        "cfg_scale": 1.0,
        "sampling": {},
        **values,
    }


def audio(length=48):
    return np.full((length, 2), 0.25, dtype=np.float32)


@pytest.fixture
def patched(tmp_path, monkeypatch):
    def setup(child):
        scratch = tmp_path / f"scratch-{child.__name__.split('.')[-1]}"
        scratch.mkdir(exist_ok=True)
        monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(scratch))
        monkeypatch.setattr(child, "_session_base", lambda: FakeSessionBase)
        monkeypatch.setattr(child, "_validate_options", lambda values: dict(values))
        return scratch

    return setup


@pytest.mark.parametrize(("child",), CHILDREN)
def test_audio_events_split_and_clip_pcm(child, monkeypatch):
    lines = []
    monkeypatch.setattr(child, "_write_stdout", lines.append)
    child._emit_audio("req-1", 100, np.array([[2.0, -2.0]] * 13000, dtype=np.float32))
    events = [json.loads(line) for line in lines]
    assert [event["event"]["start"] for event in events] == [100, 12100]
    assert [event["event"]["end"] for event in events] == [12100, 13100]
    first = base64.b64decode(events[0]["event"]["pcm"])
    samples = np.frombuffer(first, dtype="<i2")
    assert samples[0] == 32767 and samples[1] == -32767


@pytest.mark.parametrize(
    ("child",),
    CHILDREN,
)
def test_streaming_answer_emits_audio_only_when_requested(child, patched, monkeypatch):
    patched(child)
    lines = []
    monkeypatch.setattr(child, "_write_stdout", lines.append)

    def action(session):
        session.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}}
        session.append(0, audio())
        session.status = "complete"

    worker = FakeWorker(FakePipeline(action))
    reply = child.answer(worker, job(stream=True, request_id="req-9"))
    assert reply["wav"] and lines
    events = [json.loads(line) for line in lines]
    assert events[0]["request_id"] == "req-9" and events[0]["event"]["type"] == "audio"
    assert events[0]["event"]["start"] == 0 and events[0]["event"]["end"] == 48
    lines.clear()
    child.answer(worker, job(stream=False, request_id="req-10"))
    assert lines == []


@pytest.mark.parametrize(("child",), CHILDREN)
def test_studio_session_forks_audio_and_score_in_memory(child, patched, tmp_path):
    patched(child)
    events, audio_events = [], []
    session = child._studio_session(
        FakeSessionBase,
        tmp_path,
        {"seed": 7, "loop_depth": 2},
        lambda e, f: events.append(e),
        lambda s, c: audio_events.append(s),
    )
    samples = audio(3840)
    session.append(0, samples)
    session.timeline.committed = 3840
    state: Any = {
        "stage": "music",
        "music_tokens": [1, 2, 3],
        "ids": [100, 1, 2, 3, 2],
        "music_id_range": (1, 3),
        "abc": "X:1\nK:C\nC4|",
        "plan": "plan",
        "metadata": {"bpm": 120},
    }
    session.state = state
    branch = session.fork_audio(tmp_path / "branch", 8, 0.08, lambda e, f: None, lambda s, c: None)
    assert branch.state["music_tokens"] == [1, 2] and branch.state["ids"] == [100, 1, 2]
    assert branch.options["seed"] == 8 and branch.options["loop_depth"] == 2
    assert branch.audio().shape == (3840, 2)
    assert any(e["event"] == "fork" for e in branch.events)
    zero = session.fork_audio(tmp_path / "zero", 9, 0, lambda e, f: None, lambda s, c: None)
    assert zero.state["music_tokens"] == [] and zero.state["ids"] == []

    session.events.append({"event": "abc", "text": "X:1\nK:C\nC4|D4|"})
    session.options["abc"] = True
    state["condition"] = {"caption": "x"}
    state["stage"] = "music"
    state["abc_prompt_ids"] = [1]
    state["abc_tokens"] = [2]
    score_branch = session.fork_score(tmp_path / "score", 8, "X:1\nK:C\nC4|", lambda e, f: None, lambda s, c: None)
    assert score_branch.state["stage"] == "abc" and score_branch.state["abc_cut"] == "X:1\nK:C\nC4|"
    with pytest.raises(ValueError, match="complete prefix"):
        session.fork_score(tmp_path / "bad", 8, "X:1\n", lambda e, f: None, lambda s, c: None)
    state["stage"] = "abc"
    session.options["abc"] = False
    with pytest.raises(ValueError, match="existing score"):
        session.fork_score(tmp_path / "none", 8, "X:1\nK:C\nC4|", lambda e, f: None, lambda s, c: None)
    session.options["abc"] = True
    session.state.pop("condition")
    with pytest.raises(ValueError, match="existing score"):
        session.fork_score(tmp_path / "none", 8, "X:1\nK:C\nC4|", lambda e, f: None, lambda s, c: None)

    with pytest.raises(ValueError, match="music-token"):
        state["stage"] = "abc"
        session.fork_audio(tmp_path / "x", 8, 0, lambda e, f: None, lambda s, c: None)
    state["stage"] = "music"
    with pytest.raises(ValueError, match="outside"):
        session.fork_audio(tmp_path / "x", 8, 10, lambda e, f: None, lambda s, c: None)
    session.timeline.committed = 5
    with pytest.raises(ValueError, match="length does not match"):
        session.fork_audio(tmp_path / "x", 8, 0, lambda e, f: None, lambda s, c: None)
    session.timeline.committed = 3840
    state["ids"] = [100]
    with pytest.raises(ValueError, match="ID prefix"):
        session.fork_audio(tmp_path / "x", 8, 0.08, lambda e, f: None, lambda s, c: None)


class RetakeSession:
    def __init__(self, options):
        self.id = "retaken-session"
        self.options = options
        self.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}}
        self.events = []
        self.status = "complete"

    def audio(self):
        return audio()


@pytest.mark.parametrize(("child",), CHILDREN)
def test_retake_runs_from_a_warm_session(child, patched, tmp_path):
    patched(child)
    calls = []
    retake_session = RetakeSession({"seed": 8, "loop_depth": 1})

    class Source:
        def fork_audio(self, root, seed, seconds, event_handler, audio_handler):
            calls.append(("time", seed, seconds, root.name))
            return retake_session

        def fork_score(self, root, seed, prefix, event_handler, audio_handler):
            calls.append(("score", seed, prefix, root.name))
            return retake_session

    worker = FakeWorker(FakePipeline(lambda session: None))
    worker.sessions["source"] = Source()
    result = child.answer(worker, job(mode="retake", retake_of="source", retake_seconds=1.5, seed=8))
    assert result["metadata"]["mode"] == "retake" and result["metadata"]["retake"] == {"kind": "time", "seconds": 1.5}
    assert worker.pipeline_calls[-1] == ("generate", 1)
    assert calls[-1][0] == "time" and calls[-1][2] == 1.5
    result = child.answer(worker, job(mode="retake", retake_of="source", retake_abc_prefix="X:1\nK:C\nC4|", seed=9))
    assert result["metadata"]["retake"]["kind"] == "score" and calls[-1][0] == "score"
    retake_session.options = {"seed": 10, "loop_depth": 7}
    result = child.answer(worker, job(mode="retake", retake_of="source", retake_seconds=0, seed=10, loop_depth=3))
    assert result["metadata"]["loop_depth"] == 3 and worker.pipeline_calls[-1] == ("generate", 3)
    retake_session.options = {"seed": 10}
    result = child.answer(worker, job(mode="retake", retake_of="source", retake_seconds=0, seed=10))
    assert result["metadata"]["loop_depth"] == 2 and worker.pipeline_calls[-1] == ("generate", 2)

    with pytest.raises(ValueError, match="no longer warm"):
        child.answer(worker, job(mode="retake", retake_of="missing", retake_seconds=0, seed=1))
    with pytest.raises(ValueError, match="integer seed"):
        child.answer(worker, job(mode="retake", retake_of="source", retake_seconds=0, seed="x"))
    worker.sessions["source"] = Source()
    with pytest.raises(ValueError, match="finite number"):
        child.answer(worker, job(mode="retake", retake_of="source", retake_seconds="x", seed=1))
    with pytest.raises(ValueError, match="loop_depth"):
        child.answer(worker, job(mode="retake", retake_of="source", retake_seconds=0, seed=1, loop_depth=5))


@pytest.mark.parametrize(("child",), CHILDREN)
def test_worker_depth_reloads_and_retained_sessions_evict(child, patched, monkeypatch, tmp_path):
    patched(child)
    created = []

    def pipeline_factory(commands, logs):
        pipeline = FakePipeline(lambda session: None)
        created.append(pipeline)
        return pipeline

    monkeypatch.setattr(child, "_worker_commands", lambda args: {"lm": ["lm"]})
    monkeypatch.setattr(child, "_pipeline", pipeline_factory)
    worker = child.Worker(Namespace(bits=4, models=None, drafter=None, sheetsage2_dir="", lm_backend="vllm"))
    first = worker.pipeline("generate", 1)
    assert worker.pipeline("generate", 1) is first
    changed = worker.pipeline("generate", 3)
    assert changed is not first and first.closed and child.os.environ["ACEMUSIC_LOOP_DEPTH"] == "3"
    plan = worker.pipeline("plan", 3)
    assert plan is not changed and changed.closed
    for index in range(3):
        worker.remember(SimpleNamespace(id=f"s{index}"))
    assert worker.session("s0") is None and worker.session("s2").id == "s2"
    worker.release()
    assert worker.session("s2") is None and worker._depth is None
    assert worker._pipeline is None


@pytest.mark.parametrize(("child",), CHILDREN)
def test_loop_depth_validation_and_env(child, patched):
    patched(child)
    with pytest.raises(ValueError, match="loop_depth"):
        child.answer(FakeWorker(FakePipeline(lambda session: None)), job(loop_depth=4))


@pytest.mark.parametrize(("child",), CHILDREN)
def test_write_stdout_emits_a_line_and_emit_accepts_no_handler(child, monkeypatch):
    import io

    stream = io.StringIO()
    monkeypatch.setattr(child.sys, "__stdout__", stream)
    child._write_stdout("line")
    assert stream.getvalue() == "line\n"
    session = child._studio_session(FakeSessionBase, Path("."), {"seed": 1}, None, None)
    session.emit("plan", text="x")
    assert session.events[-1]["event"] == "plan"


@pytest.mark.parametrize(("child",), CHILDREN)
def test_fork_without_score_and_stage_abc_and_answer_score_shifts(child, patched, tmp_path):
    patched(child)
    session = child._studio_session(FakeSessionBase, tmp_path, {"seed": 1, "loop_depth": 2}, lambda *_: None)
    session.append(0, audio(3840))
    session.timeline.committed = 3840
    session.state = {
        "stage": "music",
        "music_tokens": [1, 2],
        "ids": [1, 2],
        "music_id_range": (1, 2),
        "condition": {"caption": "x"},
        "plan": "p",
        "metadata": {},
    }
    branch = session.fork_audio(tmp_path / "a", 2, 0.08, None, None)
    assert "abc" not in branch.state
    session.options["abc"] = True
    session.state["stage"] = "abc"
    session.state["abc"] = "X:1\nK:C\nC4|"
    score_branch = session.fork_score(tmp_path / "s", 2, "X:1\nK:C\nC4|", None, None)
    assert score_branch.state["stage"] == "abc"

    captured = {}

    def action(inner):
        captured.update(inner.options)
        inner.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}}
        inner.append(0, audio())
        inner.status = "complete"

    worker = FakeWorker(FakePipeline(action))
    reply = child.answer(worker, job(abc="X:1\nK:C\nC4|", score_semitones=2, score_octaves=-1, loop_depth=2))
    assert captured["score_semitones"] == 2 and captured["score_octaves"] == -1
    assert reply["metadata"]["loop_depth"] == 2 and worker.pipeline_calls[-1] == ("generate", 2)
