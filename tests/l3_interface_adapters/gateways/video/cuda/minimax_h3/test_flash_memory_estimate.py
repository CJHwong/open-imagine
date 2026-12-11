"""The H3 Flash CUDA peak moves with the packed rows of the clip."""

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.flash_memory_estimate import estimate_peak_gib


def test_the_measured_ends_are_the_small_and_large_peaks():
    assert estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 124}) == 50.5
    assert estimate_peak_gib({"mode": "generate", "width": 1280, "height": 704, "num_frames": 124}) == 58.5


def test_a_longer_clip_moves_up_the_row_line():
    assert estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 345}) == 53.2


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
        == 57.6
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
        == 55.0
    )


def test_a_track_turns_its_keyframes_into_pictures():
    """The child runs the reference workflow for a track, where each keyframe is a picture."""
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}
    keyframes = [{"image": "a"}, {"image": "b"}]

    assert estimate_peak_gib({**payload, "references": keyframes}) == 50.6
    assert estimate_peak_gib({**payload, "references": keyframes, "audio": {"data": "wav"}}) == 58.6
    assert estimate_peak_gib({**payload, "references": keyframes, "audio": {"data": "wav", "role": "drive"}}) == 50.6


def test_a_plan_flag_counts_as_a_track():
    assert (
        estimate_peak_gib({"mode": "generate", "width": 512, "height": 288, "num_frames": 124, "has_audio": True})
        == 51.5
    )


def test_a_smaller_clip_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "width": 256, "height": 256, "num_frames": 124}) == 50.5


def test_the_defaults_are_the_small_anchor():
    assert estimate_peak_gib({"mode": "generate"}) == 50.5


def test_an_edit_without_the_sources_size_is_a_bound_on_flash():
    figure = estimate_peak_gib({"mode": "edit", "width": 512, "height": 288, "num_frames": 124})

    assert isinstance(figure, Bounded) and figure == 62.2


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


def test_a_drive_track_costs_what_its_clip_costs():
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124, "pictures": [{"image": "a"}]}

    assert estimate_peak_gib({**payload, "audio": {"data": "wav", "role": "drive"}}) == estimate_peak_gib(payload)
    assert estimate_peak_gib({**payload, "audio": {"data": "wav", "role": "reference"}}) == 55.0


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
