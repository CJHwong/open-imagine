import base64
import io
import re
from dataclasses import replace

import pytest
from PIL import Image

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.lora import Lora
from studio.l1_entities.reference import AUDIO, KEYFRAME, PICTURE, SOURCE, VIDEO, ReferenceKind
from studio.l1_entities.video_capabilities import VideoMode
from studio.l1_entities.video_job import VideoAudio, VideoClipReference, VideoPicture, VideoSource
from studio.l3_interface_adapters.controllers import video_media as media
from studio.l3_interface_adapters.controllers.video_controller import (
    SOURCE_SOUND_NOTE,
    plan_request,
    video_job,
    video_mode,
)
from tests.support.fakes import fake_video_capabilities
from tests.support.refusals import unwritable

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "
MP4 = b"\x00\x00\x00\x18ftypmp42"


def encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def png() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (20, 40, 60)).save(buffer, format="PNG")
    return encoded(buffer.getvalue())


def picture(name="cast.png"):
    return {"kind": "picture", "name": name, "image": png()}


def clip(name="walk.mp4", **fields):
    return {"kind": "video", "name": name, "data": encoded(MP4), **fields}


def sound(name="rain.wav"):
    return {"kind": "audio", "name": name, "data": encoded(WAV)}


def track(**fields):
    return {"name": "voice.wav", "data": encoded(WAV), **fields}


REFERENCE_GENERATE = VideoMode(
    "generate",
    "Generate",
    references=(
        ReferenceKind(PICTURE, 0, 9),
        ReferenceKind(VIDEO, 0, 3, max_seconds=10.0),
        ReferenceKind(AUDIO, 0, 3, role="reference", requires_any=(PICTURE, VIDEO)),
        ReferenceKind(AUDIO, 0, 1, role="drive"),
    ),
    max_media_references=12,
    lists_media=True,
    default_audio_role="reference",
)
EXTEND_MODE = VideoMode(
    "extend",
    "Extend",
    references=(ReferenceKind(SOURCE, 1, 1, max_seconds=15.0), ReferenceKind(KEYFRAME, 0, 1, positions=(-1,))),
    adds_frames=True,
)
SCORE_MODE = VideoMode("video_to_audio", "Video to audio", references=(ReferenceKind(SOURCE, 1, 1),))
SIZED_EDIT_MODE = VideoMode(
    "edit",
    "Edit",
    references=(ReferenceKind(SOURCE, 1, 1), ReferenceKind(PICTURE, 0, 9)),
    sized_source=True,
)


def capabilities(*modes, **fields):
    return replace(fake_video_capabilities(), modes=modes or (REFERENCE_GENERATE,), **fields)


def body(**overrides):
    values = {
        "prompt": "A kite",
        "width": 960,
        "height": 544,
        "num_frames": 145,
        "frame_rate": 24,
        "seed": 42,
        "request_id": "run-a",
    }
    values.update(overrides)
    return values


def source_body(mode, **overrides):
    values = {"prompt": "Rain on a tin roof", "mode": mode, "seed": 7, "request_id": "run-b"}
    values["source"] = {"name": "take.mp4", "data": encoded(MP4)}
    values.update(overrides)
    return values


def test_listed_references_keep_their_order_across_kinds():
    job = video_job(
        body(pictures=[{"name": "first.png", "image": png()}], references=[clip(with_sound=True), sound(), picture()]),
        capabilities(),
    )

    assert job.order == ("picture", "video", "audio", "picture")
    assert [type(item) for item in job.reference_media()] == [
        VideoPicture,
        VideoClipReference,
        VideoAudio,
        VideoPicture,
    ]
    assert job.clips[0].with_sound is True


def test_a_request_without_clips_or_audio_references_keeps_no_order():
    job = video_job(body(references=[picture()]), capabilities())

    assert (job.order, job.clips, job.sounds) == ((), (), ())


def test_a_reference_clip_is_motion_only_by_default():
    assert video_job(body(references=[clip()]), capabilities()).clips[0].with_sound is False


