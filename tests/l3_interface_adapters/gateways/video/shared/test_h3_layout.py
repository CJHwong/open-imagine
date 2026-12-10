import pytest

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import references
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import (
    FRAMES_PER_CHUNK,
    LATENTS_PER_CHUNK,
    h3_latent_frames,
    h3_rows,
)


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
