"""In-memory live audio chunks for one running Music operation."""

import base64
import threading
import time

HEARTBEAT_SECONDS = 10.0


class MusicStreamBuffer:
    """Chunks live in memory only and are cleared when the operation is deleted."""

    def __init__(self):
        self._condition = threading.Condition()
        self._chunks: list[dict[str, object]] = []
        self._finished = False
        self._status = ""
        self._error = ""

    def audio(self, pcm: bytes, start: int, end: int) -> None:
        chunk: dict[str, object] = {
            "type": "audio",
            "start": start,
            "end": end,
            "sample_rate": 48000,
            "format": "s16le",
            "pcm": base64.b64encode(pcm).decode("ascii"),
        }
        with self._condition:
            self._chunks.append(chunk)
            self._condition.notify_all()

    def finish(self, status: str, error: str = "") -> None:
        with self._condition:
            self._finished = True
            self._status = status
            self._error = error
            self._condition.notify_all()

    def lines(self, after: int = 0):
        index = max(0, after)
        while True:
            with self._condition:
                while index >= len(self._chunks) and not self._finished:
                    self._condition.wait(HEARTBEAT_SECONDS)
                    if index >= len(self._chunks) and not self._finished:
                        break
                if index < len(self._chunks):
                    chunk = self._chunks[index]
                    index += 1
                elif self._finished:
                    yield {"type": "end", "status": self._status, "error": self._error}
                    return
                else:
                    chunk = {"type": "heartbeat", "at": round(time.time(), 2)}
            yield chunk