@pytest.mark.parametrize(
    ("references", "message"),
    [
        ([clip(with_sound="yes")], "with_sound must be a boolean"),
        ([{"kind": "video", "data": encoded(MP4)}], "reference clip needs a name"),
        ([{"kind": "video", "name": "walk.mp4", "data": "%%%"}], "Could not read that reference clip"),
        ([{"kind": "video", "name": "walk.mp4"}], "Could not read that reference clip"),
        ([clip(), clip(), clip(), clip()], "at most 3 reference clips"),
        ([sound()], "picture or a reference clip beside it"),
        ([picture(), sound(), sound(), sound(), sound()], "at most 3 audio references"),
        ([{"kind": "audio", "name": "notes.txt", "data": encoded(b"plain text")}], "not audio"),
    ],
)
def test_a_listed_reference_is_checked_before_the_run(references, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(body(references=references), capabilities())


def test_a_reference_track_counts_against_the_audio_references():
    with pytest.raises(InvalidJob, match="at most 3 audio references"):
        video_job(
            body(references=[picture(), sound(), sound(), sound()], audio=track(role="reference")), capabilities()
        )


def test_every_reference_together_stays_under_the_mode_total():
    references = [picture(str(index)) for index in range(9)] + [clip(), clip(), clip(), sound()]

    with pytest.raises(InvalidJob, match="at most 12 references together"):
        video_job(body(references=references), capabilities())


def test_a_mode_built_from_flags_keeps_its_older_answers():
    older = VideoMode("generate", "Generate", accepts_audio=True, reference_audio=True, max_pictures=9)

    with pytest.raises(
        InvalidJob, match=r"This mode takes its audio as a track\. Send it in audio, not in references\."
    ):
        video_job(body(references=[picture(), sound()]), capabilities(older))
    with pytest.raises(InvalidJob, match="not 'video'"):
        video_job(body(references=[clip()]), capabilities(older))


def test_a_mode_that_declares_no_clip_refuses_one_as_before():
    pictures_only = VideoMode("generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9),))

    with pytest.raises(InvalidJob, match="not 'video'"):
        video_job(body(references=[clip()]), capabilities(pictures_only))


NO_PICTURES = VideoMode("generate", "Generate", references=(ReferenceKind(KEYFRAME, 0, 2),))
CLIP_EDIT = VideoMode("edit", "Edit", needs_clip=True)


@pytest.mark.parametrize(
    ("mode", "kind", "answer"),
    [
        (SIZED_EDIT_MODE, "source", "The source clip goes in source, not in references. Move it there."),
        (REFERENCE_GENERATE, "source", "This mode takes no source clip. Remove it from references."),
        (CLIP_EDIT, "clip", "The clip to edit goes in clip, not in references. Move it there."),
        (REFERENCE_GENERATE, "clip", "This mode takes no clip to edit. Remove it from references."),
        (
            REFERENCE_GENERATE,
            "image",
            'A video takes no image reference. Send the picture with kind "picture", or as a keyframe.',
        ),
        (
            NO_PICTURES,
            "image",
            "A video takes no image reference. Send it as a keyframe, or remove it from references.",
        ),
    ],
)
def test_a_kind_with_its_own_field_says_where_it_goes_or_that_the_mode_takes_none(mode, kind, answer):
    # The refusal never points at a field that would refuse the reference again, or drop it.
    from studio.l3_interface_adapters.controllers.video_controller import _split_references

    with pytest.raises(InvalidJob) as refused:
        _split_references([{"kind": kind}], mode)

    assert str(refused.value) == answer


@pytest.mark.parametrize("kind", [["x"], {"x": 1}, ["x"] * 1_000_000, "mystery", 3])
def test_a_kind_the_studio_does_not_know_is_refused_without_its_value(kind):
    # A list or a dict crashed the field lookup with a 500 once; the int never did. The refusal
    # names no client value: a five-megabyte kind would come back five megabytes long.
    answer = "references kind must be keyframe or picture."

    assert outcomes(REFERENCE_GENERATE, {"references": [{"kind": kind}]}) == (answer, answer)


def test_an_audio_reference_on_a_remake_says_to_remove_it():
    edit_body = source_body("edit", loras=[{"id": "remake"}], references=[pinned(12), sound()])

    with pytest.raises(InvalidJob) as refused:
        video_job(edit_body, remake_offer())

    assert str(refused.value) == "This mode takes no audio reference. Remove it from references."


def test_a_track_role_says_drive_or_reference():
    drive = video_job(body(audio=track(role="drive")), capabilities())
    reference = video_job(body(references=[picture()], audio=track(role="reference")), capabilities())

    assert drive.audio_role == "drive"
    assert reference.audio_role == "reference"
    assert reference.reference_media()[-1] == reference.audio


def test_a_track_without_a_role_keeps_the_meaning_of_its_runtime():
    drive_runtime = VideoMode("generate", "Generate", accepts_audio=True)
    reference_runtime = VideoMode("generate", "Generate", accepts_audio=True, reference_audio=True, max_pictures=9)

    assert video_job(body(audio=track()), capabilities(drive_runtime)).audio_role == "drive"
    assert video_job(body(references=[picture()], audio=track()), capabilities(reference_runtime)).audio_role == (
        "reference"
    )


@pytest.mark.parametrize(
    ("mode", "role", "message"),
    [
        (
            VideoMode("generate", "Generate", accepts_audio=True, max_pictures=9),
            "reference",
            "does not read an audio reference",
        ),
        (
            VideoMode("generate", "Generate", accepts_audio=True, reference_audio=True, max_pictures=9),
            "drive",
            "does not follow an audio track",
        ),
        (REFERENCE_GENERATE, "soundtrack", 'must be "drive" or "reference"'),
    ],
)
def test_a_role_the_runtime_does_not_declare_is_refused(mode, role, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(body(references=[picture()], audio=track(role=role)), capabilities(mode))


def test_a_runtime_drops_drive_by_its_capabilities_alone():
    reference_only = VideoMode(
        "generate",
        "Generate",
        references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 1, role="reference")),
    )

    assert video_job(body(references=[picture()], audio=track()), capabilities(reference_only)).audio_role == (
        "reference"
    )
    with pytest.raises(InvalidJob, match="does not follow an audio track"):
        video_job(body(references=[picture()], audio=track(role="drive")), capabilities(reference_only))


def test_a_reference_track_with_only_a_clip_beside_it_is_accepted():
    job = video_job(body(references=[clip()], audio=track(role="reference")), capabilities())

    assert job.reference_media() == (*job.clips, job.audio)


def test_reference_clips_and_keyframes_do_not_mix():
    keyframe = {"name": "first.png", "image": png(), "frame_index": 0, "strength": 1.0}
    mixed = replace(REFERENCE_GENERATE, references=(*REFERENCE_GENERATE.references, ReferenceKind(KEYFRAME, 0, 2)))

    with pytest.raises(InvalidJob, match="reference clips or keyframes, not both"):
        video_job(body(references=[keyframe, clip()]), capabilities(mixed))


def test_a_mode_that_declares_clips_with_keyframes_takes_both():
    keyframe = {"name": "first.png", "image": png(), "frame_index": 0, "strength": 1.0}
    both = replace(WITH_KEYFRAMES, clips_with_keyframes=True)

    job = video_job(body(references=[keyframe, clip()]), capabilities(both))
    planned = plan_request(body(references=[keyframe, clip()]), "video-fake", capabilities(both))

    assert (len(job.references), len(job.clips), planned.references) == (1, 1, 1)


def test_media_past_the_run_budget_are_refused():
    with pytest.raises(InvalidJob, match=r"add up to more than 0\.0001 MB"):
        video_job(body(references=[picture(), clip()]), capabilities(max_media_megabytes=0.0001))


def megabytes(size: int) -> float:
    return size / (1024 * 1024)


@pytest.mark.parametrize(
    "fields",
    [
        {"pictures": [{"name": "cast.png", "image": png()}]},
        {"references": [{"name": "first.png", "image": png(), "frame_index": 0, "strength": 1.0}]},
        {"references": [picture()]},
        {"audio": track(role="drive")},
    ],
)
def test_a_run_budgets_the_bytes_sent_in_every_field(fields):
    """The older fields count too: a still in `pictures`, a keyframe, and the audio track."""
    medium = next(iter(fields.values()))
    entry = medium[0] if isinstance(medium, list) else medium
    sent = len(base64.b64decode(entry.get("image") or entry.get("data")))

    keyed = replace(REFERENCE_GENERATE, references=(*REFERENCE_GENERATE.references, ReferenceKind(KEYFRAME, 0, 2)))

    with pytest.raises(InvalidJob, match="add up to more than"):
        video_job(body(**fields), capabilities(keyed, max_media_megabytes=megabytes(sent - 1)))
    video_job(body(**fields), capabilities(keyed, max_media_megabytes=megabytes(sent)))


def test_a_mode_without_listed_media_or_a_source_keeps_its_older_bound():
    """LTX and the checkpoint models list no media and take no source. Their run and their plan
    keep the request body cap as the only bound, as before the one media budget."""
    plain = VideoMode("generate", "Generate", accepts_audio=True, max_pictures=9)
    caps = capabilities(plain, max_media_megabytes=0.0001)
    request = body(pictures=[{"name": "cast.png", "image": png()}], audio=track())

    assert len(video_job(request, caps).pictures) == 1
    assert plan_request({**request, "references": [{"kind": "picture", "bytes": 10**9}]}, "video-fake", caps)


def test_a_source_mode_budgets_every_field_it_is_sent():
    keyframe = {"name": "last.png", "image": png(), "frame_index": 72, "strength": 1.0}
    request = source_body("extend", num_frames=73, references=[keyframe])

    with pytest.raises(InvalidJob, match="add up to more than"):
        video_job(request, capabilities(EXTEND_MODE, max_media_megabytes=megabytes(len(MP4))))


def test_the_base64_size_is_the_decoded_size():
    from studio.l3_interface_adapters.controllers.video_media import base64_size

    for data in (b"", b"a", b"ab", b"abc", b"abcd", WAV, MP4):
        assert base64_size(encoded(data)) == len(data)


def test_a_plan_budgets_what_the_run_budgets():
    sent = len(MP4) + len(WAV) * 2
    request = body(references=[clip(), sound()], audio=track())

    for budget, refused in ((sent - 1, True), (sent, False)):
        caps = capabilities(max_media_megabytes=megabytes(budget))
        assert [refuses(video_job, request, caps), refuses(plan_request, request, "video-fake", caps)] == [
            refused,
            refused,
        ]


def refuses(check, *arguments) -> bool:
    try:
        check(*arguments)
    except InvalidJob as error:
        assert "add up to more than" in str(error)
        return True
    return False


def test_a_plan_budgets_the_bytes_a_client_declares():
    declared = [{"kind": "video", "bytes": 600}, {"kind": "picture", "bytes": 400}]
    caps = capabilities(max_media_megabytes=megabytes(999))

    with pytest.raises(InvalidJob, match="add up to more than"):
        plan_request(body(references=declared), "video-fake", caps)
    assert plan_request(body(references=declared[:1]), "video-fake", caps).pictures == 0


def test_a_plan_counts_media_it_is_not_sent():
    references = [
        {"kind": "picture", "width": 512, "height": 512},
        {"kind": "picture", "result_id": "earlier-image"},
        {"kind": "video", "seconds": 4.5, "width": 512, "height": 288, "with_sound": True, "has_audio": True},
        {"kind": "audio", "result_id": "earlier-voice", "seconds": 3},
    ]

    planned = plan_request(body(references=references), "video-fake", capabilities())

    assert planned.pictures == 2
    assert [one.labels for one in planned.reference_labels] == [
        ("<Picture 1>",),
        ("<Picture 2>",),
        ("<Audio 1>", "<Video 1>"),
        ("<Audio 2>",),
    ]


def test_a_plan_takes_a_track_it_is_not_sent():
    planned = plan_request(body(audio={"result_id": "earlier-voice", "role": "drive"}), "video-fake", capabilities())

    assert (planned.audio, planned.audio_role) == (True, "drive")


def test_a_plan_checks_a_keyframe_it_is_not_sent():
    keyed = replace(REFERENCE_GENERATE, references=(ReferenceKind(KEYFRAME, 0, 2),))
    keyframe = {"result_id": "earlier-image", "frame_index": 0, "strength": 1.0}

    assert plan_request(body(references=[keyframe]), "video-fake", capabilities(keyed)).references == 1
    with pytest.raises(InvalidJob, match="frame_index must be between 0 and 144"):
        plan_request(body(references=[{**keyframe, "frame_index": 145}]), "video-fake", capabilities(keyed))


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"kind": "video", "seconds": 10.5}, "at most 10 s"),
        ({"kind": "video", "seconds": -1}, "seconds must be a number at or above 0"),
        ({"kind": "video", "seconds": True}, "seconds must be a number at or above 0"),
        ({"kind": "video", "width": 1.5}, "width must be a whole number at or above 0"),
        ({"kind": "picture", "height": "tall"}, "height must be a whole number at or above 0"),
        ({"kind": "video", "bytes": -1}, "bytes must be a whole number at or above 0"),
        ({"kind": "video", "has_audio": "yes"}, "has_audio must be a boolean"),
        ({"kind": "video", "with_sound": True, "has_audio": False}, "That reference clip has no sound"),
        ({"kind": "video", "result_id": ""}, "result_id must be an operation id"),
        ({"kind": "picture", "seconds": "long"}, "seconds must be a number at or above 0"),
    ],
)
def test_a_plan_checks_what_a_client_declares(entry, message):
    with pytest.raises(InvalidJob, match=message):
        plan_request(body(references=[entry]), "video-fake", capabilities())


def test_a_still_has_no_length_to_check():
    planned = plan_request(body(references=[{"kind": "picture", "seconds": 99}]), "video-fake", capabilities())

    assert planned.pictures == 1


def test_a_plan_checks_a_described_drive_track_against_the_drive_kind():
    capped = replace(
        REFERENCE_GENERATE,
        references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 1, role="drive", max_seconds=5.0)),
        default_audio_role="drive",
    )
    track = {"result_id": "earlier-voice", "role": "drive"}

    assert plan_request(body(audio={**track, "seconds": 5}), "video-fake", capabilities(capped)).audio
    with pytest.raises(InvalidJob, match="track of at most 5 s"):
        plan_request(body(audio={**track, "seconds": 5.5}), "video-fake", capabilities(capped))


def test_a_plan_checks_a_declared_track_length():
    capped = replace(
        REFERENCE_GENERATE,
        references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 3, role="reference", max_seconds=5.0)),
    )
    request = body(references=[picture(), {"kind": "audio", "seconds": 5.5}])

    with pytest.raises(InvalidJob, match="track of at most 5 s"):
        plan_request(request, "video-fake", capabilities(capped))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"references": [{"kind": "picture", "result_id": "earlier-image"}]}, "Each picture needs a name"),
        ({"references": [{"kind": "video", "seconds": 2, "bytes": 10}]}, "reference clip needs a name"),
        ({"references": [{"result_id": "earlier-image", "frame_index": 0, "strength": 1.0}]}, "needs a name"),
        ({"audio": {"result_id": "earlier-voice"}}, "audio track needs a name"),
    ],
)
def test_a_run_never_takes_a_medium_it_is_not_sent(fields, message):
    """A plan may describe a medium; a run reads the medium itself, and the declared facts
    never stand in for it."""
    keyed = replace(REFERENCE_GENERATE, references=(*REFERENCE_GENERATE.references, ReferenceKind(KEYFRAME, 0, 2)))
    with pytest.raises(Exception, match=message):
        video_job(body(**fields), capabilities(keyed))


def test_an_extend_keeps_its_source_and_counts_only_new_frames():
    job = video_job(source_body("extend", num_frames=73), capabilities(EXTEND_MODE))

    assert job.source == VideoSource("take.mp4", MP4)
    assert (job.width, job.height, job.num_frames, job.frame_rate) == (0, 0, 73, 24)


def test_the_record_and_not_the_mode_id_decides_who_takes_new_frames():
    keeps_length = replace(EXTEND_MODE, adds_frames=False)

    with pytest.raises(InvalidJob, match="takes its num_frames from the source clip"):
        video_job(source_body("extend", num_frames=73), capabilities(keeps_length))
    assert video_job(source_body("extend"), capabilities(keeps_length)).num_frames == 0
    grows = replace(SCORE_MODE, adds_frames=True)
    assert video_job(source_body("video_to_audio", num_frames=73), capabilities(grows)).num_frames == 73


def test_a_mode_with_fewer_frames_than_the_model_refuses_a_longer_run_before_it_starts():
    shorter = replace(EXTEND_MODE, max_frames=113)

    assert video_job(source_body("extend", num_frames=113), capabilities(shorter)).num_frames == 113
    with pytest.raises(InvalidJob, match="between 9 and 113"):
        video_job(source_body("extend", num_frames=121), capabilities(shorter))
    with pytest.raises(InvalidJob, match="between 9 and 113"):
        plan_request(source_body("extend", num_frames=121), "fake", capabilities(shorter))
    assert video_job(source_body("extend", num_frames=121), capabilities(EXTEND_MODE)).num_frames == 121


