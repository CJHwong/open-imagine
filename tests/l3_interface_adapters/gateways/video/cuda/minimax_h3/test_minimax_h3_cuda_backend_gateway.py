import base64
import hashlib
import itertools
import re
from dataclasses import replace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import Cancelled, InvalidJob, RejectedInput, StudioError
from studio.l1_entities.lora import LoraSkip, LoraUse, lora_unfit
from studio.l1_entities.reference import AUDIO, DRIVE, PICTURE, REFERENCE, VIDEO
from studio.l1_entities.video_job import (
    VideoAudio,
    VideoClipReference,
    VideoEdit,
    VideoJob,
    VideoPicture,
    VideoReference,
    VideoSource,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    CAPABILITIES,
    FLASH_CAPABILITIES,
    MAX_EXTEND_FRAMES,
    REFERENCE_EDGE,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
    PROBED_KEPT,
    MinimaxH3CudaBackendGateway,
    base_schedule,
    clip_payload,
    flash_schedule,
)
from studio.l3_interface_adapters.gateways.video.shared.h3_edit_prompt import EDIT_SUMMARY
from tests.support.loras import lora_table


def job(**overrides):
    return replace(VideoJob(prompt="a fox", width=512, height=288, num_frames=124, frame_rate=24, seed=7), **overrides)


def still(frame, png=b"png"):
    return VideoReference(name="still.png", png=png, frame_index=frame, strength=1.0)


def picture(png=b"png"):
    return VideoPicture(name="cast.png", png=png)


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def sound(data=b"wav"):
    return VideoAudio(data=data, name="voice.wav")


def test_text_runs_eight_transformer_calls_and_fast_mode_four_as_on_the_mac():
    """diffusers counts sigma points, one more than the calls: 9 points are 8 calls."""
    assert clip_payload(job()) == {
        "prompt": "a fox",
        "width": 512,
        "height": 288,
        "frames": 124,
        "seed": 7,
        "steps": 9,
        "forwards": 8,
        "include_audio": True,
        "picture_edge": 512,
    }
    fast = clip_payload(job(fast_mode=True))
    assert (fast["steps"], fast["forwards"]) == (5, 4)
    assert clip_payload(job(seed=None))["seed"] == 0


def flash(**overrides):
    return clip_payload(job(**overrides), FLASH_CAPABILITIES.name, flash_schedule)


def test_flash_runs_its_six_step_grid_and_counts_six_transformer_calls():
    """Flash takes the count of transformer calls and knows only 4, 6 and 8; base diffusers
    takes sigma points, one more than the calls."""
    payload = flash()
    assert (payload["steps"], payload["forwards"]) == (6, 6)
    assert flash(pictures=(picture(),))["pictures"] == [encoded(b"png")]


def test_flash_refuses_fast_mode_and_names_itself_in_a_refusal():
    with pytest.raises(InvalidJob, match="HyperFlow H3 Flash on CUDA does not support Fast mode"):
        flash(fast_mode=True)
    with pytest.raises(InvalidJob, match="HyperFlow H3 Flash on CUDA does not take keyframes with an audio reference"):
        flash(references=(still(60),), audio=sound(), audio_role=REFERENCE)


def test_a_still_on_the_first_or_last_frame_is_that_keyframe():
    payload = clip_payload(job(references=(still(0, b"a"), still(123, b"b"))))

    assert (payload["first"], payload["last"]) == (encoded(b"a"), encoded(b"b"))
    assert "pictures" not in payload
    assert "last" not in clip_payload(job(references=(still(0),)))
    assert "first" not in clip_payload(job(references=(still(123),)))


def test_a_still_between_the_ends_is_a_keyframe_on_its_frame_and_the_ends_stay_the_pipelines_own():
    payload = clip_payload(job(references=(still(90, b"c"), still(123, b"d"), still(30, b"b"), still(0, b"a"))))

    assert (payload["first"], payload["last"]) == (encoded(b"a"), encoded(b"d"))
    assert payload["keyframes"] == [{"png": encoded(b"b"), "frame": 30}, {"png": encoded(b"c"), "frame": 90}]
    assert "keyframes" not in clip_payload(job(references=(still(0), still(123))))


def test_a_still_off_the_clip_is_refused_with_the_frames_it_may_take():
    with pytest.raises(InvalidJob, match=r"places a still on frame 0 to 123\. Move the still at frame 124"):
        clip_payload(job(references=(still(124),)))


def test_two_stills_on_one_frame_are_refused_rather_than_one_dropped():
    with pytest.raises(InvalidJob, match="one still per frame"):
        clip_payload(job(references=(still(0, b"a"), still(0, b"b"))))


def test_keyframes_beside_a_reference_track_with_no_picture_are_refused_with_the_requests_that_run():
    """The pipeline refuses a reference track on its own, and a keyframe sent as a picture would
    lose its frame. A drive track still rides on keyframes."""
    message = (
        "MiniMax H3 on CUDA does not take keyframes with an audio reference and no picture. "
        "Add a picture of who or what to show, or send the track with role drive."
    )
    with pytest.raises(InvalidJob, match=re.escape(message)):
        clip_payload(job(audio=sound(), audio_role=REFERENCE, references=(still(60, b"a"), still(0, b"b"))))
    driven = clip_payload(job(audio=sound(), references=(still(60, b"a"), still(0, b"b"))))
    assert "pictures" not in driven and driven["first"] == encoded(b"b")


def test_a_track_without_a_picture_is_refused_before_the_child_sees_it():
    with pytest.raises(InvalidJob, match="needs a picture with an audio track"):
        clip_payload(job(audio=sound(), audio_role=REFERENCE))


def test_pictures_without_a_track_run_the_reference_workflow_in_their_order():
    payload = clip_payload(job(pictures=(picture(b"a"), picture(b"b"))))

    assert payload["pictures"] == [encoded(b"a"), encoded(b"b")]
    assert "audio" not in payload
    assert "first" not in payload


def test_pictures_with_a_track_carry_both():
    payload = clip_payload(job(pictures=(picture(b"a"),), audio=sound(), audio_role=REFERENCE))

    assert (payload["pictures"], payload["audio"]) == ([encoded(b"a")], encoded(b"wav"))


def test_a_drive_track_rides_on_text_and_starts_where_the_request_says():
    payload = clip_payload(job(audio=sound(b"drive"), audio_start_seconds=1.5))

    assert (payload["audio_drive"], payload["audio_drive_offset"]) == (encoded(b"drive"), 1.5)
    assert "audio" not in payload
    assert "pictures" not in payload


def test_a_drive_track_keeps_a_still_as_its_keyframe():
    payload = clip_payload(job(audio=sound(b"drive"), references=(still(0, b"a"),)))

    assert payload["first"] == encoded(b"a")
    assert payload["audio_drive_offset"] == 0.0
    assert "pictures" not in payload
    assert "audio" not in payload


def test_a_drive_track_with_pictures_runs_the_reference_workflow_without_a_reference_track():
    payload = flash(pictures=(picture(b"a"),), audio=sound(b"drive"))

    assert (payload["pictures"], payload["audio_drive"]) == ([encoded(b"a")], encoded(b"drive"))
    assert "audio" not in payload


