"""Calibrated ACE Music memory estimator tests, without engines."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.memory_estimate import (
    ACE_MUSIC_MLX_COVER_GIB,
    ACE_MUSIC_MLX_GENERATE_GIB,
    ACE_MUSIC_MLX_PLAN_GIB,
    ACE_MUSIC_MLX_TRANSCRIBE_GIB,
    estimate_peak_gib,
)
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import estimate as estimate


def reference(seconds=10.5):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(max(0, int(seconds * 16000)), dtype=np.float32), 16000, format="WAV")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_each_mode_returns_its_measured_peak():
    assert estimate_peak_gib({}) == ACE_MUSIC_MLX_GENERATE_GIB == 14.0
    assert estimate_peak_gib({"mode": "generate", "style": "piano", "instrumental": True}) == 14.0
    assert estimate_peak_gib({"mode": "plan"}) == ACE_MUSIC_MLX_PLAN_GIB == 7.0
    assert (
        estimate_peak_gib({"mode": "transcribe", "reference_audio": reference()})
        == ACE_MUSIC_MLX_TRANSCRIBE_GIB
        == 18.0
    )
    assert estimate_peak_gib({"mode": "cover", "reference_audio": reference()}) == ACE_MUSIC_MLX_COVER_GIB == 25.0
    assert estimate_peak_gib({"mode": "", "duration": 124, "max_duration": 124}) == 14.0


def test_the_catalog_exposes_the_measured_peak():
    assert estimate("music", "ace_music_v1_flash") == 14.0
    assert estimate("music", "ace_music_v1_flash", "plan") == 7.0


def test_a_reference_up_to_the_measured_limit_is_bounded():
    assert estimate_peak_gib({"mode": "transcribe", "reference_audio": reference(63)}) == 18.0
    assert estimate_peak_gib({"mode": "transcribe", "reference_audio": reference(63.1)}) is None
    assert estimate_peak_gib({"mode": "cover", "reference_audio": reference(63.1)}) is None
    assert estimate_peak_gib({"mode": "transcribe", "reference_audio": "data:audio/wav;base64," + reference()}) == 18.0
    assert estimate_peak_gib({"mode": "transcribe", "reference_audio": reference(0)}) is None


@pytest.mark.parametrize(
    "payload",
    (
        {"mode": "remix"},
        {"mode": 7},
        {"style": 7},
        {"lyrics": 7},
        {"abc": 7},
        {"style": "x" * 4097},
        {"lyrics": "x" * 4097},
        {"abc": "X:1"},
        {"cfg_scale": 2.0},
        {"cfg_scale": "1"},
        {"cfg_scale": None},
        {"cfg_scale": True},
        {"duration": True},
        {"duration": "10"},
        {"duration": 0},
        {"duration": -1},
        {"duration": float("nan")},
        {"duration": float("inf")},
        {"duration": 124.1},
        {"loop_depth": 1},
        {"loop_depth": "2"},
        {"max_duration": 0},
        {"max_duration": 125},
        {"mode": "transcribe"},
        {"mode": "transcribe", "reference_audio": 7},
        {"mode": "transcribe", "reference_audio": ""},
        {"mode": "transcribe", "reference_audio": "bm90IGF1ZGlv"},
        {"mode": "cover"},
        {"mode": "cover", "reference_audio": "bm90IGF1ZGlv"},
    ),
)
def test_unmeasured_or_oversized_inputs_fail_closed(payload):
    assert estimate_peak_gib(payload) is None
