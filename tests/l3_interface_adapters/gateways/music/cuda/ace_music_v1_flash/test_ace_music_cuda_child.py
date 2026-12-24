import base64
import io
import json
import sys
import types
from argparse import ArgumentParser
from pathlib import Path
from threading import RLock
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash import ace_music_cuda_child as child


class FakeSessionBase:
    def __init__(self, root, options):
        self.id = "test-session"
        self.directory = root
        self.options = options
        self.events = []
        self.lock = RLock()
        self.started = perf_counter()
        self.first_pcm = False
        self.status = "created"
        self.state = None


class FakePipeline:
    def __init__(self, action):
        self.action = action
        self.closed = False

    def run(self, session):
        self.action(session)

    def close(self):
        self.closed = True


class FakeWorker:
    def __init__(self, bits=8, pipeline=None):
        self.bits = bits
        self._pipeline = pipeline or FakePipeline(lambda session: None)
        self.pipeline_calls = 0
        self.sessions = {}

    def pipeline(self, mode="generate", depth=2):
        self.pipeline_calls += 1
        self.mode = mode
        self.depth = depth
        return self._pipeline

    def remember(self, session):
        self.sessions[session.id] = session

    def session(self, token):
        return self.sessions.get(token)


def job(**values):
    return {
        "style": "Warm piano pop",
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


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path / "scratch"))
    (tmp_path / "scratch").mkdir()
    monkeypatch.setattr(child, "_session_base", lambda: FakeSessionBase)
    monkeypatch.setattr(child, "_validate_options", lambda options: options)
    return tmp_path / "scratch"


def run_answer(action, payload=None, bits=8):
    pipeline = FakePipeline(action)
    worker = FakeWorker(bits, pipeline)
    reply = child.answer(worker, payload or job())
    return reply, worker, pipeline


def test_generate_returns_wav_and_metadata_and_reports_numeric_progress(scratch, capsys):
    audio = np.ones((48, 2), dtype=np.float32) * 0.25

    def action(session):
        session.emit("lm_progress", stage="music", tokens=12, seconds=1.0)
        session.emit("generation_progress", stage="music", current=4, total=8)
        session.state = {
            "abc": "X:1\nK:C\nC4|",
            "metadata": {"bpm": 120, "keyscale": "C major", "timesignature": 4, "language": "en", "caption": "x"},
            "condition": {"duration_seconds": 2.0, "caption": "x", "lyrics": "hello"},
            "music_tokens": [1, 2],
        }
        session.append(0, audio)
        session.status = "complete"

    reply, worker, _ = run_answer(action)

    decoded, rate = soundfile.read(io.BytesIO(base64.b64decode(reply["wav"])), always_2d=True)
    assert decoded.shape == (48, 2) and rate == 48000
    assert reply["score"] == "X:1\nK:C\nC4|"
    metadata = reply["metadata"]
    assert metadata["engine"] == "ace-music-v1-flash"
    assert metadata["model"] == "ace_music_v1_flash" and metadata["precision"] == "CUDA 8-bit"
    assert metadata["seed"] == 7 and metadata["sample_rate"] == 48000 and metadata["mode"] == "generate"
    assert metadata["plan"] == {
        "bpm": 120,
        "keyscale": "C major",
        "timesignature": 4,
        "language": "en",
        "duration_seconds": 2.0,
    }
    assert metadata["music_tokens"] == 2 and metadata["seconds"] == pytest.approx(0.001)
    assert worker.pipeline_calls == 1
    err = capsys.readouterr().err
    assert "step 12/0" in err and "step 4/8" in err
    assert "Warm piano pop" not in err and "hello" not in err


def test_plan_returns_the_score_without_audio(scratch):
    captured = {}

    def action(session):
        captured.update(session.options)
        session.state = {"abc": "X:1\nK:C\nC4|", "metadata": {"bpm": 90}, "condition": {}}
        session.status = "complete"

    reply, _, _ = run_answer(action, job(mode="plan"))

    assert reply["wav"] == "" and reply["score"] == "X:1\nK:C\nC4|"
    assert captured["abc"] is True and captured["music"] is False
    assert reply["metadata"]["mode"] == "plan"
    assert reply["metadata"]["plan"] == {"bpm": 90}
    assert "seconds" not in reply["metadata"] and "music_tokens" not in reply["metadata"]


