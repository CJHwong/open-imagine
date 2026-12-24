"""The JSON API: a body becomes the page's form, and the answer becomes a document."""

import base64
import threading
from dataclasses import replace
from typing import Any, cast

import pytest

from studio.l1_entities.errors import BackendBusy, Cancelled, InvalidJob, StudioError
from studio.l1_entities.image_job import ImageResult
from studio.l1_entities.run_progress import RunProgress
from studio.l1_entities.video_capabilities import VideoCapabilities, VideoMode, VideoShape
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.complete_operation_use_case import CompleteOperationUseCase
from studio.l2_use_cases.describe_studio_use_case import StudioView
from studio.l2_use_cases.prepare_batch_use_case import PrepareBatchUseCase
from studio.l2_use_cases.rewrite_prompt_use_case import RewriteResponse
from studio.l2_use_cases.run_image_use_case import NextRun, RunImageResponse
from studio.l2_use_cases.run_video_use_case import RunVideoUseCase
from studio.l3_interface_adapters.api.json_api import (
    BATCH_LIMIT,
    JsonApi,
)
from studio.l3_interface_adapters.api.request_mapper import next_form
from studio.l3_interface_adapters.controllers.form_controller import FormController
from studio.l3_interface_adapters.controllers.video_controller import VideoController
from studio.l3_interface_adapters.controllers.voice_controller import VoiceController
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
    InMemoryModelResidencyGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway
from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
    InMemoryVideoBackendCatalogGateway,
)
from tests.support.api import api_for
from tests.support.fakes import FakeVideoBackendGateway, fake_capabilities


class FakeController(FormController):
    """The page's controller, answering with a chain of images and nothing real."""

    def __init__(self, run=None, rewrite=None, view=None, state=None):
        self.forms = []
        self._state = state
        self._runner = run
        self._rewrite = rewrite or RewriteResponse(prompt="longer words", size="1024x1024", elapsed=1.25)
        self._view = view or StudioView(active=fake_capabilities(), backends=(("fake", "Fake", "", "mlx"),))
        self.cancelled = 0
        self.rewrites_cancelled = 0
        self.watches = []
        self.switched = []

    def page(self):
        return self._view

    def capabilities(self, backend_id):
        return self._view.active

    def run(self, form):
        self.forms.append(dict(form))
        if self._runner is None:
            raise AssertionError("no run set")
        return self._runner(form)

    def run_batch(self, forms, completed, started, cancelled):
        for index, form in enumerate(forms, 1):
            started(index, len(forms))
            completed(index, self.run(form))

    def rewrite(self, form):
        self.forms.append(dict(form))
        return self._rewrite

    def progress(self):
        return self._state or RunProgress(running=True, stage="running", step=2, total=3, label="1 of 2", kind="image")

    def watch_cancel(self, identity, active, guarded_release):
        self.watches.append((identity, active, guarded_release))

    def switch(self, form):
        self.switched.append(form.get("backend", ""))

    def cancel(self):
        self.cancelled += 1

    def cancel_rewrite(self):
        self.rewrites_cancelled += 1


class FakeVideo(VideoController):
    def __init__(self, error=None):
        self.payloads = []
        self.error = error
        self.forgotten = []

    def run(self, payload):
        self.payloads.append(payload)
        if self.error is not None:
            raise self.error
        return VideoResult(b"mp4", 8, 8, 9, 24, 7)

    def cancel(self, payload):
        self.payloads.append(payload)
        return True

    def media_facts(self, payload):
        return payload

    def forget_media_facts(self, payload):
        self.forgotten.append(payload)


class Checking:
    """An admission that runs one check and leaves the coverage unrecorded."""

    def __init__(self, check):
        self._check = check

    def __call__(self, payload):
        return self._check(payload)

    def refuse_never_fits(self, payload):
        return None

    def coverage(self, payload):
        return None

    def prepare(self, payload, **kwargs):
        return None


def response(seed=1, next_run=None, reference=-1):
    return RunImageResponse(
        image=ImageResult(png=b"png", width=8, height=8, seed=seed, steps=3),
        mode="generate",
        prompt="a pear",
        position="1 of 1",
        elapsed=1.5,
        next_run=next_run,
        reference=reference,
    )


def batch_of(total, each_reference=False, mask=False, mode="generate"):
    """A controller whose every answer names the next image until `total` is reached."""

    def run(form):
        index = int(form.get("index") or 1)
        if index >= total:
            return response(seed=index)
        return response(
            seed=index,
            next_run=NextRun(
                mode=mode,
                prompt="a pear",
                seed=index + 1,
                options={"size": "512x512"},
                total=total,
                index=index + 1,
                reference_token="token-" + str(index),
                backend="fake",
                each_reference=each_reference,
                mask=mask,
            ),
        )

    return FakeController(run=run)


def test_the_batch_is_followed_to_its_end_and_answered_whole():
    controller = batch_of(3, each_reference=True, mask=True)
    answer = api_for(controller).image_run({"prompt": "a pear", "count": 3}, "generate")

    assert len(answer["images"]) == 3
    assert all(image["completed_at"] > 0 for image in answer["images"])
    assert [image["seed"] for image in answer["images"]] == [1, 2, 3]
    assert answer["images"][0]["png_base64"] == base64.b64encode(b"png").decode()
    # Every request after the first is the form the page's own chain would post.
    assert "index" not in controller.forms[0]
    assert [form["index"] for form in controller.forms[1:]] == ["2", "3"]
    assert controller.forms[1]["reference_token"] == "token-1"
    assert controller.forms[1]["each_reference"] == "1"
    assert controller.forms[1]["mask"] == "1"
    assert controller.forms[1]["size"] == "512x512"


def test_a_batch_that_never_ends_is_refused_at_the_limit():
    controller = batch_of(BATCH_LIMIT + 5)

    with pytest.raises(InvalidJob, match=f"at most {BATCH_LIMIT}"):
        api_for(controller).image_run({"prompt": "a pear"}, "generate")


def test_a_rewrite_answers_the_longer_words_and_refuses_a_stop_as_data():
    controller = FakeController()
    api = api_for(controller)

    assert api.image_rewrite({"prompt": "pear"}) == {"prompt": "longer words", "size": "1024x1024", "elapsed": 1.2}
    assert controller.forms[-1]["workspace"] == "image"
    assert api.video_rewrite({"prompt": "pear"}) == {"prompt": "longer words", "size": "1024x1024", "elapsed": 1.2}
    assert controller.forms[-1]["workspace"] == "video"

    controller._rewrite = RewriteResponse(prompt="pear", size=None, elapsed=0.1, cancelled=True)
    assert api.image_rewrite({"prompt": "pear"}) == {"cancelled": True}


def test_progress_is_the_page_fields_as_data():
    assert api_for(FakeController()).progress() == {
        "running": True,
        "stage": "running",
        "step": 2,
        "total": 3,
        "phase": 0,
        "label": "1 of 2",
        "kind": "image",
        "stopping": False,
        "request_id": None,
    }


def test_the_studio_document_names_models_and_capabilities():
    view = StudioView(
        active=fake_capabilities(),
        backends=(("fake", "Fake", "", "mlx"),),
        rewrite_modes=("generate",),
        active_video=None,
    )
    document = api_for(FakeController(view=view)).studio()

    assert document["image"]["active"] == "fake"
    assert document["image"]["backends"] == [{"id": "fake", "name": "Fake", "description": "", "engine": "mlx"}]
    assert [mode["id"] for mode in document["image"]["capabilities"]["modes"]] == ["generate", "edit"]
    assert document["video"] is None
    assert document["rewrite_modes"] == ["generate"]


def test_the_studio_document_carries_the_memory_policy_when_the_studio_reports_one():
    memory = {"policy": "boundary", "boundary_gib": 53.76, "resident": ["fake"]}

    document = api_for(FakeController(), memory_status=lambda: dict(memory)).studio()

    assert document["memory"] == memory


def test_the_studio_document_carries_the_mlx_allocator_when_available():
    mlx = {"active_bytes": 1, "cache_bytes": 2, "peak_bytes": 3}

    document = api_for(
        FakeController(),
        memory_status=lambda: {"policy": "immediate", "boundary_gib": None, "resident": []},
        mlx_status=lambda: mlx,
    ).studio()

    assert document["memory"]["mlx"] == mlx


def test_workspaces_names_the_optional_workspaces_the_studio_offers():
    """The page draws its tabs from this before the first state poll."""
    assert api_for(FakeController()).workspaces() == {"voice": False, "music": False}
    assert api_for(FakeController(), voice=FakeVoice()).workspaces() == {"voice": True, "music": False}


def test_the_studio_document_carries_the_video_model_when_there_is_one():
    view = StudioView(
        active=fake_capabilities(),
        backends=(("fake", "Fake", "", "mlx"),),
        active_video=fake_video_capabilities(),
        video_backends=(("video-fake", "Video fake", "", "mlx"),),
    )
    video = api_for(FakeController(view=view)).studio()["video"]

    assert video["active"] == "video-fake"
    assert video["backends"] == [{"id": "video-fake", "name": "Video fake", "description": "", "engine": "mlx"}]
    assert video["capabilities"]["backend_id"] == "video-fake"
    assert "capabilities" in video


def test_a_video_run_carries_the_mode_the_route_names():
    video = FakeVideo()
    api = api_for(FakeController(), video)

    result = api.video_run({"prompt": "a clip", "mode": "edit"}, "generate")

    assert result.mp4 == b"mp4"
    assert video.payloads[-1]["mode"] == "generate"
    assert api.cancel_video({"request_id": "r"}) is False


def test_a_video_operation_records_no_picture_bytes():
    video = FakeVideo()
    api = api_for(FakeController(), video)
    pictures = [{"name": "hero.png", "image": "cGljdHVyZSBieXRlcw=="}]

    api.video_run({"prompt": "<Picture 1> waves", "pictures": pictures}, "generate")

    operation = api.state()["operations"][0]
    assert video.payloads[-1]["pictures"] == pictures
    assert "pictures" not in operation["settings"]
    assert "cGljdHVyZSBieXRlcw" not in str(operation)


def test_a_video_batch_item_records_no_picture_bytes(monkeypatch):
    video = FakeVideo()

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    api = api_for(FakeController(), video)
    pictures = [{"name": "hero.png", "image": "cGljdHVyZSBieXRlcw=="}]
    payload = {"kind": "video", "items": [{"prompt": "<Picture 1> waves", "pictures": pictures}]}

    manifest = api.execute_operation(api.reserve(payload), payload)

    assert video.payloads[-1]["pictures"] == pictures
    assert "pictures" not in manifest["items"][0]["settings"]
    assert "cGljdHVyZSBieXRlcw" not in str(manifest)


def test_a_studio_without_a_video_model_refuses_a_video_call():
    api = api_for(FakeController())

    with pytest.raises(StudioError, match="not configured"):
        api.video_run({"prompt": "a clip"}, "generate")
    with pytest.raises(StudioError, match="not configured"):
        api.cancel_video({"request_id": "r"})


def fake_video_capabilities() -> VideoCapabilities:
    """The video model's own record, minimal: the document is its dataclass dump."""
    return VideoCapabilities(
        backend_id="video-fake",
        name="Video fake",
        badge="24 fps",
        description="",
        shapes=(VideoShape("1:1", 384, 384),),
        default_shape_ratio="1:1",
        min_frames=9,
        max_frames=361,
        frame_step=8,
        duration_presets=(121,),
        default_frames=121,
        frame_rate=24,
        max_references=8,
        min_reference_strength=0.05,
        max_reference_strength=1.0,
        reference_strength_step=0.05,
        default_reference_strength=1.0,
        min_seed=0,
        max_seed=100,
        min_dimension=256,
        max_dimension=1280,
        dimension_step=64,
    )


def test_a_video_run_that_names_no_request_gets_one():
    """A caller that does not want to stop the render should not have to invent an id,
    but the controller needs one to tell two renders apart."""
    video = FakeVideo()

    api_for(FakeController(), video).video_run({"prompt": "a clip"}, "generate")
    named = video.payloads[-1]["request_id"]

    assert isinstance(named, str) and len(named) == 32
    api_for(FakeController(), video).video_run({"prompt": "a clip", "request_id": "mine"}, "generate")
    assert video.payloads[-1]["request_id"] == "mine"


def test_a_video_stop_without_an_id_stops_the_render_in_flight():
    """One GPU means one render, so the caller does not have to have kept its id."""
    controller = FakeController(state=RunProgress(running=True, request_id="r-1"))
    video = FakeVideo()

    api = api_for(controller, video)
    operation = api.reserve({"kind": "video"})
    assert api.cancel_video({}) is True
    assert api.operation(operation["id"])["status"] == "stopping"
    assert video.payloads == []


def test_a_video_stop_with_nothing_in_flight_says_so():
    video = FakeVideo()

    with pytest.raises(InvalidJob, match="No video render"):
        api_for(FakeController(), video).cancel_video({})


def test_operations_record_synchronous_runs_without_reference_bytes():
    api = api_for(FakeController(run=lambda _: response()))
    api.image_run({"prompt": "pear", "references": [], "client_id": "tab"}, "generate")
    state = api.state()
    operation = state["operations"][0]
    assert state["active"] is None
    assert operation["status"] == "succeeded"
    assert operation["client_id"] == "tab"
    assert operation["model"] == "Fake"
    assert "references" not in operation["settings"]
    assert api.operation_result(operation["id"])["images"][0]["prompt"] == "a pear"
    # The state poll carries the queue's occupancy, so an operator can see what waits
    # for the one slot and how much media it holds. Nothing here is private.
    assert state["queue"] == {
        "queued": 0,
        "pending_admissions": 0,
        "queued_bytes": 0,
        "max_queued": 0,
        "max_queued_bytes": 0,
    }


@pytest.mark.parametrize(
    "payload,message",
    [
        ({"kind": "bad"}, "kind"),
        ({"kind": "image", "workspace": "bad"}, "workspace"),
        ({"kind": "video", "mode": "bad"}, "mode"),
        ({"kind": "video", "adapter": "relight", "clip": {"name": "in.mp4", "data": "AAAA"}}, '"mode": "edit"'),
        ({"kind": "video", "mode": "", "adapter": "relight"}, '"mode": "edit"'),
        ({"kind": "video", "items": [{"prompt": "a", "clip": {"name": "in.mp4", "data": "AAAA"}}]}, '"mode": "edit"'),
    ],
)
def test_operations_refuse_invalid_envelopes(payload, message):
    with pytest.raises(InvalidJob, match=message):
        api_for(FakeController()).reserve(payload)


def test_reserved_operations_reject_other_runs_and_can_stop_before_start():
    from studio.l1_entities.errors import BackendBusy, Cancelled

    api = api_for(FakeController())
    operation = api.reserve({"kind": "image"})
    assert api.state()["active"]["progress"]["running"]
    with pytest.raises(BackendBusy):
        api.release_model()
    api.cancel_operation(operation["id"])
    with pytest.raises(Cancelled):
        api.execute_operation(operation, {"kind": "image"})
    assert api.operation(operation["id"])["status"] == "cancelled"


def test_async_video_and_rewrite_use_original_controller_paths(monkeypatch):
    from studio.l1_entities.rewrite_progress import RewriteProgress

    controller = FakeController()
    monkeypatch.setattr(controller, "rewrite_state", lambda: RewriteProgress(running=True, stage="writing"))
    api = api_for(controller, FakeVideo())
    video = api.reserve({"kind": "video"})
    api.execute_operation(video, {"kind": "video", "prompt": "clip"})
    assert api.operation_result(video["id"]).mp4 == b"mp4"
    rewrite = api.reserve({"kind": "rewrite", "workspace": "video"})
    assert api.operation(rewrite["id"])["progress"]["stage"] == "writing"
    api.cancel_operation(rewrite["id"])
    assert controller.rewrites_cancelled == 0
    api._operations.finish(rewrite["id"], {"cancelled": True})
    rewrite = api.reserve({"kind": "rewrite"})
    api.execute_operation(rewrite, {"kind": "rewrite", "prompt": "p"})
    assert api.operation_result(rewrite["id"])["prompt"] == "longer words"