SIZE = {"width": 960, "height": 544, "num_frames": 145, "frame_rate": 24}


def test_an_edit_makes_the_clip_of_the_size_and_length_it_names():
    job = video_job(source_body("edit", **SIZE), capabilities(SIZED_EDIT_MODE, EXTEND_MODE))

    assert (job.width, job.height, job.num_frames, job.frame_rate) == (960, 544, 145, 24)
    assert job.source == VideoSource("take.mp4", MP4)
    assert job.mode == "edit"


def test_an_extend_with_the_size_an_edit_takes_is_still_refused():
    with pytest.raises(InvalidJob, match="takes its width, height, frame_rate from the source clip"):
        video_job(source_body("extend", **SIZE), capabilities(SIZED_EDIT_MODE, EXTEND_MODE))


def test_an_edit_size_is_checked_as_a_generate_size_is():
    with pytest.raises(InvalidJob, match="frame_rate must be 24"):
        video_job(source_body("edit", **{**SIZE, "frame_rate": 30}), capabilities(SIZED_EDIT_MODE))
    with pytest.raises(InvalidJob, match="width"):
        video_job(source_body("edit", **{**SIZE, "width": 961}), capabilities(SIZED_EDIT_MODE))


def test_a_plan_of_an_edit_reads_the_size_it_names():
    plan = plan_request(source_body("edit", **SIZE), "fake", capabilities(SIZED_EDIT_MODE))

    assert (plan.width, plan.height, plan.num_frames) == (960, 544, 145)


def test_a_job_names_the_mode_it_runs():
    assert video_job(body(), capabilities()).mode == "generate"
    assert video_job(source_body("extend", num_frames=73), capabilities(EXTEND_MODE)).mode == "extend"


def test_a_video_to_audio_run_takes_its_geometry_from_the_source():
    job = video_job(source_body("video_to_audio"), capabilities(SCORE_MODE))

    assert (job.width, job.height, job.num_frames) == (0, 0, 0)
    assert job.source == VideoSource("take.mp4", MP4)


@pytest.mark.parametrize(
    ("mode", "fields", "message"),
    [
        ("extend", {"num_frames": 73, "width": 960}, "takes its width from the source clip"),
        ("video_to_audio", {"num_frames": 73}, "takes its num_frames from the source clip"),
        ("video_to_audio", {"include_audio": False}, "This video model always makes its sound"),
        ("video_to_audio", {"source": None}, "needs a source clip"),
        ("video_to_audio", {"source": {"name": "take.mp4"}}, "Could not read that source clip"),
        ("video_to_audio", {"source": "take.mp4"}, "source clip must be an object"),
    ],
)
def test_a_source_run_is_checked_before_the_run(mode, fields, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(source_body(mode, **fields), capabilities(EXTEND_MODE, SCORE_MODE))


def test_a_source_clip_past_the_clip_limit_is_refused():
    with pytest.raises(InvalidJob, match="source clip is larger than"):
        video_job(source_body("video_to_audio"), capabilities(SCORE_MODE, max_clip_megabytes=0.000001))


def test_an_extend_places_its_ending_still_only_on_its_last_frame():
    still = {"name": "end.png", "image": png(), "strength": 1.0}

    job = video_job(
        source_body("extend", num_frames=73, references=[{**still, "frame_index": 72}]), capabilities(EXTEND_MODE)
    )
    assert job.references[0].frame_index == 72
    with pytest.raises(InvalidJob, match="only on frame 72"):
        video_job(
            source_body("extend", num_frames=73, references=[{**still, "frame_index": 0}]), capabilities(EXTEND_MODE)
        )


def test_a_source_belongs_to_a_source_mode():
    with pytest.raises(InvalidJob, match="belongs to an extend or a video-to-audio run"):
        video_job(body(source={"name": "take.mp4", "data": encoded(MP4)}, mode="generate"), capabilities())
    with pytest.raises(InvalidJob, match='Send "mode" with it'):
        video_mode({"source": {"name": "take.mp4"}})


@pytest.mark.parametrize(
    ("payload", "unpriced"),
    [
        (body(references=[clip()]), ("Reference clips",)),
        (body(references=[picture(), sound()]), ("Audio references",)),
        (source_body("video_to_audio"), ("Source clip",)),
        (source_body("extend", num_frames=73, source=None), ("Source clip",)),
        (body(references=[picture()], audio=track(role="reference")), ()),
    ],
)
def test_a_plan_names_the_media_no_figure_prices(payload, unpriced):
    planned = plan_request(payload, "video-fake", capabilities(REFERENCE_GENERATE, EXTEND_MODE, SCORE_MODE))

    assert planned.unpriced == unpriced


def test_a_plan_leaves_a_sized_source_to_the_model_that_may_price_it():
    planned = plan_request(source_body("edit", **SIZE), "video-fake", capabilities(SIZED_EDIT_MODE))
    kept = plan_request(source_body("video_to_audio"), "video-fake", capabilities(SCORE_MODE))

    assert (planned.unpriced, planned.source) == ((), True)
    assert (kept.unpriced, kept.source) == (("Source clip",), False)


def test_a_plan_counts_listed_media_like_a_run():
    with pytest.raises(InvalidJob, match="at most 3 reference clips"):
        plan_request(body(references=[clip()] * 4), "video-fake", capabilities())
    with pytest.raises(InvalidJob, match="picture or a reference clip beside it"):
        plan_request(body(references=[{"kind": "audio"}]), "video-fake", capabilities())


def test_a_plan_checks_a_source_it_is_sent():
    unreadable = source_body("video_to_audio", source={"name": "take.mp4", "data": "not base64!"})

    with pytest.raises(InvalidJob, match="Could not read that source clip"):
        plan_request(unreadable, "video-fake", capabilities(SCORE_MODE))


def test_a_plan_takes_a_source_it_is_not_sent_at_its_worst_case_with_a_note():
    """A source the plan is only told about plans as a described picture does: the plan leaves
    it out of the time and says so, and the memory figure takes the largest canvas."""
    described = source_body("video_to_audio", source={"name": "take.mp4"})

    planned = plan_request(described, "video-fake", capabilities(SCORE_MODE))

    assert planned.unpriced == ("Source clip",)
    assert planned.notes[-1].startswith("The plan read no size for the source clip")


def test_a_plan_reads_a_described_source_s_size_from_the_source_fields():
    sized = source_body(
        "video_to_audio",
        source={"name": "take.mp4", "bytes": 1000},
        source_width=960,
        source_height=544,
        source_frames=48,
        source_has_audio=True,
    )

    planned = plan_request(sized, "video-fake", capabilities(SCORE_MODE))

    assert (planned.width, planned.height, planned.num_frames, planned.unpriced) == (960, 544, 48, ())
    assert not any("source clip" in note for note in planned.notes)


def test_a_run_refuses_a_source_it_is_not_sent():
    with pytest.raises(InvalidJob, match="Could not read that source clip"):
        video_job(source_body("video_to_audio", source={"name": "take.mp4"}), capabilities(SCORE_MODE))


def test_an_audio_reference_that_requires_a_keyframe_finds_it():
    keyed = VideoMode(
        "generate",
        "Generate",
        references=(
            ReferenceKind(KEYFRAME, 0, 2),
            ReferenceKind(VIDEO, 0, 3),
            ReferenceKind(AUDIO, 0, 3, role="reference", requires=(KEYFRAME,)),
        ),
        lists_media=True,
    )
    keyframe = {"name": "first.png", "image": png(), "frame_index": 0, "strength": 1.0}

    job = video_job(body(references=[keyframe, sound()]), capabilities(keyed))

    assert len(job.sounds) == 1


def test_an_audio_reference_that_requires_a_picture_names_it():
    strict = VideoMode(
        "generate",
        "Generate",
        references=(ReferenceKind(VIDEO, 0, 3), ReferenceKind(AUDIO, 0, 3, role="reference", requires=(PICTURE,))),
        lists_media=True,
    )

    with pytest.raises(InvalidJob, match="needs a picture beside it"):
        video_job(body(references=[clip(), sound()]), capabilities(strict))


def test_an_unlisted_kind_is_refused_before_the_stills_are_read():
    flags = VideoMode("generate", "Generate", max_references=2, max_pictures=9)
    stray = {"name": "late.png", "image": png(), "frame_index": 9999, "strength": 1.0}

    with pytest.raises(InvalidJob, match="not 'video'"):
        video_job(body(references=[clip(), stray]), capabilities(flags))
    with pytest.raises(InvalidJob, match="not 'video'"):
        plan_request(body(references=[clip()]), "video-fake", capabilities(flags))


def test_a_plan_prices_a_track_in_the_role_it_always_had():
    drive_runtime = VideoMode("generate", "Generate", accepts_audio=True)

    planned = plan_request(body(audio=track(role="drive")), "video-fake", capabilities(drive_runtime))

    assert planned.audio is True


def test_a_plan_checks_a_role_like_a_run():
    with pytest.raises(InvalidJob, match='must be "drive" or "reference"'):
        plan_request(body(references=[picture()], audio=track(role="loud")), "video-fake", capabilities())


def test_a_plan_refuses_a_stray_source_like_a_run():
    with pytest.raises(InvalidJob, match="belongs to an extend or a video-to-audio run"):
        plan_request(
            body(mode="generate", source={"name": "take.mp4", "data": encoded(MP4)}), "video-fake", capabilities()
        )


def test_a_kind_named_in_requires_without_a_reader_name_still_answers():
    odd = VideoMode(
        "generate",
        "Generate",
        references=(ReferenceKind(VIDEO, 0, 3), ReferenceKind(AUDIO, 0, 3, role="reference", requires=(KEYFRAME,))),
        lists_media=True,
    )

    with pytest.raises(InvalidJob, match="needs a keyframe beside it"):
        video_job(body(references=[clip(), sound()]), capabilities(odd))


OFFSET_DRIVE = VideoMode(
    "generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="drive", start_offset=True),)
)


def test_a_drive_track_starts_where_the_request_says():
    assert video_job(body(audio=track(start_seconds=2.5)), capabilities(OFFSET_DRIVE)).audio_start_seconds == 2.5
    assert video_job(body(audio=track(start_seconds=3)), capabilities(OFFSET_DRIVE)).audio_start_seconds == 3.0
    assert video_job(body(audio=track()), capabilities(OFFSET_DRIVE)).audio_start_seconds == 0.0


@pytest.mark.parametrize(
    ("mode", "fields", "message"),
    [
        (OFFSET_DRIVE, {"start_seconds": -1}, "start_seconds must be a number of seconds at or above 0"),
        (OFFSET_DRIVE, {"start_seconds": True}, "start_seconds must be a number"),
        (OFFSET_DRIVE, {"start_seconds": "2"}, "start_seconds must be a number"),
        (REFERENCE_GENERATE, {"start_seconds": 2, "role": "drive"}, "starts every track at its beginning"),
        (REFERENCE_GENERATE, {"start_seconds": 2, "role": "reference"}, "starts every track at its beginning"),
    ],
)
def test_a_start_offset_is_checked_against_the_runtime(mode, fields, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(
            body(references=[picture()] if mode is REFERENCE_GENERATE else [], audio=track(**fields)),
            capabilities(mode),
        )


def test_a_plan_checks_a_start_offset_like_a_run():
    with pytest.raises(InvalidJob, match="starts every track at its beginning"):
        plan_request(
            body(audio=track(start_seconds=2)),
            "video-fake",
            capabilities(VideoMode("generate", "Generate", accepts_audio=True)),
        )
    assert plan_request(body(audio=track(start_seconds=2)), "video-fake", capabilities(OFFSET_DRIVE)).audio is True


DRIVE_FIRST = VideoMode(
    "generate",
    "Generate",
    references=(
        ReferenceKind(PICTURE, 0, 9),
        ReferenceKind(AUDIO, 0, 1, role="drive"),
        ReferenceKind(AUDIO, 0, 1, role="reference"),
    ),
    default_audio_role="drive",
)
WITH_KEYFRAMES = replace(REFERENCE_GENERATE, references=(*REFERENCE_GENERATE.references, ReferenceKind(KEYFRAME, 0, 2)))
KEYFRAME_ENTRY = {"name": "first.png", "image": png(), "frame_index": 0, "strength": 1.0}


@pytest.mark.parametrize(
    ("mode", "fields"),
    [
        (REFERENCE_GENERATE, {"audio": track(role="drive")}),
        (DRIVE_FIRST, {"audio": track(role="reference")}),
        (DRIVE_FIRST, {"audio": track()}),
        (WITH_KEYFRAMES, {"references": [KEYFRAME_ENTRY, clip()]}),
        (WITH_KEYFRAMES, {"references": [clip()], "audio": track(role="reference")}),
        (OFFSET_DRIVE, {"audio": track(start_seconds=float("nan"))}),
        (OFFSET_DRIVE, {"audio": track(start_seconds=float("inf"))}),
        (OFFSET_DRIVE, {"audio": track(start_seconds=10**400)}),
        (OFFSET_DRIVE, {"audio": track(start_seconds=1.5)}),
        (REFERENCE_GENERATE, {}),
        (REFERENCE_GENERATE, {"audio": track(role="drive", start_seconds=None)}),
        (REFERENCE_GENERATE, {"references": [picture()] * 9 + [clip()] * 3 + [sound()]}),
    ],
)
def test_a_plan_answers_as_the_run_does(mode, fields):
    def outcome(call):
        try:
            call()
        except InvalidJob as error:
            return str(error)
        return "accepted"

    run = outcome(lambda: video_job(body(**fields), capabilities(mode)))
    plan = outcome(lambda: plan_request(body(**fields), "video-fake", capabilities(mode)))

    assert plan == run


def test_a_start_offset_is_a_finite_number_sent_on_purpose():
    for value in (float("nan"), float("inf"), 10**400):
        with pytest.raises(InvalidJob, match="at or above 0"):
            video_job(body(audio=track(start_seconds=value)), capabilities(OFFSET_DRIVE))
    with pytest.raises(InvalidJob, match="starts every track at its beginning"):
        video_job(body(audio=track(role="drive", start_seconds=None)), capabilities(REFERENCE_GENERATE))


def test_a_plan_counts_a_reference_track_it_stands_in_for():
    one_sound = VideoMode(
        "generate",
        "Generate",
        references=(
            ReferenceKind(PICTURE, 0, 9),
            ReferenceKind(VIDEO, 0, 3),
            ReferenceKind(AUDIO, 0, 1, role="reference"),
        ),
        lists_media=True,
    )

    with pytest.raises(InvalidJob, match="at most 1 audio references"):
        plan_request(body(references=[picture(), sound()], has_audio=True), "video-fake", capabilities(one_sound))


def test_a_plan_leaves_a_result_source_to_the_run():
    named = source_body("video_to_audio", source={"result_id": "earlier"})

    planned = plan_request(named, "video-fake", capabilities(SCORE_MODE))
    assert planned.unpriced == ("Source clip",)
    assert planned.notes[-1].startswith("The plan read no size for the source clip")
    with pytest.raises(InvalidJob, match="belongs to an extend or a video-to-audio run"):
        plan_request(body(source={"result_id": "earlier"}), "video-fake", capabilities())


@pytest.mark.parametrize(
    ("fields", "role"),
    [
        ({"audio": track(role="drive")}, "drive"),
        ({"audio": track()}, "reference"),
        ({"has_audio": True}, "reference"),
        ({"has_audio": True, "audio_role": "drive"}, "drive"),
        ({"has_audio": True, "audio_role": "reference"}, "reference"),
        ({}, ""),
    ],
)
def test_a_plan_carries_the_role_of_its_track(fields, role):
    planned = plan_request(body(references=[picture()], **fields), "video-fake", capabilities())

    assert planned.audio_role == role


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"audio_role": "drive"}, "audio_role stands in with has_audio"),
        ({"has_audio": False, "audio_role": "drive"}, "audio_role stands in with has_audio"),
        ({"audio": track(), "audio_role": "drive"}, "audio_role stands in with has_audio"),
        ({"has_audio": True, "audio_role": "loud"}, 'The audio role must be "drive" or "reference"'),
    ],
)
def test_a_role_stand_in_is_checked(fields, message):
    with pytest.raises(InvalidJob, match=message):
        plan_request(body(references=[picture()], **fields), "video-fake", capabilities())


