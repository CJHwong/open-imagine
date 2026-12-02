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


def test_an_edit_without_a_known_effect_or_shape_fails_closed():
    request = {"mode": "edit", "adapter": "day-to-night", "width": 768, "height": 448, "num_frames": 97}
    assert estimate_peak_gib({**request, "adapter": "custom"}) is None
    assert estimate_peak_gib({**request, "adapter": None}) is None
    assert estimate_peak_gib({**request, "width": None}) is None
    assert estimate_peak_gib({**request, "width": 2048}) is None
    assert estimate_peak_gib({**request, "num_frames": 369}) is None
    assert estimate_peak_gib({"mode": "unsupported"}) is None


@pytest.mark.parametrize(
    "adapter,width,height,frames,measured,expected",
    [
        ("day-to-night", 768, 448, 97, 87.73, 91.4),
        ("water-simulation", 1280, 704, 97, 91.37, 95.7),
        ("clean-plate", 1024, 576, 49, 87.21, 91.2),
        ("deblur", 960, 544, 121, 92.07, 95.3),
        ("decompression", 960, 544, 121, 90.90, 94.8),
        ("restore", 960, 544, 97, 91.83, 95.4),
        ("upscale-2x", 768, 768, 49, 84.60, 91.2),
        ("layout-to-render", 1920, 1088, 65, 97.92, 101.4),
        # Portrait twins and a longer upscale, measured through the Studio on the same day.
        ("day-to-night", 448, 768, 97, 87.48, 91.4),
        ("water-simulation", 704, 1280, 97, 92.02, 95.7),
        ("clean-plate", 576, 1024, 49, 87.54, 91.2),
        ("deblur", 544, 960, 121, 89.15, 95.3),
        ("decompression", 544, 960, 121, 91.11, 94.8),
        ("restore", 544, 960, 97, 90.43, 95.4),
        ("upscale-2x", 768, 1280, 121, 93.15, 96.5),
    ],
)
def test_an_edit_bound_clears_its_measured_peak_by_the_margin(adapter, width, height, frames, measured, expected):
    request = {"mode": "edit", "adapter": adapter, "width": width, "height": height, "num_frames": frames}
    assert estimate_peak_gib(request) == expected
    assert expected - measured >= 3.2


def test_a_portrait_edit_takes_the_bound_of_its_landscape_twin():
    landscape = {"mode": "edit", "adapter": "water-simulation", "width": 1280, "height": 704, "num_frames": 97}
    portrait = {**landscape, "width": 704, "height": 1280}
    assert estimate_peak_gib(portrait) == estimate_peak_gib(landscape) == 95.7


def test_a_longer_edit_takes_a_higher_bound():
    request = {"mode": "edit", "adapter": "deblur", "width": 960, "height": 544, "num_frames": 121}
    short, long = estimate_peak_gib(request), estimate_peak_gib({**request, "num_frames": 241})
    assert short is not None and long is not None and long > short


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
