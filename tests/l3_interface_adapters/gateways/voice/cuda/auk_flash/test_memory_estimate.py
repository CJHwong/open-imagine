"""The AuK Flash CUDA peak follows the device's weight strategy and the length of the work."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.memory_estimate import estimate_peak_gib


def reference(seconds, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"name": "speaker.wav", "wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


# (reference seconds, call seconds, measured peak GiB) on the DGX Spark, 2026-12-07.
MEASURED = [
    (4.5, 4.4, 15.92),
    (24.5, 4.4, 17.28),
    (44.5, 4.4, 19.77),
    (64.5, 4.4, 23.59),
    (84.5, 4.4, 28.30),
    (104.5, 4.4, 35.04),
    (120, 4.4, 41.27),
    (4.5, 24.8, 16.01),
    (24.5, 24.8, 18.61),
    (44.5, 24.8, 21.97),
    (64.5, 24.8, 27.31),
    (84.5, 24.8, 32.01),
    (104.5, 24.8, 39.45),
    (120, 24.8, 46.38),
    (24.5, 60, 22.11),
    (24.5, 120, 31.68),
    (120, 60, 58.22),
    (120, 120, 78.40),
    (0, 25, 16.18),
    (0, 60, 18.72),
    (0, 120, 26.60),
    (0, 30.38, 20.31),
]


# (reference seconds, call seconds, measured peak GiB): cold edits on the DGX Spark, 2026-12-07.
MEASURED_EDITS = [
    (24.5, 120, 31.62),
    (64.5, 120, 46.10),
    (120, 120, 78.46),
]


@pytest.mark.parametrize(("reference_seconds", "call", "peak"), MEASURED_EDITS)
def test_every_measured_edit_stays_under_the_clone_bound_less_its_margin(reference_seconds, call, peak):
    edit = {"mode": "edit", "seconds": call, "reference": reference(reference_seconds)}
    assert estimate_peak_gib(edit, integrated=True) == estimate_peak_gib(
        payload(reference_seconds, call), integrated=True
    )
    assert estimate_peak_gib(edit, integrated=True) >= peak + 0.55


def test_a_speed_edit_with_no_seconds_pays_at_least_its_real_call():
    # Speed 0.5 turns a 60 s reference into a 120 s call after admission reads the request.
    speed = {"mode": "edit", "seconds": 0, "reference": reference(60), "template": "Speed", "speed": "0.5"}
    charged = estimate_peak_gib(speed, integrated=True)
    assert charged is not None and charged >= 49.6
    assert charged == estimate_peak_gib(payload(60, 120), integrated=True)


def payload(reference_seconds, call):
    if reference_seconds == 0:
        return {"mode": "design", "seconds": call}
    return {"mode": "clone", "seconds": call, "reference": reference(reference_seconds)}


@pytest.mark.parametrize(("reference_seconds", "call", "peak"), MEASURED)
def test_every_measured_row_stays_under_the_bound_less_its_margin(reference_seconds, call, peak):
    assert estimate_peak_gib(payload(reference_seconds, call), integrated=True) >= peak + 0.55


def test_a_short_run_pays_the_cold_load():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=True) == 20.9
    assert estimate_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(4)}, integrated=True) == 20.9


def test_the_longest_measured_clone_pays_the_most():
    assert estimate_peak_gib(payload(120, 120), integrated=True) == 84.2


def test_a_reference_or_a_call_past_120_seconds_has_no_bound():
    assert estimate_peak_gib(payload(121, 4.4), integrated=True) is None
    assert estimate_peak_gib(payload(24.5, 121), integrated=True) is None
    assert estimate_peak_gib(payload(0, 121), integrated=True) is None


def test_a_card_with_its_own_memory_keeps_the_f32_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=False) == 31.1
    assert estimate_peak_gib({"mode": "design", "seconds": 12}, integrated=False) == 31.2
    assert estimate_peak_gib({}, integrated=False) == 31.0
    assert estimate_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(4)}, integrated=False) == 31.1


def test_a_card_with_its_own_memory_fails_closed_on_unmeasured_input():
    assert estimate_peak_gib({"mode": "generate", "seconds": 4}, integrated=False) is None
    assert estimate_peak_gib({"mode": "design", "seconds": -1}, integrated=False) is None
    assert estimate_peak_gib({"mode": "edit", "seconds": 4}, integrated=False) is None
    assert estimate_peak_gib({"mode": "edit", "seconds": 10, "reference": reference(4)}, integrated=False) is None
