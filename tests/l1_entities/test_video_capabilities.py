from dataclasses import asdict, replace

import pytest

from studio.l1_entities.errors import UnsupportedMode
from studio.l1_entities.reference import AUDIO, CLIP, KEYFRAME, PICTURE, SOURCE, VIDEO, ReferenceKind, ReferenceStrength
from studio.l1_entities.video_capabilities import VideoAdapter, VideoCapabilities, VideoMode, VideoShape
from tests.support.fakes import fake_video_capabilities


def capabilities():
    return VideoCapabilities(
        backend_id="demo",
        name="Demo video",
        badge="24 fps",
        description="A local video model.",
        shapes=(VideoShape("16:9", 960, 544), VideoShape("1:1", 768, 768)),
        default_shape_ratio="16:9",
        min_frames=9,
        max_frames=361,
        frame_step=8,
        duration_presets=(121, 241, 361),
        default_frames=121,
        frame_rate=24,
        max_references=8,
        min_reference_strength=0.05,
        max_reference_strength=1.0,
        reference_strength_step=0.05,
        default_reference_strength=1.0,
        min_seed=0,
        max_seed=2**32 - 1,
        min_dimension=256,
        max_dimension=1280,
        dimension_step=32,
    )


def test_video_capabilities_are_plain_data_for_the_page_and_controller():
    record = asdict(capabilities())

    assert record["backend_id"] == "demo"
    assert record["default_shape_ratio"] == "16:9"
    assert record["shapes"] == (
        {"ratio": "16:9", "width": 960, "height": 544},
        {"ratio": "1:1", "width": 768, "height": 768},
    )
    assert (record["min_frames"], record["max_frames"], record["frame_step"]) == (9, 361, 8)
    assert record["duration_presets"] == (121, 241, 361)
    assert (record["min_seed"], record["max_seed"]) == (0, 2**32 - 1)
    assert (
        record["min_reference_strength"],
        record["max_reference_strength"],
        record["reference_strength_step"],
        record["default_reference_strength"],
    ) == (0.05, 1.0, 0.05, 1.0)


def test_a_backend_with_no_modes_has_one_and_it_draws():
    """Every video backend before this one had a single way of working, and the form still
    draws that: no mode switch, no adapter picker, the run it always made."""
    capabilities = fake_video_capabilities()

    assert capabilities.modes == ()
    assert capabilities.mode("generate").label == "Generate"
    assert capabilities.mode("anything").needs_clip is False
    assert capabilities.adapters_for("edit") == ()


def test_a_mode_is_looked_up_by_id_and_an_unknown_one_is_refused():
    capabilities = replace(
        fake_video_capabilities(),
        modes=(VideoMode("edit", "Edit", needs_clip=True),),
    )

    with pytest.raises(UnsupportedMode, match="no generate mode"):
        capabilities.mode("generate")


def test_the_adapters_a_mode_offers_are_the_ones_declared_for_it():
    capabilities = replace(
        fake_video_capabilities(),
        adapters=(
            VideoAdapter("relight", "Relight", "hint", "edit", "relight.safetensors"),
            VideoAdapter("loop", "Loop", "hint", "generate", "loop.safetensors"),
        ),
    )

    assert [adapter.id for adapter in capabilities.adapters_for("edit")] == ["relight"]
    assert [adapter.id for adapter in capabilities.adapters_for("generate")] == ["loop"]


def test_an_adapter_declared_impossibly_is_refused_at_declaration():
    """A mode is generate or edit, a prompt is read, optional or refused, and an adapter that
    refuses a prompt cannot carry one: the page would otherwise offer a box the run rejects."""
    settled = VideoAdapter("x", "X", "hint", "edit", "x.safetensors")

    with pytest.raises(ValueError):
        replace(settled, mode="restore")
    with pytest.raises(ValueError):
        replace(settled, prompt_mode="sometimes")
    with pytest.raises(ValueError):
        replace(settled, prompt_mode="empty", prompt="say something")


