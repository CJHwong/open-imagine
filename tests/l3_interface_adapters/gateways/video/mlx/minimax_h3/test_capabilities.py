import base64
import io
from dataclasses import replace

import pytest
from PIL import Image

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import AUDIO, DRIVE, REFERENCE, VIDEO, ReferenceKind
from studio.l1_entities.video_estimate import estimate_clip
from studio.l3_interface_adapters.controllers.video_controller import plan_request, video_job
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    BASE_FORWARDS,
    BASE_REFERENCE_ROWS,
    CAPABILITIES,
    EDIT_REFERENCE_ROWS,
    FAST_FORWARDS,
    FLASH_CAPABILITIES,
    FLASH_REFERENCE_ROWS,
    GENERATE,
    REMAKE_FORWARDS,
    flash_capabilities,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway import _scaled_canvas

# The text runs measured for the Base estimate: width, height, frames, Fast mode, seconds.
# The fit took every run but 768 x 448 at 175 frames, which it never saw.
BASE_RUNS = (
    (512, 288, 73, False, 78.0),
    (512, 512, 124, False, 239.6),
    (768, 448, 124, False, 323.4),
    (768, 448, 175, False, 517.0),
    (1024, 576, 124, False, 699.8),
    (1024, 576, 175, False, 1172.45),
    (512, 288, 73, True, 51.8),
    (768, 448, 124, True, 177.1),
    (1024, 576, 124, True, 369.6),
)


def test_the_base_plan_stays_within_seven_percent_of_each_measured_run_and_the_held_out_one():
    for width, height, frames, fast, measured in BASE_RUNS:
        figure = estimate_clip(CAPABILITIES.estimate, width, height, frames, fast_mode=fast)

        assert figure.steps == (FAST_FORWARDS if fast else BASE_FORWARDS)
        assert figure.total_seconds is not None
        assert abs(figure.total_seconds - measured) / measured < 0.07, (width, height, frames, fast, figure)


def test_a_plan_names_the_first_picture_after_two_keyframes_as_picture_3():
    """The gateway sends the pictures after the keyframes, which the prompt numbers first."""
    from studio.l3_interface_adapters.controllers.video_controller import plan_request

    body = {"width": 512, "height": 288, "num_frames": 73, "frame_rate": 24, "reference_count": 2, "picture_count": 1}

    labels = plan_request(body, CAPABILITIES.backend_id, CAPABILITIES).reference_labels

    assert [(one.kind, one.labels) for one in labels] == [
        ("keyframe", ("<Picture 1>",)),
        ("keyframe", ("<Picture 2>",)),
        ("picture", ("<Picture 3>",)),
    ]


def _mode(capabilities, mode_id):
    return next(mode for mode in capabilities.modes if mode.id == mode_id)


# The office M5 Pro, through the studio, the load inside each run: (width, height, source frames,
# new frames, seconds). The capabilities comment holds the table and the owners.
MAC_SOURCE_ROWS = {
    ("minimax_h3", "video_to_audio"): [
        (768, 448, 73, 0, 288.6),
        (1024, 576, 73, 0, 479.6),
        (512, 288, 90, 0, 110.3),
    ],
    ("minimax_h3_flash", "video_to_audio"): [(512, 288, 73, 0, 91.3)],
    ("minimax_h3_flash", "extend"): [(512, 288, 73, 73, 99.5)],
    ("minimax_h3", "extend"): [
        (1024, 576, 73, 73, 635.0),
        (512, 288, 90, 73, 122.6),
        (512, 288, 103, 73, 119.4),
        (512, 288, 98, 73, 120.5),
        (1280, 704, 73, 73, 1123.0),
    ],
    ("minimax_h3", "edit"): [(672, 384, 73, 73, 463.5), (1024, 576, 73, 73, 1159.9), (1280, 704, 73, 73, 2193.2)],
    ("minimax_h3_flash", "edit"): [(1024, 576, 73, 73, 887.0)],
}