def test_a_role_stand_in_answers_as_the_track_does():
    reference_only = VideoMode("generate", "Generate", accepts_audio=True, reference_audio=True, max_pictures=9)
    sent = body(references=[picture()], has_audio=True, audio_role="drive")

    with pytest.raises(InvalidJob, match="does not follow an audio track"):
        plan_request(sent, "video-fake", capabilities(reference_only))


def test_a_plan_names_each_reference_as_the_prompt_will():
    sent = body(
        pictures=[{"name": "first.png", "image": png()}],
        references=[clip(with_sound=True), sound(), picture()],
        has_audio=True,
    )
    named = [(one.kind, one.labels) for one in plan_request(sent, "video-fake", capabilities()).reference_labels]

    assert named == [
        ("picture", ("<Picture 1>",)),
        ("video", ("<Audio 1>", "<Video 1>")),
        ("audio", ("<Audio 2>",)),
        ("picture", ("<Picture 2>",)),
        ("track", ("<Audio 3>",)),
    ]


def test_a_plan_names_stand_ins_and_numbered_keyframes():
    numbered = VideoMode(
        "generate", "Generate", max_references=2, max_pictures=9, pictures_with_keyframes=True, numbered_keyframes=True
    )
    sent = body(reference_count=2, picture_count=1)

    named = plan_request(sent, "video-fake", capabilities(numbered)).reference_labels

    assert [one.labels for one in named] == [("<Picture 1>",), ("<Picture 2>",), ("<Picture 3>",)]
    with pytest.raises(InvalidJob, match="with_sound must be a boolean"):
        plan_request(body(references=[clip(with_sound="yes")]), "video-fake", capabilities())


def test_a_silent_run_is_refused_from_the_record_in_one_wording():
    model = capabilities(VideoMode("generate", "Generate"), EXTEND_MODE, SCORE_MODE, can_skip_audio=True)

    assert video_job(body(include_audio=False), model).include_audio is False
    for silent in (
        source_body("extend", num_frames=73, include_audio=False),
        source_body("video_to_audio", include_audio=False),
    ):
        with pytest.raises(InvalidJob, match=r"This mode keeps its sound\. Turn the sound on\."):
            video_job(silent, model)


def test_a_silent_run_with_an_audio_reference_is_refused_like_one_with_a_track():
    model = capabilities(replace(REFERENCE_GENERATE, can_skip_audio=True), can_skip_audio=True)
    listed = body(references=[picture(), sound()], include_audio=False)

    with pytest.raises(InvalidJob, match="A clip that takes audio keeps its sound"):
        video_job(listed, model)
    with pytest.raises(InvalidJob, match="A clip that takes audio keeps its sound"):
        plan_request(listed, "video-fake", model)


def test_a_mode_whose_record_lists_no_keyframe_kind_refuses_one_by_name():
    keyframe = {"kind": "keyframe", "name": "end.png", "image": png(), "frame_index": 0}

    with pytest.raises(InvalidJob, match="This mode takes no keyframes"):
        video_job(source_body("video_to_audio", references=[keyframe]), capabilities(SCORE_MODE))
    with pytest.raises(InvalidJob, match="This mode takes no keyframes"):
        plan_request(source_body("video_to_audio", reference_count=1), "video-fake", capabilities(SCORE_MODE))


def test_keyframes_beside_pictures_lose_their_numbers_where_the_engine_hides_them():
    hidden = VideoMode(
        "generate",
        "Generate",
        max_references=3,
        max_pictures=9,
        pictures_with_keyframes=True,
        numbered_keyframes=True,
        numbered_keyframes_beside_pictures=False,
    )

    # Two keyframes and one cast picture: only the picture is <Picture 1>.
    beside = plan_request(body(reference_count=2, picture_count=1), "video-fake", capabilities(hidden))
    # With no picture, the keyframes are the pictures, in time order.
    alone = plan_request(body(reference_count=3), "video-fake", capabilities(hidden))

    assert [(one.kind, one.labels) for one in beside.reference_labels] == [("picture", ("<Picture 1>",))]
    assert [one.labels for one in alone.reference_labels] == [("<Picture 1>",), ("<Picture 2>",), ("<Picture 3>",)]


EDIT_MODE = VideoMode(
    "edit",
    "Edit",
    references=(ReferenceKind(SOURCE, 1, 1), ReferenceKind(PICTURE, 0, 3)),
    source_label=True,
)


def test_an_edit_names_its_source_first_and_its_pictures_after():
    planned = plan_request(source_body("edit", picture_count=2), "video-fake", capabilities(EDIT_MODE))

    assert [(one.kind, one.labels) for one in planned.reference_labels] == [
        ("source", ("<Video 1>",)),
        ("picture", ("<Picture 1>",)),
        ("picture", ("<Picture 2>",)),
    ]


