"""The child's Remake pieces: the FL2VA transformer in the picture slot, Viggle's sigma grid,
the keyframe release and the hook on full-precision layers."""

import re
import sys
import types

import pytest

torch = pytest.importorskip("torch")
nn = torch.nn

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child  # noqa: E402


def test_the_swap_grid_gives_each_stream_the_sigmas_viggle_logged():
    # Logged by the Remake run on office: video at shift 12, audio at shift 3.
    video = child.stream_sigmas(child.REMAKE_SIGMAS["swap"], 12.0)
    audio = child.stream_sigmas(child.REMAKE_SIGMAS["swap"], 3.0)
    assert video == pytest.approx([1.0, 0.990476, 0.965243, 0.923077, 0.8, 0.631579, 0.0], abs=1e-6)
    assert audio == pytest.approx([1.0, 0.963, 0.8741, 0.75, 0.5, 0.3, 0.0], abs=1e-3)


class Scheduler:
    def __init__(self):
        self.calls = []

    def set_timesteps(self, steps=None, device=None, sigmas=None):
        self.calls.append((steps, device, sigmas))


class Pipe:
    def __init__(self):
        self.transformer = nn.Linear(2, 2)
        self.transformer_ref = nn.Linear(2, 2)
        self.scheduler = Scheduler()
        self.audio_scheduler = Scheduler()


def test_a_remake_job_runs_the_fl2va_transformer_in_the_picture_slot_and_puts_it_back():
    pipe = Pipe()
    stock = pipe.transformer_ref
    with child.remade(pipe, {"ref_transformer": "fl2va"}) as partition:
        assert pipe.transformer_ref is pipe.transformer
        assert partition == "transformer"
    assert pipe.transformer_ref is stock


def test_a_job_without_remake_keeps_the_stock_slot_and_the_default_schedule():
    pipe = Pipe()
    stock = pipe.transformer_ref
    with child.remade(pipe, {"pictures": ["png"]}) as partition:
        assert pipe.transformer_ref is stock
        assert partition == "transformer_ref"
        pipe.scheduler.set_timesteps(6, device="cpu")
    assert pipe.scheduler.calls == [(6, "cpu", None)]


def test_a_sigma_grid_replaces_each_schedule_for_the_job_only():
    pipe = Pipe()
    with child.remade(pipe, {"sigmas": "swap"}):
        pipe.scheduler.set_timesteps(6, device="cpu")
        pipe.audio_scheduler.set_timesteps(6, device="cpu")
    pipe.scheduler.set_timesteps(6, device="cpu")
    video, audio, after = pipe.scheduler.calls[0], pipe.audio_scheduler.calls[0], pipe.scheduler.calls[1]
    assert video[2] == pytest.approx(child.stream_sigmas(child.REMAKE_SIGMAS["swap"], 12.0))
    assert audio[2] == pytest.approx(child.stream_sigmas(child.REMAKE_SIGMAS["swap"], 3.0))
    assert after == (6, "cpu", None)


def test_the_slot_and_the_schedule_come_back_after_a_failed_run():
    pipe = Pipe()
    stock = pipe.transformer_ref
    with pytest.raises(RuntimeError), child.remade(pipe, {"ref_transformer": "fl2va", "sigmas": "swap"}):
        raise RuntimeError("out of memory")
    assert pipe.transformer_ref is stock
    assert "set_timesteps" not in vars(pipe.scheduler)


class State:
    """The denoiser's block state: 2 references, 2 keyframe rows, 3 target rows, then audio."""

    def __init__(self):
        self.num_condition_video_rows = 4
        self.num_condition_audio_rows = 0
        self.latents = torch.arange(7.0).reshape(7, 1)
        self.denoiser_input_fields = {
            "video_indices": torch.tensor([1, 2, 3, 4, 6, 7, 8]),
            "audio_indices": torch.tensor([5, 9]),
            "position_ids": torch.arange(10).reshape(10, 1),
            "token_tags": torch.arange(10),
        }
        self.row_timestep_plan = [(torch.tensor([0.5]), torch.zeros(10, dtype=torch.long))]
        self.noise_pred: torch.Tensor | None = None


