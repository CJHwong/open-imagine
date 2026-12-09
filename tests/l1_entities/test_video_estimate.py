"""The time of a clip, from the model's constants and the clip's settings.

The constants here are round numbers, so each figure can be worked by hand. The real
constants and the runs behind them are in the video gateway's capabilities.
"""

from dataclasses import replace

import pytest

from studio.l1_entities.estimate_stages import Stage
from studio.l1_entities.video_capabilities import VideoAdapter, VideoEstimate
from studio.l1_entities.video_estimate import FAST_MODE, PICTURES, estimate_clip, run_seconds, source_tokens, tokens

# The fit gives 10 s for any clip, which the runner scales to 30 s. The loads and the prompt
# pass add 60 s, and 20 s of that is the prompt pass.
FLAT = VideoEstimate(
    load=(10.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(0.0, 0.0),
    decode=(0.0, 0.0),
    scale=2.0,
    pack_factor=1.5,
    fixed_seconds=60.0,
    enhance_seconds=20.0,
    lora_seconds=10.0,
    guided_factor=2.0,
    guided_with_references=True,
    edit=(5.0, 100.0),
    excludes=("weight download",),
)
EFFECT = VideoAdapter(id="deblur", label="Deblur", hint="", mode="edit", file="deblur.safetensors")


def test_a_clip_counts_its_latent_tokens_in_thousands():
    # 121 frames make 16 latent frames, and 960 x 544 makes 30 x 17 tokens in each.
    assert tokens(960, 544, 121) == 8.16
    assert tokens(256, 256, 9) == 0.128


def test_the_fit_adds_the_loads_both_stages_and_the_decode():
    model = VideoEstimate(load=(2.0, 1.0), stage_1=(1.0, 0.5), stage_2=(1.0, 0.1), decode=(-10.0, 1.0))

    # Load 2 + 8.16; stage 1, 7 steps of 2.04 + 0.5 x 2.04^2; stage 2, 3 steps of
    # 8.16 + 0.1 x 8.16^2; decode -10 + 63.19 megapixels of frames.
    assert run_seconds(model, 960, 544, 121) == pytest.approx(136.65232)
    # A short clip decodes in no time, never in less.
    assert run_seconds(model, 256, 256, 9) == pytest.approx(2.7444992)


def test_a_generate_clip_pays_the_fixed_part_once_and_the_scaled_fit():
    estimate = estimate_clip(FLAT, 960, 544, 121)

    assert estimate.basis == "provisional"
    assert (estimate.steps, estimate.width, estimate.height, estimate.reference_count) == (11, 960, 544, 0)
    assert (estimate.setup_seconds, estimate.per_item_seconds, estimate.total_seconds) == (60.0, 30.0, 90.0)
    assert estimate.excludes == ("weight download",)


def test_a_clip_without_the_prompt_pass_saves_its_seconds():
    estimate = estimate_clip(FLAT, 960, 544, 121, enhance=False)

    assert (estimate.setup_seconds, estimate.total_seconds) == (40.0, 70.0)


def test_each_lora_adds_its_seconds_to_the_clip():
    assert estimate_clip(FLAT, 960, 544, 121, loras=2).total_seconds == 110.0


def test_an_audio_track_takes_the_guided_path():
    estimate = estimate_clip(FLAT, 960, 544, 121, audio=True)

    assert estimate.steps == 33
    assert estimate.total_seconds == 180.0


def test_a_reference_takes_the_guided_path_only_where_the_model_says_so():
    guided = estimate_clip(FLAT, 960, 544, 121, references=1)
    distilled = estimate_clip(replace(FLAT, guided_with_references=False), 960, 544, 121, references=1)

    assert (guided.steps, guided.total_seconds, guided.reference_count) == (33, 180.0, 1)
    assert (distilled.steps, distilled.total_seconds) == (11, 90.0)


def test_an_edit_follows_the_edit_fit_times_the_effect_and_never_enhances():
    estimate = estimate_clip(FLAT, 960, 544, 121, audio=True, adapter=EFFECT)
    cheaper = estimate_clip(FLAT, 960, 544, 121, adapter=replace(EFFECT, cost_factor=0.5))

    # 5 + 100 x 8.16 = 821 s. An edit takes no audio path and no prompt pass.
    assert (estimate.steps, estimate.setup_seconds, estimate.total_seconds) == (8, 40.0, 820.0)
    assert cheaper.total_seconds == 410.0


def test_a_short_edit_costs_the_loads_at_least():
    estimate = estimate_clip(FLAT, 256, 256, 9, adapter=EFFECT)

    assert (estimate.setup_seconds, estimate.per_item_seconds, estimate.total_seconds) == (40.0, 0.0, 40.0)


def test_an_edit_takes_its_own_setup_when_the_generate_fit_moved_without_it():
    moved = replace(FLAT, fixed_seconds=30.0, edit_setup_seconds=40.0)

    short = estimate_clip(moved, 256, 256, 9, adapter=EFFECT)
    long = estimate_clip(moved, 960, 544, 121, adapter=EFFECT)

    # The floor and the reported setup stay at 40 s, not the 10 s that 30 less 20 would give.
    assert (short.setup_seconds, short.total_seconds) == (40.0, 40.0)
    assert (long.setup_seconds, long.total_seconds) == (40.0, 820.0)
    assert estimate_clip(moved, 960, 544, 121, enhance=False).setup_seconds == 10.0


def test_an_effect_that_conditions_stage_2_refines_for_three_more_steps():
    refining = replace(EFFECT, stage_2_conditioning=True)

    assert estimate_clip(FLAT, 960, 544, 121, adapter=refining).steps == 11


def test_a_faster_effect_still_pays_the_loads():
    cheap = replace(EFFECT, cost_factor=0.25)
    small = estimate_clip(FLAT, 256, 256, 9, adapter=cheap)
    large = estimate_clip(FLAT, 960, 544, 121, adapter=cheap)

    # The factor scales the fit, 17.8 s here, and not the 40 s of the loads.
    assert (small.setup_seconds, small.per_item_seconds, small.total_seconds) == (40.0, 0.0, 40.0)
    assert large.total_seconds == 210.0  # 821 x 0.25


def test_fast_mode_is_counted_at_the_default_speed_and_says_so():
    estimate = estimate_clip(FLAT, 960, 544, 121, fast_mode=True)

    assert estimate.total_seconds == 90.0
    assert estimate.excludes == ("weight download", FAST_MODE)


def test_pictures_without_a_measured_cost_are_not_in_the_figure_and_it_says_so():
    estimate = estimate_clip(FLAT, 960, 544, 121, pictures=2)

    assert estimate.total_seconds == estimate_clip(FLAT, 960, 544, 121).total_seconds
    assert estimate.excludes == ("weight download", PICTURES)
    assert PICTURES not in estimate_clip(FLAT, 960, 544, 121).excludes


def test_pictures_with_a_measured_cost_are_in_the_figure_and_leave_the_excludes():
    model = replace(FLAT, stage_2=(1.0, 0.0), picture_tokens=3.78)

    estimate = estimate_clip(model, 960, 544, 121, pictures=2)

    assert estimate.excludes == ("weight download",)
    bare = estimate_clip(model, 960, 544, 121).total_seconds
    assert estimate.total_seconds is not None and bare is not None and estimate.total_seconds > bare


def test_fast_forwards_counts_the_fast_steps_and_drops_the_exclude():
    model = replace(FLAT, fast_forwards=19)
    fast = estimate_clip(model, 960, 544, 121, fast_mode=True)

    assert fast.steps == 19
    assert FAST_MODE not in fast.excludes


def test_a_mux_second_scales_with_the_clip_duration():
    model = replace(FLAT, mux_seconds=1.0)

    small = run_seconds(model, 512, 288, 124)
    long = run_seconds(model, 512, 288, 345)
    assert long - small == pytest.approx((345 - 124) / 24)


def test_a_model_without_constants_names_no_seconds():
    estimate = estimate_clip(None, 960, 544, 121, references=2, audio=True)

    assert estimate.basis == "unavailable"
    assert (estimate.steps, estimate.reference_count) == (33, 2)
    assert estimate.total_seconds is None and estimate.setup_seconds is None
    assert estimate.excludes == ()


def test_a_model_with_one_stage_takes_its_own_steps_on_all_the_tokens():
    model = VideoEstimate(
        load=(2.0, 1.0), stage_1=(9.0, 9.0), stage_2=(1.0, 0.1), decode=(-10.0, 1.0), fixed_seconds=20.0, forwards=6
    )

    # Load 2 + 8.16; 6 steps of 8.16 + 0.1 x 8.16^2; decode -10 + 63.19 megapixels of frames.
    # Stage 1 has no part in it.
    assert run_seconds(model, 960, 544, 121) == pytest.approx(152.2624)
    figure = estimate_clip(model, 960, 544, 121, references=1)
    assert (figure.steps, figure.setup_seconds, figure.total_seconds) == (6, 20.0, 170.0)
    # An effect keeps its own steps.
    assert estimate_clip(model, 960, 544, 121, adapter=EFFECT).steps == 8


def named(estimate):
    return [(stage.name, stage.seconds) for stage in estimate.stages]


def test_a_clip_without_declared_parts_has_a_fixed_stage_and_its_generation():
    assert named(estimate_clip(FLAT, 960, 544, 121)) == [("fixed", 60.0), ("generation", 30.0)]
    assert named(estimate_clip(FLAT, 960, 544, 121, enhance=False)) == [("fixed", 40.0), ("generation", 30.0)]
    assert estimate_clip(None, 960, 544, 121).stages == ()


PARTS = replace(FLAT, fixed_parts=(Stage("transformer load", 30.0), Stage("decoder load", 10.0)))


def test_the_declared_parts_take_the_prompt_pass_as_a_stage_when_the_clip_pays_it():
    assert named(estimate_clip(PARTS, 960, 544, 121)) == [
        ("transformer load", 30.0),
        ("decoder load", 10.0),
        ("prompt pass", 20.0),
        ("generation", 30.0),
    ]
    assert named(estimate_clip(PARTS, 960, 544, 121, enhance=False)) == [
        ("transformer load", 30.0),
        ("decoder load", 10.0),
        ("generation", 30.0),
    ]
    # An edit is never enhanced.
    assert named(estimate_clip(PARTS, 256, 256, 9, adapter=EFFECT))[:2] == [
        ("transformer load", 30.0),
        ("decoder load", 10.0),
    ]
    assert named(estimate_clip(replace(PARTS, enhance_seconds=0.0, fixed_seconds=40.0), 960, 544, 121))[2] == (
        "generation",
        30.0,
    )


def test_the_declared_parts_split_the_fixed_cost_without_the_prompt_pass():
    with pytest.raises(ValueError, match=r"fixed cost parts add up to 60 s, not the 40 s"):
        replace(FLAT, fixed_parts=(Stage("loads", 60.0),))


@pytest.mark.parametrize("frames", [9, 25, 121])
@pytest.mark.parametrize("side", [256, 544, 960])
@pytest.mark.parametrize("enhance", [True, False])
@pytest.mark.parametrize("adapter", [None, EFFECT])
def test_the_stages_add_up_to_the_rounded_total_and_none_is_negative(frames, side, enhance, adapter):
    """A total to the nearest 10 s can sit below the fixed cost it holds, so the stages follow
    the rounded fixed figure that the estimate reports."""
    model = replace(
        PARTS, fixed_parts=(Stage("transformer load", 31.0), Stage("decoder load", 3.7)), fixed_seconds=54.7
    )
    estimate = estimate_clip(model, side, side, frames, enhance=enhance, adapter=adapter, loras=1)

    assert round(sum(stage.seconds for stage in estimate.stages), 1) == estimate.total_seconds
    assert round(sum(stage.seconds for stage in estimate.stages[:-1]), 1) == estimate.setup_seconds
    assert all(stage.seconds >= 0 for stage in estimate.stages)


def test_a_lora_s_forwards_replace_the_model_s_in_the_steps_and_the_time():
    model = replace(FLAT, forwards=8, stage_2=(1.0, 0.0))
    plain = estimate_clip(model, 960, 544, 121)
    fewer = estimate_clip(model, 960, 544, 121, forwards=6)
    assert fewer.steps == 6 and plain.steps != 6
    assert fewer.total_seconds is not None and plain.total_seconds is not None
    assert fewer.total_seconds < plain.total_seconds
    assert estimate_clip(None, 960, 544, 121, forwards=6).steps == 6


SOURCED = VideoEstimate(
    load=(0.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(1.0, 0.0),
    decode=(0.0, 0.0),
    forwards=2,
    source_edge=288,
    source_rows=(0.05, 1.11),
    source_seconds=(12.0, 7.24),
)


def test_a_source_keeps_its_short_edge_and_caps_its_long_side_by_the_area_the_edge_allows():
    # 1024 x 576 on a 288 edge is 512 x 288, past the cap of 288 x 504; 16 latent frames of 15 x 9.
    assert source_tokens(SOURCED, 1024, 576, 124) == pytest.approx(2.16)
    # A clip narrower than the edge keeps the source on its own short edge.
    assert source_tokens(replace(SOURCED, source_edge=576), 512, 288, 124) == pytest.approx(16 * 15 * 9 / 1000)
    assert source_tokens(replace(SOURCED, source_edge=0), 1024, 576, 124) == 0.0


def test_a_priced_source_adds_its_rows_to_each_step_and_its_encode_once():
    # Two steps on the clip's 9.216 thousand tokens and the source's rows, then the encode once:
    # 2 x (9.216 + 0.05 x 16 + 1.11 x 2.16) + 12.0 + 7.24 x 2.16 = 52.47 s, to the nearest 10 s.
    assert estimate_clip(SOURCED, 1024, 576, 124).total_seconds == 20.0
    assert estimate_clip(SOURCED, 1024, 576, 124, source=True).total_seconds == 50.0


def test_a_model_without_a_source_edge_prices_no_source():
    model = replace(SOURCED, source_edge=0)

    assert estimate_clip(model, 1024, 576, 124, source=True) == estimate_clip(model, 1024, 576, 124)


def test_a_source_on_its_own_canvas_keeps_its_shape_and_reads_only_its_window():
    own = VideoEstimate(load=(0.0, 0.0), stage_1=(0.0, 0.0), stage_2=(1.0, 0.0), decode=(0.0, 0.0), source_edge=1280)

    capped = source_tokens(own, 1280, 256, 73)
    kept = source_tokens(replace(own, source_area=0.0), 1280, 256, 73)
    window = source_tokens(replace(own, source_area=0.0, source_frames=17), 1280, 256, 145)

    # 256 x 1280 is 8 x 40 cells; diffusers' rule would cut the long side to 448, 14 cells.
    assert (capped, kept, window) == (10 * 8 * 14 / 1000, 10 * 8 * 40 / 1000, 3 * 8 * 40 / 1000)


def test_a_forward_steps_up_only_past_the_declared_canvas():
    stepped = VideoEstimate(
        load=(0.0, 0.0),
        stage_1=(0.0, 0.0),
        stage_2=(1.0, 0.0),
        decode=(0.0, 0.0),
        forwards=1,
        large_canvas=(1280 * 704, 2.0),
    )
    plain = replace(stepped, large_canvas=(0, 1.0))

    at_the_line = run_seconds(stepped, 1280, 704, 73)
    past_it = run_seconds(stepped, 1280, 800, 73)

    assert at_the_line == run_seconds(plain, 1280, 704, 73)
    assert past_it == 2 * run_seconds(plain, 1280, 800, 73)