def test_a_supplied_score_reaches_the_ace_options(scratch):
    captured = {}

    def action(session):
        captured.update(session.options)
        session.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}}
        session.status = "complete"

    run_answer(action, job(mode="plan", abc="X:1\nK:C\nC4|"))

    assert captured["score"] == "X:1\nK:C\nC4|"


def test_plan_controls_reach_the_ace_options(scratch):
    captured = {}

    def action(session):
        captured.update(session.options)
        session.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}}
        session.status = "complete"

    run_answer(
        action,
        job(
            mode="plan",
            duration=60.0,
            max_duration=120.0,
            bpm=90.0,
            keyscale="A minor",
            timesignature="4",
            language="en",
            plan_caption="Warm",
        ),
    )

    assert captured["duration"] == 60.0 and captured["max_duration"] == 120.0 and captured["bpm"] == 90.0
    assert captured["keyscale"] == "A minor" and captured["timesignature"] == "4"
    assert captured["language"] == "en" and captured["plan_caption"] == "Warm"


def test_plan_refuses_an_empty_score(scratch):
    def action(session):
        session.state = {"abc": "  ", "metadata": {}, "condition": {}}
        session.status = "complete"

    with pytest.raises(ValueError, match="composition score"):
        run_answer(action, job(mode="plan"))


def test_a_failed_song_reports_its_error_and_tolerates_no_error_event(scratch):
    def failed(session):
        session.emit("error", message="worker failed")
        session.state = {}
        session.status = "failed"

    with pytest.raises(RuntimeError, match="failed: worker failed"):
        run_answer(failed)

    def failed_silently(session):
        session.state = {}
        session.status = "failed"

    with pytest.raises(RuntimeError, match="ACE Music generation failed"):
        run_answer(failed_silently)


@pytest.mark.parametrize(
    "audio",
    [
        np.zeros((48,), dtype=np.float32),
        np.zeros((48, 1), dtype=np.float32),
        np.zeros((0, 2), dtype=np.float32),
        np.full((48, 2), np.nan, dtype=np.float32),
    ],
    ids=["shape", "channels", "empty", "nan"],
)
def test_bad_audio_is_refused(scratch, audio):
    def action(session):
        session.state = {"metadata": {}, "condition": {}, "abc": ""}
        session.append(0, audio)
        session.status = "complete"

    with pytest.raises(ValueError, match="finite 48 kHz stereo"):
        run_answer(action)


@pytest.mark.parametrize(
    "payload",
    [
        job(mode="cover"),
        job(cot="melody"),
        job(mode="plan", cot="off"),
        job(style=""),
        job(style="a" * 4096, lyrics="b", instrumental=False),
        job(sampling={"max_tokens": 4096}),
        job(sampling={"unknown": 1}),
        job(sampling="bad"),
        job(cfg_scale="x"),
        job(cfg_scale=0),
        job(cfg_scale=21),
    ],
)
def test_invalid_jobs_are_refused_before_loading(scratch, payload):
    def action(session):
        raise AssertionError("the pipeline must not run")

    with pytest.raises(ValueError):
        run_answer(action, payload)


def test_sampling_maps_studio_fields_to_each_ace_stage():
    assert child._sampling({}) == {}
    nested = child._sampling(
        {"temperature": 0.8, "top_p": 0.9, "top_k": 40, "repetition_penalty": 1.1, "penalty_window": 32}
    )
    assert nested == {
        stage: {"temperature": 0.8, "top_p": 0.9, "top_k": 40, "penalty": 1.1, "window": 32}
        for stage in ("plan", "abc", "music")
    }