def test_an_edit_is_refused():
    with pytest.raises(InvalidJob, match="Edit"):
        clip_payload(job(edit=VideoEdit(adapter="a", strength=1.0, lora_file="", clip=b"", clip_name="c")))


def reply():
    return {"mp4": encoded(b"mp4"), "width": 512, "height": 288, "frames": 124}


def test_each_picked_lora_goes_to_the_child_as_its_file_and_strength_with_its_trigger(tmp_path):
    table = lora_table(tmp_path, "old_film", "warm_tone", trigger="gulliv3r")
    child = Mock()
    child.request.return_value = reply()
    gateway = MinimaxH3CudaBackendGateway(child, table.offer_video(CAPABILITIES), loras=table)

    gateway.run(job(loras=(LoraUse("warm_tone", 0.5), LoraUse("old_film", 1.0))))

    payload = child.request.call_args.args[0]
    assert payload["loras"] == [
        {"id": "warm_tone", "path": str(tmp_path / "warm_tone.safetensors"), "scale": 0.5},
        {"id": "old_film", "path": str(tmp_path / "old_film.safetensors"), "scale": 1.0},
    ]
    assert payload["prompt"] == "a fox, gulliv3r"
    assert [lora.id for lora in gateway.capabilities().loras] == ["old_film", "warm_tone"]


def test_a_job_without_loras_sends_none(tmp_path):
    table = lora_table(tmp_path, "old_film")
    child = Mock()
    child.request.return_value = reply()
    MinimaxH3CudaBackendGateway(child, loras=table).run(job())
    assert "loras" not in child.request.call_args.args[0]


def test_a_lora_whose_file_is_gone_is_refused_by_its_id_before_the_child(tmp_path):
    table = lora_table(tmp_path, "old_film")
    (tmp_path / "old_film.safetensors").unlink()
    child = Mock()
    with pytest.raises(StudioError, match="LoRA old_film are not on disk"):
        MinimaxH3CudaBackendGateway(child, loras=table).run(job(loras=(LoraUse("old_film", 1.0),)))
    child.request.assert_not_called()


@pytest.mark.parametrize("capabilities", [CAPABILITIES, FLASH_CAPABILITIES])
@pytest.mark.parametrize(
    "track",
    [{"audio": sound(), "audio_role": DRIVE}, {"pictures": (picture(),), "audio": sound(), "audio_role": REFERENCE}],
)
def test_a_generate_lora_rides_beside_a_drive_or_a_reference_track(tmp_path, capabilities, track):
    """The child hooks a LoRA onto the transformer's layers, which read audio rows as they read
    video rows, and a drive only holds rows between steps, so a track changes nothing about it."""
    table = lora_table(tmp_path, "old_film")
    child = Mock()
    child.request.return_value = reply()

    MinimaxH3CudaBackendGateway(child, capabilities, loras=table).run(job(**track, loras=(LoraUse("old_film", 1.0),)))

    sent = child.request.call_args.args[0]
    assert [lora["id"] for lora in sent["loras"]] == ["old_film"]
    assert ("audio_drive" in sent) == (track["audio_role"] == DRIVE)
    assert ("audio" in sent) == (track["audio_role"] == REFERENCE)


def test_a_mode_that_takes_no_lora_beside_a_track_is_refused_by_its_own_flag(tmp_path):
    table = lora_table(tmp_path, "old_film")
    child = Mock()
    generate = replace(CAPABILITIES.mode("generate"), loras_with_audio=False, derived_loras_with_audio=False)
    capabilities = replace(CAPABILITIES, loras_with_audio=True, modes=(generate, *CAPABILITIES.modes[1:]))
    with pytest.raises(InvalidJob, match="H3 applies no LoRA to a clip that follows a track"):
        MinimaxH3CudaBackendGateway(child, capabilities, loras=table).run(
            job(audio=sound(), audio_role=DRIVE, loras=(LoraUse("old_film", 1.0),))
        )
    child.request.assert_not_called()


def test_a_lora_run_in_part_reports_its_skipped_layers_and_a_full_one_reports_none(tmp_path):
    table = lora_table(tmp_path, "old_film", "warm_tone")
    child = Mock()
    child.request.return_value = {
        **reply(),
        "loras": [
            {"id": "old_film", "skipped": 12, "total": 208, "blocks": [6, 21, 22]},
            {"id": "warm_tone", "skipped": 0, "total": 104, "blocks": []},
        ],
    }
    result = MinimaxH3CudaBackendGateway(child, loras=table).run(
        job(loras=(LoraUse("old_film", 1.0), LoraUse("warm_tone", 0.5)))
    )
    assert result.lora_skips == (LoraSkip("old_film", 12, 208, (6, 21, 22)),)


def test_a_lora_the_model_cannot_take_is_refused_in_the_shared_words(tmp_path):
    table = lora_table(tmp_path, "old_film")
    child = Mock()
    child.request.side_effect = RejectedInput('{"lora_unfit": ["old_film", 3, 208]}')
    with pytest.raises(RejectedInput) as refused:
        MinimaxH3CudaBackendGateway(child, loras=table).run(job(loras=(LoraUse("old_film", 1.0),)))
    assert str(refused.value) == str(lora_unfit("old_film", 3, 208))


def test_any_other_refusal_from_the_child_passes_through_unchanged(tmp_path):
    child = Mock()
    child.request.side_effect = RejectedInput("LoRA old_film was not trained for a clip with pictures.")
    with pytest.raises(RejectedInput, match="was not trained for a clip with pictures"):
        MinimaxH3CudaBackendGateway(child).run(job())


def test_a_run_reports_steps_and_returns_the_clip():
    child = Mock()

    def request(payload, on_step, cancelled):
        on_step(1, 49)
        return {"mp4": encoded(b"mp4"), "width": 512, "height": 288, "frames": 124}

    child.request.side_effect = request
    progress = Mock()
    gateway = MinimaxH3CudaBackendGateway(child)

    result = gateway.run(job(), progress, lambda: False)

    assert (result.mp4, result.width, result.height, result.num_frames, result.seed) == (b"mp4", 512, 288, 124, 7)
    progress.assert_called_once_with(1, 49, 1)
    assert gateway.run(job()).mp4 == b"mp4"
    assert gateway.capabilities().backend_id == "minimax_h3"


@pytest.mark.parametrize(
    ("reason", "start", "sentence"),
    [
        ("drive_past_end", 0.15625, "The soundtrack ends before its start, 0.16 s in."),
        ("drive_past_end", 6.0, "The soundtrack ends before its start, 6 s in."),
        ("drive_silent", 0.0, "The audio track holds no sound H3 can decode."),
        ("drive_unreadable", 0.0, "H3 could not read the audio track."),
    ],
)
def test_a_refused_drive_reads_one_sentence_worded_from_the_jobs_own_start(reason, start, sentence):
    """The Mac gateway words the same reasons the same way; the child sends the reason only."""
    child = Mock()
    child.request.side_effect = RejectedInput(reason)

    with pytest.raises(RejectedInput) as refused:
        MinimaxH3CudaBackendGateway(child).run(replace(job(), audio_start_seconds=start))

    assert str(refused.value) == sentence


