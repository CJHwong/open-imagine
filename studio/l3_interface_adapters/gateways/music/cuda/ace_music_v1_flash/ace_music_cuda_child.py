#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "acemusic @ git+https://github.com/ACE-Music/ACE-Music-V1-Flash@9ceb015365da1b90dbeaab9e64f8e75ca6db1e83",
#   "compressed-tensors==0.17.0",
#   "flash-linear-attention==0.6.0",
#   "torch==2.14.0",
#   "transformers==5.20.2",
#   "vllm==0.34.0",
# ]
# [tool.uv]
# exclude-newer = "2026-12-18T00:00:00Z"
# ///
"""ACE Music v1 Flash CUDA worker, isolated from Studio's dependency environment."""

import argparse
import base64
import contextlib
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import soundfile

MODEL_REPO = "ACE-Music/ACE-Music-V1-Flash"
MODEL_REVISION = "24af681c6be59f85cca8213a898de2e0b854ea04"
MAX_TEXT_CHARACTERS = 4096
SAMPLE_RATE = 48000
SAMPLING_KEYS = {
    "temperature": "temperature",
    "top_p": "top_p",
    "top_k": "top_k",
    "repetition_penalty": "penalty",
    "penalty_window": "window",
}


STREAM_SAMPLES = 12000
RETAINED_SESSIONS = 2


def log(message):
    print(message, file=sys.stderr, flush=True)


def _write_stdout(line):
    print(line, file=sys.__stdout__, flush=True)


def _stream_event(request_id, event):
    _write_stdout(json.dumps({"request_id": request_id, "event": event}, ensure_ascii=False))


