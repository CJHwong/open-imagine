import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import (
    MLX_CHUNK_SECONDS,
    chunk_text,
    estimate_seconds,
)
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
# margin. Up to 64.5 seconds the estimate stays within 6 GiB of it; past that the drop falls while
# the footprint does not, and the estimate follows the footprint (see the 2026-12-07 rows below).
@pytest.mark.parametrize(
    ("text", "reference_seconds", "measured", "ceiling"),
    (
        (SHORT, 4.5, 17.62, 6),
        (SHORT, 24.5, 23.78, 6),
        (SHORT, 44.5, 27.88, 6),
        (SHORT, 64.5, 25.12, 6),
        (SHORT, 84.5, 22.2, None),
        (SHORT, 104.5, 22.81, None),
    ),
)
def test_a_clone_estimate_covers_every_measured_peak(text, reference_seconds, measured, ceiling):
    estimate = estimate_peak_gib({"mode": "clone", "text": text, "reference": reference(reference_seconds)})

    assert estimate is not None and measured < estimate - MARGIN_GIB
    assert ceiling is None or estimate < measured + ceiling


CALL_12 = "The next train leaves from platform three. " * 4 + "Please keep your ticket."


# The process tree's `phys_footprint` peak at an 11.85-second call, 2026-12-07, one fresh studio
# per case. It rises with the reference while the drop does not, so the charge covers it.
@pytest.mark.parametrize(
    ("reference_seconds", "footprint"),
    ((4.5, 22.95), (24.5, 32.09), (44.5, 33.65), (104.5, 35.83)),
)
def test_a_clone_at_the_mac_chunk_covers_its_footprint_and_the_margin(reference_seconds, footprint):
    estimate = estimate_peak_gib({"mode": "clone", "text": CALL_12, "reference": reference(reference_seconds)})

    assert estimate is not None and estimate >= footprint + MARGIN_GIB


@pytest.mark.parametrize("text", (SHORT, CALL_12))
def test_the_clone_bound_never_falls_as_the_reference_grows(text):
    seconds = (4.5, 14.5, 24.5, 34.5, 44.5, 54.5, 64.5, 84.5, 104.5, 120)
    bounds = [estimate_peak_gib({"mode": "clone", "text": text, "reference": reference(value)}) for value in seconds]
    measured = [bound for bound in bounds if bound is not None]

    assert len(measured) == len(seconds) and measured == sorted(measured)


MID_CALL = "The next train leaves from platform three. " * 3 + "Please keep your ticket ready."
CHUNK_CALL = "The next train leaves from platform three. " * 5 + "Please keep your ticket ready."


# The higher of two fresh-studio runs per cell on 2026-12-06, at the headroom drop: a 9.63-second
# call at about 51 GiB free, a 14.82-second call at 45 to 48 GiB free. The Mac chunk was 15 s then.
# At 12 s, CHUNK_CALL splits, so its row asks for the measured length as one call.
@pytest.mark.parametrize(
    ("text", "reference_seconds", "measured"),
    (
        (MID_CALL, 4.5, 26.60),
        (MID_CALL, 24.5, 31.69),
        (MID_CALL, 44.5, 33.78),
        (MID_CALL, 104.5, 30.81),
        (CHUNK_CALL, 4.5, 29.91),
        (CHUNK_CALL, 44.5, 30.23),
        (CHUNK_CALL, 104.5, 28.47),
    ),
)
def test_a_clone_up_to_the_measured_call_covers_its_measured_drop(text, reference_seconds, measured):
    seconds = estimate_seconds(text) if text == CHUNK_CALL else 0
    estimate = estimate_peak_gib(
        {"mode": "clone", "text": text, "seconds": seconds, "reference": reference(reference_seconds)}
    )

    assert estimate is not None and measured < estimate - MARGIN_GIB


def test_a_requested_call_up_to_15_seconds_keeps_the_flat_bound_after_the_shorter_mac_chunk():
    # The flat part was measured up to a 14.82-second call. The 9.63-second bound at a 44.5-second
    # reference is 36.06, so 37.6 with the margin; the summed bound would read 45.7.
    estimate = estimate_peak_gib({"mode": "clone", "text": SHORT, "seconds": 14.82, "reference": reference(44.5)})

    assert estimate == 37.6