@pytest.mark.parametrize(("backend", "mode_id"), list(MAC_SOURCE_ROWS))
def test_every_measured_mac_source_run_reads_at_or_above_its_time(backend, mode_id):
    estimate = _mode(CAPABILITIES if backend == "minimax_h3" else FLASH_CAPABILITIES, mode_id).estimate

    for width, height, source, new, seconds in MAC_SOURCE_ROWS[backend, mode_id]:
        frames, kept = (source, 0) if mode_id == "video_to_audio" else (new, source)
        plan = estimate_clip(estimate, width, height, frames, source=True, source_frames=kept).total_seconds
        assert plan is not None and seconds <= plan <= seconds * 1.3, (width, height, source)


# The office calibration of 2026-12-10 (mac-ref, group 1): (mode, width, height, source frames,
# new frames, pictures, seconds). A bare edit at 512 x 288 reads 40% over its run; no constant and
# slope fix that without reading a larger edit under its run, so the bound here is looser.
MAC_CALIBRATION = (
    ("extend", 512, 288, 73, 73, 0, 133.32),
    ("extend", 512, 288, 145, 73, 0, 125.2),
    ("extend", 1280, 704, 73, 73, 0, 1195.33),
    ("extend", 1280, 704, 145, 73, 0, 1164.81),
    ("extend", 704, 1280, 73, 73, 0, 1148.74),
    ("video_to_audio", 512, 288, 73, 0, 0, 108.43),
    ("video_to_audio", 512, 288, 124, 0, 0, 172.91),
    ("video_to_audio", 1280, 704, 73, 0, 0, 763.79),
    ("video_to_audio", 1280, 704, 124, 0, 0, 1737.33),
    ("edit", 512, 288, 73, 73, 0, 206.76),
    ("edit", 512, 288, 73, 73, 1, 214.09),
    ("edit", 512, 288, 73, 73, 9, 494.49),
)


@pytest.mark.parametrize(("mode_id", "width", "height", "source", "new", "pictures", "seconds"), MAC_CALIBRATION)
def test_every_calibration_run_reads_at_or_above_its_time(mode_id, width, height, source, new, pictures, seconds):
    estimate = _mode(CAPABILITIES, mode_id).estimate
    frames, kept = (source, 0) if mode_id == "video_to_audio" else (new, source)

    clip = estimate_clip(estimate, width, height, frames, source=True, source_frames=kept, pictures=pictures)

    assert clip.total_seconds is not None and seconds <= clip.total_seconds <= seconds * 1.5
    assert "Pictures" not in clip.excludes


# Each record a model publishes: Flash builds the one with its picture pack apart from the one
# without, so a term set on one of them alone shows here.
RECORDS = {
    "minimax_h3": (CAPABILITIES,),
    "minimax_h3_flash": (FLASH_CAPABILITIES, flash_capabilities(True)),
}


@pytest.mark.parametrize("backend", list(RECORDS))
def test_a_picture_is_priced_on_an_edit_of_either_model(backend):
    for capabilities in RECORDS[backend]:
        clip = estimate_clip(_mode(capabilities, "edit").estimate, 512, 288, 73, source=True, pictures=1)
        assert "Pictures" not in clip.excludes, capabilities.backend_id


# The office calibration of 2026-12-11 (mac-ref, block 2), every run cold: (backend, mode, width,
# height, source frames, new frames, pictures, seconds).
MAC_BLOCK_2 = (
    ("minimax_h3", "video_to_audio", 704, 1280, 73, 0, 0, 785.8),
    ("minimax_h3_flash", "extend", 1280, 704, 145, 73, 0, 840.49),
    ("minimax_h3_flash", "video_to_audio", 1280, 704, 124, 0, 0, 1201.41),
    ("minimax_h3_flash", "edit", 1280, 704, 73, 73, 0, 1557.03),
    ("minimax_h3_flash", "edit", 1280, 704, 73, 73, 9, 2065.88),
    ("minimax_h3", "edit", 1280, 704, 73, 73, 0, 2062.15),
    ("minimax_h3", "edit", 1280, 704, 73, 73, 9, 2747.3),
)


