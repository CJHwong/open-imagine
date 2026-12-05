import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.voice.auk_runtime.memory_estimate import MARGIN_GIB, estimate_peak_gib

SHORT = "The next train leaves from platform three. Please keep your ticket ready."
MEASURED_EDIT = "Make the voice sound calm, clear and close to the microphone."
ONE_CALL = "The next train leaves from platform three. " * 9 + "Please keep ready."
FIVE_CALLS = "The next train leaves from platform three. " * 40


def reference(seconds, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"name": "speaker.wav", "wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


# The highest 2026-12-06 headroom drop per clean cell. The fit stays above each row before the
# margin, and the estimate stays within 6 GiB of it.
@pytest.mark.parametrize(
    ("text", "reference_seconds", "measured"),
    (
        (SHORT, 4.5, 17.62),
        (SHORT, 24.5, 23.78),
        (SHORT, 44.5, 27.88),
        (SHORT, 64.5, 25.12),
        (SHORT, 84.5, 22.2),
        (SHORT, 104.5, 22.81),
    ),
)
def test_a_clone_estimate_covers_every_measured_peak(text, reference_seconds, measured):
    estimate = estimate_peak_gib({"mode": "clone", "text": text, "reference": reference(reference_seconds)})

    assert estimate is not None and measured < estimate - MARGIN_GIB and estimate < measured + 6


# The 24-second calls swapped or compressed memory at both metrics, so these 2026-12-03 footprint
# peaks read low. The bound covers them before the margin and stays at the 2026-12-03 estimate.
@pytest.mark.parametrize(
    ("text", "reference_seconds", "measured", "before"),
    (
        (ONE_CALL, 4.5, 41, 45.6),
        (ONE_CALL, 24.5, 44, 47.0),
        (ONE_CALL, 104.5, 48, 52.6),
        (FIVE_CALLS, 104.5, 47, 51.0),
    ),
)
def test_a_long_call_keeps_its_bound_above_the_rows_that_read_low(text, reference_seconds, measured, before):
    estimate = estimate_peak_gib({"mode": "clone", "text": text, "reference": reference(reference_seconds)})

    assert estimate is not None and measured < estimate - MARGIN_GIB and estimate >= before


def test_the_reference_term_holds_its_plateau_and_its_tail():
    """The plateau covers a peak between the 44.5 and 64.5-second samples; the tail runs to 120."""
    at = {
        seconds: estimate_peak_gib({"mode": "clone", "text": SHORT, "reference": reference(seconds)})
        for seconds in (44.5, 54.5, 64.5, 104.5, 120)
    }

    tail, plateau = at[104.5], at[64.5]
    assert tail is not None and plateau is not None
    assert at[44.5] == at[54.5] == plateau
    assert at[120] == tail < plateau


@pytest.mark.parametrize(("text", "measured"), ((SHORT, 24), (ONE_CALL, 41), (FIVE_CALLS, 39)))
def test_a_design_estimate_covers_every_measured_peak(text, measured):
    estimate = estimate_peak_gib({"mode": "design", "text": text, "voice": "calm"})

    assert estimate is not None and measured < estimate < measured + 6


@pytest.mark.parametrize(("mode", "measured"), (("edit", 16.95), ("clone", 19.01)))
def test_a_short_edit_and_clone_cover_their_measured_drops(mode, measured):
    """A 4-second reference, the edit instruction or a 13-word clone script, 2026-12-06."""
    text = (
        MEASURED_EDIT
        if mode == "edit"
        else "The harbour master checks his charts every morning and writes a careful note."
    )
    estimate = estimate_peak_gib({"mode": mode, "text": text, "reference": reference(4.0)})

    assert estimate is not None and measured < estimate - MARGIN_GIB and estimate < measured + 6


def test_a_requested_length_sets_the_call():
    assert estimate_peak_gib({"mode": "design", "text": SHORT, "seconds": 24.4}) == estimate_peak_gib(
        {"mode": "design", "text": ONE_CALL}
    )


@pytest.mark.parametrize(
    "payload",
    (
        {"mode": "design", "text": SHORT, "seconds": 30},
        {"mode": "design", "text": SHORT, "seconds": True},
        {"mode": "design", "text": "   "},
        {"mode": "design"},
        {"mode": "clone", "text": SHORT},
        {"mode": "clone", "text": SHORT, "reference": reference(121)},
        {"mode": "clone", "text": SHORT, "reference": {"name": "x.wav", "wav_base64": "bm90IGF1ZGlv"}},
        {"mode": "edit", "text": SHORT, "reference": reference(4.5)},
        {"mode": "edit", "text": SHORT, "seconds": 10, "reference": reference(4.5)},
        {"mode": "edit", "text": SHORT, "seconds": 4.4, "reference": reference(10)},
        {"mode": "edit", "text": SHORT, "seconds": -1, "reference": reference(4.5)},
        {"mode": "edit", "text": SHORT, "seconds": True, "reference": reference(4.5)},
        {"mode": "edit", "text": SHORT, "seconds": 4.4, "reference": reference(4.5)},
        {"mode": "edit", "text": "word " * 2000, "seconds": 4.4, "reference": reference(4.5)},
        {"mode": "edit", "text": MEASURED_EDIT, "seconds": float("nan"), "reference": reference(4.5)},
        {"mode": "edit", "text": MEASURED_EDIT, "seconds": 10, "reference": reference(4.5)},
    ),
    ids=(
        "call past 25 s",
        "boolean length",
        "blank text",
        "no text",
        "no reference",
        "reference past 120 s",
        "bad wav",
        "edit without seconds",
        "edit past 4.4 s",
        "edit reference past 4.5 s",
        "edit negative length",
        "edit boolean length",
        "edit long instruction",
        "edit long instruction with valid inputs",
        "edit NaN length",
        "edit call past 4.4 s",
    ),
)
def test_a_setup_past_the_measurements_has_no_estimate(payload):
    assert estimate_peak_gib(payload) is None


def test_an_edit_uses_the_clone_bound_at_the_measured_corner():
    edit = estimate_peak_gib({"mode": "edit", "text": MEASURED_EDIT, "seconds": 4.4, "reference": reference(4.5)})
    clone = estimate_peak_gib({"mode": "clone", "text": SHORT, "seconds": 4.4, "reference": reference(4.5)})

    assert edit is not None and clone is not None
    assert abs(edit - clone) < 1.0


def test_a_reference_to_the_adapter_limit_has_a_bound():
    estimate = estimate_peak_gib({"mode": "clone", "text": SHORT, "reference": reference(115)})

    assert estimate is not None and estimate - MARGIN_GIB > 17.2  # the 2026-12-05 115-second clone
