"""Memory estimation and admission regression coverage, without engines."""

import pytest

from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5 import memory_estimate as ltx_memory
from tests.support.memory_estimates import admission_for as admission_for
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib
from tests.support.memory_estimates import json_list_reference as json_list_reference


@pytest.mark.parametrize(
    "changes",
    (
        {"mode": "edit"},
        {"audio": "reference"},
        {"has_audio": True},
        {"loras": [{"id": "lora"}]},
        {"reference_count": 1},
        {"references": [{"kind": "picture"}]},
        {"references": [{"kind": "keyframe"}] * 9},
        {"references": "keyframe"},
        {"references": ["keyframe"]},
        {"fast_mode": True},
        {"enhance": False},
        {"width": "bad"},
        {"height": 0},
        {"num_frames": 0},
        {"width": 1921},
        {"height": 1921},
        {"width": 1920, "height": 1089},
        {"num_frames": 122},
    ),
)
def test_ltx_fails_closed_for_unmeasured_modes_and_inputs(changes):
    request = {"width": 384, "height": 384, "num_frames": 25, **changes}
    assert estimate("video", "ltx_2_5", **request) is None


def test_ltx_estimates_its_largest_declared_clip():
    assert estimate("video", "ltx_2_5", width=1920, height=1088, num_frames=97) == 54.0


def test_ltx_fails_closed_when_token_shape_exceeds_the_measured_limit(monkeypatch):
    monkeypatch.setattr(ltx_memory, "tokens", lambda *args: ltx_memory.LTX_LARGE_TOKENS + 1)

    assert estimate("video", "ltx_2_5", width=384, height=384, num_frames=25) is None


@pytest.mark.parametrize(
    ("shape", "references", "measured"),
    (
        ((768, 448, 121), [], 24.0),
        ((768, 448, 97), [{"kind": "keyframe"}], 26.0),
        ((768, 768, 121), [], 15.36),
        ((768, 768, 97), [{"kind": "keyframe"}] * 8, 32.07),
        ((768, 768, 97), [{}], 16.64),
    ),
)
def test_ltx_covers_the_measured_five_second_and_keyframe_clips(shape, references, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames, references=references)

    assert peak is not None and peak > measured


def test_ltx_keyframes_stop_at_the_largest_shape_measured_with_them():
    keyframe = [{"kind": "keyframe"}]
    assert estimate("video", "ltx_2_5", width=768, height=768, num_frames=97, references=keyframe) is not None
    assert estimate("video", "ltx_2_5", width=768, height=768, num_frames=121, references=keyframe) is None
    plain = estimate("video", "ltx_2_5", width=768, height=448, num_frames=97)
    assert estimate("video", "ltx_2_5", width=768, height=448, num_frames=97, references=keyframe) == plain + 8.0
