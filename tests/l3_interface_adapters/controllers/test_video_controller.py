import base64
import io
import random
import threading
from dataclasses import replace

import pytest
from PIL import Image

from studio.l1_entities.errors import InvalidJob, UnreadableImage, UnsupportedMode
from studio.l1_entities.video_capabilities import VideoAdapter, VideoMode, VideoShape
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.plan_video_use_case import PlanVideoUseCase
from studio.l2_use_cases.run_video_use_case import RunVideoUseCase
from studio.l2_use_cases.switch_video_backend_use_case import SwitchVideoBackendUseCase
from studio.l3_interface_adapters.controllers import video_controller as video_controller_module
from studio.l3_interface_adapters.controllers.video_controller import VideoController, plan_request, video_job
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
    InMemoryModelResidencyGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
    InMemoryVideoBackendCatalogGateway,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES as H3_CAPABILITIES
from studio.l3_interface_adapters.presenters.json_presenter import plan_document
from tests.support.fakes import FakeVideoBackendGateway, fake_video_capabilities
from tests.support.refusals import unwritable


class UnusedVideoRun(RunVideoUseCase):
    def __init__(self):
        pass

    def execute(self, job: VideoJob, backend_id: str, request_id: str) -> VideoResult:
        pytest.fail("invalid request reached the use case")