def test_a_lora_that_names_its_modes_is_refused_in_another():
    from studio.l1_entities.lora import Lora

    remake = Lora("remake", "Remake", modes=("edit",))
    offered = capabilities(REFERENCE_GENERATE, EDIT_MODE, loras=(remake,), max_loras=1)

    assert video_job(source_body("edit", loras=[{"id": "remake"}]), offered).loras[0].id == "remake"
    with pytest.raises(InvalidJob, match=r"^LoRA remake runs only in edit\.$"):
        video_job(body(loras=[{"id": "remake"}]), offered)
    with pytest.raises(InvalidJob, match="runs only in edit"):
        plan_request(body(loras=[{"id": "remake"}]), "video-fake", offered)


def remake_offer():
    from studio.l1_entities.lora import Lora

    remake = Lora("remake", "Remake", modes=("edit",), keyframes=(1, 4), pictures=False)
    return capabilities(EDIT_MODE, loras=(remake,), max_loras=1)


def pinned(frame):
    return {"name": "paint.png", "image": png(), "frame_index": frame, "strength": 1.0}


def test_a_lora_adds_its_keyframes_to_an_edit_and_takes_its_pictures_away():
    job = video_job(source_body("edit", loras=[{"id": "remake"}], references=[pinned(12), pinned(40)]), remake_offer())

    assert [reference.frame_index for reference in job.references] == [12, 40]
    assert job.pictures == ()


@pytest.mark.parametrize(
    ("fields", "message"),
    (
        ({"references": [pinned(12)]}, "keyframe"),
        ({"loras": [{"id": "remake"}]}, "keyframe"),
        ({"loras": [{"id": "remake"}], "references": [pinned(n) for n in range(5)]}, "at most 4"),
        ({"loras": [{"id": "remake"}], "references": [pinned(12), picture()]}, "picture"),
    ),
)
def test_an_edit_takes_keyframes_only_from_a_lora_that_adds_them(fields, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(source_body("edit", **fields), remake_offer())


@pytest.mark.parametrize(
    "fields",
    [{"reference_count": 0, "source": None}, {"references": []}, {}],
)
def test_a_plan_refuses_a_remake_without_its_keyframes_as_the_run_does(fields):
    # The run reads the source; the plan reads reference_count or the keyframes themselves.
    run_body = source_body("edit", loras=[{"id": "remake"}])
    plan_body = source_body("edit", loras=[{"id": "remake"}], **fields)
    with pytest.raises(InvalidJob) as run:
        video_job(run_body, remake_offer())
    with pytest.raises(InvalidJob) as plan:
        plan_request(plan_body, "video-fake", remake_offer())

    assert str(plan.value) == str(run.value) == "This run needs at least 1 keyframe."


def test_a_plan_counts_the_keyframes_a_lora_adds():
    planned = plan_request(
        source_body("edit", loras=[{"id": "remake"}], reference_count=4, source=None), "video-fake", remake_offer()
    )

    assert planned.references == 4
    with pytest.raises(InvalidJob, match="between 0 and 4"):
        plan_request(
            source_body("edit", loras=[{"id": "remake"}], reference_count=5, source=None), "video-fake", remake_offer()
        )


def test_a_lora_without_pictures_keeps_the_mode_s_keyframes():
    from studio.l1_entities.lora import Lora

    plain = Lora("plain", "Plain", pictures=False)
    offered = capabilities(REFERENCE_GENERATE, loras=(plain,), max_loras=1)

    assert video_job(body(loras=[{"id": "plain"}]), offered).loras[0].id == "plain"
    with pytest.raises(InvalidJob, match="takes no pictures"):
        video_job(body(loras=[{"id": "plain"}], references=[picture()]), offered)


def test_a_mode_without_loras_refuses_a_pick_of_any_lora():
    from studio.l1_entities.lora import Lora

    silent = replace(SCORE_MODE, takes_loras=False)
    offered = capabilities(silent, loras=(Lora("warm", "Warm"),), max_loras=1)

    with pytest.raises(InvalidJob, match=r"^This mode takes no LoRAs\.$"):
        video_job(source_body("video_to_audio", loras=[{"id": "warm"}]), offered)


def test_loras_whose_keyframe_counts_do_not_overlap_are_refused():
    from studio.l1_entities.lora import Lora

    many = Lora("many", "Many", modes=("edit",), keyframes=(2, 3))
    few = Lora("few", "Few", modes=("edit",), keyframes=(0, 1))
    offered = capabilities(EDIT_MODE, loras=(many, few), max_loras=2)

    with pytest.raises(InvalidJob, match="do not overlap"):
        plan_request(source_body("edit", loras=[{"id": "many"}, {"id": "few"}], source=None), "video-fake", offered)


def test_a_keyframe_past_the_longest_source_is_refused_before_the_run():
    from studio.l1_entities.lora import Lora

    limited = replace(
        EDIT_MODE, references=(ReferenceKind(SOURCE, 1, 1, max_seconds=124 / 24), ReferenceKind(PICTURE, 0, 3))
    )
    offered = capabilities(limited, loras=(Lora("remake", "Remake", keyframes=(1, 4), pictures=False),), max_loras=1)

    assert video_job(source_body("edit", loras=[{"id": "remake"}], references=[pinned(123)]), offered).references
    with pytest.raises(InvalidJob, match="between 0 and 123"):
        video_job(source_body("edit", loras=[{"id": "remake"}], references=[pinned(124)]), offered)


SOURCE_SIZE = {"source_width": 1920, "source_height": 1080, "source_frames": 73}


def test_a_plan_prices_a_source_it_knows_the_size_of_on_the_canvas_the_model_reads():
    kept = plan_request(source_body("video_to_audio", **SOURCE_SIZE), "video-fake", capabilities(SCORE_MODE))
    extended = plan_request(
        source_body("extend", num_frames=73, **SOURCE_SIZE), "video-fake", capabilities(EXTEND_MODE)
    )

    # 1920 x 1080 passes 1280 a side and the largest size's 768 x 768 pixels, so it is scaled to fit both.
    assert (kept.width, kept.height, kept.num_frames, kept.source_frames) == (1024, 576, 73, 0)
    assert (kept.unpriced, kept.source) == ((), True)
    assert (extended.width, extended.height, extended.num_frames, extended.source_frames) == (1024, 576, 73, 73)
    assert (extended.unpriced, extended.source) == ((), True)


@pytest.mark.parametrize(
    ("mode", "fields", "message"),
    [
        ("video_to_audio", {"source_width": 640}, "source_width, source_height and source_frames together"),
        ("video_to_audio", {**SOURCE_SIZE, "source_frames": 0}, "source_frames must be a whole number above 0"),
        ("video_to_audio", {**SOURCE_SIZE, "source_width": "640"}, "source_width must be a whole number above 0"),
        ("video_to_audio", {**SOURCE_SIZE, "source_height": 100}, "short side is at least 256 pixels"),
        ("extend", {**SOURCE_SIZE, "num_frames": 73, "source_frames": 361}, "at most 15 s"),
        ("edit", {**SIZE, **SOURCE_SIZE}, "This mode takes no source_width, source_height, source_frames"),
    ],
)
def test_a_plan_checks_the_source_size_it_is_sent_as_the_run_checks_the_clip(mode, fields, message):
    with pytest.raises(InvalidJob, match=message):
        plan_request(source_body(mode, **fields), "video-fake", capabilities(SCORE_MODE, EXTEND_MODE, SIZED_EDIT_MODE))


def test_a_run_refuses_the_source_size_a_plan_takes():
    with pytest.raises(InvalidJob, match="source_frames only plans a run; send the source"):
        video_job(source_body("video_to_audio", source_frames=73), capabilities(SCORE_MODE))


def test_a_mode_without_fast_mode_refuses_it_before_the_gateway():
    slow = replace(SCORE_MODE, no_fast="This mode has no Fast mode. Turn Fast mode off.")
    offered = capabilities(slow, fast_mode=True)

    for check in (video_job, lambda payload, caps: plan_request(payload, "video-fake", caps)):
        with pytest.raises(InvalidJob, match="This mode has no Fast mode"):
            check(source_body("video_to_audio", fast_mode=True), offered)
    assert plan_request(source_body("video_to_audio"), "video-fake", offered).fast_mode is False


@pytest.mark.parametrize("default", ["drive", "reference"])
@pytest.mark.parametrize("roles", [("drive", "reference"), ("reference", "drive")])
def test_a_track_without_a_role_takes_the_named_default_whatever_order_the_kinds_take(default, roles):
    tracks = tuple(ReferenceKind(AUDIO, 0, 1, role=role) for role in roles)
    mode = VideoMode(
        "generate", "Generate", references=(ReferenceKind(PICTURE, 0, 9), *tracks), default_audio_role=default
    )
    record = capabilities(mode)

    run = video_job(body(references=[picture()], audio=track()), record)
    planned = plan_request(body(references=[picture()], audio=track()), "video-fake", record)
    stand_in = plan_request(body(picture_count=1, has_audio=True), "video-fake", record)

    assert (run.audio_role, planned.audio_role, stand_in.audio_role) == (default, default, default)


def outcomes(mode, fields, **record):
    """What the run and the plan of the same body answer: "accepted" or the refusal."""

    def outcome(call):
        try:
            call()
        except InvalidJob as error:
            return str(error)
        return "accepted"

    run = outcome(lambda: video_job(body(**fields), capabilities(mode, **record)))
    return run, outcome(lambda: plan_request(body(**fields), "video-fake", capabilities(mode, **record)))


TRACK_ALONE = "This video model needs a picture with an audio track. Add a picture of who or what to show."


@pytest.mark.parametrize(
    ("needs", "fields", "answer"),
    [
        ({}, {}, "accepted"),
        ({"requires": (PICTURE,)}, {}, TRACK_ALONE),
        ({"requires": (PICTURE,)}, {"references": [picture()]}, "accepted"),
        ({"requires": (PICTURE,)}, {"references": [KEYFRAME_ENTRY]}, "accepted"),
        (
            {"requires_any": (VIDEO,)},
            {"references": [picture()]},
            "An audio reference needs a reference clip beside it.",
        ),
        (
            {"requires": (PICTURE, VIDEO)},
            {"references": [picture()]},
            "An audio reference needs a reference clip beside it.",
        ),
        ({"requires": (PICTURE, VIDEO)}, {"references": [clip()]}, TRACK_ALONE),
        ({"requires_any": (VIDEO,)}, {"references": [clip()]}, "accepted"),
    ],
)
def test_a_reference_track_needs_what_its_kind_declares_and_a_keyframe_stands_for_a_picture(needs, fields, answer):
    mode = VideoMode(
        "generate",
        "Generate",
        references=(
            ReferenceKind(KEYFRAME, 0, 2),
            ReferenceKind(PICTURE, 0, 9),
            ReferenceKind(VIDEO, 0, 3),
            ReferenceKind(AUDIO, 0, 1, role="reference", **needs),
        ),
        lists_media=True,
        pictures_with_keyframes=True,
        clips_with_keyframes=True,
    )

    assert outcomes(mode, {**fields, "audio": track(role="reference")}) == (answer, answer)


@pytest.mark.parametrize(
    ("kinds", "fields", "answer"),
    [
        ((ReferenceKind(VIDEO, 1, 3),), {}, "This run needs at least 1 reference clip."),
        ((ReferenceKind(VIDEO, 2, 3),), {"references": [clip()]}, "This run needs at least 2 reference clips."),
        ((ReferenceKind(PICTURE, 1, 9),), {}, "This run needs at least 1 picture."),
        (
            (ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 2, 3, role="reference")),
            {"references": [picture(), sound()]},
            "This run needs at least 2 audio references.",
        ),
        (
            (ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 2, 3, role="reference")),
            {"references": [picture(), sound()], "audio": track(role="reference")},
            "accepted",
        ),
        ((ReferenceKind(AUDIO, 1, 1, role="drive"),), {}, "This run needs at least 1 drive track."),
        (
            (ReferenceKind(PICTURE, 0, 9), ReferenceKind(VIDEO, 0, 3, requires=(PICTURE,))),
            {"references": [clip()]},
            "A reference clip needs a picture beside it.",
        ),
        (
            (ReferenceKind(PICTURE, 0, 9), ReferenceKind(AUDIO, 0, 1, role="drive", requires=(PICTURE,))),
            {"audio": track()},
            "A drive track needs a picture beside it.",
        ),
        (
            (ReferenceKind(PICTURE, 0, 9), ReferenceKind(VIDEO, 0, 3, requires=(KEYFRAME,), requires_any=(PICTURE,))),
            {"references": [clip()]},
            "A reference clip needs a keyframe beside it.",
        ),
    ],
)
def test_every_listed_kind_keeps_its_minimum_and_what_it_needs_beside_it(kinds, fields, answer):
    mode = VideoMode("generate", "Generate", references=(ReferenceKind(KEYFRAME, 0, 2), *kinds), lists_media=True)

    assert outcomes(mode, fields) == (answer, answer)