def test_a_refusal_that_is_not_about_a_drive_passes_through_as_the_child_said_it():
    child = Mock()
    child.request.side_effect = RejectedInput("The source clip has no picture.")

    with pytest.raises(RejectedInput, match=r"^The source clip has no picture\.$"):
        MinimaxH3CudaBackendGateway(child).run(job())


def test_the_flash_gateway_offers_its_own_form_and_sends_its_own_schedule():
    child = Mock()
    child.request.return_value = {"mp4": encoded(b"mp4"), "width": 512, "height": 288, "frames": 124}
    gateway = MinimaxH3CudaBackendGateway(child, FLASH_CAPABILITIES, flash_schedule)

    gateway.run(job())

    assert gateway.capabilities().backend_id == "minimax_h3_flash"
    assert child.request.call_args.args[0]["forwards"] == 6


def test_a_cancelled_job_never_reaches_the_child():
    child = Mock()
    with pytest.raises(Cancelled):
        MinimaxH3CudaBackendGateway(child).run(job(), None, lambda: True)
    child.request.assert_not_called()


def test_load_waits_for_the_child_and_release_stops_it():
    child = Mock()
    gateway = MinimaxH3CudaBackendGateway(child)
    gateway.load()
    gateway.release()
    child.wait_ready.assert_called_once()
    child.stop.assert_called_once()


def test_listed_media_go_to_the_child_in_the_models_order_with_a_reference_track_last():
    clip = VideoClipReference(name="walk.mp4", data=b"mp4", with_sound=True)
    payload = clip_payload(
        job(
            pictures=(picture(b"a"),),
            clips=(clip,),
            sounds=(sound(b"voice"),),
            order=(VIDEO, PICTURE, AUDIO),
            audio=sound(b"track"),
            audio_role=REFERENCE,
        ),
        reference_edge=384,
    )

    assert payload["references"] == [
        {"kind": "video", "data": encoded(b"mp4"), "sound": True},
        {"kind": "picture", "png": encoded(b"a")},
        {"kind": "audio", "data": encoded(b"voice")},
        {"kind": "audio", "data": encoded(b"track")},
    ]
    assert payload["reference_edge"] == 384
    assert "pictures" not in payload and "audio" not in payload


def test_a_run_without_a_clip_or_an_audio_reference_keeps_the_picture_form():
    payload = clip_payload(job(pictures=(picture(b"a"),), audio=sound(), audio_role=REFERENCE))
    assert "references" not in payload and "reference_edge" not in payload


@pytest.mark.parametrize(
    ("listed", "order"),
    [
        ({"clips": (VideoClipReference(name="walk.mp4", data=b"mp4", with_sound=True),)}, (VIDEO,)),
        (
            {
                "pictures": (picture(b"a"),),
                "clips": (VideoClipReference(name="walk.mp4", data=b"mp4"),),
                "sounds": (sound(b"voice"),),
            },
            (PICTURE, VIDEO, AUDIO),
        ),
        ({"pictures": (picture(b"a"),), "sounds": (sound(b"voice"),)}, (AUDIO, PICTURE)),
    ],
)
def test_keyframes_beside_listed_media_keep_their_frames_and_never_join_the_references(listed, order):
    """Each keyframe goes to the child on its own frame, in frame order, and the references stay
    the listed media: a keyframe sent as a picture would lose its frame."""
    payload = clip_payload(job(**listed, order=order, references=(still(100, b"late"), still(0, b"first"))))

    assert payload["reference_keyframes"] == [
        {"png": encoded(b"first"), "frame": 0},
        {"png": encoded(b"late"), "frame": 100},
    ]
    assert len(payload["references"]) == len(order)
    assert all(entry.get("png") not in (encoded(b"first"), encoded(b"late")) for entry in payload["references"])
    assert "pictures" not in payload and "first" not in payload and "keyframes" not in payload


def test_keyframes_beside_listed_media_follow_the_one_still_per_frame_rule():
    clip = VideoClipReference(name="walk.mp4", data=b"mp4")
    with pytest.raises(InvalidJob, match="takes one still per frame"):
        clip_payload(job(clips=(clip,), order=(VIDEO,), references=(still(5), still(5))))
    with pytest.raises(InvalidJob, match="places a still on frame 0 to 123"):
        clip_payload(job(clips=(clip,), order=(VIDEO,), references=(still(124),)))


def test_listed_media_without_keyframes_send_no_keyframe_field():
    clip = VideoClipReference(name="walk.mp4", data=b"mp4")
    assert "reference_keyframes" not in clip_payload(job(clips=(clip,), order=(VIDEO,)))


def test_a_drive_rides_beside_listed_media_and_a_clip_brings_no_sound_unless_asked():
    clip = VideoClipReference(name="walk.mp4", data=b"mp4")
    payload = clip_payload(job(clips=(clip,), order=(VIDEO,), audio=sound(b"song")))
    assert payload["audio_drive"] == encoded(b"song")
    assert payload["references"] == [{"kind": "video", "data": encoded(b"mp4"), "sound": False}]


def test_the_gateway_sends_its_reference_edge():
    child = engine(running=True)
    clip = VideoClipReference(name="walk.mp4", data=b"mp4")
    MinimaxH3CudaBackendGateway(child, reference_edge=320).run(job(clips=(clip,), order=(VIDEO,)))
    assert child.request.call_args.args[0]["reference_edge"] == 320


CLIP_RESULT = {"mp4": encoded(b"out"), "width": 512, "height": 288, "frames": 73}


def engine(running=False, *probe_replies):
    """A child that answers each clip of a probe with the next of `probe_replies`, round again, 24
    frames at 24 fps by default, and a run with a clip."""
    child = Mock()
    child.running.return_value = running
    replies = itertools.cycle(probe_replies or ({"frames": 24, "rate": 24, "has_audio": True},))

    def request(payload, on_step, cancelled):
        if payload.get("type") == "probe":
            return {"clips": [{"index": clip["index"], **next(replies)} for clip in payload["clips"]]}
        return CLIP_RESULT

    child.request.side_effect = request
    return child


def clip_job(*names):
    clips = tuple(VideoClipReference(name=name, data=name.encode()) for name in names or ("walk.mp4",))
    return job(clips=clips, order=(VIDEO,) * len(clips))


def test_a_clip_is_counted_by_a_child_with_no_weights_before_the_model_loads():
    """The probe child is stopped at once, so it holds no memory beside the model."""
    child, probe = engine(), engine()

    MinimaxH3CudaBackendGateway(child, probe=probe).run(clip_job("walk.mp4"))

    asked = probe.request.call_args.args[0]
    assert asked == {
        "type": "probe",
        "clips": [{"index": 0, "kind": "video", "data": encoded(b"walk.mp4")}],
        "rate": 24,
    }
    probe.stop.assert_called_once()
    assert child.request.call_count == 1 and "references" in child.request.call_args.args[0]