def test_pins_hold_while_the_noise_is_at_or_above_the_release_level():
    seen = []

    def denoise(_self, _components, state, _index, _t):
        seen.append(state.latents.shape[0])
        state.noise_pred = torch.ones(1, state.latents.shape[0], 1)
        return _components, state

    step = child.release_pins(denoise, pinned_rows=2, until=0.9)
    state = State()
    step(None, None, state, 0, torch.tensor(0.05))  # noise 0.95
    assert seen == [7]


def test_below_the_release_level_the_pins_leave_the_sequence_and_come_back_as_zero_velocity():
    seen = {}

    def denoise(_self, _components, state, index, _t):
        fields = state.denoiser_input_fields
        seen.update(
            latents=state.latents.flatten().tolist(),
            video=fields["video_indices"].tolist(),
            audio=fields["audio_indices"].tolist(),
            rows=fields["position_ids"].flatten().tolist(),
            plan=state.row_timestep_plan[index][1].numel(),
        )
        state.noise_pred = torch.ones(1, state.latents.shape[0], 1)
        return _components, state

    step = child.release_pins(denoise, pinned_rows=2, until=0.9)
    state = State()
    fields = state.denoiser_input_fields
    step(None, None, state, 0, torch.tensor(0.2))  # noise 0.8

    assert seen == {
        "latents": [0, 1, 4, 5, 6],
        "video": [1, 2, 4, 5, 6],
        "audio": [3, 7],
        "rows": [0, 1, 2, 5, 6, 7, 8, 9],
        "plan": 8,
    }
    assert state.latents.flatten().tolist() == list(range(7))
    assert state.denoiser_input_fields is fields
    assert state.noise_pred is not None
    assert state.noise_pred.flatten().tolist() == [1, 1, 0, 0, 1, 1, 1]


def test_no_release_level_holds_the_pins_for_every_step():
    calls = []

    def denoise(_self, components, state, _index, _t):
        calls.append(state.latents.shape[0])
        return components, state

    child.release_pins(denoise, pinned_rows=2, until=None)(None, None, State(), 0, torch.tensor(0.5))
    assert calls == [7]


class LayoutStep:
    """diffusers' `ref2va` layout: its builder takes the latents and the geometry."""

    @staticmethod
    def build_ref2va_packed_sequence(tags, references, latents, *rest):
        return ("built", tuple(latents))

    def __call__(self, components, state):
        return components, state


def test_the_keyframe_layout_tells_the_release_how_many_rows_the_pins_take(monkeypatch):
    monkeypatch.setattr(child, "splice_keyframes", lambda packed, *rest: "spliced")
    layout = child.keyframed_reference_layout(LayoutStep)()
    layout.frames = (0, 36)
    geometry = (22, 4, 4, 6, 122, (1, 2, 2), 2, 2, 0)  # latent 4 x 6 under a 2 x 2 patch: 6 rows a frame

    layout.build_ref2va_packed_sequence(torch.ones(3), [], ["ref", "kf 0", "kf 36"], *geometry)
    assert child.PINS["rows"] == 12

    layout.frames = ()
    layout.build_ref2va_packed_sequence(torch.ones(3), [], ["ref"], *geometry)
    assert child.PINS["rows"] == 0


