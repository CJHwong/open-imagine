# ruff: noqa: RUF001
"""Run with STUDIO_LIVE_AUK_CUDA=1 on the CUDA host, after the shared GPU slot is free."""

import io
import os
from pathlib import Path

import numpy as np
import pytest
import soundfile

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.voice_job import ReferenceAudio, SpeechJob
from studio.l4_frameworks_and_drivers.config import load_config
from studio.l4_frameworks_and_drivers.main import VOICE_BACKEND_FACTORIES


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("STUDIO_LIVE_AUK_CUDA") != "1", reason="requires an exclusive AuK CUDA GPU slot")
def test_auk_flash_cuda_live_design_clone_edit_and_cancel(tmp_path):
    backend = VOICE_BACKEND_FACTORIES["auk_flash"](load_config(Path("studio.cuda.toml")))
    options = {
        "seconds": 4,
        "convert": "off",
        "voice": "A woman in her thirties, calm, warm and clear, reading a documentary at a steady pace with a neutral American accent.",
    }

    def generate(job):
        steps = []
        result = backend.run(job, lambda step, total: steps.append((step, total)), lambda: False)
        assert steps and all(0 <= step <= total for step, total in steps)
        assert any(step > 0 for step, _total in steps)
        assert any(step == total and total > 0 for step, total in steps)
        return result

    try:
        backend.load()
        assert backend.capabilities().backend_id == "auk_flash"
        designed = generate(SpeechJob("design", "The morning sun shines on the river and the birds sing.", 7, options))
        reference = ReferenceAudio(designed.wav, designed.seconds, designed.sample_rate)
        cloned = generate(SpeechJob("clone", "Please bring my blue bag to the front desk.", 8, options, (reference,)))
        edited = generate(SpeechJob("edit", "Increase the volume by 5 dB.", 9, options, (reference,)))
        longer = generate(
            SpeechJob(
                "design",
                "The morning sun shines on the river and the birds sing. The harbour is quiet, the boats are still, and the day begins slowly.",
                11,
                {**options, "seconds": 12},
            )
        )
        chinese = generate(
            SpeechJob(
                "design",
                "今天天气很好，我们一起出去走走，顺便去市场买点水果和青菜，晚上再回家煮饭。",
                11,
                options,
            )
        )
        cases = (
            ("design", designed, 4),
            ("clone", cloned, 4),
            ("edit", edited, 4),
            ("longer", longer, 12),
            ("chinese", chinese, 4),
        )
        for name, result, seconds in cases:
            samples, rate = soundfile.read(io.BytesIO(result.wav))
            assert result.seconds == pytest.approx(seconds, abs=0.2)
            assert rate == result.sample_rate == 24000 and np.isfinite(samples).all()
            assert np.max(np.abs(samples)) > 0.001
            (tmp_path / (name + ".wav")).write_bytes(result.wav)
        cancelled = {"stop": False}

        def mark(step, total):
            if step > 0:
                cancelled["stop"] = True

        with pytest.raises(Cancelled):
            backend.run(
                SpeechJob("clone", "This take stops before completion.", 10, options, (reference,)),
                mark,
                lambda: cancelled["stop"],
            )
    finally:
        backend.release()