def test_a_video_model_checks_lora_picks_against_its_offer():
    from studio.l1_entities.lora import Lora, LoraUse

    offered = replace(capabilities(), loras=(Lora("warm", "Warm"),), max_loras=1)

    assert offered.parse_loras([{"id": "warm"}], "generate") == (LoraUse("warm", 1.0),)
    assert offered.loras_with_audio is False
    with pytest.raises(ValueError, match="video model 'demo' offers LoRAs"):
        replace(capabilities(), loras=(Lora("warm", "Warm"),))
    with pytest.raises(ValueError, match="names modes it lacks: inpaint"):
        replace(offered, loras=(Lora("warm", "Warm", modes=("inpaint",)),))


def test_a_mode_exposes_the_reference_contract_it_derives():
    caps = replace(
        capabilities(),
        modes=(
            VideoMode(
                "generate",
                "Generate",
                max_references=2,
                max_pictures=9,
                accepts_audio=True,
                keyframes_at_ends=True,
                reference_audio=True,
            ),
        ),
    )

    references = caps.mode("generate").references

    assert [(kind.kind, kind.minimum, kind.maximum, kind.positions) for kind in references] == [
        (KEYFRAME, 0, 2, (0, -1)),
        (PICTURE, 0, 9, None),
        (AUDIO, 0, 1, None),
    ]
    assert references[0].strength == ReferenceStrength(0.05, 1.0, 1.0, 0.05)
    assert references[2].requires == (PICTURE,)
    assert references[2].role == "reference"


def test_a_mode_with_a_clip_exposes_the_clip_kind():
    caps = replace(capabilities(), modes=(VideoMode("edit", "Edit", needs_clip=True),))

    assert [(kind.kind, kind.minimum, kind.maximum) for kind in caps.mode("edit").references] == [(CLIP, 1, 1)]


def test_a_declared_video_contract_fills_the_fields_the_page_and_controller_read():
    mode = VideoMode(
        "generate",
        "Generate",
        references=(
            ReferenceKind(KEYFRAME, 1, 2, positions=(0, -1)),
            ReferenceKind(PICTURE, 0, 9),
        ),
    )

    built = replace(capabilities(), modes=(mode,)).mode("generate")

    assert (built.min_references, built.max_references, built.max_pictures, built.keyframes_at_ends) == (1, 2, 9, True)


def test_a_derived_track_that_is_no_reference_is_a_drive():
    caps = replace(capabilities(), modes=(VideoMode("generate", "Generate", accepts_audio=True),))

    (track,) = caps.mode("generate").references

    assert (track.kind, track.role, track.requires) == (AUDIO, "drive", ())
    assert caps.mode("generate").default_audio_role == "drive"


@pytest.mark.parametrize(
    ("fields", "default"), [({}, ""), ({"accepts_audio": True, "reference_audio": True}, "reference")]
)
def test_a_derived_mode_defaults_its_track_to_its_one_role(fields, default):
    caps = replace(capabilities(), modes=(VideoMode("generate", "Generate", max_pictures=1, **fields),))

    assert caps.mode("generate").default_audio_role == default


def test_a_declared_audio_kind_fills_the_older_audio_fields():
    drive = VideoMode("generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="drive"),))
    reference = VideoMode(
        "generate",
        "Generate",
        references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 1, role="reference")),
    )

    built_drive = replace(capabilities(), modes=(drive,)).mode("generate")
    built_reference = replace(capabilities(), modes=(reference,)).mode("generate")

    assert (built_drive.accepts_audio, built_drive.reference_audio) == (True, False)
    assert (
        replace(capabilities(), modes=(VideoMode("generate", "Generate", accepts_audio=True),))
        .mode("generate")
        .lists_media
        is False
    )
    assert (built_reference.accepts_audio, built_reference.reference_audio) == (True, True)


REFERENCE_TRACK = ReferenceKind(AUDIO, 0, 1, role="reference")
DRIVE_TRACK = ReferenceKind(AUDIO, 0, 1, role="drive")


