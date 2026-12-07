"""Memory estimation and admission regression coverage, without engines."""

import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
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
        {"reference_count": 1},
        {"references": [{"kind": "picture"}]},
        {"references": [{"kind": "keyframe"}] * 9},
        {"references": "keyframe"},
        {"references": ["keyframe"]},
        {"width": "bad"},
        {"height": 0},
        {"num_frames": 0},
        {"width": 1921},
        {"height": 1921},
        {"width": 1920, "height": 1089},
        {"num_frames": 362},
        {"num_frames": 241, "references": [{"kind": "keyframe"}]},
        {"audio": "track", "references": [{"kind": "keyframe"}]},
        {"enhance": False, "references": [{"kind": "keyframe"}]},
        {"fast_mode": True, "references": [{"kind": "keyframe"}]},
        {"loras": [{"id": "big"}], "references": [{"kind": "keyframe"}]},
        {"audio": "track", "width": 1920, "height": 1088, "num_frames": 113},
        {"width": 1920, "height": 1088, "num_frames": 161},
    ),
)
def test_ltx_fails_closed_for_unmeasured_modes_and_inputs(changes):
    request = {"width": 384, "height": 384, "num_frames": 25, **changes}
    assert estimate("video", "ltx_2_5", **request) is None


def test_ltx_estimates_the_top_of_its_line():
    assert estimate("video", "ltx_2_5", width=1920, height=1088, num_frames=153) == pytest.approx(
        22.1 + 0.46 * (40.8 - 0.576) + 1.5, abs=0.01
    )
    assert estimate("video", "ltx_2_5", width=1920, height=1088, num_frames=97) == pytest.approx(35.53, abs=0.01)


# 1920x1088x193 and 241 finished on 2026-12-08 under heavy memory compression, with about 7 GiB
# free left, so the line covers them but they keep no figure. 161 and 265 were not run.
@pytest.mark.parametrize("frames", (193, 241))
def test_ltx_gives_no_figure_to_a_clip_that_finished_only_under_heavy_compression(frames):
    assert estimate("video", "ltx_2_5", width=1920, height=1088, num_frames=frames) is None


# Sizes the API takes off the page's menu, just past each top: 40.82 and 28.60 thousand tokens.
def test_an_api_size_just_past_either_top_has_no_figure():
    assert estimate("video", "ltx_2_5", width=896, height=1728, num_frames=209) is None
    assert estimate("video", "ltx_2_5", width=1600, height=704, num_frames=201, audio="track") is None


def test_ltx_fails_closed_past_the_top_of_its_line(monkeypatch):
    monkeypatch.setattr(ltx_memory, "tokens", lambda *args: ltx_memory.NO_ENHANCE_LAST_TOKENS + 0.001)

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


@pytest.mark.parametrize("keyframe", ({"kind": None}, {}, {"kind": "keyframe"}))
def test_ltx_charges_a_keyframe_the_controller_reads_as_one(keyframe):
    # The controller reads a reference with no kind, or a null kind, as a keyframe.
    plain = estimate("video", "ltx_2_5", width=768, height=448, num_frames=97)
    peak = estimate("video", "ltx_2_5", width=768, height=448, num_frames=97, references=[keyframe])

    assert plain is not None and peak == plain + 8.0


def test_ltx_keyframes_stop_at_the_largest_shape_measured_with_them():
    keyframe = [{"kind": "keyframe"}]
    assert estimate("video", "ltx_2_5", width=768, height=768, num_frames=97, references=keyframe) is not None
    assert estimate("video", "ltx_2_5", width=768, height=768, num_frames=121, references=keyframe) is None
    plain = estimate("video", "ltx_2_5", width=768, height=448, num_frames=97)
    assert estimate("video", "ltx_2_5", width=768, height=448, num_frames=97, references=keyframe) == plain + 8.0