@pytest.mark.parametrize(
    ("backend", "mode_id", "width", "height", "source", "new", "pictures", "seconds"),
    MAC_BLOCK_2,
    ids=lambda value: str(value),
)
def test_every_block_2_run_reads_at_or_above_its_time(backend, mode_id, width, height, source, new, pictures, seconds):
    frames, kept = (source, 0) if mode_id == "video_to_audio" else (new, source)

    for capabilities in RECORDS[backend]:
        estimate = _mode(capabilities, mode_id).estimate
        clip = estimate_clip(estimate, width, height, frames, source=True, source_frames=kept, pictures=pictures)
        assert clip.total_seconds is not None and seconds <= clip.total_seconds <= seconds * 1.3, capabilities
        assert "Pictures" not in clip.excludes


def test_mac_remake_reads_at_or_above_its_run():
    estimate = _mode(CAPABILITIES, "edit").lora_estimate

    plan = estimate_clip(estimate, 1024, 576, 73, source=True, forwards=REMAKE_FORWARDS).total_seconds

    # mac-ref O6: 974.9 s, the load inside it.
    assert plan is not None and 974.9 <= plan <= 974.9 * 1.05
    assert _mode(FLASH_CAPABILITIES, "edit").lora_estimate is None


@pytest.mark.parametrize("source", [(512, 288), (1920, 1080), (1080, 1920), (1300, 300), (640, 360)])
def test_a_plan_reads_a_source_on_the_canvas_the_gateway_reads_it_on(source):
    assert CAPABILITIES.source_canvas(*source) == _scaled_canvas(*source)


def test_a_track_without_a_role_stays_a_drive_once_the_mode_takes_audio_references_in_any_order():
    sound = ReferenceKind(AUDIO, 0, 3, role=REFERENCE)
    for references in ((sound, *GENERATE.references), (*GENERATE.references, sound)):
        declared = replace(GENERATE, references=references, lists_media=True)
        assert replace(CAPABILITIES, modes=(declared,)).mode("generate").default_audio_role == DRIVE


def _kinds(mode):
    return [(kind.kind, kind.role, kind.minimum, kind.maximum) for kind in mode.references]


def test_generate_takes_clips_and_sounds_up_to_the_engine_s_limits_beside_its_keyframes_and_drive():
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import references

    generate = CAPABILITIES.mode("generate")

    assert _kinds(generate) == [
        ("keyframe", "", 0, 3),
        ("picture", "", 0, references.MAX_PICTURES),
        ("video", "", 0, references.MAX_CLIPS),
        ("audio", REFERENCE, 0, references.MAX_SOUNDS),
        ("audio", DRIVE, 0, 1),
    ]
    assert generate.max_media_references == references.MAX_REFERENCES and generate.lists_media
    assert generate.clips_with_keyframes and generate.default_audio_role == DRIVE
    # diffusers refuses a sound alone, so a sound needs a picture or a clip.
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
        REFERENCE_CLIPS,
        REFERENCE_SOUNDS,
    )

    assert generate.kind(AUDIO, REFERENCE) is REFERENCE_SOUNDS and generate.kind("video") is REFERENCE_CLIPS
    assert REFERENCE_SOUNDS.requires_any == ("picture", "video")
    # The worker refuses a clip with no 17 n + 5 length in it.
    assert REFERENCE_CLIPS.min_seconds == references.MIN_CLIP_FRAMES / 24 == 22 / 24


def test_an_edit_takes_one_clip_fewer_than_generate_because_its_source_is_the_first():
    edit = CAPABILITIES.mode("edit")

    assert _kinds(edit)[1:] == [
        ("keyframe", "", 0, 3),
        ("picture", "", 0, 9),
        ("video", "", 0, 2),
        ("audio", REFERENCE, 0, 3),
    ]
    assert edit.max_media_references == 11 and edit.lists_media
    assert edit.clips_with_keyframes and edit.pictures_with_keyframes and edit.numbered_keyframes


