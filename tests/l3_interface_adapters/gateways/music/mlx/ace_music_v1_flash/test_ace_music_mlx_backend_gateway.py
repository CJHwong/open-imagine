import base64
import io
from dataclasses import asdict
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.music_job import MusicJob
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash import (
    ace_music_mlx_backend_gateway as gateway_module,
)
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.ace_music_mlx_backend_gateway import (
    AceMusicMlxBackendGateway,
)
from tests.support.refusals import unwritable


def wav(rate=48000, channels=2, frames=48, nan=False):
    samples = np.full((frames, channels), np.nan if nan else 0.0, dtype=np.float32)
    buffer = io.BytesIO()
    soundfile.write(buffer, samples, rate, format="WAV", subtype="FLOAT" if nan else "PCM_24")
    return buffer.getvalue()


def weights(tmp_path, bits=4):
    for name in ("config.json", f"lm-mlx-{bits}bit/config.json", "dit/config.json", "decoder/config.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")


def test_load_requires_the_native_weight_folders_and_release_is_idempotent(tmp_path):
    child = Mock()
    gateway = AceMusicMlxBackendGateway(child, model_dir=tmp_path, bits=4)
    with pytest.raises(InvalidJob, match="model_dir") as refused:
        gateway.load()
    assert (refused.value.code, refused.value.values) == ("music.weights", {"key": "model_dir"})
    assert unwritable(refused.value) == []

    weights(tmp_path)
    gateway.load()
    child.wait_ready.assert_called_once()
    gateway.release()
    gateway.release()
    assert child.stop.call_count == 2


def test_load_accepts_a_bf16_language_model_when_the_quantized_folder_is_absent(tmp_path):
    weights(tmp_path)
    (tmp_path / "lm-mlx-4bit").rename(tmp_path / "lm")
    (tmp_path / "config.json").write_text("{}")
    child = Mock()
    gateway = AceMusicMlxBackendGateway(child, model_dir=tmp_path, bits=4)

    gateway.load()

    child.wait_ready.assert_called_once()
    assert gateway.capabilities().badge == "MLX 4-bit"


def test_prepare_downloads_only_when_the_weights_are_missing(tmp_path, monkeypatch):
    child = Mock()
    runs = []

    def fetch(command, what):
        runs.append((command, what))
        weights(tmp_path)

    monkeypatch.setattr(gateway_module, "run_step", fetch)
    gateway = AceMusicMlxBackendGateway(child, model_dir=tmp_path, fetch=["uv", "child", "--download"])

    gateway.prepare()
    assert runs == [(["uv", "child", "--download"], "download the ACE Music weights")]

    weights(tmp_path)
    gateway.prepare()
    assert len(runs) == 1
    assert child.wait_ready.call_count == 2


def test_maps_generation_to_the_child_and_preserves_stereo():
    child = Mock()
    raw = wav()
    child.request.return_value = {"wav": base64.b64encode(raw).decode(), "score": "X:1", "metadata": {"timing": 1}}
    gateway = AceMusicMlxBackendGateway(child, model_dir="", bits=4)
    job = MusicJob("piano", "[Verse]\nhello", 42, "full", "X:1")
    step, stop = Mock(), Mock(return_value=False)

    result = gateway.run(job, step, stop)

    child.request.assert_called_once_with({**asdict(job), "reference_audio": ""}, step, stop)
    assert result.wav == raw and result.seconds == pytest.approx(0.001) and result.score == "X:1" and result.seed == 42
    assert result.metadata == {"timing": 1}
    with pytest.raises(Cancelled):
        gateway.run(job, step, lambda: True)


@pytest.mark.parametrize("mode", ["plan", "transcribe"])
def test_score_only_modes_return_the_score_without_decoding_audio(mode):
    child = Mock()
    child.request.return_value = {"score": "X:1\nK:C\nC4|", "metadata": {"mode": mode}}
    job = MusicJob("piano", "hello", 1, "full", mode=mode, reference_audio=b"audio")
    result = AceMusicMlxBackendGateway(child, model_dir="", bits=4).run(job, Mock(), lambda: False)

    assert result.wav == b"" and result.seconds == 0 and result.sample_rate == 48000
    assert result.score.endswith("C4|") and result.metadata == {"mode": mode}

    child.request.return_value = {"score": "   "}
    with pytest.raises(InvalidJob, match="composition score") as refused:
        AceMusicMlxBackendGateway(child, model_dir="", bits=4).run(job, Mock(), lambda: False)
    assert (refused.value.code, refused.value.values) == ("music.no_score", {})
    assert unwritable(refused.value) == []


@pytest.mark.parametrize(
    "raw",
    [wav(rate=24000), wav(channels=1), wav(frames=0), wav(nan=True)],
    ids=["rate", "channels", "empty", "nan"],
)
def test_rejects_wrong_rate_channels_or_invalid_audio(raw):
    child = Mock()
    child.request.return_value = {"wav": base64.b64encode(raw).decode()}
    with pytest.raises(InvalidJob, match="48 kHz stereo") as refused:
        AceMusicMlxBackendGateway(child, model_dir="", bits=4).run(MusicJob("a", "b", 1), Mock(), lambda: False)
    assert (refused.value.code, refused.value.values) == ("music.bad_audio", {})
    assert unwritable(refused.value) == []
