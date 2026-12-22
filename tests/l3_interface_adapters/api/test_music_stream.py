"""In-memory Music stream buffer tests."""

import base64

from studio.l3_interface_adapters.api import music_stream
from studio.l3_interface_adapters.api.music_stream import MusicStreamBuffer


def test_buffer_yields_chunks_heartbeat_and_end(monkeypatch):
    monkeypatch.setattr(music_stream, "HEARTBEAT_SECONDS", 0.01)
    buffer = MusicStreamBuffer()
    lines = buffer.lines(after=-5)
    heartbeat = next(lines)
    assert heartbeat["type"] == "heartbeat"
    buffer.audio(b"pcm", 0, 2)
    buffer.finish("succeeded")
    remaining = list(lines)
    assert remaining[0]["type"] == "audio" and remaining[0]["start"] == 0 and remaining[0]["end"] == 2
    assert base64.b64decode(remaining[0]["pcm"]) == b"pcm"
    assert remaining[1] == {"type": "end", "status": "succeeded", "error": ""}


def test_buffer_after_skips_earlier_chunks(monkeypatch):
    monkeypatch.setattr(music_stream, "HEARTBEAT_SECONDS", 0.01)
    buffer = MusicStreamBuffer()
    buffer.audio(b"one", 0, 1)
    buffer.audio(b"two", 1, 2)
    buffer.finish("cancelled", "stopped")
    lines = list(buffer.lines(after=1))
    assert [line["type"] for line in lines] == ["audio", "end"]
    assert base64.b64decode(lines[0]["pcm"]) == b"two" and lines[1]["status"] == "cancelled"


def test_buffer_wakes_when_a_chunk_arrives(monkeypatch):
    import threading
    import time

    # Longer than the join below, so only the chunk can wake the reader in time.
    # A short heartbeat can win the race on a busy machine.
    monkeypatch.setattr(music_stream, "HEARTBEAT_SECONDS", 5)
    buffer = MusicStreamBuffer()
    lines = buffer.lines()
    got = []
    worker = threading.Thread(target=lambda: got.append(next(lines)))
    worker.start()
    time.sleep(0.01)
    buffer.audio(b"x", 0, 1)
    worker.join(timeout=2)
    assert got and got[0]["type"] == "audio"
    buffer.finish("succeeded")
    assert list(lines)[-1]["type"] == "end"
