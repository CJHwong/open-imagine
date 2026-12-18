import io
import wave
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.music_job import MusicJob
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities
from studio.l3_interface_adapters.gateways.stub.music_backend_gateway import StubMusicBackendGateway


def test_stub_is_explicit_stereo_and_cancelable(monkeypatch):
    monkeypatch.setattr("studio.l3_interface_adapters.gateways.stub.music_backend_gateway.time.sleep", lambda _: None)
    gateway = StubMusicBackendGateway(yue2_capabilities())
    gateway.load()
    assert gateway.capabilities().channels == 2
    result = gateway.run(MusicJob("pop", "a", 7, abc="X:1"), Mock(), lambda: False)
    with wave.open(io.BytesIO(result.wav)) as audio:
        assert audio.getnchannels() == 2 and audio.getframerate() == 48000
    assert result.stub and result.score == "X:1"
    gateway.release()
    with pytest.raises(Cancelled):
        gateway.run(MusicJob("pop", "a", 7), Mock(), lambda: True)


def test_a_run_outlasts_two_busy_polls(monkeypatch):
    # The page polls every 350 ms during a run (lib/operations.js). A shorter run ends
    # between two polls, and the status bar never shows it.
    sleeps = []
    monkeypatch.setattr("studio.l3_interface_adapters.gateways.stub.music_backend_gateway.time.sleep", sleeps.append)
    StubMusicBackendGateway(yue2_capabilities()).run(MusicJob("pop", "a", 7), Mock(), lambda: False)
    assert len(sleeps) == 5 and sum(sleeps) >= 0.7


@pytest.mark.parametrize("mode", ["plan", "transcribe"])
def test_stub_score_workflows_return_composition_without_audio(mode, monkeypatch):
    monkeypatch.setattr("studio.l3_interface_adapters.gateways.stub.music_backend_gateway.time.sleep", lambda _: None)
    result = StubMusicBackendGateway(yue2_capabilities()).run(
        MusicJob("piano", "", 7, mode=mode), Mock(), lambda: False
    )
    assert result.wav == b"" and result.seconds == 0 and "V:Ins" in result.score
    assert result.metadata["mode"] == mode and result.stub


def test_stub_streaming_and_retake_emit_chunks_and_metadata(monkeypatch):
    monkeypatch.setattr("studio.l3_interface_adapters.gateways.stub.music_backend_gateway.time.sleep", lambda _: None)
    from studio.l1_entities.music_job import MusicJob

    gateway = StubMusicBackendGateway(yue2_capabilities())
    chunks = []
    job = MusicJob("pop", "a", 8, mode="retake", retake_of="stub-session-7", retake_seconds=0.1)
    result = gateway.run_streaming(
        job, Mock(), lambda: False, lambda pcm, start, end: chunks.append((len(pcm), start, end))
    )
    assert chunks == [(9600, 0, 2400), (9600, 2400, 4800)]
    assert result.metadata["mode"] == "retake" and result.metadata["session_id"] == "stub-session-8"
    assert result.metadata["retake"] == {"kind": "time"}
    score_job = MusicJob("pop", "a", 8, mode="retake", retake_of="stub-session-7", retake_abc_prefix="X:1\nK:C\nC|")
    assert gateway.run(score_job, Mock(), lambda: False).metadata["retake"] == {"kind": "score"}
    depth_job = MusicJob("pop", "a", 8, loop_depth=1)
    assert gateway.run(depth_job, Mock(), lambda: False).metadata["loop_depth"] == 1
