"""YuE2 on CUDA: one child, its own environment, released on a workspace switch."""

import base64
import io
from dataclasses import asdict

import numpy as np
import soundfile

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.music_job import MusicResult
from studio.l2_use_cases.boundaries.music_backend_gateway import MusicBackendGateway
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.capabilities import (
    MAX_DENSE_CHARACTERS,
    MAX_LYRICS_CHARACTERS,
    lyric_load,
    yue2_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.preparation import run_step


class Yue2CudaBackendGateway(MusicBackendGateway):
    def __init__(self, child, *, backend_id="yue_2", name="YuE2", badge="bf16", fetch_transcription=()):
        self._child = child
        self._fetch_transcription = list(fetch_transcription)
        self._backend_id = backend_id
        self._name = name
        self._badge = badge

    def capabilities(self):
        return yue2_cuda_capabilities(self._backend_id, self._name, self._badge)

    def prepare(self):
        """Fetch the transcriber, which a first transcription would otherwise download, then load."""
        if self._fetch_transcription:
            run_step(self._fetch_transcription, "download the YuE2 transcription models")
        self.load()

    def load(self):
        self._child.wait_ready()

    def release(self):
        self._child.stop()

    def run(self, job, on_step, should_stop):
        if should_stop():
            raise Cancelled("Music generation was cancelled.")
        if lyric_load(job.lyrics) > MAX_LYRICS_CHARACTERS:
            raise InvalidJob(
                f"YuE2 on CUDA sings up to {MAX_LYRICS_CHARACTERS} characters of lyrics, or "
                f"{MAX_DENSE_CHARACTERS} in Chinese, Japanese or Korean, and this request has "
                f"{len(job.lyrics)}. Shorten the lyrics or split the song.",
                "music.cuda_lyrics",
                high=str(MAX_LYRICS_CHARACTERS),
                dense=str(MAX_DENSE_CHARACTERS),
                count=str(len(job.lyrics)),
            )
        payload = asdict(job)
        payload["reference_audio"] = base64.b64encode(payload.get("reference_audio", b"")).decode("ascii")
        reply = self._child.request(payload, on_step, should_stop)
        if any(reply.get("truncated", {}).values()):
            raise InvalidJob(
                "YuE2 reached a generation limit. Shorten the lyrics or try another seed.", "music.generation_limit"
            )
        if getattr(job, "mode", "generate") in {"plan", "transcribe"}:
            if not reply.get("score", "").strip():
                raise InvalidJob("YuE2 did not return a composition score.", "music.no_score")
            return MusicResult(b"", 0, 48000, job.seed, reply["score"], reply.get("metadata", {}))
        raw = base64.b64decode(reply["wav"], validate=True)
        samples, rate = soundfile.read(io.BytesIO(raw), dtype="float32", always_2d=True)
        if rate != 48000 or samples.shape[1] != 2 or not len(samples) or not np.isfinite(samples).all():
            raise InvalidJob("YuE2 must return finite 48 kHz stereo audio.", "music.bad_audio")
        return MusicResult(raw, len(samples) / rate, rate, job.seed, reply.get("score", ""), reply.get("metadata", {}))