def test_json_model_selection_and_release_follow_controllers(monkeypatch):
    controller = FakeController()
    video = FakeVideo()
    switched = []
    monkeypatch.setattr(controller, "switch", lambda form: switched.append(("image", form)))
    monkeypatch.setattr(controller, "release_model", lambda explicit=False: switched.append("release"))
    monkeypatch.setattr(video, "switch", lambda form: switched.append(("video", form)))
    api = api_for(controller, video)
    with pytest.raises(InvalidJob, match="backend"):
        api.switch_backend({}, "image")
    api.switch_backend({"backend": "fake"}, "image")
    api.switch_backend({"backend": "video"}, "video")
    api.release_model()
    assert switched == [("image", {"backend": "fake"}), ("video", {"backend": "video"}), "release"]


def test_targeted_video_cancel_does_not_cancel_another_kind():
    controller = FakeController(state=RunProgress(running=True, kind="video", request_id="render"))
    video = FakeVideo()
    api = api_for(controller, video)
    operation = api.reserve({"kind": "video"})
    api.cancel_operation(operation["id"])
    assert video.payloads == []


def test_reserved_video_cancellation_survives_before_progress_begins():
    from studio.l1_entities.errors import Cancelled

    api = api_for(FakeController(state=RunProgress()), FakeVideo())
    operation = api.reserve({"kind": "video"})
    assert not api.cancellation_requested()
    api.cancel_operation(operation["id"])
    assert api.cancellation_requested()
    with pytest.raises(Cancelled):
        api.execute_operation(operation, {"kind": "video"})
    assert not api.cancellation_requested()


def test_the_shared_cancel_stops_a_video_run_through_its_operation():
    """The page's video run is an operation, so the status bar's Cancel reaches the engine.

    The progress gateway asks the operation gateway whether the active run is stopping, and
    the video use case hands that answer to the engine. The API holds no video controller
    here on purpose: the stop travels through the operation record, not through a cancel
    route, which is why the video form keeps no Cancel of its own.
    """
    from studio.l1_entities.errors import Cancelled

    operations = InMemoryOperationGateway()
    holder: dict[str, JsonApi] = {}
    progress = InMemoryProgressGateway(
        external_cancel=lambda: holder["api"].cancellation_requested() if "api" in holder else False
    )
    seen = []

    class StoppingVideo(FakeVideoBackendGateway):
        def run(self, job, progress=None, cancelled=None):
            assert cancelled is not None
            seen.append(cancelled())
            operation = holder["api"].state()["active"]
            holder["api"].cancel_operation(operation["id"])
            seen.append(cancelled())
            raise Cancelled("The video run was cancelled.")

    backend = StoppingVideo("video-fake")
    catalog = InMemoryVideoBackendCatalogGateway({"video-fake": backend}, "video-fake", ("video-fake",))
    residency = InMemoryModelResidencyGateway({"video-fake": backend})
    use_case = RunVideoUseCase(catalog, progress, threading.Lock(), residency)
    holder["api"] = JsonApi(
        FakeController(),
        None,
        None,
        operations=operations,
        completion=CompleteOperationUseCase(operations),
        batches=PrepareBatchUseCase(),
    )
    api = holder["api"]
    operation = api.reserve({"kind": "video", "request_id": "render"})

    with pytest.raises(Cancelled):
        api.complete(
            operation["id"], lambda: use_case.execute(VideoJob("clip", 384, 384, 9, 24, 7), "video-fake", "render")
        )

    assert seen == [False, True]
    assert api.operation(operation["id"])["status"] == "cancelled"


def test_native_batch_owns_one_operation_and_retains_each_image():
    from studio.l1_entities.errors import BackendBusy

    api = api_for(batch_of(2))
    first, operation = api.image_form_run({"prompt": "pear", "count": "2", "client_id": "tab"})
    assert first.next_run is not None
    assert first.next_run.options["operation_id"] == operation["id"]
    with pytest.raises(BackendBusy):
        api.image_run({"prompt": "other"}, "generate")
    form = {**next_form(first.next_run), "client_id": "tab"}
    second, same = api.image_form_run(form)
    assert second.next_run is None and same["id"] == operation["id"]
    assert api.state()["active"] is None
    assert len(api.operation_result(operation["id"])["images"]) == 2
    with pytest.raises(BackendBusy):
        api.image_form_run(form)


def test_native_batch_cancel_between_requests_keeps_partial_output():
    from studio.l1_entities.errors import BackendBusy

    api = api_for(batch_of(2))
    first, operation = api.image_form_run({"prompt": "pear", "count": "2", "client_id": "tab"})
    api.cancel_operation(operation["id"])
    assert first.next_run is not None
    assert api.state()["active"] is None
    assert api.operation(operation["id"])["status"] == "cancelled"
    assert len(api.operation_result(operation["id"])["images"]) == 1
    with pytest.raises(BackendBusy):
        api.image_form_run({**next_form(first.next_run), "client_id": "tab"})


def test_native_batch_refuses_invalid_index_and_records_engine_failure():
    api = api_for(FakeController(run=lambda _: (_ for _ in ()).throw(ValueError("failed"))))
    with pytest.raises(ValueError):
        api.image_form_run({"prompt": "pear"})
    assert api.state()["operations"][0]["status"] == "failed"
    with pytest.raises(InvalidJob, match="index"):
        api.image_form_run({"operation_id": "id", "index": "bad"})


def test_api_batch_retains_completed_images_after_a_later_failure():
    from studio.l1_entities.errors import Cancelled

    def run(form):
        if form.get("index") == "2":
            raise Cancelled("stopped")
        return response(next_run=NextRun("generate", "pear", 2, {}, 2, 2, "", "fake"))

    api = api_for(FakeController(run=run))
    with pytest.raises(Cancelled):
        api.image_run({"prompt": "pear", "count": 2}, "generate")
    operation = api.state()["operations"][0]
    assert operation["status"] == "cancelled" and operation["result_url"]
    assert len(api.operation_result(operation["id"])["images"]) == 1


def test_generic_image_cancel_targets_a_paused_batch():
    api = api_for(batch_of(2))
    _, operation = api.image_form_run({"prompt": "pear", "count": "2"})
    api.cancel_image()
    assert api.state()["active"] is None
    assert api.operation(operation["id"])["status"] == "cancelled"


def test_generic_rewrite_cancel_targets_its_operation():
    api = api_for(FakeController())
    operation = api.reserve({"kind": "rewrite"})
    api.cancel_rewrite()
    assert api.cancellation_requested()
    assert isinstance(api._controller, FakeController)
    assert api._controller.rewrites_cancelled == 0
    api._operations.fail(operation["id"], ValueError("done"))


def test_structured_image_looks_and_templates_use_the_requested_capabilities(monkeypatch):
    from dataclasses import replace

    from studio.l1_entities.capabilities import LookRow, Template

    controller = batch_of(1)
    original = controller.page().active
    mode = replace(
        original.mode("generate"),
        looks=(LookRow("Light", (("Soft", "Soft window light."),)),),
        templates=(Template("Portrait", "", "A portrait of {{subject}}."),),
    )
    capabilities = replace(original, modes=(mode,))
    requested = []
    switched = []
    monkeypatch.setattr(controller, "switch", switched.append)
    controller.capabilities = lambda backend: requested.append(backend) or capabilities
    api = api_for(controller)
    api.image_run(
        {
            "backend": "chosen",
            "template": "Portrait",
            "template_values": {"subject": "a woman"},
            "looks": {"Light": "Soft"},
        },
        "generate",
    )
    assert requested == ["chosen"]
    assert switched == [{"backend": "chosen"}]
    assert controller.forms[0]["prompt"] == "A portrait of a woman. Soft window light."
    assert "looks" not in controller.forms[0]
    payload = {"kind": "image", "items": [{"template": "Portrait", "template_values": {"subject": "a child"}}]}
    operation = api.reserve(payload)
    manifest = api.execute_operation(operation, payload)
    assert manifest["items"][0]["prompt"] == "A portrait of a child."
    assert manifest["items"][0]["settings"]["template"] == "Portrait"


def test_per_reference_prompts_follow_the_whole_batch():
    from dataclasses import replace

    controller = batch_of(3)
    original = controller.page().active
    capabilities = replace(original, modes=(replace(original.mode("generate"), each_reference=True),))
    controller.capabilities = lambda backend: capabilities
    api_for(controller).image_run(
        {
            "prompt": "Change the wall",
            "references": ["a", "b"],
            "each_reference": True,
            "per_reference_prompts": ["blue", "green"],
            "count": 3,
        },
        "generate",
    )
    assert [form["prompt"] for form in controller.forms] == [
        "Change the wall. blue",
        "Change the wall. green",
        "Change the wall. blue",
    ]


def test_video_prompt_aids_follow_its_mode_and_templates(monkeypatch):
    from dataclasses import replace

    from studio.l1_entities.capabilities import LookRow, Template
    from studio.l1_entities.video_capabilities import VideoMode

    capabilities = replace(
        fake_video_capabilities(),
        modes=(
            VideoMode("generate", "Generate", looks=(LookRow("Camera", (("Fixed", "Fixed camera."),)),)),
            VideoMode("edit", "Edit"),
        ),
        templates=(Template("Scene", "", "A {{subject}} rests on a table."),),
    )
    video = FakeVideo()
    monkeypatch.setattr(video, "capabilities", lambda backend: capabilities)
    api = api_for(FakeController(), video)
    api.video_run(
        {"template": "Scene", "template_values": {"subject": "teapot"}, "looks": {"Camera": "Fixed"}}, "generate"
    )
    assert video.payloads[-1]["prompt"] == "A teapot rests on a table. Fixed camera."
    with pytest.raises(InvalidJob, match="Choose a template"):
        api.video_run({"template": "Scene"}, "edit")

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    payload = {
        "kind": "video",
        "items": [
            {"template": "Scene", "template_values": {"subject": "cup"}, "looks": {"Camera": "Fixed"}},
            {"prompt": "A river.", "looks": {"Camera": "Fixed"}},
        ],
    }
    operation = api.reserve(payload)
    manifest = api.execute_operation(operation, payload)
    assert [item["prompt"] for item in video.payloads[-2:]] == [
        "A cup rests on a table. Fixed camera.",
        "A river. Fixed camera.",
    ]
    assert manifest["items"][0]["prompt"] == "A cup rests on a table. Fixed camera."
    assert manifest["items"][0]["settings"]["template"] == "Scene"
    assert manifest["items"][0]["settings"]["looks"] == {"Camera": "Fixed"}


def test_image_operation_cancel_preserves_guarded_escalation():
    from studio.l1_entities.errors import BackendBusy

    controller = FakeController()
    api = api_for(controller)
    operation = api.reserve({"kind": "image"})
    api.cancel_operation(operation["id"])
    identity, active, guard = controller.watches[0]
    assert identity == operation["id"] and active()

    def release():
        api._operations.finish(operation["id"], {"images": []})
        with pytest.raises(BackendBusy):
            api.reserve({"kind": "video"})
        with pytest.raises(BackendBusy):
            api.release_model()

    guard(release)
    newer = api.reserve({"kind": "video"})
    assert not active()
    guard(lambda: pytest.fail("A cancel released B"))
    assert api.state()["active"]["id"] == newer["id"]


def test_model_switch_and_release_cannot_race_an_operation_reservation(monkeypatch):
    from studio.l1_entities.errors import BackendBusy

    controller = FakeController()
    api = api_for(controller)
    calls = []

    def control(*arguments, **options):
        calls.append(arguments)
        with pytest.raises(BackendBusy):
            api.reserve({"kind": "image"})

    monkeypatch.setattr(controller, "switch", control)
    monkeypatch.setattr(controller, "release_model", control)
    api.switch_backend({"backend": "fake"}, "image")
    api.release_model()
    assert calls == [({"backend": "fake"},), ()]
    assert api.reserve({"kind": "image"})["status"] == "running"


class FakeVoice(VoiceController):
    def __init__(self):
        from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities

        self._catalog = None
        self._switch = None
        self._capabilities = auk_capabilities("flash")
        self.payloads = []

    def capabilities(self):
        return {"backend_id": "auk_flash", "name": "AuK Flash"}

    def run(self, payload):
        from studio.l1_entities.voice_job import SpeechResult

        self.payloads.append(payload)
        return SpeechResult(b"wav", 1.2, 24000, 7, 4)

    def run_batch(self, payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, self.run(payload))


class SwitchingVoice(FakeVoice):
    """A voice workspace whose active model the test can change while work waits."""

    def __init__(self):
        super().__init__()
        self.active = "auk_flash"
        self.switched = []

    def active_id(self):
        return self.active

    def switch(self, payload):
        self.switched.append(payload["backend"])


def test_voice_operation_discovery_and_retained_audio():
    voice = FakeVoice()
    api = api_for(FakeController(), voice=voice)
    assert api.studio()["voice"]["active"] == "auk_flash"
    assert api.voice_capabilities()["name"] == "AuK Flash"
    operation = api.reserve({"kind": "voice", "text": "Hello", "voice": "warm"})
    assert operation["workspace"] == "voice" and operation["mode"] == "design"
    assert operation["prompt"] == "Hello"
    result = api.execute_operation(operation, {"text": "Hello", "voice": "warm"})
    assert api.operation_result(operation["id"]) == result
    assert api.operation(operation["id"])["seconds"] == 1.2
    assert "reference" not in operation["settings"]


def test_voice_is_optional():
    api = api_for(FakeController())
    with pytest.raises(StudioError, match="Voice generation"):
        api.voice_capabilities()


@pytest.mark.parametrize("kind", ["image", "video", "voice"])
def test_explicit_batches_keep_each_result(kind):
    from types import SimpleNamespace

    from studio.l1_entities.voice_job import SpeechResult

    result = VideoResult(b"mp4", 8, 8, 9, 24, 7) if kind == "video" else SpeechResult(b"wav", 1, 24000, 7, 4)

    def run_batch(payloads, completed, started, cancelled):
        for index, _payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, result)

    controller = batch_of(1)
    api = api_for(controller, cast(VideoController, SimpleNamespace(run_batch=run_batch)), FakeVoice())
    payload = {"kind": kind, "items": [{"prompt": "one", "text": "one"}, {"prompt": "two", "text": "two"}]}
    operation = api.reserve(payload)
    assert operation["batch_total"] == 2
    assert "batch_index" not in operation
    manifest = api.execute_operation(operation, payload)
    assert manifest["batch_total"] == 2 and manifest["completed"] == 2
    assert [item["index"] for item in manifest["items"]] == [1, 2]
    assert api.item_result(operation["id"], 1)
    assert api.operation(operation["id"])["batch_index"] == 2
    with pytest.raises(LookupError):
        api.item_result(operation["id"], 3)
    if kind == "video":
        assert manifest["items"][0]["width"] == 8
        assert manifest["items"][0]["height"] == 8
        assert manifest["items"][0]["num_frames"] == 9
        assert manifest["items"][0]["frame_rate"] == 24
        assert manifest["items"][0]["duration"] == round(9 / 24, 4)
        assert manifest["items"][0]["lora_skips"] == []
        assert manifest["items"][0]["seed"] == 7
    if kind == "voice":
        assert manifest["items"][0]["seconds"] == 1.2


def test_batch_keeps_earlier_items_when_a_later_image_fails():
    calls = []

    def run(form):
        calls.append(form)
        if len(calls) == 2:
            raise InvalidJob("the second item failed")
        return response()

    api = api_for(FakeController(run=run))
    payload = {"kind": "image", "items": [{"prompt": "one"}, {"prompt": "two"}]}
    operation = api.reserve(payload)
    with pytest.raises(InvalidJob, match="second item"):
        api.execute_operation(operation, payload)
    assert api.operation(operation["id"])["status"] == "failed"
    assert api.operation_result(operation["id"])["completed"] == 1
    assert api.item_result(operation["id"], 1)["images"]


def test_readonly_backend_capabilities_do_not_switch_models(monkeypatch):
    from types import SimpleNamespace

    from studio.l1_entities.errors import UnknownBackend

    controller = FakeController()
    monkeypatch.setattr(controller, "capabilities", lambda backend_id: fake_capabilities())
    api = api_for(
        controller, cast(VideoController, SimpleNamespace(capabilities=lambda backend_id: fake_video_capabilities()))
    )
    assert api.backend_capabilities("image", "fake")["backend_id"] == "fake"
    assert api.backend_capabilities("video", "video-fake")

    def missing(backend_id):
        raise UnknownBackend("not found")

    monkeypatch.setattr(controller, "capabilities", missing)
    with pytest.raises(LookupError):
        api.backend_capabilities("image", "missing")


