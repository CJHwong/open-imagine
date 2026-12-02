"""The LTX-2.5 CUDA peak moves with the latent tokens of the clip."""

import pytest

from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.memory_estimate import estimate_peak_gib


def test_the_measured_ends_are_the_small_and_large_peaks():
    assert estimate_peak_gib({"mode": "generate", "width": 384, "height": 384, "num_frames": 25}) == 84.0
    assert estimate_peak_gib({"mode": "generate", "width": 1920, "height": 1088, "num_frames": 121}) == 97.0


def test_a_clip_between_the_ends_is_a_straight_line():
    assert estimate_peak_gib({"mode": "generate", "width": 768, "height": 768, "num_frames": 121}) == 89.5


def test_a_clip_below_the_small_anchor_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "width": 320, "height": 320, "num_frames": 25}) == 84.0


def test_the_line_continues_past_the_largest_measured_clip():
    assert estimate_peak_gib({"mode": "generate", "width": 1920, "height": 1088, "num_frames": 361}) == 116.6


def test_the_defaults_are_the_small_anchor():
    assert estimate_peak_gib({"mode": "generate"}) == 84.0


def test_edit_is_unmeasured_on_cuda():
    assert estimate_peak_gib({"mode": "edit", "width": 768, "height": 768, "num_frames": 97}) is None
    assert estimate_peak_gib({"mode": "edit", "width": 448, "height": 768, "num_frames": 97}) is None
    assert estimate_peak_gib({"mode": "unsupported"}) is None


def test_measured_day_to_night_edit_has_a_memory_estimate():
    request = {"mode": "edit", "adapter": "day-to-night", "width": 768, "height": 448, "num_frames": 97}
    assert estimate_peak_gib(request) == 91.0
    assert estimate_peak_gib({**request, "adapter": "deblur"}) is None
    assert estimate_peak_gib({**request, "adapter": None}) is None


@pytest.mark.parametrize(
    "adapter,width,height,frames,expected",
    [
        ("water-simulation", 1280, 704, 97, 95.0),
        ("clean-plate", 1024, 576, 49, 91.0),
        ("deblur", 960, 544, 121, 96.0),
        ("decompression", 960, 544, 121, 94.5),
        ("restore", 960, 544, 97, 95.5),
        ("upscale-2x", 768, 768, 49, 88.0),
        ("layout-to-render", 1920, 1088, 65, 101.5),
    ],
)
def test_measured_edit_effect_has_its_own_peak(adapter, width, height, frames, expected):
    request = {"mode": "edit", "adapter": adapter, "width": width, "height": height, "num_frames": frames}
    assert estimate_peak_gib(request) == expected
    assert estimate_peak_gib({**request, "num_frames": frames + 8}) is None


def test_a_shape_past_the_cap_fails_closed():
    assert estimate_peak_gib({"width": 1921, "height": 1088, "num_frames": 121}) is None
    assert estimate_peak_gib({"width": 1920, "height": 1089, "num_frames": 121}) is None
    assert estimate_peak_gib({"width": 1920, "height": 1200, "num_frames": 121}) is None


def test_a_frame_count_outside_the_pipeline_grid_fails_closed():
    assert estimate_peak_gib({"width": 768, "height": 768, "num_frames": 8}) is None
    assert estimate_peak_gib({"width": 768, "height": 768, "num_frames": 362}) is None


def test_an_invalid_dimension_fails_closed():
    assert estimate_peak_gib({"width": "wide", "height": 768, "num_frames": 121}) is None
    assert estimate_peak_gib({"width": 0, "height": 768, "num_frames": 121}) is None