LORA_ON_TRACK = "This video model cannot apply LoRAs to a clip that follows an audio track."


@pytest.mark.parametrize(
    ("model", "mode", "answer"),
    [
        (False, None, LORA_ON_TRACK),
        (True, None, "accepted"),
        (False, True, "accepted"),
        (True, False, LORA_ON_TRACK),
    ],
)
def test_a_mode_can_say_for_itself_whether_a_driven_clip_takes_loras(model, mode, answer):
    driven = VideoMode(
        "generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="drive"),), loras_with_audio=mode
    )
    fields = {"loras": [{"id": "plain", "strength": 1.0}], "audio": track()}

    assert outcomes(driven, fields, loras=(Lora("plain", "Plain"),), max_loras=1, loras_with_audio=model) == (
        answer,
        answer,
    )


SOUNDED_EDIT = replace(SIZED_EDIT_MODE, source_label=True, source_sound_label="when_present")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"source_has_audio": "yes"}, "source_has_audio must be a boolean"),
    ],
)
def test_a_plan_checks_the_source_sound_it_is_sent(fields, message):
    with pytest.raises(InvalidJob, match=message):
        plan_request(body(mode="edit", **fields), "video-fake", capabilities(SOUNDED_EDIT))


def test_a_mode_without_a_source_takes_no_source_sound():
    with pytest.raises(InvalidJob, match="takes no source_has_audio"):
        plan_request(body(source_has_audio=True), "video-fake", capabilities())


def test_a_run_reads_the_source_sound_off_the_clip_and_refuses_the_plan_field():
    with pytest.raises(InvalidJob, match="source_has_audio only plans a run; send the source"):
        video_job(body(mode="edit", source_has_audio=True), capabilities(SOUNDED_EDIT))


@pytest.mark.parametrize(("label", "sent", "first"), [("never", True, "<Video 1>"), ("always", False, "<Audio 1>")])
def test_a_source_sound_rule_other_than_when_present_ignores_what_the_plan_is_sent(label, sent, first):
    mode = replace(SOUNDED_EDIT, source_sound_label=label)
    planned = plan_request(body(mode="edit", source_has_audio=sent), "video-fake", capabilities(mode))

    assert (planned.reference_labels[0].labels[0], planned.notes) == (first, ())


@pytest.mark.parametrize(
    ("fields", "first", "notes"),
    [
        ({"source_has_audio": True}, "<Audio 1>", ()),
        ({"source_has_audio": False}, "<Video 1>", ()),
        ({}, "<Audio 1>", (SOURCE_SOUND_NOTE,)),
    ],
)
def test_a_when_present_source_sound_follows_the_plan_and_assumes_it_when_unsent(fields, first, notes):
    """A plan without source_has_audio names the sound as the runtime would for a clip with one,
    and says so; the engine-free suite must reach this, since the CUDA host skips the H3 tests."""
    planned = plan_request(body(mode="edit", **fields), "video-fake", capabilities(SOUNDED_EDIT))

    assert (planned.reference_labels[0].labels[0], planned.notes) == (first, notes)


# A budget for the listed references. The body is 145 frames at 24 fps: a clip of unknown size and
# length counts 42 latent frames on the widest 288 canvas, 154 cells; a sound counts 6.04 s, 484
# rows; the 32 x 24 test picture counts 21 x 16 cells at 512.
WORST_CLIP, WORST_SOUND, TEST_PICTURE = 42 * 154, 484, 21 * 16


def budgeted(rows):
    from studio.l1_entities.reference_rows import ReferenceRows

    return replace(REFERENCE_GENERATE, max_reference_rows=ReferenceRows(rows, clip_edge=288, picture_edge=512))


def over(total, rows):
    return f"These references take {total} rows, and this model takes at most {rows}. " + (
        "Remove a reference, or use a shorter or smaller one."
    )


@pytest.mark.parametrize(
    ("fields", "total"),
    [
        ({"references": [picture(), clip()]}, TEST_PICTURE + WORST_CLIP),
        ({"references": [picture(), clip(with_sound=True)]}, TEST_PICTURE + WORST_CLIP + WORST_SOUND),
        ({"references": [picture(), sound()]}, TEST_PICTURE + WORST_SOUND),
    ],
)
def test_a_run_and_its_plan_count_the_listed_references_alike(fields, total):
    assert outcomes(budgeted(total), fields) == ("accepted", "accepted")
    assert outcomes(budgeted(total - 1), fields) == (over(total, total - 1), over(total, total - 1))


@pytest.mark.parametrize(
    ("fields", "total"),
    [
        # A declared size and length do not change the count: the run cannot read them yet.
        ({"references": [picture(), clip(width=1280, height=720)]}, TEST_PICTURE + WORST_CLIP),
        ({"references": [picture(), clip(seconds=1.0)]}, TEST_PICTURE + WORST_CLIP),
        ({"references": [picture(), {**sound(), "seconds": 0.5}]}, TEST_PICTURE + WORST_SOUND),
        # The older pictures field counts each picture at its own size on both sides.
        ({"pictures": [picture()], "references": [clip()]}, TEST_PICTURE + WORST_CLIP),
    ],
)
def test_a_plan_counts_as_the_run_does_whatever_the_entries_declare(fields, total):
    assert outcomes(budgeted(total), fields) == ("accepted", "accepted")
    assert outcomes(budgeted(total - 1), fields) == (over(total, total - 1), over(total, total - 1))


def wide_png() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 16), (20, 40, 60)).save(buffer, format="PNG")
    return encoded(buffer.getvalue())


@pytest.mark.parametrize(
    "fields",
    [
        {"references": [picture(), {**picture(), "image": wide_png()}]},
        {"pictures": [{"name": "a.png", "image": png()}, {"name": "b.png", "image": wide_png()}]},
    ],
)
def test_a_plan_counts_each_picture_it_is_sent_at_that_picture_s_size(fields):
    # 32 x 24 takes 336 rows at 512 and 64 x 16 takes 1024: 1360 together, where two pictures
    # counted at their most would take 2048.
    total = TEST_PICTURE + 1024

    assert outcomes(budgeted(total), fields) == ("accepted", "accepted")
    assert outcomes(budgeted(total - 1), fields) == (over(total, total - 1), over(total, total - 1))


def test_a_plan_counts_a_picture_it_cannot_measure_at_the_widest():
    fields = {"picture_count": 2, "references": []}
    planned = plan_request(body(**fields), "video-fake", capabilities(budgeted(1024 * 2)))

    assert planned.pictures == 2
    assert planned.notes[-1].startswith("The reference budget counted each picture of picture_count as a 4:1")
    assert plan_request(body(**fields), "video-fake", capabilities()).notes == ()
    with pytest.raises(InvalidJob, match=over(2048, 2047)):
        plan_request(body(**fields), "video-fake", capabilities(budgeted(1024 * 2 - 1)))


def test_a_mode_without_a_budget_counts_nothing():
    assert outcomes(REFERENCE_GENERATE, {"references": [picture(), clip(with_sound=True), sound()]}) == (
        "accepted",
        "accepted",
    )


def test_a_reference_track_counts_inside_the_budget_and_a_drive_track_does_not():
    reference = {"references": [picture()], "audio": track(role="reference")}
    total = TEST_PICTURE + WORST_SOUND

    assert outcomes(budgeted(total - 1), reference) == (over(total, total - 1), over(total, total - 1))
    assert outcomes(budgeted(total), reference) == ("accepted", "accepted")
    # A plan that stands in for the track and the picture counts both at their most.
    planned = {"picture_count": 1, "has_audio": True, "audio_role": "reference"}
    assert outcomes(budgeted(1024 + WORST_SOUND), planned)[1] == "accepted"
    assert outcomes(budgeted(1024 + WORST_SOUND - 1), planned)[1] == over(1024 + WORST_SOUND, 1024 + WORST_SOUND - 1)
    assert outcomes(budgeted(TEST_PICTURE), {"references": [picture()], "audio": track(role="drive")}) == (
        "accepted",
        "accepted",
    )


def test_a_clip_kind_without_its_sound_refuses_a_clip_sent_with_it():
    silent = replace(
        REFERENCE_GENERATE,
        references=tuple(
            replace(kind, with_sound=False) if kind.kind == VIDEO else kind for kind in REFERENCE_GENERATE.references
        ),
    )
    answer = "This video model reads reference clip 2 without its sound. Turn its sound off."

    assert outcomes(silent, {"references": [picture(), clip(), clip(with_sound=True)]}) == (answer, answer)
    assert outcomes(silent, {"references": [picture(), clip()]}) == ("accepted", "accepted")
    assert outcomes(REFERENCE_GENERATE, {"references": [picture(), clip(with_sound=True)]}) == ("accepted", "accepted")