@pytest.mark.parametrize("default", ["drive", "reference"])
@pytest.mark.parametrize("tracks", [(REFERENCE_TRACK, DRIVE_TRACK), (DRIVE_TRACK, REFERENCE_TRACK)])
def test_a_mode_with_both_roles_keeps_the_default_it_names_in_either_order(default, tracks):
    both = VideoMode(
        "generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9), *tracks), default_audio_role=default
    )

    built = replace(capabilities(), modes=(both,)).mode("generate")

    assert (built.default_audio_role, built.reference_audio) == (default, default == "reference")
    assert built.kind(AUDIO, "drive").role == "drive"
    assert built.kind(AUDIO, "reference").maximum == 1


def test_a_mode_with_both_roles_names_its_default():
    both = VideoMode("generate", "Generate", references=(REFERENCE_TRACK, DRIVE_TRACK))

    with pytest.raises(ValueError, match="names default_audio_role"):
        replace(capabilities(), modes=(both,))


def test_a_mode_cannot_default_to_a_role_it_lacks():
    drive = VideoMode("generate", "Generate", references=(DRIVE_TRACK,), default_audio_role="reference")

    with pytest.raises(ValueError, match="a role it lacks"):
        replace(capabilities(), modes=(drive,))


@pytest.mark.parametrize(("tracks", "default"), [((DRIVE_TRACK,), "drive"), ((REFERENCE_TRACK,), "reference")])
def test_a_mode_with_one_role_defaults_to_it(tracks, default):
    built = replace(capabilities(), modes=(VideoMode("generate", "Generate", references=tracks),)).mode("generate")

    assert built.default_audio_role == default


def test_a_copy_that_drops_its_track_keeps_no_default():
    drive = VideoMode("generate", "Generate", references=(DRIVE_TRACK,), default_audio_role="drive")
    built = replace(capabilities(), modes=(drive,)).mode("generate")

    silent = replace(capabilities(), modes=(replace(built, references=(ReferenceKind(PICTURE, 0, 9),)),))

    assert (silent.mode("generate").default_audio_role, silent.mode("generate").accepts_audio) == ("", False)