def test_resource_admission_checks_image_form_before_admission(monkeypatch):
    controller = FakeController()
    forms = []
    admitted = []
    monkeypatch.setattr(controller, "plan", lambda form: forms.append(dict(form)))
    api = api_for(controller)
    api._resource_admission = Checking(lambda payload: admitted.append(dict(payload)))

    api.reserve({"kind": "image", "mode": "generate", "prompt": "A pear", "size": "512x512"})

    assert forms == [
        {
            "kind": "image",
            "workspace": "image",
            "backend": "fake",
            "mode": "generate",
            "prompt": "A pear",
            "size": "512x512",
        }
    ]
    assert admitted[0]["backend"] == "fake"


def test_resource_admission_maps_typed_image_batch_items_to_forms(monkeypatch):
    controller = FakeController()
    forms = []
    monkeypatch.setattr(controller, "plan", lambda form: forms.append(dict(form)))
    api = api_for(controller)
    api._resource_admission = Checking(lambda payload: None)

    api.reserve(
        {
            "kind": "image",
            "mode": "generate",
            "items": [{"prompt": "A pear", "width": 512, "height": 512}],
        }
    )

    assert forms == [
        {
            "mode": "generate",
            "kind": "image",
            "backend": "fake",
            "prompt": "A pear",
            "width": "512",
            "height": "512",
        }
    ]


def test_resource_admission_checks_video_and_voice_with_their_controllers(monkeypatch):
    video = FakeVideo()
    video_forms = []
    monkeypatch.setattr(video, "plan", lambda form: video_forms.append(dict(form)))
    video_api = api_for(FakeController(), video=video)
    video_api._resource_admission = Checking(lambda payload: None)

    video_api.reserve({"kind": "video", "backend": "video-fake", "prompt": "A clip"})
    voice_api = api_for(FakeController(), voice=FakeVoice())
    voice_api._resource_admission = Checking(lambda payload: None)
    voice_operation = voice_api.reserve({"kind": "voice", "text": "Hello", "voice": "A warm voice"})

    assert video_forms[0]["mode"] == "generate"
    assert voice_operation["backend"] == "auk_flash"


def test_resource_admission_runs_after_busy_check_and_skips_rewrites(monkeypatch):
    api = api_for(FakeController())
    calls = []
    api._resource_admission = Checking(lambda payload: calls.append(dict(payload)))
    monkeypatch.setattr(api._operations, "busy", lambda: True)

    with pytest.raises(BackendBusy):
        api.reserve({"kind": "image"})
    assert calls == []

    monkeypatch.setattr(api._operations, "busy", lambda: False)
    api.reserve({"kind": "rewrite", "workspace": "image", "prompt": "A pear"})

    assert calls == []


def test_resource_request_validation_rejects_bad_items_and_handles_other_modes():
    api = api_for(FakeController(), voice=FakeVoice())

    with pytest.raises(InvalidJob, match="Each entry in items"):
        api._validate_resource_requests("image", {"items": [None]})

    api._validate_resource_requests("music", {})
    api._validate_resource_requests(
        "voice",
        {
            "backend": "auk_flash",
            "mode": "design",
            "items": [{"text": "Hello", "voice": "A warm voice", "seed": 7}],
        },
    )


def test_operation_workspace_must_match_its_media_kind():
    api = api_for(FakeController())
    with pytest.raises(InvalidJob, match="workspace must match"):
        api.reserve({"kind": "voice", "workspace": "video"})


def test_batch_progress_accounts_for_completed_items():
    api = api_for(FakeController())
    operation = api.reserve({"kind": "image"})
    api._operations.batch_started(operation["id"], 2, 4)
    progress = api.operation(operation["id"])["progress"]
    assert progress["step"] == 5 and progress["total"] == 12
    api._operations.batch_completed(operation["id"], {"images": []}, {"index": 1})
    api._operations.finish(operation["id"], {"items": []})
    progress = api.operation(operation["id"])["progress"]
    assert progress["step"] == 1 and progress["total"] == 4


def test_voice_batch_progress_never_repeats_a_finished_take_on_the_next_index(monkeypatch):
    import threading
    from unittest.mock import Mock

    from studio.l1_entities.voice_job import SpeechResult
    from studio.l2_use_cases.run_voice_use_case import RunVoiceUseCase
    from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities

    progress = InMemoryProgressGateway()
    backend = Mock()
    use_case = RunVoiceUseCase(backend, progress, threading.Lock(), Mock())
    controller = FakeController()
    monkeypatch.setattr(controller, "progress", progress.snapshot)
    api = api_for(controller, voice=VoiceController(use_case, auk_capabilities("flash")))
    payload = {"kind": "voice", "voice": "A clear calm narrator.", "items": [{"text": "One."}, {"text": "Two."}]}
    operation = api.reserve(payload)
    fractions = []

    def sample():
        state = api.operation(operation["id"])["progress"]
        fractions.append(state["step"] / state["total"])

    original_started = api._operations.batch_started

    def started(operation_id, index, total):
        original_started(operation_id, index, total)
        sample()

    def generate(job, on_step, should_stop):
        total = 8 if job.mode == "design" else 4
        for step in range(total + 1):
            on_step(step, total)
            sample()
        return SpeechResult(b"wav", 1, 16000, job.seed, total)

    monkeypatch.setattr(api._operations, "batch_started", started)
    backend.run.side_effect = generate
    api.execute_operation(operation, payload)
    sample()
    assert fractions == sorted(fractions)
    assert fractions[0] == 0 and fractions[-1] == 1


def test_explicit_backend_must_be_text():
    api = api_for(FakeController())
    with pytest.raises(InvalidJob, match="backend must be a model id"):
        api.image_run({"backend": 5, "prompt": "pear"}, "generate")


def test_optional_video_catalog_does_not_force_an_unavailable_switch():
    api = api_for(FakeController(), FakeVideo())
    api._select_requested_backend("video", {"backend": "video-fake"})


@pytest.mark.parametrize("each_reference", [False, True])
def test_native_image_batch_shared_progress_keeps_completed_fraction(each_reference):
    from dataclasses import replace

    controller = batch_of(4, each_reference=each_reference)
    api = api_for(controller)
    snapshots = []
    original_run = controller._runner

    def run(form):
        index = int(form.get("index") or 1)
        for step, total in ((0, 0), (0, 8), (1, 8), (8, 8)):
            controller._state = RunProgress(
                running=True,
                stage="running" if total else "preparing",
                step=step,
                total=total,
                label=f"{index} of 4",
                kind="image",
            )
            active = api.state()["active"]
            assert active is not None and "batch_total" not in active
            shared = active["progress"]
            snapshots.append(shared["step"] / shared["total"])
            assert api.progress()["step"] == step and api.progress()["total"] == total
        assert original_run is not None
        return original_run(form)

    controller._runner = run
    first, operation = api.image_form_run(
        {"prompt": "pear", "count": "4", "each_reference": "on" if each_reference else ""}
    )
    current = first
    while current.next_run is not None:
        current, _ = api.image_form_run(next_form(current.next_run))
    assert snapshots == sorted(snapshots)
    assert snapshots[3:7] == [0.25, 0.25, 0.25, 0.28125]
    assert len(api.operation_result(operation["id"])["images"]) == 4
    controller._state = replace(controller._state, label="4 of 4")
    assert api.operation(operation["id"])["progress"]["stage"] == "succeeded"


@pytest.mark.parametrize("label", ["", "1 image", "1 of 1", "0 of 4", "5 of 4", "2 of 0", "two of 4", "2 of 4 extra"])
def test_native_image_progress_ignores_non_batch_labels(label):
    controller = FakeController(state=RunProgress(running=True, step=2, total=8, label=label))
    api = api_for(controller)
    operation = api.reserve({"kind": "image"}, source="ui")
    assert api.operation(operation["id"])["progress"] == api.progress()


def test_stopping_native_image_batch_keeps_completed_fraction():
    controller = FakeController(state=RunProgress(running=True, step=0, total=0, label="2 of 4", stopping=True))
    api = api_for(controller)
    operation = api.reserve({"kind": "image"}, source="ui")
    api.cancel_operation(operation["id"])
    shared = api.operation(operation["id"])
    assert shared["status"] == "stopping"
    assert shared["progress"]["step"] / shared["progress"]["total"] == 0.25
    assert shared["progress"]["stopping"] is True


@pytest.mark.parametrize("kind,source", [("image", "api"), ("video", "ui"), ("rewrite", "ui")])
def test_native_image_progress_label_does_not_change_other_operations(kind, source, monkeypatch):
    controller = FakeController(state=RunProgress(running=True, step=2, total=8, label="2 of 4"))
    api = api_for(controller)
    operation = api.reserve({"kind": kind}, source=source)
    monkeypatch.setattr(api, "rewrite_state", lambda *args: {"stage": "writing"})
    expected = api.rewrite_state() if kind == "rewrite" else api.progress()
    assert api.operation(operation["id"])["progress"] == expected


def test_a_base_cuda_voice_batch_with_a_call_past_60_seconds_is_refused_before_admission_or_a_run():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities
    from tests.support.voice_audio import wav

    run = Mock()
    admitted = []
    api = api_for(FakeController(), voice=VoiceController(run, auk_cuda_capabilities("base")))
    api._resource_admission = Checking(admitted.append)
    reference = {"wav_base64": base64.b64encode(wav(seconds=4)).decode()}
    item = {"text": "New words.", "reference": reference}

    with pytest.raises(InvalidJob, match="AuK Flash takes calls up to 120 seconds"):
        api.reserve(
            {
                "kind": "voice",
                "backend": "auk_base",
                "mode": "clone",
                "items": [{**item, "seconds": 60}, {**item, "seconds": 61}],
            }
        )
    assert admitted == []
    run.execute.assert_not_called()
    run.execute_batch.assert_not_called()


def test_omitted_voice_mode_uses_the_active_backend_default():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

    voice = VoiceController(Mock(), drama_capabilities())
    api = api_for(FakeController(), voice=voice)
    operation = api.reserve({"kind": "voice", "text": "Hello"})
    assert operation["mode"] == "generate" and operation["backend"] == "drama_3"


class PlanningController(FakeController):
    """A controller that plans: it records each form, and reads its Looks and templates from
    `capabilities`, or finds no model at all."""

    def __init__(self, capabilities=None):
        super().__init__()
        self.planned = []
        self._capabilities = capabilities

    def capabilities(self, backend_id):
        from studio.l1_entities.errors import UnknownBackend

        if self._capabilities is None:
            raise UnknownBackend(f"no backend registered as {backend_id}")
        return self._capabilities

    def plan(self, form):
        from studio.l1_entities.image_estimate import ImageEstimate
        from studio.l2_use_cases.plan_image_use_case import PlanImageResponse

        self.planned.append(dict(form))
        estimate = ImageEstimate("constants", 4, 512, 512, 0, 2.0, 1.0, 5.0)
        return PlanImageResponse("fake", form["mode"], 2, {"steps": 4}, (), False, estimate)


class PlanningVideo(FakeVideo):
    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    def plan(self, payload):
        self.payloads.append(payload)
        return self.answer


def test_an_image_plan_reads_the_body_of_a_run_through_its_prompt_step():
    from dataclasses import replace

    from studio.l1_entities.capabilities import Template

    original = FakeController().page().active
    mode = replace(
        original.mode("generate"),
        templates=(Template("Portrait", "", "A portrait of {{subject}}."),),
        each_reference=True,
    )
    controller = PlanningController(replace(original, modes=(mode,)))

    document = api_for(controller).image_plan(
        {
            "template": "Portrait",
            "template_values": {"subject": "a woman"},
            "each_reference": True,
            "per_reference_prompts": ["in blue", "in green"],
            "reference_sizes": [[512, 512], [640, 480]],
            "count": 2,
        }
    )

    form = controller.planned[0]
    assert form["mode"] == "generate"
    assert form["prompt"] == "A portrait of a woman. in blue"
    assert form["reference_sizes"] == "[[512, 512], [640, 480]]"
    assert "references" not in form
    assert "per_reference_prompts" not in form
    assert document == {
        "backend": "fake",
        "mode": "generate",
        "count": 2,
        "effective_options": {"steps": 4},
        "estimate": {
            "basis": "constants",
            "steps": 4,
            "width": 512,
            "height": 512,
            "reference_count": 0,
            "per_item_seconds": 2.0,
            "setup_seconds": 1.0,
            "total_seconds": 5.0,
            "excludes": ["weight download", "model load", "queue wait"],
            "stages": [],
            "load_seconds": None,
            "resident": None,
            "with_load_seconds": None,
            "may_add": [],
        },
    }


def test_a_plan_reads_whether_the_model_is_held_from_the_list_the_state_route_reports():
    from studio.l1_entities.image_estimate import ImageEstimate
    from studio.l2_use_cases.plan_image_use_case import PlanImageResponse

    class Cold(PlanningController):
        def plan(self, form):
            estimate = ImageEstimate("constants", 4, 512, 512, 0, 2.0, 1.0, 3.0, load_seconds=12.0)
            return PlanImageResponse("fake", "generate", 1, {}, (), False, estimate)

    held = {"policy": "boundary", "boundary_gib": 10.0, "resident": ["fake"]}
    cold = {**held, "resident": ["other"]}

    warm = api_for(Cold(), memory_status=lambda: held).image_plan({})["estimate"]
    first = api_for(Cold(), memory_status=lambda: cold).image_plan({})["estimate"]

    assert (warm["resident"], warm["with_load_seconds"], warm["load_seconds"]) == (True, 3.0, 12.0)
    assert "model load" in warm["excludes"]
    assert (first["resident"], first["with_load_seconds"]) == (False, 15.0)
    assert first["excludes"] == ["weight download", "queue wait"]
    assert first["total_seconds"] == warm["total_seconds"] == 3.0


def test_an_image_plan_refuses_a_backend_that_is_not_an_id():
    with pytest.raises(InvalidJob, match="backend must be a model id"):
        api_for(PlanningController()).image_plan({"backend": 3})


def test_an_image_plan_with_looks_for_a_model_that_does_not_exist_is_a_bad_request():
    with pytest.raises(InvalidJob, match="No image model is offered as ghost"):
        api_for(PlanningController()).image_plan({"backend": "ghost", "looks": {"Light": "Soft"}})


def test_a_video_plan_is_the_video_controller_s_plan_as_a_document():
    from studio.l1_entities.lora import LoraUse
    from studio.l1_entities.video_estimate import ClipEstimate
    from studio.l2_use_cases.plan_video_use_case import PlanVideoResponse

    estimate = ClipEstimate("provisional", 11, 960, 544, 0, 190.0, 90.0, 280.0, ("queue wait",))
    video = PlanningVideo(
        PlanVideoResponse("video-fake", "generate", 1, {"width": 960}, (LoraUse("motion", 0.5),), True, estimate)
    )

    document = api_for(FakeController(), video=video).video_plan({"width": 960})

    assert video.payloads == [{"width": 960}]
    assert document["effective_options"] == {"width": 960, "loras": [{"id": "motion", "strength": 0.5}]}
    assert document["estimate"]["excludes"] == ["queue wait"]
    assert document["estimate"]["total_seconds"] == 280.0
    assert document["reference_labels"] == []
    assert "notes" not in document


def test_a_video_plan_document_carries_the_notes_its_labels_rest_on():
    from studio.l1_entities.reference import Labelled
    from studio.l1_entities.video_estimate import ClipEstimate
    from studio.l2_use_cases.plan_video_use_case import PlanVideoResponse

    estimate = ClipEstimate("provisional", 11, 960, 544, 0, 190.0, 90.0, 280.0)
    labels = (Labelled("source", ("<Audio 1>", "<Video 1>")),)
    response = PlanVideoResponse("video-fake", "edit", 1, {}, (), False, estimate, labels, ("assumed sound",))

    document = api_for(FakeController(), video=PlanningVideo(response)).video_plan({"width": 960})

    assert document["notes"] == ["assumed sound"]


