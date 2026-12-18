"""ACE Music v1 Flash owns a pinned child process on CUDA."""

import base64
import io
from dataclasses import asdict
from pathlib import Path

import numpy as np
import soundfile

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.music_job import MusicResult
from studio.l2_use_cases.boundaries.music_backend_gateway import MusicBackendGateway
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.capabilities import (
    ace_music_capabilities,
    badge_for,
)
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.storage_assets import (
    language_model_folder,
)
from studio.l3_interface_adapters.gateways.preparation import run_step


class AceMusicCudaBackendGateway(MusicBackendGateway):
    def __init__(self, child, *, model_dir, bits=8, lm_backend="vllm", sheetsage2=False, fetch=()):
        self._child = child
        self._model_dir = Path(model_dir).expanduser()
        self._bits = int(bits)
        self._lm_backend = lm_backend
        self._sheetsage2 = bool(sheetsage2)
        self._fetch = [*fetch]

    def capabilities(self):
        return ace_music_capabilities(badge_for(self._bits, self._lm_backend), "cuda", self._sheetsage2)

    def _weights_missing(self) -> bool:
        files = (
            self._model_dir / "config.json",
            self._model_dir / language_model_folder(self._bits, self._lm_backend) / "config.json",
            self._model_dir / "dit" / "config.json",
            self._model_dir / "decoder" / "config.json",
        )
        return not all(path.is_file() for path in files)

    def prepare(self):
        if self._weights_missing():
            run_step(self._fetch, "download the ACE Music weights")
        self.load()

    def load(self):
        if self._weights_missing():
            raise InvalidJob(
                "Set [ace_music_v1_flash].model_dir to the downloaded ACE Music weights; see docs/how-to/music.md.",
                "music.weights",
                key="model_dir",
            )
        self._child.wait_ready()

    def release(self):
        self._child.stop()

    def _request(self, job, on_step, should_stop, *, stream=False, on_audio=None):
        if should_stop():
            raise Cancelled("Music generation was cancelled.")
        payload = asdict(job)
        payload["reference_audio"] = base64.b64encode(payload.get("reference_audio", b"")).decode("ascii")
        if stream:
            payload["stream"] = True

        def deliver(event):
            if on_audio is None or event.get("type") != "audio":
                return
            pcm = base64.b64decode(event["pcm"], validate=True)
            on_audio(pcm, int(event["start"]), int(event["end"]))

        reply = (
            self._child.request(payload, on_step, should_stop, on_event=deliver)
            if stream
            else self._child.request(payload, on_step, should_stop)
        )
        if job.mode in ("plan", "transcribe"):
            if not reply.get("score", "").strip():
                raise InvalidJob("ACE Music did not return a composition score.", "music.no_score")
            return MusicResult(b"", 0, 48000, job.seed, reply["score"], reply.get("metadata", {}))
        raw = base64.b64decode(reply["wav"], validate=True)
        samples, rate = soundfile.read(io.BytesIO(raw), dtype="float32", always_2d=True)
        if rate != 48000 or samples.shape[1] != 2 or not len(samples) or not np.isfinite(samples).all():
            raise InvalidJob("ACE Music must return finite 48 kHz stereo audio.", "music.bad_audio")
        return MusicResult(raw, len(samples) / rate, rate, job.seed, reply.get("score", ""), reply.get("metadata", {}))

    def run(self, job, on_step, should_stop):
        return self._request(job, on_step, should_stop)

    def run_streaming(self, job, on_step, should_stop, on_audio):
        return self._request(job, on_step, should_stop, stream=True, on_audio=on_audio)
