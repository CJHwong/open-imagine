"""CPU-only music transport for browser checks; never pretends to be a real song."""

import io
import time
import wave

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.music_job import MusicResult
from studio.l2_use_cases.boundaries.music_backend_gateway import MusicBackendGateway


class StubMusicBackendGateway(MusicBackendGateway):
    # A run outlasts two of the page's 350 ms busy polls, so the status bar shows it.
    # A 250 ms run ended between two polls, and the page never showed it. A 16-song batch
    # still ends in about 13 s, inside the 30 s that the music checks wait.
    def __init__(self, capabilities, seconds_per_step: float = 0.15):
        self._capabilities = capabilities
        self._seconds_per_step = seconds_per_step

    def capabilities(self):
        return self._capabilities

    def load(self):
        pass

    def release(self):
        pass

    def _run(self, job, on_step, should_stop, on_audio=None):
        for step in range(1, 6):
            if should_stop():
                raise Cancelled("Music generation was cancelled.")
            time.sleep(self._seconds_per_step)
            on_step(step, 5)
        score = job.abc or (
            'X:1\nT:Stub composition\nM:4/4\nL:1/4\nQ:1/4=88\nV:Vocal\nV:Ins\nK:C\nV:Vocal\n"C"CDEF|\nV:Ins\nC,2E,2|\n'
        )
        metadata = {
            "stub": True,
            "mode": job.mode,
            "instrumental": job.instrumental,
            "steps": job.steps,
            "cfg_scale": job.cfg_scale,
        }
        if job.loop_depth is not None:
            metadata["loop_depth"] = job.loop_depth
        if job.mode in ("plan", "transcribe"):
            return MusicResult(b"", 0, 48000, job.seed, score, metadata, stub=True)
        metadata["session_id"] = f"stub-session-{job.seed}"
        if job.mode == "retake":
            metadata["retake"] = {"kind": "score" if job.retake_abc_prefix else "time"}
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setparams((2, 2, 48000, 4800, "NONE", "not compressed"))
            audio.writeframes(bytes(4800 * 4))
        if on_audio is not None:
            pcm = bytes(2400 * 4)
            on_audio(pcm, 0, 2400)
            on_audio(pcm, 2400, 4800)
        return MusicResult(
            output.getvalue(),
            0.1,
            48000,
            job.seed,
            job.abc if job.mode in ("generate", "retake") else score,
            metadata,
            stub=True,
        )

    def run(self, job, on_step, should_stop):
        return self._run(job, on_step, should_stop)

    def run_streaming(self, job, on_step, should_stop, on_audio):
        return self._run(job, on_step, should_stop, on_audio)