def png_data():
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (20, 40, 60)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def transparent_png_data():
    buffer = io.BytesIO()
    Image.new("RGBA", (32, 24), (20, 40, 60, 100)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def payload(**overrides):
    values = {
        "prompt": "A kite rises above the beach",
        "width": 960,
        "height": 544,
        "num_frames": 145,
        "frame_rate": 24,
        "seed": 42,
        "request_id": "run-a",
        "references": [],
    }
    values.update(overrides)
    return values


def build_video_controller(run=None, capabilities=None):
    first = FakeVideoBackendGateway("video-fake", "Fake video", capabilities=capabilities)
    second = FakeVideoBackendGateway("video-other", "Other video")
    backends = {"video-fake": first, "video-other": second}
    catalog = InMemoryVideoBackendCatalogGateway(backends, "video-fake", tuple(backends))
    residency = InMemoryModelResidencyGateway(backends)
    lock = threading.Lock()
    selected_run = run or RunVideoUseCase(catalog, InMemoryProgressGateway(), lock, residency)
    switch = SwitchVideoBackendUseCase(catalog, lock, residency)
    return VideoController(selected_run, catalog, switch, PlanVideoUseCase(catalog)), catalog


def test_controller_cancel_refuses_a_render_that_is_no_longer_active():
    controller, _ = build_video_controller()
    assert controller.cancel({"request_id": "finished"}) is False


def test_video_batch_validates_every_item_before_any_engine_call():
    controller, _ = build_video_controller(run=UnusedVideoRun())
    with pytest.raises(InvalidJob, match="prompt"):
        controller.run_batch(
            [payload(), payload(prompt="")], lambda index, result: None, lambda index, total: None, lambda: False
        )


def test_video_batch_rejects_different_backends():
    controller, _ = build_video_controller(run=UnusedVideoRun())
    with pytest.raises(InvalidJob, match="same backend"):
        controller.run_batch(
            [payload(backend="video-fake"), payload(backend="video-other")],
            lambda index, result: None,
            lambda index, total: None,
            lambda: False,
        )


def test_video_batch_returns_each_result_with_one_request_identity():
    controller, _ = build_video_controller()
    completed = []
    started = []
    results = controller.run_batch(
        [payload(), payload(prompt="The dog runs", seed=7)],
        lambda index, result: completed.append((index, result.seed)),
        lambda index, total: started.append((index, total)),
        lambda: False,
    )
    assert [result.seed for result in results] == [42, 7]
    assert completed == [(1, 42), (2, 7)]
    assert started == [(1, 2), (2, 2)]


def test_video_batch_rejects_an_empty_list():
    controller, _ = build_video_controller()
    with pytest.raises(InvalidJob, match="empty"):
        controller.run_batch([], lambda index, result: None, lambda index, total: None, lambda: False)


def test_video_batch_rejects_a_backend_that_is_not_a_string():
    controller, _ = build_video_controller()
    with pytest.raises(InvalidJob, match="backend"):
        controller.run_batch([payload(backend=5)], lambda index, result: None, lambda index, total: None, lambda: False)


def test_controller_maps_shared_images_to_ltx_keyframes():
    class FakeRun(RunVideoUseCase):
        def __init__(self):
            pass

        def execute(self, job: VideoJob, backend_id: str, request_id: str) -> VideoResult:
            self.job = job
            self.backend_id = backend_id
            self.request_id = request_id
            return VideoResult(None, job.width, job.height, job.num_frames, job.frame_rate, job.seed, True)

    runner = FakeRun()
    video_controller, _ = build_video_controller(run=runner)

    response = video_controller.run(
        payload(
            backend="video-fake",
            references=[
                {
                    "name": "portrait.png",
                    "image": png_data(),
                    "frame_index": 24,
                    "strength": 0.75,
                }
            ],
        )
    )

    assert response.stub is True
    assert runner.backend_id == "video-fake"
    assert runner.request_id == "run-a"
    assert runner.job is not None
    submitted_job = runner.job
    assert submitted_job.prompt == "A kite rises above the beach"
    assert submitted_job.references[0].name == "portrait.png"
    assert (submitted_job.references[0].frame_index, submitted_job.references[0].strength) == (24, 0.75)
    assert submitted_job.references[0].png.startswith(b"\x89PNG")


@pytest.mark.parametrize(("settings", "enhance"), [({}, True), ({"enhance": True}, True), ({"enhance": False}, False)])
def test_generation_enhances_unless_the_request_says_false(settings, enhance):
    assert video_job(payload(**settings), fake_video_capabilities()).enhance is enhance


@pytest.mark.parametrize("value", ["false", 0, None, "true"])
def test_an_enhance_that_is_not_a_boolean_is_refused(value):
    with pytest.raises(InvalidJob, match="enhance must be a boolean"):
        video_job(payload(enhance=value), fake_video_capabilities())


@pytest.mark.parametrize("request_id", [None, "", 17, "x" * 129])
def test_controller_rejects_a_missing_or_invalid_request_id(request_id):
    video_controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(InvalidJob, match="request_id"):
        video_controller.run(payload(request_id=request_id))


def test_controller_normalizes_transparent_keyframes_and_assigns_a_random_seed(monkeypatch):
    monkeypatch.setattr(video_controller_module.secrets, "randbelow", lambda _limit: 42)
    submitted_job = video_job(
        payload(
            seed="",
            references=[
                {
                    "name": "transparent.png",
                    "image": transparent_png_data(),
                    "frame_index": 0,
                    "strength": 1,
                }
            ],
        ),
        fake_video_capabilities(),
    )

    with Image.open(io.BytesIO(submitted_job.references[0].png)) as image:
        assert image.mode == "RGBA" and image.size == (32, 24)
    assert submitted_job.seed == 42


@pytest.mark.parametrize(
    "values",
    [
        {"prompt": "  "},
        {"width": "960"},
        {"width": 961},
        {"height": 543},
        {"height": 1281},
        {"width": 1280, "height": 1280},
        {"num_frames": 8},
        {"num_frames": 145.0},
        {"num_frames": 146},
        {"num_frames": 362},
        {"frame_rate": 30},
        {"frame_rate": 24.0},
        {"seed": -1},
        {"seed": "42"},
        {"seed": 2**32},
        {"references": "not-a-list"},
        {"references": [None]},
        {"references": [{}]},
        {"references": [{"name": "frame", "image": png_data(), "frame_index": -1, "strength": 1}]},
        {"references": [{"name": "frame", "image": png_data(), "frame_index": 145, "strength": 1}]},
        {"references": [{"name": "frame", "image": png_data(), "frame_index": 0, "strength": 0}]},
        {"references": [{"name": "frame", "image": png_data(), "frame_index": 0, "strength": 1.1}]},
        {"references": [{"name": "frame", "image": png_data(), "frame_index": 0, "strength": True}]},
        {"references": [{"name": "", "image": png_data(), "frame_index": 0, "strength": 1}]},
        {
            "references": [
                {"name": str(index), "image": png_data(), "frame_index": 0, "strength": 1} for index in range(9)
            ]
        },
    ],
)
def test_controller_rejects_invalid_video_requests(values):
    video_controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(InvalidJob):
        video_controller.run(payload(**values))


def test_controller_uses_the_selected_models_frame_rate_and_reference_limit():
    capabilities = replace(fake_video_capabilities(), frame_rate=30, max_references=1)
    video_controller, _ = build_video_controller(run=UnusedVideoRun(), capabilities=capabilities)

    with pytest.raises(InvalidJob, match="frame_rate must be 30"):
        video_controller.run(payload(frame_rate=24))

    with pytest.raises(InvalidJob, match="at most 1 image references"):
        video_controller.run(payload(frame_rate=30, references=[{}, {}]))


def test_controller_uses_the_model_seed_and_reference_strength_limits():
    capabilities = replace(
        fake_video_capabilities(),
        min_seed=100,
        max_seed=200,
        min_reference_strength=0.25,
        max_reference_strength=0.75,
        reference_strength_step=0.1,
        default_reference_strength=0.5,
    )
    video_controller, _ = build_video_controller(run=UnusedVideoRun(), capabilities=capabilities)
    reference = {"name": "frame", "image": png_data(), "frame_index": 0, "strength": 0.2}
    valid_reference = {**reference, "strength": 0.5}

    with pytest.raises(InvalidJob, match="seed must be a whole number between 100 and 200"):
        video_controller.run(payload(seed=99))
    with pytest.raises(InvalidJob, match=r"strength must be between 0\.25 and 0\.75"):
        video_controller.run(payload(seed=150, references=[reference]))
    valid_job = video_job(payload(seed=150, references=[valid_reference]), capabilities)
    assert valid_job.seed == 150 and valid_job.references[0].strength == 0.5


def test_controller_rejects_a_seed_when_the_model_does_not_support_one():
    capabilities = replace(fake_video_capabilities(), min_seed=None, max_seed=None)

    with pytest.raises(InvalidJob, match="This video model does not support a seed"):
        video_job(payload(seed=42), capabilities)


def test_controller_keeps_a_blank_seed_unset_when_the_model_does_not_support_one():
    capabilities = replace(fake_video_capabilities(), min_seed=None, max_seed=None)

    submitted_job = video_job(payload(seed=""), capabilities)

    assert submitted_job.seed is None


def test_controller_rejects_unreadable_keyframe_data():
    invalid_reference = {"name": "broken", "image": "not-base64", "frame_index": 0, "strength": 1}
    video_controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(UnreadableImage):
        video_controller.run(payload(references=[invalid_reference]))


def test_controller_rejects_a_missing_keyframe_image():
    video_controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(UnreadableImage):
        video_controller.run(
            payload(
                references=[
                    {
                        "name": "missing.png",
                        "frame_index": 0,
                        "strength": 1,
                    }
                ]
            )
        )


def test_controller_switches_only_the_video_catalog():
    video_controller, catalog = build_video_controller()

    video_controller.switch({"backend": "video-other"})

    assert catalog.active_id() == "video-other"


def test_controller_rejects_a_non_text_video_backend_id():
    video_controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(InvalidJob, match="backend must be a video model id"):
        video_controller.run(payload(backend=17))


def editing_capabilities(adapter=None, **overrides):
    """The fake model with a mode switch and one adapter, which is what an edit needs."""
    declared = adapter or VideoAdapter(
        id="relight",
        label="Relight",
        hint="Change the light of a clip",
        mode="edit",
        file="relight.safetensors",
        prompt="A night version of the same place.",
        strength=1.0,
        stage_2_conditioning=True,
    )
    return replace(
        fake_video_capabilities(),
        modes=(
            VideoMode("generate", "Generate", accepts_audio=True),
            VideoMode("edit", "Edit", needs_clip=True),
        ),
        adapters=(declared,),
        **overrides,
    )


def clip_payload(**overrides):
    values = {"name": "input.mp4", "data": base64.b64encode(b"clip bytes").decode("ascii")}
    values.update(overrides)
    return values


def audio_payload(**overrides):
    values = {"name": "theme.wav", "data": base64.b64encode(b"RIFF\x24\x00\x00\x00WAVEfmt ").decode("ascii")}
    values.update(overrides)
    return values


def test_a_generate_job_carries_the_track_and_the_name_it_came_in_with():
    """The bytes travel as they arrived: the runner hands them to the engine's own
    environment, which decodes the container and writes the stereo PCM the model takes."""
    job = video_job(payload(audio=audio_payload()), editing_capabilities())

    assert job.audio is not None
    assert job.audio.name == "theme.wav"
    assert job.audio.data.startswith(b"RIFF")


@pytest.mark.parametrize(
    "data",
    [
        b"RIFF\x24\x00\x00\x00WAVEfmt ",
        b"fLaC\x00\x00\x00\x22",
        b"OggS\x00\x02",
        b"FORM\x00\x00\x00\x00AIFF",
        b"FORM\x00\x00\x00\x00AIFC",
        b"\x00\x00\x00\x20ftypM4A ",
        b"ID3\x04\x00\x00",
        b"\xff\xfb\x90\x00",
    ],
)
def test_every_audio_container_the_decoder_reads_is_accepted(data):
    job = video_job(
        payload(audio={"name": "track", "data": base64.b64encode(data).decode("ascii")}),
        editing_capabilities(),
    )

    assert job.audio is not None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"audio": {"name": "theme.wav", "data": ""}}, "Could not read that audio"),
        ({"audio": {"name": "theme.wav", "data": "not base64!"}}, "Could not read that audio"),
        ({"audio": {"data": base64.b64encode(b"RIFF\x00\x00\x00\x00WAVE").decode("ascii")}}, "needs a name"),
        ({"audio": "theme.wav"}, "audio must be an object"),
        (
            {"audio": {"name": "notes.txt", "data": base64.b64encode(b"hello, not audio").decode("ascii")}},
            "not audio this model reads",
        ),
    ],
)
def test_a_track_the_form_could_not_have_sent_is_refused(overrides, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(payload(**overrides), editing_capabilities())


def test_a_track_past_the_model_s_limit_is_refused_before_the_run():
    capabilities = replace(editing_capabilities(), max_audio_megabytes=0.000001)

    with pytest.raises(InvalidJob, match="larger than"):
        video_job(payload(audio=audio_payload()), capabilities)


def test_an_edit_refuses_a_track_because_the_clip_is_its_whole_input():
    with pytest.raises(InvalidJob, match="Audio is a Generate input"):
        video_job(
            payload(mode="edit", adapter="relight", clip=clip_payload(), audio=audio_payload()),
            editing_capabilities(),
        )


def test_an_edit_job_carries_the_clip_and_the_adapter_it_was_measured_with():
    """The controller resolves the adapter's own facts and hands them to the job, so the
    runner builds a command from the job alone: the file's name, the strength, and the flag
    that keeps stage 2 conditioned, which is what stopped a stall turning into a car."""
    capabilities = editing_capabilities()

    job = video_job(
        payload(mode="edit", adapter="relight", adapter_strength=0.8, clip=clip_payload()),
        capabilities,
    )

    assert job.edit is not None
    assert job.edit.adapter == "relight"
    assert job.edit.strength == 0.8
    assert job.edit.lora_file == "relight.safetensors"
    assert job.edit.clip == b"clip bytes"
    assert job.edit.clip_name == "input.mp4"
    assert job.edit.stage_2_conditioning is True


def test_custom_edit_is_validated_like_an_edit_but_carries_no_lora():
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities

    job = video_job(
        payload(mode="edit", adapter="custom", clip=clip_payload(), width=384, height=384, num_frames=49),
        ltx25_mlx_capabilities(),
    )

    assert job.edit is not None
    assert job.edit.adapter == "custom"
    assert job.edit.lora_file == ""
    assert job.edit.clip == b"clip bytes"
    assert job.prompt == "A kite rises above the beach"
    assert job.enhance is False


def test_an_edit_is_never_enhanced_even_when_the_page_sends_true():
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities

    edit = payload(mode="edit", adapter="custom", clip=clip_payload(), width=384, height=384, num_frames=49)

    # The page sends true for every mode, and an effect's prompt is part of its recipe.
    assert video_job({**edit, "enhance": True}, ltx25_mlx_capabilities()).enhance is False


@pytest.mark.parametrize("size", [(640, 480), (480, 640), (640, 640), (1280, 288)])
def test_a_clip_may_keep_any_ratio_on_the_grid(size):
    """The declared shapes are the page's menu. A picture's own ratio is a valid size."""
    width, height = size

    job = video_job(payload(width=width, height=height), fake_video_capabilities())

    assert (job.width, job.height) == size


def test_a_clip_may_hold_the_pixels_of_the_largest_shape_and_no_more():
    # The largest declared shape is 768 x 768, which is 589,824 pixels.
    job = video_job(payload(width=1024, height=576), fake_video_capabilities())

    assert (job.width, job.height) == (1024, 576)
    with pytest.raises(InvalidJob, match="at most 589824 pixels"):
        video_job(payload(width=1024, height=608), fake_video_capabilities())


def upscale_capabilities():
    return editing_capabilities(
        VideoAdapter(
            id="upscale",
            label="Upscale",
            hint="Twice the size",
            mode="edit",
            file="upscale.safetensors",
            prompt="The same shot.",
            doubles_output=True,
        ),
        shapes=(VideoShape("1:1", 512, 512),),
    )


@pytest.mark.parametrize("size", [(1024, 1024), (896, 896), (768, 576)])
def test_a_doubling_edit_may_ask_for_twice_a_size_that_fits(size):
    """The upscaler's card wants a reference at half the target's linear resolution, so the
    one adapter that declares it may ask for more pixels than the largest shape: twice a size
    that fits, in any ratio."""
    width, height = size

    job = video_job(
        payload(mode="edit", adapter="upscale", clip=clip_payload(), width=width, height=height), upscale_capabilities()
    )

    assert (job.width, job.height) == size


@pytest.mark.parametrize(
    "size",
    [
        (1088, 1088),  # half is 544 x 544, more pixels than 512 x 512
        (1056, 512),  # half is 528 wide, off the 32 pixel grid
        (448, 1024),  # half is 224 wide, under the 256 pixel minimum
    ],
)
def test_a_doubling_edit_refuses_a_size_whose_half_does_not_fit(size):
    width, height = size

    with pytest.raises(InvalidJob, match="supported video shape"):
        video_job(
            payload(mode="edit", adapter="upscale", clip=clip_payload(), width=width, height=height),
            upscale_capabilities(),
        )


def test_a_doubling_edit_holds_no_more_pixels_than_the_largest_doubled_shape():
    """Half of 1280 x 1024 fits under 1024 x 576, but the result would hold more pixels than
    twice 512 x 512, the largest shape that stays in range when it doubles."""
    capabilities = replace(upscale_capabilities(), shapes=(VideoShape("16:9", 1024, 576), VideoShape("1:1", 512, 512)))

    job = video_job(payload(mode="edit", adapter="upscale", clip=clip_payload(), width=1024, height=1024), capabilities)

    assert (job.width, job.height) == (1024, 1024)
    with pytest.raises(InvalidJob, match="supported video shape"):
        video_job(payload(mode="edit", adapter="upscale", clip=clip_payload(), width=1280, height=1024), capabilities)


def test_a_doubling_edit_refuses_every_doubled_size_when_no_shape_doubles_in_range():
    capabilities = replace(upscale_capabilities(), shapes=(VideoShape("16:9", 1024, 576),))

    with pytest.raises(InvalidJob, match="supported video shape"):
        video_job(payload(mode="edit", adapter="upscale", clip=clip_payload(), width=1280, height=1024), capabilities)


def test_an_edit_that_does_not_double_refuses_the_doubled_shape():
    capabilities = editing_capabilities(shapes=(VideoShape("1:1", 512, 512),))

    with pytest.raises(InvalidJob, match="supported video shape"):
        video_job(
            payload(mode="edit", adapter="relight", clip=clip_payload(), width=1024, height=1024),
            capabilities,
        )


def test_an_edit_strength_left_blank_takes_the_adapter_itself():
    capabilities = editing_capabilities()

    job = video_job(payload(mode="edit", adapter="relight", clip=clip_payload()), capabilities)

    assert job.edit is not None
    assert job.edit.strength == 1.0


def test_a_run_that_names_no_mode_draws_a_clip():
    """A page from before the mode switch sends no mode, and gets the run it always got."""
    job = video_job(payload(), editing_capabilities())

    assert job.edit is None
    assert video_job(payload(mode=""), editing_capabilities()).edit is None
    assert video_job(payload(mode="generate"), editing_capabilities()).edit is None


@pytest.mark.parametrize("mode", [None, ""])
@pytest.mark.parametrize(
    "edit_fields",
    [
        {"adapter": "relight", "clip": clip_payload()},
        {"adapter": "relight"},
        {"clip": clip_payload()},
    ],
)
def test_an_edit_field_with_no_mode_is_refused_rather_than_dropped(mode, edit_fields):
    """A Generate would drop the adapter and the clip, so the request names its mode."""
    fields = {**edit_fields, **({} if mode is None else {"mode": mode})}

    with pytest.raises(InvalidJob, match='"mode": "edit"'):
        video_job(payload(**fields), editing_capabilities())
    with pytest.raises(InvalidJob, match='"mode": "edit"'):
        plan_request(plan_payload(**fields), "video-fake", editing_capabilities())


def test_an_empty_adapter_or_clip_with_no_mode_still_draws_a_clip():
    for blank in ({"adapter": ""}, {"adapter": None}, {"clip": None}):
        assert video_job(payload(**blank), editing_capabilities()).edit is None
        assert plan_request(plan_payload(**blank), "video-fake", editing_capabilities()).adapter == ""


def test_keyframes_with_no_mode_stay_a_generate():
    job = video_job(
        payload(references=[{"name": "a.png", "image": png_data(), "frame_index": 0, "strength": 0.75}]),
        editing_capabilities(),
    )

    assert job.edit is None
    assert len(job.references) == 1


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"adapter": "relight"}, "needs a clip"),
        ({"clip": clip_payload(), "adapter": "other"}, "adapter must be one of relight"),
        ({"clip": clip_payload()}, "adapter must be one of relight"),
        ({"clip": clip_payload(), "adapter": "relight", "adapter_strength": 9.0}, "adapter_strength"),
        ({"clip": clip_payload(), "adapter": "relight", "adapter_strength": True}, "adapter_strength"),
        ({"clip": clip_payload(), "adapter": "relight", "adapter_strength": "strong"}, "adapter_strength"),
        ({"clip": {"data": "AAAA"}, "adapter": "relight"}, "needs a name"),
        ({"clip": {"name": "in.mp4", "data": ""}, "adapter": "relight"}, "Could not read that clip"),
        ({"clip": {"name": "in.mp4", "data": "not base64!"}, "adapter": "relight"}, "Could not read that clip"),
        ({"clip": "a-path.mp4", "adapter": "relight"}, "needs a clip"),
    ],
)
def test_an_edit_that_the_form_could_not_have_made_is_refused(overrides, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(payload(mode="edit", **overrides), editing_capabilities())


def test_a_clip_past_the_model_s_limit_is_refused_before_the_run():
    capabilities = editing_capabilities(max_clip_megabytes=0.000001)

    with pytest.raises(InvalidJob, match="larger than"):
        video_job(payload(mode="edit", adapter="relight", clip=clip_payload()), capabilities)


def test_an_edit_mode_with_no_adapter_declared_is_refused():
    capabilities = replace(editing_capabilities(), adapters=())

    with pytest.raises(InvalidJob, match="no edit adapter"):
        video_job(payload(mode="edit", adapter="relight", clip=clip_payload()), capabilities)


def test_a_mode_the_model_does_not_have_is_refused():
    with pytest.raises(UnsupportedMode, match="no restore mode"):
        video_job(payload(mode="restore"), editing_capabilities())


def test_a_mode_that_is_not_a_string_is_refused():
    with pytest.raises(InvalidJob, match="mode must be a string"):
        video_job(payload(mode=17), editing_capabilities())


def test_an_effect_runs_at_the_geometry_its_card_trained_at():
    """960 x 544 does not sit on the 64 pixel grid, so the adapter's own pair decides the
    size instead of the ladder, and the card's frame count is the only one accepted."""
    adapter = VideoAdapter(
        id="relight",
        label="Relight",
        hint="Change the light of a clip",
        mode="edit",
        file="relight.safetensors",
        prompt="A night version of the same place.",
        width=960,
        height=544,
        num_frames=97,
    )
    capabilities = editing_capabilities(adapter)

    job = video_job(
        payload(mode="edit", adapter="relight", clip=clip_payload(), width=544, height=960, num_frames=97),
        capabilities,
    )
    assert (job.width, job.height, job.num_frames) == (544, 960, 97)

    with pytest.raises(InvalidJob, match="960 by 544"):
        video_job(
            payload(mode="edit", adapter="relight", clip=clip_payload(), width=384, height=384, num_frames=97),
            capabilities,
        )
    with pytest.raises(InvalidJob, match="97 frames"):
        video_job(
            payload(mode="edit", adapter="relight", clip=clip_payload(), width=960, height=544, num_frames=121),
            capabilities,
        )


def test_controller_reads_capabilities_without_switching():
    selected, catalog = build_video_controller()
    assert selected.capabilities().backend_id == catalog.active_id()
    assert selected.capabilities(catalog.active_id()) == catalog.get(catalog.active_id()).capabilities()


@pytest.mark.parametrize("value", [True, False])
def test_fast_mode_is_validated_and_carried_by_the_video_job(value):
    from dataclasses import replace

    capabilities = replace(fake_video_capabilities(), fast_mode=True)
    assert video_job(payload(fast_mode=value), capabilities).fast_mode is value


@pytest.mark.parametrize("value", [None, "true", 0, 1, [], {}])
def test_fast_mode_rejects_non_boolean_values(value):
    with pytest.raises(InvalidJob, match="boolean"):
        video_job(payload(fast_mode=value), fake_video_capabilities())


def test_fast_mode_rejects_an_unsupported_model_and_defaults_to_off():
    assert video_job(payload(), fake_video_capabilities()).fast_mode is False
    with pytest.raises(InvalidJob, match="does not support Fast mode"):
        video_job(payload(fast_mode=True), fake_video_capabilities())


@pytest.mark.parametrize("value", [True, False])
def test_include_audio_is_validated_and_carried_by_the_video_job(value):
    capabilities = editing_capabilities(can_skip_audio=True)
    assert video_job(payload(include_audio=value), capabilities).include_audio is value


@pytest.mark.parametrize("value", [None, "false", 0, 1, [], {}])
def test_include_audio_rejects_non_boolean_values(value):
    with pytest.raises(InvalidJob, match="boolean"):
        video_job(payload(include_audio=value), editing_capabilities(can_skip_audio=True))


def test_include_audio_defaults_to_on_and_needs_a_model_that_can_skip_it():
    assert video_job(payload(), editing_capabilities()).include_audio is True
    with pytest.raises(InvalidJob, match=r"^This video model always makes its sound\. Send include_audio true"):
        video_job(payload(include_audio=False), editing_capabilities())


def test_include_audio_is_refused_for_an_edit_and_for_a_track_driven_run():
    capabilities = editing_capabilities(can_skip_audio=True)
    with pytest.raises(InvalidJob, match="This mode keeps its sound"):
        video_job(
            payload(
                mode="edit",
                adapter="relight",
                clip=clip_payload(),
                width=768,
                height=768,
                num_frames=97,
                include_audio=False,
            ),
            capabilities,
        )
    with pytest.raises(InvalidJob, match="A clip that takes audio keeps its sound"):
        video_job(payload(audio=audio_payload(), include_audio=False), capabilities)


@pytest.mark.parametrize("track", [{}, {"has_audio": False}])
def test_a_plan_with_no_track_may_leave_out_the_audio(track):
    capabilities = editing_capabilities(can_skip_audio=True)

    assert plan_request(plan_payload(include_audio=False, **track), "video-fake", capabilities).include_audio is False
    with pytest.raises(InvalidJob, match="A clip that takes audio keeps its sound"):
        plan_request(plan_payload(include_audio=False, has_audio=True), "video-fake", capabilities)


def test_video_batch_rejects_mixed_fast_mode_before_running():
    from dataclasses import replace

    controller, _ = build_video_controller(
        run=UnusedVideoRun(), capabilities=replace(fake_video_capabilities(), fast_mode=True)
    )
    with pytest.raises(InvalidJob, match="same fast_mode"):
        controller.run_batch(
            [payload(fast_mode=True), payload(fast_mode=False)],
            lambda *_: None,
            lambda *_: None,
            lambda: False,
        )


def test_layout_edit_requires_exactly_one_first_frame_look_image():
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities

    caps = ltx25_mlx_capabilities()
    value = payload(mode="edit", adapter="layout-to-render", clip=clip_payload(), width=768, height=448, num_frames=49)
    look = {"name": "look.png", "image": png_data(), "frame_index": 0, "strength": 1.0}
    for refs in ([], [look, look]):
        with pytest.raises(InvalidJob, match="needs between 1 and 1"):
            video_job({**value, "references": refs}, caps)
    with pytest.raises(InvalidJob, match="look image must use frame_index 0"):
        video_job({**value, "references": [{**look, "frame_index": 8}]}, caps)
    job = video_job({**value, "references": [look]}, caps)
    assert job.edit is not None and job.edit.stage_2_conditioning
    assert len(job.references) == 1 and not job.enhance


def lora_capabilities(**overrides):
    from studio.l1_entities.lora import Lora

    offer = (Lora("example_warm", "Warm", strength=0.7), Lora("example_grain", "Grain", trigger="film grain"))
    return replace(editing_capabilities(), loras=offer, max_loras=2, **overrides)


def test_a_video_job_carries_its_lora_picks_and_leaves_the_triggers_to_the_gateway():
    from studio.l1_entities.lora import LoraUse

    job = video_job(
        payload(loras=[{"id": "example_grain", "strength": 0.5}, {"id": "example_warm"}]), lora_capabilities()
    )

    assert job.loras == (LoraUse("example_grain", 0.5), LoraUse("example_warm", 0.7))
    # The gateway enhances the prompt first, so it adds the trigger words itself, after.
    assert job.prompt == "A kite rises above the beach"
    assert video_job(payload(), lora_capabilities()).loras == ()


def test_a_video_model_with_no_loras_refuses_a_pick():
    with pytest.raises(InvalidJob, match="offers no LoRAs"):
        video_job(payload(loras=[{"id": "example_warm"}]), fake_video_capabilities())


def test_a_lora_and_an_audio_track_meet_only_where_the_model_says_so():
    value = payload(loras=[{"id": "example_warm"}], audio=audio_payload())

    with pytest.raises(InvalidJob, match="cannot apply LoRAs to a clip that follows an audio track"):
        video_job(value, lora_capabilities())
    job = video_job(value, lora_capabilities(loras_with_audio=True))
    assert job.audio is not None and job.loras


def test_video_batch_rejects_mixed_loras_before_running():
    controller, _ = build_video_controller(run=UnusedVideoRun(), capabilities=lora_capabilities())
    with pytest.raises(InvalidJob, match="same LoRAs"):
        controller.run_batch(
            [payload(loras=[{"id": "example_warm"}]), payload()],
            lambda *_: None,
            lambda *_: None,
            lambda: False,
        )


def plan_payload(**overrides):
    """A plan body: the shape of the clip and no media, prompt or request id."""
    values = {"width": 960, "height": 544, "num_frames": 121, "frame_rate": 24}
    values.update(overrides)
    return values


def test_a_plan_reads_a_run_body_without_its_media_and_switches_nothing():
    controller, catalog = build_video_controller(capabilities=lora_capabilities())

    response = controller.plan(plan_payload(seed=7, reference_count=2, enhance=False, loras=[{"id": "example_warm"}]))

    assert response.backend == "video-fake"
    assert response.effective_options == {
        "width": 960,
        "height": 544,
        "num_frames": 121,
        "frame_rate": 24,
        "enhance": False,
        "fast_mode": False,
        "include_audio": True,
    }
    assert response.estimate.reference_count == 2
    assert [pick.id for pick in response.loras] == ["example_warm"]
    assert controller.plan(plan_payload(backend="video-other")).backend == "video-other"
    assert catalog.active_id() == "video-fake"


def test_a_plan_counts_the_images_and_the_track_it_is_sent():
    capabilities = editing_capabilities()
    look = {"name": "look.png", "image": png_data(), "frame_index": 0, "strength": 1.0}

    request = plan_request(plan_payload(references=[look], audio=audio_payload()), "video-fake", capabilities)
    stand_in = plan_request(plan_payload(reference_count=1, has_audio=True), "video-fake", capabilities)
    bare = plan_request(plan_payload(), "video-fake", capabilities)

    assert (request.references, request.audio) == (1, True)
    assert (stand_in.references, stand_in.audio) == (1, True)
    assert (bare.references, bare.audio, bare.adapter, bare.adapter_strength) == (0, False, "", None)


def test_an_extend_plan_accepts_a_described_source():
    controller, _ = build_video_controller(capabilities=H3_CAPABILITIES)

    response = controller.plan(
        {
            "mode": "extend",
            "num_frames": 73,
            "source": {"result_id": "op-1"},
            "source_width": 512,
            "source_height": 288,
            "source_frames": 73,
        }
    )

    assert response.mode == "extend"
    assert (response.effective_options["width"], response.effective_options["height"]) == (512, 288)
    assert response.effective_options["num_frames"] == 73
    assert response.reference_rows is None  # Extend sets no reference-row cap.
    with pytest.raises(InvalidJob, match="source clip belongs"):
        controller.plan(
            {
                "mode": "generate",
                "width": 960,
                "height": 544,
                "num_frames": 124,
                "frame_rate": 24,
                "source": {"result_id": "op-1"},
            }
        )


def test_a_video_to_audio_plan_accepts_a_described_source():
    controller, _ = build_video_controller(capabilities=H3_CAPABILITIES)

    response = controller.plan(
        {
            "mode": "video_to_audio",
            "source": {"name": "take.mp4"},
            "source_width": 512,
            "source_height": 288,
            "source_frames": 73,
        }
    )

    assert response.mode == "video_to_audio"
    assert (response.effective_options["width"], response.effective_options["height"]) == (512, 288)
    assert response.effective_options["num_frames"] == 73


def test_a_plan_reports_the_rows_declared_media_take():
    controller, _ = build_video_controller(capabilities=H3_CAPABILITIES)

    document = plan_document(
        controller.plan(
            {
                "mode": "generate",
                "width": 960,
                "height": 544,
                "num_frames": 124,
                "frame_rate": 24,
                "references": [
                    {"kind": "picture", "width": 512, "height": 288},
                    {"kind": "video", "seconds": 1.0, "with_sound": False},
                    {"kind": "audio", "seconds": 1.0},
                ],
            }
        )
    )

    # 448 rows for the picture, 5,698 for the clip and 414 for the sound.
    assert document["reference_rows"] == {"basis": "computed", "used": 6560, "limit": 21438}


def test_a_plan_reports_the_rows_result_id_media_take():
    controller, _ = build_video_controller(capabilities=H3_CAPABILITIES)

    document = plan_document(
        controller.plan(
            {
                "mode": "generate",
                "width": 960,
                "height": 544,
                "num_frames": 124,
                "frame_rate": 24,
                "references": [
                    {"kind": "picture", "result_id": "op-1"},
                    {"kind": "video", "result_id": "op-2"},
                    {"kind": "audio", "result_id": "op-3"},
                ],
            }
        )
    )

    # A picture the plan cannot read counts at 4:1, 1,024 rows, beside the clip and the sound.
    assert document["reference_rows"] == {"basis": "computed", "used": 7136, "limit": 21438}


def test_a_plan_reports_no_rows_on_a_mode_without_a_cap():
    controller, _ = build_video_controller()

    document = plan_document(controller.plan(plan_payload()))

    assert document["reference_rows"] == {"basis": "unavailable", "used": None, "limit": None}


def test_an_edit_plan_needs_no_clip_and_names_its_effect():
    request = plan_request(
        plan_payload(mode="edit", adapter="relight", adapter_strength=0.6, enhance=True),
        "video-fake",
        editing_capabilities(),
    )

    assert (request.mode, request.adapter, request.adapter_strength) == ("edit", "relight", 0.6)
    assert request.enhance is False


def test_an_effect_plan_runs_at_the_geometry_its_card_trained_at():
    adapter = VideoAdapter(
        id="relight",
        label="Relight",
        hint="",
        mode="edit",
        file="relight.safetensors",
        width=960,
        height=544,
        num_frames=97,
    )
    capabilities = editing_capabilities(adapter)

    request = plan_request(plan_payload(mode="edit", adapter="relight", num_frames=97), "video-fake", capabilities)

    assert (request.width, request.height, request.num_frames) == (960, 544, 97)
    with pytest.raises(InvalidJob, match="97 frames"):
        plan_request(plan_payload(mode="edit", adapter="relight"), "video-fake", capabilities)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"seed": "abc"}, "seed"),
        ({"width": 961}, "width"),
        ({"reference_count": 9}, "reference_count must be between 0 and 8"),
        ({"reference_count": -1}, "reference_count must be between 0 and 8"),
        ({"reference_count": True}, "reference_count must be between 0 and 8"),
        ({"reference_count": 1, "references": [{"image": "x"}]}, "references or reference_count, not both"),
        ({"has_audio": "yes"}, "has_audio must be a boolean"),
        ({"has_audio": True, "audio": {"data": "x"}}, "audio or has_audio, not both"),
        ({"mode": "edit", "adapter": "relight", "has_audio": True}, "Audio is a Generate input"),
        ({"mode": "edit", "adapter": "relight", "reference_count": 1}, "Relight needs between 0 and 0"),
        ({"loras": [{"id": "example_warm"}], "has_audio": True}, "cannot apply LoRAs"),
        ({"backend": 3}, "backend must be a video model id"),
        ({"backend": "video-missing"}, "No video model is offered as video-missing"),
    ],
)
def test_a_plan_refuses_what_a_run_refuses(overrides, message):
    controller, _ = build_video_controller(capabilities=lora_capabilities())

    with pytest.raises(InvalidJob, match=message):
        controller.plan(plan_payload(**overrides))