def test_a_loaded_child_counts_the_clip_itself_and_the_probe_child_never_starts():
    child, probe = engine(running=True), engine()

    MinimaxH3CudaBackendGateway(child, probe=probe).run(clip_job("walk.mp4"))

    assert child.request.call_args_list[0].args[0]["type"] == "probe"
    probe.request.assert_not_called()
    probe.stop.assert_not_called()


def test_only_the_clips_go_to_the_probe_by_their_place_among_the_media():
    child, probe = engine(), engine()
    references = [{"kind": "picture", "png": "p"}, {"kind": "video", "data": "a"}, {"kind": "video", "data": "b"}]
    MinimaxH3CudaBackendGateway(child, probe=probe)._check_clips({"references": references})
    assert [(clip["index"], clip["data"]) for clip in probe.request.call_args.args[0]["clips"]] == [(1, "a"), (2, "b")]


@pytest.mark.parametrize(
    ("frames", "rate", "message"),
    [
        (346, 24, "takes a reference clip of at most 14.38 s. Trim the clip."),
        (433, 30, "takes a reference clip of at most 14.38 s. Trim the clip."),
        (21, 24, "takes a reference clip of at least 0.92 s. Use a longer clip."),
    ],
)
def test_a_clip_of_a_length_the_model_cannot_take_is_refused_before_the_run_by_the_shared_rule(frames, rate, message):
    """The length is the child's count on the model's clock, never the container's duration."""
    child, probe = engine(), engine(False, {"frames": frames, "rate": rate})

    with pytest.raises(InvalidJob, match=re.escape(message)):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(clip_job("walk.mp4"))

    child.request.assert_not_called()
    probe.stop.assert_called_once()


@pytest.mark.parametrize("frames", [22, 345])
def test_the_shortest_and_longest_clip_the_model_takes_both_run(frames):
    child = engine(True, {"frames": frames, "rate": 24, "has_audio": False})
    assert MinimaxH3CudaBackendGateway(child).run(clip_job("walk.mp4")).mp4 == b"out"


def test_an_unreadable_clip_is_refused_by_the_engines_name_and_the_run_never_starts():
    child, probe = engine(), engine(False, {"error": "unreadable"})

    with pytest.raises(
        InvalidJob, match=re.escape("MiniMax H3 could not read the reference clip. Send an MP4 or a MOV.")
    ):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(clip_job("walk.mp4"))

    child.request.assert_not_called()


def test_the_probe_child_stops_even_when_it_fails():
    probe = Mock()
    probe.request.side_effect = RuntimeError("child died")

    with pytest.raises(RuntimeError, match="child died"):
        MinimaxH3CudaBackendGateway(engine(), probe=probe).run(clip_job("walk.mp4"))

    probe.stop.assert_called_once()


def test_a_run_without_a_clip_sends_no_probe():
    child, probe = engine(), engine()
    MinimaxH3CudaBackendGateway(child, probe=probe).run(job(pictures=(picture(b"a"),), audio=sound()))
    probe.request.assert_not_called()
    assert "type" not in child.request.call_args.args[0]


def test_keyframes_beside_pictures_go_by_their_frames_to_the_reference_workflow_with_a_track():
    payload = clip_payload(
        job(
            pictures=(picture(b"p"),),
            references=(still(72, b"z"), still(0, b"a")),
            audio=sound(b"t"),
            audio_role=REFERENCE,
        ),
    )

    assert payload["reference_keyframes"] == [{"png": encoded(b"a"), "frame": 0}, {"png": encoded(b"z"), "frame": 72}]
    assert (payload["pictures"], payload["audio"], payload["picture_edge"]) == ([encoded(b"p")], encoded(b"t"), 512)
    assert "reference_edge" not in payload
    assert not {"first", "last", "keyframes"} & set(payload)
    with pytest.raises(InvalidJob, match="one still per frame"):
        clip_payload(job(pictures=(picture(),), references=(still(5), still(5))))
    payload = clip_payload(job(pictures=(picture(b"p"),), references=(still(5, b"m"),)))
    assert "audio" not in payload and payload["reference_keyframes"] == [{"png": encoded(b"m"), "frame": 5}]


def scoring(**overrides):
    """A video-to-audio job as the controller makes it: no size, no frames, the source's clip."""
    settings = {
        "mode": "video_to_audio",
        "width": 0,
        "height": 0,
        "num_frames": 0,
        "source": VideoSource(name="clip.mp4", data=b"clip"),
    }
    return job(**{**settings, **overrides})


def test_video_to_audio_sends_the_source_and_the_sizes_the_child_may_read_it_on():
    assert clip_payload(scoring()) == {
        "prompt": "a fox",
        "source": encoded(b"clip"),
        "canvas": {"min": 256, "max": 1280, "step": 32, "most_pixels": 768 * 1344},
        "max_seconds": 345 / 24,
        "seed": 7,
        "steps": 9,
        "forwards": 8,
    }
    assert clip_payload(scoring(seed=None))["seed"] == 0
    assert clip_payload(scoring(), FLASH_CAPABILITIES.name, flash_schedule)["forwards"] == 6


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"references": (still(0),)}, "^An H3 video-to-audio run takes no keyframe\\.$"),
        ({"pictures": (picture(),)}, "^An H3 extend or video-to-audio run takes no pictures, track or LoRAs\\.$"),
        ({"audio": sound()}, "takes no pictures, track or LoRAs"),
        (
            {"clips": (VideoClipReference(name="ref.mp4", data=b"ref"),), "order": ("video",)},
            "takes no pictures, track or LoRAs",
        ),
        ({"sounds": (sound(),), "order": ("audio",)}, "takes no pictures, track or LoRAs"),
        ({"loras": (LoraUse("old_film", 1.0),)}, "takes no pictures, track or LoRAs"),
    ],
)
def test_video_to_audio_takes_nothing_beside_its_source(change, message):
    with pytest.raises(InvalidJob, match=message):
        clip_payload(scoring(**change))


def test_a_video_to_audio_clip_reports_the_sources_own_size_length_and_rate():
    child = Mock()
    child.request.return_value = {
        "mp4": encoded(b"mp4"),
        "width": 1920,
        "height": 1080,
        "frames": 120,
        "frame_rate": 29.97,
    }
    child.running.return_value = False

    result = MinimaxH3CudaBackendGateway(child, probe=engine(False, READ)).run(scoring())

    assert (result.width, result.height, result.num_frames, result.frame_rate) == (1920, 1080, 120, 30)


def test_a_source_run_has_no_fast_mode_as_on_the_mac():
    for name, schedule in ((CAPABILITIES.name, base_schedule), (FLASH_CAPABILITIES.name, flash_schedule)):
        with pytest.raises(
            InvalidJob, match=r"^An H3 extend or video-to-audio run has no Fast mode\. Turn Fast mode off\.$"
        ):
            clip_payload(scoring(fast_mode=True), name, schedule)
        with pytest.raises(InvalidJob, match="has no Fast mode"):
            clip_payload(scoring(fast_mode=True, mode="extend", num_frames=48), name, schedule)


