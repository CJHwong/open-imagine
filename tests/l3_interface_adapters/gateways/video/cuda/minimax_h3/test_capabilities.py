from dataclasses import replace

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import AUDIO, DRIVE, PICTURE, REFERENCE, SOURCE, VIDEO
from studio.l1_entities.video_estimate import estimate_clip
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    FLASH_CAPABILITIES,
    FLASH_ESTIMATE,
    GENERATE,
    MAX_FRAMES,
    MAX_PICTURES,
    MIN_CLIP_FRAMES,
    MIN_FRAMES,
    MOST_PIXELS,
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


def test_the_estimate_reads_a_full_run_from_its_measured_forward():
    """1024 x 576 at 124 frames took 380.8 s at 19 forwards: 17.86 s each and a 40.9 s tail. A
    full run is 8 forwards, as on the Mac, so about 184 s. The tail is a fifth of so short a run,
    and the plan rounds to 10 s, so the fit's 8% reads as 10% here."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(minimax_h3_cuda_capabilities().estimate, 1024, 576, 124)
    assert figure.steps == 8 and figure.total_seconds is not None
    assert abs(figure.total_seconds - (8 * 17.86 + 40.9)) / figure.total_seconds < 0.1
    # The largest clip on the full schedule, 2026-12-09 through the studio: 1590.8 s.
    largest = estimate_clip(minimax_h3_cuda_capabilities().estimate, 1280, 704, 345).total_seconds
    assert largest is not None and abs(largest - 1590.8) / 1590.8 < 0.05


def test_the_fast_estimate_counts_four_forwards():
    """1280 x 704 took 716.7 s at 19 forwards: 33.09 s each and an 87.5 s tail. Fast mode is 4
    forwards, so about 220 s, and the plan names no speedup in its excludes."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(minimax_h3_cuda_capabilities().estimate, 1280, 704, 124, fast_mode=True)
    assert figure.steps == 4 and figure.total_seconds is not None
    assert abs(figure.total_seconds - (4 * 33.09 + 87.5)) / figure.total_seconds < 0.08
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


def test_a_reference_track_adds_no_time_on_base_and_a_picture_beside_it_reads_at_or_above_the_run():
    """S5 row 10, 2026-12-09, warm, through the studio: a picture on the 512 edge and a 5.17 s
    reference track at 1024 x 576 x 124 on the full schedule took 190.3 s."""
    from studio.l1_entities.video_estimate import estimate_clip

    estimate = minimax_h3_cuda_capabilities().estimate
    assert estimate is not None and estimate.track_adds_no_time and estimate.guided_factor == 1.0
    # The plan prices a track on this model as no track, so the picture is what it charges.
    picture = estimate_clip(estimate, 1024, 576, 124, pictures=1).total_seconds
    assert picture is not None and 190.3 <= picture <= 190.3 * 1.15


def _form(mode):
    """A mode as the page draws it: its own time constants are not part of the form."""
    return replace(mode, estimate=None, lora_estimate=None)


def test_flash_keeps_the_base_form_without_fast_mode():
    flash, base = flash_capabilities(), minimax_h3_cuda_capabilities()
    assert (flash.shapes, flash.min_frames, flash.max_frames, [_form(mode) for mode in flash.modes]) == (
        base.shapes,
        base.min_frames,
        base.max_frames,
        [_form(mode) for mode in base.modes],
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
        (1280, 704, 345, 1146.8),
    ],
)
def test_the_flash_estimate_reads_each_measured_text_clip_at_or_above_its_run(width, height, frames, measured):
    """The fit reads each clip high, within 12%, and the largest 10.7% high. The figure rounds up
    to 10 s, which takes the 32.1 s clip to 40 s, so a short clip may read up to 10 s over."""
    from studio.l1_entities.video_estimate import estimate_clip

    figure = estimate_clip(flash_capabilities().estimate, width, height, frames)
    assert figure.steps == 6 and figure.total_seconds is not None
    assert measured <= figure.total_seconds <= measured + max(10, 0.12 * measured)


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
    assert (clip.maximum, clip.max_seconds, clip.min_seconds, sound.maximum) == (3, 345 / 24, 22 / 24, 3)
    assert sound.requires_any == (PICTURE, VIDEO) and sound.requires == ()