def test_a_plan_refuses_a_track_on_a_model_that_takes_none():
    controller, _ = build_video_controller()

    with pytest.raises(InvalidJob, match="takes no audio track"):
        controller.plan(plan_payload(has_audio=True))


def test_a_plan_checks_the_frame_of_a_look_image_as_a_run_does():
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities

    capabilities = ltx25_mlx_capabilities()
    value = plan_payload(mode="edit", adapter="layout-to-render", width=768, height=448, num_frames=49)
    look = {"name": "look.png", "image": png_data(), "frame_index": 0, "strength": 1.0}

    assert plan_request({**value, "references": [look]}, "ltx_2_5", capabilities).references == 1
    with pytest.raises(InvalidJob, match="look image must use frame_index 0"):
        plan_request({**value, "references": [{**look, "frame_index": 5}]}, "ltx_2_5", capabilities)


def test_video_reference_pixel_limit_precedes_conversion(monkeypatch):
    from studio.l3_interface_adapters.controllers import image_import_controller

    monkeypatch.setattr(image_import_controller, "MAX_IMAGE_IMPORT_PIXELS", 100)
    monkeypatch.setattr(
        image_import_controller.ImageOps,
        "exif_transpose",
        lambda image: pytest.fail("Oversized image reached conversion"),
    )
    reference = {"name": "synthetic.png", "image": png_data(), "frame_index": 0, "strength": 1}
    with pytest.raises(InvalidJob, match="64 megapixels"):
        video_job(payload(references=[reference]), fake_video_capabilities())


