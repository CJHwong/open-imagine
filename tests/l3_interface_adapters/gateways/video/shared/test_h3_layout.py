import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import AUDIO, PICTURE, VIDEO
from studio.l1_entities.reference_rows import ReferenceRows
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import references
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import (
    FRAMES_PER_CHUNK,
    LATENTS_PER_CHUNK,
    clip_cells,
    h3_latent_frames,
    h3_rows,
    trimmed_frames,
    widest_clip_cells,
)

BUDGET = ReferenceRows(10_000, clip_edge=288, picture_edge=512)


@pytest.mark.parametrize("chunks", range(21))
def test_17n_plus_5_frames_make_5n_plus_2_latent_frames(chunks):
    assert h3_latent_frames(17 * chunks + 5) == 5 * chunks + 2


def test_the_layout_counts_on_the_chunks_the_mlx_packer_reads():
    assert (FRAMES_PER_CHUNK, LATENTS_PER_CHUNK) == (references.FRAMES_PER_CHUNK, references.LATENTS_PER_CHUNK)


def test_a_clip_has_one_row_per_32_pixel_cell_of_each_latent_frame_and_a_still_adds_a_frame():
    # 124 frames are 37 latent frames; 512 x 288 is 16 x 9 cells.
    assert h3_rows(512, 288, 124) == 37 * 16 * 9
    assert h3_rows(512, 288, 124, stills=2) == 39 * 16 * 9


def test_a_side_off_the_grid_counts_its_partial_cell():
    assert h3_rows(500, 290, 124) == h3_rows(512, 320, 124)


