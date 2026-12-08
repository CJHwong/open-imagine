from dataclasses import replace

import pytest

from studio.l1_entities.reference import AUDIO, DRIVE, PICTURE, REFERENCE, VIDEO
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    MAX_FRAMES,
    MIN_FRAMES,
    flash_capabilities,
    minimax_h3_cuda_capabilities,
)


def test_every_size_is_on_the_32_pixel_grid_and_under_the_pipeline_area_cap():
    for shape in CAPABILITIES.shapes:
        assert shape.width % 32 == 0 and shape.height % 32 == 0
        assert shape.width * shape.height <= 768 * 1344


def test_every_length_is_on_the_17n_plus_5_grid_between_3_and_15_seconds():
    """The child lowers diffusers' 5 s floor to 3 s, the MLX backend's shortest clip."""
    counts = range(MIN_FRAMES, MAX_FRAMES + 1, CAPABILITIES.frame_step)
    assert all((count - 5) % 17 == 0 and 72 <= count <= 360 for count in counts)
    assert MIN_FRAMES == 73 and MAX_FRAMES + 17 > 360
    assert set(CAPABILITIES.duration_presets) <= set(counts)
    assert CAPABILITIES.default_frames == 124


def test_the_form_takes_three_keyframes_on_any_frame_a_track_and_fast_mode():
    capabilities = minimax_h3_cuda_capabilities()
    assert capabilities.mode("generate").accepts_audio and capabilities.max_references == 3
    keyframe = capabilities.mode("generate").kind("keyframe")
    assert keyframe is not None and keyframe.positions is None
    assert capabilities.fast_mode and capabilities.can_skip_audio and capabilities.precision == "nvfp4"


def test_the_audio_note_says_the_clip_does_not_carry_the_track():
    """The form's own note promises the track; this backend returns the sound it generated."""
    assert "does not carry it" in minimax_h3_cuda_capabilities().audio_track_note


def test_the_estimate_reads_the_measured_full_run_from_its_fast_runs():
    """1024 x 576 at 124 frames took 380.8 s in Fast mode: 19 forwards of 17.86 s and a 40.9 s
    tail. The figure counts the 49 forwards of a full run, about 920 s."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(minimax_h3_cuda_capabilities().estimate, 1024, 576, 124)
    assert figure.steps == 49 and figure.total_seconds is not None
    assert abs(figure.total_seconds - (19 * 17.86 + 30 * 17.86 + 40.9)) / figure.total_seconds < 0.08


def test_the_fast_estimate_counts_the_measured_nineteen_forwards():
    """Fast mode took 716.7 s at 1280 x 704: 19 forwards of 33.09 s and an 87.5 s tail. The plan
    now counts the 19 forwards and names no speedup in its excludes."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(minimax_h3_cuda_capabilities().estimate, 1280, 704, 124, fast_mode=True)
    assert figure.steps == 19 and figure.total_seconds is not None
    assert abs(figure.total_seconds - 716.7) / 716.7 < 0.02
    assert "Fast mode speedup" not in figure.excludes


def test_the_form_takes_nine_pictures_beside_keyframes_numbered_after_them_and_the_track_as_a_reference():
    mode = minimax_h3_cuda_capabilities().mode("generate")
    assert (mode.max_pictures, mode.reference_audio, mode.pictures_with_keyframes) == (9, True, True)
    assert mode.numbered_keyframes
    assert not mode.keyframes_at_ends


@pytest.mark.parametrize("capabilities", [minimax_h3_cuda_capabilities(), flash_capabilities()])
def test_a_track_is_a_reference_unless_it_is_sent_as_a_drive_that_may_start_part_way_in(capabilities):
    """A track without a role keeps doing what it always did here: the first audio kind decides."""
    mode = capabilities.mode("generate")
    tracks = [kind for kind in mode.references if kind.kind == AUDIO]

    assert [kind.role for kind in tracks] == [REFERENCE, DRIVE]
    assert not mode.derived_references and mode.lists_media
    assert mode.kind(AUDIO, DRIVE).start_offset and not mode.kind(AUDIO, REFERENCE).start_offset
    assert mode.kind(AUDIO, DRIVE).requires == ()
    assert (mode.max_references, mode.max_pictures, mode.accepts_audio, mode.reference_audio) == (3, 9, True, True)


def test_the_estimate_reads_both_measured_picture_runs():
    """Two pictures took 992 s at 512 x 288 over 49 forwards. At 1024 x 576 they took 873 s
    over 19 forwards, which the figure counts as 49: 30 more forwards of 42.96 s."""
    from studio.l1_entities.video_estimate import estimate_clip

    estimate = minimax_h3_cuda_capabilities().estimate
    small = estimate_clip(estimate, 512, 288, 124, pictures=2).total_seconds
    large = estimate_clip(estimate, 1024, 576, 124, pictures=2).total_seconds
    assert small is not None and abs(small - 992) / 992 < 0.03
    assert large is not None and abs(large - (873 + 30 * 42.96)) / large < 0.03