def test_only_a_video_kind_can_take_its_clips_without_their_sound():
    from studio.l1_entities.reference import ReferenceKind

    assert ReferenceKind(VIDEO, 0, 3).with_sound is True
    with pytest.raises(ValueError, match="only a video kind sets with_sound"):
        ReferenceKind(AUDIO, 0, 3, role="reference", with_sound=False)


SECRET = "private-subject"


def named(entry):
    return {**entry, "name": f"{SECRET}.{entry['name'].rsplit('.', 1)[-1]}"}


TRACK_NEEDS_PICTURE = VideoMode(
    "generate",
    "Generate",
    references=(
        ReferenceKind(KEYFRAME, 0, 2),
        ReferenceKind(PICTURE, 0, 9),
        ReferenceKind(AUDIO, 0, 1, role="reference", requires=(PICTURE,)),
    ),
    default_audio_role="reference",
)
SILENT_CLIPS = replace(
    REFERENCE_GENERATE, references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(VIDEO, 0, 3, with_sound=False))
)
TWO_CLIPS = VideoMode(
    "generate", "Generate", references=(ReferenceKind(KEYFRAME, 0, 2), ReferenceKind(VIDEO, 2, 3)), lists_media=True
)
CLIP_NEEDS_PICTURE = VideoMode(
    "generate",
    "Generate",
    references=(
        ReferenceKind(KEYFRAME, 0, 2),
        ReferenceKind(PICTURE, 0, 9),
        ReferenceKind(VIDEO, 0, 3, requires=(PICTURE,)),
    ),
    lists_media=True,
)


@pytest.mark.parametrize(
    ("mode", "fields", "answer"),
    [
        (
            SILENT_CLIPS,
            {"references": [named(picture()), named(clip()), named(clip(with_sound=True))]},
            "This video model reads reference clip 2 without its sound. Turn its sound off.",
        ),
        (budgeted(1), {"references": [named(picture()), named(clip())]}, over(TEST_PICTURE + WORST_CLIP, 1)),
        (
            budgeted(1),
            {"references": [named(picture())], "audio": named(track(role="reference"))},
            over(TEST_PICTURE + WORST_SOUND, 1),
        ),
        (TWO_CLIPS, {"references": [named(clip())]}, "This run needs at least 2 reference clips."),
        (CLIP_NEEDS_PICTURE, {"references": [named(clip())]}, "A reference clip needs a picture beside it."),
        (TRACK_NEEDS_PICTURE, {"audio": named(track(role="reference"))}, TRACK_ALONE),
    ],
)
def test_no_refusal_names_a_file_the_request_sent(mode, fields, answer):
    # Each refusal is the exact text: where it names a reference, it names it by number.
    assert outcomes(mode, fields) == (answer, answer)
    assert SECRET not in answer


def test_a_plan_reads_a_clip_and_a_sound_it_is_sent_as_the_run_does():
    junk = {**sound(), "data": encoded(b"AAAA")}
    refused = outcomes(REFERENCE_GENERATE, {"references": [picture(), junk]})

    assert refused[0] == refused[1] != "accepted"
    small = outcomes(REFERENCE_GENERATE, {"references": [picture(), clip()]}, max_clip_megabytes=0.00001)
    assert small == ("The reference clip is larger than 1e-05 MB.",) * 2


def test_a_source_mode_cuts_references_to_the_frames_the_run_knows():
    # The run reads no source length, so it cuts a clip to the model's longest 361 frames; a plan
    # that knows the source is 73 frames long counts as the run does.
    from studio.l1_entities.reference_rows import ReferenceRows

    rows = (5 * ((361 - 5) // 17) + 2) * 154
    scored = VideoMode(
        "video_to_audio",
        "Score",
        references=(ReferenceKind(SOURCE, 1, 1), ReferenceKind(PICTURE, 0, 9), ReferenceKind(VIDEO, 0, 3)),
        lists_media=True,
        max_reference_rows=ReferenceRows(TEST_PICTURE + rows - 1, clip_edge=288, picture_edge=512),
    )
    fields = {"references": [picture(), clip()]}
    plan = {**fields, "source": None, "source_width": 512, "source_height": 288, "source_frames": 73}
    with pytest.raises(InvalidJob) as run:
        video_job(source_body("video_to_audio", **fields), capabilities(scored))
    with pytest.raises(InvalidJob) as planned:
        plan_request(source_body("video_to_audio", **plan), "video-fake", capabilities(scored))

    assert str(planned.value) == str(run.value) == over(TEST_PICTURE + rows, TEST_PICTURE + rows - 1)


def test_a_plan_checks_a_clip_s_sound_before_it_reads_the_clip_as_the_run_does():
    silent = replace(
        REFERENCE_GENERATE, references=(ReferenceKind(PICTURE, 0, 9), ReferenceKind(VIDEO, 0, 3, with_sound=False))
    )
    unreadable = {**clip(with_sound=True), "data": "@@@"}
    answer = "This video model reads reference clip 1 without its sound. Turn its sound off."

    assert outcomes(silent, {"references": [picture(), unreadable]}) == (answer, answer)


def test_a_plan_weighs_the_media_it_holds_against_the_run_s_one_budget():
    # The clip fits its own limit, and with the picture the run's media pass the total.
    fields = {"references": [picture(), clip()]}
    limit = (len(MP4) + 50) / 2**20
    answer = f"The media of one video run add up to more than {limit:g} MB."

    assert outcomes(REFERENCE_GENERATE, fields, max_media_megabytes=limit) == (answer, answer)
    assert outcomes(REFERENCE_GENERATE, fields, max_media_megabytes=1.0) == ("accepted", "accepted")


def wide_png(width=910, height=512) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 40, 60)).save(buffer, format="PNG")
    return encoded(buffer.getvalue())


@pytest.mark.parametrize(
    "fields",
    [
        {"references": [{"kind": "picture", "name": "cast.png", "width": 910, "height": 512}]},
        {"references": [{"kind": "picture", "result_id": "op-1", "width": 910, "height": 512}]},
        {"pictures": [{"name": "cast.png", "width": 910, "height": 512}]},
    ],
)
def test_a_plan_counts_a_described_picture_at_its_declared_size(fields):
    # A plan judges what the request declares, as it does a source's size: 910 x 512 takes 448
    # rows, not the 1,024 of a 4:1 picture, and the plan adds no note.
    planned = plan_request(body(**fields), "video-fake", capabilities(budgeted(448)))

    assert planned.pictures == 1
    assert planned.notes == ()
    with pytest.raises(InvalidJob, match=over(448, 447)):
        plan_request(body(**fields), "video-fake", capabilities(budgeted(447)))


@pytest.mark.parametrize(
    "fields",
    [
        {"references": [{"kind": "picture", "result_id": "op-1"}]},
        {"pictures": [{"result_id": "op-1"}]},
        {"references": [{"kind": "picture", "result_id": "op-1", "width": 0, "height": 512}]},
    ],
)
def test_a_plan_counts_a_picture_with_no_size_at_the_widest(fields):
    # A picture with neither its image nor a size counts as a 4:1 picture, and the plan says so.
    planned = plan_request(body(**fields), "video-fake", capabilities(budgeted(1024)))

    assert planned.pictures == 1
    assert planned.notes[-1].startswith("The reference budget counted each picture sent without its image or its size")
    with pytest.raises(InvalidJob, match=over(1024, 1023)):
        plan_request(body(**fields), "video-fake", capabilities(budgeted(1023)))


def test_a_plan_counts_a_bare_picture_count_at_the_widest():
    # A caller that sends only a count keeps the worst case and its note.
    keyed = replace(budgeted(1024), max_pictures=9)
    planned = plan_request(body(picture_count=1), "video-fake", capabilities(keyed))

    assert planned.notes[-1].startswith("The reference budget counted each picture of picture_count")
    with pytest.raises(InvalidJob, match=over(1024, 1023)):
        plan_request(body(picture_count=1), "video-fake", capabilities(replace(budgeted(1023), max_pictures=9)))


def test_a_run_reads_the_picture_and_refuses_one_larger_than_its_plan_declared():
    # The plan takes a 32 x 24 description at 336 rows. The run reads the 910 x 512 image, which
    # takes 448, and refuses it: a wrong size only makes the plan hopeful.
    declared = body(references=[{"kind": "picture", "name": "cast.png", "width": 32, "height": 24}])
    assert plan_request(declared, "video-fake", capabilities(budgeted(336))).pictures == 1

    # The run's entry keeps the declared 32 x 24 beside the image, so a run that trusted the
    # declaration would take 336 rows and pass. A plan sent the image reads it the same way.
    sent = body(references=[{"kind": "picture", "name": "cast.png", "image": wide_png(), "width": 32, "height": 24}])
    with pytest.raises(InvalidJob, match=over(448, 336)):
        video_job(sent, capabilities(budgeted(336)))
    with pytest.raises(InvalidJob, match=over(448, 336)):
        plan_request(sent, "video-fake", capabilities(budgeted(336)))


@pytest.mark.parametrize(
    ("width", "height"),
    [(10**309, 512), (512, 10**309), (64_000_001, 1), (8_001, 8_000)],
)
def test_a_plan_refuses_a_declared_size_past_the_pixels_a_run_decodes(width, height):
    # 64,000,000 pixels is the most the run decodes (MAX_IMAGE_IMPORT_PIXELS). One past it is
    # refused with the run's own words; 10**309 would otherwise overflow the row count.
    described = body(references=[{"kind": "picture", "name": "cast.png", "width": width, "height": height}])
    with pytest.raises(InvalidJob, match="at most 64 megapixels"):
        plan_request(described, "video-fake", capabilities(budgeted(1024)))


def test_a_plan_takes_a_declared_size_at_the_pixel_bound():
    # Exactly 64,000,000 pixels is a picture the run decodes, so the plan counts it: a square
    # read at 512 on its short side, 16 x 16 cells, 256 rows.
    described = body(references=[{"kind": "picture", "name": "cast.png", "width": 8_000, "height": 8_000}])
    assert plan_request(described, "video-fake", capabilities(budgeted(256))).notes == ()
    with pytest.raises(InvalidJob, match=over(256, 255)):
        plan_request(described, "video-fake", capabilities(budgeted(255)))


def test_a_plan_sent_its_pictures_adds_no_budget_note():
    planned = plan_request(body(references=[picture()]), "video-fake", capabilities(budgeted(1024)))

    assert planned.notes == ()