def test_a_video_plan_document_lists_the_reference_labels():
    from studio.l1_entities.reference import Labelled
    from studio.l1_entities.video_estimate import ClipEstimate
    from studio.l2_use_cases.plan_video_use_case import PlanVideoResponse

    estimate = ClipEstimate("provisional", 11, 960, 544, 0, 190.0, 90.0, 280.0)
    labels = (Labelled("video", ("<Audio 1>", "<Video 1>")), Labelled("track", ("<Audio 2>",)))
    video = PlanningVideo(PlanVideoResponse("video-fake", "generate", 1, {}, (), False, estimate, labels))

    document = api_for(FakeController(), video=video).video_plan({"width": 960})

    assert document["reference_labels"] == [
        {"kind": "video", "labels": ["<Audio 1>", "<Video 1>"]},
        {"kind": "track", "labels": ["<Audio 2>"]},
    ]


def test_a_video_plan_with_an_adapter_and_no_mode_is_refused():
    video = PlanningVideo(None)

    with pytest.raises(InvalidJob, match='"mode": "edit"'):
        api_for(FakeController(), video=video).video_plan({"adapter": "relight"})
    assert video.payloads == []


def test_voice_and_music_plans_answer_the_run_s_settings_and_time_without_a_run():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.music_controller import MusicController
    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController
    from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities

    run, catalog = Mock(), Mock()
    catalog.active_id.return_value = "yue_2"
    catalog.get.return_value.capabilities.return_value = replace(yue2_capabilities(), load_seconds=60.0)
    held = {"policy": "immediate", "boundary_gib": None, "resident": ["auk_flash"]}
    api = api_for(
        FakeController(),
        voice=VoiceController(run, auk_capabilities("flash")),
        music=MusicController(run, catalog, Mock()),
        memory_status=lambda: held,
    )

    voice = api.voice_plan({"mode": "design", "text": "Hello", "voice": "A warm voice", "seconds": 4, "seed": 9})
    music = api.music_plan({"style": "piano pop", "lyrics": "[Verse]\nA quiet road"})

    assert (voice["backend"], voice["mode"], voice["count"]) == ("auk_flash", "design", 1)
    assert "seed" not in voice["effective_options"]
    assert (voice["estimate"]["resident"], voice["estimate"]["audio_seconds"]) == (True, 4.0)
    assert voice["estimate"]["with_load_seconds"] == voice["estimate"]["total_seconds"]
    assert [stage["name"] for stage in voice["estimate"]["stages"]] == ["fixed", "generation"]
    assert music["estimate"]["resident"] is False
    assert music["estimate"]["with_load_seconds"] == round(music["estimate"]["total_seconds"] + 60.0, 1)
    assert "model load" not in music["estimate"]["excludes"]
    run.execute.assert_not_called()


def test_a_voice_or_music_plan_for_a_model_that_does_not_exist_is_a_bad_request():
    from unittest.mock import Mock

    from studio.l1_entities.errors import UnknownBackend
    from studio.l3_interface_adapters.controllers.music_controller import MusicController

    catalog = Mock()
    catalog.get.side_effect = UnknownBackend("no music backend registered as ghost")
    api = api_for(FakeController(), voice=FakeVoice(), music=MusicController(Mock(), catalog, Mock()))

    with pytest.raises(InvalidJob, match="No music model is offered as ghost"):
        api.music_plan({"backend": "ghost", "style": "pop", "lyrics": "la"})
    with pytest.raises(StudioError, match="Music generation is not configured"):
        api_for(FakeController()).music_plan({})
    with pytest.raises(StudioError, match="Voice generation is not configured"):
        api_for(FakeController()).voice_plan({})


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"per_reference_prompts": 5, "each_reference": True}, "one instruction per reference"),
        ({"per_reference_prompts": ["a", "b"], "each_reference": True}, "one instruction per reference"),
        ({"per_reference_prompts": ["a"]}, "requires each_reference"),
    ],
)
def test_an_image_plan_checks_the_instructions_for_each_reference_as_a_run_does(body, message):
    from dataclasses import replace

    original = FakeController().page().active
    controller = PlanningController(replace(original, modes=(replace(original.mode("generate"), each_reference=True),)))

    with pytest.raises(InvalidJob, match=message):
        api_for(controller).image_plan({"reference_sizes": [[512, 512]], **body})


def test_an_image_plan_refuses_more_images_than_a_json_run_makes():
    from studio.l1_entities.image_estimate import ImageEstimate
    from studio.l2_use_cases.plan_image_use_case import PlanImageResponse

    class LargePlan(PlanningController):
        def plan(self, form):
            estimate = ImageEstimate("unavailable", 4, 512, 512, 1)
            return PlanImageResponse("fake", "edit", BATCH_LIMIT + 1, {}, (), False, estimate)

    with pytest.raises(InvalidJob, match=f"at most {BATCH_LIMIT} images"):
        api_for(LargePlan()).image_plan({"mode": "edit"})


def test_a_video_plan_checks_its_looks_and_template_as_a_run_does():
    from studio.l1_entities.video_estimate import ClipEstimate
    from studio.l2_use_cases.plan_video_use_case import PlanVideoResponse

    class Discoverable(PlanningVideo):
        def capabilities(self, backend_id=""):
            return VideoCapabilities(
                backend_id="video-fake",
                name="Fake",
                badge="",
                description="",
                shapes=(VideoShape("1:1", 512, 512),),
                default_shape_ratio="1:1",
                min_frames=9,
                max_frames=121,
                frame_step=8,
                duration_presets=(121,),
                default_frames=121,
                frame_rate=24,
                max_references=1,
                min_reference_strength=0,
                max_reference_strength=1,
                reference_strength_step=0.1,
                default_reference_strength=1,
                min_seed=0,
                max_seed=10,
                min_dimension=256,
                max_dimension=1024,
                dimension_step=32,
            )

    answer = PlanVideoResponse("video-fake", "generate", 1, {}, (), False, ClipEstimate("unavailable", 11, 8, 8, 0))
    api = api_for(FakeController(), video=Discoverable(answer))

    with pytest.raises(InvalidJob):
        api.video_plan({"template": "nope"})
    with pytest.raises(InvalidJob):
        api.video_plan({"looks": {"Bogus": "x"}})
    assert api.video_plan({"width": 512})["backend"] == "video-fake"


def test_a_video_plan_for_a_model_that_does_not_exist_is_a_bad_request():
    from studio.l1_entities.errors import UnknownBackend

    class Missing(FakeVideo):
        def capabilities(self, backend_id=""):
            raise UnknownBackend(f"no video backend registered as {backend_id}")

    with pytest.raises(InvalidJob, match="No video model is offered as ghost"):
        api_for(FakeController(), video=Missing()).video_plan({"backend": "ghost", "looks": {"Light": "Soft"}})


OWNER = "a" * 64


def test_a_private_operation_records_none_of_its_callers_words():
    api = api_for(FakeController(run=lambda _: response()))
    operation = api.reserve(
        {"kind": "image", "prompt": "pear", "seed": 3, "client_id": "rx-1-1", "library_id": "tab"}, owner=OWNER
    )

    assert operation["private"] is True
    assert operation["prompt"] == "" and operation["settings"] == {} and operation["library_id"] == ""
    assert operation["client_id"] == "rx-1-1"
    assert "owner" not in operation
    assert api.studio()["private_operations"] is True


def test_a_model_whose_engine_reads_plaintext_files_refuses_a_private_image_run():
    from dataclasses import replace

    from studio.l1_entities.errors import InvalidJob

    files = replace(fake_capabilities(), private_operations=False)
    api = api_for(
        FakeController(run=lambda _: response(), view=StudioView(active=files, backends=(("fake", "Fake", "", "mlx"),)))
    )

    with pytest.raises(InvalidJob, match="Fake does not take private operations"):
        api.reserve({"kind": "image", "prompt": "pear"}, owner=OWNER)
    with pytest.raises(InvalidJob, match="does not take private operations"):
        api.reserve({"kind": "image", "items": [{"prompt": "pear"}]}, owner=OWNER)
    assert api.state()["busy"] is False

    assert api.reserve({"kind": "image", "prompt": "pear"})["status"] == "running"


def test_a_private_image_run_on_an_unknown_model_leaves_the_refusal_to_the_run(monkeypatch):
    from studio.l1_entities.errors import UnknownBackend

    controller = FakeController(run=lambda _: response())

    def missing(backend_id):
        raise UnknownBackend(f"no backend registered as {backend_id}")

    monkeypatch.setattr(controller, "capabilities", missing)
    operation = api_for(controller).reserve({"kind": "image", "backend": "absent"}, owner=OWNER)

    assert operation["status"] == "running"


def test_only_the_owner_sees_a_private_operation_and_others_see_a_busy_studio():
    from studio.l1_entities.errors import OperationMissing

    api = api_for(FakeController(run=lambda _: response()))
    operation = api.reserve({"kind": "image", "prompt": "pear"}, owner=OWNER)

    other = api.state()
    assert other["active"] is None and other["operations"] == [] and other["busy"] is True
    own = api.state(OWNER)
    assert own["active"]["id"] == operation["id"] and own["busy"] is True
    for read in (
        lambda: api.operation(operation["id"]),
        lambda: api.operation(operation["id"], "b" * 64),
        lambda: api.operation_result(operation["id"]),
        lambda: api.item_result(operation["id"], "1"),
        lambda: api.cancel_operation(operation["id"]),
    ):
        with pytest.raises(OperationMissing, match="expired or does not exist"):
            read()
    assert api.operation(operation["id"], OWNER)["status"] == "running"


def test_a_private_result_remains_readable_until_its_owner_deletes_it():
    from studio.l1_entities.errors import OperationMissing

    api = api_for(FakeController(run=lambda _: response()))
    payload = {"kind": "image", "prompt": "pear"}
    operation = api.reserve(payload, owner=OWNER)
    api.execute_operation(operation, payload)

    assert api.operation_result(operation["id"], OWNER)["images"][0]["prompt"] == "a pear"
    assert api.operation(operation["id"], OWNER)["result_url"] is not None
    assert api.operation_result(operation["id"], OWNER)["images"][0]["prompt"] == "a pear"
    api.delete_operation(operation["id"], OWNER)
    with pytest.raises(OperationMissing):
        api.operation_result(operation["id"], OWNER)
    assert api.state()["operations"] == [] and api.state()["busy"] is False


def test_a_page_stop_cannot_reach_a_private_run():
    from studio.l1_entities.errors import OperationMissing

    api = api_for(FakeController())
    operation = api.reserve({"kind": "image"}, owner=OWNER)
    with pytest.raises(OperationMissing):
        api.cancel_image()
    assert api.operation(operation["id"], OWNER)["status"] == "running"
    rewrite = api_for(FakeController())
    rewrite.reserve({"kind": "rewrite"}, owner=OWNER)
    with pytest.raises(OperationMissing):
        rewrite.cancel_rewrite()
    assert not rewrite.cancellation_requested()


@pytest.mark.parametrize("kind", ["image", "video", "rewrite"])
def test_the_page_can_stop_a_private_run_that_it_cannot_see(kind):
    api = api_for(FakeController(), FakeVideo())
    operation = api.reserve({"kind": kind}, owner=OWNER)
    state = api.state()
    assert state["active"] is None and state["busy"] is True

    api.cancel_hidden()

    assert api._operations.get(operation["id"])["status"] == "stopping"
    assert api.cancellation_requested()


def test_the_hidden_stop_refuses_when_no_hidden_run_holds_the_studio():
    from studio.l1_entities.errors import BackendBusy

    api = api_for(FakeController())
    with pytest.raises(BackendBusy, match="No hidden operation"):
        api.cancel_hidden()
    operation = api.reserve({"kind": "image"})
    with pytest.raises(BackendBusy, match="No hidden operation"):
        api.cancel_hidden()
    assert api.operation(operation["id"])["status"] == "running"


def test_the_hidden_stop_answers_the_same_when_the_run_ends_before_the_stop(monkeypatch):
    from studio.l1_entities.errors import BackendBusy

    api = api_for(FakeController())
    private = api.reserve({"kind": "image"}, owner=OWNER)
    stale = api._operations.active()
    api._operations.finish(private["id"], {})
    public = api.reserve({"kind": "image"})
    monkeypatch.setattr(api._operations, "active", lambda: stale)

    with pytest.raises(BackendBusy, match=r"^No hidden operation is running\.$"):
        api.cancel_hidden()
    assert api._operations.get(public["id"])["status"] == "running"


def test_the_hidden_stop_leaves_a_model_change_alone():
    from studio.l1_entities.errors import BackendBusy

    api = api_for(FakeController())
    held = []

    def change_model():
        with pytest.raises(BackendBusy, match="No hidden operation"):
            api.cancel_hidden()
        held.append(api._operations.busy())

    api._operations.exclusive(change_model)
    assert held == [True]
    assert not api._operations.busy()


@pytest.mark.parametrize("rewrite", [False, True])
def test_a_shared_snapshot_without_a_reservation_never_reads_controller_state(monkeypatch, rewrite):
    controller = FakeController()
    monkeypatch.setattr(controller, "progress", lambda: pytest.fail("Unowned snapshot read"))
    monkeypatch.setattr(controller, "rewrite_state", lambda: pytest.fail("Unowned snapshot read"))
    api = api_for(controller)
    snapshot = api.rewrite_state("") if rewrite else api.progress("")
    assert snapshot["running"] is False
    api.cancel_image()
    api.cancel_rewrite()
    assert controller.cancelled == controller.rewrites_cancelled == 0


@pytest.mark.parametrize("rewrite", [False, True])
@pytest.mark.parametrize("next_run", [False, True])
def test_shared_progress_discards_a_snapshot_that_crosses_operations(monkeypatch, rewrite, next_run):
    from studio.l1_entities.rewrite_progress import RewriteProgress

    controller = FakeController()
    api = api_for(controller)
    operation = api.reserve({"kind": "rewrite" if rewrite else "image"})

    def change_operation():
        api._operations.finish(operation["id"], {})
        if next_run:
            api.reserve({"kind": "image"}, owner=OWNER)
        return RewriteProgress(True, "secret stage") if rewrite else RunProgress(True, label="secret label")

    monkeypatch.setattr(controller, "rewrite_state" if rewrite else "progress", change_operation)
    snapshot = api.operation(operation["id"])["progress"]
    assert snapshot["running"] is False and "secret" not in str(snapshot)


def test_state_cannot_attach_a_new_private_snapshot_to_an_old_public_record(monkeypatch):
    controller = FakeController()
    api = api_for(controller)
    operation = api.reserve({"kind": "image"})
    captured = api._operations.recent()
    api._operations.finish(operation["id"], {})
    api.reserve({"kind": "image"}, owner=OWNER)
    monkeypatch.setattr(api._operations, "recent", lambda: captured)
    monkeypatch.setattr(controller, "progress", lambda: pytest.fail("Private progress read"))
    assert api.state()["operations"][0]["progress"]["running"] is False


def test_video_cancel_cannot_cross_operations_that_reuse_a_request_id(monkeypatch):
    controller = FakeController()
    api = api_for(controller, FakeVideo())
    operation = api.reserve({"kind": "video"})
    private = []

    def start_private():
        api._operations.finish(operation["id"], {})
        private.append(api.reserve({"kind": "video"}, owner=OWNER))
        return RunProgress(True, request_id="same")

    monkeypatch.setattr(controller, "progress", start_private)
    assert api.cancel_video({"request_id": "same"}) is False
    assert api._operations.get(private[0]["id"])["status"] == "running"


def test_the_owner_can_stop_its_private_run():
    api = api_for(FakeController())
    operation = api.reserve({"kind": "image"}, owner=OWNER)
    api.cancel_operation(operation["id"], OWNER)
    assert api.operation(operation["id"], OWNER)["status"] == "stopping"


@pytest.mark.parametrize("kind", ["image", "voice"])
def test_a_private_batch_lists_no_words_and_keeps_each_item_readable(kind):
    from studio.l1_entities.voice_job import SpeechResult

    class SpeakingVoice(FakeVoice):
        def run(self, payload):
            return SpeechResult(b"wav", 1.2, 24000, 7, 4, text="spoken " + str(payload.get("text")))

    api = api_for(batch_of(1), voice=SpeakingVoice())
    payload = {"kind": kind, "items": [{"prompt": "one", "text": "one"}, {"prompt": "two", "text": "two"}]}
    operation = api.reserve(payload, owner=OWNER)
    manifest = api.execute_operation(operation, payload)

    for item in manifest["items"]:
        assert "prompt" not in item and "settings" not in item
    assert api.operation_result(operation["id"], OWNER) == manifest
    assert api.operation_result(operation["id"], OWNER) == manifest
    assert api.item_result(operation["id"], "1", OWNER)
    assert api.item_result(operation["id"], "1", OWNER)
    assert api.operation(operation["id"], OWNER)["prompt"] == ""