def test_studio_session_keeps_audio_in_memory_and_emits_events(tmp_path):
    seen = []
    session = child._studio_session(
        FakeSessionBase, tmp_path, {"seed": 1}, lambda event, fields: seen.append((event, fields))
    )
    session.save()
    session.append(0, np.empty((0, 2), dtype=np.float32))
    assert session.audio().shape == (0, 2)

    with pytest.raises(RuntimeError, match="committed prefix"):
        session.append(1, np.zeros((2, 2), dtype=np.float32))

    first = np.ones((4, 2), dtype=np.float32)
    session.append(0, first, retained=True)
    assert session.first_pcm is False
    second = np.full((3, 2), 0.5, dtype=np.float32)
    session.append(4, second)
    assert session.first_pcm is True
    third = np.full((2, 2), 0.25, dtype=np.float32)
    session.append(7, third)
    assert session.audio().shape == (9, 2)

    events = [event for event, _ in seen]
    assert events == ["audio", "audio", "first_pcm", "audio"]
    assert session.events[-1]["end"] == 9


def test_progress_prints_only_numbers(capsys):
    child._progress("lm_progress", {"tokens": None})
    child._progress("generation_progress", {"current": None, "total": None})
    child._progress("generation_progress", {"current": 3, "total": 9})
    child._progress("metadata", {"caption": "secret"})

    err = capsys.readouterr().err
    assert "step 0/0" in err and "step 3/9" in err
    assert "secret" not in err


def test_metadata_handles_missing_plan_and_condition():
    worker = SimpleNamespace(bits=8)
    metadata = child._metadata(worker, {"seed": 3}, {}, "plan", perf_counter())

    assert metadata["precision"] == "CUDA 8-bit"
    assert metadata["plan"] == {}
    assert "duration_seconds" not in metadata["plan"]
    assert "music_tokens" not in metadata and "seconds" not in metadata


def test_worker_keeps_one_pipeline_per_mode_and_releases_it(tmp_path, monkeypatch):
    calls = []
    built = []
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    commands = {"lm": ["lm"], "dit": ["dit"], "audio": ["audio"], "decoder": ["decoder"]}
    monkeypatch.setattr(child, "_worker_commands", lambda args: calls.append(args) or dict(commands))

    def build(selected, logs):
        pipeline = FakePipeline(lambda s: None)
        built.append((selected, logs, pipeline))
        return pipeline

    monkeypatch.setattr(child, "_pipeline", build)
    args = SimpleNamespace(bits=None, models="~/ace-models")

    worker = child.Worker(args)
    first = worker.pipeline("generate")
    second = worker.pipeline("generate")
    plan = worker.pipeline("plan")

    assert first is second and worker.bits == 8
    assert calls[0].models == Path.home() / "ace-models"
    assert len(built) == 2
    assert built[0][0] == commands and built[0][1] == tmp_path / "ace-music-logs"
    assert built[1][0] == {"lm": ["lm"]}
    assert first.closed is True and plan is not first
    worker.release()
    assert plan.closed is True
    worker.release()
    assert worker.pipeline("generate") is not plan
    assert len(built) == 3
    plain = child.Worker(SimpleNamespace(bits=8, models=None))
    plain.pipeline("generate")
    plain.release()
    assert calls[-1].models is None


