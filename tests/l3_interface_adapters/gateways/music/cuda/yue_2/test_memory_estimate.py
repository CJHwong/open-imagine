"""Each YuE2 CUDA build has its own peak, and the song inputs add a small term."""

import pytest

from studio.l3_interface_adapters.gateways.music.cuda.yue_2.memory_estimate import estimate_peak_gib


def test_each_build_keeps_its_own_peak():
    payload = {"mode": "generate", "lyrics": "[Verse]\nQuiet road", "style": "Warm acoustic piano."}

    assert estimate_peak_gib(payload, quantize="bf16") == 22.9
    assert estimate_peak_gib(payload, quantize="nvfp4") == 12.9


def test_plan_and_transcribe_are_covered():
    assert estimate_peak_gib({"mode": "plan", "lyrics": "la", "style": "piano"}, quantize="bf16") == 22.4
    assert estimate_peak_gib({"mode": "transcribe"}, quantize="bf16") == 22.9


def test_cover_and_instrumental_share_the_generate_peak():
    payload = {"mode": "cover", "lyrics": "la", "style": "piano", "instrumental": True}
    assert estimate_peak_gib(payload, quantize="bf16") == 22.9


def test_a_longer_lyric_and_score_add_a_small_term():
    base = estimate_peak_gib({"mode": "generate"}, quantize="bf16")
    longer = estimate_peak_gib({"mode": "generate", "lyrics": "la" * 300, "abc": "X:" * 1000}, quantize="bf16")
    assert longer is not None and base is not None and longer > base


def test_a_larger_token_budget_adds_its_term():
    base = estimate_peak_gib({"mode": "generate", "sampling": {"max_tokens": 4096}}, quantize="bf16")
    larger = estimate_peak_gib({"mode": "generate", "sampling": {"max_tokens": 16000}}, quantize="bf16")
    assert base is not None and larger is not None and larger > base


def test_an_unmeasured_build_fails_closed():
    assert estimate_peak_gib({"mode": "generate"}, quantize="fp8") is None
    assert estimate_peak_gib({"mode": "generate"}, quantize=None) is None


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "remix"}, quantize="bf16") is None


def test_a_non_text_field_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "lyrics": 7}, quantize="bf16") is None
    assert estimate_peak_gib({"mode": "generate", "style": 7}, quantize="bf16") is None
    assert estimate_peak_gib({"mode": "generate", "abc": 7}, quantize="bf16") is None


def test_a_non_mapping_sampling_field_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "sampling": [1]}, quantize="bf16") is None


@pytest.mark.parametrize("max_tokens", (0, 16_001, 1.5, "many"))
def test_an_invalid_token_budget_fails_closed(max_tokens):
    assert estimate_peak_gib({"mode": "generate", "sampling": {"max_tokens": max_tokens}}, quantize="bf16") is None