@pytest.mark.parametrize(
    ("shape", "changes", "measured"),
    (
        # The peaks of the process tree on 2026-12-07: enhance off from the #218 time fit, and the
        # variants with the prompt pass on.
        ((384, 384, 25), {"enhance": False}, 22.0),
        ((768, 448, 49), {"enhance": False}, 22.65),
        ((768, 768, 49), {"enhance": False}, 23.66),
        ((768, 768, 121), {"enhance": False}, 24.15),
        ((1280, 704, 97), {"enhance": False}, 25.81),
        ((1920, 1088, 49), {"enhance": False}, 26.76),
        ((384, 384, 25), {"fast_mode": True}, 22.11),
        ((1280, 704, 97), {"fast_mode": True}, 24.75),
        ((384, 384, 25), {"loras": [{"id": "big"}]}, 23.97),
        ((1280, 704, 97), {"loras": [{"id": "big"}]}, 27.72),
        ((384, 384, 25), {"audio": "track"}, 27.47),
        ((768, 448, 49), {"audio": "track"}, 28.64),
        ((1024, 576, 97), {"audio": "track"}, 33.52),
        ((1024, 576, 97), {"has_audio": True}, 33.52),
        ((768, 768, 121), {"audio": "track"}, 33.20),
        ((768, 448, 241), {"audio": "track"}, 33.19),
        ((1280, 704, 97), {"audio": "track"}, 37.90),
    ),
)
def test_ltx_covers_each_measured_variant_with_the_margin_to_spare(shape, changes, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames, **changes)

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


# The process tree's footprint peak past 121 frames, 2026-12-07, enhance off and on, one fresh
# studio per case. The peak follows the tokens, not the frames, and the prompt pass adds nothing.
@pytest.mark.parametrize(
    ("shape", "enhance", "measured"),
    (
        ((768, 448, 241), False, 25.66),
        ((768, 448, 241), True, 25.25),
        ((768, 448, 361), False, 27.29),
        ((768, 448, 361), True, 27.31),
        ((1024, 576, 361), False, 31.74),
        ((1024, 576, 361), True, 31.58),
    ),
)
def test_ltx_covers_a_clip_past_121_frames_with_the_margin(shape, enhance, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames, enhance=enhance)

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


def test_without_the_prompt_pass_the_line_runs_to_the_longest_clip_measured_that_way():
    off = estimate("video", "ltx_2_5", width=1024, height=576, num_frames=361, enhance=False)
    assert off == pytest.approx(22.1 + 0.46 * (26.496 - 0.576) + 1.5, abs=0.01)


def test_the_prompt_pass_pays_the_same_line_as_a_clip_without_it():
    # Every footprint row with the pass on sat under the line without it, plus the margin.
    on = estimate("video", "ltx_2_5", width=768, height=768, num_frames=121)
    off = estimate("video", "ltx_2_5", width=768, height=768, num_frames=121, enhance=False)
    assert off == pytest.approx(22.1 + 0.46 * (9.216 - 0.576) + 1.5, abs=0.01)
    assert on == off


# The rows with the prompt pass on, on the footing of the line: the process tree's footprint from
# released models. 768x448x121 is the 2026-12-03 row above the idle studio.
@pytest.mark.parametrize(
    ("shape", "measured"),
    (((768, 448, 121), 24.0), ((768, 448, 241), 25.25), ((768, 448, 361), 27.31), ((1024, 576, 361), 31.58)),
)
def test_a_clip_with_the_prompt_pass_stays_under_the_plain_line_less_the_margin(shape, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames)

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


# The 2026-12-07 rows past 26.5 k tokens, the prompt pass on, the process tree's footprint peak.
@pytest.mark.parametrize(
    ("shape", "measured"),
    (
        ((1280, 704, 241), 32.28),
        ((1920, 1088, 121), 33.99),
        ((1280, 704, 361), 37.21),
        # 2026-12-08: each process's own kernel peak, the higher of the two ledger figures.
        ((1920, 1088, 153), 38.21),
    ),
)
def test_the_line_covers_the_largest_clips_measured(shape, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames)

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