def test_the_release_goes_into_diffusers_ref2va_denoiser_once(monkeypatch):
    import sys
    import types

    calls = []

    class Denoiser:
        def __call__(self, components, state, index, t):
            calls.append(state.latents.shape[0])
            state.noise_pred = torch.ones(1, state.latents.shape[0], 1)
            return components, state

    module = types.ModuleType("diffusers.modular_pipelines.minimax_h3.denoise")
    monkeypatch.setattr(module, "MiniMaxH3Ref2VALoopDenoiser", Denoiser, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.modular_pipelines.minimax_h3.denoise", module)
    monkeypatch.setitem(child.PINS, "rows", 2)
    monkeypatch.setitem(child.PINS, "until", 0.9)

    child.install_pin_release()
    child.install_pin_release()
    Denoiser()(None, State(), 0, torch.tensor(0.05))  # noise 0.95: held
    Denoiser()(None, State(), 0, torch.tensor(0.2))  # noise 0.8: released
    assert calls == [7, 5]


class Tokenizer:
    """One token per character, so a test reads the presentation back as text."""

    def __call__(self, text, add_special_tokens):
        assert add_special_tokens is False
        return {"input_ids": [ord(letter) for letter in text]}


class TextEncoderStep:
    """diffusers' `ref2va` text encoder step: its stock call reads pixels."""

    video_sample_fps = 2.0

    def __init__(self, references):
        self.block = types.SimpleNamespace(prompt="Swap him.", normalized_references=references)

    def __call__(self, components, state):
        raise AssertionError("the stock presentation reads pixels")

    def get_block_state(self, state):
        return self.block

    def set_block_state(self, state, block):
        self.stored = block

    @staticmethod
    def _sample_video_condition_frames(frames, fps, sample_fps, patch):
        return [], [0.25, 1.25] if len(frames) == 4 else [0.25]


def fake_encoders(monkeypatch, step):
    embedded = {}

    def embeds(text_encoder, processor, token_ids, vision_inputs=None, **keywords):
        embedded.update(text="".join(chr(token) for token in token_ids), vision=vision_inputs, **keywords)
        return torch.zeros(1, len(token_ids), 2)

    module = types.ModuleType("diffusers.modular_pipelines.minimax_h3.encoders")
    monkeypatch.setattr(module, "MiniMaxH3Ref2VATextEncoderStep", step, raising=False)
    monkeypatch.setattr(module, "get_qwen3vl_prompt_embeds", embeds, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.modular_pipelines.minimax_h3.encoders", module)
    return embedded


def reference(kind, frames=0, sound=False):
    return types.SimpleNamespace(kind=kind, has_audio=sound, frames=[None] * frames)


def components():
    processor = types.SimpleNamespace(video_processor=types.SimpleNamespace(temporal_patch_size=2))
    return types.SimpleNamespace(
        tokenizer=Tokenizer(),
        processor=processor,
        fps=24.0,
        text_tag=1,
        text_encoder_layer=50,
        _execution_device="cpu",
        text_encoder=types.SimpleNamespace(dtype=torch.bfloat16),
    )


def test_the_text_presentation_labels_each_reference_and_reads_no_pixels(monkeypatch):
    step = TextEncoderStep([reference("video", 4), reference("image"), reference("image")])
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    assert embedded["text"] == ("<Video 1>: <0.2 seconds><1.2 seconds><Picture 1>: <Picture 2>: Swap him.")
    assert embedded["vision"] is None
    assert embedded["text_encoder_layer"] == 50
    assert step.stored.text_token_tags.tolist() == [1] * len(embedded["text"])


def test_the_text_presentation_names_a_sound_before_its_clip_and_a_track_alone(monkeypatch):
    step = TextEncoderStep([reference("video", 2, sound=True), reference("audio", sound=True)])
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    assert embedded["text"] == "<Audio 1>: <Video 1>: <0.2 seconds><Audio 2>: Swap him."


def test_a_text_presentation_job_replaces_the_stock_step_for_the_job_only(monkeypatch):
    stock = TextEncoderStep.__call__
    fake_encoders(monkeypatch, TextEncoderStep)
    with pytest.raises(RuntimeError), child.remade(Pipe(), {"presentation": "text"}):
        assert TextEncoderStep.__call__ is child.present_text
        raise RuntimeError("out of memory")
    assert TextEncoderStep.__call__ is stock
    with child.remade(Pipe(), {"pictures": ["png"]}):
        assert TextEncoderStep.__call__ is stock


@pytest.mark.parametrize("painted", [1, 3])
def test_a_remake_plan_names_its_references_as_the_child_presents_them(monkeypatch, painted):

    from studio.l1_entities.lora import Lora, LoraUse
    from studio.l1_entities.video_job import VideoJob, VideoReference, VideoSource
    from studio.l3_interface_adapters.controllers.video_controller import plan_request
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import offer
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        remake_payload,
    )

    remake = Lora("remake", "Remake", modes=("edit",), keyframes=(1, 4), pictures=False)
    tables = LoraFiles((LoraFile(remake, "remake.safetensors", transformer="fl2va"),), max_loras=1)

    body = {"mode": "edit", "prompt": "p", "width": 512, "height": 288, "num_frames": 73, "frame_rate": 24}
    body = {**body, "reference_count": painted, "loras": [{"id": "remake", "strength": 1.0}]}
    planned = plan_request(body, CAPABILITIES.backend_id, offer(tables, CAPABILITIES))
    stills = tuple(VideoReference("k.png", b"png", 10 * index, 1.0) for index in range(painted))
    job = VideoJob(
        "p",
        512,
        288,
        73,
        24,
        7,
        stills,
        source=VideoSource("s.mp4", b"clip"),
        loras=(LoraUse("remake", 1.0),),
        mode="edit",
    )
    sent = remake_payload(job, "H3", lambda fast: (6, 6))["references"]
    shown = [
        reference("video", 2, sound=entry["sound"]) if entry["kind"] == "video" else reference("image")
        for entry in sent
    ]
    step = TextEncoderStep(shown)
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    labels = [label for item in planned.reference_labels for label in item.labels]
    assert re.findall(r"<(?:Picture|Video|Audio) \d+>", embedded["text"]) == labels


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEklEQVR4nGP8z4AdMOEQH6QSAM1BAQ/oQeJvAAAAAElFTkSuQmCC"

GENERATE_MIXES = [
    # (listed kinds with a clip's sound, keyframes)
    ((("video", True),), 2),
    ((("picture", False), ("video", False), ("audio", False)), 1),
    ((("video", True), ("audio", False)), 3),
    ((("audio", False), ("picture", False)), 2),
]


def shown_as_diffusers_reads(sent):
    """The references the child hands diffusers, as its text encoder reads them: kind and sound."""
    return [
        reference("video", 2, sound=entry["sound"])
        if entry["kind"] == "video"
        else reference("audio", sound=True)
        if entry["kind"] == "audio"
        else reference("image")
        for entry in sent
    ]


@pytest.mark.parametrize(("listed", "keyframes"), GENERATE_MIXES)
def test_a_generate_plan_with_keyframes_names_its_media_as_the_child_presents_them(monkeypatch, listed, keyframes):
    """Keyframes beside listed media ride the video rows, so the vision tower never sees them and
    the prompt names only the listed media. The plan must not number them as pictures."""
    from studio.l1_entities.video_job import VideoAudio, VideoClipReference, VideoJob, VideoPicture, VideoReference
    from studio.l3_interface_adapters.controllers.video_controller import plan_request
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        clip_payload,
    )

    named = {"picture": {"name": "p.png", "image": PNG}, "video": {}, "audio": {}}
    entries = [
        {"kind": kind, **named[kind], **({"with_sound": sound} if kind == "video" else {})} for kind, sound in listed
    ]
    body = {"mode": "generate", "prompt": "p", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24}
    planned = plan_request(
        {**body, "references": entries, "reference_count": keyframes}, CAPABILITIES.backend_id, CAPABILITIES
    )
    media = {
        "picture": [VideoPicture("p.png", b"png")],
        "video": [VideoClipReference("c.mp4", b"clip", with_sound=sound) for kind, sound in listed if kind == "video"],
        "audio": [VideoAudio(b"wav", "a.wav")],
    }
    stills = tuple(VideoReference("k.png", b"key", 40 * index, 1.0) for index in range(keyframes))
    job = VideoJob(
        "p",
        512,
        288,
        124,
        24,
        7,
        stills,
        pictures=tuple(media["picture"] * sum(kind == "picture" for kind, _ in listed)),
        clips=tuple(media["video"]),
        sounds=tuple(media["audio"] * sum(kind == "audio" for kind, _ in listed)),
        order=tuple(kind for kind, _ in listed),
    )
    payload = clip_payload(job)
    step = TextEncoderStep(shown_as_diffusers_reads(payload["references"]))
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    labels = [label for item in planned.reference_labels for label in item.labels]
    assert re.findall(r"<(?:Picture|Video|Audio) \d+>", embedded["text"]) == labels
    assert [entry["frame"] for entry in payload["reference_keyframes"]] == [40 * index for index in range(keyframes)]


