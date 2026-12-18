"""Streaming event mapping for both ACE gateways."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l1_entities.music_job import MusicJob
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.ace_music_cuda_backend_gateway import (
    AceMusicCudaBackendGateway,
)
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.ace_music_mlx_backend_gateway import (
    AceMusicMlxBackendGateway,
)


def wav():
    buffer = io.BytesIO()
    soundfile.write(buffer, np.ones((48, 2), dtype=np.float32) * 0.25, 48000, format="WAV", subtype="PCM_24")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "gateway_type",
    [AceMusicMlxBackendGateway, AceMusicCudaBackendGateway],
    ids=["mlx", "cuda"],
)
def test_streaming_forwards_audio_events_and_ignores_other_events(gateway_type):
    from unittest.mock import Mock

    child = Mock()
    raw = wav()
    received = []

    def request(payload, step, stop, on_event=None):
        assert payload["stream"] is True and on_event is not None
        on_event({"type": "status", "elapsed": 1})
        on_event({"type": "audio", "start": 5, "end": 10, "pcm": base64.b64encode(b"1234").decode()})
        return {"wav": base64.b64encode(raw).decode(), "score": "X:1", "metadata": {}}

    child.request.side_effect = request
    gateway = gateway_type(child, model_dir="", bits=4)
    job = MusicJob("piano", "hello", 7)
    result = gateway.run_streaming(
        job, Mock(), lambda: False, lambda pcm, start, end: received.append((pcm, start, end))
    )
    assert received == [(b"1234", 5, 10)] and result.wav == raw
    payload = child.request.call_args.args[0]
    assert payload["stream"] is True and payload["retake_of"] == ""
    assert child.request.call_args.kwargs["on_event"] is not None