def test_public_operations_do_not_support_private_deletion():
    api = api_for(FakeController())
    operation = api.reserve({"kind": "image"})
    with pytest.raises(InvalidJob, match="Only private"):
        api.delete_operation(operation["id"])


def test_an_embedded_api_without_app_settings_reports_the_default_but_cannot_change_it():
    api = api_for(FakeController())
    assert api.settings() == {"require_memory_estimate": False}
    with pytest.raises(InvalidJob, match="settings are not configured"):
        api.update_settings({"require_memory_estimate": False})


@pytest.mark.parametrize("batch", [False, True])
def test_resource_admission_composes_localized_template_before_image_form_validation(batch):
    from dataclasses import replace

    from studio.l1_entities.capabilities import Template
    from studio.l1_entities.template_translation import TemplateTranslation

    original = fake_capabilities()
    template = Template(
        "Portrait",
        "",
        "A portrait of {{subject}}.",
        translations=(TemplateTranslation("zh-TW", "人像", "", "{{subject}}的人像。"),),
    )
    capabilities = replace(original, modes=(replace(original.mode("generate"), templates=(template,)),))
    controller = PlanningController(capabilities)
    api = api_for(controller)
    api._resource_admission = Checking(lambda payload: None)
    body = {
        "mode": "generate",
        "template": "Portrait",
        "template_locale": "zh-TW",
        "template_values": {"subject": "女孩"},
    }
    payload = {"kind": "image", "items": [body]} if batch else {"kind": "image", **body}

    api.reserve(payload)

    assert controller.planned[0]["prompt"] == "女孩的人像。"
    assert "template_values" not in controller.planned[0]


def test_storage_api_validates_and_returns_cleanup_result():
    from unittest.mock import Mock

    api = api_for(FakeController())
    assert api.model_storage()["available"] is False
    for method in (api.storage_plan, api.remove_model_assets):
        with pytest.raises(InvalidJob, match="unavailable"):
            method({})
    api._inspect_storage = Mock()
    api._inspect_storage.execute.return_value = {"models": [], "assets": []}
    api._remove_assets = Mock()
    api._remove_assets.execute.return_value = {"removed": ["id"], "bytes": 123}
    assert api.model_storage() == {"available": True, "models": [], "assets": []}
    assert api.storage_plan({}) == {"models": [], "assets": []}
    with pytest.raises(InvalidJob, match="only"):
        api.storage_plan({"path": "/bad"})
    with pytest.raises(InvalidJob, match="only"):
        api.remove_model_assets({"path": "/bad"})
    assert api.remove_model_assets({"models": ["a"], "include_runtime": True, "revision": "v"}) == {
        "removed": ["id"],
        "bytes": 123,
    }
    api._remove_assets.execute.assert_called_once_with(["a"], True, "v")


def _pear_run(form):
    return RunImageResponse(ImageResult(b"png", 8, 8, 1, 1), "generate", "pear", "1 image", 0.1, None)


def _planning_controller():
    controller = PlanningController(capabilities=fake_capabilities())
    controller._runner = _pear_run
    return controller


def test_a_queued_reservation_waits_and_is_admitted_when_its_turn_comes():
    class Admission:
        def __init__(self):
            self.calls = []

        def refuse_never_fits(self, payload):
            return None

        def coverage(self, payload):
            self.calls.append("coverage")

        def __call__(self, payload):
            self.calls.append("check")

        def prepare(self, payload, **kwargs):
            return None

    admission = Admission()
    api = api_for(_planning_controller(), max_queue=1, resource_admission=admission)
    first = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    second = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)

    assert first["status"] == "running"
    assert second["status"] == "queued" and second["queue_position"] == 1
    assert api.operation(second["id"])["queue_position"] == 1
    assert admission.calls == ["coverage", "coverage"]

    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(api.execute_operation(second, {"kind": "image"})))
    thread.start()
    assert admission.calls == ["coverage", "coverage"]

    api.complete(first["id"], lambda: {"images": []})
    thread.join(2)

    assert admission.calls == ["coverage", "coverage", "check"]
    assert api.operation(second["id"])["status"] == "succeeded"
    assert outcome


def test_a_queued_request_that_fails_admission_is_recorded_and_releases_the_queue():
    from studio.l1_entities.errors import InsufficientMemory

    class Admission:
        def refuse_never_fits(self, payload):
            return None

        def coverage(self, payload):
            return None

        def __call__(self, payload):
            raise InsufficientMemory("no room")

    api = api_for(_planning_controller(), max_queue=2, resource_admission=Admission())
    first = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    second = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    third = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    outcome = []

    def run_second():
        try:
            api.execute_operation(second, {"kind": "image"})
        except InsufficientMemory as error:
            outcome.append(str(error))

    thread = threading.Thread(target=run_second)
    thread.start()
    api.complete(first["id"], lambda: {"images": []})
    thread.join(2)

    assert outcome == ["no room"]
    failed = api.operation(second["id"])
    assert failed["status"] == "failed" and failed["error"] == "no room"
    api._operations.wait_for_turn(third["id"])
    assert api._operations.active()["id"] == third["id"]


def test_a_queued_operation_runs_without_a_resource_policy():
    api = api_for(_planning_controller(), max_queue=1)
    first = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    second = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    thread = threading.Thread(target=lambda: api.execute_operation(second, {"kind": "image"}))
    thread.start()

    api.complete(first["id"], lambda: {"images": []})
    thread.join(2)

    assert api.operation(second["id"])["status"] == "succeeded"


def test_a_queued_image_run_keeps_the_model_it_reserved():
    """Another operation can switch the workspace model while this one waits. The run
    still goes to the model the studio chose when it accepted the request."""
    controller = FakeController(
        run=_pear_run,
        view=StudioView(active=fake_capabilities("a", "A"), backends=(("a", "A", "", "mlx"), ("b", "B", "", "mlx"))),
    )
    api = api_for(controller, max_queue=1)
    first = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    queued = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    assert queued["backend"] == "a"

    controller._view = replace(controller._view, active=fake_capabilities("b", "B"))
    thread = threading.Thread(target=lambda: api.execute_operation(queued, {"kind": "image", "prompt": "pear"}))
    thread.start()
    api.complete(first["id"], lambda: {"images": []})
    thread.join(2)

    assert controller.switched == ["a"]
    assert controller.forms[-1]["backend"] == "a"
    assert api.operation(queued["id"])["backend"] == "a"


def test_a_queued_voice_run_keeps_the_model_it_reserved():
    voice = SwitchingVoice()
    api = api_for(FakeController(), voice=voice, max_queue=1)
    first = api.reserve({"kind": "voice", "text": "Hello", "voice": "warm"}, queued=True)
    queued = api.reserve({"kind": "voice", "text": "Hello", "voice": "warm"}, queued=True)
    assert queued["backend"] == "auk_flash"

    voice.active = "other"
    thread = threading.Thread(
        target=lambda: api.execute_operation(queued, {"kind": "voice", "text": "Hello", "voice": "warm"})
    )
    thread.start()
    api.complete(first["id"], lambda: {"seconds": 1.2})
    thread.join(2)

    assert voice.switched == ["auk_flash"]
    assert voice.payloads[-1]["backend"] == "auk_flash"
    assert api.operation(queued["id"])["backend"] == "auk_flash"


def test_a_queued_batch_is_admitted_with_its_items_when_its_turn_comes():
    class Admission:
        def __init__(self):
            self.payloads = []

        def refuse_never_fits(self, payload):
            return None

        def coverage(self, payload):
            self.payloads.append(payload)

        def __call__(self, payload):
            self.payloads.append(payload)

        def prepare(self, payload, **kwargs):
            return None

    admission = Admission()
    api = api_for(_planning_controller(), max_queue=1, resource_admission=admission)
    first = api.reserve({"kind": "image", "prompt": "pear"}, queued=True)
    second = api.reserve(
        {"kind": "image", "items": [{"mode": "generate", "prompt": "pear"}, {"mode": "generate", "prompt": "pear"}]},
        queued=True,
    )
    thread = threading.Thread(
        target=lambda: api.execute_operation(
            second,
            {
                "kind": "image",
                "items": [{"mode": "generate", "prompt": "pear"}, {"mode": "generate", "prompt": "pear"}],
            },
        )
    )
    thread.start()

    api.complete(first["id"], lambda: {"images": []})
    thread.join(2)

    assert len(admission.payloads[-1]["items"]) == 2
    assert api.operation(second["id"])["status"] == "succeeded"


def test_the_state_document_names_the_running_build():
    """A benchmark reads its own checkout. The studio it measured can be another one, so
    the state carries the commit the studio is actually running."""
    api = api_for(FakeController(), build={"commit": "abc123", "dirty": False})

    assert api.state()["studio"]["build"] == {"commit": "abc123", "dirty": False}


def test_a_queued_request_records_the_media_it_holds():
    """The gateway bounds the queue by the bytes its waiting requests hold, so the size
    has to travel with the reservation. It is not part of the document a caller reads."""
    api = api_for(FakeController(), max_queue=1)
    api.reserve({"kind": "image", "prompt": "pear"})

    queued = api.reserve({"kind": "image", "prompt": "pear", "references": ["x" * 100]}, queued=True)

    assert queued["queue_position"] == 1
    assert "payload_bytes" not in queued
    assert api._operations.get(queued["id"])["payload_bytes"] > 100


class Readiness:
    def __init__(self, ready=()):
        self.ready = set(ready)

    def readiness(self, backend_id):
        from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness

        if backend_id in self.ready:
            return ModelReadiness(backend_id, READY, 9)
        return ModelReadiness(backend_id, MISSING, 4, ("Weights",))

    def mark_prepared(self, backend_id):
        self.ready.add(backend_id)

    def mark_unprepared(self, backend_id):
        self.ready.discard(backend_id)


class Prepare:
    """The prepare use case, reading its own operation while it runs."""

    def __init__(self, readiness, holder):
        self._readiness = readiness
        self._holder = holder
        self.seen = []

    def execute(self, backend_id, on_stage, should_stop):
        api = self._holder["api"]
        active = api.state()["active"]
        self.seen.append(active["progress"]["stage"])
        self.seen.append(api.models()["models"][0]["state"])
        on_stage("engine")
        self.seen.append(api.operation(active["id"])["progress"]["stage"])
        self.seen.append(should_stop())
        self._readiness.mark_prepared(backend_id)
        return self._readiness.readiness(backend_id)


def prepared_api(readiness=None, prepare=True, max_queue=0, resource_admission=None):
    operations = InMemoryOperationGateway(max_queue=max_queue)
    holder = {}
    use_case = Prepare(readiness, holder) if prepare else None
    holder["api"] = JsonApi(
        FakeController(),
        operations=operations,
        completion=CompleteOperationUseCase(operations),
        batches=PrepareBatchUseCase(),
        prepare=cast(Any, use_case),
        readiness=readiness,
        resource_admission=resource_admission,
    )
    return holder["api"], use_case


def test_the_models_route_names_each_offered_model_and_its_files():
    api, _ = prepared_api(Readiness())

    assert api.models() == {
        "models": [
            {"id": "fake", "workspace": "image", "name": "Fake", "state": "missing", "bytes": 4, "missing": ["Weights"]}
        ]
    }


def test_the_models_route_names_the_modes_a_model_rewrites():
    """The page offers a rewrite only where one exists. H3 Flash has none, and was offered one."""
    from types import SimpleNamespace

    api, _ = prepared_api(Readiness())
    assert "rewrite_modes" not in api.models()["models"][0]

    api._rewriters = {"fake": SimpleNamespace(modes=lambda: ("generate",))}

    assert api.models()["models"][0]["rewrite_modes"] == ["generate"]
    api._rewriters = {"fake": SimpleNamespace(modes=lambda: ())}
    assert "rewrite_modes" not in api.models()["models"][0]


def test_a_model_that_a_prepare_cannot_fetch_says_how_to_install_it():
    from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness

    class ByHand(Readiness):
        def readiness(self, backend_id):
            state = READY if backend_id in self.ready else MISSING
            return ModelReadiness(backend_id, state, setup="Install the pack by hand.")

    readiness = ByHand()
    api, _ = prepared_api(readiness)

    assert api.models()["models"][0]["setup"] == "Install the pack by hand."
    readiness.mark_prepared("fake")
    assert "setup" not in api.models()["models"][0]


def test_a_studio_with_no_record_reads_every_model_as_ready():
    api, _ = prepared_api(None, prepare=False)

    assert api.models()["models"][0] == {
        "id": "fake",
        "workspace": "image",
        "name": "Fake",
        "state": "ready",
        "bytes": 0,
        "missing": [],
    }


def test_a_run_for_a_model_that_is_not_prepared_is_refused_before_it_takes_the_slot():
    from studio.l1_entities.errors import ModelNotReady

    api, _ = prepared_api(Readiness())

    with pytest.raises(ModelNotReady, match="fake is not downloaded yet"):
        api.reserve({"kind": "image", "prompt": "pear"})
    with pytest.raises(ModelNotReady):
        api.reserve({"kind": "rewrite", "prompt": "pear"})

    assert api.state()["operations"] == []


def test_a_prepare_is_an_operation_that_reports_its_stage_and_leaves_the_model_ready():
    readiness = Readiness()
    api, prepare = prepared_api(readiness)

    operation = api.reserve({"kind": "prepare", "backend": "fake"})
    assert operation["kind"] == "prepare" and operation["model"] == "Fake"
    api.execute_operation(operation, {"kind": "prepare", "backend": "fake"})

    assert prepare.seen == ["starting", "preparing", "engine", False]
    assert api.operation_result(operation["id"]) == {"backend": "fake", "state": "ready", "bytes": 9}
    assert api.operation(operation["id"])["progress"] == {"running": False, "stage": "succeeded", "step": 0, "total": 0}
    assert api.models()["models"][0]["state"] == "ready"
    assert api.reserve({"kind": "image", "prompt": "pear"})["kind"] == "image"


def test_a_prepare_names_the_active_model_when_it_names_none():
    api, _ = prepared_api(Readiness())

    assert api.reserve({"kind": "prepare"})["backend"] == "fake"


def test_a_prepare_that_names_only_its_model_finds_the_workspace_that_offers_it(monkeypatch):
    """A 409 tells the caller to send the kind and the model, and nothing else."""
    api, _ = prepared_api(Readiness())
    studio = api.studio()
    monkeypatch.setattr(
        api, "studio", lambda: {**studio, "voice": {"active": "drama", "backends": [{"id": "drama", "name": "Drama"}]}}
    )

    operation = api.reserve({"kind": "prepare", "backend": "drama"})

    assert (operation["workspace"], operation["model"]) == ("voice", "Drama")


def test_a_queued_prepare_reads_as_preparing_and_skips_resource_admission():
    from unittest.mock import Mock

    admission = Mock()
    api, _ = prepared_api(Readiness({"fake"}), max_queue=2, resource_admission=admission)
    first = api.reserve({"kind": "prepare"}, queued=True)
    second = api.reserve({"kind": "prepare"}, queued=True)

    assert second["queue_position"] == 1
    assert api.models()["models"][0] == {
        "id": "fake",
        "workspace": "image",
        "name": "Fake",
        "state": "preparing",
        "bytes": 9,
        "missing": [],
        "operation": first["id"],
    }
    api.execute_operation(first, {"kind": "prepare"})
    api.execute_operation(second, {"kind": "prepare"})

    assert api.operation(second["id"])["status"] == "succeeded"
    admission.assert_not_called()
    admission.require.assert_not_called()