@pytest.mark.parametrize("loras_with_audio", [False, True])
@pytest.mark.parametrize(
    "fields",
    [
        {"audio": track(role="drive")},
        {"audio": track(role="reference"), "references": [picture()]},
        {"references": [picture(), sound()]},
    ],
)
def test_every_audio_input_takes_loras_by_the_mode_s_one_rule(fields, loras_with_audio):
    # A drive, a reference track and a listed audio reference all follow loras_with_audio.
    references = (*REFERENCE_GENERATE.references, ReferenceKind(AUDIO, 0, 1, role="drive"))
    mode = replace(REFERENCE_GENERATE, references=references, default_audio_role="reference")
    answer = "accepted" if loras_with_audio else LORA_ON_TRACK
    loras = {"loras": [{"id": "plain", "strength": 1.0}]}

    assert outcomes(
        mode, {**fields, **loras}, loras=(Lora("plain", "Plain"),), max_loras=1, loras_with_audio=loras_with_audio
    ) == (answer, answer)


ROLE_REQUIRED = replace(REFERENCE_GENERATE, audio_role_required=True)
# A mode that requires a role answers a track without one as it did before it took a track.
TRACK_ON_EDIT = "An edit changes a clip. Audio is a Generate input."
NO_TRACK = "This video model takes no audio track."


def test_a_mode_that_requires_a_role_refuses_a_track_without_one_and_takes_one_with_it():
    assert outcomes(ROLE_REQUIRED, {"audio": track(), "references": [picture()]}) == (TRACK_ON_EDIT, TRACK_ON_EDIT)
    assert outcomes(ROLE_REQUIRED, {"audio": track(role="reference"), "references": [picture()]}) == (
        "accepted",
        "accepted",
    )


def test_a_plan_with_has_audio_and_no_role_is_refused_on_a_mode_that_requires_one():
    with pytest.raises(InvalidJob, match=f"^{re.escape(NO_TRACK)}$"):
        plan_request(body(has_audio=True, picture_count=1), "video-fake", capabilities(ROLE_REQUIRED))
    planned = plan_request(
        body(has_audio=True, audio_role="reference", picture_count=1), "video-fake", capabilities(ROLE_REQUIRED)
    )
    assert planned.mode == "generate"


def test_a_plan_weighs_a_clip_beside_a_keyframe_it_is_not_sent():
    """The held-media budget weighs what the plan was sent. A keyframe that names a result has no
    bytes to weigh, so it is counted and never decoded."""
    both = replace(WITH_KEYFRAMES, clips_with_keyframes=True)
    keyframe = {"result_id": "earlier-image", "frame_index": 0, "strength": 1.0}

    planned = plan_request(body(references=[keyframe, clip()]), "video-fake", capabilities(both))

    assert planned.references == 1


def _refused(check, *arguments):
    with pytest.raises(InvalidJob) as refused:
        check(*arguments)
    return refused.value


AUDIO_REFERENCE_ONLY = VideoMode(
    "generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="reference", requires=(PICTURE,)),)
)
DRIVE_ONLY = VideoMode("generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="drive"),))
NAMED_ROLE = VideoMode("edit", "Edit", references=(ReferenceKind(AUDIO, 0, 1, role="drive"),), audio_role_required=True)
TWO_PICTURES = VideoMode("generate", "Generate", references=(ReferenceKind(PICTURE, 2, 9),))
SILENT_CLIPS = VideoMode("generate", "Generate", references=(ReferenceKind(VIDEO, 0, 3, with_sound=False),))


# Each refusal keeps its English for an API client and carries a code with its values, so a
# page writes the same rule in its own language.
@pytest.mark.parametrize(
    ("attempt", "english", "code", "values"),
    [
        (
            lambda: media.check_clip_sound([clip(), clip(with_sound=True)], SILENT_CLIPS),
            "This video model reads reference clip 2 without its sound. Turn its sound off.",
            "video.clip_without_sound",
            {"number": "2"},
        ),
        (
            lambda: media.with_sound({"with_sound": "yes"}),
            "with_sound must be a boolean",
            "setting.boolean",
            {"setting": "with_sound"},
        ),
        (
            lambda: media.track_role({"role": "lead"}, REFERENCE_GENERATE),
            'The audio role must be "drive" or "reference".',
            "video.audio_role",
            {},
        ),
        (
            lambda: media.track_role({"role": "drive"}, AUDIO_REFERENCE_ONLY),
            'This video model does not follow an audio track. Send it with "role": "reference".',
            "video.no_drive_track",
            {},
        ),
        (
            lambda: media.track_role({"role": "reference"}, DRIVE_ONLY),
            'This video model does not read an audio reference. Send the track with "role": "drive".',
            "video.no_audio_reference",
            {},
        ),
        (
            lambda: media.track_role({}, NAMED_ROLE),
            "An edit changes a clip. Audio is a Generate input.",
            "video.track_on_edit",
            {},
        ),
        (
            lambda: media.track_start({"start_seconds": 2}, DRIVE_ONLY, "drive"),
            "This video model starts every track at its beginning. Leave out start_seconds.",
            "video.track_start_fixed",
            {},
        ),
        (
            lambda: media.track_start(
                {"start_seconds": -1},
                VideoMode(
                    "generate", "Generate", references=(ReferenceKind(AUDIO, 0, 1, role="drive", start_offset=True),)
                ),
                "drive",
            ),
            "start_seconds must be a number of seconds at or above 0",
            "setting.min",
            {"setting": "start_seconds", "low": "0"},
        ),
        (
            lambda: media.source_clip({"name": "a.mp4"}, REFERENCE_GENERATE, capabilities()),
            "A source clip belongs to an extend or a video-to-audio run.",
            "video.source_unwanted",
            {},
        ),
        (
            lambda: media.source_clip(None, SCORE_MODE, capabilities()),
            "This run needs a source clip.",
            "video.source_missing",
            {},
        ),
        (
            lambda: media.check_counts(REFERENCE_GENERATE, media.MediaCounts(clips=4)),
            "A video can use at most 3 reference clips",
            "video.max_clips",
            {"high": "3"},
        ),
        (
            lambda: media.check_counts(REFERENCE_GENERATE, media.MediaCounts(pictures=1, sounds=4)),
            "A video can use at most 3 audio references",
            "video.max_audio_references",
            {"high": "3"},
        ),
        (
            lambda: media.check_counts(TWO_PICTURES, media.MediaCounts(pictures=1)),
            "This run needs at least 2 pictures.",
            "video.kind_minimum",
            {"count": "2", "kinds": "pictures"},
        ),
        (
            lambda: media.check_counts(AUDIO_REFERENCE_ONLY, media.MediaCounts(sounds=1)),
            "An audio reference needs a picture beside it.",
            "video.requires",
            {"subject": "An audio reference", "missing": "a picture"},
        ),
        (
            lambda: media.check_counts(REFERENCE_GENERATE, media.MediaCounts(pictures=9, clips=3, sounds=1)),
            "A video can use at most 12 references together",
            "video.max_references",
            {"high": "12"},
        ),
        (
            lambda: media.check_track(AUDIO_REFERENCE_ONLY, media.MediaCounts(reference_track=True)),
            "This video model needs a picture with an audio track. Add a picture of who or what to show.",
            "video.track_needs_picture",
            {},
        ),
        (
            lambda: media.check_budget(capabilities(), [65 * media.MEGABYTE]),
            "The media of one video run add up to more than 64 MB.",
            "video.media_budget",
            {"megabytes": "64"},
        ),
        (
            lambda: media.decode_media("clip", "source clip", 64),
            "The source clip must be an object with a name and data",
            "video.media_object",
            {"what": "source clip"},
        ),
        (
            lambda: media.decode_media({"name": " "}, "reference clip", 64),
            "The reference clip needs a name",
            "video.media_name",
            {"what": "reference clip"},
        ),
        (
            lambda: media.decode_media({"name": "a.mp4", "data": "!!"}, "source clip", 64),
            "Could not read that source clip.",
            "video.media_unreadable",
            {"what": "source clip"},
        ),
        (
            lambda: media.decode_media({"name": "a.mp4", "data": encoded(MP4)}, "source clip", 0),
            "The source clip is larger than 0 MB.",
            "video.media_size",
            {"what": "source clip", "megabytes": "0"},
        ),
        (
            lambda: media.decode_track([], capabilities()),
            "audio must be an object with a name and data",
            "video.audio_object",
            {},
        ),
        (
            lambda: media.decode_track({"name": ""}, capabilities()),
            "The audio track needs a name",
            "video.audio_name",
            {},
        ),
        (
            lambda: media.decode_track({"name": "a.wav"}, capabilities()),
            "Could not read that audio track.",
            "video.media_unreadable",
            {"what": "audio track"},
        ),
        (
            lambda: media.decode_track({"name": "a.wav", "data": encoded(WAV)}, capabilities(max_audio_megabytes=0)),
            "The audio track is larger than 0 MB.",
            "video.audio_size",
            {"megabytes": "0"},
        ),
        (
            lambda: media.decode_track({"name": "a.txt", "data": encoded(b"plain text")}, capabilities()),
            "That file is not audio this model reads. Use WAV, MP3, FLAC, OGG, M4A or AIFF.",
            "video.audio_format",
            {},
        ),
        (
            lambda: media.check_declared({"seconds": -1}, REFERENCE_GENERATE, 24),
            "seconds must be a number at or above 0",
            "setting.number_min",
            {"setting": "seconds", "low": "0"},
        ),
        (
            lambda: media.check_declared({"width": 1.5}, REFERENCE_GENERATE, 24),
            "width must be a whole number at or above 0",
            "setting.whole_min",
            {"setting": "width", "low": "0"},
        ),
        (
            lambda: media.check_declared({"has_audio": "no"}, REFERENCE_GENERATE, 24),
            "has_audio must be a boolean",
            "setting.boolean",
            {"setting": "has_audio"},
        ),
        (
            lambda: media.check_declared({"result_id": ""}, REFERENCE_GENERATE, 24),
            "result_id must be an operation id",
            "video.result_id",
            {},
        ),
        (
            lambda: media.check_declared(
                {"kind": "video", "with_sound": True, "has_audio": False}, REFERENCE_GENERATE, 24
            ),
            "That reference clip has no sound. Send with_sound false, or use a clip with sound.",
            "video.clip_has_no_sound",
            {},
        ),
    ],
)
def test_each_media_refusal_keeps_its_english_and_carries_a_code(attempt, english, code, values):
    error = _refused(attempt)

    assert (str(error), error.code, error.values) == (english, code, values)
    assert unwritable(error) == []
