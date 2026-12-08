import base64
import itertools
import re
from dataclasses import replace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.lora import LoraUse
from studio.l1_entities.reference import AUDIO, PICTURE, REFERENCE, VIDEO
from studio.l1_entities.video_job import (
    VideoAudio,
    VideoClipReference,
    VideoEdit,
    VideoJob,
    VideoPicture,
    VideoReference,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import (
    minimax_h3_cuda_backend_gateway as gateway_module,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import FLASH_CAPABILITIES, REFERENCE_EDGE
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
    MinimaxH3CudaBackendGateway,
    clip_payload,
    flash_schedule,
)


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


def test_text_runs_the_released_fifty_steps_and_fast_mode_twenty():
    assert clip_payload(job()) == {
        "prompt": "a fox",
        "width": 512,
        "height": 288,
        "frames": 124,
        "seed": 7,
        "steps": 50,
        "forwards": 49,
        "include_audio": True,
    }
    fast = clip_payload(job(fast_mode=True))
    assert (fast["steps"], fast["forwards"]) == (20, 19)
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


def test_keyframes_beside_a_reference_track_are_refused_and_never_sent_as_pictures():
    """No released path takes a keyframe and a reference track together, and a keyframe sent as a
    picture would lose its frame. A drive track still rides on keyframes."""
    with pytest.raises(InvalidJob, match="does not take keyframes with an audio reference"):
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


def test_pictures_beside_keyframes_go_with_them_to_the_keyframe_workflow():
    payload = clip_payload(job(pictures=(picture(b"p"),), references=(still(0, b"a"), still(60, b"b"))))

    assert payload["pictures"] == [encoded(b"p")]
    assert payload["first"] == encoded(b"a") and payload["keyframes"] == [{"png": encoded(b"b"), "frame": 60}]
    assert payload["reference_edge"] == REFERENCE_EDGE
    assert "reference_edge" not in clip_payload(job(references=(still(0, b"a"),)))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"edit": VideoEdit(adapter="a", strength=1.0, lora_file="", clip=b"", clip_name="c")}, "Edit"),
        ({"loras": (LoraUse("style", 1.0),)}, "LoRAs"),
    ],
)
def test_what_this_engine_cannot_run_is_refused(change, message):
    with pytest.raises(InvalidJob, match=message):
        clip_payload(job(**change))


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


def test_keyframes_beside_a_reference_clip_are_refused_by_name():
    clip = VideoClipReference(name="walk.mp4", data=b"mp4")
    with pytest.raises(InvalidJob, match="does not take keyframes with a reference clip or an audio reference"):
        clip_payload(job(clips=(clip,), order=(VIDEO,), references=(still(0),)))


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
    replies = itertools.cycle(probe_replies or ({"frames": 24, "rate": 24},))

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
    child = engine(True, {"frames": frames, "rate": 24})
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


def test_on_ref2va_every_keyframe_goes_by_its_frame_beside_the_pictures_and_a_track(monkeypatch):
    monkeypatch.setattr(gateway_module, "KEYFRAMES_BESIDE_PICTURES", "ref2va")
    payload = clip_payload(
        job(
            pictures=(picture(b"p"),),
            references=(still(72, b"z"), still(0, b"a")),
            audio=sound(b"t"),
            audio_role=REFERENCE,
        ),
        reference_edge=320,
    )

    assert payload["reference_keyframes"] == [{"png": encoded(b"a"), "frame": 0}, {"png": encoded(b"z"), "frame": 72}]
    assert (payload["pictures"], payload["audio"], payload["reference_edge"]) == ([encoded(b"p")], encoded(b"t"), 320)
    assert not {"first", "last", "keyframes"} & set(payload)
    with pytest.raises(InvalidJob, match="one still per frame"):
        clip_payload(job(pictures=(picture(),), references=(still(5), still(5))))
    payload = clip_payload(job(pictures=(picture(b"p"),), references=(still(5, b"m"),)))
    assert "audio" not in payload and payload["reference_keyframes"] == [{"png": encoded(b"m"), "frame": 5}]