def test_an_extend_sends_its_source_the_frames_it_adds_and_its_ending_frame():
    payload = clip_payload(scoring(mode="extend", num_frames=48, references=(still(47, b"end"),)))

    assert payload["extend_frames"] == 48 and payload["max_seconds"] == 145 / 24
    assert payload["last"] == encoded(b"end") and (payload["steps"], payload["forwards"]) == (9, 8)
    assert "last" not in clip_payload(scoring(mode="extend", num_frames=48))
    assert clip_payload(scoring(mode="extend", num_frames=48), FLASH_CAPABILITIES.name, flash_schedule)["forwards"] == 6


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"references": (still(10),)}, "^An H3 extend takes one keyframe, on its last frame\\.$"),
        ({"references": (still(47), still(47, b"again"))}, "^An H3 extend takes one keyframe, on its last frame\\.$"),
        ({"num_frames": 345}, "^MiniMax H3 on CUDA extends a clip by at most 328 frames\\.$"),
        ({"pictures": (picture(),)}, "^An H3 extend or video-to-audio run takes no pictures, track or LoRAs\\.$"),
        # The child's extend applies no LoRA, so a pick past the page is refused, not dropped.
        ({"loras": (LoraUse("old_film", 1.0),)}, "takes no pictures, track or LoRAs"),
    ],
)
def test_an_extend_refuses_what_it_cannot_place(change, message):
    with pytest.raises(InvalidJob, match=message):
        clip_payload(scoring(**{"mode": "extend", "num_frames": 48, **change}))


def test_both_h3_backends_offer_extend_with_an_ending_frame():
    for capabilities in (CAPABILITIES, FLASH_CAPABILITIES):
        mode = next(mode for mode in capabilities.modes if mode.id == "extend")
        assert mode.adds_frames and not mode.can_skip_audio and mode.page_form
        # The page and the controller stop an extend where the gateway would refuse it.
        assert mode.max_frames == MAX_EXTEND_FRAMES < capabilities.max_frames
        assert [kind.kind for kind in mode.references] == ["source", "keyframe"]


def test_the_mode_decides_a_source_run_not_the_source():
    """An edit carries a source as well, so a source on another mode does not make a source run."""
    assert "source" not in clip_payload(job(source=VideoSource(name="clip.mp4", data=b"clip")))


def edit_job(**overrides):
    fields = {"mode": "edit", "width": 1024, "height": 576, "source": VideoSource("take.mp4", b"take")}
    return job(**{**fields, **overrides})


def test_an_edit_sends_its_source_with_its_sound_then_its_pictures_with_the_source_on_the_reference_edge():
    payload = clip_payload(edit_job(pictures=(picture(b"cast"),)))

    assert payload["references"] == [
        {"kind": "video", "data": encoded(b"take"), "sound": True},
        {"kind": "picture", "png": encoded(b"cast")},
    ]
    # The child caps the source's area by its own rule for that edge, as row 9 of S5 ran it.
    assert payload["reference_edge"] == REFERENCE_EDGE == 288
    assert "reference_pixels" not in payload
    assert (payload["width"], payload["height"], payload["frames"]) == (1024, 576, 124)
    assert "pictures" not in payload


def test_an_edit_lists_its_clips_and_sounds_after_its_source_in_the_order_sent():
    """The source stays first and keeps its sound, so it is <Audio 1> and <Video 1>; the listed
    media follow it as a Generate run lists them, and a reference track goes last."""
    clip = VideoClipReference(name="walk.mp4", data=b"walk", with_sound=True)
    payload = clip_payload(
        edit_job(
            pictures=(picture(b"cast"),),
            clips=(clip,),
            sounds=(sound(b"rain"),),
            order=(AUDIO, VIDEO, PICTURE),
            audio=sound(b"track"),
            audio_role=REFERENCE,
        )
    )

    assert payload["references"] == [
        {"kind": "video", "data": encoded(b"take"), "sound": True},
        {"kind": "audio", "data": encoded(b"rain")},
        {"kind": "video", "data": encoded(b"walk"), "sound": True},
        {"kind": "picture", "png": encoded(b"cast")},
        {"kind": "audio", "data": encoded(b"track")},
    ]
    assert "audio" not in payload and "audio_drive" not in payload


def test_an_edit_reference_clip_is_held_to_the_reference_clip_rule_and_its_source_to_the_source_rule():
    clip = VideoClipReference(name="walk.mp4", data=b"walk")
    child, probe = engine(), engine(False, {"frames": 124, "rate": 24}, {"frames": 21, "rate": 24})

    with pytest.raises(InvalidJob, match=re.escape("takes a reference clip of at least 0.92 s. Use a longer clip.")):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(edit_job(clips=(clip,), order=(VIDEO,)))

    asked = probe.request.call_args.args[0]["clips"]
    assert [(entry["index"], entry["data"]) for entry in asked] == [(0, encoded(b"take")), (1, encoded(b"walk"))]
    child.request.assert_not_called()


def test_an_unreadable_edit_reference_clip_is_named_as_a_reference_clip():
    clip = VideoClipReference(name="walk.mp4", data=b"walk")
    child, probe = engine(), engine(False, {"frames": 124, "rate": 24}, {"error": "unreadable"})

    with pytest.raises(InvalidJob, match=re.escape("MiniMax H3 could not read the reference clip.")):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(edit_job(clips=(clip,), order=(VIDEO,)))


def test_an_edit_takes_the_configured_edge_and_never_puts_its_source_above_the_clip_it_makes():
    assert clip_payload(edit_job(), reference_edge=448)["reference_edge"] == 448
    assert clip_payload(edit_job(width=512, height=288), reference_edge=448)["reference_edge"] == 288


def test_an_edit_prompt_names_the_edit_once_and_a_generate_prompt_never():
    assert clip_payload(edit_job()).get("prompt") == f"{EDIT_SUMMARY} a fox"
    named = f"summary: [video editing] {EDIT_SUMMARY.removesuffix('.')} in which a fox runs."
    assert clip_payload(edit_job(prompt=named))["prompt"] == named
    assert clip_payload(job())["prompt"] == "a fox"


def test_an_edit_takes_no_fast_mode():
    with pytest.raises(
        InvalidJob, match=re.escape("MiniMax H3 on CUDA has no Fast mode for Edit. Turn Fast mode off.")
    ):
        clip_payload(edit_job(fast_mode=True))


def test_an_edit_source_is_counted_before_the_model_loads_and_refused_by_the_source_rule():
    child, probe = engine(), engine(False, {"frames": 346, "rate": 24})

    with pytest.raises(InvalidJob, match=re.escape("This mode takes a source clip of at most 14.38 s. Trim the clip.")):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(edit_job())

    assert probe.request.call_args.args[0]["clips"] == [{"index": 0, "kind": "video", "data": encoded(b"take")}]
    child.request.assert_not_called()