def test_a_picture_beside_a_track_keeps_the_measured_track_factor():
    from studio.l1_entities.video_estimate import estimate_clip

    estimate = minimax_h3_cuda_capabilities().estimate
    one = estimate_clip(estimate, 512, 288, 124, pictures=1, audio=True).total_seconds
    assert one == estimate_clip(estimate, 512, 288, 124, audio=True).total_seconds


def test_flash_keeps_the_base_form_without_fast_mode():
    flash, base = flash_capabilities(), minimax_h3_cuda_capabilities()
    assert (flash.shapes, flash.min_frames, flash.max_frames, flash.modes) == (
        base.shapes,
        base.min_frames,
        base.max_frames,
        base.modes,
    )
    assert not flash.fast_mode and not flash.fast_mode_note


@pytest.mark.parametrize(
    ("width", "height", "frames", "measured"),
    [
        (512, 288, 124, 32.1),
        (512, 512, 124, 58.2),
        (1024, 576, 124, 138.5),
        (1280, 704, 124, 261.7),
        (512, 288, 345, 109.3),
    ],
)
def test_the_flash_estimate_reads_each_measured_text_clip_within_a_tenth(width, height, frames, measured):
    """The fit reads each within 8%; the figure rounds to 10 s, which moves the 1024 x 576 clip to 8.3%."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(flash_capabilities().estimate, width, height, frames)
    assert figure.steps == 6 and figure.total_seconds is not None
    assert abs(figure.total_seconds - measured) / measured <= 0.1


@pytest.mark.parametrize(
    ("width", "height", "pictures", "measured"),
    [(512, 288, 1, 99.3), (512, 288, 2, 226.7), (1024, 576, 1, 173.5)],
)
def test_the_flash_estimate_reads_each_measured_picture_clip_within_a_tenth(width, height, pictures, measured):
    """73 frames on 2026-12-08; one picture at 512 x 288 is the mean of 98.4, 101.1 and 98.4 s.
    The fit reads each within 6%; the figure rounds to 10 s, which moves the first to 9.4%."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(flash_capabilities().estimate, width, height, 73, pictures=pictures).total_seconds
    assert figure is not None and abs(figure - measured) / measured <= 0.1


def test_the_flash_plan_of_one_picture_reads_the_measured_100_s_within_15_percent():
    """A picture took about 100 s at 512 x 288 x 73, with or without a track. The old fit read 60 s."""
    picture = _flash_plan(pictures=1).total_seconds
    assert picture is not None and abs(picture - 100) / 100 <= 0.15


@pytest.mark.parametrize("role", ["reference", "drive"])
def test_a_flash_plan_with_a_picture_and_a_track_is_never_below_the_picture_alone(role):
    """The old fit priced a picture and a reference track at 50 s, below the picture alone at 60 s."""
    for width, height, frames in ((512, 288, 73), (1024, 576, 124), (512, 288, 345)):
        alone = _flash_plan(width, height, frames, pictures=1).total_seconds
        tracked = _flash_plan(width, height, frames, pictures=1, audio=True, audio_role=role).total_seconds
        assert alone is not None and tracked is not None and tracked >= alone


def _flash_plan(width=512, height=288, frames=73, **fields):
    from studio.l2_use_cases.plan_video_use_case import PlanVideoRequest, PlanVideoUseCase
    from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
        InMemoryVideoBackendCatalogGateway,
    )
    from tests.support.fakes import FakeVideoBackendGateway

    backend = FakeVideoBackendGateway("flash", capabilities=flash_capabilities())
    plans = PlanVideoUseCase(InMemoryVideoBackendCatalogGateway({"flash": backend}, "flash", ("flash",)))
    clip = PlanVideoRequest(backend="", mode="generate", width=width, height=height, num_frames=frames, frame_rate=24)
    return plans.execute(replace(clip, **fields)).estimate


def test_a_drive_adds_no_time_on_base_or_flash():
    """A drive costs 1.0 s on base and 0.3 s on Flash against a matched clip without one."""
    estimates = [minimax_h3_cuda_capabilities().estimate, flash_capabilities().estimate]

    assert all(estimate is not None and estimate.drive_adds_no_time for estimate in estimates)


@pytest.mark.parametrize("capabilities", [minimax_h3_cuda_capabilities(), flash_capabilities()])
def test_a_reference_clip_is_listed_media_and_an_audio_reference_takes_a_picture_or_a_clip(capabilities):
    mode = capabilities.mode("generate")
    clip, sound = mode.kind(VIDEO), mode.kind(AUDIO, REFERENCE)
    assert clip is not None and sound is not None
    assert (clip.maximum, clip.max_seconds, clip.min_seconds) == (1, 345 / 24, 22 / 24)
    assert sound.requires_any == (PICTURE, VIDEO) and sound.requires == ()