def test_download_fetches_the_pinned_native_folders_and_prepares_the_drafter(monkeypatch, tmp_path):
    calls = []
    prepared = []
    monkeypatch.setattr(child, "_snapshot_download", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(child, "_prepare_drafter", lambda model_dir, bits: prepared.append((model_dir, bits)))

    child.download_weights(SimpleNamespace(models=str(tmp_path / "ace"), bits=None))
    child.download_weights(SimpleNamespace(models=str(tmp_path / "ace"), bits=4, lm_backend="vllm"))
    child.download_weights(SimpleNamespace(models=str(tmp_path / "ace"), bits=16, lm_backend="transformers"))

    first, second, third = calls
    assert first["repo_id"] == child.MODEL_REPO and first["revision"] == child.MODEL_REVISION
    assert first["local_dir"] == str(tmp_path / "ace")
    assert "lm-int8/*" in first["allow_patterns"] and "drafter/*" in first["allow_patterns"]
    assert "lm-int4/*" in second["allow_patterns"] and "drafter/*" in second["allow_patterns"]
    assert "lm/*" in third["allow_patterns"] and "drafter/*" not in third["allow_patterns"]
    assert prepared == [(tmp_path / "ace", 8), (tmp_path / "ace", 4)]


def test_prepare_drafter_needs_the_source_and_target_files(tmp_path, monkeypatch):
    prepared = []
    module = types.ModuleType("acemusic.backend.pytorch.lm_reduce_drafter")
    vars(module)["prepare"] = lambda source, target: prepared.append((source, target)) or "cache"
    monkeypatch.setitem(sys.modules, "acemusic.backend.pytorch.lm_reduce_drafter", module)

    assert child._prepare_drafter(tmp_path, 8) is None
    for name in (
        "drafter/model.safetensors",
        "drafter/config.json",
        "lm-int8/model.safetensors",
        "lm-int8/config.json",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    assert child._prepare_drafter(tmp_path, 8) == "cache"
    assert prepared == [(tmp_path / "drafter", tmp_path / "lm-int8")]


def test_drafter_cache_is_used_only_for_a_prepared_vllm_target(tmp_path):
    assert child._drafter_cache(SimpleNamespace(bits=8, models=None)) is None
    assert child._drafter_cache(SimpleNamespace(bits=8, models=tmp_path, drafter="explicit")) is None
    assert child._drafter_cache(SimpleNamespace(bits=8, models=tmp_path, lm_backend="transformers")) is None
    assert child._drafter_cache(SimpleNamespace(bits=8, models=tmp_path, lm_backend="vllm")) is None
    cache = tmp_path / "lm-int8" / ".acemusic" / "drafter"
    cache.mkdir(parents=True)
    for name in ("model.safetensors", "config.json"):
        (cache / name).write_text("{}")
    assert child._drafter_cache(SimpleNamespace(bits=8, models=tmp_path, lm_backend="vllm")) == cache
    assert child._drafter_cache(SimpleNamespace(bits=8, models=tmp_path)) == cache


def test_worker_attaches_a_prepared_drafter_only_when_present(tmp_path, monkeypatch):
    cache = tmp_path / "lm-int8" / ".acemusic" / "drafter"
    cache.mkdir(parents=True)
    for name in ("model.safetensors", "config.json"):
        (cache / name).write_text("{}")
    seen = []
    monkeypatch.setattr(child, "_worker_commands", lambda args: seen.append(args.drafter) or {"lm": ["lm"]})
    monkeypatch.setattr(child, "_pipeline", lambda commands, logs: FakePipeline(lambda s: None))
    args = SimpleNamespace(bits=8, models=str(tmp_path), lm_backend="vllm", drafter=None)
    worker = child.Worker(args)
    worker.pipeline("generate")
    assert seen == [cache]
    assert args.drafter == cache
    explicit = SimpleNamespace(bits=8, models=str(tmp_path), lm_backend="vllm", drafter="mine")
    child.Worker(explicit).pipeline("generate")
    assert seen[1] == "mine"


def test_the_ace_imports_stay_behind_helpers(monkeypatch):
    ace = types.ModuleType("acemusic")
    ace.__path__ = []
    backend = types.ModuleType("acemusic.backend")
    vars(backend)["add_model_arguments"] = lambda parser: parser.add_argument("--models")
    vars(backend)["worker_commands"] = lambda args: {"lm": ["lm"]}
    options = types.ModuleType("acemusic.options")
    vars(options)["validate_options"] = lambda values: {**values, "validated": True}
    session = types.ModuleType("acemusic.session")
    vars(session)["Session"] = FakeSessionBase
    pipeline = types.ModuleType("acemusic.pipeline")
    built = []

    class Pipeline:
        def __init__(self, commands, logs, *, quiet=False):
            built.append((commands, logs, quiet))

    vars(pipeline)["Pipeline"] = Pipeline
    hub = types.ModuleType("huggingface_hub")
    vars(hub)["snapshot_download"] = lambda **kwargs: kwargs
    vars(ace).update({"backend": backend, "options": options, "session": session, "pipeline": pipeline})
    for name, module in {
        "acemusic": ace,
        "acemusic.backend": backend,
        "acemusic.options": options,
        "acemusic.session": session,
        "acemusic.pipeline": pipeline,
        "huggingface_hub": hub,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    parser = ArgumentParser()
    child._model_arguments(parser)
    assert parser.parse_args(["--models", "x"]).models == "x"
    assert child._validate_options({"caption": "x"})["validated"] is True
    assert child._session_base() is FakeSessionBase
    assert child._worker_commands(SimpleNamespace()) == {"lm": ["lm"]}
    assert isinstance(child._pipeline({"lm": ["lm"]}, "logs"), Pipeline)
    assert built == [({"lm": ["lm"]}, "logs", True)]
    assert child._snapshot_download(repo_id="r") == {"repo_id": "r"}


def test_the_script_entrypoint_downloads_and_returns(monkeypatch, tmp_path):
    import runpy

    ace = types.ModuleType("acemusic")
    ace.__path__ = []
    backend = types.ModuleType("acemusic.backend")

    def add_model_arguments(parser):
        parser.add_argument("--models")
        parser.add_argument("--bits", type=int)

    vars(backend)["add_model_arguments"] = add_model_arguments
    vars(ace)["backend"] = backend
    calls = []
    hub = types.ModuleType("huggingface_hub")
    vars(hub)["snapshot_download"] = lambda **kwargs: calls.append(kwargs)
    monkeypatch.setitem(sys.modules, "acemusic", ace)
    monkeypatch.setitem(sys.modules, "acemusic.backend", backend)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setattr(sys, "argv", ["child", "--models", str(tmp_path / "ace"), "--bits", "4", "--download"])

    runpy.run_path(child.__file__, run_name="__main__")

    assert calls[0]["repo_id"] == child.MODEL_REPO
    assert calls[0]["local_dir"] == str(tmp_path / "ace")


def test_main_download_returns_before_starting_models(monkeypatch, capsys):
    def arguments(parser):
        parser.add_argument("--models")
        parser.add_argument("--bits", type=int)

    downloaded = Mock()
    monkeypatch.setattr(child, "_model_arguments", arguments)
    monkeypatch.setattr(child, "download_weights", downloaded)
    monkeypatch.setattr(sys, "argv", ["child", "--models", "m", "--bits", "4", "--download"])

    child.main()

    downloaded.assert_called_once()
    assert downloaded.call_args.args[0].models == "m"
    assert capsys.readouterr().err == ""


def test_main_answers_each_line_and_names_failures(monkeypatch, capsys):
    def arguments(parser):
        parser.add_argument("--models")
        parser.add_argument("--bits", type=int)

    released = []
    answers = iter(
        [
            {"wav": "wav", "score": "X:1", "metadata": {}},
            ValueError("bad job"),
            RuntimeError("engine failed"),
        ]
    )

    def reply(worker, payload):
        outcome = next(answers)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    class Worker:
        def __init__(self, args):
            self.args = args
            self.bits = args.bits

        def release(self):
            released.append(True)

    monkeypatch.setattr(child, "_model_arguments", arguments)
    monkeypatch.setattr(child, "Worker", Worker)
    monkeypatch.setattr(child, "answer", reply)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(job(request_id="a"))
            + "\n"
            + json.dumps(job(request_id="b"))
            + "\n"
            + json.dumps(job(request_id="c"))
            + "\n"
            + "not json\n"
        ),
    )
    monkeypatch.setattr(sys, "argv", ["child", "--models", "m", "--bits", "8"])

    child.main()

    out, err = capsys.readouterr()
    replies = [json.loads(line) for line in out.splitlines()]
    assert [entry["request_id"] for entry in replies] == ["a", "b", "c", ""]
    assert replies[0]["wav"] == "wav" and "error" not in replies[0]
    assert replies[1] == {"error": "bad job", "kind": "input", "request_id": "b"}
    assert replies[2]["error"].startswith("ACE Music generation failed") and replies[2]["request_id"] == "c"
    assert "kind" not in replies[2] and "engine failed" not in replies[2]["error"]
    assert "Expecting value" in replies[3]["error"] and replies[3]["kind"] == "input"
    assert "ready" in err and "ValueError" in err and "RuntimeError" in err
    assert "bad job" not in err and "engine failed" not in err
    assert released == [True]


def test_audio_suffix_and_artifacts_cover_the_supported_formats(tmp_path):
    assert child._audio_suffix(b"RIFFxxxx") == ".wav"
    assert child._audio_suffix(b"ID3xxxx") == ".mp3"
    assert child._audio_suffix(b"\xff\xfbxxxx") == ".mp3"
    assert child._audio_suffix(b"OggSxxxx") == ".ogg"
    assert child._audio_suffix(b"fLaCxxxx") == ".flac"
    assert child._audio_suffix(b"other") == ".bin"
    folder = tmp_path / "out"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.mid").write_bytes(b"midi")
    (folder / "sub" / "b.midi").write_bytes(b"midi2")
    (folder / "c.lab").write_text("label")
    (folder / "d.txt").write_text("skip")
    artifacts = child._artifacts(folder)
    assert [(item["name"], item["content_type"]) for item in artifacts] == [
        ("a.mid", "audio/midi"),
        ("b.midi", "audio/midi"),
        ("c.lab", "text/plain"),
    ]
    assert base64.b64decode(artifacts[2]["base64"]) == b"label"


def test_sheetsage2_python_and_runner_paths(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError, match="SheetSage2 needs"):
        child._sheetsage2_python(tmp_path)
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    assert child._sheetsage2_python(tmp_path) == python
    script = tmp_path / ".venv" / "Scripts" / "python.exe"
    script.parent.mkdir(parents=True)
    script.write_text("")
    python.unlink()
    assert child._sheetsage2_python(tmp_path) == script
    ace = types.ModuleType("acemusic")
    ace.__file__ = str(tmp_path / "acemusic" / "__init__.py")
    monkeypatch.setitem(sys.modules, "acemusic", ace)
    assert child._sheetsage2_runner() == tmp_path / "acemusic" / "cover" / "sheetsage2_runner.py"


def run_sheetsage2_case(tmp_path, monkeypatch, result, task="melody-full", returncode=0, stderr="", stdout=""):
    root = tmp_path / f"ss2-{len(list(tmp_path.glob('ss2-*')))}"
    root.mkdir()
    python = root / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    runner = tmp_path / "runner.py"
    runner.write_text("")
    monkeypatch.setattr(child, "_sheetsage2_runner", lambda: runner)
    commands = []

    def fake_run(command, capture_output, text, timeout):
        commands.append(command)
        path = Path(command[command.index("--result") + 1])
        path.write_text(json.dumps(result))
        if returncode == 0:
            out = Path(command[command.index("--out") + 1])
            (out / "score.mid").write_bytes(b"m")
        return SimpleNamespace(returncode=returncode, stderr=stderr, stdout=stdout)

    monkeypatch.setattr(child.subprocess, "run", fake_run)
    return root, commands, fake_run


def test_run_sheetsage2_returns_score_and_report(tmp_path, monkeypatch):
    root, commands, _ = run_sheetsage2_case(
        tmp_path,
        monkeypatch,
        {"abc": "X:1\nK:C\nC4|", "device": "mps", "seconds": 12.5, "warnings": ["w"]},
        task="melody-full",
    )
    score, metadata = child._run_sheetsage2(root, b"RIFFdata", "melody-full", tmp_path)
    assert score == "X:1\nK:C\nC4|"
    assert metadata["transcription"] == {"device": "mps", "seconds": 12.5, "warnings": ["w"]}
    assert metadata["artifacts"][0]["name"] == "score.mid"
    assert "--melody-only" in commands[0]
    assert child._run_sheetsage2(root, b"RIFFdata", "full", tmp_path)[0].startswith("X:1")
    assert "--melody-only" not in commands[1]


def test_run_sheetsage2_failures_are_explicit(tmp_path, monkeypatch):
    root, _, _ = run_sheetsage2_case(tmp_path, monkeypatch, {}, returncode=1, stderr="bad things\n")
    with pytest.raises(RuntimeError, match="SheetSage2 failed: bad things"):
        child._run_sheetsage2(root, b"data", "full", tmp_path)
    root2, _, _ = run_sheetsage2_case(tmp_path, monkeypatch, {}, returncode=2, stderr="", stdout="")
    with pytest.raises(RuntimeError, match="with exit code 2"):
        child._run_sheetsage2(root2, b"data", "full", tmp_path)
    root3, _, _ = run_sheetsage2_case(tmp_path, monkeypatch, {"abc_error": "no bars"})
    with pytest.raises(ValueError, match="could not write a score"):
        child._run_sheetsage2(root3, b"data", "full", tmp_path)
    root4, _, _ = run_sheetsage2_case(tmp_path, monkeypatch, {"abc": "  "})
    with pytest.raises(ValueError, match="did not return a score"):
        child._run_sheetsage2(root4, b"data", "full", tmp_path)
    monkeypatch.setattr(child, "_sheetsage2_runner", lambda: tmp_path / "missing.py")
    with pytest.raises(FileNotFoundError, match="no SheetSage2 runner"):
        child._run_sheetsage2(root4, b"data", "full", tmp_path)


def test_worker_transcribe_caches_by_audio_and_task(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    worker = child.Worker(SimpleNamespace(bits=8, models=None, sheetsage2_dir=str(tmp_path)))
    with pytest.raises(ValueError, match="Upload reference audio"):
        worker.transcribe({"reference_audio": ""})
    worker_no = child.Worker(SimpleNamespace(bits=8, models=None, sheetsage2_dir=""))
    with pytest.raises(ValueError, match="needs SheetSage2"):
        worker_no.transcribe({"reference_audio": base64.b64encode(b"audio").decode(), "transcription_task": "full"})
    calls = []
    monkeypatch.setattr(
        child,
        "_run_sheetsage2",
        lambda root, raw, task, scratch: calls.append((root, task)) or ("X:1", {"transcription": {"seconds": 2}}),
    )
    payload = {"reference_audio": base64.b64encode(b"audio").decode(), "transcription_task": "full"}
    score, first = worker.transcribe(payload)
    assert score == "X:1" and first["transcription_cache_hit"] is False
    _, second = worker.transcribe(payload)
    assert second["transcription_cache_hit"] is True and len(calls) == 1
    worker.transcribe({**payload, "transcription_task": "melody-full"})
    assert len(calls) == 2 and calls[-1][1] == "melody-full"
    worker.release()
    worker.transcribe(payload)
    assert len(calls) == 3


def transcribing_worker(sheetsage2_dir, result, pipeline=None):
    worker = child.Worker(SimpleNamespace(bits=8, models=None, sheetsage2_dir=str(sheetsage2_dir)))
    worker.transcribe = Mock(return_value=result)
    if pipeline is not None:
        worker.pipeline = Mock(return_value=pipeline)
    return worker


def test_transcribe_mode_returns_score_only_without_running_the_pipeline(scratch):
    worker = SimpleNamespace(
        bits=8,
        sheetsage2_dir=str(scratch),
        transcribe=Mock(return_value=("X:1\nK:C\nC4|", {"transcription": {"seconds": 4.0}, "artifacts": []})),
    )
    reply = child.answer(
        worker, job(mode="transcribe", style="", lyrics="", reference_audio=base64.b64encode(b"RIFF").decode())
    )
    assert reply["wav"] == "" and reply["score"].endswith("C4|")
    assert reply["metadata"]["mode"] == "transcribe" and reply["metadata"]["transcription"]["seconds"] == 4.0


def test_cover_mode_transcribes_then_generates_from_the_score(scratch):
    captured = {}

    def action(session):
        captured.update(session.options)
        session.state = {"abc": "X:1\nK:C\nC4|", "metadata": {}, "condition": {}, "music_tokens": [1]}
        session.append(0, np.ones((48, 2), dtype=np.float32) * 0.1)
        session.status = "complete"

    worker = SimpleNamespace(
        bits=8,
        sheetsage2_dir=str(scratch),
        transcribe=Mock(return_value=("X:1\nK:C\nC4|", {"transcription": {"seconds": 12.6}, "artifacts": []})),
        pipeline=Mock(return_value=FakePipeline(action)),
    )
    reply = child.answer(
        worker,
        job(mode="cover", cot="melody", reference_audio=base64.b64encode(b"RIFF").decode()),
    )
    assert captured["score"] == "X:1\nK:C\nC4|" and captured["duration"] == 13.0
    assert captured["music"] is True and captured["abc"] is True
    assert reply["wav"] and reply["metadata"]["transcription"]["seconds"] == 12.6


def test_reference_modes_need_sheetsage2_and_audio(scratch):
    worker = SimpleNamespace(bits=8, sheetsage2_dir="", transcribe=Mock())
    for mode in ("transcribe", "cover"):
        with pytest.raises(ValueError, match="needs SheetSage2"):
            child.answer(worker, job(mode=mode, style="piano", reference_audio=base64.b64encode(b"x").decode()))
    worker.sheetsage2_dir = str(scratch)
    for mode in ("transcribe", "cover"):
        with pytest.raises(ValueError, match="Upload reference audio"):
            child.answer(worker, job(mode=mode, style="piano", reference_audio=""))


def test_unknown_mode_and_cover_duration_edges(scratch):
    with pytest.raises(ValueError, match="supports generate, plan, transcribe and cover"):
        child.answer(SimpleNamespace(bits=8), job(mode="edit"))
    for given, report, expected in (
        (30, {"seconds": 12.6}, 30.0),
        (None, {}, None),
        (None, {"seconds": 0.01}, None),
    ):
        captured = {}

        def action(session, captured=captured):
            captured.update(session.options)
            session.state = {"abc": "X:1", "metadata": {}, "condition": {}}
            session.append(0, np.ones((48, 2), dtype=np.float32) * 0.1)
            session.status = "complete"

        worker = SimpleNamespace(
            bits=8,
            sheetsage2_dir=str(scratch),
            transcribe=Mock(return_value=("X:1", {"transcription": report})),
            pipeline=Mock(return_value=FakePipeline(action)),
        )
        payload = job(mode="cover", reference_audio=base64.b64encode(b"RIFF").decode())
        payload["duration"] = given
        child.answer(worker, payload)
        assert captured.get("duration") == expected


@pytest.mark.parametrize(
    "text",
    [
        "CUDA out of memory. Tried to allocate 2.00 GiB.",
        "[METAL] Command buffer execution failed: Insufficient Memory (kIOGPUCommandBufferCallbackErrorOutOfMemory)",
        "Free memory on device cuda:0 (3.1/121.7 GiB) on startup is less than desired GPU memory utilization",
    ],
)
def test_a_failure_for_lack_of_memory_says_so_without_the_engine_text(text):
    message = child.failure_message(RuntimeError(f"ACE Music generation failed: {text}"))
    assert message.startswith("There was not enough free memory")
    assert "GiB" not in message and "METAL" not in message


def test_a_memory_failure_is_found_behind_the_error_that_hides_it():
    hidden = RuntimeError("worker stopped")
    hidden.__cause__ = RuntimeError("CUDA out of memory")
    assert child.failure_message(hidden).startswith("There was not enough free memory")


def test_any_other_failure_keeps_the_general_message():
    assert "check the engine installation" in child.failure_message(RuntimeError("Engine core initialization failed"))
