"""The LTX-2.5 CUDA peak moves with the latent tokens of the clip."""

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
    assert estimate_peak_gib({"mode": "edit", "width": 768, "height": 448, "num_frames": 97}) == 91.0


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