def test_a_picture_on_its_512_edge_costs_at_most_one_rounding_step_over_text():
    """Flash, W4, 2026-12-09, warm: one 512 x 512 picture alone on a 512 short edge, 512 x 288 x 73,
    took 17.6 s. Base in Fast mode, S4, 2026-12-09, warm, on Fast's 4 forwards: a 512 x 288 x 124
    text clip took 24.65 s. Each figure is at most its fit, and a picture adds one rounding step."""
    from studio.l1_entities.video_estimate import estimate_clip

    def figures(estimate, frames, fast):
        text = estimate_clip(estimate, 512, 288, frames, fast_mode=fast).total_seconds
        picture = estimate_clip(estimate, 512, 288, frames, pictures=1, fast_mode=fast).total_seconds
        assert text is not None and picture is not None and 0 <= picture - text <= 10
        return text, picture

    _, flash_picture = figures(flash_capabilities().estimate, 73, False)
    base_text, _ = figures(minimax_h3_cuda_capabilities().estimate, 124, True)
    assert flash_picture >= 17.6 and base_text >= 24.65


def test_a_picture_is_priced_as_a_16_by_9_picture_on_the_512_edge():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import PICTURE_EDGE, PICTURE_TOKENS

    assert (PICTURE_EDGE, PICTURE_TOKENS) == (512, 0.448)


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_video_to_audio_takes_one_source_no_longer_than_the_longest_clip(capabilities):
    mode = capabilities.mode("video_to_audio")
    source = mode.kind(SOURCE)
    assert (source.minimum, source.maximum, source.max_seconds) == (1, 1, MAX_FRAMES / 24)
    assert [kind.kind for kind in mode.references] == [SOURCE]
    assert MOST_PIXELS == 768 * 1344


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_both_cuda_backends_edit_a_source_with_pictures_and_no_keyframe(capabilities):
    edit = capabilities.mode("edit")

    assert [(kind.kind, kind.minimum, kind.maximum) for kind in edit.references] == [
        (SOURCE, 1, 1),
        (PICTURE, 0, MAX_PICTURES),
        (VIDEO, 0, 1),
        (AUDIO, 0, 1),
    ]
    assert edit.lists_media and edit.kind(AUDIO, REFERENCE).requires_any == ()
    source = edit.kind(SOURCE)
    assert (source.min_seconds, source.max_seconds) == (MIN_CLIP_FRAMES / 24, MAX_FRAMES / 24)
    # Edit takes LoRAs for Remake, whose table runs it on the FL2VA transformer.
    assert edit.sized_source and edit.source_label and edit.takes_loras
    assert edit.can_skip_audio is False


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_keyframes_beside_pictures_take_no_number_on_cuda(capabilities):
    generate = capabilities.mode("generate")
    assert generate.numbers_keyframes(0) and not generate.numbers_keyframes(1)


@pytest.mark.parametrize(("edge", "measured"), [(576, 451.3), (288, 217.7)])
def test_a_flash_edit_plan_reads_at_or_above_each_measured_warm_run_and_close_to_it(edge, measured):
    planned = estimate_clip(replace(FLASH_ESTIMATE, source_edge=edge), 1024, 576, 124, source=True).total_seconds

    assert planned is not None and measured <= planned <= measured * 1.06


@pytest.mark.parametrize(
    ("width", "height", "edge", "measured"),
    [(672, 384, 384, 227.0), (1024, 576, 288, 307.0), (1024, 576, 576, 585.0), (1280, 704, 704, 1102.0)],
)
def test_a_base_edit_plan_reads_at_or_above_each_measured_run(width, height, edge, measured):
    estimate = replace(_mode(CAPABILITIES, "edit").estimate, source_edge=edge)
    planned = estimate_clip(estimate, width, height, 124, source=True).total_seconds

    assert planned is not None and measured <= planned <= measured * 1.05


def _mode(capabilities, mode_id):
    return next(mode for mode in capabilities.modes if mode.id == mode_id)