@pytest.mark.parametrize(
    ("shape", "measured"),
    (
        ((1024, 576, 153), 37.82),
        ((1024, 576, 241), 39.96),
        ((1280, 704, 193), 38.24),
        # 2026-12-08, each process's own kernel peak. 1024x576x361 was held out of the extension.
        ((1280, 704, 209), 40.86),
        ((1024, 576, 361), 42.90),
        ((1920, 1088, 97), 38.75),
        ((1920, 1088, 105), 39.27),
    ),
)
def test_the_track_line_covers_the_largest_clips_measured_with_a_track(shape, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames, audio="track")

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


def test_fast_mode_and_a_lora_add_their_measured_share_to_either_line():
    for enhance in (True, False):
        shape = {"width": 768, "height": 448, "num_frames": 97, "enhance": enhance}
        plain = estimate("video", "ltx_2_5", **shape)
        assert estimate("video", "ltx_2_5", fast_mode=True, **shape) == pytest.approx(plain + 0.1)
        assert estimate("video", "ltx_2_5", loras=[{"id": "big"}], **shape) == pytest.approx(plain + 2.0)


def test_a_track_has_its_own_line_up_to_the_largest_clip_measured_with_one():
    track = {"width": 1920, "height": 1088, "num_frames": 105, "audio": "track"}
    assert estimate("video", "ltx_2_5", **track) == pytest.approx(27.5 + 0.96 * (28.56 - 0.576) + 1.5, abs=0.01)
    assert estimate("video", "ltx_2_5", fast_mode=True, **track) == pytest.approx(
        estimate("video", "ltx_2_5", **track) + 0.1
    )
    assert estimate("video", "ltx_2_5", loras=[{"id": "big"}], **track) == pytest.approx(
        estimate("video", "ltx_2_5", **track) + 2.0
    )
    assert estimate("video", "ltx_2_5", **{**track, "num_frames": 113}) is None


LOOK = [{"name": "look.png", "image": "png", "frame_index": 0, "strength": 1}]


def layout(width, height, frames, **changes):
    request = {
        "mode": "edit",
        "adapter": "layout-to-render",
        "width": width,
        "height": height,
        "num_frames": frames,
        "references": LOOK,
    }
    return estimate("video", "ltx_2_5", **{**request, **changes})


@pytest.mark.parametrize(
    "shape",
    (
        # Every canvas that finished on 2026-12-07, and the unmeasured frames at those sizes.
        (512, 320, 49),
        (768, 448, 49),
        (768, 448, 97),
        (1280, 704, 49),
        (512, 320, 193),
    ),
)
def test_a_layout_that_finished_stays_unchecked(shape):
    """The drop is elastic, so a charge either refused these runs, which finished, or was
    not safe."""
    assert layout(*shape) is None


@pytest.mark.parametrize(
    "changes",
    (
        {},
        {"num_frames": 97},
        {"loras": [{"id": "lora"}]},
        {"fast_mode": True},
    ),
)
def test_a_layout_above_what_finished_takes_the_unfinished_runs_lower_bound(changes):
    """1920 x 1088 x 49 was cancelled at the 3 GiB floor after a 52.54 GiB drop. Charged that
    plus the margin, it is refused at the 50 to 54 GiB a Mac has free."""
    assert layout(1344, 768, 49) == layout(1920, 1088, 49, **changes) == 54.04


def test_a_layout_pick_left_on_a_generate_run_keeps_the_generate_line():
    stale = layout(1920, 1088, 49, mode="generate")

    assert stale == estimate("video", "ltx_2_5", width=1920, height=1088, num_frames=49, references=LOOK)
    assert stale != 54.04


@pytest.mark.parametrize("missing", ("width", "height", "frames"))
def test_a_layout_without_its_canvas_is_unchecked(missing):
    assert layout(**{"width": 1920, "height": 1088, "frames": 49, missing: None}) is None


@pytest.mark.parametrize(
    ("shape", "changes", "fitted"),
    (
        ((1920, 1088, 361), {}, 66.5),
        ((1920, 1088, 361), {"fast": True, "lora": True}, 68.6),
        ((1920, 1088, 241), {}, 52.4),
        ((384, 384, 25), {}, 23.6),
    ),
)
def test_the_fitted_peak_extends_the_measured_line_past_its_last_row(shape, changes, fitted):
    assert ltx_memory.fitted_peak_gib(*shape, **changes) == pytest.approx(fitted, abs=0.05)