def test_video_reference_byte_limit_precedes_base64_decode(monkeypatch):
    from studio.l3_interface_adapters.controllers import image_import_controller

    monkeypatch.setattr(image_import_controller, "MAX_IMAGE_IMPORT_BYTES", 3)
    reference = {"name": "synthetic.png", "image": "Zm91cg==", "frame_index": 0, "strength": 1}
    with pytest.raises(InvalidJob, match="64 MB"):
        video_job(payload(references=[reference]), fake_video_capabilities())


def picture_capabilities(**mode_overrides):
    """The fake model with a mode that takes pictures and a reference track, the way H3 on CUDA does."""
    mode = VideoMode("generate", "Generate", accepts_audio=True, max_pictures=2, reference_audio=True)
    return replace(fake_video_capabilities(), modes=(replace(mode, **mode_overrides),))


def picture_payload(name="cast.png"):
    return {"name": name, "image": png_data()}


def keyframe_payload():
    return {"name": "first.png", "image": png_data(), "frame_index": 0, "strength": 1.0}


def test_a_job_carries_its_pictures_in_the_order_sent():
    job = video_job(payload(pictures=[picture_payload("a.png"), picture_payload("b.png")]), picture_capabilities())

    assert [picture.name for picture in job.pictures] == ["a.png", "b.png"]
    assert all(picture.png.startswith(b"\x89PNG") for picture in job.pictures)