# Spark, through the studio, warm, from the end of the first load: (width, height, source frames,
# new frames, seconds). The capabilities comment holds the table.
SOURCE_ROWS_MEASURED = {
    ("minimax_h3", "video_to_audio"): [
        (512, 288, 73, 0, 33.5),
        (1024, 576, 73, 0, 120.8),
        (1280, 704, 73, 0, 219.0),
        (512, 288, 124, 0, 54.5),
        (1280, 800, 345, 0, 2179.3),
        # The Spark calibration of 2026-12-10.
        (512, 288, 124, 0, 55.25),
        (512, 288, 345, 0, 166.12),
        (1280, 704, 124, 0, 416.37),
    ],
    ("minimax_h3_flash", "video_to_audio"): [
        (512, 288, 73, 0, 27.5),
        (1024, 576, 73, 0, 95.0),
        (1280, 704, 73, 0, 173.7),
        (512, 288, 124, 0, 45.3),
        (1280, 800, 345, 0, 1980.9),
    ],
    ("minimax_h3", "extend"): [
        (512, 288, 73, 73, 30.4),
        (1024, 576, 73, 73, 148.5),
        (1280, 704, 73, 73, 279.6),
        (512, 288, 124, 73, 31.5),
        # The Spark calibration of 2026-12-10, warm.
        (512, 288, 145, 124, 52.99),
        (1280, 704, 49, 124, 491.1),
        (1280, 704, 145, 124, 492.06),
        (1280, 704, 145, 328, 1790.31),
    ],
    ("minimax_h3_flash", "extend"): [
        (512, 288, 73, 73, 21.9),
        (1024, 576, 73, 73, 107.6),
        (1280, 704, 73, 73, 199.8),
        (512, 288, 124, 73, 26.1),
        (512, 288, 120, 73, 24.4),
    ],
}


def _source_plan(estimate, mode_id, width, height, source, new):
    if mode_id == "video_to_audio":
        return estimate_clip(estimate, width, height, source, source=True).total_seconds
    return estimate_clip(estimate, width, height, new, source=True, source_frames=source).total_seconds


@pytest.mark.parametrize(("backend", "mode_id"), list(SOURCE_ROWS_MEASURED))
def test_every_measured_source_run_reads_at_or_above_its_time(backend, mode_id):
    estimate = _mode(CAPABILITIES if backend == "minimax_h3" else FLASH_CAPABILITIES, mode_id).estimate

    for width, height, source, new, seconds in SOURCE_ROWS_MEASURED[backend, mode_id]:
        plan = _source_plan(estimate, mode_id, width, height, source, new)
        assert plan is not None and seconds <= plan <= seconds * 1.4, (width, height, source)


def test_flash_video_to_audio_steps_up_past_1280_by_704_and_nowhere_else():
    estimate = _mode(FLASH_CAPABILITIES, "video_to_audio").estimate
    flat = replace(estimate, large_canvas=(0, 1.0))

    assert _source_plan(estimate, "video_to_audio", 1280, 800, 345, 0) >= 1981
    assert _source_plan(flat, "video_to_audio", 1280, 800, 345, 0) < 1981
    for width, height, source, _, _ in SOURCE_ROWS_MEASURED["minimax_h3_flash", "video_to_audio"][:4]:
        assert _source_plan(estimate, "video_to_audio", width, height, source, 0) == _source_plan(
            flat, "video_to_audio", width, height, source, 0
        )


def test_main_remake_reads_at_or_above_its_run_less_the_first_load():
    estimate = _mode(CAPABILITIES, "edit").lora_estimate

    plan = estimate_clip(estimate, 832, 480, 226, source=True, forwards=6).total_seconds

    # spark-ops R2: 824.35 s cold, less the first load of about 135 s.
    assert plan is not None and 824.35 - 135 <= plan <= (824.35 - 135) * 1.1
    assert _mode(FLASH_CAPABILITIES, "edit").lora_estimate is None


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_the_source_modes_take_no_fast_mode(capabilities):
    for mode_id in ("edit", "extend", "video_to_audio"):
        assert "has no Fast mode" in _mode(capabilities, mode_id).no_fast
    assert not _mode(capabilities, "generate").no_fast


@pytest.mark.parametrize("order", [1, -1])
def test_a_track_without_a_role_stays_a_reference_whatever_order_the_kinds_take(order):
    declared = replace(GENERATE, references=GENERATE.references[::order])

    assert replace(CAPABILITIES, modes=(declared,)).mode("generate").default_audio_role == REFERENCE


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
@pytest.mark.parametrize("mode", ["extend", "video_to_audio"])
def test_a_source_run_refuses_a_lora_it_would_not_apply(capabilities, mode):
    from studio.l1_entities.lora import Lora

    offered = replace(capabilities, loras=(Lora("warm", "Warm"),), max_loras=1)

    with pytest.raises(InvalidJob, match=r"^This mode takes no LoRAs\.$"):
        offered.parse_loras([{"id": "warm"}], mode)
    assert offered.parse_loras([{"id": "warm"}], "generate")[0].id == "warm"


WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "
MP4 = b"\x00\x00\x00\x18ftypmp42"


def _b64(data: bytes) -> str:
    import base64

    return base64.b64encode(data).decode("ascii")


