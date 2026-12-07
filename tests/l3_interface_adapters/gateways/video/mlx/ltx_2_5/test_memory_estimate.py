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
        {"num_frames": 122},
        {"audio": "track", "references": [{"kind": "keyframe"}]},
        {"enhance": False, "references": [{"kind": "keyframe"}]},
        {"fast_mode": True, "references": [{"kind": "keyframe"}]},
        {"loras": [{"id": "big"}], "references": [{"kind": "keyframe"}]},
        {"audio": "track", "width": 768, "height": 768, "num_frames": 121},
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
    ),
)
def test_ltx_covers_each_measured_variant_with_the_margin_to_spare(shape, changes, measured):
    width, height, frames = shape
    peak = estimate("video", "ltx_2_5", width=width, height=height, num_frames=frames, **changes)

    assert peak is not None and peak - ltx_memory.MARGIN_GIB > measured


def test_without_the_prompt_pass_a_clip_pays_its_own_lower_line():
    on = estimate("video", "ltx_2_5", width=768, height=768, num_frames=121)
    off = estimate("video", "ltx_2_5", width=768, height=768, num_frames=121, enhance=False)
    assert off == pytest.approx(22.1 + 0.46 * (9.216 - 0.576) + 1.5, abs=0.01)
    assert off is not None and on is not None and off < on


def test_without_the_prompt_pass_a_clip_longer_than_any_measured_that_way_takes_the_line_with_it():
    shape = {"width": 1920, "height": 1088, "num_frames": 97}
    assert estimate("video", "ltx_2_5", enhance=False, **shape) == estimate("video", "ltx_2_5", **shape) == 54.0


def test_fast_mode_and_a_lora_add_their_measured_share_to_either_line():
    for enhance in (True, False):
        shape = {"width": 768, "height": 448, "num_frames": 97, "enhance": enhance}
        plain = estimate("video", "ltx_2_5", **shape)
        assert estimate("video", "ltx_2_5", fast_mode=True, **shape) == pytest.approx(plain + 0.1)
        assert estimate("video", "ltx_2_5", loras=[{"id": "big"}], **shape) == pytest.approx(plain + 2.0)


def test_a_track_has_its_own_line_up_to_the_largest_clip_measured_with_one():
    track = {"width": 1024, "height": 576, "num_frames": 97, "audio": "track"}
    assert estimate("video", "ltx_2_5", **track) == pytest.approx(27.5 + 0.88 * (7.488 - 0.576) + 1.5, abs=0.01)
    assert estimate("video", "ltx_2_5", fast_mode=True, **track) == pytest.approx(
        estimate("video", "ltx_2_5", **track) + 0.1
    )
    assert estimate("video", "ltx_2_5", loras=[{"id": "big"}], **track) == pytest.approx(
        estimate("video", "ltx_2_5", **track) + 2.0
    )
    assert estimate("video", "ltx_2_5", **{**track, "num_frames": 105}) is None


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
