"""The base H3 CUDA peak moves with the packed rows of the clip."""

import itertools
import math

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


def test_an_edit_without_the_sources_size_is_a_bound_on_base_h3():
    figure = estimate_peak_gib({"mode": "edit", "width": 512, "height": 288, "num_frames": 124})

    assert isinstance(figure, Bounded) and figure == 77.2


def test_a_shape_past_the_cap_fails_closed():
    assert estimate_peak_gib({"width": 1281, "height": 288, "num_frames": 124}) is None


def test_a_clip_shorter_than_the_latent_grid_fails_closed():
    assert estimate_peak_gib({"width": 512, "height": 288, "num_frames": 4}) is None


def test_too_many_pictures_or_stills_fail_closed():
    assert (
        estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "pictures": [{"image": "a"}] * 10}) is None
    )
    assert (
        estimate_peak_gib({"width": 512, "height": 288, "num_frames": 124, "references": [{"image": "a"}] * 4}) is None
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


# -- typed references and the modes with a source ---------------------------------------------

from dataclasses import replace  # noqa: E402

import pytest  # noqa: E402

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import (  # noqa: E402
    flash_memory_estimate,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import (  # noqa: E402
    BASE_FIT,
    estimate_with,
    generate_cost,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine  # noqa: E402
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import request_media  # noqa: E402


class EveryRowMeasured(PeakLine):
    """A line that reads every row it covers as measured, so a test sees only the estimator's
    own bound: the one an unknown size or length adds."""

    def at(self, rows):
        figure = super().at(rows)
        return None if figure is None else float(figure)


CLIP = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}
# Above the text line's 71.8 to 74.0, so the floor at the text figure never decides here.
LINE = EveryRowMeasured(((1, 80.0), (200_000, 100.0)))


@pytest.mark.parametrize("count", (1, 2, 3, 9))
def test_a_typed_picture_costs_what_a_picture_in_the_older_field_costs(count):
    typed = estimate_peak_gib({**CLIP, "references": [{"kind": "picture", "data": "a"}] * count})
    legacy = estimate_peak_gib({**CLIP, "pictures": [{"image": "a"}] * count})

    assert typed == legacy and type(typed) is type(legacy)


def test_keyframes_beside_typed_pictures_count_apart():
    # Two keyframes and one picture: the line's rows hold three stills, and the picture adds its term.
    payload = {**CLIP, "references": [{"frame_index": 0}, {"frame_index": 9}, {"kind": "picture", "data": "a"}]}

    assert estimate_peak_gib(payload) == 75.3


def spark_clip(seconds):
    return {"kind": "video", "data": "c", "width": 1920, "height": 1080, "seconds": seconds, "with_sound": True}


SPARK_PICTURE = {"kind": "picture", "image": "p", "width": 1024, "height": 576}
# The Spark est rows (gpu-requests-est.md): the bodies as spark-ops sent them, with the facts the
# run decodes.
SPARK_ROWS = {
    "C4": (512, 288, [SPARK_PICTURE, {"kind": "audio", "data": "s", "seconds": 5.0}]),
    "C1": (512, 288, [spark_clip(3.0)]),
    "C2": (1280, 704, [spark_clip(124 / 24)]),
    "C5": (1280, 704, [spark_clip(124 / 24), *[SPARK_PICTURE] * 9]),
}
# C3, the long clip at the large size: 1280 x 704 x 345 from C2's clip at 14.40 s, on 1e03b4e7.
C3 = {"mode": "generate", "width": 1280, "height": 704, "num_frames": 345, "references": [spark_clip(14.40)]}


@pytest.mark.parametrize(
    ("estimate", "figures"),
    (
        # C4 reads the measured text figure of its picture (the text line plus 3.5 GiB), above
        # its own 72.3 on base: see the floor in `estimate_with`. C5 reads its own measurement:
        # the text figure of nine pictures is past the large text run, an inference, and an
        # inference never overrides a measured row.
        (estimate_peak_gib, {"C4": 75.3, "C1": 72.3, "C2": 76.8, "C5": 84.1}),
        (flash_memory_estimate.estimate_peak_gib, {"C4": 72.0, "C1": 68.7, "C2": 78.6, "C5": 86.6}),
    ),
    ids=("base", "flash"),
)
def test_each_measured_spark_media_row_reads_its_figure(estimate, figures):
    for name, (width, height, references) in SPARK_ROWS.items():
        payload = {"mode": "generate", "width": width, "height": height, "num_frames": 124, "references": references}
        assert estimate(payload) == pytest.approx(figures[name]), name


def test_c3_reads_its_own_point_as_measured():
    """C3 read None before it ran: 108908 rows was past the last media point, 47644."""
    for estimate, point in ((estimate_peak_gib, 107.4), (flash_memory_estimate.estimate_peak_gib, 106.6)):
        figure = estimate(C3)
        assert figure == point and type(figure) is float, estimate.__module__


@pytest.mark.parametrize(
    ("estimate", "alone"),
    ((estimate_peak_gib, 75.3), (flash_memory_estimate.estimate_peak_gib, 72.0)),
    ids=("base", "flash"),
)
def test_a_picture_and_a_clip_never_read_under_the_picture_alone(estimate, alone):
    """On base the measured media line reads 72.39 here, under the text line's 75.3 for the
    picture alone, because the picture term covers a cold load. Admission never reads less for
    a request that holds more."""
    picture = {**CLIP, "num_frames": 73, "references": [{"kind": "picture"}]}
    with_clip = {**picture, "references": [{"kind": "picture"}, {"kind": "video", "data": "c"}]}

    assert estimate(picture) == alone
    assert estimate(with_clip) == alone


TINY_CLIP = {"kind": "video", "data": "c", "width": 64, "height": 64, "seconds": 0.5}


def test_a_floored_figure_stays_bounded_when_the_media_figure_was():
    """The media line infers 72.48 for a clip of unknown length, and the picture's measured 75.3
    wins. The figure is still an inference, so admission must not call it measured."""
    picture = {**CLIP, "references": [{"kind": "picture"}]}
    with_clip = {**picture, "references": [{"kind": "picture"}, {"kind": "video", "data": "c"}]}

    figure = estimate_peak_gib(with_clip)

    assert not isinstance(estimate_peak_gib(picture), Bounded)
    assert figure == 75.3 and isinstance(figure, Bounded)


@pytest.mark.parametrize(
    "estimate", (estimate_peak_gib, flash_memory_estimate.estimate_peak_gib), ids=("base", "flash")
)
@pytest.mark.parametrize("count", (10, 20))
def test_a_clip_with_more_pictures_than_the_model_takes_names_no_figure(estimate, count):
    payload = {**CLIP, "references": [TINY_CLIP, *[{"kind": "picture"}] * count]}

    assert estimate(payload) is None


def test_the_floor_is_the_request_without_its_track_as_well():
    """A reference track adds 1.0 GiB to the text figure, 76.3 against 75.3. The floor is the
    request's pictures and keyframes alone, so the track cannot raise it."""
    payload = {
        **CLIP,
        "references": [{"kind": "picture"}, TINY_CLIP],
        "audio": {"data": "t", "role": "reference", "seconds": 0.5},
    }

    assert estimate_peak_gib(payload) == 75.3


def test_a_media_figure_stays_none_past_the_measured_line_whatever_the_text_figure():
    """C3 is the last media point; its clip with nine pictures runs past it, where the pictures'
    text figure stays a floor of nothing."""
    past = {**C3, "references": [spark_clip(14.4), *[SPARK_PICTURE] * 9]}

    assert estimate_peak_gib(past) is None
    assert flash_memory_estimate.estimate_peak_gib(past) is None


def test_a_clip_reads_its_own_line_once_one_is_measured_on_the_configured_edge():
    fit = replace(BASE_FIT, media=LINE)
    sized = {"kind": "video", "data": "c", "width": 1920, "height": 1080, "seconds": 3.0, "with_sound": True}

    unknown = estimate_with(fit, {**CLIP, "references": [{"kind": "video", "data": "c"}]}, 288)
    known = estimate_with(fit, {**CLIP, "references": [sized]}, 288)
    wider = estimate_with(fit, {**CLIP, "references": [sized]}, 448)
    media = request_media({"references": [sized]}, "reference")
    assert media is not None

    assert isinstance(unknown, Bounded) and not isinstance(known, Bounded)
    assert known == pytest.approx(LINE.at(generate_cost(512, 288, 124, media, 288).rows))
    assert known is not None and wider is not None and known < wider


def source(width, height, frames):
    return {"source_width": width, "source_height": height, "source_frames": frames}


# The Spark calibration of 2026-12-10, as the plan's decoded facts name each run.
CALIBRATION = (
    ({"mode": "extend", "num_frames": 124}, (512, 288, 49), 72.3),
    ({"mode": "extend", "num_frames": 124}, (512, 288, 145), 72.3),
    ({"mode": "extend", "num_frames": 124}, (1280, 704, 49), 78.3),
    ({"mode": "extend", "num_frames": 124}, (1280, 704, 145), 78.3),
    ({"mode": "extend", "num_frames": 328}, (1280, 704, 145), 102.3),
    ({"mode": "video_to_audio"}, (512, 288, 124), 72.3),
    ({"mode": "video_to_audio"}, (512, 288, 345), 72.3),
    ({"mode": "video_to_audio"}, (1280, 704, 124), 74.9),
)


def edit_with(pictures):
    """The est rows' edit: a 1280 x 704 x 124 target from a 1280 x 704 x 124 source with pictures."""
    picture = {"kind": "picture", "image": "p", "width": 1280, "height": 704}
    target = {"mode": "edit", "width": 1280, "height": 704, "num_frames": 124, "references": [picture] * pictures}
    return {**target, **source(1280, 704, 124)}


# The Spark est rows of 2026-12-11 on main b660e3ef: the request, and the base and Flash points.
# None is a model that did not run that row.
EST_ROWS = {
    "v2a 512 src124": ({"mode": "video_to_audio", **source(512, 288, 124)}, 72.3, 71.1),
    "v2a 512 src345": ({"mode": "video_to_audio", **source(512, 288, 345)}, None, 72.1),
    "v2a 1280 src124": ({"mode": "video_to_audio", **source(1280, 704, 124)}, None, 72.6),
    "v2a 1280 src345": ({"mode": "video_to_audio", **source(1280, 704, 345)}, 92.0, 82.0),
    "C6 v2a 1152x896 src345": ({"mode": "video_to_audio", **source(1152, 896, 345)}, 97.2, None),
    "extend 512 src49": ({"mode": "extend", "num_frames": 124, **source(512, 288, 49)}, None, 68.5),
    "extend 512 src145": ({"mode": "extend", "num_frames": 124, **source(512, 288, 145)}, None, 68.5),
    "extend 1280 src49": ({"mode": "extend", "num_frames": 124, **source(1280, 704, 49)}, None, 80.5),
    "extend 1280 src145": ({"mode": "extend", "num_frames": 124, **source(1280, 704, 145)}, None, 80.5),
    "extend 1280 src145 new328": ({"mode": "extend", "num_frames": 328, **source(1280, 704, 145)}, None, 101.1),
    "edit 1 picture": (edit_with(1), 77.2, 80.2),
    "edit 9 pictures": (edit_with(9), 83.5, 85.1),
}


@pytest.mark.parametrize(
    ("estimate", "floor"),
    ((estimate_peak_gib, 103.4), (flash_memory_estimate.estimate_peak_gib, 100.4)),
    ids=("base", "flash"),
)
def test_an_edit_never_reads_under_the_generate_of_its_pictures(estimate, floor):
    """The edit line's first point is a 1280 x 704 edit with one picture, so a 512 x 288 edit with
    nine read that point, 77.2 on base, under the 103.4 the same nine pictures read in a Generate."""
    picture = {"kind": "picture", "image": "p", "width": 1280, "height": 704}
    edit = {"mode": "edit", "width": 512, "height": 288, "num_frames": 124, "references": [picture] * 9}
    generate = {**edit, "mode": "generate"}

    figure = estimate({**edit, **source(512, 288, 124)})

    assert figure == floor == estimate(generate) and isinstance(figure, Bounded)


@pytest.mark.parametrize("name", EST_ROWS)
def test_each_est_row_reads_its_own_point_as_measured(name):
    request_, base, flash = EST_ROWS[name]

    for model, point in ((estimate_peak_gib, base), (flash_memory_estimate.estimate_peak_gib, flash)):
        if point is None:
            continue
        figure = model(request_)
        assert figure == point and type(figure) is float, (model.__module__, figure)


@pytest.mark.parametrize(("request_", "clip", "point"), CALIBRATION)
def test_each_calibration_run_reads_its_own_point_as_measured(request_, clip, point):
    figure = estimate_peak_gib({**request_, **source(*clip)})

    assert figure == point and type(figure) is float


def test_a_source_run_between_calibration_runs_is_a_bound_and_past_them_names_none():
    between = estimate_peak_gib({"mode": "extend", "num_frames": 200, **source(1024, 576, 145)})
    under = estimate_peak_gib({"mode": "video_to_audio", **source(256, 256, 73)})
    past = flash_memory_estimate.estimate_peak_gib({"mode": "video_to_audio", **source(1152, 896, 345)})
    unknown = estimate_peak_gib({"mode": "extend", "num_frames": 124})

    assert isinstance(between, Bounded) and 72.3 < between < 102.3
    assert isinstance(under, Bounded) and under == 72.3
    # Flash ran no video to audio of 1152 x 896, so the largest source names no figure there.
    assert past is None
    assert flash_memory_estimate.estimate_peak_gib({"mode": "video_to_audio"}) is None
    # On base H3, C6 measured the largest canvas at the longest length: an unknown source reads it.
    unknown_score = estimate_peak_gib({"mode": "video_to_audio"})
    assert isinstance(unknown_score, Bounded) and unknown_score == 97.2
    # Without the source's size the run takes the largest canvas, 1152 x 896, and is a bound.
    largest = estimate_peak_gib({"mode": "extend", "num_frames": 124, **source(1152, 896, 145)})
    assert isinstance(unknown, Bounded) and unknown == largest and unknown > 78.3


@pytest.mark.parametrize("mode", ("edit", "extend", "video_to_audio"))
def test_a_source_mode_reads_its_line_and_is_a_bound_without_the_sources_size(mode):
    fit = replace(BASE_FIT, edit=LINE, extend=LINE, score=LINE)
    payload = {**CLIP, "mode": mode, "source": {"data": "AAAA"}}
    sized = {**payload, "source_width": 512, "source_height": 288, "source_frames": 124}

    unknown = estimate_with(fit, payload, 288)
    known = estimate_with(fit, sized, 288)
    assert isinstance(unknown, Bounded) and not isinstance(known, Bounded)
    assert known is not None and known < unknown


def test_an_edit_with_a_lora_or_an_extend_without_a_length_names_no_figure():
    fit = replace(BASE_FIT, edit=LINE, extend=LINE)

    assert estimate_with(fit, {**CLIP, "mode": "edit", "loras": [{"id": "remake"}]}, 288) is None
    assert estimate_with(fit, {"mode": "extend"}, 288) is None
    assert estimate_with(fit, {**CLIP, "mode": "remix"}, 288) is None
    assert estimate_with(fit, {**CLIP, "references": [{"kind": "smell"}]}, 288) is None


@pytest.mark.parametrize("mode", ("edit", "extend", "video_to_audio", "generate"))
def test_a_mode_whose_line_is_unset_names_no_figure(mode):
    """Every mode on both CUDA models has a measured line now; a fit without one stays unmeasured."""
    fit = replace(BASE_FIT, edit=None, extend=None, score=None, media=None)
    references = [{"kind": "video", "data": "c", "width": 512, "height": 288, "seconds": 3.0}]
    payload = {**CLIP, "mode": mode, "num_frames": 124, "references": references, **source(512, 288, 124)}

    assert estimate_with(fit, payload, 288) is None


def test_a_source_run_past_its_line_names_no_figure():
    fit = replace(BASE_FIT, score=PeakLine(((1, 70.0),)))

    assert estimate_with(fit, {"mode": "video_to_audio"}, 288) is None


def accepted_canvases():
    """Every source canvas the child reads a source on: `source_canvas` keeps a source on the grid
    within the longest side and MOST_PIXELS, either way round."""
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES, MOST_PIXELS

    sides = range(CAPABILITIES.min_dimension, CAPABILITIES.max_dimension + 1, CAPABILITIES.dimension_step)
    return [(wide, tall) for wide in sides for tall in sides if wide * tall <= MOST_PIXELS]


SOURCE_PLANS = (
    *({"mode": "extend", "num_frames": frames} for frames in (73, 124, 200, 328)),
    *({"mode": "video_to_audio", "source_frames": frames} for frames in (73, 124, 200, 345)),
    {"mode": "video_to_audio"},
)


@pytest.mark.parametrize("plan", SOURCE_PLANS, ids=lambda plan: "-".join(str(value) for value in plan.values()))
def test_a_source_plan_without_the_sources_size_never_reads_under_any_size_it_may_have(plan):
    """A plan that admits a run the decoded size then refuses is a lie the user pays for: the plan
    reads None where any size reads None, and otherwise at least what every size reads."""
    planned = estimate_peak_gib(plan)

    for width, height in accepted_canvases():
        decoded = estimate_peak_gib({**plan, "source_width": width, "source_height": height})
        if decoded is None:
            assert planned is None, (width, height)
        else:
            assert planned is None or planned >= decoded, (width, height)


def test_the_largest_source_canvas_is_the_one_with_the_most_cells_not_the_widest():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import LARGEST

    assert LARGEST == (1152, 896)
    assert max((wide // 32) * (tall // 32) for wide, tall in accepted_canvases()) == 36 * 28


RAW_SOURCES = ((1920, 1080), (3840, 2160), (1080, 1920), (2560, 1440), (1280, 800), (2000, 500))


@pytest.mark.parametrize("plan", SOURCE_PLANS[:2] + SOURCE_PLANS[4:6], ids=("ext73", "ext124", "v2a73", "v2a124"))
@pytest.mark.parametrize("size", ((1920, 1080), (3840, 2160)))
def test_a_large_source_reads_the_canvas_the_child_reads_it_on_not_none(plan, size):
    """The decoded facts carry the source's own size, and the child scales a 1080p or a 4K source
    onto 1280 x 720 before it encodes. Read as its own size, the run named no figure and went
    unchecked at Run."""
    decoded = estimate_peak_gib({**plan, "source_width": size[0], "source_height": size[1]})
    canvas = estimate_peak_gib({**plan, "source_width": 1280, "source_height": 720})

    assert canvas is not None and decoded is not None and decoded == canvas
    planned = estimate_peak_gib(plan)
    assert planned is None or planned >= decoded


@pytest.mark.parametrize("plan", SOURCE_PLANS, ids=lambda plan: "-".join(str(value) for value in plan.values()))
def test_a_source_plan_never_reads_under_a_raw_source_of_any_common_size(plan):
    planned = estimate_peak_gib(plan)
    for width, height in RAW_SOURCES:
        decoded = estimate_peak_gib({**plan, "source_width": width, "source_height": height})
        if decoded is None:
            assert planned is None, (width, height)
        else:
            assert planned is None or planned >= decoded, (width, height)


def test_a_source_too_small_for_the_run_is_priced_on_its_own_size():
    assert estimate_peak_gib({"mode": "extend", "num_frames": 73, "source_width": 100, "source_height": 100}) == 72.3


@pytest.mark.parametrize(
    ("estimate", "measured"),
    ((estimate_peak_gib, 84.1), (flash_memory_estimate.estimate_peak_gib, 86.6)),
    ids=("base", "flash"),
)
def test_c5_reads_its_own_measurement_over_the_inferred_text_figure(estimate, measured):
    """Without its clip, C5's nine pictures read 106.1 on base and 92.3 on Flash, a Bounded
    figure past the large text run. The run itself measured 84.1 and 68.6."""
    width, height, references = SPARK_ROWS["C5"]
    payload = {"mode": "generate", "width": width, "height": height, "num_frames": 124, "references": references}
    pictures = {**payload, "references": [entry for entry in references if entry["kind"] == "picture"]}

    assert isinstance(estimate(pictures), Bounded)
    assert estimate(payload) == measured and not isinstance(estimate(payload), Bounded)


@pytest.mark.parametrize("estimate", (estimate_peak_gib, flash_memory_estimate.estimate_peak_gib))
def test_three_keyframes_have_a_bound_with_or_without_a_guide(estimate):
    keyframes = [{"kind": "keyframe", "frame_index": frame} for frame in (0, 159, 293)]
    guide = {"kind": "video", "width": 640, "height": 352, "seconds": 12.25, "with_sound": False}
    payload = {"width": 1024, "height": 576, "num_frames": 294}
    refs = [*keyframes, *[SPARK_PICTURE] * 5, guide]

    assert isinstance(estimate({**CLIP, "references": [{"frame_index": i} for i in (0, 40, 80)]}), Bounded)
    figure = estimate({**payload, "references": refs})
    assert isinstance(figure, Bounded)
    assert figure >= estimate({**payload, "references": refs[1:]})
    assert estimate({**payload, "references": [*refs, {"frame_index": 90}]}) is None


def test_third_keyframe_cannot_lower_the_flash_estimate_across_a_dip_in_the_media_line():
    guide = {"kind": "video", "width": 512, "height": 288, "seconds": 3.75, "with_sound": False}
    pair = [{"frame_index": 0}, {"frame_index": 89}]
    payload = {**CLIP, "num_frames": 90}
    estimate = flash_memory_estimate.estimate_peak_gib

    before = estimate({**payload, "references": [*pair, guide]})
    after = estimate({**payload, "references": [*pair, {"frame_index": 45}, guide]})
    assert isinstance(before, Bounded) and isinstance(after, Bounded)
    assert after >= before


def test_three_keyframes_cannot_turn_an_inferred_media_peak_into_a_measurement():
    fit = replace(BASE_FIT, media=LINE)
    refs = [{"frame_index": i} for i in (0, 40, 80)]
    assert isinstance(estimate_with(fit, {**CLIP, "references": [*refs, TINY_CLIP]}, 288), Bounded)
    assert estimate_peak_gib({**C3, "references": [*refs, spark_clip(14.4)]}) is None


def block_b_clip(sound=False):
    return {"kind": "video", "data": "c", "width": 512, "height": 288, "seconds": 3.0, "with_sound": sound}


BLOCK_B_PICTURE = {"kind": "picture", "image": "p", "width": 512, "height": 512}


def block_b_sound(seconds):
    return {"kind": "audio", "data": "s", "seconds": seconds}


# Spark block B and L1 (pr-cuda.md), 512 x 288: the frames, the references, and the base and Flash
# points.
BLOCK_B = {
    "B1": (73, [block_b_clip()], 72.3, 68.5),
    "B2": (73, [block_b_clip()] * 2, 72.3, 68.5),
    "B3": (73, [block_b_clip()] * 3, 72.3, 70.0),
    "B4": (124, [BLOCK_B_PICTURE, block_b_sound(6.0), block_b_sound(6.0)], 72.3, 68.5),
    "B5": (124, [BLOCK_B_PICTURE, block_b_sound(6.0), block_b_sound(6.0), block_b_sound(5.0)], 72.3, 68.5),
    "B6": (124, [block_b_clip(True), block_b_sound(6.0), block_b_sound(5.0), BLOCK_B_PICTURE], 72.3, 68.7),
    # L1, the long clip: 1320 x 400 for the full 345 frames, silent, on h3c/cuda 1e03b4e7.
    "L1": (
        345,
        [{"kind": "video", "data": "c", "width": 1320, "height": 400, "seconds": 345 / 24, "with_sound": False}],
        72.5,
        74.7,
    ),
}


@pytest.mark.parametrize("name", BLOCK_B)
def test_each_block_b_and_l1_row_reads_at_least_its_measured_point(name):
    """Flash B3 read 51.73 on the line before block B, under the 52.0 it measured."""
    frames, references, base, flash = BLOCK_B[name]
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": frames, "references": references}

    base_figure = estimate_peak_gib(payload)
    flash_figure = flash_memory_estimate.estimate_peak_gib(payload)

    assert base_figure is not None and base_figure >= base
    assert flash_figure is not None and flash_figure >= flash


def painted(*frames: int, width: int = 832, height: int = 480) -> list[dict]:
    """Painted frames as the Run check reads them: each keyframe's size from its header."""
    return [{"kind": "keyframe", "frame_index": frame, "width": width, "height": height} for frame in frames]


# R12 and R14 as the Run check reads them: both remade the same 832 x 480, 226-frame source.
SOURCE = {"source_width": 832, "source_height": 480, "source_frames": 226}
REMAKE = {
    "mode": "edit",
    "width": 832,
    "height": 480,
    "num_frames": 226,
    "loras": [{"id": "remake"}],
    **SOURCE,
    "references": painted(12, 184),
}
R14 = {**REMAKE, "width": 1280, "height": 704, "num_frames": 124, "references": painted(12)}


def remake_rows(payload: dict) -> int:
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_cost

    cost = remake_cost(payload, payload["width"], payload["height"], payload["num_frames"])
    assert cost is not None
    return cost.rows


def test_each_remake_run_reads_its_own_point_as_measured_at_its_own_rows():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    # R12, 26 x 15 = 390 cells: 67 latent frames of target, 754 sound rows, 2 keyframes, 2
    # pictures with their vision tokens, and the source's 67 latent frames and 10 vision blocks.
    assert remake_rows(REMAKE) == 67 * 390 + 754 + 2 * 390 + 2 * 2 * 390 + 67 * 390 + 10 * 390 == 59_254
    # R14, 40 x 22 = 880 cells: 37 latent frames, 414 sound rows, 1 keyframe; the painted frame
    # and the source keep their 832 x 480 shape on the 704 edge, 38 x 22 = 836 cells, and the
    # source is cut to the 124 frames made: 37 latent frames and 6 vision blocks.
    assert remake_rows(R14) == 37 * 880 + 414 + 880 + 2 * 836 + 37 * 836 + 6 * 836 == 71_474
    for payload, peak in ((REMAKE, 111.4), (R14, 117.1)):
        figure = remake_peak_gib(payload)
        assert figure == peak and type(figure) is float


def test_a_remake_source_keeps_the_canvas_of_the_clip_it_makes():
    # A 2:1 source on R14's 704 edge: 42 x 21 cells within 1280 x 704, not diffusers' 41 x 21.
    wide = {**R14, "source_width": 1408, "source_height": 704}
    assert remake_rows(wide) - remake_rows(R14) == (37 + 6) * (42 * 21 - 836)
    unknown = {key: value for key, value in R14.items() if key not in SOURCE}
    assert remake_rows(unknown) - remake_rows(R14) == (37 + 6) * (912 - 836)


def test_a_remake_smaller_than_r12_reads_its_figure_as_a_bound():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    figure = remake_peak_gib({**REMAKE, "num_frames": 124})
    assert isinstance(figure, Bounded) and figure == 111.4


def test_each_painted_frame_adds_its_rows_to_a_remake():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    clip = {**REMAKE, "width": 1024, "height": 576, "num_frames": 175}
    frames = [painted(*range(count), width=1024, height=576) for count in range(4)]
    rows = [remake_rows({**clip, "references": references}) for references in frames]
    # A keyframe, a picture and its vision tokens: 3 x 32 x 18 rows each.
    assert [later - earlier for earlier, later in itertools.pairwise(rows)] == [3 * 576] * 3
    figures = [remake_peak_gib({**clip, "references": references}) for references in frames]
    readable = [figure for figure in figures if figure is not None]
    assert len(readable) == 4 and readable == sorted(set(readable))


def test_a_size_the_payload_does_not_name_takes_the_most_it_can_be_as_a_bound():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    unsized = {**REMAKE, "references": [{"kind": "keyframe", "frame_index": 12}, *painted(184)]}
    unknown_source = {key: value for key, value in REMAKE.items() if key not in SOURCE}
    for payload in (unsized, unknown_source):
        figure = remake_peak_gib(payload)
        assert isinstance(figure, Bounded) and figure > 111.4
        assert remake_rows(payload) > remake_rows(REMAKE)


def test_a_remake_between_or_past_the_two_runs_reads_their_line_as_a_bound():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    slope = (117.1 - 111.4) / (71_474 - 59_254)
    # 1024 x 576 sources, 32 x 18 = 576 cells, with no painted frame. 175 frames: 52 latent
    # frames of target and of source, 584 sound rows and 8 vision blocks, between the runs. 226
    # frames: 67 latent frames, 754 sound rows and 10 vision blocks, past R14.
    sized = {**REMAKE, "width": 1024, "height": 576, "source_width": 1024, "source_height": 576, "references": []}
    between = remake_peak_gib({**sized, "num_frames": 175, "source_frames": 175})
    past = remake_peak_gib(sized)
    assert isinstance(between, Bounded) and 111.4 < between < 117.1
    assert between == math.ceil((111.4 + slope * (2 * 52 * 576 + 584 + 8 * 576 - 59_254)) * 10) / 10
    assert (
        isinstance(past, Bounded)
        and past == math.ceil((111.4 + slope * (2 * 67 * 576 + 754 + 10 * 576 - 59_254)) * 10) / 10
    )


def test_a_remake_the_estimate_cannot_read_has_no_figure():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_peak_gib

    assert remake_peak_gib({**REMAKE, "width": "wide"}) is None
    assert remake_peak_gib({**REMAKE, "num_frames": 4}) is None
    assert remake_peak_gib({**REMAKE, "width": 1408}) is None
    assert remake_peak_gib({**REMAKE, "references": "a"}) is None
    assert remake_peak_gib({**REMAKE, "references": ["a"]}) is None


def test_an_edit_that_picks_a_remake_table_takes_the_remake_figure():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import estimator_with_remake

    estimate = estimator_with_remake(frozenset({"remake"}))
    assert estimate(REMAKE) == 111.4
    assert estimate({**REMAKE, "loras": '[{"id": "remake", "strength": 1.0}]'}) == 111.4
    # Another pick, no pick and an unreadable pick keep the base figure. The base edit line names
    # none for an edit with a LoRA, and its own figure for a plain edit.
    assert estimate({**REMAKE, "loras": [{"id": "old_film"}]}) is None
    assert estimate({**REMAKE, "loras": []}) == estimate_peak_gib({**REMAKE, "loras": []}) == 77.2
    assert estimate({**REMAKE, "loras": "not json"}) is None
    assert estimate({**REMAKE, "loras": [{"id": "remake"}, "remake"]}) is None
    # A generate never runs on FL2VA.
    generate = {**REMAKE, "mode": "generate", "num_frames": 124, "width": 512, "height": 288}
    assert estimate(generate) == 71.8
    assert estimator_with_remake(frozenset())(REMAKE) is None


def test_the_remake_wrapper_reads_every_other_run_on_the_configured_edge(monkeypatch):
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import memory_estimate

    seen = []
    monkeypatch.setattr(memory_estimate, "estimate_with", lambda fit, payload, edge: seen.append(edge))
    estimate = memory_estimate.estimator_with_remake(frozenset({"remake"}), 448)

    estimate({"mode": "generate"})
    estimate({**REMAKE, "loras": [{"id": "old_film"}]})
    assert estimate(REMAKE) == 111.4

    assert seen == [448, 448]


@pytest.mark.parametrize(
    "payload",
    (
        {**REMAKE, "mode": "generate"},
        {**REMAKE, "loras": []},
        {**REMAKE, "loras": [{"id": "other"}]},
        {**REMAKE, "loras": "remake"},
    ),
)
def test_the_remake_ceiling_reads_only_an_edit_that_picks_a_remake_table(payload):
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_ceiling

    assert remake_ceiling(frozenset({"remake"}))(payload) is None


def unsized(width: int, height: int, frames: int, count: int) -> dict:
    """A Remake as it is sent: no source size, and painted frames without their size."""
    references = [{"kind": "keyframe", "frame_index": frame} for frame in range(count)]
    return {**REMAKE, "width": width, "height": height, "num_frames": frames, "references": references}


def test_the_remake_floor_reads_what_a_request_does_not_name_at_its_fewest_rows():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import (
        remake_floor_gib,
        remake_peak_gib,
    )

    request = {key: value for key, value in unsized(1280, 704, 243, 0).items() if key not in SOURCE}
    # 72 latent frames of 880 cells and 810 sound rows, then a 22 x 22 source cut to 22 frames:
    # 7 latent frames and 1 vision block.
    square = {**request, "source_width": 704, "source_height": 704, "source_frames": 2}
    assert remake_rows(square) == 72 * 880 + 810 + 7 * 484 + 484
    assert remake_floor_gib(request) == remake_peak_gib(square) == 115.5
    # A painted frame without its size is a square on the short edge; a sized one keeps its size.
    painted_square = {**square, "references": painted(12, width=704, height=704)}
    assert remake_floor_gib({**request, "references": [{"kind": "keyframe", "frame_index": 12}]}) == remake_peak_gib(
        painted_square
    )
    # What the request names stays: R12 named in full reads its own point.
    assert remake_floor_gib(REMAKE) == remake_peak_gib(REMAKE) == 111.4
    assert remake_floor_gib({**REMAKE, "width": "wide"}) is None
    assert remake_floor_gib({**REMAKE, "references": ["a"]}) is None
    assert remake_floor_gib({**REMAKE, "references": "a"}) is None


def test_the_remake_ceiling_is_the_remake_figure():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.memory_estimate import remake_ceiling

    assert remake_ceiling(frozenset({"remake"}))(REMAKE) == 111.4