@pytest.mark.parametrize(
    ("pictures", "message"),
    [
        ("cast.png", "pictures must be a list"),
        (["cast.png"], "Each picture must be an object"),
        ([{"image": "x"}], "Each picture needs a name"),
        ([picture_payload()] * 3, "at most 2 pictures"),
    ],
)
def test_a_malformed_picture_list_is_refused(pictures, message):
    with pytest.raises(InvalidJob, match=message):
        video_job(payload(pictures=pictures), picture_capabilities())


def test_a_model_without_pictures_points_to_keyframes():
    with pytest.raises(InvalidJob, match="takes no pictures"):
        video_job(payload(pictures=[picture_payload()]), fake_video_capabilities())


def test_pictures_and_keyframes_together_are_refused_where_they_are_two_workflows():
    body = payload(pictures=[picture_payload()], references=[keyframe_payload()])
    with pytest.raises(InvalidJob, match="pictures or keyframes, not both"):
        video_job(body, picture_capabilities())
    assert len(video_job(body, picture_capabilities(pictures_with_keyframes=True)).pictures) == 1


def test_a_reference_track_needs_a_picture_and_keeps_its_older_keyframe_form():
    with pytest.raises(InvalidJob, match="needs a picture with an audio track"):
        video_job(payload(audio=audio_payload()), picture_capabilities())
    assert video_job(payload(audio=audio_payload(), pictures=[picture_payload()]), picture_capabilities()).audio
    assert video_job(payload(audio=audio_payload(), references=[keyframe_payload()]), picture_capabilities()).audio
    assert video_job(payload(audio=audio_payload()), picture_capabilities(reference_audio=False)).audio


