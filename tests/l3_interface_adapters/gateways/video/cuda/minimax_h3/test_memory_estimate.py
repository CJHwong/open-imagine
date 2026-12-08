"""The base H3 CUDA peak moves with the packed rows of the clip."""

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import estimate_peak_gib


def test_the_measured_ends_are_the_small_and_large_peaks():
    assert estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 124}) == 71.8
    assert estimate_peak_gib({"mode": "generate", "width": 1280, "height": 704, "num_frames": 124}) == 74.0


def test_a_longer_clip_moves_up_the_row_line():
    assert estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 345}) == 72.6


def test_pictures_add_rows_and_a_measured_term():
    assert (
        estimate_peak_gib(
            {
                "mode": "generate",
                "width": 512,
                "height": 288,
                "num_frames": 124,
                "pictures": [{"image": "a"}, {"image": "b"}],
            }
        )
        == 78.8
    )


def test_a_track_adds_its_measured_term():
    assert (
        estimate_peak_gib(
            {
                "mode": "generate",
                "width": 512,
                "height": 288,
                "num_frames": 124,
                "pictures": [{"image": "a"}],
                "audio": {"data": "wav"},
            }
        )
        == 76.3
    )


def test_a_plan_flag_counts_as_a_track():
    assert (
        estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 124, "has_audio": True})
        == 72.8
    )


def test_a_track_turns_its_keyframes_into_pictures():
    """The child runs the reference workflow for a track, where each keyframe is a picture."""
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}

    assert estimate_peak_gib({**payload, "references": [{"image": "a"}, {"image": "b"}]}) == 71.8
    assert (
        estimate_peak_gib({**payload, "references": [{"image": "a"}, {"image": "b"}], "audio": {"data": "wav"}}) == 79.8
    )


def test_a_smaller_clip_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "width": 256, "height": 256, "num_frames": 124}) == 71.8


def test_the_defaults_are_the_small_anchor():
    assert estimate_peak_gib({"mode": "generate"}) == 71.8


def test_edit_is_unmeasured_on_base_h3():
    assert estimate_peak_gib({"mode": "edit", "width": 512, "height": 288, "num_frames": 124}) is None


def test_a_shape_past_the_cap_fails_closed():
    assert estimate_peak_gib({"width": 1281, "height": 288, "num_frames": 124}) is None


def test_a_clip_shorter_than_the_latent_grid_fails_closed():
    assert estimate_peak_gib({"width": 512, "height": 288, "num_frames": 4}) is None


def test_too_many_pictures_or_stills_fail_closed():
    assert (
        estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "pictures": [{"image": "a"}] * 10}) is None
    )
    assert (
        estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "references": [{"image": "a"}] * 3}) is None
    )


def test_a_non_list_picture_field_fails_closed():
    assert estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "pictures": "a"}) is None
    assert estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "references": "a"}) is None


def test_an_invalid_dimension_fails_closed():
    assert estimate_peak_gib({"width": "wide", "height": 288, "num_frames": 124}) is None
    assert estimate_peak_gib({"width": 0, "height": 288, "num_frames": 124}) is None


def test_a_drive_track_costs_what_its_clip_costs_and_keeps_its_keyframes():
    """A drive track fills the target audio rows, and the child keeps its keyframes as keyframes."""
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}
    stills = {**payload, "references": [{"image": "a"}, {"image": "b"}]}
    drive = {"data": "wav", "role": "drive"}

    assert estimate_peak_gib({**payload, "audio": drive}) == estimate_peak_gib(payload)
    assert estimate_peak_gib({**stills, "audio": drive}) == estimate_peak_gib(stills)
    assert estimate_peak_gib({**stills, "audio": {"data": "wav", "role": "reference"}}) == 79.8


def test_a_plan_flag_with_the_drive_role_costs_what_its_clip_costs():
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}

    assert estimate_peak_gib({**payload, "has_audio": True, "audio_role": "drive"}) == estimate_peak_gib(payload)
    assert estimate_peak_gib({**payload, "has_audio": True, "audio_role": "reference"}) == 72.8


def test_the_measured_rows_stay_measured_figures():
    for payload in (
        {"width": 1280, "height": 704, "num_frames": 124},
        {"width": 512, "height": 288, "num_frames": 345},
        {"width": 512, "height": 288, "num_frames": 124, "pictures": [{"image": "a"}] * 2},
    ):
        assert not isinstance(estimate_peak_gib(payload), Bounded)


def test_a_clip_past_the_largest_measured_rows_is_a_bound():
    assert isinstance(estimate_peak_gib({"width": 1280, "height": 704, "num_frames": 141}), Bounded)
    assert isinstance(
        estimate_peak_gib({"width": 1280, "height": 704, "num_frames": 124, "references": [{"image": "a"}]}), Bounded
    )


def test_three_to_nine_pictures_are_a_bound():
    for count in (3, 9):
        payload = {"width": 512, "height": 288, "num_frames": 124, "pictures": [{"image": "a"}] * count}
        assert isinstance(estimate_peak_gib(payload), Bounded)