def _edit_body(*listed, **fields):
    body = {"mode": "edit", "prompt": "make it snow", "width": 512, "height": 288, "num_frames": 124}
    source = {"name": "source.mp4", "data": _b64(b"source")}
    return {**body, "frame_rate": 24, "source": source, "references": list(listed), **fields}


def _clip(name="walk.mp4", **fields):
    return {"kind": "video", "name": name, "data": _b64(MP4), **fields}


def _picture():
    return {"kind": "picture", "name": "cast.png", "image": _b64(_png())}


def _png() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (20, 40, 60)).save(buffer, format="PNG")
    return buffer.getvalue()


def _sound(name="rain.wav"):
    return {"kind": "audio", "name": name, "data": _b64(WAV)}


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_an_edit_takes_a_reference_clip_and_an_audio_reference_after_its_source(capabilities):
    """The source is a video reference in the packing, so an audio reference beside it alone has
    the visual reference diffusers asks for."""
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    job = video_job(_edit_body(_clip(with_sound=True), _sound()), capabilities)
    assert (len(job.clips), len(job.sounds), job.order) == (1, 1, (VIDEO, AUDIO))
    assert job.clips[0].with_sound and job.source is not None
    alone = video_job(_edit_body(_sound()), capabilities)
    assert len(alone.sounds) == 1 and not alone.clips


def test_an_edit_takes_one_clip_and_one_audio_reference_beside_its_source_until_more_are_measured():
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    with pytest.raises(InvalidJob, match="at most 1 reference clips"):
        video_job(_edit_body(_clip(), _clip("run.mp4")), CAPABILITIES)
    with pytest.raises(InvalidJob, match="at most 1 audio references"):
        video_job(_edit_body(_sound(), _sound("wind.wav")), CAPABILITIES)


def test_diffusers_total_of_twelve_references_holds_the_source_among_them():
    """before_encoder.py:175 counts every reference, so an edit's source takes one of the 12."""
    generate, edit = CAPABILITIES.mode("generate"), CAPABILITIES.mode("edit")
    assert (generate.max_media_references, edit.max_media_references) == (12, 11)
    edit_kinds = {(kind.kind, kind.role): kind.maximum for kind in edit.references}
    assert edit_kinds[(PICTURE, "")] + edit_kinds[(VIDEO, "")] + edit_kinds[(AUDIO, REFERENCE)] <= 11


def test_remake_takes_no_reference_clip_or_audio_reference_in_its_plan_as_its_run_refuses_them():
    """remake_payload refuses everything but the source and its painted frames, so a Remake plan
    refuses a listed clip, sound or picture too, even from a table that forgot `pictures = false`."""
    from studio.l1_entities.lora import Lora
    from studio.l3_interface_adapters.controllers.video_controller import plan_request
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import offer

    remake = Lora("remake", "Remake", modes=("edit",), keyframes=(1, 4))
    offered = offer(
        LoraFiles((LoraFile(remake, "remake.safetensors", transformer="fl2va"),), max_loras=1), CAPABILITIES
    )
    picks = {"loras": [{"id": "remake", "strength": 1.0}], "reference_count": 1}
    for listed, message in ((_clip(), "not 'video'"), (_sound(), "audio reference"), (_picture(), "takes no pictures")):
        with pytest.raises(InvalidJob, match=message):
            plan_request(_edit_body(listed, **picks), CAPABILITIES.backend_id, offered)
    assert plan_request(_edit_body(**picks), CAPABILITIES.backend_id, offered).mode == "edit"


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_both_cuda_backends_take_private_clips_sounds_and_sources_after_the_review(capabilities):
    """The child decodes every medium from memory and writes only the finished clip, inside the
    scratch folder StdioChild removes (test_child_privacy.py, test_child.py)."""
    assert capabilities.private_media_reviewed


