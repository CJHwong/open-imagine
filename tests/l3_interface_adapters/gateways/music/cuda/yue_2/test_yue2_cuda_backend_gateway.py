import base64
import io
import json
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.music_job import MusicJob
from studio.l3_interface_adapters.gateways.music.cuda.yue_2 import yue2_cuda_backend_gateway as prepared_module
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.yue2_cuda_backend_gateway import Yue2CudaBackendGateway
from tests.support.refusals import unwritable


def wav(rate=48000, channels=2, frames=48):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros((frames, channels)), rate, format="WAV", subtype="FLOAT")
    return base64.b64encode(buffer.getvalue()).decode()


def job(mode="generate"):
    return MusicJob(style="piano", lyrics="[Verse]\nhello", seed=7, mode=mode)


def test_a_generate_run_returns_the_audio_the_child_sent():
    child = Mock()
    child.request.return_value = {"wav": wav(), "score": "X:1", "metadata": {"mode": "generate"}}
    gateway = Yue2CudaBackendGateway(child)

    result = gateway.run(job(), Mock(), lambda: False)

    assert result.sample_rate == 48000 and result.wav
    assert result.score == "X:1" and result.metadata == {"mode": "generate"}


@pytest.mark.parametrize(
    ("truncated", "stopped"),
    [({"semantic": True}, ["singing"]), ({"abc": True, "semantic": True}, ["score", "singing"])],
)
def test_a_song_that_reached_the_limit_is_kept_and_says_so(truncated, stopped):
    child = Mock()
    child.request.return_value = {"wav": wav(), "truncated": truncated, "metadata": {"mode": "generate"}}

    result = Yue2CudaBackendGateway(child).run(job(), Mock(), lambda: False)

    assert result.wav and result.metadata == {"mode": "generate", "cut_short": stopped}


def test_a_plan_returns_the_score_and_no_audio():
    child = Mock()
    child.request.return_value = {"score": "X:1", "metadata": {"mode": "plan"}}
    gateway = Yue2CudaBackendGateway(child)

    result = gateway.run(job("plan"), Mock(), lambda: False)

    assert result.wav == b"" and result.score == "X:1"


def test_a_plan_without_a_score_is_refused():
    child = Mock()
    child.request.return_value = {"score": "  "}
    gateway = Yue2CudaBackendGateway(child)

    with pytest.raises(InvalidJob, match="composition score") as refused:
        gateway.run(job("plan"), Mock(), lambda: False)
    assert (refused.value.code, refused.value.values) == ("music.no_score", {})
    assert unwritable(refused.value) == []


def test_audio_that_is_not_48k_stereo_is_refused():
    child = Mock()
    child.request.return_value = {"wav": wav(rate=44100)}
    gateway = Yue2CudaBackendGateway(child)

    with pytest.raises(InvalidJob, match="finite 48 kHz stereo") as refused:
        gateway.run(job(), Mock(), lambda: False)
    assert (refused.value.code, refused.value.values) == ("music.bad_audio", {})
    assert unwritable(refused.value) == []


def test_a_cancelled_job_never_reaches_the_child():
    child = Mock()
    gateway = Yue2CudaBackendGateway(child)

    with pytest.raises(Cancelled):
        gateway.run(job(), Mock(), lambda: True)
    child.request.assert_not_called()


def test_the_payload_the_child_receives_survives_json():
    child = Mock()
    child.request.return_value = {"wav": wav(), "score": ""}
    gateway = Yue2CudaBackendGateway(child)

    gateway.run(
        MusicJob(style="piano", lyrics="[Verse]\nhello", seed=7, reference_audio=b"\x00\x01"), Mock(), lambda: False
    )

    payload = child.request.call_args.args[0]
    assert json.dumps(payload)
    assert payload["reference_audio"] == base64.b64encode(b"\x00\x01").decode("ascii")


@pytest.mark.parametrize("mode", ["generate", "plan"])
@pytest.mark.parametrize("lyrics", ["a" * 2501, "字" * 801, "a" * 1250 + "字" * 401], ids=["latin", "chinese", "mixed"])
def test_lyrics_over_the_limit_are_refused_before_the_child_runs(lyrics, mode):
    child = Mock()
    gateway = Yue2CudaBackendGateway(child)

    with pytest.raises(InvalidJob, match="2500 characters of lyrics, or 800 in Chinese") as refused:
        gateway.run(MusicJob(style="piano", lyrics=lyrics, seed=7, mode=mode), Mock(), lambda: False)
    assert refused.value.code == "music.cuda_lyrics"
    assert refused.value.values == {"high": "2500", "dense": "800", "count": str(len(lyrics))}
    assert unwritable(refused.value) == []

    child.request.assert_not_called()


@pytest.mark.parametrize("lyrics", ["a" * 2500, "字" * 800, "a" * 1250 + "字" * 400], ids=["latin", "chinese", "mixed"])
def test_lyrics_at_the_limit_reach_the_child(lyrics):
    child = Mock()
    child.request.return_value = {"wav": wav(), "score": ""}
    gateway = Yue2CudaBackendGateway(child)

    gateway.run(MusicJob(style="piano", lyrics=lyrics, seed=7), Mock(), lambda: False)

    child.request.assert_called_once()


def test_load_waits_for_the_child_and_release_stops_it():
    child = Mock()
    gateway = Yue2CudaBackendGateway(child)

    gateway.load()
    gateway.release()

    child.wait_ready.assert_called_once()
    child.stop.assert_called_once()
    assert gateway.capabilities().backend_id == "yue_2"


def test_a_prepare_fetches_what_a_run_reads_offline_then_waits_for_the_child(monkeypatch):
    steps = []
    child = Mock()
    child.wait_ready.side_effect = lambda: steps.append("ready")
    monkeypatch.setattr(prepared_module, "run_step", lambda command, what: steps.append((command, what)))

    Yue2CudaBackendGateway(child, fetch_transcription=("uv", "child.py", "--fetch-transcription")).prepare()

    assert steps == [(["uv", "child.py", "--fetch-transcription"], "download the YuE2 transcription models"), "ready"]


def test_a_prepare_with_nothing_to_fetch_only_waits_for_the_child(monkeypatch):
    monkeypatch.setattr(prepared_module, "run_step", lambda command, what: pytest.fail("nothing to fetch"))
    child = Mock()

    Yue2CudaBackendGateway(child).prepare()

    child.wait_ready.assert_called_once_with()