# -- the cost of a run, row by row --------------------------------------------------------------

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child  # noqa: E402
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway import (  # noqa: E402
    _window as mlx_window,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import (  # noqa: E402
    AUDIO_LATENTS_PER_SECOND,
    HISTORY_AUDIO_LATENTS,
    HISTORY_FRAMES,
    H3Cost,
    ReferenceFacts,
    reference_cost,
    source_window,
    target_audio_rows,
    target_cost,
)


class Picture:
    """A prepared picture: the packer reads only its size."""

    def __init__(self, width, height):
        self.size = (width, height)


def test_the_audio_rate_is_the_packers_and_the_childs():
    assert AUDIO_LATENTS_PER_SECOND == references.AUDIO_RATE // references.AUDIO_HOP == child.AUDIO_LATENTS_PER_SECOND
    # 73 frames are 3.04 s: 122 latents of each of two channels.
    assert target_audio_rows(73) == 2 * 122


def picture_canvas(width, height, edge):
    """The pixels a picture is encoded on, as diffusers sizes it: `edge` on its short side, each
    side rounded to 32 pixels."""
    scale = edge / min(width, height)
    return round(width * scale / 32) * 32, round(height * scale / 32) * 32


def test_the_cost_counts_every_row_the_mlx_packer_lays_out():
    """512 x 288 x 73 with a first frame; a 1024 x 768 picture; a 2 s 1080p clip with its sound;
    and a 1.5 s sound. Each count is the packer's own."""
    frames, picture = 73, picture_canvas(1024, 768, 512)
    clip = references.clip_canvas(1920, 1080, 288)
    kept = trimmed_frames(48)
    entries = [
        Picture(*picture),
        references.Clip(np.zeros((kept, clip[1], clip[0], 3), np.uint8), np.zeros((2, 64000), np.float32)),
        references.Sound(np.zeros((2, 48000), np.float32)),
    ]
    target = (references.latent_frames(frames), 288 // 16, 512 // 16, round(frames / 24 * 40))
    layout = references.build_layout([1] * 5, entries, target, (1, 2, 2), ("first",))

    cost = target_cost(512, 288, frames, keyframes=1)
    for facts in (
        ReferenceFacts(PICTURE, 1024, 768),
        ReferenceFacts(VIDEO, 1920, 1080, seconds=2.0, sound=True),
        ReferenceFacts(AUDIO, seconds=1.5),
    ):
        cost += reference_cost(facts, frames, 288, 512)

    assert cost.exact
    assert cost.keyframes == layout["keyframe_rows"]
    assert cost.pictures + cost.clips == layout["condition_video_rows"] - layout["keyframe_rows"]
    assert cost.reference_audio == layout["condition_audio_rows"]
    assert cost.rows - cost.picture_vision - cost.clip_vision == len(layout["positions"]) - 5


def test_vision_tokens_are_one_per_32_pixel_cell_of_each_picture_and_merged_pair_of_frames():
    picture = picture_canvas(1024, 768, 512)
    flat, _ = references.picture_patches(Image.new("RGB", picture))
    assert reference_cost(ReferenceFacts(PICTURE, 1024, 768), 73, 288, 512).picture_vision == len(flat) // 4

    clip = references.clip_canvas(1920, 1080, 288)
    kept = trimmed_frames(48)
    sampled, _ = references.sample_vision_frames(np.zeros((kept, clip[1], clip[0], 3), np.uint8))
    flat, _ = references.video_patches(sampled)
    assert reference_cost(ReferenceFacts(VIDEO, 1920, 1080, seconds=2.0), 73, 288, 512).clip_vision == len(flat) // 4


def test_a_reference_is_cut_to_the_clip_being_made():
    long = reference_cost(ReferenceFacts(VIDEO, 512, 288, seconds=20.0, sound=True), 73, 288, 512)
    exact = reference_cost(ReferenceFacts(VIDEO, 512, 288, seconds=73 / 24, sound=True), 73, 288, 512)
    assert long == exact
    assert reference_cost(ReferenceFacts(AUDIO, seconds=20.0), 73, 288, 512).reference_audio == target_audio_rows(73)


def test_a_clip_without_its_sound_adds_no_audio_rows():
    assert reference_cost(ReferenceFacts(VIDEO, 512, 288, seconds=2.0), 73, 288, 512).reference_audio == 0


@pytest.mark.parametrize("kind", (PICTURE, VIDEO, AUDIO))
def test_an_unknown_shape_or_length_costs_at_least_any_known_one_and_is_no_count(kind):
    bound = reference_cost(ReferenceFacts(kind, sound=True), 124, 288, 512)
    assert not bound.exact
    for width, height in ((2048, 512), (512, 2048), (1920, 1080), (1000, 999), (4000, 1001)):
        for seconds in (1.0, 5.17, 30.0):
            known = reference_cost(ReferenceFacts(kind, width, height, seconds, sound=True), 124, 288, 512)
            assert known.exact
            assert known.rows <= bound.rows


def test_a_shape_without_a_length_is_still_a_bound():
    assert not reference_cost(ReferenceFacts(VIDEO, 512, 288), 73, 288, 512).exact
    assert not reference_cost(ReferenceFacts(VIDEO, seconds=2.0), 73, 288, 512).exact


def test_an_unknown_kind_has_no_cost():
    with pytest.raises(ValueError, match="no reference of kind"):
        reference_cost(ReferenceFacts("keyframe"), 73, 288, 512)


def test_an_extend_carries_the_childs_history_rows():
    """The child carries one whole VAE clip of 17 frames, 5 latents, and 30 sound latents."""
    assert HISTORY_FRAMES == child.HISTORY_FRAMES
    window = {"frames": 7, "height": 4, "width": 6, "audio": 12, "patch": (1, 2, 2), "channels": 2}
    carried = {"frames": 5, "audio": HISTORY_AUDIO_LATENTS, "offset": 0.0}
    layout = child.carried_layout(7, window, (), carried)
    cost = target_cost(6 * 16, 4 * 16, 22, history=True)
    assert cost.history == layout["condition_video"] + layout["condition_audio"]
    assert target_cost(6 * 16, 4 * 16, 22).history == 0


@pytest.mark.parametrize("frames", (1, 50, 73, 74, 90, 91, 124, 175, 176, 300))
def test_a_source_window_is_the_engines(frames):
    assert source_window(frames, 73, 175) == mlx_window(frames)
    assert source_window(frames, 73, 345) == min(345, child.window_frames(frames))


def test_costs_add_field_by_field_and_a_bound_stays_a_bound():
    total = H3Cost(target_video=1, clips=2) + H3Cost(reference_audio=4, exact=False)
    assert (total.rows, total.media_rows, total.exact) == (7, 6, False)


# The reference row counter against the MLX runtime's own packing helpers, not a copy of them.


@pytest.mark.parametrize("edge", [288, 448, 768])
def test_a_clip_frame_takes_the_cells_of_the_canvas_the_runtime_reads_it_on(edge):
    for width, height in [(512, 288), (288, 512), (1920, 1080), (640, 640), (1000, 3999), (4000, 1001), (701, 233)]:
        wide, tall = references.clip_canvas(width, height, edge)
        assert clip_cells(width, height, edge) == wide // 32 * (tall // 32), (width, height)


def test_a_clip_on_an_area_the_run_names_keeps_that_area():
    # A Remake puts its source within the 1280 x 704 canvas it makes, past diffusers' 1.75 cap.
    assert clip_cells(1408, 704, 704, 1280 * 704) == 42 * 21
    assert clip_cells(1408, 704, 704) == 41 * 21
    assert widest_clip_cells(704, 1280 * 704) == 912 > widest_clip_cells(704) == 880


@pytest.mark.parametrize("edge", [288, 512])
def test_the_widest_clip_canvas_is_the_largest_any_ratio_rounds_to(edge):
    def cells(width, height):
        wide, tall = references.clip_canvas(width, height, edge)
        return wide // 32 * (tall // 32)

    runtime = max(cells(width, 997) for width in range(250, 3989))
    assert widest_clip_cells(edge) == runtime
    assert widest_clip_cells(288) == 154


def test_a_clip_is_cut_to_the_frames_the_runtime_keeps():
    for frames in range(22, 400):
        assert trimmed_frames(frames) == references.trim_frames(frames)
        assert h3_latent_frames(trimmed_frames(frames)) == references.latent_frames(references.trim_frames(frames))


@pytest.mark.parametrize("seconds", [0.9, 1.0, 1.01, 3.0416, 73 / 24, 5.0, 7.3])
def test_a_sound_takes_the_rows_the_audio_vae_makes_of_it(seconds):
    samples = int(seconds * references.FPS * references.AUDIO_RATE / references.FPS)
    rows = references.audio_latents(samples) * references.AUDIO_CHANNELS
    # The counter reads seconds, the runtime whole samples: it may count one latent more, never fewer.
    assert rows <= BUDGET.sound(seconds, 100.0) <= rows + references.AUDIO_CHANNELS


def test_a_picture_keeps_its_shape_at_its_edge_and_counts_the_widest_without_a_size():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import PICTURE_TOKENS
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import PICTURE_ROWS

    # 16:9 at 512 is the CUDA estimate's picture; 4:1 is the MLX estimate's most.
    assert BUDGET.picture((1920, 1080)) == round(PICTURE_TOKENS * 1000) == 448
    assert BUDGET.picture() == PICTURE_ROWS == 1024
    assert BUDGET.picture((24, 32)) == 16 * 21


def test_a_clip_counts_its_own_length_up_to_the_target_and_its_canvas():
    assert BUDGET.clip(24, 145, (512, 288)) == 7 * 144
    assert BUDGET.clip(500, 145) == 42 * 154


def test_a_budget_refuses_past_its_rows_and_names_both():
    BUDGET.check(10_000)
    with pytest.raises(InvalidJob, match=r"take 10001 rows, and this model takes at most 10000"):
        BUDGET.check(10_001)