def test_an_unreadable_source_is_named_as_the_source():
    child, probe = engine(), engine(False, {"error": "unreadable"})

    with pytest.raises(InvalidJob, match=re.escape("MiniMax H3 could not read the source clip. Send an MP4 or a MOV.")):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(edit_job())


def test_a_flash_edit_runs_its_six_steps():
    payload = clip_payload(edit_job(), FLASH_CAPABILITIES.name, flash_schedule)
    assert (payload["steps"], payload["forwards"]) == (6, 6)


def test_a_lora_that_declares_the_fl2va_transformer_runs_on_it_with_viggles_grid_and_pin_release(tmp_path):
    child = Mock()
    child.request.side_effect = [{"clips": [{"index": 0, "frames": 226, "rate": 24.0, "has_audio": True}]}, reply()]
    remake_gateway(tmp_path, child).run(remake())

    payload = child.request.call_args_list[-1].args[0]
    keys = ("ref_transformer", "sigmas", "pins_until", "steps", "forwards", "presentation", "weights")
    assert {key: payload[key] for key in keys} == {
        "ref_transformer": "fl2va",
        "sigmas": "swap",
        "pins_until": 0.9,
        "steps": 7,
        "forwards": 6,
        "presentation": "text",
        "weights": "bf16",
    }


def test_a_lora_without_a_declared_transformer_runs_the_released_schedule(tmp_path):
    table = lora_table(tmp_path, "remake", "old_film")
    child = Mock()
    child.request.return_value = reply()
    gateway = MinimaxH3CudaBackendGateway(child, loras=table, transformers={"remake": "fl2va"})

    gateway.run(job(loras=(LoraUse("old_film", 1.0),)))

    payload = child.request.call_args.args[0]
    assert not {"ref_transformer", "sigmas", "pins_until", "presentation", "weights"} & set(payload)
    released = clip_payload(job())
    assert (payload["steps"], payload["forwards"]) == (released["steps"], released["forwards"])


def test_flash_refuses_a_lora_that_needs_the_fl2va_transformer(tmp_path):
    # Remake was measured on Base only, and Flash has no FL2VA transformer of its own.
    table = lora_table(tmp_path, "remake")
    child = Mock()
    gateway = MinimaxH3CudaBackendGateway(
        child, FLASH_CAPABILITIES, flash_schedule, loras=table, transformers={"remake": "fl2va"}
    )
    with pytest.raises(InvalidJob, match="LoRA remake runs on H3 Base only"):
        gateway.run(job(pictures=(picture(),), loras=(LoraUse("remake", 1.0),)))
    child.request.assert_not_called()


def remake(**overrides):
    """A Remake job as the controller makes it: an edit of the source clip, painted frames on
    their frames, and the LoRA that declares FL2VA. The table takes the edit's pictures away."""
    settings = {
        "mode": "edit",
        "width": 832,
        "height": 480,
        "num_frames": 226,
        "source": VideoSource("source.mp4", b"source"),
        "references": (still(184, b"second"), still(12, b"first")),
        "loras": (LoraUse("remake", 1.0),),
    }
    return job(**{**settings, **overrides})


def remake_gateway(tmp_path, child):
    table = lora_table(tmp_path, "remake")
    return MinimaxH3CudaBackendGateway(child, loras=table, transformers={"remake": "fl2va"})


def test_remake_sends_the_source_first_each_painted_frame_as_a_picture_and_a_pin_and_the_source_sound(tmp_path):
    child = Mock()
    child.request.side_effect = [{"clips": [{"index": 0, "frames": 226, "rate": 24.0, "has_audio": True}]}, reply()]
    remake_gateway(tmp_path, child).run(remake())

    payload = child.request.call_args_list[-1].args[0]
    assert payload["references"] == [
        {"kind": "video", "data": encoded(b"source"), "sound": False},
        {"kind": "picture", "png": encoded(b"first")},
        {"kind": "picture", "png": encoded(b"second")},
    ]
    assert payload["reference_keyframes"] == [
        {"png": encoded(b"first"), "frame": 12},
        {"png": encoded(b"second"), "frame": 184},
    ]
    assert (payload["audio_drive"], payload["audio_drive_offset"]) == (encoded(b"source"), 0.0)
    # The source sits on the output's canvas and the pictures on its short edge, as the Mac reads them.
    assert (payload["reference_edge"], payload["reference_pixels"], payload["picture_edge"]) == (480, 832 * 480, 480)
    # It is an edit, so its prompt names the edit once, as every H3 edit prompt does.
    assert payload["prompt"] == f"{EDIT_SUMMARY} a fox"


@pytest.mark.parametrize(
    "change",
    [
        {"source": None},
        {"pictures": (picture(),)},
        {"clips": (VideoClipReference(name="a.mp4", data=b"a"),), "order": ("video",)},
        {"sounds": (sound(),), "order": ("audio",)},
    ],
)
def test_remake_takes_one_source_clip_and_no_other_sound(tmp_path, change):
    child = Mock()
    with pytest.raises(
        InvalidJob, match="LoRA remake edits one source clip with its painted frames, and takes nothing else"
    ):
        remake_gateway(tmp_path, child).run(remake(**change))
    child.request.assert_not_called()


def test_media_facts_come_from_the_probe_child_in_memory_for_the_clips_and_the_source():
    """The bytes go to the child on its pipe, as a run's do; the studio writes no file."""
    child = engine(
        False,
        {"frames": 72, "rate": 24, "width": 1920, "height": 1080, "has_audio": True},
        {"error": "unreadable"},
        {"frames": 124, "rate": 24, "width": 512, "height": 288, "has_audio": False},
    )
    probe = engine(
        False,
        {"frames": 72, "rate": 24, "width": 1920, "height": 1080, "has_audio": True},
        {"error": "unreadable"},
        {"frames": 124, "rate": 24, "width": 512, "height": 288, "has_audio": False},
    )
    payload = {
        "mode": "edit",
        "references": [{"kind": "video", "data": "a"}, {"kind": "video", "data": "b"}],
        "source": {"name": "s.mp4", "data": "s"},
    }

    decoded = MinimaxH3CudaBackendGateway(child, probe=probe).media_facts(payload)

    asked = probe.request.call_args.args[0]
    assert [clip["data"] for clip in asked["clips"]] == ["a", "b", "s"] and asked["type"] == "probe"
    probe.stop.assert_called_once()
    first, second = decoded["references"]
    assert (first["width"], first["height"], first["seconds"], first["has_audio"]) == (1920, 1080, 3.0, True)
    assert "width" not in second
    assert (decoded["source_width"], decoded["source_frames"], decoded["source_has_audio"]) == (512, 124, False)
    child.request.assert_not_called()


def test_media_facts_without_a_clip_start_no_child():
    child, probe = engine(), engine()
    payload = {"references": [{"kind": "picture", "image": "x"}]}

    assert MinimaxH3CudaBackendGateway(child, probe=probe).media_facts(payload) == payload
    probe.request.assert_not_called()


READ = {"frames": 24, "rate": 24, "width": 512, "height": 288, "has_audio": False}