def test_a_mode_that_declares_no_audio_kind_takes_no_track():
    built = replace(
        capabilities(), modes=(VideoMode("generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9),)),)
    ).mode("generate")

    assert built.accepts_audio is False
    assert built.kind(AUDIO, "drive") is None
    assert built.kind(VIDEO) is None


def test_a_mode_reads_a_reference_clip_and_a_source_from_its_contract():
    mode = VideoMode(
        "extend",
        "Extend",
        references=(ReferenceKind(SOURCE, 1, 1, max_seconds=15.0), ReferenceKind(KEYFRAME, 0, 1, positions=(-1,))),
    )

    built = replace(capabilities(), modes=(mode,)).mode("extend")

    assert built.kind(SOURCE).max_seconds == 15.0
    assert built.kind(KEYFRAME).positions == (-1,)
    assert (built.keyframes_at_ends, built.max_references) == (False, 1)


def test_media_limits_default_to_one_clip_and_no_private_media():
    caps = capabilities()

    assert caps.max_media_megabytes == 64.0
    assert caps.private_media_reviewed is False
    assert VideoMode("generate", "Generate").max_media_references is None
    assert "max_media_megabytes" in asdict(caps)


def test_a_mode_that_takes_reference_clips_lists_media():
    clips = VideoMode("generate", "Generate", references=(ReferenceKind(VIDEO, 0, 3),))

    with pytest.raises(ValueError, match="lists media"):
        replace(capabilities(), modes=(clips,))
    assert replace(capabilities(), modes=(replace(clips, lists_media=True),)).mode("generate").lists_media is True


def test_a_copy_of_a_record_keeps_whether_its_modes_list_media():
    flags = replace(capabilities(), modes=(VideoMode("generate", "Generate", accepts_audio=True, max_pictures=9),))
    listing = replace(
        capabilities(),
        modes=(VideoMode("generate", "Generate", references=(ReferenceKind(VIDEO, 0, 3),), lists_media=True),),
    )

    assert replace(flags, name="Copy").modes == flags.modes
    assert replace(flags, default_reference_strength=0.5).mode("generate").lists_media is False
    assert replace(listing, name="Copy").mode("generate").lists_media is True


def test_the_media_budget_stays_inside_the_request_cap():
    with pytest.raises(ValueError, match="media budget"):
        replace(capabilities(), max_media_megabytes=65.0)


def test_a_mode_that_takes_more_audio_references_than_a_track_lists_media():
    sounds = VideoMode(
        "generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 3, role="reference"))
    )

    with pytest.raises(ValueError, match="3 audio references, so it lists media"):
        replace(capabilities(), modes=(sounds,))
    assert replace(capabilities(), modes=(replace(sounds, lists_media=True),)).mode("generate").kind(AUDIO).maximum == 3


def test_a_copy_builds_a_derived_contract_again_from_its_fields():
    built = replace(capabilities(), modes=(VideoMode("generate", "Generate", accepts_audio=True, max_pictures=9),))
    changed = replace(built.modes[0], reference_audio=True, max_pictures=3)

    copied = replace(built, modes=(changed,)).mode("generate")

    assert (copied.accepts_audio, copied.reference_audio, copied.max_pictures) == (True, True, 3)
    assert copied.kind(AUDIO).role == "reference"
    assert copied.kind(PICTURE).maximum == 3
    assert copied.derived_references is True


def test_a_copy_of_a_derived_contract_follows_a_new_strength():
    built = replace(capabilities(), modes=(VideoMode("generate", "Generate", max_references=2),))

    copied = replace(built, default_reference_strength=0.5).mode("generate")

    assert copied.kind(KEYFRAME).strength.default == 0.5


def test_a_declared_contract_is_not_derived():
    declared = VideoMode("generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9),))

    assert replace(capabilities(), modes=(declared,)).mode("generate").derived_references is False


def test_a_mode_leaves_its_sound_out_only_where_it_draws_a_new_clip():
    source = VideoMode("video_to_audio", "Video to audio", references=(ReferenceKind(SOURCE, 1, 1),))
    edit = VideoMode("edit", "Edit", needs_clip=True)
    modes = replace(
        fake_video_capabilities(), can_skip_audio=True, modes=(VideoMode("generate", "Generate"), edit, source)
    )

    assert [mode.can_skip_audio for mode in modes.modes] == [True, False, False]
    # A copy with another model value fills the modes again; a declared value stays.
    assert [mode.can_skip_audio for mode in replace(modes, can_skip_audio=False).modes] == [False, False, False]
    declared = replace(modes, modes=(VideoMode("generate", "Generate", can_skip_audio=False),))
    assert declared.modes[0].can_skip_audio is False


def test_a_mode_cannot_leave_its_sound_out_on_a_model_that_cannot():
    with pytest.raises(ValueError, match="model declares can_skip_audio"):
        replace(fake_video_capabilities(), modes=(VideoMode("generate", "Generate", can_skip_audio=True),))


@pytest.mark.parametrize(
    ("source", "canvas"),
    [
        ((960, 540), (960, 544)),  # on the grid, inside every limit
        ((1920, 1080), (1024, 576)),  # past 1280 a side and 768 x 768 pixels, scaled to fit both
        ((2560, 400), (1280, 192)),  # scaled to 1280 a side, then refused below
    ],
)
def test_a_source_is_read_on_its_own_canvas_within_the_models_limits(source, canvas):
    from studio.l1_entities.errors import InvalidJob

    capabilities = fake_video_capabilities()
    if min(canvas) < capabilities.min_dimension:
        with pytest.raises(InvalidJob, match="short side is at least 256 pixels"):
            capabilities.source_canvas(*source)
        return
    assert capabilities.source_canvas(*source) == canvas
    assert replace(capabilities, most_pixels=1920 * 1088).source_canvas(1920, 1080) == (1280, 704)


def test_a_mode_takes_the_models_lora_rule_for_a_driven_clip_until_it_declares_its_own():
    own = VideoMode("edit", "Edit", needs_clip=True, loras_with_audio=True)
    record = replace(capabilities(), modes=(VideoMode("generate", "Generate"), own), loras_with_audio=False)

    copy = replace(record, loras_with_audio=True)

    assert [mode.loras_with_audio for mode in record.modes] == [False, True]
    assert [mode.loras_with_audio for mode in replace(copy, loras_with_audio=False).modes] == [False, True]
    assert copy.mode("generate").loras_with_audio is True


def test_a_copy_that_swaps_its_one_role_takes_the_new_one():
    built = replace(capabilities(), modes=(VideoMode("generate", "Generate", references=(DRIVE_TRACK,)),))
    swapped = replace(built.mode("generate"), references=(ReferenceKind(PICTURE, 0, 9), REFERENCE_TRACK))

    assert replace(built, modes=(swapped,)).mode("generate").default_audio_role == "reference"


def test_a_copy_of_a_derived_mode_with_the_other_role_takes_it():
    built = replace(capabilities(), modes=(VideoMode("generate", "Generate", max_pictures=1, accepts_audio=True),))
    flipped = replace(built.mode("generate"), reference_audio=True)

    assert replace(built, modes=(flipped,)).mode("generate").default_audio_role == "reference"


def test_a_derived_mode_cannot_name_a_role_its_fields_do_not_give():
    named = VideoMode("generate", "Generate", accepts_audio=True, default_audio_role="reference")

    with pytest.raises(ValueError, match="a role it lacks"):
        replace(capabilities(), modes=(named,))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"source_label": True, "source_sound_label": "sometimes"}, "not one of"),
        ({"source_sound_label": "always"}, "set source_label"),
    ],
)
def test_a_mode_names_its_source_sound_by_a_known_rule_and_names_its_source(fields, message):
    edit = VideoMode("edit", "Edit", references=(ReferenceKind(SOURCE, 1, 1),), **fields)

    with pytest.raises(ValueError, match=message):
        replace(capabilities(), modes=(edit,))


