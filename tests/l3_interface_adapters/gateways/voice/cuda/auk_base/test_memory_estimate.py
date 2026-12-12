"""The base AuK CUDA peak follows the device's weight strategy and the length of the work."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.voice.cuda.auk_base.memory_estimate import estimate_peak_gib


def reference(seconds, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"name": "speaker.wav", "wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


# (reference seconds, call seconds, measured peak GiB) on the DGX Spark, 2026-12-07.
MEASURED = [
    (0, 25, 20.06),
    (0, 60, 21.92),
    (0, 120, 40.73),
    (24.5, 24.8, 20.85),
    (44.5, 24.8, 27.03),
    (64.5, 24.8, 35.92),
    (24.5, 60, 27.14),
    (64.5, 60, 48.05),
]


def payload(reference_seconds, call):
    if reference_seconds == 0:
        return {"mode": "design", "seconds": call}
    return {"mode": "clone", "seconds": call, "reference": reference(reference_seconds)}


@pytest.mark.parametrize(("reference_seconds", "call", "peak"), MEASURED)
def test_every_measured_row_stays_under_the_bound_less_its_margin(reference_seconds, call, peak):
    assert estimate_peak_gib(payload(reference_seconds, call), integrated=True) >= peak + 0.55


def test_a_short_run_pays_the_cold_load():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=True) == 20.7
    assert estimate_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(4)}, integrated=True) == 20.7


def test_the_longest_measured_design_pays_the_most():
    assert estimate_peak_gib(payload(0, 120), integrated=True) == 41.4


def test_a_reference_past_the_measured_64_5_seconds_has_no_bound():
    assert estimate_peak_gib(payload(64.5, 24.8), integrated=True) is not None
    assert estimate_peak_gib(payload(65, 4.4), integrated=True) is None


def test_a_clone_call_past_60_seconds_or_a_design_past_120_has_no_bound():
    assert estimate_peak_gib(payload(24.5, 60), integrated=True) is not None
    assert estimate_peak_gib(payload(24.5, 61), integrated=True) is None
    assert estimate_peak_gib(payload(0, 120), integrated=True) is not None
    assert estimate_peak_gib(payload(0, 121), integrated=True) is None


def edit_at(reference_seconds, seconds):
    return {"mode": "edit", "seconds": seconds, "reference": reference(reference_seconds)}


def test_an_edit_takes_the_clone_bound_at_its_call_up_to_60_seconds():
    measured = estimate_peak_gib(edit_at(24.5, 60), integrated=True)
    assert measured is not None and measured >= 27.87 + 0.55  # measured cold, 2026-12-07

    def edit(reference_seconds, seconds):
        return {"mode": "edit", "seconds": seconds, "reference": reference(reference_seconds)}

    assert estimate_peak_gib(edit(64.5, 60), integrated=True) == estimate_peak_gib(payload(64.5, 60), integrated=True)
    assert estimate_peak_gib(edit(24.5, 0), integrated=True) == estimate_peak_gib(payload(24.5, 24.5), integrated=True)
    assert estimate_peak_gib(edit(24.5, 61), integrated=True) is None
    assert estimate_peak_gib(edit(64.5, 0), integrated=True) is None
    speed = {**edit(30, 0), "template": "Speed", "speed": "0.5"}
    assert estimate_peak_gib(speed, integrated=True) == estimate_peak_gib(payload(30, 60), integrated=True)


def test_a_card_with_its_own_memory_keeps_the_f32_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=False) == 30.1
    assert estimate_peak_gib({"mode": "design", "seconds": 12}, integrated=False) == 30.2
    assert estimate_peak_gib({}, integrated=False) == 30.0
    assert estimate_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(4)}, integrated=False) == 30.1


def test_a_card_with_its_own_memory_fails_closed_on_unmeasured_input():
    assert estimate_peak_gib({"mode": "generate", "seconds": 4}, integrated=False) is None
    assert estimate_peak_gib({"mode": "design", "seconds": -1}, integrated=False) is None
    assert estimate_peak_gib({"mode": "edit", "seconds": 4}, integrated=False) is None
    assert estimate_peak_gib({"mode": "edit", "seconds": 10, "reference": reference(4)}, integrated=False) is None


@pytest.mark.parametrize(("reference_seconds", "bounded"), ((24.5, False), (25, True), (60, True)))
def test_a_base_edit_past_the_measured_reference_takes_the_clone_bound_as_a_bound(reference_seconds, bounded):
    figure = estimate_peak_gib(
        {"mode": "edit", "seconds": 20, "reference": reference(reference_seconds)}, integrated=True
    )

    assert figure is not None and isinstance(figure, Bounded) is bounded
