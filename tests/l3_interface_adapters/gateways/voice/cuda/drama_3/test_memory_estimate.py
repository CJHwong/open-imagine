"""The Drama-3 CUDA peak is the footprint plus a small script term."""

import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.memory_estimate import estimate_peak_gib


def test_generate_keeps_the_cold_peak_and_adds_a_small_script_term():
    assert estimate_peak_gib({"mode": "generate", "text": "hello"}) == 51.0
    assert estimate_peak_gib({"mode": "generate", "text": "x" * 4000}) == 51.6


def test_a_clone_is_covered_by_the_same_peak():
    reference = {"wav_base64": "wav"}
    assert estimate_peak_gib({"mode": "clone", "text": "hello", "reference": reference}) == 51.0


def test_the_prompt_falls_back_to_the_text_field():
    assert estimate_peak_gib({"mode": "generate", "prompt": "hello"}) == 51.0


def test_a_generate_with_a_reference_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "text": "hello", "reference": {"wav_base64": "wav"}}) is None


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "edit", "text": "hello"}) is None


def test_a_non_text_script_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "text": 7}) is None


def wav(seconds, rate=16000):
    import base64
    import io

    import numpy as np
    import soundfile

    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


@pytest.mark.parametrize(("reference", "bounded"), ((wav(12), False), (wav(12.5), True), ({"wav_base64": "wav"}, True)))
def test_a_clone_past_the_measured_12_second_reference_is_a_bound(reference, bounded):
    figure = estimate_peak_gib({"mode": "clone", "text": "hello", "reference": reference})

    assert figure == 51.0 and isinstance(figure, Bounded) is bounded


def test_a_generate_is_measured():
    assert not isinstance(estimate_peak_gib({"mode": "generate", "text": "hello"}), Bounded)
