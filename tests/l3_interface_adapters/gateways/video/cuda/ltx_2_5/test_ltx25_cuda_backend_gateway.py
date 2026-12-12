import base64
from dataclasses import replace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import Cancelled, InvalidJob
from studio.l1_entities.lora import LoraUse
from studio.l1_entities.video_job import VideoAudio, VideoEdit, VideoJob
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5 import ltx25_cuda_backend_gateway as prepared_module
from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_backend_gateway import (
    Ltx25CudaBackendGateway,
    clip_payload,
)


def job(**overrides):
    base = VideoJob(prompt="a fox", width=768, height=512, num_frames=97, frame_rate=24, seed=7)
    return replace(base, **overrides) if overrides else base


def test_the_payload_carries_values_and_a_step_count():
    payload = clip_payload(job())

    assert payload == {
        "prompt": "a fox",
        "width": 768,
        "height": 512,
        "frames": 97,
        "frame_rate": 24,
        "seed": 7,
        "enhance": False,
        "include_audio": True,
    }


def test_a_missing_seed_becomes_zero():
    assert clip_payload(job(seed=None))["seed"] == 0


def test_a_run_turns_the_reply_into_a_video_result():
    child = Mock()
    child.request.return_value = {
        "mp4": base64.b64encode(b"mp4").decode(),
        "width": 768,
        "height": 512,
        "frames": 97,
        "steps": 30,
    }
    gateway = Ltx25CudaBackendGateway(child)
    progress = Mock()

    result = gateway.run(job(), progress, lambda: False)

    assert (result.mp4, result.width, result.height, result.num_frames, result.frame_rate) == (b"mp4", 768, 512, 97, 24)
    assert gateway.capabilities().backend_id == "ltx_2_5"


def test_a_cancelled_job_never_reaches_the_child():
    child = Mock()
    with pytest.raises(Cancelled):
        Ltx25CudaBackendGateway(child).run(job(), None, lambda: True)
    child.request.assert_not_called()


def test_release_stops_the_child():
    child = Mock()
    Ltx25CudaBackendGateway(child).release()
    child.stop.assert_called_once()


def test_progress_reaches_the_caller_and_a_missing_cancelled_is_allowed():
    """The caller takes (step, total, phase). The first order passed (1, step, total), so the
    page read "step 1 of 2", then "of 3", and so on while the sampler ran."""
    child = Mock()

    def request(payload, on_step, should_stop):
        on_step(3, 30)
        return {"mp4": "", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "steps": 30}

    child.request.side_effect = request
    progress = Mock()

    Ltx25CudaBackendGateway(child).run(job(), progress, None)

    progress.assert_called_once_with(3, 30, 1)


def test_a_run_without_cancellation_still_reaches_the_child():
    child = Mock()
    child.request.return_value = {"mp4": "", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "steps": 30}
    Ltx25CudaBackendGateway(child).run(job(), None, None)
    child.request.assert_called_once()


def test_a_step_without_a_progress_callback_is_harmless():
    child = Mock()

    def request(payload, on_step, should_stop):
        on_step(1, 30)
        return {"mp4": "", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "steps": 30}

    child.request.side_effect = request
    Ltx25CudaBackendGateway(child).run(job(), None, lambda: False)


def test_load_waits_for_the_child_to_say_ready():
    child = Mock()
    gateway = Ltx25CudaBackendGateway(child)

    gateway.load()

    child.wait_ready.assert_called_once_with()


def test_a_keyframe_crosses_with_its_frame_index_and_strength():
    from studio.l1_entities.video_job import VideoReference

    reference = VideoReference(name="first.png", png=b"png", frame_index=0, strength=0.8)
    payload = clip_payload(job(references=(reference,)))

    assert payload["references"] == [{"png_base64": "cG5n", "frame_index": 0, "strength": 0.8}]


def test_a_run_without_keyframes_sends_no_references():
    assert "references" not in clip_payload(job())


def test_an_edit_sends_its_clip_and_adapter_to_the_child():
    edit = VideoEdit("day-to-night", 0.8, "night.safetensors", b"clip", "clip.mp4", card="Day-To-Night")

    assert clip_payload(job(edit=edit))["edit"] == {
        "adapter": "day-to-night",
        "strength": 0.8,
        "lora_file": "night.safetensors",
        "card": "Day-To-Night",
        "clip": base64.b64encode(b"clip").decode("ascii"),
    }


def test_deblur_reaches_the_child():
    edit = VideoEdit("deblur", 1.0, "deblur.safetensors", b"clip", "clip.mp4", card="Deblur")
    assert clip_payload(job(edit=edit))["edit"]["adapter"] == "deblur"


@pytest.mark.parametrize(
    "overrides",
    [
        {"edit": VideoEdit("custom", 1.0, "", b"clip", "clip.mp4")},
        {"fast_mode": True},
        {"loras": (LoraUse("unsupported", 1.0),)},
    ],
)
def test_unsupported_jobs_fail_before_the_child_starts(overrides):
    child = Mock()

    with pytest.raises(InvalidJob):
        Ltx25CudaBackendGateway(child).run(job(**overrides))

    child.request.assert_not_called()


def test_a_silent_request_preserves_the_output_flag():
    assert clip_payload(job(include_audio=False))["include_audio"] is False


def test_a_track_crosses_as_base64():
    payload = clip_payload(job(audio=VideoAudio(b"wav-bytes", "track.wav")))

    assert payload["audio"] == base64.b64encode(b"wav-bytes").decode()
    assert payload["include_audio"] is True


def test_a_prompt_the_enhancer_wrote_is_not_enhanced_again():
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.rewriter import RewrittenPrompts

    child = Mock()
    child.request.return_value = {"mp4": "", "width": 8, "height": 8, "frames": 2, "frame_rate": 24, "steps": 8}
    rewritten = RewrittenPrompts()
    rewritten.add("Longer.", ())
    gateway = Ltx25CudaBackendGateway(child, rewritten)

    gateway.run(job(prompt="Longer.", enhance=True))
    gateway.run(job(prompt="a fox", enhance=True))

    assert [call.args[0]["enhance"] for call in child.request.call_args_list] == [False, True]


def test_a_prepare_fetches_what_a_run_reads_offline_then_waits_for_the_child(monkeypatch):
    steps = []
    child = Mock()
    child.wait_ready.side_effect = lambda: steps.append("ready")
    monkeypatch.setattr(prepared_module, "run_step", lambda command, what: steps.append((command, what)))

    Ltx25CudaBackendGateway(child, None, ("uv", "child.py", "--fetch-edit")).prepare()

    assert steps == [(["uv", "child.py", "--fetch-edit"], "download the LTX-2.5 Edit weights"), "ready"]


def test_a_prepare_with_nothing_to_fetch_only_waits_for_the_child(monkeypatch):
    monkeypatch.setattr(prepared_module, "run_step", lambda command, what: pytest.fail("nothing to fetch"))
    child = Mock()

    Ltx25CudaBackendGateway(child).prepare()

    child.wait_ready.assert_called_once_with()