@pytest.mark.parametrize(
    ("payload", "owner", "message"),
    [
        ({"kind": "prepare", "workspace": "voice"}, "", "workspace must be"),
        ({"kind": "prepare", "workspace": "sculpture"}, "", "workspace must be"),
        ({"kind": "prepare", "backend": "flux9"}, "", "no model called 'flux9'"),
        ({"kind": "prepare"}, "k" * 40, "X-Studio-Private-Key"),
    ],
)
def test_a_prepare_refuses_what_it_cannot_do(payload, owner, message):
    api, _ = prepared_api(Readiness())

    with pytest.raises(InvalidJob, match=message):
        api.reserve(payload, owner=owner)


def test_a_studio_without_a_prepare_refuses_one():
    api, _ = prepared_api(Readiness(), prepare=False)

    with pytest.raises(InvalidJob, match="prepares no models"):
        api.reserve({"kind": "prepare"})


def test_an_unknown_kind_names_prepare_among_the_kinds():
    api, _ = prepared_api(Readiness())

    with pytest.raises(InvalidJob, match="rewrite or prepare"):
        api.reserve({"kind": "sculpture"})


def test_a_run_whose_engine_finds_its_files_out_of_date_marks_the_model_for_a_prepare():
    from studio.l1_entities.errors import ModelOutOfDate

    unprepared = []

    class Watched(Readiness):
        def mark_unprepared(self, backend_id):
            unprepared.append(backend_id)

    readiness = Watched({"fake"})
    operations = InMemoryOperationGateway()

    def stale(form):
        raise ModelOutOfDate("the H3 pack is missing or out of date for this torch build")

    api = JsonApi(
        FakeController(run=stale),
        operations=operations,
        completion=CompleteOperationUseCase(operations),
        batches=PrepareBatchUseCase(),
        readiness=cast(Any, readiness),
    )

    with pytest.raises(ModelOutOfDate) as refused:
        api.image_run({"prompt": "pear"}, "generate")

    assert unprepared == ["fake"]
    # The engine knows only its display name, so the API names the model it ran.
    assert refused.value.backend_id == "fake"
    assert api.state()["operations"][0]["status"] == "failed"


def test_an_out_of_date_run_in_a_studio_with_no_readiness_only_fails():
    from studio.l1_entities.errors import ModelOutOfDate

    def stale(form):
        raise ModelOutOfDate("stale")

    api = api_for(FakeController(run=stale))

    with pytest.raises(ModelOutOfDate):
        api.image_run({"prompt": "pear"}, "generate")


def test_a_queued_reservation_that_starts_at_once_checks_headroom(monkeypatch):
    video = FakeVideo()
    monkeypatch.setattr(video, "plan", lambda form: None)
    api = api_for(FakeController(), video=video)
    operation = api.reserve({"kind": "video", "backend": "video-fake", "prompt": "clip"}, queued=True)
    assert operation["status"] == "running"
    calls = []
    api._resource_admission = Checking(lambda payload: calls.append(dict(payload)))

    api.execute_operation(operation, {"kind": "video", "backend": "video-fake", "prompt": "clip"})

    assert calls and calls[0]["kind"] == "video" and calls[0]["mode"] == "generate"
    assert api.operation(operation["id"])["status"] == "succeeded"


@pytest.mark.parametrize("path", ["form", "direct", "operation"])
def test_run_frees_expendable_models_only_after_it_owns_the_operation(path):
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(_planning_controller(), resource_admission=admission)
    observations = []
    stopped = []

    def prepare(payload, **kwargs):
        stopped.append(kwargs["should_stop"]())
        observations.append((api._operations.active(), dict(payload)))

    admission.prepare.side_effect = prepare
    payload = {"prompt": "pear", "size": "512x512"}
    if path == "form":
        api.image_form_run(payload)
    elif path == "direct":
        api.image_run(payload, "generate")
    else:
        operation = api.reserve({**payload, "kind": "image"})
        api.execute_operation(operation, payload)

    assert len(observations) == 1
    assert stopped == [False]
    assert observations[0][0] is not None
    assert observations[0][1]["backend"] == "fake"


def test_a_stopping_operation_ends_reclamation_as_a_cancellation():
    from unittest.mock import Mock

    from studio.l1_entities.errors import Cancelled

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(_planning_controller(), resource_admission=admission)
    operation = api.reserve({"prompt": "pear", "size": "512x512", "kind": "image"})

    def prepare(payload, **kwargs):
        api.cancel_operation(operation["id"])
        if kwargs["should_stop"]():
            raise Cancelled("The operation was cancelled before it started.")

    admission.prepare.side_effect = prepare

    with pytest.raises(Cancelled):
        api.execute_operation(operation, {"prompt": "pear", "size": "512x512"})


@pytest.mark.parametrize("path", ["form", "direct", "operation"])
def test_headroom_failure_ends_the_reserved_operation(path):
    from unittest.mock import Mock

    from studio.l1_entities.errors import InsufficientMemory

    admission = Mock()
    admission.coverage.return_value = None
    admission.prepare.side_effect = InsufficientMemory("not enough memory")
    api = api_for(_planning_controller(), resource_admission=admission)
    payload = {"prompt": "pear", "size": "512x512"}
    with pytest.raises(InsufficientMemory):
        if path == "form":
            api.image_form_run(payload)
        elif path == "direct":
            api.image_run(payload, "generate")
        else:
            operation = api.reserve({**payload, "kind": "image"})
            api.execute_operation(operation, payload)

    assert api._operations.active() is None


def test_direct_voice_batch_prepares_with_the_reserved_kind():
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    voice = FakeVoice()
    api = api_for(FakeController(), voice=voice, resource_admission=admission)
    payload = {"mode": "design", "voice": "warm", "items": [{"text": "Hello."}]}
    operation = api.reserve({**payload, "kind": "voice"})

    api.execute_operation(operation, payload)

    prepared = admission.prepare.call_args.args[0]
    assert prepared["kind"] == "voice"
    assert len(prepared["items"]) == 1


def test_a_cancelled_operation_does_not_free_a_rewriter():
    from unittest.mock import Mock

    from studio.l1_entities.errors import Cancelled

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(_planning_controller(), resource_admission=admission)
    payload = {"kind": "image", "prompt": "pear"}
    operation = api.reserve(payload)
    api._operations.stopping(operation["id"])

    with pytest.raises(Cancelled):
        api.execute_operation(operation, payload)

    admission.prepare.assert_not_called()


def test_page_continuation_supplies_stored_references_to_the_estimate():
    from unittest.mock import Mock

    controller = batch_of(2)
    controller.plan = Mock()
    controller.continuation_references = Mock(return_value=["cGljdHVyZQ=="])
    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(controller, resource_admission=admission)
    first, _ = api.image_form_run({"prompt": "pear", "count": "2", "client_id": "tab"})
    api.image_form_run({**next_form(first.next_run), "client_id": "tab"})

    assert admission.prepare.call_args.args[0]["references"] == ["cGljdHVyZQ=="]
    controller.continuation_references.assert_called_once_with("token-1")


def test_continuation_estimates_the_reference_used_for_this_image():
    from unittest.mock import Mock

    controller = batch_of(2, each_reference=True, mode="edit")
    controller.plan = Mock()
    controller.continuation_references = Mock(return_value=["first", "second", "third"])
    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(controller, resource_admission=admission)
    first, _ = api.image_form_run({"prompt": "pear", "count": "2", "client_id": "tab", "mode": "edit"})
    api.image_form_run({**next_form(first.next_run), "client_id": "tab"})

    assert admission.prepare.call_args.args[0]["references"] == ["second"]


def test_continuation_estimates_every_reference_the_mode_composes():
    from unittest.mock import Mock

    # The generate mode composes every reference into one picture, so a stray
    # each_reference on the request must not shrink the estimate to one image.
    controller = batch_of(2, each_reference=True)
    controller.plan = Mock()
    controller.continuation_references = Mock(return_value=["first", "second", "third"])
    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(controller, resource_admission=admission)
    first, _ = api.image_form_run({"prompt": "pear", "count": "2", "client_id": "tab"})
    api.image_form_run({**next_form(first.next_run), "client_id": "tab"})

    assert admission.prepare.call_args.args[0]["references"] == ["first", "second", "third"]


class UncheckedFormVideo(FakeVideo):
    """A video model whose form is not under test: its plan accepts every body."""

    def plan(self, payload):
        return None


@pytest.mark.parametrize(("width", "height", "admitted"), ((1280, 704, True), (1920, 1088, False)))
def test_a_layout_edit_meets_its_memory_charge_through_reserve(width, height, admitted):
    """A route that loses the edit mode or the effect on the way to admission would let the
    1920 x 1088 Layout, which ran a 64 GiB Mac out of memory, start unchecked."""
    import sys

    from studio.l1_entities.errors import InsufficientMemory
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import (
        CatalogMemoryEstimateGateway,
    )
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.memory_estimate import estimate_peak_gib

    gib = 1024**3
    estimates = CatalogMemoryEstimateGateway({("video", "ltx_2_5"): estimate_peak_gib}, platform=sys.platform)
    admission = ResourceAdmission(lambda: (64 * gib, 54 * gib), estimates, InMemoryStudioSettingsGateway(True))
    api = api_for(FakeController(), UncheckedFormVideo(), resource_admission=admission)
    payload = {
        "kind": "video",
        "backend": "ltx_2_5",
        "mode": "edit",
        "adapter": "layout-to-render",
        "width": width,
        "height": height,
        "num_frames": 49,
        "references": [{"name": "look.png", "image": "cGljdHVyZQ==", "frame_index": 0, "strength": 1}],
    }

    if admitted:
        assert api.reserve(payload)["mode"] == "edit"
    else:
        with pytest.raises(InsufficientMemory):
            api.reserve(payload)


LTX_HUGE = {"kind": "video", "backend": "ltx_2_5", "prompt": "A clip", "width": 1920, "height": 1088, "num_frames": 361}
LTX_SMALL = {**LTX_HUGE, "width": 768, "height": 448, "num_frames": 121}


def ltx_scope_api(tmp_path, monkeypatch, *, machine="Apple M5 Pro", total_gib=64, model="pinned", enabled=False):
    """The studio's own estimate wiring for a simulated Mac: its SoC, its memory, its pack and the
    check setting. Free memory is the whole machine, so only the never-fits figure can refuse."""
    import os
    import sys

    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as catalog
    from studio.l3_interface_adapters.gateways.model_catalog.registry import build_memory_estimates
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(catalog, "_machine_name", lambda: machine)
    folder = tmp_path / "ltx-2.5-q8"
    records = folder / ".cache" / "huggingface" / "download"
    records.mkdir(parents=True)
    for name in PACK.required:
        (folder / name).write_bytes(b"weights")
        stamp = os.stat(folder / name).st_mtime + 1
        (records / f"{name}.metadata").write_text(f"{PACK.revision}\netag\n{stamp}\n")

    class Config:
        def backend(self, name):
            if name != "mlx_video":
                return {}
            return {"model_ltx25": str(folder) if model == "pinned" else model}

    gib = 1024**3
    admission = ResourceAdmission(
        lambda: (total_gib * gib, total_gib * gib),
        build_memory_estimates(Config()),
        InMemoryStudioSettingsGateway(enabled),
    )
    return api_for(FakeController(), UncheckedFormVideo(), resource_admission=admission)


@pytest.mark.parametrize("enabled", (False, True))
@pytest.mark.parametrize(("total_gib", "refused"), ((32, False), (48, False), (64, True), (96, False), (128, False)))
def test_the_ltx_never_fits_refusal_holds_only_on_the_calibrated_64_gib_m5_pro(
    tmp_path, monkeypatch, total_gib, refused, enabled
):
    """The line was fitted on a 64 GiB M5 Pro. A 32 or 48 GiB Mac is not refused on its figures,
    and a 96 or 128 GiB Mac is not held to its 56 GiB: each runs unmeasured."""
    api = ltx_scope_api(tmp_path, monkeypatch, total_gib=total_gib, enabled=enabled)

    if refused:
        with pytest.raises(InvalidJob, match=r"about 66\.5 GiB.*not a measured peak.*56\.0 GiB"):
            api.reserve(LTX_HUGE)
    else:
        operation = api.reserve(LTX_HUGE)
        assert operation.get("memory_check") == ("unmeasured" if enabled else None)


@pytest.mark.parametrize("machine", ("Apple M5 Max", "Apple M1 Pro", "Apple M4 Pro", ""))
def test_another_soc_with_64_gib_does_not_inherit_the_m5_pro_refusal(tmp_path, monkeypatch, machine):
    api = ltx_scope_api(tmp_path, monkeypatch, machine=machine)

    assert api.reserve(LTX_HUGE)["mode"] == "generate"


@pytest.mark.parametrize("model", ("dgrauet/ltx-2.5-mlx-q8", "acme/ltx-2.5-finetune", "~/models/custom-ltx-pack", ""))
def test_a_custom_ltx_checkpoint_does_not_inherit_the_pinned_pack_refusal(tmp_path, monkeypatch, model):
    api = ltx_scope_api(tmp_path, monkeypatch, model=model, enabled=True)

    operation = api.reserve(LTX_HUGE)
    assert operation["memory_check"] == "unmeasured"


@pytest.mark.parametrize(
    ("changes", "coverage"), (({}, "measured"), ({"fast_mode": True, "enhance": False}, "bounded"))
)
def test_an_operation_names_an_inferred_bound_as_bounded_not_measured(tmp_path, monkeypatch, changes, coverage):
    api = ltx_scope_api(tmp_path, monkeypatch, enabled=True)

    assert api.reserve({**LTX_SMALL, **changes})["memory_check"] == coverage


def test_an_ltx_plugin_pack_has_no_figure_and_is_not_refused(tmp_path, monkeypatch):
    api = ltx_scope_api(tmp_path, monkeypatch, enabled=True)

    assert api.reserve({**LTX_HUGE, "backend": "acme_pack"})["memory_check"] == "unmeasured"


@pytest.mark.parametrize("enabled", (False, True))
def test_a_batch_with_one_clip_past_the_ceiling_is_refused_before_a_slot(tmp_path, monkeypatch, enabled):
    api = ltx_scope_api(tmp_path, monkeypatch, enabled=enabled)
    batch = {key: value for key, value in LTX_SMALL.items() if key not in ("width", "height", "num_frames")}
    items = [{"width": 768, "height": 448, "num_frames": 121}, {"width": 1920, "height": 1088, "num_frames": 361}]

    with pytest.raises(InvalidJob, match=r"66\.5 GiB"):
        api.reserve({**batch, "items": items})
    assert api.state()["operations"] == []
    assert api.reserve({**batch, "items": items[:1]})["batch_total"] == 1


@pytest.mark.parametrize("enabled", (False, True))
def test_a_queued_clip_past_the_ceiling_is_refused_at_submit_and_again_at_its_turn(tmp_path, monkeypatch, enabled):
    api = ltx_scope_api(tmp_path, monkeypatch, enabled=enabled)

    with pytest.raises(InvalidJob, match=r"66\.5 GiB"):
        api.reserve(LTX_HUGE, queued=True)
    assert api.state()["operations"] == []
    operation = {"id": "op", "kind": "video", "workspace": "video", "backend": "ltx_2_5", "mode": "generate"}
    with pytest.raises(InvalidJob, match=r"66\.5 GiB"):
        api._admit(operation, LTX_HUGE)
    api._admit(operation, LTX_SMALL)


@pytest.mark.parametrize(
    "body",
    (
        {"kind": "video", "backend": "video-fake", "prompt": "A clip", "has_audio": True},
        {"kind": "video", "backend": "video-fake", "items": [{"prompt": "A clip", "has_audio": True}]},
    ),
)
def test_a_video_run_with_has_audio_is_refused_before_its_memory_is_charged(body):
    charged = []
    api = api_for(FakeController(), video=FakeVideo())
    api._resource_admission = Checking(lambda payload: charged.append(payload))

    with pytest.raises(InvalidJob, match="has_audio only plans a run; send audio"):
        api.reserve(body)
    assert charged == []