def test_flash_without_its_reference_pack_lists_no_clip_or_sound_and_with_it_lists_both():
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import flash_capabilities

    plain = FLASH_CAPABILITIES.mode("generate")
    assert _kinds(plain) == [("keyframe", "", 0, 3), ("audio", DRIVE, 0, 1)]
    assert not plain.lists_media and not plain.clips_with_keyframes and plain.max_media_references is None
    assert plain.max_reference_rows is None
    # With the pack, Flash takes what Base takes, within its own rows.
    packed = flash_capabilities(True).mode("generate")
    assert replace(packed, max_reference_rows=None) == replace(CAPABILITIES.mode("generate"), max_reference_rows=None)


def test_an_mlx_edit_refuses_a_track_without_a_role_because_on_mlx_that_means_a_drive():
    edit = CAPABILITIES.mode("edit")

    # The edit's only role is a reference, but it never reads a role-less track as one.
    assert edit.audio_role_required and edit.default_audio_role == REFERENCE
    assert not CAPABILITIES.mode("generate").audio_role_required


# The controller holds only the bytes of a clip and a sound, so any bytes stand in for them.
SOUND_ENTRY = {"kind": "audio", "name": "rain.wav", "data": base64.b64encode(b"RIFF\x24\0\0\0WAVEfmt ").decode("ascii")}


def clip_entry(with_sound):
    data = base64.b64encode(b"\0\0\0\x18ftypmp42").decode("ascii")
    return {"kind": "video", "name": "walk.mp4", "data": data, "with_sound": with_sound}


def picture_entry(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 40, 60)).save(buffer, format="PNG")
    return {"kind": "picture", "name": "cast.png", "image": base64.b64encode(buffer.getvalue()).decode("ascii")}


# The largest mix each model ran to completion, in the order the run listed it, at 512 x 288 x 124.
def row_18_mix(pictures, clips, sounds):
    picture = picture_entry(910, 512)
    listed = []
    for number in range(max(clips, sounds)):
        listed.append(picture)
        if number < clips:
            listed.append(clip_entry(with_sound=number == 0))
        if number < sounds:
            listed.append(SOUND_ENTRY)
    listed += [picture] * (pictures - max(clips, sounds))
    return {"prompt": "A kite", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24, "references": listed}


def run_and_plan(capabilities, backend_id, body):
    def outcome(call):
        try:
            call()
        except InvalidJob as error:
            return str(error)
        return "accepted"

    return outcome(lambda: video_job(body, capabilities)), outcome(lambda: plan_request(body, backend_id, capabilities))


@pytest.mark.parametrize(
    ("capabilities", "backend_id", "mix", "rows"),
    [
        (CAPABILITIES, "minimax_h3", (6, 3, 3), BASE_REFERENCE_ROWS),
        (flash_capabilities(True), "minimax_h3_flash", (4, 2, 2), FLASH_REFERENCE_ROWS),
    ],
    ids=("base", "flash"),
)
def test_the_largest_mix_that_ran_is_the_limit_and_one_more_row_is_refused(capabilities, backend_id, mix, rows):
    body = row_18_mix(*mix)
    generate = capabilities.mode("generate")
    assert generate.max_reference_rows.rows == rows
    assert run_and_plan(capabilities, backend_id, body) == ("accepted", "accepted")

    # One row fewer is the same as one more row on the mix: both sides refuse it.
    tighter = replace(generate, max_reference_rows=replace(generate.max_reference_rows, rows=rows - 1))
    refusal = (
        f"These references take {rows} rows, and this model takes at most {rows - 1}. "
        "Remove a reference, or use a shorter or smaller one."
    )
    assert run_and_plan(replace(capabilities, modes=(tighter,)), backend_id, body) == (refusal, refusal)


def edit_body(references, width=512, height=288, **fields):
    source = {"name": "take.mp4", "data": base64.b64encode(b"\0\0\0\x18ftypmp42").decode("ascii")}
    return {
        "prompt": "A kite",
        "mode": "edit",
        "width": width,
        "height": height,
        "num_frames": 124,
        "frame_rate": 24,
        "source": source,
        "references": references,
        **fields,
    }


def tightened(capabilities, mode_id, rows):
    mode = capabilities.mode(mode_id)
    return replace(capabilities, modes=(replace(mode, max_reference_rows=replace(mode.max_reference_rows, rows=rows)),))