def keyframe_capabilities(**overrides):
    """The fake model with a mode that takes keyframes, the way LTX or H3 does."""
    mode = VideoMode("generate", "Generate", max_references=2, **overrides)
    return replace(fake_video_capabilities(), modes=(mode,))


def test_a_unified_reference_array_splits_pictures_from_keyframes():
    body = payload(references=[keyframe_payload(), {**picture_payload(), "kind": "picture"}])

    job = video_job(body, picture_capabilities(pictures_with_keyframes=True))

    assert len(job.references) == 1 and len(job.pictures) == 1


@pytest.mark.parametrize(
    ("kind", "answer"),
    [
        ("audio", "Send it in audio, not in references"),
        ("clip", "This mode takes no clip to edit"),
        ("image", 'kind "picture"'),
    ],
)
def test_a_unified_array_names_the_field_for_a_reference_that_has_its_own(kind, answer):
    with pytest.raises(InvalidJob, match=answer):
        video_job(payload(references=[{"kind": kind, "name": "x", "image": png_data()}]), picture_capabilities())


def test_a_unified_array_refuses_an_unknown_kind():
    with pytest.raises(InvalidJob, match="kind must be keyframe or picture"):
        video_job(payload(references=[{"kind": "mystery"}]), picture_capabilities())


def test_a_still_at_ends_is_refused_on_a_middle_frame():
    with pytest.raises(InvalidJob, match="only on the first or the last frame"):
        video_job(
            payload(references=[{**keyframe_payload(), "frame_index": 5}], num_frames=9),
            keyframe_capabilities(keyframes_at_ends=True),
        )