class FakeVideoWithMedia(FakeVideo):
    """A video controller on a runtime that declares extend and video-to-audio, and plans
    with the real request check."""

    def __init__(self, reviewed=False):
        super().__init__()
        self.reviewed = reviewed
        self.plans = []

    def capabilities(self, backend_id=""):
        from studio.l1_entities.reference import SOURCE, ReferenceKind
        from studio.l1_entities.video_capabilities import VideoMode
        from tests.support.fakes import fake_video_capabilities

        if backend_id == "absent":
            from studio.l1_entities.errors import UnknownBackend

            raise UnknownBackend(backend_id)
        modes = (
            VideoMode("generate", "Generate", accepts_audio=True, max_pictures=9),
            VideoMode("extend", "Extend", references=(ReferenceKind(SOURCE, 1, 1),)),
            VideoMode("video_to_audio", "Video to audio", references=(ReferenceKind(SOURCE, 1, 1),)),
        )
        return replace(fake_video_capabilities(), modes=modes, private_media_reviewed=self.reviewed)

    def plan(self, payload):
        from studio.l3_interface_adapters.controllers.video_controller import plan_request

        self.plans.append(plan_request(payload, "video-fake", self.capabilities()))


SOURCE_CLIP = {"name": "take.mp4", "data": "c291cmNlIGJ5dGVz"}


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "video", "mode": "video_to_audio", "source": SOURCE_CLIP},
        {"kind": "video", "references": [{"kind": "video", "name": "walk.mp4", "data": "AAAA"}]},
        {"kind": "video", "references": [{"kind": "audio", "name": "rain.wav", "data": "AAAA"}]},
        {"kind": "video", "items": [{"prompt": "a", "mode": "extend", "source": SOURCE_CLIP}]},
    ],
)
def test_a_private_run_with_new_media_waits_for_the_runtime_review(payload):
    with pytest.raises(InvalidJob, match="does not take reference clips, audio references or source clips"):
        api_for(FakeController(), FakeVideoWithMedia()).reserve({**payload, "backend": "video-fake"}, owner=OWNER)

    reviewed = api_for(FakeController(), FakeVideoWithMedia(reviewed=True))
    assert reviewed.reserve({**payload, "backend": "video-fake"}, owner=OWNER)["status"] == "running"


def test_the_private_media_gate_leaves_other_runs_alone():
    api = api_for(FakeController(), FakeVideoWithMedia())

    assert api.reserve({"kind": "video", "prompt": "a"}, owner=OWNER)["status"] == "running"


def test_the_private_media_gate_lets_the_run_report_a_missing_model():
    payload = {"kind": "video", "backend": "absent", "mode": "video_to_audio", "source": SOURCE_CLIP}

    assert api_for(FakeController(), FakeVideoWithMedia()).reserve(payload, owner=OWNER)["status"] == "running"


def test_a_public_run_records_no_source_bytes():
    api = api_for(FakeController(), FakeVideoWithMedia())

    operation = api.reserve({"kind": "video", "mode": "video_to_audio", "source": SOURCE_CLIP, "prompt": "rain"})

    assert "source" not in operation["settings"]
    assert "c291cmNlIGJ5dGVz" not in str(api.state())


@pytest.mark.parametrize("mode", ["extend", "video_to_audio"])
def test_a_source_mode_is_offered_only_where_the_runtime_declares_it(mode):
    class Plain(FakeVideoWithMedia):
        def capabilities(self, backend_id=""):
            return replace(super().capabilities(backend_id), modes=())

    with pytest.raises(InvalidJob, match="This mode is not offered for the selected workspace"):
        api_for(FakeController(), Plain()).reserve({"kind": "video", "mode": mode, "backend": "video-fake"})
    declared = {"kind": "video", "mode": mode, "backend": "video-fake", "source": SOURCE_CLIP}
    assert api_for(FakeController(), FakeVideoWithMedia()).reserve(declared)["status"] == "running"


def test_admission_plans_a_track_in_its_own_role_as_before():
    video = FakeVideoWithMedia()
    admission = Checking(lambda payload: None)
    api = api_for(FakeController(), video, resource_admission=admission)
    track = {"name": "voice.wav", "data": "UklGRiQAAABXQVZFZm10IA==", "role": "drive"}
    body = {"kind": "video", "backend": "video-fake", "prompt": "a", "width": 960, "height": 544}

    assert api.reserve({**body, "num_frames": 145, "frame_rate": 24, "audio": track})["status"] == "running"
    assert video.plans[-1].audio is True


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"kind": "video", "name": "walk.mp4", "data": "AAAA"}, "not 'video'"),
        (
            {"kind": "audio", "name": "rain.wav", "data": "AAAA"},
            "This mode takes its audio as a track. Send it in audio",
        ),
    ],
)
def test_admission_keeps_the_older_answer_for_a_kind_the_runtime_does_not_list(entry, message):
    api = api_for(FakeController(), FakeVideoWithMedia(), resource_admission=Checking(lambda payload: None))
    body = {"kind": "video", "backend": "video-fake", "prompt": "a", "width": 960, "height": 544, "num_frames": 145}

    with pytest.raises(InvalidJob, match=message):
        api.reserve({**body, "frame_rate": 24, "references": [entry]})


def test_a_batch_item_in_an_undeclared_source_mode_is_refused():
    class Plain(FakeVideoWithMedia):
        def capabilities(self, backend_id=""):
            return replace(super().capabilities(backend_id), modes=())

    item = {"prompt": "a", "mode": "extend", "source": SOURCE_CLIP}

    with pytest.raises(InvalidJob, match="This mode is not offered for the selected workspace"):
        api_for(FakeController(), Plain()).reserve({"kind": "video", "backend": "video-fake", "items": [item]})
    reserved = api_for(FakeController(), FakeVideoWithMedia()).reserve(
        {"kind": "video", "backend": "video-fake", "items": [item]}
    )
    assert reserved["status"] == "running"


def test_admission_lets_a_declared_source_mode_through_with_no_seconds():
    video = FakeVideoWithMedia()
    api = api_for(FakeController(), video, resource_admission=Checking(lambda payload: None))

    operation = api.reserve({"kind": "video", "backend": "video-fake", "mode": "video_to_audio", "source": SOURCE_CLIP})

    assert operation["status"] == "running"
    assert video.plans[-1].unpriced == ("Source clip",)


def source_api(now, reviewed=False):
    from studio.l2_use_cases.complete_operation_use_case import CompleteOperationUseCase
    from studio.l2_use_cases.prepare_batch_use_case import PrepareBatchUseCase
    from studio.l3_interface_adapters.api.json_api import JsonApi
    from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway

    operations = InMemoryOperationGateway(clock=lambda: now[0])
    return JsonApi(
        FakeController(),
        FakeVideoWithMedia(reviewed=reviewed),
        operations=operations,
        completion=CompleteOperationUseCase(operations),
        batches=PrepareBatchUseCase(),
    )


def finished_clip(api, owner=""):
    operation = api.reserve({"kind": "video", "prompt": "clip"}, owner=owner)
    api.execute_operation(operation, {"kind": "video", "prompt": "clip"})
    return operation["id"]


def test_a_source_names_a_result_its_owner_holds():
    import base64

    now = [1000.0]
    api = source_api(now)
    clip = finished_clip(api, owner=OWNER)

    body = api.resolve_sources({"mode": "video_to_audio", "source": {"result_id": clip}}, OWNER)

    assert body["source"] == {"name": f"{clip}.mp4", "data": base64.b64encode(b"mp4").decode("ascii")}


@pytest.mark.parametrize("viewer", ["", "b" * 64])
def test_a_private_result_answers_another_caller_as_missing(viewer):
    from studio.l1_entities.errors import OperationMissing

    api = source_api([1000.0])
    clip = finished_clip(api, owner=OWNER)

    with pytest.raises(OperationMissing, match="expired or does not exist"):
        api.resolve_sources({"source": {"result_id": clip}}, viewer)
    with pytest.raises(OperationMissing, match="expired or does not exist"):
        api.resolve_sources({"source": {"result_id": "no-such-operation"}}, viewer)


def test_an_expired_private_result_is_missing():
    from studio.l1_entities.errors import OperationMissing

    now = [1000.0]
    api = source_api(now)
    clip = finished_clip(api, owner=OWNER)
    now[0] += 3601

    with pytest.raises(OperationMissing, match="expired or does not exist"):
        api.resolve_sources({"source": {"result_id": clip}}, OWNER)


def test_a_public_result_needs_no_key():
    api = source_api([1000.0])
    clip = finished_clip(api)

    assert api.resolve_sources({"source": {"result_id": clip}})["source"]["name"] == f"{clip}.mp4"
    assert api.resolve_sources({"source": {"result_id": clip}}, OWNER)["source"]["name"] == f"{clip}.mp4"


def test_each_batch_item_source_is_resolved_and_other_fields_stay():
    api = source_api([1000.0])
    clip = finished_clip(api)
    payload = {"items": [{"source": {"result_id": clip}}, {"prompt": "b"}, "not an item"], "prompt": "a"}

    body = api.resolve_sources(payload)

    assert body["items"][0]["source"]["name"] == f"{clip}.mp4"
    assert body["items"][1:] == [{"prompt": "b"}, "not an item"]
    assert body["prompt"] == "a"
    assert payload["items"] == [{"source": {"result_id": clip}}, {"prompt": "b"}, "not an item"]


def test_an_uploaded_source_passes_unchanged():
    payload = {"source": SOURCE_CLIP}

    assert source_api([1000.0]).resolve_sources(payload) == payload


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({"result_id": "x", "data": "AAAA"}, "names a result or carries data, not both"),
        ({"result_id": ""}, "result_id must be an operation id"),
        ({"result_id": 7}, "result_id must be an operation id"),
    ],
)
def test_a_source_result_reference_is_checked(source, message):
    with pytest.raises(InvalidJob, match=message):
        source_api([1000.0]).resolve_sources({"source": source})


def test_a_source_result_must_hold_a_clip():
    api = source_api([1000.0])
    rewrite = api.reserve({"kind": "rewrite", "workspace": "video"})
    api.complete(rewrite["id"], lambda: {"prompt": "longer"})

    with pytest.raises(InvalidJob, match="holds no video clip"):
        api.resolve_sources({"source": {"result_id": rewrite["id"]}})


def test_a_body_that_reserve_refuses_reads_no_result(monkeypatch):
    api = source_api([1000.0])
    clip = finished_clip(api)
    reads = []
    monkeypatch.setattr(api, "operation_result", lambda *args: reads.append(args))
    many = {"items": [{"source": {"result_id": clip}}] * 17}
    nested = {"items": [{"items": [{"source": {"result_id": clip}}]}]}
    voice = {"kind": "voice", "source": {"result_id": clip}}

    assert api.resolve_sources(many) == many
    assert api.resolve_sources(nested) == nested
    assert api.resolve_sources(voice) == voice
    assert reads == []


def test_a_source_result_past_the_clip_limit_is_refused(monkeypatch):
    from studio.l1_entities.video_job import VideoResult

    api = source_api([1000.0])
    clip = finished_clip(api)
    limit = 64 * 1024 * 1024
    monkeypatch.setattr(api, "operation_result", lambda *args: VideoResult(b"m" * (limit + 1), 8, 8, 1, 24, 1))
    with pytest.raises(InvalidJob, match="The source clip is larger than 64 MB"):
        api.resolve_sources({"source": {"result_id": clip}})
    monkeypatch.setattr(api, "operation_result", lambda *args: VideoResult(b"m" * limit, 8, 8, 1, 24, 1))
    assert api.resolve_sources({"source": {"result_id": clip}})["source"]["name"] == f"{clip}.mp4"


def test_a_video_batch_item_records_no_source_bytes(monkeypatch):
    video = FakeVideoWithMedia()

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    api = api_for(FakeController(), video)
    source = {"name": "take.mp4", "data": "c291cmNlIGJ5dGVz"}
    payload = {"kind": "video", "items": [{"prompt": "a", "mode": "extend", "source": source}]}

    manifest = api.execute_operation(api.reserve(payload), payload)

    assert video.payloads[-1]["source"] == source
    assert "source" not in manifest["items"][0]["settings"]
    assert "c291cmNlIGJ5dGVz" not in str(manifest)


def test_a_run_from_a_private_source_is_private_under_the_same_key():
    """Only the owner's key reads a private source, and a run that carries a key is that
    key's private run, so the clip never reaches a public result or the shared state."""
    import json

    from studio.l1_entities.errors import OperationMissing

    api = source_api([1000.0], reviewed=True)
    clip = finished_clip(api, owner=OWNER)
    run = {"kind": "video", "mode": "video_to_audio", "prompt": "rain", "source": {"result_id": clip}}

    with pytest.raises(OperationMissing, match="expired or does not exist"):
        api.resolve_sources(run)
    payload = api.resolve_sources(run, OWNER)
    operation = api.reserve(payload, owner=OWNER)

    assert operation["private"] is True and operation["settings"] == {} and operation["prompt"] == ""
    assert operation["id"] not in [one["id"] for one in api.state()["operations"]]
    assert operation["id"] in [one["id"] for one in api.state(OWNER)["operations"]]
    assert "bXA0" not in json.dumps(api.state()) and "bXA0" not in json.dumps(api.state(OWNER))


def test_a_mode_beyond_generate_and_edit_is_offered_by_its_record_alone():
    class Restyling(FakeVideoWithMedia):
        def capabilities(self, backend_id=""):
            declared = super().capabilities(backend_id)
            return replace(declared, modes=(*declared.modes, VideoMode("restyle", "Restyle")))

    request = {"kind": "video", "mode": "restyle", "backend": "video-fake", "prompt": "a"}
    assert api_for(FakeController(), Restyling()).reserve(request)["status"] == "running"
    with pytest.raises(InvalidJob, match="This mode is not offered for the selected workspace"):
        api_for(FakeController(), FakeVideoWithMedia()).reserve(request)


def test_a_plan_refuses_a_mode_its_model_does_not_declare_as_the_run_does():
    request = {"kind": "video", "mode": "restyle", "backend": "video-fake", "prompt": "a"}
    with pytest.raises(InvalidJob, match="This mode is not offered for the selected workspace"):
        api_for(FakeController(), FakeVideoWithMedia()).video_plan(request)
    with pytest.raises(InvalidJob, match="This mode is not offered for the selected workspace"):
        api_for(FakeController(), FakeVideoWithMedia()).video_plan({**request, "backend": ""})


class DecodingVideo(FakeVideoWithMedia):
    """A video controller whose model decodes a clip's size at Run."""

    def media_facts(self, payload):
        if not payload.get("source"):
            return payload
        return {**payload, "source_width": 1920, "source_height": 1080}


def test_a_video_run_is_checked_again_on_its_decoded_media_before_it_runs():
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(FakeController(), DecodingVideo(), resource_admission=admission)
    payload = {"kind": "video", "mode": "video_to_audio", "source": {"name": "s.mp4", "data": "AAAA"}}
    operation = api.reserve(payload)
    admission.reset_mock()

    api.execute_operation(operation, payload)

    [checked] = [call.args[0] for call in admission.check.call_args_list]
    assert checked["source_width"] == 1920 and checked["backend"] == operation["backend"]
    assert admission.prepare.call_args.args[0] == checked


def test_a_video_run_its_model_decodes_nothing_of_is_not_checked_twice():
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(FakeController(), DecodingVideo(), resource_admission=admission)
    payload = {"kind": "video", "prompt": "a pear", "width": 512, "height": 288, "num_frames": 73, "frame_rate": 24}
    operation = api.reserve(payload)
    admission.reset_mock()

    api.execute_operation(operation, payload)

    admission.check.assert_not_called()
    admission.prepare.assert_called_once()


def test_a_refusal_on_the_decoded_media_stops_the_run_before_the_model():
    from unittest.mock import Mock

    from studio.l1_entities.errors import InsufficientMemory

    admission = Mock()
    admission.coverage.return_value = None
    video = DecodingVideo()
    api = api_for(FakeController(), video, resource_admission=admission)
    payload = {"kind": "video", "mode": "video_to_audio", "source": {"name": "s.mp4", "data": "AAAA"}}
    operation = api.reserve(payload)
    admission.check.side_effect = InsufficientMemory("needs 90 GiB")

    with pytest.raises(InsufficientMemory):
        api.execute_operation(operation, payload)
    assert video.payloads == []


class StrippingVideo(FakeVideoWithMedia):
    """A model that reads every picture as 1024 x 576, drops the size a request claims, and keeps
    what it read of a source until the operation ends."""

    def __init__(self):
        super().__init__()
        self.kept = {}

    def media_facts(self, payload):
        decoded = {key: value for key, value in payload.items() if key != "claimed"}
        references = payload.get("references")
        if isinstance(references, list):
            decoded["references"] = [{**entry, "width": 1024, "height": 576} for entry in references]
        if payload.get("source"):
            self.kept[payload["source"]["data"]] = (1920, 1080)
        return decoded

    def forget_media_facts(self, payload):
        super().forget_media_facts(payload)
        self.kept.clear()

    def run_batch(self, payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, self.run(payload))