@pytest.mark.parametrize(
    "listed",
    [
        (("video", True), ("audio", False)),
        (("audio", False), ("picture", False), ("video", False)),
        (("audio", False),),
    ],
)
def test_an_edit_plan_with_listed_media_names_them_as_the_child_presents_them(monkeypatch, listed):
    """The source goes first with its sound, <Audio 1> and <Video 1>, so the listed media count
    on from there in the plan as in the run."""
    from studio.l1_entities.video_job import VideoAudio, VideoClipReference, VideoJob, VideoPicture, VideoSource
    from studio.l3_interface_adapters.controllers.video_controller import plan_request
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        clip_payload,
    )

    named = {"picture": {"name": "p.png", "image": PNG}, "video": {}, "audio": {}}
    entries = [
        {"kind": kind, **named[kind], **({"with_sound": sound} if kind == "video" else {})} for kind, sound in listed
    ]
    body = {"mode": "edit", "prompt": "p", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24}
    planned = plan_request({**body, "references": entries}, CAPABILITIES.backend_id, CAPABILITIES)
    job = VideoJob(
        "p",
        512,
        288,
        124,
        24,
        7,
        (),
        mode="edit",
        source=VideoSource("s.mp4", b"source"),
        pictures=tuple(VideoPicture("p.png", b"png") for kind, _ in listed if kind == "picture"),
        clips=tuple(
            VideoClipReference("c.mp4", b"clip", with_sound=sound) for kind, sound in listed if kind == "video"
        ),
        sounds=tuple(VideoAudio(b"wav", "a.wav") for kind, _ in listed if kind == "audio"),
        order=tuple(kind for kind, _ in listed),
    )
    payload = clip_payload(job)
    step = TextEncoderStep(shown_as_diffusers_reads(payload["references"]))
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    labels = [label for item in planned.reference_labels for label in item.labels]
    assert re.findall(r"<(?:Picture|Video|Audio) \d+>", embedded["text"]) == labels
    assert labels[:2] == ["<Audio 1>", "<Video 1>"]


