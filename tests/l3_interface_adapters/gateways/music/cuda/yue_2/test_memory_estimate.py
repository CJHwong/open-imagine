"""Each YuE2 CUDA build has its own peak, and the song inputs add a small term."""

import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.memory_estimate import estimate_peak_gib


def test_each_build_keeps_its_own_peak():
    payload = {"mode": "generate", "lyrics": "[Verse]\nQuiet road", "style": "Warm acoustic piano."}

    assert estimate_peak_gib(payload, quantize="bf16") == 23.9
    assert estimate_peak_gib(payload, quantize="nvfp4") == 13.9
    assert not isinstance(estimate_peak_gib(payload, quantize="bf16"), Bounded)


def test_transcribe_is_measured_and_a_plan_is_bounded_by_the_generate_peak():
    transcribe = estimate_peak_gib({"mode": "transcribe", "cfg_scale": 1}, quantize="bf16")
    plan = estimate_peak_gib({"mode": "plan", "lyrics": "la", "style": "piano"}, quantize="bf16")

    assert transcribe == 23.9 and not isinstance(transcribe, Bounded)
    # 23.0 + 0.0045 of text + 4096 tokens of cache at 0.0001068 GiB.
    assert plan == 23.44 and isinstance(plan, Bounded)


def test_a_token_budget_past_the_measured_one_is_bounded_by_the_engine_cache():
    figure = estimate_peak_gib({"mode": "generate", "sampling": {"max_tokens": 16000}}, quantize="nvfp4")

    assert figure == 14.71 and isinstance(figure, Bounded)


def test_a_guidance_other_than_one_charges_a_second_cache_and_is_bounded():
    figure = estimate_peak_gib({"mode": "generate", "cfg_scale": 2.0}, quantize="bf16")
    largest = estimate_peak_gib(
        {"mode": "generate", "cfg_scale": 2, "sampling": {"max_tokens": 16000}}, quantize="bf16"
    )

    assert figure == 24.92 and isinstance(figure, Bounded)
    assert largest == 26.42 and isinstance(largest, Bounded)


@pytest.mark.parametrize("guidance", ("2", None, [1]))
def test_a_guidance_that_is_not_a_number_fails_closed(guidance):
    assert estimate_peak_gib({"mode": "generate", "cfg_scale": guidance}, quantize="bf16") is None


def test_cover_and_instrumental_share_the_generate_peak():
    payload = {"mode": "cover", "lyrics": "la", "style": "piano", "instrumental": True}
    assert estimate_peak_gib(payload, quantize="bf16") == 23.9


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