EDIT_CAPABILITIES = [(CAPABILITIES, "minimax_h3"), (flash_capabilities(True), "minimax_h3_flash")]


@pytest.mark.parametrize(("capabilities", "backend_id"), EDIT_CAPABILITIES, ids=("base", "flash"))
def test_an_edit_takes_the_largest_edit_mix_that_ran(capabilities, backend_id):
    # Row 15: an 832 x 480 picture, a clip without its sound and a sound, 6,560 rows.
    body = edit_body([picture_entry(832, 480), clip_entry(with_sound=False), SOUND_ENTRY])

    assert run_and_plan(capabilities, backend_id, body) == ("accepted", "accepted")
    refusal = over(6_560, 6_559)
    assert run_and_plan(tightened(capabilities, "edit", 6_559), backend_id, body) == (refusal, refusal)


@pytest.mark.parametrize(("capabilities", "backend_id"), EDIT_CAPABILITIES, ids=("base", "flash"))
def test_an_edit_still_takes_nine_pictures_and_one_more_row_is_refused(capabilities, backend_id):
    # Before clips and sounds an MLX edit took nine pictures; the widest take 9 x 1,024 rows.
    assert capabilities.mode("edit").max_reference_rows.rows == EDIT_REFERENCE_ROWS == 9_216
    run = edit_body([picture_entry(2048, 512)] * 9, width=1280, height=704)
    plan = edit_body([], width=1280, height=704, picture_count=9)
    assert run_and_plan(capabilities, backend_id, run) == ("accepted", "accepted")
    # A run needs the pictures themselves; the plan counts each one at 4:1.
    assert run_and_plan(capabilities, backend_id, plan)[1] == "accepted"

    narrower = tightened(capabilities, "edit", EDIT_REFERENCE_ROWS - 1)
    refusal = over(EDIT_REFERENCE_ROWS, EDIT_REFERENCE_ROWS - 1)
    assert run_and_plan(narrower, backend_id, run) == (refusal, refusal)
    assert run_and_plan(narrower, backend_id, plan)[1] == refusal


def over(total, rows):
    return (
        f"These references take {total} rows, and this model takes at most {rows}. "
        "Remove a reference, or use a shorter or smaller one."
    )


def test_flash_without_its_reference_pack_offers_no_clip_or_sound_on_any_mode():
    # Clips and sounds run only on h3-flash-ref-dit-q8, so the record of a folder without it lists
    # none, and its edit lists what an MLX edit listed before clips and sounds: a source and pictures.
    plain = flash_capabilities(False)
    for mode in plain.modes:
        assert mode.kind(VIDEO) is None, mode.id
        assert mode.kind(AUDIO, REFERENCE) is None, mode.id
    edit = plain.mode("edit")
    assert [kind.kind for kind in edit.references] == ["source", "picture"]
    assert not edit.lists_media and edit.max_media_references is None and not edit.audio_role_required
    assert edit.max_reference_rows is None


@pytest.mark.parametrize(("capabilities", "backend_id"), EDIT_CAPABILITIES, ids=("base", "flash"))
def test_an_mlx_edit_answers_a_track_without_a_role_as_it_always_has(capabilities, backend_id):
    # Main at 107c9ec1 answered these, before an edit took audio references. The texts are a contract.
    track = {"name": "voice.wav", "data": SOUND_ENTRY["data"]}
    sent = edit_body([], audio=track)
    planned = edit_body([], has_audio=True)
    edit_words = "An edit changes a clip. Audio is a Generate input."

    assert run_and_plan(capabilities, backend_id, sent) == (edit_words, edit_words)
    assert run_and_plan(capabilities, backend_id, planned)[1] == "This video model takes no audio track."
    # A track that names its role is an audio reference, which needs a picture or a clip beside it.
    named = edit_body([picture_entry(832, 480)], audio={**track, "role": "reference"})
    assert run_and_plan(capabilities, backend_id, named) == (
        "accepted",
        "accepted",
    )