def _video_refusal(attempt):
    from studio.l1_entities.errors import InvalidJob

    with pytest.raises(InvalidJob) as refused:
        attempt()
    return refused.value


def test_each_capability_refusal_keeps_its_english_and_carries_a_code():
    from types import SimpleNamespace

    from studio.l1_entities.lora import Lora
    from tests.support.refusals import unwritable

    loras = (Lora("early", "Early", keyframes=(1, 1)), Lora("late", "Late", keyframes=(2, 3)))
    offered = replace(
        fake_video_capabilities(),
        modes=(VideoMode("generate", "Generate"), VideoMode("extend", "Extend", takes_loras=False)),
        loras=loras,
        max_loras=2,
    )
    attempts = [
        lambda: offered.mode("sing"),
        lambda: offered.parse_loras([{"id": "early"}], "extend"),
        lambda: offered.with_loras(offered.mode("generate"), (SimpleNamespace(id="early"), SimpleNamespace(id="late"))),
        lambda: fake_video_capabilities().source_canvas(2560, 400),
    ]
    refusals = [_video_refusal(attempt) for attempt in attempts]

    assert [(str(error), error.code, error.values) for error in refusals] == [
        ("This video model has no sing mode.", "video.mode_unsupported", {"mode": "sing"}),
        ("This mode takes no LoRAs.", "video.no_loras", {}),
        ("The picked LoRAs need keyframe counts that do not overlap. Pick one of them.", "video.lora_keyframes", {}),
        (
            "This model takes a source clip whose short side is at least 256 pixels once it fits in 1280 pixels "
            "a side and 589824 pixels.",
            "video.source_too_small",
            {"low": "256", "high": "1280", "pixels": "589824"},
        ),
    ]
    assert [unwritable(error) for error in refusals] == [[]] * 4