def test_a_still_at_an_end_is_accepted_on_an_ends_model():
    job = video_job(
        payload(references=[keyframe_payload()], num_frames=9), keyframe_capabilities(keyframes_at_ends=True)
    )

    assert job.references[0].frame_index == 0


def test_a_plan_counts_the_pictures_or_takes_a_count_in_their_place():
    capabilities = picture_capabilities()

    sent = plan_request(plan_payload(pictures=[picture_payload()]), "video-fake", capabilities)
    stand_in = plan_request(plan_payload(picture_count=2, has_audio=True), "video-fake", capabilities)

    assert (sent.pictures, stand_in.pictures, stand_in.audio) == (1, 2, True)
    with pytest.raises(InvalidJob, match="pictures or picture_count, not both"):
        plan_request(plan_payload(pictures=[picture_payload()], picture_count=1), "video-fake", capabilities)
    for count in (3, True, -1):
        with pytest.raises(InvalidJob, match="picture_count must be between 0 and 2"):
            plan_request(plan_payload(picture_count=count), "video-fake", capabilities)
    with pytest.raises(InvalidJob, match="needs a picture with an audio track"):
        plan_request(plan_payload(has_audio=True), "video-fake", capabilities)


@pytest.mark.parametrize("has_audio", (True, False))
def test_a_run_refuses_has_audio_because_it_only_plans_one(has_audio):
    controller, _ = build_video_controller(run=UnusedVideoRun())

    with pytest.raises(InvalidJob, match="has_audio only plans a run; send audio"):
        controller.run(payload(has_audio=has_audio))
    with pytest.raises(InvalidJob, match="has_audio only plans a run; send audio"):
        controller.run_batch(
            [payload(), payload(has_audio=has_audio)],
            lambda index, result: None,
            lambda index, total: None,
            lambda: False,
        )


def test_media_facts_ask_the_named_model_or_the_active_one_and_a_model_that_reads_none_adds_none(monkeypatch):
    controller, catalog = build_video_controller()
    asked = []
    monkeypatch.setattr(catalog.get("video-other"), "media_facts", lambda body: asked.append(body) or {"seen": True})
    body = {"references": [{"kind": "video", "data": "AAAA"}]}

    assert controller.media_facts(body) is body
    assert controller.media_facts({**body, "backend": "video-other"}) == {"seen": True}
    assert controller.media_facts({**body, "backend": 7}) == {**body, "backend": 7}
    assert asked == [{**body, "backend": "video-other"}]


def test_forgetting_media_facts_reaches_the_named_model_or_the_active_one(monkeypatch):
    controller, catalog = build_video_controller()
    forgotten = []
    monkeypatch.setattr(catalog.get("video-other"), "forget_media_facts", lambda: forgotten.append("other"))
    monkeypatch.setattr(catalog.get(catalog.active_id()), "forget_media_facts", lambda: forgotten.append("active"))

    controller.forget_media_facts({"backend": "video-other"})
    controller.forget_media_facts({})
    controller.forget_media_facts({"backend": 7})

    assert forgotten == ["other", "active"]


def test_an_effect_edit_keeps_the_body_cap_as_its_only_media_bound():
    """A layout-to-render edit with a 63.9 MB clip and its look image ran before the one media
    budget, and still runs: that budget covers modes that list media or take a source only."""
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities

    caps = ltx25_mlx_capabilities()
    clip = clip_payload(data=base64.b64encode(bytes(int(63.9 * 1024 * 1024))).decode("ascii"))
    buffer = io.BytesIO()
    Image.frombytes("RGB", (256, 256), random.Random(7).randbytes(256 * 256 * 3)).save(buffer, format="PNG")
    look = {"name": "look.png", "image": base64.b64encode(buffer.getvalue()).decode("ascii")}
    look.update(frame_index=0, strength=1.0)
    value = payload(
        mode="edit", adapter="layout-to-render", clip=clip, width=768, height=448, num_frames=49, references=[look]
    )

    job = video_job(value, caps)

    # Together they pass the 64 MB a media budget would hold.
    assert job.edit is not None and len(job.edit.clip) == int(63.9 * 1024 * 1024)
    assert len(job.edit.clip) + len(buffer.getvalue()) > caps.max_media_megabytes * 1024 * 1024