@pytest.mark.parametrize("has_audio", [True, False])
def test_an_edit_plan_names_the_source_sound_only_when_the_child_is_sent_it(monkeypatch, has_audio):
    """The plan reads source_has_audio, and the gateway sends the source's sound only when the
    probe finds a stream, so both name <Audio 1> in the same case."""
    from studio.l1_entities.video_job import VideoAudio, VideoJob, VideoSource
    from studio.l3_interface_adapters.controllers.video_controller import plan_request
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        MinimaxH3CudaBackendGateway,
        clip_payload,
    )

    body = {"mode": "edit", "prompt": "p", "width": 512, "height": 288, "num_frames": 124, "frame_rate": 24}
    body = {**body, "references": [{"kind": "audio"}], "source_has_audio": has_audio}
    planned = plan_request(body, CAPABILITIES.backend_id, CAPABILITIES)
    job = VideoJob(
        "p",
        512,
        288,
        124,
        24,
        7,
        (),
        mode="edit",
        source=VideoSource("s.mp4", b"s"),
        sounds=(VideoAudio(b"wav", "a.wav"),),
        order=("audio",),
    )
    payload = clip_payload(job)
    from unittest.mock import Mock

    MinimaxH3CudaBackendGateway(Mock())._sound_as_found(payload, {0: {"has_audio": has_audio}}, "edit")
    step = TextEncoderStep(shown_as_diffusers_reads(payload["references"]))
    embedded = fake_encoders(monkeypatch, TextEncoderStep)

    child.present_text(step, components(), None)

    labels = [label for item in planned.reference_labels for label in item.labels]
    assert re.findall(r"<(?:Picture|Video|Audio) \d+>", embedded["text"]) == labels
    assert ("<Audio 2>" in labels) is has_audio


