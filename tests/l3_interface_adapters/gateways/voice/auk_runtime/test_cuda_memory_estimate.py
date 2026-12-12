"""The shared AuK CUDA bound reads the reference and the longest call from the payload."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import (
    CUDA_CHUNK_SECONDS,
    chunk_text,
    estimate_seconds,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.cuda_memory_estimate import (
    SharedMemoryBound,
    shared_memory_peak_gib,
)

BOUND = SharedMemoryBound(
    cold_gib=20.0,
    reference_rate=0.04,
    call_rate=0.03,
    longest_reference=60.0,
    longest_call=60.0,
    longest_clone_call=30.0,
)


def reference(seconds, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"name": "speaker.wav", "wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


def test_a_short_run_pays_the_cold_load_and_the_margin():
    assert shared_memory_peak_gib({"mode": "design", "seconds": 4}, BOUND) == 20.6


def test_the_warm_work_grows_with_the_square_of_reference_and_call():
    # 16.2 + (0.04 x 60 + 0.03 x 30) squared = 27.09, plus 0.6.
    assert shared_memory_peak_gib({"mode": "clone", "seconds": 30, "reference": reference(60)}, BOUND) == 27.7


def test_with_no_seconds_the_call_is_the_longest_chunk_of_the_text():
    first = " ".join(["word"] * 60) + "."
    second = " ".join(["word"] * 20) + "."
    calls_only = SharedMemoryBound(
        cold_gib=0.0, reference_rate=0.0, call_rate=1.0, longest_reference=1, longest_call=60, longest_clone_call=60
    )
    peak = shared_memory_peak_gib({"mode": "design", "seconds": 0, "text": f"{first} {second}"}, calls_only)
    assert chunk_text(f"{first} {second}", CUDA_CHUNK_SECONDS) == [first, second]
    assert peak == round(16.2 + estimate_seconds(first) ** 2 + 0.6, 1)


def test_a_run_past_the_measured_lengths_has_no_bound():
    assert shared_memory_peak_gib({"mode": "design", "seconds": 61}, BOUND) is None
    assert shared_memory_peak_gib({"mode": "clone", "seconds": 4, "reference": reference(61)}, BOUND) is None
    assert shared_memory_peak_gib({"mode": "clone", "seconds": 31, "reference": reference(4)}, BOUND) is None
    assert shared_memory_peak_gib({"seconds": 60}, BOUND) is not None


def test_the_mode_defaults_to_design_and_other_modes_are_unmeasured():
    assert shared_memory_peak_gib({"seconds": 4}, BOUND) == 20.6
    assert shared_memory_peak_gib({"mode": "generate", "seconds": 4}, BOUND) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "design", "seconds": -1},
        {"mode": "design", "seconds": "4"},
        {"mode": "design", "seconds": True},
        {"mode": "design", "seconds": float("nan")},
        {"mode": "design", "seconds": 0},
        {"mode": "design", "seconds": 0, "text": "  "},
        {"mode": "design", "seconds": 0, "text": 7},
        {"mode": "clone", "seconds": 4},
        {"mode": "edit", "seconds": 4},
    ],
)
def test_a_payload_the_bound_cannot_read_fails_closed(payload):
    assert shared_memory_peak_gib(payload, BOUND) is None


def test_an_edit_is_one_call_of_the_seconds_or_the_reference():
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(4)}, BOUND) == 20.6
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 3, "reference": reference(4)}, BOUND) == 20.6
    # 16.2 + (0.04 x 60 + 0.03 x 30) squared = 27.09, plus 0.6: the clone bound at the same lengths.
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 30, "reference": reference(60)}, BOUND) == 27.7
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(30)}, BOUND) is not None


def test_a_templated_edit_with_no_seconds_pays_the_longest_edit_call():
    # Speed sets the call after admission reads the payload, so the bound takes the longest call.
    templated = {"mode": "edit", "seconds": 0, "reference": reference(50), "template": "Speed", "speed": "0.5"}
    # 16.2 + (0.04 x 50 + 0.03 x 30) squared = 24.61, plus 0.6.
    assert shared_memory_peak_gib(templated, BOUND) == 25.2
    assert shared_memory_peak_gib({**templated, "seconds": 20}, BOUND) == 23.6  # a set length is the call
    assert shared_memory_peak_gib({**templated, "template": ""}, BOUND) is None  # the 50 s call is past 30


def test_an_edit_past_the_longest_clone_call_or_reference_has_no_bound():
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 31, "reference": reference(4)}, BOUND) is None
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 0, "reference": reference(31)}, BOUND) is None
    assert shared_memory_peak_gib({"mode": "edit", "seconds": 4, "reference": reference(61)}, BOUND) is None