def _keyframe(**overrides):
    return {"name": "frame", "image": png_data(), "frame_index": 0, "strength": 1, **overrides}


EDIT = {"mode": "edit", "adapter": "relight", "clip": clip_payload()}


# Each refusal keeps its English for an API client and carries a code with its values, so a
# page writes the same rule in its own language. tests/test_refusal_codes.py checks every
# refusal in the module statically; these cases run the refusals that build their code or
# their raise at run time, and one of each shared setting code.
@pytest.mark.parametrize(
    ("overrides", "english", "code", "values"),
    [
        ({"prompt": " "}, "A video prompt is required.", "video.prompt_missing", {}),
        ({"width": "960"}, "width must be a whole number", "setting.whole", {"setting": "width"}),
        (
            {"width": 970},
            "width must be between 256 and 1280, on a 32-pixel grid",
            "video.dimension",
            {"setting": "width", "low": "256", "high": "1280", "step": "32"},
        ),
        (
            {"num_frames": 146},
            "num_frames must be 8k + 1, between 9 and 361",
            "video.frames",
            {"step": "8", "offset": "1", "low": "9", "high": "361"},
        ),
        ({"frame_rate": 25}, "frame_rate must be 24", "video.frame_rate", {"rate": "24"}),
        (
            {"seed": -1},
            "seed must be a whole number between 0 and 4294967295",
            "setting.range",
            {"setting": "seed", "low": "0", "high": "4294967295"},
        ),
        # A value of the wrong type is named as a type fault, not as a range fault.
        (
            {"seed": 1.5},
            "seed must be a whole number between 0 and 4294967295",
            "setting.whole",
            {"setting": "seed"},
        ),
        (
            {"references": [_keyframe(frame_index=1.5)]},
            "frame_index must be between 0 and 144",
            "setting.whole",
            {"setting": "frame_index"},
        ),
        (
            {"references": [_keyframe(strength="1")]},
            "strength must be between 0.05 and 1",
            "setting.number",
            {"setting": "strength"},
        ),
        ({"enhance": "yes"}, "enhance must be a boolean", "setting.boolean", {"setting": "enhance"}),
        ({"references": {}}, "references must be a list", "setting.list", {"setting": "references"}),
        ({"references": [None]}, "Each video reference must be an object", "video.reference_object", {}),
        (
            {"references": [_keyframe(frame_index=145)]},
            "frame_index must be between 0 and 144",
            "setting.range",
            {"setting": "frame_index", "low": "0", "high": "144"},
        ),
        (
            {"references": [_keyframe(strength=1.1)]},
            "strength must be between 0.05 and 1",
            "setting.range",
            {"setting": "strength", "low": "0.05", "high": "1"},
        ),
        (
            {"references": [_keyframe(name=str(index)) for index in range(9)]},
            "A video can use at most 8 image references",
            "video.max_keyframes",
            {"high": "8"},
        ),
        (
            {"references": [{"kind": "audio", "name": "a.wav", "data": "AA=="}]},
            "This mode takes its audio as a track. Send it in audio, not in references.",
            "video.audio_as_track",
            {},
        ),
        (
            {"references": [{"kind": "clip", "name": "a.mp4", "data": "AA=="}]},
            "This mode takes no clip to edit. Remove it from references.",
            "video.clip_not_taken",
            {},
        ),
        (
            {**EDIT, "references": [{"kind": "clip", "name": "a.mp4", "data": "AA=="}]},
            "The clip to edit goes in clip, not in references. Move it there.",
            "video.clip_elsewhere",
            {},
        ),
        (
            {"references": [{"kind": "source", "name": "a.mp4", "data": "AA=="}]},
            "This mode takes no source clip. Remove it from references.",
            "video.source_not_taken",
            {},
        ),
        (
            {"references": [{"kind": "image", "name": "a.png", "image": png_data()}]},
            "A video takes no image reference. Send it as a keyframe, or remove it from references.",
            "video.image_not_taken",
            {},
        ),
        (
            {"references": [{"kind": "sticker"}]},
            "references kind must be keyframe or picture.",
            "video.reference_kind",
            {"named": ""},
        ),
        (
            {**EDIT, "audio": audio_payload()},
            "An edit changes a clip. Audio is a Generate input.",
            "video.track_on_edit",
            {},
        ),
        ({**EDIT, "clip": None}, "An edit needs a clip to change.", "video.clip_missing", {}),
        ({**EDIT, "adapter": "nope"}, "adapter must be one of relight", "setting.choice", {"setting": "adapter"}),
        (
            {**EDIT, "adapter_strength": "x"},
            "adapter_strength must be a number",
            "setting.number",
            {"setting": "adapter_strength"},
        ),
        ({"mode": 4}, "mode must be a string", "setting.string", {"setting": "mode"}),
        (
            {"adapter": "relight"},
            'An adapter or a clip belongs to an edit. Send "mode": "edit" with them.',
            "video.edit_needs_mode",
            {},
        ),
    ],
)
def test_each_refusal_keeps_its_english_and_carries_a_code(overrides, english, code, values):
    from studio.l3_interface_adapters.controllers.video_controller import video_mode

    body = payload(**overrides)
    with pytest.raises(InvalidJob) as refused:
        video_mode(body)
        video_job(body, editing_capabilities())

    assert (str(refused.value), refused.value.code, refused.value.values) == (english, code, values)
    assert unwritable(refused.value) == []


def test_a_plan_with_has_audio_on_an_edit_carries_the_track_code():
    """The plan's stand-in for a track gets the refusal a track on an edit always had."""
    with pytest.raises(InvalidJob) as refused:
        plan_request({**payload(**EDIT), "has_audio": True}, "video-fake", editing_capabilities())

    assert (str(refused.value), refused.value.code) == (
        "An edit changes a clip. Audio is a Generate input.",
        "video.track_on_edit",
    )


@pytest.mark.parametrize(
    ("field", "english"),
    [
        ("reference_count", "reference_count must be between 0 and 8"),
        ("picture_count", "picture_count must be between 0 and 0"),
    ],
)
def test_a_plan_count_of_the_wrong_type_is_a_type_fault(field, english):
    with pytest.raises(InvalidJob) as refused:
        plan_request({**payload(), field: 1.5}, "video-fake", editing_capabilities())

    assert (str(refused.value), refused.value.code, refused.value.values) == (
        english,
        "setting.whole",
        {"setting": field},
    )
    assert unwritable(refused.value) == []
