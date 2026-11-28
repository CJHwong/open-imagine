"""The AuK Flash child on CUDA, driven in-process with AuK, the hub and opencc stubbed.

The stubs record what the child asks of the engine, so each test checks the
contract: the weights it fetches, the call it makes, and the JSON it answers.
"""

import base64
import importlib.util
import io
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import Mock

import numpy as np
import pytest

from tests.support import SOURCE_ROOT
from tests.support.heavy import heavy_modules
from tests.support.voice_audio import read, wav

CHILD_SCRIPT = SOURCE_ROOT / "l3_interface_adapters/gateways/voice/auk_flash_cuda/auk_flash_cuda_child.py"
RATE = 24000


def load_child():
    spec = importlib.util.spec_from_file_location("auk_flash_cuda_child_under_test", CHILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAuk:
    """The engine. generate() calls the DiT as the sampler would, and records its arguments."""

    built: ClassVar[list] = []

    def __init__(self, config_path, ckpt_path, *, device=None, dtype="bf16", qwen_path=None):
        FakeAuk.built.append((config_path, ckpt_path, device, dtype, qwen_path))
        self.calls = []
        self.fail = None
        self.transformer = SimpleNamespace(forward=lambda *args, **kwargs: None, clear_cache=lambda: None)
        self.model = SimpleNamespace(transformer=self.transformer)

    def generate(self, messages, *, audio=None, gen_seconds=None, seed=None):
        if self.fail:
            raise self.fail
        heard = Path(audio).read_bytes() if audio else None
        self.calls.append((messages, audio, heard, gen_seconds, seed))
        for _ in range(4):
            self.transformer.forward()
        return np.full(int((gen_seconds or 1.0) * RATE), 0.1, dtype=np.float32), RATE


class FakeConverter:
    built = 0

    def __init__(self, config):
        assert config == "tw2s"
        FakeConverter.built += 1

    def convert(self, text):
        return text.replace("颱風", "台风")


@pytest.fixture
def engines(tmp_path):
    FakeAuk.built = []
    FakeConverter.built = 0
    downloads = []

    def download(repo, revision=None):
        downloads.append((repo, revision))
        return str(tmp_path / repo.replace("/", "--"))

    stubs = {
        "huggingface_hub": {"snapshot_download": download},
        "auk.infer.infer_auk": {"AukInfer": FakeAuk},
        "opencc": {"OpenCC": FakeConverter},
    }
    with heavy_modules(stubs):
        yield SimpleNamespace(downloads=downloads, weights=tmp_path)


def drive(monkeypatch, child, lines):
    """Feed the child's loop the given lines, and return its answers and its stderr."""
    stdout, stderr = io.StringIO(), io.StringIO()
    monkeypatch.setattr(
        sys, "stdin", SimpleNamespace(buffer=io.BytesIO("".join(f"{line}\n" for line in lines).encode()))
    )
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    child.serve()
    return [json.loads(line) for line in stdout.getvalue().splitlines()], stderr.getvalue()


def job(**overrides):
    return json.dumps(
        {"instruction": "Say hi.", "audio": None, "seconds": 2.0, "seed": 7, "convert": False, **overrides}
    )


def test_the_child_fetches_the_release_and_its_encoder_at_the_pinned_revisions(engines):
    child = load_child()
    engine = child.load_engine()
    assert engines.downloads == [
        (child.FLASH_REPO, child.FLASH_REVISION),
        (child.ENCODER_REPO, child.ENCODER_REVISION),
    ]
    assert FakeAuk.built == [
        (
            str(engines.weights / "tencent--AuK-Flash" / "config.yaml"),
            str(engines.weights / "tencent--AuK-Flash" / "auk_flash.safetensors"),
            "cuda",
            "bf16",
            str(engines.weights / "Qwen--Qwen2.5-Omni-3B"),
        )
    ]
    assert engine.steps.total == 4


def test_a_call_answers_a_wav_and_the_steps_the_dit_ran(engines, monkeypatch):
    answers, said = drive(monkeypatch, load_child(), [job(seconds=0.5)])
    (answer,) = answers
    samples, rate = read(base64.b64decode(answer["wav"]))
    assert (rate, len(samples), answer["seconds"], answer["sample_rate"], answer["steps"]) == (
        RATE,
        RATE // 2,
        0.5,
        RATE,
        4,
    )
    assert said.index("ready") < said.index("step 0/4") < said.index("step 1/4") < said.index("step 4/4")


def test_the_step_count_starts_again_for_every_call(engines, monkeypatch):
    answers, said = drive(monkeypatch, load_child(), [job(), job()])
    assert [answer["steps"] for answer in answers] == [4, 4]
    assert said.count("step 0/4") == 2


def test_a_clip_reaches_the_engine_as_a_file_in_the_scratch_folder_gone_after_the_call(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine()
    clip = wav(0.2)
    child.answer(engine, json.loads(job(audio=base64.b64encode(clip).decode())))
    messages, path, heard, _, _ = engine.calls[0]
    assert heard == clip and Path(path).parent == tmp_path and not Path(path).exists()
    assert messages[0]["content"][-1] == {"type": "audio", "audio": path}


def test_a_clip_is_gone_even_when_the_engine_fails(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("SPEECH_GEN_SCRATCH", str(tmp_path))
    child = load_child()
    engine = child.load_engine()
    engine.generate = lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("too long"))
    with pytest.raises(ValueError):
        child.answer(engine, json.loads(job(audio=base64.b64encode(wav(0.2)).decode())))
    assert list(tmp_path.iterdir()) == []


def test_the_call_carries_the_length_the_seed_and_no_reference(engines):
    child = load_child()
    engine = child.load_engine()
    child.answer(engine, json.loads(job(seconds=None)))
    messages, audio, heard, gen_seconds, seed = engine.calls[0]
    assert (audio, heard, gen_seconds, seed) == (None, None, None, 7)
    assert messages == [{"role": "user", "content": [{"type": "text", "text": "Say hi."}]}]


def test_convert_turns_traditional_into_simplified_first(engines):
    child = load_child()
    engine = child.load_engine()
    child.answer(engine, json.loads(job(instruction="颱風假", convert=True)))
    assert engine.calls[0][0][0]["content"][0]["text"] == "台风假"


def test_the_converter_is_built_once_for_every_call(engines):
    # opencc reads its dictionaries on each build, 14.5 s of a 40 s clone in the real run.
    child = load_child()
    engine = child.load_engine()
    for _ in range(3):
        child.answer(engine, json.loads(job(instruction="颱風假", convert=True)))
    assert FakeConverter.built == 1
    assert [call[0][0]["content"][0]["text"] for call in engine.calls] == ["台风假"] * 3


def test_an_engine_error_is_answered_and_the_loop_goes_on(engines, monkeypatch):
    child = load_child()
    engine = child.load_engine()
    engine.fail = ValueError("bad reference")
    monkeypatch.setattr(child, "load_engine", lambda: engine)
    answers, _ = drive(monkeypatch, child, [job(request_id="r1"), "", "not json"])
    assert answers == [
        {"error": "ValueError: bad reference", "request_id": "r1"},
        # A line the child cannot parse carries no id, so the parent ignores it rather
        # than taking it as its answer.
        {"error": "JSONDecodeError: Expecting value: line 1 column 1 (char 0)", "request_id": ""},
    ]


def test_the_step_wrapper_leaves_the_module_clear_cache_alone(engines):
    engine = load_child().load_engine()
    engine.model.transformer.clear_cache()  # the Module's own method still answers
    assert engine.steps.done == 0


def test_main_serves(engines, monkeypatch):
    child = load_child()
    serve = Mock()
    monkeypatch.setattr(child, "serve", serve)
    child.main()
    serve.assert_called_once_with()


def test_the_script_serves_as_main_until_stdin_closes(engines, monkeypatch):
    stdout = io.StringIO()
    monkeypatch.setattr(sys, "argv", [str(CHILD_SCRIPT)])
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"")))
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    runpy.run_path(str(CHILD_SCRIPT), run_name="__main__")
    assert stdout.getvalue() == "" and FakeAuk.built[0][1].endswith("auk_flash.safetensors")


def test_what_the_engine_prints_goes_to_stderr_not_into_the_replies(engines, monkeypatch):
    child = load_child()
    real_load = child.load_engine

    def noisy_load():
        print("Loading weights 100%")  # an engine library may print on stdout
        return real_load()

    monkeypatch.setattr(child, "load_engine", noisy_load)
    answers, said = drive(monkeypatch, child, [job()])  # every stdout line must parse as a reply
    assert len(answers) == 1 and "Loading weights 100%" in said
