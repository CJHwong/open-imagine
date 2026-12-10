import pytest

from studio.l1_entities.errors import InvalidJob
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


# The reference row counter against the MLX runtime's own packing helpers, not a copy of them.


@pytest.mark.parametrize("edge", [288, 448, 768])
def test_a_clip_frame_takes_the_cells_of_the_canvas_the_runtime_reads_it_on(edge):
    for width, height in [(512, 288), (288, 512), (1920, 1080), (640, 640), (1000, 3999), (4000, 1001), (701, 233)]:
        wide, tall = references.clip_canvas(width, height, edge)
        assert clip_cells(width, height, edge) == wide // 32 * (tall // 32), (width, height)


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