def _generate_body(*listed, frames=73):
    body = {"mode": "generate", "prompt": "a fox", "width": 512, "height": 288, "num_frames": frames}
    return {**body, "frame_rate": 24, "references": list(listed)}


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_generate_takes_the_three_clips_and_three_sounds_the_spark_ran(capabilities):
    """Block B on 2026-12-11 ran every mix on Base and Flash: three 73-frame clips (B3), a
    picture with three sounds (B5) and a clip with its sound beside two sounds and a picture (B6)."""
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    three = video_job(_generate_body(_clip("a.mp4"), _clip("b.mp4"), _clip("c.mp4")), capabilities)
    assert len(three.clips) == 3
    sounds = video_job(
        _generate_body(_picture(), _sound("a.wav"), _sound("b.wav"), _sound("c.wav"), frames=124), capabilities
    )
    assert len(sounds.sounds) == 3
    mixed = (_clip(with_sound=True), _sound("a.wav"), _sound("b.wav"), _picture())
    assert video_job(_generate_body(*mixed, frames=124), capabilities).order == (VIDEO, AUDIO, AUDIO, PICTURE)
    with pytest.raises(InvalidJob, match="at most 3 reference clips"):
        video_job(_generate_body(*(_clip(f"{name}.mp4") for name in "abcd")), capabilities)


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_the_longest_clip_counts_as_the_widest_canvas_the_spark_ran(capabilities):
    """L1 on 2026-12-11: one 345-frame clip at 3.3:1, the widest canvas a clip takes at 288, ran
    on Base (floor 47.48 GiB) and Flash (63.76 GiB): 102 latent frames (5 x 20 + 2) of 154 cells,
    15,708 rows, whatever the clip's own shape."""
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    budget = capabilities.mode("generate").max_reference_rows
    assert budget is not None and (budget.clip_edge, budget.picture_edge) == (288, 512)
    assert budget.clip(345, 345) == 102 * 154 == 15_708
    assert len(video_job(_generate_body(_clip(), frames=345), capabilities).clips) == 1


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_three_clips_fit_the_budget_up_to_107_frames_and_not_at_124(capabilities):
    """B3's three 73-frame clips take 10,164 rows. Three clips at 107 frames take 3 x 32 x 154 =
    14,784; at 124 frames 3 x 37 x 154 = 17,094, past the budget of 16,858."""
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    clips = (_clip("a.mp4"), _clip("b.mp4"), _clip("c.mp4"))
    assert len(video_job(_generate_body(*clips), capabilities).clips) == 3
    assert len(video_job(_generate_body(*clips, frames=107), capabilities).clips) == 3
    with pytest.raises(InvalidJob, match=r"^These references take 17094 rows, and this model takes at most 16858\."):
        video_job(_generate_body(*clips, frames=124), capabilities)


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
def test_the_longest_clip_with_its_sound_fits_the_budget_exactly(capabilities):
    """A clip sent with its sound adds its sound's rows: 14.375 s at 40 latents a second, 575, on
    two channels, 1,150. The 345-frame clip with its sound takes 15,708 + 1,150 = 16,858 rows, the
    budget, and main took it. Three 107-frame clips with their sounds take 3 x (4,928 + 358) =
    15,858."""
    from studio.l3_interface_adapters.controllers.video_controller import video_job

    budget = capabilities.mode("generate").max_reference_rows
    assert budget is not None and budget.rows == budget.clip(345, 345) + budget.sound(345 / 24, 345 / 24) == 16_858
    assert len(video_job(_generate_body(_clip(with_sound=True), frames=345), capabilities).clips) == 1
    with pytest.raises(InvalidJob, match=r"^These references take 16859 rows, and this model takes at most 16858\."):
        budget.check(budget.rows + 1)
    clips = (_clip("a.mp4", with_sound=True), _clip("b.mp4", with_sound=True), _clip("c.mp4", with_sound=True))
    assert len(video_job(_generate_body(*clips, frames=107), capabilities).clips) == 3


def test_the_budget_counts_a_clip_on_the_edge_the_run_reads_it_on():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import on_edge

    budget = on_edge(CAPABILITIES, 576).mode("generate").max_reference_rows
    assert budget is not None and budget.clip_edge == 576 and budget.rows == 16_858


@pytest.mark.parametrize("record", (minimax_h3_cuda_capabilities, flash_capabilities), ids=("base", "flash"))
def test_a_lora_without_pictures_makes_a_roleless_track_the_soundtrack_on_cuda(record):
    # Generate names a reference as its default (decision D3), and a reference needs a picture.
    # A LoRA that takes the pictures away leaves only the drive a track can serve.
    from studio.l1_entities.lora import Lora, LoraUse
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import offer

    style = Lora("style", "Style", modes=("generate",), pictures=False)
    offered = offer(LoraFiles((LoraFile(style, "style.safetensors"),), max_loras=1), record())

    picked = offered.with_loras(offered.mode("generate"), (LoraUse("style", 1.0),))

    assert offered.mode("generate").default_audio_role == "reference"
    assert (picked.default_audio_role, picked.reference_audio) == ("drive", False)