def test_one_request_gets_the_same_labels_from_the_plan_and_from_the_cuda_writer(monkeypatch):
    # The body test_references sends to the MLX writer: the run's references, as clip_payload
    # sends them, go through the child's own text presentation.
    from studio.l3_interface_adapters.controllers.video_controller import plan_request, video_job
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.minimax_h3_cuda_backend_gateway import (
        clip_payload,
    )
    from tests.l3_interface_adapters.gateways.video.mlx.minimax_h3.test_references import one_request_body

    body = one_request_body()
    sent = clip_payload(video_job(body, CAPABILITIES))["references"]
    kinds = {"picture": "image", "video": "video", "audio": "audio"}
    shown = [
        reference(
            kinds[entry["kind"]], 2 if entry["kind"] == "video" else 0, entry.get("sound", entry["kind"] == "audio")
        )
        for entry in sent
    ]
    embedded = fake_encoders(monkeypatch, TextEncoderStep)
    child.present_text(TextEncoderStep(shown), components(), None)
    plan = plan_request(body, CAPABILITIES.backend_id, CAPABILITIES)

    assert re.findall(r"<(?:Picture|Video|Audio) \d+>", embedded["text"]) == [
        label for item in plan.reference_labels for label in item.labels
    ]


class VideoDecodeStep:
    def __call__(self, components, state):
        return components, state


def fake_decoders(monkeypatch):
    module = types.ModuleType("diffusers.modular_pipelines.minimax_h3.decoders")
    monkeypatch.setattr(module, "MiniMaxH3VideoDecodeStep", VideoDecodeStep, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.modular_pipelines.minimax_h3.decoders", module)


def test_a_bf16_job_decodes_after_handing_the_cache_back_and_for_the_job_only(monkeypatch):
    fake_decoders(monkeypatch)
    stock = VideoDecodeStep.__call__
    order = []
    monkeypatch.setattr(child, "hand_back", lambda: order.append("hand back"))
    with pytest.raises(RuntimeError), child.remade(Pipe(), {"weights": "bf16"}):
        assert VideoDecodeStep.__call__ is not stock
        assert VideoDecodeStep()("components", "state") == ("components", "state")
        raise RuntimeError("out of memory")
    assert order == ["hand back"]
    assert VideoDecodeStep.__call__ is stock
    with child.remade(Pipe(), {"weights": "nvfp4"}):
        assert VideoDecodeStep.__call__ is stock
    with child.remade(Pipe(), {}):
        assert VideoDecodeStep.__call__ is stock


def test_handing_back_collects_then_empties_the_cache(monkeypatch):
    order = []
    monkeypatch.setattr("gc.collect", lambda: order.append("collect"))
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: order.append("empty"))
    child.hand_back()
    assert order == ["collect", "empty"]


def test_a_bf16_remake_releases_the_encoder_once_it_has_encoded(monkeypatch):
    fake_encoders(monkeypatch, TextEncoderStep)
    fake_decoders(monkeypatch)
    with child.remade(Pipe(), {"presentation": "text", "weights": "bf16"}):
        assert TextEncoderStep.__call__ is child.present_text_and_release
    with child.remade(Pipe(), {"presentation": "text"}):
        assert TextEncoderStep.__call__ is child.present_text

    order = []
    monkeypatch.setattr(
        child, "present_text", lambda step, components, state: order.append("encode") or (components, state)
    )
    monkeypatch.setattr(child, "free", lambda components, name: order.append(name))
    assert child.present_text_and_release(None, "components", "state") == ("components", "state")
    assert order == ["encode", "text_encoder"]