def clip(width, height, frames, **extra):
    return {"mode": "generate", "width": width, "height": height, "num_frames": frames, **extra}


def test_the_ceiling_figure_is_the_fitted_line_of_a_generate():
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 361)) == pytest.approx(66.5, abs=0.05)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 241)) == pytest.approx(52.4, abs=0.05)


def test_the_ceiling_figure_of_a_clip_drawn_against_a_track_is_on_the_track_line():
    # 1920x1088x121 is 32.64 k tokens: 27.5 + 0.96 x 32.06 + 1.5 = 59.8 GiB. Without the track it
    # reads 38.3.
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 121, audio="voice.wav")) == pytest.approx(59.8, abs=0.05)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 121, has_audio=True)) == pytest.approx(59.8, abs=0.05)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 121)) == pytest.approx(38.3, abs=0.05)


def test_the_ceiling_figure_adds_the_measured_shares():
    bare = ltx_memory.ceiling_peak_gib(clip(1920, 1088, 265))
    keyframe = [{"name": "key.png", "image": "cGljdHVyZQ==", "frame_index": 0}]

    assert bare is not None
    assert bare == pytest.approx(55.2, abs=0.05)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 265, references=keyframe)) == pytest.approx(63.2, abs=0.05)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 265, fast_mode=True)) == pytest.approx(bare + 0.1)
    assert ltx_memory.ceiling_peak_gib(clip(1920, 1088, 265, loras=["motion"])) == pytest.approx(bare + 2.0)


@pytest.mark.parametrize(
    "payload",
    (
        {**clip(1920, 1088, 361), "mode": "edit", "adapter": "layout-to-render"},
        clip(1920, 1088, "many"),
        clip(0, 1088, 361),
    ),
)
def test_an_edit_or_an_unreadable_shape_has_no_ceiling_figure(payload):
    assert ltx_memory.ceiling_peak_gib(payload) is None


@pytest.mark.parametrize(
    ("shape", "track", "last_under", "first_over"),
    (((1920, 1088), False, 265, 273), ((1920, 1088), True, 105, 113), ((1280, 704), True, 249, 257)),
)
def test_on_a_64_gib_mac_the_ceiling_figure_passes_56_gib_where_the_old_refusal_began(
    shape, track, last_under, first_over
):
    width, height = shape
    extra = {"audio": "voice.wav"} if track else {}

    under = ltx_memory.ceiling_peak_gib(clip(width, height, last_under, **extra))
    over = ltx_memory.ceiling_peak_gib(clip(width, height, first_over, **extra))
    assert under is not None and over is not None
    assert under <= 56 < over


@pytest.mark.parametrize(
    ("changes", "bounded"),
    (
        ({}, False),
        ({"fast_mode": True}, False),
        ({"loras": [{"id": "big"}]}, False),
        ({"audio": "track"}, False),
        ({"enhance": False}, False),
        ({"fast_mode": True, "enhance": False}, True),
        ({"loras": [{"id": "big"}], "enhance": False}, True),
        ({"fast_mode": True, "audio": "track"}, True),
        ({"loras": [{"id": "big"}], "has_audio": True}, True),
        ({"references": [{"kind": "keyframe"}]}, False),
        ({"references": [{"kind": "keyframe"}], "num_frames": 121}, True),
    ),
)
def test_a_variant_past_the_measured_rows_is_a_bound(changes, bounded):
    figure = estimate("video", "ltx_2_5", **{"width": 768, "height": 448, "num_frames": 97, **changes})

    assert figure is not None and isinstance(figure, Bounded) is bounded


def test_a_layout_above_what_finished_is_a_bound():
    figure = estimate("video", "ltx_2_5", "edit", adapter="layout-to-render", width=1920, height=1088, num_frames=49)

    assert isinstance(figure, Bounded)