def facts_payload(*names):
    return {"references": [{"kind": "video", "data": encoded(name.encode())} for name in names]}


def test_a_run_reuses_what_its_memory_check_read_so_a_clip_starts_the_probe_child_once():
    """The check at Run and the length check before the run read the same clip: one probe."""
    child, probe = engine(), engine(False, READ)
    gateway = MinimaxH3CudaBackendGateway(child, probe=probe)

    gateway.media_facts(facts_payload("walk.mp4"))
    gateway.run(clip_job("walk.mp4"))

    assert probe.request.call_count == 1 and probe.stop.call_count == 1
    assert child.request.call_count == 1 and "references" in child.request.call_args.args[0]


def test_a_reused_reading_still_refuses_a_clip_of_a_length_the_model_cannot_take():
    child, probe = engine(), engine(False, {"frames": 4, "rate": 24, "width": 8, "height": 8, "has_audio": False})
    gateway = MinimaxH3CudaBackendGateway(child, probe=probe)
    gateway.media_facts(facts_payload("walk.mp4"))

    with pytest.raises(InvalidJob):
        gateway.run(clip_job("walk.mp4"))
    assert probe.request.call_count == 1
    child.request.assert_not_called()


def test_a_clip_the_memory_check_did_not_read_is_probed_alone_and_a_run_keeps_no_reading():
    child, probe = engine(), engine(False, READ)
    gateway = MinimaxH3CudaBackendGateway(child, probe=probe)
    gateway.media_facts(facts_payload("walk.mp4"))

    gateway.run(clip_job("walk.mp4", "run.mp4"))

    assert [clip["data"] for clip in probe.request.call_args.args[0]["clips"]] == [encoded(b"run.mp4")]
    assert gateway._probed == {}
    gateway.run(clip_job("walk.mp4"))
    assert probe.request.call_count == 3


def test_readings_no_run_takes_stay_only_for_the_newest_clips():
    gateway = MinimaxH3CudaBackendGateway(engine(), probe=engine(False, READ))

    gateway.media_facts(facts_payload(*(f"clip{number}.mp4" for number in range(PROBED_KEPT + 3))))

    assert len(gateway._probed) == PROBED_KEPT
    gateway.media_facts(facts_payload("clip0.mp4"))
    assert len(gateway._probed) == PROBED_KEPT


def test_a_clip_that_is_not_base64_is_still_read_by_its_text():
    probe = engine()
    gateway = MinimaxH3CudaBackendGateway(engine(), probe=probe)
    gateway._check_clips({"references": [{"kind": "video", "data": "not base64!"}]})
    assert probe.request.call_args.args[0]["clips"][0]["data"] == "not base64!"


def test_a_source_run_takes_out_what_its_memory_check_read_of_the_source():
    """An extend or a video to audio reads its source's facts only for the memory check, so the
    run removes them: no digest of a private source stays behind it."""
    child = Mock()
    child.running.return_value = False
    child.request.return_value = {"mp4": encoded(b"mp4"), "width": 512, "height": 288, "frames": 73, "frame_rate": 24}
    gateway = MinimaxH3CudaBackendGateway(child, probe=engine(False, READ))
    gateway.media_facts({"mode": "video_to_audio", "source": {"data": encoded(b"clip")}})
    assert len(gateway._probed) == 1

    gateway.run(scoring())

    assert gateway._probed == {}


def test_a_runs_sounds_are_read_in_the_same_probe_as_its_clips_and_kept_nowhere():
    """One child start reads every clip and every sound; a sound's sent seconds are dropped."""
    probe = Mock()

    def answer(request, on_step, cancelled):
        return {
            "clips": [
                {"index": clip["index"], **READ}
                if clip["kind"] == "video"
                else {"index": clip["index"], **({"seconds": 20.0} if clip["data"] != "YnJva2Vu" else {"error": "x"})}
                for clip in request["clips"]
            ]
        }

    probe.request.side_effect = answer
    gateway = MinimaxH3CudaBackendGateway(engine(), probe=probe)
    payload = {
        "num_frames": 73,
        "references": [
            {"kind": "video", "data": encoded(b"walk.mp4"), "seconds": 0.1},
            {"kind": "audio", "data": "c291bmQ=", "seconds": 0.1},
            {"kind": "audio", "data": "YnJva2Vu", "seconds": 0.1},
        ],
        "audio": {"name": "t.wav", "data": "dHJhY2s=", "seconds": 0.1},
    }

    decoded = gateway.media_facts(payload)

    [asked] = [call.args[0] for call in probe.request.call_args_list]
    assert [(clip["index"], clip["kind"]) for clip in asked["clips"]] == [
        (0, "video"),
        (1, "audio"),
        (2, "audio"),
        (3, "audio"),
    ]
    # Each sound is read one second past the clip being made, and no further.
    assert [clip.get("longest") for clip in asked["clips"]] == [None, 73 / 24, 73 / 24, 73 / 24]
    clip, sound, broken = decoded["references"]
    assert clip["seconds"] == 1.0 and sound["seconds"] == 20.0 and "seconds" not in broken
    # A track without a role is a reference on CUDA: it adds rows, so it is read too.
    assert decoded["audio"]["seconds"] == 20.0
    assert list(gateway._probed) == [hashlib.sha256(b"walk.mp4").hexdigest()]


@pytest.mark.parametrize("source_job", (scoring(), scoring(mode="extend", num_frames=48)), ids=("v2a", "extend"))
def test_a_source_the_child_cannot_read_is_refused_before_the_run_loads_weights(source_job):
    """A refusal here comes from the probe child, which loads no weights; the run's child, which
    loads them on its start, is never asked."""
    child = Mock()
    child.running.return_value = False
    gateway = MinimaxH3CudaBackendGateway(child, probe=engine(False, {"error": "unreadable"}))

    with pytest.raises(InvalidJob, match=r"^MiniMax H3 could not read the source clip\. Send an MP4 or a MOV\.$"):
        gateway.run(source_job)

    child.request.assert_not_called()
    assert gateway._probed == {}


def test_a_source_the_memory_check_read_starts_no_probe_at_run():
    child = Mock()
    child.running.return_value = False
    child.request.return_value = {"mp4": encoded(b"mp4"), "width": 512, "height": 288, "frames": 73, "frame_rate": 24}
    probe = engine(False, READ)
    gateway = MinimaxH3CudaBackendGateway(child, probe=probe)
    gateway.media_facts({"mode": "video_to_audio", "source": {"data": encoded(b"clip")}})
    probe.request.reset_mock()

    gateway.run(scoring())

    probe.request.assert_not_called()
    assert [call.args[0].get("type") for call in child.request.call_args_list] == [None]
    assert gateway._probed == {}


def test_forgetting_media_facts_drops_every_clip_the_memory_check_read():
    """Admission refused the run, so no run takes the source out; the studio's forget does."""
    gateway = MinimaxH3CudaBackendGateway(engine(), probe=engine(False, READ))
    gateway.media_facts({"mode": "video_to_audio", "source": {"data": encoded(b"clip")}})
    assert len(gateway._probed) == 1

    gateway.forget_media_facts()

    assert gateway._probed == {}