def test_each_video_batch_item_is_checked_again_on_its_decoded_media():
    """An item's claimed picture size, its own or shared by the batch, never reaches the check, and
    a shared field the reading drops does not come back under an item."""
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    api = api_for(FakeController(), StrippingVideo(), resource_admission=admission)
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 36)).save(buffer, "PNG")
    image = base64.b64encode(buffer.getvalue()).decode("ascii")
    picture = {"kind": "picture", "name": "p.png", "image": image, "width": 32, "height": 32}
    shape = {"width": 512, "height": 288, "num_frames": 73, "frame_rate": 24}
    payload = {
        "kind": "video",
        "claimed": True,
        "references": [picture],
        "items": [{**shape, "prompt": "a"}, {**shape, "prompt": "b", "references": [{**picture, "name": "q.png"}]}],
    }
    operation = api.reserve(payload)
    admission.reset_mock()

    api.execute_operation(operation, payload)

    [checked] = [call.args[0] for call in admission.check.call_args_list]
    assert "claimed" not in checked and checked["backend"] == operation["backend"]
    shared = {key: value for key, value in checked.items() if key != "items"}
    for item in checked["items"]:
        assert "claimed" not in item
        assert [(entry["width"], entry["height"]) for entry in {**shared, **item}["references"]] == [(1024, 576)]
    assert admission.prepare.call_args.args[0] == checked


@pytest.mark.parametrize("outcome", ("refused", "cancelled", "ran"))
def test_what_the_memory_check_read_is_dropped_when_the_operation_ends(outcome):
    """A refused run never reaches the model, so the model cannot drop what it read; the studio
    does, on every way out."""
    from unittest.mock import Mock

    from studio.l1_entities.errors import InsufficientMemory

    admission = Mock()
    admission.coverage.return_value = None
    video = StrippingVideo()
    api = api_for(FakeController(), video, resource_admission=admission)
    payload = {"kind": "video", "mode": "video_to_audio", "source": SOURCE_CLIP}
    operation = api.reserve(payload)
    if outcome == "refused":
        admission.prepare.side_effect = InsufficientMemory("needs 90 GiB")
    if outcome == "cancelled":
        admission.prepare.side_effect = Cancelled("The operation was cancelled before it started.")

    if outcome == "ran":
        api.execute_operation(operation, payload)
    else:
        with pytest.raises((InsufficientMemory, Cancelled)):
            api.execute_operation(operation, payload)

    assert video.kept == {} and video.forgotten == [{"backend": operation["backend"]}]
    assert (video.payloads == []) is (outcome != "ran")


def test_an_image_operation_asks_the_video_model_to_forget_nothing():
    from unittest.mock import Mock

    admission = Mock()
    admission.coverage.return_value = None
    video = FakeVideo()
    api = api_for(_planning_controller(), video, resource_admission=admission)
    operation = api.reserve({"kind": "image"})

    api.execute_operation(operation, {"kind": "image"})

    assert video.forgotten == []


def finished_image(api, owner=""):
    import base64

    operation = api.reserve({"kind": "rewrite", "workspace": "image"}, owner=owner)
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (20, 40, 60)).save(buffer, format="PNG")
    png = base64.b64encode(buffer.getvalue()).decode("ascii")
    api.complete(operation["id"], lambda: {"images": [{"png_base64": png, "width": 8, "height": 8}]})
    return operation["id"], png


@pytest.mark.parametrize("viewer", ["", "b" * 64])
@pytest.mark.parametrize(
    "named",
    [
        lambda clip: {"references": [{"kind": "video", "result_id": clip}]},
        lambda clip: {"pictures": [{"result_id": clip}]},
        lambda clip: {"audio": {"result_id": clip}},
        lambda clip: {"items": [{"prompt": "b", "references": [{"kind": "video", "result_id": clip}]}]},
    ],
)
def test_a_private_reference_result_answers_another_caller_as_missing(viewer, named):
    """Each field that can name a result reads it as the source does: a caller without the key
    gets the very answer an id that never existed gets."""
    from studio.l1_entities.errors import OperationMissing

    api = source_api([1000.0])
    clip = finished_clip(api, owner=OWNER)
    answers = []
    for operation_id in (clip, "no-such-operation"):
        with pytest.raises(OperationMissing) as raised:
            api.resolve_sources({"prompt": "a", **named(operation_id)}, viewer)
        answers.append((type(raised.value), str(raised.value)))

    assert answers[0] == answers[1] == (OperationMissing, "The operation expired or does not exist.")
    # The owner reads past the missing answer: to the clip, or to the kind's own refusal.
    try:
        api.resolve_sources({"prompt": "a", **named(clip)}, OWNER)
    except InvalidJob as error:
        assert "holds no" in str(error)


def test_a_public_run_records_the_media_it_reads_without_their_bytes():
    import json

    api = source_api([1000.0])
    image, png = finished_image(api)
    upload = {"name": "cast.png", "image": png}
    payload = api.resolve_sources({"kind": "video", "prompt": "a", "pictures": [{"result_id": image}, upload]})

    operation = api.reserve(payload)

    assert operation["references"] == [
        {"field": "pictures", "position": 0, "kind": "picture", "origin": "result", "id": image},
        {"field": "pictures", "position": 1, "kind": "picture", "origin": "upload"},
    ]
    assert "_reference_origins" not in operation["settings"]
    state = json.dumps(api.state())
    assert png not in state and "cast.png" not in state
    status = api._operation_document(api._operations.get(operation["id"]), "")
    assert status["references"] == operation["references"]


def test_a_run_without_media_keeps_the_record_it_always_had():
    api = source_api([1000.0])

    assert "references" not in api.reserve({"kind": "video", "prompt": "a"})


def test_a_private_run_records_no_reference_and_no_digest():
    import json

    api = source_api([1000.0], reviewed=True)
    image, png = finished_image(api, owner=OWNER)
    payload = api.resolve_sources({"kind": "video", "prompt": "a", "pictures": [{"result_id": image}]}, OWNER)

    operation = api.reserve(payload, owner=OWNER)

    assert "references" not in operation
    record = api._operations.get(operation["id"])
    assert "references" not in record and image not in json.dumps(record) and png not in json.dumps(record)


def test_a_client_cannot_forge_where_its_media_came_from():
    api = source_api([1000.0])
    _, png = finished_image(api)
    forged = {"_reference_origins": {"pictures": [{"result_id": "someone-elses"}]}}
    payload = api.resolve_sources(
        {"kind": "video", "prompt": "a", "pictures": [{"name": "a.png", "image": png}], **forged}
    )

    operation = api.reserve(payload)

    assert operation["references"][0]["origin"] == "upload"
    assert "someone-elses" not in str(operation)


def test_a_batch_item_records_its_references_and_inherits_the_body_origins(monkeypatch):
    video = FakeVideoWithMedia()

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    api = source_api([1000.0])
    api._video = video
    image, png = finished_image(api)
    body = {
        "kind": "video",
        "pictures": [{"result_id": image}],
        "items": [{"prompt": "a"}, {"prompt": "b", "pictures": [{"name": "own.png", "image": png}]}],
    }
    payload = api.resolve_sources(body)

    manifest = api.execute_operation(api.reserve(payload), payload)

    first, second = (item["references"] for item in manifest["items"])
    assert first == [{"field": "pictures", "position": 0, "kind": "picture", "origin": "result", "id": image}]
    assert second[0]["origin"] == "upload"
    assert "_reference_origins" not in manifest["items"][0]["settings"]
    assert png not in str(manifest)


def test_a_batch_reads_a_result_its_items_share_once(monkeypatch):
    from studio.l2_use_cases.prepare_batch_use_case import BATCH_LIMIT
    from studio.l3_interface_adapters.api import result_media

    api = source_api([1000.0])
    image, png = finished_image(api)
    reads = []
    original = api.operation_result
    monkeypatch.setattr(api, "operation_result", lambda *args: reads.append(args) or original(*args))
    items = [{"prompt": str(index), "pictures": [{"result_id": image}]} for index in range(BATCH_LIMIT)]
    # Sixteen reads of one image would pass a budget each item kept for itself.
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(base64.b64decode(png)))

    payload = api.resolve_sources({"kind": "video", "pictures": [{"result_id": image}], "items": items})

    assert reads == [(image, "")]
    shared = payload["pictures"][0]["image"]
    assert shared == png
    # One string in memory, not one copy for each item.
    assert all(item["pictures"][0]["image"] is shared for item in payload["items"])


def test_each_batch_item_keeps_its_own_budget_for_the_results_it_names(monkeypatch):
    from studio.l2_use_cases.prepare_batch_use_case import BATCH_LIMIT
    from studio.l3_interface_adapters.api import result_media

    api = source_api([1000.0])
    images = [finished_image(api) for _ in range(BATCH_LIMIT)]
    # Each item may read 64 MB, as on main: sixteen items over sixteen results pass together.
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(base64.b64decode(images[0][1])))
    items = [{"prompt": str(index), "pictures": [{"result_id": image}]} for index, (image, _) in enumerate(images)]

    payload = api.resolve_sources({"kind": "video", "items": items})

    assert [item["pictures"][0]["image"] for item in payload["items"]] == [png for _, png in images]


def test_one_batch_item_past_its_budget_is_refused(monkeypatch):
    from studio.l3_interface_adapters.api import result_media

    api = source_api([1000.0])
    first, png = finished_image(api)
    second, _ = finished_image(api)
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(base64.b64decode(png)) * 2 - 1)
    items = [{"prompt": "a"}, {"prompt": "b", "pictures": [{"result_id": first}, {"result_id": second}]}]

    with pytest.raises(InvalidJob, match="earlier results one video run reads add up to more than 64 MB"):
        api.resolve_sources({"kind": "video", "items": items})


def test_a_private_batch_item_records_no_references(monkeypatch):
    video = FakeVideoWithMedia(reviewed=True)

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    api = source_api([1000.0], reviewed=True)
    api._video = video
    image, _ = finished_image(api, owner=OWNER)
    payload = api.resolve_sources(
        {"kind": "video", "items": [{"prompt": "a", "pictures": [{"result_id": image}]}]}, OWNER
    )

    manifest = api.execute_operation(api.reserve(payload, owner=OWNER), payload)

    assert "references" not in manifest["items"][0] and image not in str(manifest)


def test_the_record_names_the_role_the_mode_gives_a_track():
    import base64

    api = source_api([1000.0])
    wav = base64.b64encode(b"RIFF\x24\x00\x00\x00WAVEfmt ").decode("ascii")

    operation = api.reserve({"kind": "video", "prompt": "a", "audio": {"name": "a.wav", "data": wav}})
    absent = source_api([1000.0]).reserve(
        {"kind": "video", "backend": "absent", "prompt": "a", "audio": {"name": "a.wav", "data": wav}}
    )

    assert operation["references"][0]["role"] == "drive"
    assert absent["references"][0]["role"] == ""


@pytest.mark.parametrize("owner", ["", OWNER])
def test_a_batch_item_is_read_with_the_same_key_rule(monkeypatch, owner):
    from studio.l1_entities.errors import OperationMissing

    video = FakeVideoWithMedia(reviewed=True)

    def run_batch(payloads, completed, started, cancelled):
        for index, payload in enumerate(payloads, 1):
            started(index, len(payloads))
            completed(index, video.run(payload))

    monkeypatch.setattr(video, "run_batch", run_batch)
    api = source_api([1000.0], reviewed=True)
    api._video = video
    body = {"kind": "video", "items": [{"prompt": "a"}, {"prompt": "b"}]}
    batch = api.reserve(body, owner=owner)
    api.execute_operation(batch, body)
    named = {"prompt": "c", "references": [{"kind": "video", "result_id": batch["id"], "item": 2}]}

    resolved = api.resolve_sources(named, owner)

    assert resolved["references"][0]["name"] == f"{batch['id']}.mp4"
    if owner:
        with pytest.raises(OperationMissing, match="expired or does not exist"):
            api.resolve_sources(named, "b" * 64)


@pytest.mark.parametrize(
    "forged",
    [
        {"pictures": [{"result_id": "someone-elses"}]},
        {"pictures": [{}]},
        {"pictures": []},
        {"pictures": 5},
        "junk",
    ],
)
def test_a_body_of_any_kind_loses_the_origins_a_client_sent(forged):
    """A page route runs a body as a video whatever kind it names, so the resolver strips the
    origins on every branch: a forged one never reaches the record, and a malformed one never
    breaks the reservation."""
    api = source_api([1000.0])
    _, png = finished_image(api)
    body = {"kind": "image", "prompt": "a", "pictures": [{"name": "a.png", "image": png}], "_reference_origins": forged}

    payload = api.resolve_sources(body)
    operation = api.reserve({**payload, "kind": "video"})

    assert "_reference_origins" not in payload
    assert operation["references"][0]["origin"] == "upload"
    assert "someone-elses" not in str(operation)


def test_items_past_the_batch_limit_lose_their_origins_too():
    api = source_api([1000.0])
    forged = {"prompt": "a", "_reference_origins": {"pictures": [{}]}}

    payload = api.resolve_sources({"kind": "image", "items": [forged, "x"], "_reference_origins": {}})
    many = api.resolve_sources({"items": [forged] * 17})

    assert payload == {"kind": "image", "items": [{"prompt": "a"}, "x"]}
    assert many["items"] == [{"prompt": "a"}] * 17


def test_a_result_reference_is_decoded_at_run_like_sent_bytes():
    """The resolver puts a named result's bytes in the run body before the reservation, so the
    Run's check on decoded media reads the result itself, as it reads an upload."""
    import base64
    from unittest.mock import Mock

    class Recording(DecodingVideo):
        def __init__(self):
            super().__init__()
            self.decoded = []

        def media_facts(self, payload):
            self.decoded.append(payload)
            return super().media_facts(payload)

    admission = Mock()
    admission.coverage.return_value = None
    video = Recording()
    api = api_for(FakeController(), video, resource_admission=admission)
    drawn = {"kind": "video", "prompt": "clip", "width": 512, "height": 288, "num_frames": 73, "frame_rate": 24}
    clip = api.reserve(drawn)["id"]
    api.execute_operation(api._operations.get(clip), drawn)
    image, png = finished_image(api)
    video.decoded.clear()
    scored = api.resolve_sources({"kind": "video", "mode": "video_to_audio", "source": {"result_id": clip}})
    api.execute_operation(api.reserve(scored), scored)
    drawn_from = api.resolve_sources({**drawn, "prompt": "b", "pictures": [{"result_id": image}]})
    api.execute_operation(api.reserve(drawn_from), drawn_from)

    source, pictures = video.decoded
    assert source["source"] == {"name": f"{clip}.mp4", "data": base64.b64encode(b"mp4").decode("ascii")}
    assert pictures["pictures"] == [{"name": f"{image}.png", "image": png}]
    assert "result_id" not in str([source["source"], pictures["pictures"]])
    [checked] = [call.args[0] for call in admission.check.call_args_list]
    assert checked["source_width"] == 1920


@pytest.mark.parametrize(("step", "total"), [(16, 0), (1, 1), (2, 8)])
def test_music_batch_keeps_the_current_stage_counters(step, total):
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.music_controller import MusicController
    from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities

    catalog = Mock()
    catalog.active_id.return_value = "yue_2"
    catalog.visible_ids.return_value = ["yue_2"]
    catalog.get.return_value.capabilities.return_value = yue2_capabilities()
    state = RunProgress(kind="music", running=True, stage="running", step=step, total=total)
    api = api_for(FakeController(state=state), music=MusicController(Mock(), catalog, Mock()))
    operation = api.reserve({"kind": "music", "style": "piano", "lyrics": "la", "items": [{"seed": 1}, {"seed": 2}]})
    api._operations.batch_started(operation["id"], 2, 2)
    result = api.operation(operation["id"])
    assert (result["batch_index"], result["batch_total"]) == (2, 2)
    assert (result["progress"]["step"], result["progress"]["total"]) == (step, total)
