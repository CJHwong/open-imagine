"""Memory estimation and admission regression coverage, without engines."""

import base64
import io

import numpy as np
import pytest
import soundfile

from tests.support.memory_estimates import admission_for as admission_for
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib
from tests.support.memory_estimates import json_list_reference as json_list_reference


def test_the_worker_budget_is_not_a_resident_credit():
    from studio.l3_interface_adapters.gateways.music.mlx.yue_2.construction import PROVIDER

    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (10.0, 0.0)


def test_yue2_uses_the_engine_default_token_budget_for_each_mode():
    plan = estimate("music", "yue_2", mode="plan")
    generate = estimate("music", "yue_2", mode="generate")

    assert plan == pytest.approx(10.4096)
    assert generate == pytest.approx(10.9)


def transcription_reference(seconds=4.5, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_yue_transcription_uses_its_measured_limit():
    assert estimate("music", "yue_2", "transcribe", reference_audio=transcription_reference(4.5)) == 6.0
    assert estimate("music", "yue_2", "transcribe", reference_audio=transcription_reference(115)) == 6.0
    assert estimate("music", "yue_2", "transcribe", reference_audio=transcription_reference(115.1)) is None
    assert estimate("music", "yue_2", "transcribe") is None


@pytest.mark.parametrize("measured", (4.74, 5.14, 4.98, 5.24, 5.22, 5.66, 5.62, 5.67, 5.64))
def test_the_transcription_bound_stays_above_every_fresh_child_drop(measured):
    """A transcription on a fresh child loads the transcriber, and a 114-second song read
    up to 5.67 GiB of headroom. The bound is flat in length, so a silent reference stands in."""
    assert estimate("music", "yue_2", "transcribe", reference_audio=transcription_reference(114)) > measured


@pytest.mark.parametrize(
    "payload",
    (
        {"mode": "clone"},
        {"lyrics": 7},
        {"style": 7},
        {"abc": 7},
        {"lyrics": "x" * 20_001},
        {"style": "x" * 4_001},
        {"abc": "x" * 100_001},
        {"mode": "transcribe", "reference_audio": "bm90IGF1ZGlv"},
        {"sampling": "bad"},
        {"sampling": {"max_tokens": True}},
        {"sampling": {"max_tokens": 0}},
        {"sampling": {"max_tokens": 16_001}},
    ),
)
def test_yue_fails_closed_for_unknown_or_oversized_inputs(payload):
    assert estimate("music", "yue_2", **payload) is None


def test_yue_cover_uses_the_transcription_gate_for_its_reference():
    plain_cover = estimate("music", "yue_2", "cover")

    assert estimate("music", "yue_2", "cover", reference_audio=transcription_reference(4.5)) == plain_cover
    assert estimate("music", "yue_2", "cover", reference_audio=transcription_reference(115)) == plain_cover
    assert estimate("music", "yue_2", "cover", reference_audio=transcription_reference(115.1)) is None
    assert estimate("music", "yue_2", "cover", reference_audio="bm90IGF1ZGlv") is None


def test_yue_counts_text_sampling_instrumental_and_cover_work():
    regular = estimate("music", "yue_2", "generate", style="piano", sampling={"max_tokens": 100})
    instrumental = estimate(
        "music", "yue_2", "generate", style="piano", instrumental=True, sampling={"max_tokens": 100}
    )
    cover = estimate("music", "yue_2", "cover", style="piano", sampling={"max_tokens": 100})
    long_cover = estimate(
        "music", "yue_2", "cover", lyrics="x" * 20_000, instrumental=True, sampling={"max_tokens": 16_000}
    )

    assert regular is not None and instrumental == pytest.approx(regular + 2.0)
    assert cover == pytest.approx(regular)
    assert long_cover is not None and long_cover > cover