def test_a_silent_edit_source_goes_without_its_sound_and_one_with_sound_keeps_it():
    """Asking diffusers for the sound of a source with no sound stream crashed the child with an
    IndexError, so every CUDA edit of a silent clip failed. The probe now says which it is."""
    for has_audio in (False, True):
        child = engine(True, {"frames": 124, "rate": 24, "has_audio": has_audio})
        MinimaxH3CudaBackendGateway(child).run(edit_job())
        sent = child.request.call_args.args[0]
        assert sent["references"][0] == {"kind": "video", "data": encoded(b"take"), "sound": has_audio}
        assert sent["include_audio"] is True and "audio_drive" not in sent


def test_a_silent_remake_source_keeps_no_soundtrack_and_makes_none(tmp_path):
    """Remake keeps its source's sound as a drive. A silent source has none to keep, so the clip is
    silent too, never a soundtrack the model made up."""
    child = Mock()
    child.request.side_effect = [{"clips": [{"index": 0, "frames": 226, "rate": 24.0, "has_audio": False}]}, reply()]

    remake_gateway(tmp_path, child).run(remake())

    sent = child.request.call_args.args[0]
    assert "audio_drive" not in sent and "audio_drive_offset" not in sent
    assert sent["include_audio"] is False and sent["references"][0]["sound"] is False


def test_a_generate_run_has_no_source_to_silence():
    clip = VideoClipReference(name="walk.mp4", data=b"walk")
    child = engine(True, {"frames": 124, "rate": 24, "has_audio": False})
    MinimaxH3CudaBackendGateway(child).run(job(clips=(clip,), order=(VIDEO,)))
    assert child.request.call_args.args[0]["references"][0]["sound"] is False


@pytest.mark.parametrize(
    ("make", "label"),
    [
        (lambda clips: job(clips=clips, order=(VIDEO,) * len(clips)), "<Video 2>"),
        (lambda clips: edit_job(clips=clips[1:], order=(VIDEO,)), "<Video 2>"),
    ],
)
def test_a_reference_clip_sent_with_its_sound_but_holding_none_is_refused_by_its_label(make, label):
    """A clip with no sound stream cannot lend its sound. It is refused before the model loads,
    by the label the prompt uses for it, rather than run without the sound it was sent for."""
    clips = (
        VideoClipReference(name="walk.mp4", data=b"walk", with_sound=False),
        VideoClipReference(name="talk.mp4", data=b"talk", with_sound=True),
    )
    child, probe = (
        engine(),
        engine(False, {"frames": 124, "rate": 24, "has_audio": True}, {"frames": 124, "rate": 24, "has_audio": False}),
    )

    with pytest.raises(InvalidJob, match=re.escape(f"{label} has no sound track. Turn off its soundtrack.")):
        MinimaxH3CudaBackendGateway(child, probe=probe).run(make(clips))

    child.request.assert_not_called()


SILENT = {"frames": 124, "rate": 24, "has_audio": False}


@pytest.mark.parametrize(
    ("reading", "make"),
    [
        (SILENT, lambda: job(clips=(VideoClipReference("talk.mp4", b"talk", with_sound=True),), order=(VIDEO,))),
        ({"error": "unreadable"}, lambda: clip_job("walk.mp4")),
        ({"frames": 346, "rate": 24, "has_audio": False}, lambda: clip_job("walk.mp4")),
        ({"error": "unreadable"}, lambda: scoring(mode="extend", num_frames=48)),
    ],
    ids=("no-soundtrack", "unreadable-clip", "long-clip", "unreadable-source"),
)
def test_a_clip_refused_before_the_run_keeps_the_loaded_model(reading, make):
    """A warm child answers the probe and is never sent the job, so the engine is as it was. The
    refusal is a RejectedInput, which the run use case leaves loaded; a plain InvalidJob freed the
    model, and the next run on Spark paid a 78 s reload."""
    child = engine(True, reading)

    with pytest.raises(RejectedInput):
        MinimaxH3CudaBackendGateway(child).run(make())

    assert [call.args[0]["type"] for call in child.request.call_args_list] == ["probe"]


def _run_through_the_use_case(child):
    import threading

    from studio.l2_use_cases.run_video_use_case import RunVideoUseCase
    from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
        InMemoryModelResidencyGateway,
    )
    from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
    from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
        InMemoryVideoBackendCatalogGateway,
    )

    gateway = MinimaxH3CudaBackendGateway(child)
    residency = InMemoryModelResidencyGateway({"minimax_h3": gateway})
    catalog = InMemoryVideoBackendCatalogGateway({"minimax_h3": gateway}, "minimax_h3", ("minimax_h3",))
    use_case = RunVideoUseCase(catalog, InMemoryProgressGateway(), threading.Lock(), residency)
    clip = VideoClipReference("talk.mp4", b"talk", with_sound=True)
    return use_case, residency, job(clips=(clip,), order=(VIDEO,))


def test_a_run_refused_before_the_request_leaves_the_warm_model_child_running():
    """On Spark on 2026-12-11 the no-soundtrack refusal freed 44 GiB (Flash) and 63 GiB (Base) in
    about 1 s, and the next run paid a 78 s reload: the use case stops the child for any failure
    but a RejectedInput."""
    child = engine(True, SILENT)
    use_case, residency, refused = _run_through_the_use_case(child)

    with pytest.raises(InvalidJob, match=r"^<Video 1> has no sound track\. Turn off its soundtrack\.$"):
        use_case.execute(refused, "minimax_h3", "run")

    child.stop.assert_not_called()
    assert residency.resident_ids() == ("minimax_h3",)


def test_a_run_that_fails_in_the_child_still_frees_the_model():
    """A failure after the job reached the child may have left the engine broken, so it frees it."""
    child = engine(True, {"frames": 124, "rate": 24, "has_audio": True})
    probe = child.request.side_effect
    child.request.side_effect = lambda payload, *rest: (
        probe(payload, *rest) if payload.get("type") == "probe" else (_ for _ in ()).throw(RuntimeError("CUDA error"))
    )
    use_case, residency, run = _run_through_the_use_case(child)

    with pytest.raises(RuntimeError, match="CUDA error"):
        use_case.execute(run, "minimax_h3", "run")

    child.stop.assert_called_once()
    assert residency.resident_ids() == ()


@pytest.mark.parametrize(
    "make",
    [
        lambda: job(references=(still(0, b"a"), still(0, b"b"))),
        lambda: job(loras=(LoraUse("warm", 1.0),), audio=VideoAudio(b"wav", "a.wav"), mode="video_to_audio"),
    ],
    ids=("payload", "lora-gate"),
)
def test_any_refusal_before_the_request_keeps_the_loaded_model(make):
    """The payload and the LoRA gate refuse before the child hears of the job, as the clip checks
    do, so their refusals keep the model loaded too."""
    child = engine(True)

    with pytest.raises(RejectedInput):
        MinimaxH3CudaBackendGateway(child).run(make())

    child.request.assert_not_called()