def _emit_audio(request_id, start, chunk):
    samples = np.rint(np.clip(np.asarray(chunk, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    for offset in range(0, len(samples), STREAM_SAMPLES):
        piece = samples[offset : offset + STREAM_SAMPLES]
        first = start + offset
        _stream_event(
            request_id,
            {
                "type": "audio",
                "start": first,
                "end": first + len(piece),
                "sample_rate": SAMPLE_RATE,
                "format": "s16le",
                "pcm": base64.b64encode(piece.tobytes()).decode("ascii"),
            },
        )


def _model_arguments(parser):
    from acemusic.backend import add_model_arguments

    add_model_arguments(parser)


def _snapshot_download(**kwargs):
    from huggingface_hub import snapshot_download

    return snapshot_download(**kwargs)


def _validate_options(values):
    from acemusic.options import validate_options

    return validate_options(values)


def _session_base():
    from acemusic.session import Session

    return Session


def _worker_commands(args):
    from acemusic.backend import worker_commands

    return worker_commands(args)


def _pipeline(commands, logs):
    from acemusic.pipeline import Pipeline

    return Pipeline(commands, logs, quiet=True)


def _audio_suffix(raw):
    if raw.startswith(b"RIFF"):
        return ".wav"
    if raw.startswith(b"ID3") or raw[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3"
    if raw.startswith(b"OggS"):
        return ".ogg"
    if raw[:4] == b"fLaC":
        return ".flac"
    return ".bin"


def _sheetsage2_python(root):
    root = Path(root).expanduser()
    for candidate in (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"SheetSage2 needs a Python environment at {root}/.venv; see docs/how-to/music.md.")


def _sheetsage2_runner():
    import acemusic

    return Path(acemusic.__file__).with_name("cover") / "sheetsage2_runner.py"


def _artifacts(folder):
    artifacts = []
    for extension, content_type in ((".mid", "audio/midi"), (".midi", "audio/midi"), (".lab", "text/plain")):
        for path in sorted(Path(folder).rglob("*" + extension)):
            artifacts.append(
                {
                    "name": path.name,
                    "content_type": content_type,
                    "base64": base64.b64encode(path.read_bytes()).decode("ascii"),
                }
            )
    return artifacts


def _run_sheetsage2(root, raw, task, scratch):
    root = Path(root).expanduser()
    python = _sheetsage2_python(root)
    runner = _sheetsage2_runner()
    if not runner.is_file():
        raise FileNotFoundError("The installed ACE Music package has no SheetSage2 runner.")
    with TemporaryDirectory(prefix="ace-music-score-", dir=scratch) as folder:
        work = Path(folder)
        audio = work / ("reference" + _audio_suffix(raw))
        audio.write_bytes(raw)
        output = work / "score"
        output.mkdir()
        result_path = work / "result.json"
        command = [
            str(python),
            str(runner),
            "--root",
            str(root),
            "--audio",
            str(audio),
            "--out",
            str(output),
            "--result",
            str(result_path),
        ]
        if task != "full":
            command.append("--melody-only")
        completed = subprocess.run(command, capture_output=True, text=True, timeout=3600)
        if completed.returncode != 0:
            lines = (completed.stderr or completed.stdout or "").strip().splitlines()
            raise RuntimeError(
                "SheetSage2 failed" + (": " + lines[-1] if lines else f" with exit code {completed.returncode}.")
            )
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if result.get("abc_error"):
            raise ValueError(f"SheetSage2 could not write a score: {result['abc_error']}")
        score = str(result.get("abc") or "").strip()
        if not score:
            raise ValueError("SheetSage2 did not return a score.")
        report = {
            key: result[key]
            for key in ("device", "seconds", "load_seconds", "transcribe_seconds", "warnings")
            if key in result
        }
        return score, {"transcription": report, "artifacts": _artifacts(output)}


def _language_folder(bits, lm_backend):
    return "lm" if lm_backend == "transformers" or bits == 16 else f"lm-int{bits}"


def _prepare_drafter(model_dir, bits):
    """Reduce the released DSpark drafter to the music vocabulary for this vLLM target."""
    source = Path(model_dir) / "drafter"
    target = Path(model_dir) / _language_folder(bits, "vllm")
    needed = (
        source / "model.safetensors",
        source / "config.json",
        target / "model.safetensors",
        target / "config.json",
    )
    if not all(path.is_file() for path in needed):
        return None
    from acemusic.backend.pytorch.lm_reduce_drafter import prepare

    return prepare(source, target)


def _drafter_cache(args):
    """The prepared vLLM drafter cache for the selected language model, when it exists."""
    if getattr(args, "drafter", None) is not None or getattr(args, "models", None) is None:
        return None
    lm_backend = getattr(args, "lm_backend", None) or "vllm"
    if lm_backend != "vllm":
        return None
    model_dir = Path(args.models).expanduser()
    target = model_dir / _language_folder(args.bits or 8, lm_backend)
    cache = target / ".acemusic" / "drafter"
    files = (cache / "model.safetensors", cache / "config.json")
    return cache if all(path.is_file() for path in files) else None


def download_weights(args):
    """Fetch the native ACE Music folders this build loads."""
    model_dir = Path(args.models).expanduser()
    bits = args.bits or 8
    lm_backend = getattr(args, "lm_backend", None) or "vllm"
    folder = _language_folder(bits, lm_backend)
    patterns = [
        "config.json",
        "LICENSE",
        "LICENSE-APACHE-2.0.txt",
        "dit/*",
        "decoder/*",
        f"{folder}/*",
    ]
    if lm_backend == "vllm":
        patterns.append("drafter/*")
    _snapshot_download(
        repo_id=MODEL_REPO,
        revision=MODEL_REVISION,
        local_dir=str(model_dir),
        allow_patterns=patterns,
    )
    if lm_backend == "vllm":
        _prepare_drafter(model_dir, bits)


def _sampling(values):
    if not isinstance(values, dict):
        raise ValueError("sampling must be an object")
    nested = {}
    for name, value in values.items():
        if name == "max_tokens":
            raise ValueError("ACE Music does not support max_tokens.")
        key = SAMPLING_KEYS.get(name)
        if key is None:
            raise ValueError(f"Unknown sampling field: {name}")
        for stage in ("plan", "abc", "music"):
            nested.setdefault(stage, {})[key] = value
    return nested


def _studio_session(session_base, root, options, on_event, on_audio=None):
    """A Session that keeps committed audio, events and retake state in memory, never on disk."""

    class StudioSession(session_base):
        def __init__(self, session_root, session_options, event_handler, audio_handler=None):
            super().__init__(session_root, session_options)
            self._event_handler = event_handler
            self._audio_handler = audio_handler
            self._chunks = []
            self._written = 0

        def emit(self, event, **fields):
            with self.lock:
                self.events.append(dict(event=event, elapsed=perf_counter() - self.started, **fields))
                if self._event_handler is not None:
                    self._event_handler(event, fields)

        def save(self):
            return

        def append(self, start, values, *, retained=False):
            if not len(values):
                return
            with self.lock:
                if self._written != start:
                    raise RuntimeError("PCM append would overwrite the committed prefix")
                chunk = np.ascontiguousarray(values, dtype="<f4").copy()
                self._chunks.append(chunk)
                self._written += len(chunk)
            self.emit("audio", start=start, end=start + len(chunk), sample_rate=SAMPLE_RATE, retained=retained)
            if not retained and not self.first_pcm:
                self.first_pcm = True
                self.emit("first_pcm", samples=len(chunk))
            if not retained and self._audio_handler is not None:
                self._audio_handler(start, chunk)

        def audio(self):
            if not self._chunks:
                return np.empty((0, 2), dtype=np.float32)
            return np.concatenate(self._chunks).astype(np.float32, copy=False)

        def _retake_options(self, seed):
            options = _validate_options({**self.options, "seed": seed})
            for key in ("loop_depth", "lora"):
                if key in self.options:
                    options[key] = deepcopy(self.options[key])
            return options

        def fork_audio(self, branch_root, seed, seconds, event_handler, audio_handler):
            with self.lock:
                if not self.state or self.state["stage"] != "music":
                    raise ValueError("audio Retake requires a music-token generation cursor")
                if not 0 <= seconds <= self.timeline.committed / SAMPLE_RATE:
                    raise ValueError("cut is outside the committed audio")
                frame = int(seconds * 25) // 2 * 2
                samples = self.timeline.committed
                if self._written != samples:
                    raise ValueError("stored PCM length does not match the saved cursor")
                pcm = self.audio()
                branch = StudioSession(branch_root, self._retake_options(seed), event_handler, audio_handler)
                branch.timeline = self.timeline.fork(frame, pcm)
                branch.append(0, pcm[: branch.timeline.committed], retained=True)
                branch.state = deepcopy(self.state)
                raw = branch.state["music_tokens"][:frame]
                first, last = branch.state["music_id_range"]
                if frame:
                    position = 0
                    count = 0
                    for index, token in enumerate(branch.state["ids"], 1):
                        count += first <= token <= last
                        position = index
                        if count == frame:
                            break
                    if count != frame:
                        raise ValueError("cut is outside the retained music-token ID prefix")
                else:
                    position = 0
                branch.state["ids"] = branch.state["ids"][:position]
                branch.state["music_tokens"] = raw
                branch.state.pop("lm_complete", None)
                branch.emit("plan", text=branch.state.get("plan", ""))
                branch.emit("metadata", metadata=branch.state.get("metadata", {}))
                if branch.state.get("abc"):
                    branch.emit("abc", text=branch.state["abc"])
                    branch.emit("stage_end", stage="abc", reason="retained")
                branch.emit("fork", source=self.id, cut_frame=frame, seconds=frame / 25, seed=branch.options["seed"])
                return branch

        def fork_score(self, branch_root, seed, prefix, event_handler, audio_handler):
            with self.lock:
                if not self.state or not self.state.get("condition") or not self.options["abc"]:
                    raise ValueError("ABC Retake requires an existing score")
                state = deepcopy(self.state)
                latest = next((e.get("text", "") for e in reversed(self.events) if e.get("event") == "abc"), "")
                source = state.get("abc") or latest
                ends_at_boundary = prefix.rstrip().endswith(("|", "]", ":")) or re.search(
                    r"^K:[^\n]*\n\s*\Z", prefix, re.M
                )
                if not prefix or not source.startswith(prefix) or not ends_at_boundary:
                    raise ValueError("The selected bars are not a complete prefix of the original score")
                if state["stage"] != "abc":
                    state["prefix"] = state.pop("abc_prompt_ids")
                    state["ids"] = state.pop("abc_tokens")
                state.pop("abc", None)
                state.pop("lm_complete", None)
                state.update(stage="abc", music_tokens=[], abc_cut=prefix)
                branch = StudioSession(branch_root, self._retake_options(seed), event_handler, audio_handler)
                branch.state = state
                branch.emit("plan", text=state.get("plan", ""))
                branch.emit("metadata", metadata=state["metadata"])
                branch.emit("fork", source=self.id, seed=branch.options["seed"])
                return branch

    return StudioSession(root, options, on_event, on_audio)


def _progress(event, fields):
    if event == "lm_progress":
        log(f"step {int(fields.get('tokens') or 0)}/0")
    elif event == "generation_progress":
        total = fields.get("total")
        log(f"step {int(fields.get('current') or 0)}/{int(total) if total else 0}")


def _metadata(worker, options, state, mode, started):
    plan = state.get("metadata") or {}
    condition = state.get("condition") or {}
    result = {
        "engine": "ace-music-v1-flash",
        "model": "ace_music_v1_flash",
        "precision": f"CUDA {worker.bits}-bit",
        "seed": options["seed"],
        "sample_rate": SAMPLE_RATE,
        "mode": mode,
        "plan": {key: plan[key] for key in ("bpm", "keyscale", "timesignature", "language") if key in plan},
        "elapsed_seconds": round(perf_counter() - started, 2),
    }
    if options.get("loop_depth") is not None:
        result["loop_depth"] = options["loop_depth"]
    if condition.get("duration_seconds") is not None:
        result["plan"]["duration_seconds"] = condition["duration_seconds"]
    if mode == "generate":
        result["music_tokens"] = len(state.get("music_tokens") or ())
    return result


def _finish(worker, session, options, mode, started, transcription):
    state = session.state or {}
    metadata = _metadata(worker, options, state, mode, started)
    metadata.update(transcription)
    if session.status != "complete":
        message = next(
            (entry.get("message", "") for entry in reversed(session.events) if entry.get("event") == "error"),
            "",
        )
        raise RuntimeError(f"ACE Music generation {session.status}: {message}".strip())
    if mode == "plan":
        abc = state.get("abc") or ""
        if not abc.strip():
            raise ValueError("ACE Music did not return a composition score.")
        return {"wav": "", "score": abc, "metadata": metadata}
    audio = session.audio()
    if audio.ndim != 2 or audio.shape[1] != 2 or not len(audio) or not np.isfinite(audio).all():
        raise ValueError("ACE Music must return finite 48 kHz stereo audio.")
    buffer = io.BytesIO()
    soundfile.write(buffer, audio, SAMPLE_RATE, format="WAV", subtype="PCM_24")
    metadata["seconds"] = len(audio) / SAMPLE_RATE
    metadata["session_id"] = session.id
    if hasattr(worker, "remember"):
        worker.remember(session)
    return {
        "wav": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "score": state.get("abc") or "",
        "metadata": metadata,
    }


def answer(worker, job):
    """Run one Studio job through the pinned ACE pipeline and return one reply dict."""
    mode = job.get("mode", "generate")
    if mode not in ("generate", "plan", "transcribe", "cover", "retake"):
        raise ValueError("ACE Music supports generate, plan, transcribe and cover modes, plus retake.")
    request_id = job.get("request_id", "")
    streaming = bool(job.get("stream"))
    started = perf_counter()

    def on_audio(start, chunk):
        if streaming:
            _emit_audio(request_id, start, chunk)

    depth = job.get("loop_depth")
    if depth is not None and (type(depth) is not int or depth not in (1, 2, 3)):
        raise ValueError("loop_depth must be 1, 2 or 3.")
    transcription = {}
    score_override = None
    if mode in ("transcribe", "cover"):
        if not getattr(worker, "sheetsage2_dir", ""):
            raise ValueError("ACE Music needs SheetSage2 for reference audio; see docs/how-to/music.md.")
        reference = base64.b64decode(job.get("reference_audio") or "", validate=True)
        if not reference:
            raise ValueError("Upload reference audio before transcribing or covering a song.")
    if mode == "transcribe":
        score_override, transcription = worker.transcribe(job)
        metadata = _metadata(worker, {"seed": job["seed"]}, {}, mode, started)
        metadata.update(transcription)
        return {"wav": "", "score": score_override, "metadata": metadata}
    if mode == "retake":
        source = worker.session(str(job.get("retake_of") or ""))
        if source is None:
            raise ValueError("The source song is no longer warm in this worker. Generate it again before a retake.")
        seed = job.get("seed")
        if type(seed) is not int:
            raise ValueError("A retake needs an integer seed.")
        scratch = Path(os.environ.get("SPEECH_GEN_SCRATCH") or tempfile.gettempdir())
        with TemporaryDirectory(prefix="ace-music-", dir=scratch) as folder:
            prefix = str(job.get("retake_abc_prefix") or "")
            if prefix.strip():
                session = source.fork_score(Path(folder), seed, prefix, _progress, on_audio)
                retake = {"kind": "score", "prefix_characters": len(prefix)}
            else:
                seconds = job.get("retake_seconds")
                if type(seconds) not in (int, float) or not math.isfinite(seconds):
                    raise ValueError("retake_seconds must be a finite number.")
                session = source.fork_audio(Path(folder), seed, float(seconds), _progress, on_audio)
                retake = {"kind": "time", "seconds": float(seconds)}
            options = session.options
            session_depth = options.get("loop_depth")
            if session_depth not in (1, 2, 3):
                session_depth = depth if depth in (1, 2, 3) else 2
                options["loop_depth"] = session_depth
            worker.pipeline("generate", session_depth).run(session)
            reply = _finish(worker, session, options, mode, started, transcription)
            reply["metadata"]["retake"] = retake
            return reply
    if mode == "cover":
        score_override, transcription = worker.transcribe(job)
        if job.get("duration") is None:
            reference_seconds = (transcription.get("transcription") or {}).get("seconds")
            if isinstance(reference_seconds, (int, float)) and reference_seconds >= 0.08:
                job = {**job, "duration": float(min(600.0, math.ceil(reference_seconds)))}
    cot = job.get("cot", "full")
    if mode in ("generate", "plan"):
        if cot not in ("full", "off"):
            raise ValueError("ACE Music planning must be full or off.")
        if mode == "plan" and cot == "off":
            raise ValueError("Compose score needs full planning.")
    else:
        cot = "full"
    style = str(job.get("style") or "").strip()
    lyrics = "" if job.get("instrumental") else str(job.get("lyrics") or "").strip()
    if not style:
        raise ValueError("style must not be empty")
    if len(style) + len(lyrics) > MAX_TEXT_CHARACTERS:
        raise ValueError("style and lyrics must total at most 4096 characters")
    score = str(job.get("abc") or "").strip() or score_override or None
    sampling = _sampling(job.get("sampling") or {})
    try:
        cfg_scale = float(job.get("cfg_scale", 1.0))
    except (TypeError, ValueError) as error:
        raise ValueError("ACE Music guidance must be a number between 1 and 20.") from error
    if not 1 <= cfg_scale <= 20:
        raise ValueError("ACE Music guidance must be a number between 1 and 20.")
    options = {
        "caption": style,
        "lyrics": lyrics,
        "seed": job["seed"],
        "abc": mode == "plan" or cot == "full",
        "music": mode in ("generate", "cover"),
        "cfg_scale": cfg_scale,
        "steps": job.get("steps", 16),
        "sampling": sampling,
        "streaming": True,
    }
    if score:
        options["score"] = score
    for name in ("score_semitones", "score_octaves"):
        if job.get(name):
            options[name] = job[name]
    for name in ("duration", "max_duration", "bpm"):
        if job.get(name) is not None:
            options[name] = job[name]
    for name in ("keyscale", "timesignature", "language", "plan_caption"):
        value = str(job.get(name) or "").strip()
        if value:
            options[name] = value
    options = _validate_options(options)
    if depth is not None:
        options["loop_depth"] = depth
    scratch = Path(os.environ.get("SPEECH_GEN_SCRATCH") or tempfile.gettempdir())
    with TemporaryDirectory(prefix="ace-music-", dir=scratch) as folder:
        session = _studio_session(_session_base(), Path(folder), options, _progress, on_audio)
        pipeline = worker.pipeline(mode, depth) if depth is not None else worker.pipeline(mode)
        pipeline.run(session)
        return _finish(worker, session, options, mode, started, transcription)


class Worker:
    def __init__(self, args):
        self.args = args
        self.bits = args.bits or 8
        self.sheetsage2_dir = getattr(args, "sheetsage2_dir", "") or ""
        self._transcription_key = None
        self._transcription_result = None
        self._pipeline = None
        self._mode = None
        self._depth = None
        self._sessions = OrderedDict()

    def remember(self, session):
        self._sessions[session.id] = session
        self._sessions.move_to_end(session.id)
        while len(self._sessions) > RETAINED_SESSIONS:
            self._sessions.popitem(last=False)

    def session(self, token):
        return self._sessions.get(token)

    def transcribe(self, job):
        raw = base64.b64decode(job.get("reference_audio") or "", validate=True)
        if not raw:
            raise ValueError("Upload reference audio before transcribing or covering a song.")
        task = job.get("transcription_task", "melody-full")
        key = (hashlib.sha256(raw).digest(), task)
        if self._transcription_key == key and self._transcription_result is not None:
            score, metadata = self._transcription_result
            return score, {**metadata, "transcription_cache_hit": True}
        if not self.sheetsage2_dir:
            raise ValueError("ACE Music needs SheetSage2 for reference audio; see docs/how-to/music.md.")
        scratch = Path(os.environ.get("SPEECH_GEN_SCRATCH") or tempfile.gettempdir())
        score, metadata = _run_sheetsage2(self.sheetsage2_dir, raw, task, scratch)
        self._transcription_key = key
        self._transcription_result = (score, metadata)
        return score, {**metadata, "transcription_cache_hit": False}

    def pipeline(self, mode="generate", depth=2):
        if self._pipeline is None or self._mode != mode or self._depth != depth:
            if self._pipeline is not None:
                self._pipeline.close()
            if getattr(self.args, "models", None) is not None:
                self.args.models = Path(self.args.models).expanduser()
            os.environ["ACEMUSIC_LOOP_DEPTH"] = str(depth)
            cache = _drafter_cache(self.args)
            if cache is not None:
                self.args.drafter = cache
            commands = _worker_commands(self.args)
            # A score-only plan reads no audio model; loading DiT and decoder would waste time.
            if mode == "plan":
                commands = {name: command for name, command in commands.items() if name == "lm"}
            scratch = Path(os.environ.get("SPEECH_GEN_SCRATCH") or tempfile.gettempdir())
            logs = scratch / "ace-music-logs"
            self._pipeline = _pipeline(commands, logs)
            self._mode = mode
            self._depth = depth
        return self._pipeline

    def release(self):
        self._transcription_key = None
        self._transcription_result = None
        self._sessions.clear()
        if self._pipeline is not None:
            self._pipeline.close()
            self._pipeline = None
            self._mode = None
            self._depth = None


# The engine passes a worker's failure on as text, so the text is the only sign of its kind.
MEMORY_FAILURE = re.compile(r"out ?of ?memory|insufficient memory|free memory on device", re.IGNORECASE)


def failure_message(error):
    """What a person can do about a failed song. The engine's own words stay out of the reply."""
    while error is not None:
        if MEMORY_FAILURE.search(str(error)):
            return "There was not enough free memory for this song. Release the other models or make a shorter song."
        error = error.__cause__
    return "ACE Music generation failed; check the engine installation and try again."


def main():
    parser = argparse.ArgumentParser()
    _model_arguments(parser)
    parser.add_argument("--download", action="store_true", help="Fetch the pinned ACE Music weights.")
    parser.add_argument("--sheetsage2-dir", default="", help="Folder holding SheetSage2, MERT-v2-FullSong and .venv.")
    args = parser.parse_args()
    with contextlib.redirect_stdout(sys.stderr):
        if args.download:
            download_weights(args)
            return
        worker = Worker(args)
    log("ready")
    try:
        for line in sys.stdin:
            job = {}
            try:
                job = json.loads(line)
                with contextlib.redirect_stdout(sys.stderr):
                    reply = answer(worker, job)
            except (ValueError, ImportError, FileNotFoundError) as error:
                log(type(error).__name__)
                reply = {"error": str(error), "kind": "input"}
            except Exception as error:
                log(type(error).__name__)
                reply = {"error": failure_message(error)}
            reply["request_id"] = job.get("request_id", "")
            print(json.dumps(reply), flush=True)
    finally:
        worker.release()


if __name__ == "__main__":
    main()