@pytest.mark.parametrize("reference_seconds", (4.5, 24.5, 44.5, 64.5, 104.5, 120))
def test_the_clone_bound_never_falls_as_the_call_grows(reference_seconds):
    calls = (4.4, 7.0, 9.63, 9.7, 12.0, 14.82, 15.0, 15.5, 20.0, 25.0)
    bounds = [
        estimate_peak_gib({"mode": "clone", "text": SHORT, "seconds": call, "reference": reference(reference_seconds)})
        for call in calls
    ]

    known = [bound for bound in bounds if bound is not None]
    assert known == bounds and known == sorted(known)


def test_a_mac_chunk_with_a_long_reference_is_no_longer_charged_the_reference_on_top():
    """A1 measured 30.23 GiB here; the sum of call and reference charged 44.5."""
    estimate = estimate_peak_gib({"mode": "clone", "text": CHUNK_CALL, "reference": reference(44.5)})

    assert estimate == 37.6


# The 24-second calls swapped or compressed memory. The footprint still charges those pages, so
# these 2026-12-03 peaks are not low from swap. The bound covers them before the margin and stays at
# the 2026-12-03 estimate.
# The Mac now splits a text at 15 seconds, so only a requested length reaches these calls.
@pytest.mark.parametrize(
    ("call_seconds", "reference_seconds", "measured", "before"),
    (
        (24.4, 4.5, 41, 45.6),
        (24.4, 24.5, 44, 47.0),
        (24.4, 104.5, 48, 52.6),
        (23.3, 104.5, 47, 51.0),
    ),
)
def test_a_long_call_keeps_its_bound_above_the_rows_that_swapped(call_seconds, reference_seconds, measured, before):
    estimate = estimate_peak_gib(
        {"mode": "clone", "text": SHORT, "seconds": call_seconds, "reference": reference(reference_seconds)}
    )

    assert estimate is not None and measured < estimate - MARGIN_GIB and estimate >= before


def test_the_reference_term_holds_flat_from_44_5_seconds_to_the_adapter_limit():
    at = {
        seconds: estimate_peak_gib({"mode": "clone", "text": SHORT, "reference": reference(seconds)})
        for seconds in (44.5, 64.5, 104.5, 120)
    }

    assert at[44.5] is not None and len(set(at.values())) == 1


@pytest.mark.parametrize(("call_seconds", "measured"), ((0, 24), (24.4, 41), (23.3, 39)))
def test_a_design_estimate_covers_every_measured_peak(call_seconds, measured):
    estimate = estimate_peak_gib({"mode": "design", "text": SHORT, "seconds": call_seconds, "voice": "calm"})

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


@pytest.mark.parametrize("text", (ONE_CALL, FIVE_CALLS))
def test_the_mac_estimate_charges_the_longest_mac_chunk(text):
    longest = max(estimate_seconds(chunk) for chunk in chunk_text(text, MLX_CHUNK_SECONDS))

    assert longest <= MLX_CHUNK_SECONDS < estimate_seconds(text)
    assert estimate_peak_gib({"mode": "design", "text": text}) == estimate_peak_gib(
        {"mode": "design", "text": SHORT, "seconds": longest}
    )


def test_a_requested_length_past_the_mac_chunk_is_one_call_up_to_the_longest_measured():
    assert estimate_peak_gib({"mode": "design", "text": SHORT, "seconds": 24.4}) is not None
    assert estimate_peak_gib({"mode": "design", "text": SHORT, "seconds": 25.5}) is None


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


def test_an_automatic_design_is_charged_for_its_longest_chunk_as_spoken():
    # Three sentences, 41 words: chunks of 8.89 and 6.30 s, so 29.3 GiB. Measured without the joining space they
    # were one chunk of 15.19 s, charged 34.7 GiB, which a Mac with 40 GiB free refused.
    text = (
        "The next train to the harbour leaves from platform three in ten minutes. Please keep your ticket ready "
        "and stand behind the yellow line. Passengers for the airport should change at the central station, where "
        "the express runs every quarter hour."
    )
    assert estimate_peak_gib({"mode": "design", "text": text, "seconds": 0}) == 29.3


@pytest.mark.parametrize(
    ("call", "reference_seconds", "bounded"),
    ((20, 104.5, False), (20, 105, True), (4, 115, False), (4, 116, True)),
)
def test_a_clone_past_the_measured_references_is_a_bound(call, reference_seconds, bounded):
    figure = estimate_peak_gib(
        {"mode": "clone", "text": SHORT, "seconds": call, "reference": reference(reference_seconds)}
    )

    assert figure is not None and isinstance(figure, Bounded) is bounded
