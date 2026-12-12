import threading
from dataclasses import replace

import pytest

from studio.l1_entities.errors import (
    BackendBusy,
    BackendChanged,
    Cancelled,
    InvalidJob,
    MissingPrompt,
    ReferenceExpired,
    RejectedInput,
    UnsupportedMode,
)
from studio.l1_entities.image_job import ReferenceImage
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.run_image_use_case import RunImageRequest, RunImageUseCase
from studio.l3_interface_adapters.gateways.in_memory.backend_catalog_gateway import InMemoryBackendCatalogGateway
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
    InMemoryModelResidencyGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
from studio.l3_interface_adapters.gateways.in_memory.reference_store_gateway import InMemoryReferenceStoreGateway
from tests.support.fakes import FakeBackendGateway, FakeModelResidencyGateway, FakeVideoBackendGateway

PHOTO = ReferenceImage(png=b"ref", width=4, height=3)
SECOND = ReferenceImage(png=b"ref2", width=4, height=3)


BASE = RunImageRequest(
    mode="generate", prompt=" a red apple ", seed="42", options={"steps": "2"}, references=(), reference_token=""
)


def request(**overrides):
    return replace(BASE, **overrides)


@pytest.mark.parametrize("stage", ["single", "batch", "prepare"])
def test_failed_image_runtime_loses_only_its_own_residency(stage, monkeypatch):
    backend = FakeBackendGateway(fail_with=RuntimeError("engine failed"))
    retained = FakeVideoBackendGateway()
    residency = InMemoryModelResidencyGateway(
        {"fake": backend, "video-fake": retained},
        policy="boundary",
        boundary_gib=50,
        footprints={"fake": 10, "video-fake": 10},
        credits={"fake": 10, "video-fake": 10},
    )
    residency.claim("video-fake")
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, "fake", ("fake",))
    run = RunImageUseCase(catalog, InMemoryProgressGateway(), InMemoryReferenceStoreGateway(), residency=residency)

    def fail_preparation(*args):
        raise RuntimeError("engine failed")

    if stage == "prepare":
        monkeypatch.setattr(backend, "prepare_batch", fail_preparation)

    with pytest.raises(RuntimeError, match="engine failed"):
        if stage != "single":
            run.execute_batch([request()], lambda *args: None, lambda *args: None, lambda: False)
        else:
            run.execute(request())

    assert residency.resident_ids() == ("video-fake",)
    assert residency.resident_gib("fake") == 0
    assert retained.releases == 0
    assert backend.events == ["release"]


@pytest.fixture
def studio():
    backend = FakeBackendGateway()
    progress = InMemoryProgressGateway()
    store = InMemoryReferenceStoreGateway()
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, default_id="fake", visible_ids=("fake",))
    clock = iter(range(100, 200, 5))
    use_case = RunImageUseCase(
        catalog,
        progress,
        store,
        seed_source=lambda: 7,
        clock=lambda: next(clock),
        residency=FakeModelResidencyGateway(),
    )
    return use_case, backend, progress, store


def test_one_image(studio):
    use_case, backend, progress, _ = studio
    response = use_case.execute(request())
    assert response.image.seed == 42 and response.image.steps == 2
    assert response.position == "1 image" and response.next_run is None
    assert response.prompt == "a red apple" and response.elapsed == 5
    job = backend.jobs[0]
    assert job.prompt == "a red apple" and job.options == {"steps": 2, "guidance": 1.0}
    assert progress.snapshot().running is False


def test_an_image_run_releases_an_inactive_video_model():
    image = FakeBackendGateway()
    video = FakeVideoBackendGateway()
    residency = InMemoryModelResidencyGateway({"fake": image, "video-fake": video})
    residency.claim("video-fake")
    catalog = InMemoryBackendCatalogGateway({"fake": image}, "fake", ("fake",))
    run = RunImageUseCase(
        catalog,
        InMemoryProgressGateway(),
        InMemoryReferenceStoreGateway(),
        residency=residency,
    )

    run.execute(request())

    assert video.releases == 1
    assert residency.active_id() == "fake"


def test_a_blank_seed_is_drawn(studio):
    use_case, backend, _, _ = studio
    use_case.execute(request(seed=""))
    assert backend.jobs[0].seed == 7


def test_a_bad_seed_is_refused(studio):
    use_case, _, _, _ = studio
    with pytest.raises(InvalidJob, match="seed must be a whole number"):
        use_case.execute(request(seed="4.2"))


def test_a_seed_above_two_to_the_fifty_third_keeps_every_digit(studio):
    """The API also takes the digits as a string, so a client whose numbers lose precision
    after 2^53 can name the seed exactly. The job must carry that whole number."""
    use_case, backend, _, _ = studio
    use_case.execute(request(seed="9007199254740993"))
    assert backend.jobs[0].seed == 9007199254740993


def test_a_batch_walks_the_seed(studio):
    use_case, _, _, _ = studio
    response = use_case.execute(request(total=3, options={"steps": "2", "guidance": "2", "cfg": "9"}))
    nxt = response.next_run
    assert response.position == "1 of 3"
    assert (nxt.seed, nxt.index, nxt.total, nxt.reference_token) == (43, 2, 3, "")
    assert nxt.options == {"steps": "2", "guidance": "2"} and nxt.prompt == "a red apple"


def test_references_live_for_the_batch(studio):
    use_case, backend, _, store = studio
    first = use_case.execute(request(references=(PHOTO,), total=2))
    token = first.next_run.reference_token
    assert store.get(token) == (PHOTO,)
    last = use_case.execute(request(reference_token=token, total=2, index=2))
    assert backend.jobs[1].references == (PHOTO,)
    assert last.next_run is None and store.get(token) is None


def test_an_expired_reference_is_named(studio):
    use_case, _, _, _ = studio
    with pytest.raises(ReferenceExpired):
        use_case.execute(request(reference_token="gone", total=2, index=2))


def test_the_mode_bounds_the_references(studio):
    use_case, _, _, _ = studio
    with pytest.raises(InvalidJob, match="Edit needs at least 1 reference image"):
        use_case.execute(request(mode="edit"))


def test_an_unknown_mode_is_refused(studio):
    use_case, _, _, _ = studio
    with pytest.raises(UnsupportedMode):
        use_case.execute(request(mode="control"))


def test_the_batch_size_is_capped(studio):
    use_case, _, _, _ = studio
    with pytest.raises(InvalidJob, match="count must be between 1 and 4"):
        use_case.execute(request(total=5))


def test_a_missing_prompt_uses_the_mode_wording(studio):
    use_case, _, _, _ = studio
    with pytest.raises(MissingPrompt, match=r"An edit instruction is required\."):
        use_case.execute(request(mode="edit", prompt="  ", references=(PHOTO,)))


def test_a_cancel_between_images_stops_the_batch(studio):
    use_case, backend, progress, store = studio
    first = use_case.execute(request(references=(PHOTO,), total=2))
    progress.request_cancel()
    with pytest.raises(Cancelled, match="stopped before this image started"):
        use_case.execute(request(reference_token=first.next_run.reference_token, total=2, index=2))
    assert len(backend.jobs) == 1
    assert store.get(first.next_run.reference_token) is None
    assert progress.cancel_requested() is False


def test_a_fresh_batch_clears_a_stale_cancel(studio):
    use_case, backend, progress, _ = studio
    progress.request_cancel()
    use_case.execute(request())
    assert len(backend.jobs) == 1


def test_a_cancel_mid_run_stops_at_the_step(studio):
    use_case, backend, progress, store = studio
    backend.stop_check = lambda step: step == 2 and progress.request_cancel()
    with pytest.raises(Cancelled, match="stopped at step 2"):
        use_case.execute(request(references=(PHOTO,), total=2))
    assert store.images == {}
    assert progress.snapshot().running is False and progress.cancel_requested() is False


@pytest.mark.parametrize("worker_stops", [False, True])
def test_cancel_keeps_only_a_live_image_model(worker_stops, monkeypatch):
    backend = FakeBackendGateway()
    progress = InMemoryProgressGateway()
    retained = FakeVideoBackendGateway()
    residency = InMemoryModelResidencyGateway(
        {"fake": backend, "video-fake": retained},
        policy="boundary",
        boundary_gib=50,
        footprints={"fake": 10, "video-fake": 10},
        credits={"fake": 10, "video-fake": 10},
    )
    residency.claim("video-fake")
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, "fake", ("fake",))
    run = RunImageUseCase(catalog, progress, InMemoryReferenceStoreGateway(), residency=residency)
    monkeypatch.setattr(backend, "cancel_stops_worker", lambda: worker_stops, raising=False)
    backend.stop_check = lambda step: step == 2 and progress.request_cancel()

    with pytest.raises(Cancelled):
        run.execute(request())

    assert residency.resident_gib("fake") == (0 if worker_stops else 10)
    assert residency.resident_gib("video-fake") == 10
    assert retained.releases == 0


def test_a_failed_run_ends_the_batch(studio):
    use_case, backend, _, store = studio
    backend.fail_with = RuntimeError("out of memory")
    with pytest.raises(RuntimeError, match="out of memory"):
        use_case.execute(request(references=(PHOTO,), total=2))
    assert store.images == {}


def test_progress_shows_the_run(studio):
    use_case, backend, progress, _ = studio
    seen = []
    backend.stop_check = lambda step: seen.append(progress.snapshot())
    use_case.execute(request(total=3, index=2, options={"steps": "2"}))
    assert seen[0].running and seen[0].label == "2 of 3" and seen[0].stage == "preparing"
    assert (seen[1].stage, seen[1].step, seen[1].total) == ("running", 1, 2)


def test_a_cancel_after_the_last_step_still_stops_the_next_image(studio):
    use_case, backend, progress, _ = studio
    engine_run = backend.run

    def run_then_cancel(*args):
        result = engine_run(*args)
        progress.request_cancel()  # lands after the engine's last look at the flag
        return result

    backend.run = run_then_cancel
    first = use_case.execute(request(total=2))
    backend.run = engine_run
    with pytest.raises(Cancelled, match="stopped before this image started"):
        use_case.execute(request(**_chained(first)))
    assert len(backend.jobs) == 1


def test_a_chained_request_checks_the_references(studio):
    use_case, _, _, store = studio
    token = store.add((PHOTO, PHOTO))
    with pytest.raises(InvalidJob):
        use_case.execute(request(reference_token=token, total=2, index=2))


def test_a_batch_stops_when_the_model_changed(studio):
    use_case, backend, _, _ = studio
    with pytest.raises(BackendChanged):
        use_case.execute(request(backend="other"))
    assert backend.jobs == []


def test_the_next_request_names_the_backend(studio):
    use_case, _, _, _ = studio
    assert use_case.execute(request(total=2)).next_run.backend == "fake"


def _chained(response):
    step = response.next_run
    return {
        "seed": str(step.seed),
        "total": step.total,
        "index": step.index,
        "reference_token": step.reference_token,
        "backend": step.backend,
    }


def test_a_second_run_is_refused_while_one_is_in_flight():
    """Another tab's run fails at once. Queued, it would show the first run's
    progress, and its Cancel would stop the first run."""
    backend = FakeBackendGateway()
    progress = InMemoryProgressGateway()
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, default_id="fake", visible_ids=("fake",))
    engine_lock = threading.Lock()
    use_case = RunImageUseCase(
        catalog,
        progress,
        InMemoryReferenceStoreGateway(),
        engine_lock=engine_lock,
        residency=FakeModelResidencyGateway(),
    )
    progress.request_cancel()  # the first run's own cancel, which the refused run must not clear
    with engine_lock, pytest.raises(BackendBusy, match="another tab"):
        use_case.execute(request())
    assert backend.jobs == []
    assert progress.cancel_requested()


class RecordingRewriter(PromptRewriterGateway):
    """A rewriter that writes its release into the test's log, so the order with
    the engine is visible in one place."""

    def __init__(self, log: list[str]):
        self._log = log

    def modes(self):
        return ("generate",)

    def rewrite(self, prompt, mode, references, on_writing, should_stop):
        raise AssertionError("a run never rewrites")

    def release(self):
        self._log.append("rewriter release")


def test_the_rewriter_is_freed_before_the_engine_runs():
    # The rewriter is a second model and does not fit beside an image engine on a
    # 64 GB machine, so the run frees it before the engine takes the GPU. The
    # engine's own release is 3.8s for mflux, which the next load pays back.
    log: list[str] = []
    backend = FakeBackendGateway()
    backend.stop_check = lambda step: log.append(f"engine step {step}")
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, default_id="fake", visible_ids=("fake",))
    use_case = RunImageUseCase(
        catalog,
        InMemoryProgressGateway(),
        InMemoryReferenceStoreGateway(),
        rewriter=RecordingRewriter(log),
        residency=FakeModelResidencyGateway(),
    )
    use_case.execute(request(options={"steps": "1"}))
    assert log == ["rewriter release", "engine step 1"]


def next_of(use_case, previous, **overrides):
    """The next request of a batch, built the way the page builds it from the chain."""
    nxt = previous.next_run
    return use_case.execute(
        request(
            mode=nxt.mode,
            prompt=nxt.prompt,
            seed=str(nxt.seed),
            options=nxt.options,
            references=(),
            reference_token=nxt.reference_token,
            total=nxt.total,
            index=nxt.index,
            each_reference=nxt.each_reference,
            **overrides,
        )
    )


def test_several_references_make_one_picture_by_default(studio):
    """Two images and no flag is the composed edit: one run, both images, one result, and no
    single reference for the page to line that result up with."""
    use_case, backend, _, _ = studio
    response = use_case.execute(request(mode="edit", prompt="a pear", references=(PHOTO, SECOND)))
    assert [job.references for job in backend.jobs] == [(PHOTO, SECOND)]
    assert response.reference == -1


def test_a_batch_may_edit_one_reference_at_a_time(studio):
    """The other meaning of several images: the chain walks them in turn, so the same prompt
    gives every image its own result and each run holds exactly one of them."""
    use_case, backend, _, _ = studio
    first = use_case.execute(
        request(mode="edit", prompt="make it night", references=(PHOTO, SECOND), total=4, each_reference=True)
    )
    assert [job.references for job in backend.jobs] == [(PHOTO,)]
    second = next_of(use_case, first)
    third = next_of(use_case, second)
    fourth = next_of(use_case, third)
    assert [job.references for job in backend.jobs] == [(PHOTO,), (SECOND,), (PHOTO,), (SECOND,)]
    assert [first.reference, second.reference, third.reference, fourth.reference] == [0, 1, 0, 1]
    assert [first.position, fourth.position] == ["1 of 4", "4 of 4"] and fourth.next_run is None


def test_the_count_is_per_reference_when_each_image_is_edited(studio):
    """A reference keeps its place however many images it was asked for, so the mode's own
    bound multiplies with the references: four images each over two is eight, and nine is not.
    Composed, the bound stays what it was, which is four."""
    use_case, backend, _, _ = studio
    use_case.execute(request(mode="edit", prompt="x", references=(PHOTO, SECOND), total=8, each_reference=True))
    assert len(backend.jobs) == 1
    with pytest.raises(InvalidJob, match="count must be between 1 and 8"):
        use_case.execute(request(mode="edit", prompt="x", references=(PHOTO, SECOND), total=9, each_reference=True))
    with pytest.raises(InvalidJob, match="count must be between 1 and 4"):
        use_case.execute(request(mode="edit", prompt="x", references=(PHOTO, SECOND), total=5))


def test_the_mode_decides_whether_each_reference_is_its_own_image():
    """The page asks and the mode declares. Where the declaration is absent, every reference
    goes to one run, which is the behaviour the mode was built for."""
    declared = RunImageUseCase._one_reference(request(mode="edit", each_reference=True), (PHOTO, SECOND), True)
    composed = RunImageUseCase._one_reference(request(mode="edit", each_reference=True), (PHOTO, SECOND), False)
    assert declared == ((PHOTO,), 0)
    assert composed == ((PHOTO, SECOND), -1)


def test_a_mask_is_not_a_member_of_the_batch(studio):
    """The page appends the region mask last, and a mask is one more image of the run that
    carries it. Walking it as a reference would drop it from the first run and edit the mask
    itself in the second, so a request that says one rides keeps the single-image meaning."""
    use_case, backend, _, _ = studio
    mask = ReferenceImage(png=b"mask", width=4, height=3)
    response = use_case.execute(
        request(
            mode="edit",
            prompt="a stone wall in the area marked in <image2>",
            references=(PHOTO, mask),
            total=2,
            each_reference=True,
            mask=True,
        )
    )
    assert [job.references for job in backend.jobs] == [(PHOTO, mask)]
    assert response.reference == -1


def test_the_marker_for_a_mask_travels_the_chain(studio):
    """The second request of a masked batch re-posts what it needs, and which of the images is
    the mask is one of those things. Without it the chain would walk the mask after all."""
    use_case, _, _, _ = studio
    mask = ReferenceImage(png=b"mask", width=4, height=3)
    first = use_case.execute(
        request(mode="edit", prompt="x", references=(PHOTO, mask), total=2, each_reference=True, mask=True)
    )
    assert first.next_run.mask is True and first.next_run.each_reference is True


def test_native_batch_holds_one_lock_and_retains_varied_results(studio):
    use_case, backend, _, _ = studio
    events = []

    def completed(index, response):
        assert use_case._engine_lock.locked()
        events.append((index, response.prompt))

    responses = use_case.execute_batch(
        [request(), request(prompt="a blue cup", seed="43")],
        completed,
        lambda index, total: events.append((index, total)),
        lambda: False,
    )
    assert events == [(1, 2), (1, "a red apple"), (2, 2), (2, "a blue cup")]
    assert [response.image.seed for response in responses] == [42, 43]
    assert [response.next_run for response in responses] == [None, None]
    assert [response.position for response in responses] == ["1 of 2", "2 of 2"]
    assert not use_case._engine_lock.locked()
    assert len(backend.jobs) == 2


def test_each_image_of_a_native_batch_records_the_loras_it_ran_with(studio):
    from studio.l1_entities.lora import LoraUse

    use_case, backend, _, _ = studio
    offer_loras(backend)
    responses = use_case.execute_batch(
        # One mode takes one LoRA set, so the second image is an edit: each image keeps its own.
        [request(options={"loras": '[{"id": "example_warm"}]'}), request(mode="edit", references=(PHOTO,))],
        lambda *_: None,
        lambda *_: None,
        lambda: False,
    )

    assert [response.loras for response in responses] == [(LoraUse("example_warm", 0.8),), ()]


def test_native_batch_validates_every_job_before_any_engine_work(studio):
    use_case, backend, _, _ = studio
    with pytest.raises(MissingPrompt):
        use_case.execute_batch([request(), request(prompt=" ")], lambda *_: None, lambda *_: None, lambda: False)
    assert backend.jobs == []
    assert not use_case._engine_lock.locked()


def test_native_batch_keeps_partial_results_after_cancel(studio):
    use_case, backend, _, _ = studio
    completed = []
    with pytest.raises(Cancelled):
        use_case.execute_batch(
            [request(), request()], lambda *values: completed.append(values), lambda *_: None, lambda: bool(completed)
        )
    assert len(completed) == 1
    assert len(backend.jobs) == 1
    assert not use_case._engine_lock.locked()


@pytest.mark.parametrize(
    "changes", [dict(total=2), dict(index=2), dict(reference_token="old"), dict(each_reference=True)]
)
def test_native_batch_refuses_legacy_chain_fields(studio, changes):
    use_case, backend, _, _ = studio
    with pytest.raises(InvalidJob, match="one image"):
        use_case.execute_batch([request(**changes)], lambda *_: None, lambda *_: None, lambda: False)
    assert not backend.jobs


def test_native_batch_refuses_a_busy_engine(studio):
    use_case, _, _, _ = studio
    use_case._engine_lock.acquire()
    with pytest.raises(BackendBusy):
        use_case.execute_batch([request()], lambda *_: None, lambda *_: None, lambda: False)
    use_case._engine_lock.release()


def test_native_batch_rejects_a_changed_backend(studio):
    use_case, backend, _, _ = studio
    with pytest.raises(BackendChanged):
        use_case.execute_batch([request(backend="other")], lambda *_: None, lambda *_: None, lambda: False)
    assert backend.jobs == []


def test_native_batch_prepares_all_jobs_before_the_first_image(studio):
    from unittest.mock import Mock

    use_case, backend, _, _ = studio
    backend.prepare_batch = Mock(side_effect=lambda jobs, stop: (assert_unstarted(backend), stop()))
    use_case.execute_batch([request(seed=""), request(prompt="dog")], lambda *_: None, lambda *_: None, lambda: False)
    prepared, stop = backend.prepare_batch.call_args.args
    assert prepared == backend.jobs
    assert prepared[0].seed == 7
    assert stop() is False


def assert_unstarted(backend):
    assert backend.jobs == []


def test_native_batch_converts_prepare_failure_after_cancel_to_cancelled(studio):
    use_case, backend, progress, _ = studio

    def prepare(jobs, stop):
        progress.request_cancel()
        raise RuntimeError("encoder interrupted")

    backend.prepare_batch = prepare
    with pytest.raises(Cancelled):
        use_case.execute_batch([request()], lambda *_: None, lambda *_: None, lambda: False)
    assert not use_case._engine_lock.locked()


def test_native_batch_refuses_an_empty_request(studio):
    use_case, backend, _, _ = studio
    with pytest.raises(InvalidJob, match="at least one"):
        use_case.execute_batch([], lambda *_: None, lambda *_: None, lambda: False)
    assert backend.jobs == []


def test_native_batch_passes_external_cancel_into_the_engine(studio):
    use_case, backend, _, _ = studio
    stopped = []
    with pytest.raises(Cancelled):
        use_case.execute_batch([request()], lambda *_: None, lambda *_: stopped.append(True), lambda: bool(stopped))
    assert len(backend.jobs) == 1


def test_native_batch_frees_the_rewriter_before_preparation(studio):
    use_case, _, _, _ = studio
    events = []
    use_case._rewriter = RecordingRewriter(events)
    use_case.execute_batch([request()], lambda *_: None, lambda *_: None, lambda: False)
    assert events[0] == "rewriter release"


def test_native_batch_reports_engine_failure_after_external_cancel_as_cancelled(studio):
    use_case, backend, _, _ = studio
    stopped = []

    def run(*arguments):
        stopped.append(True)
        raise RuntimeError("engine interrupted")

    backend.run = run
    with pytest.raises(Cancelled):
        use_case.execute_batch([request()], lambda *_: None, lambda *_: None, lambda: bool(stopped))


def test_native_batch_drops_stale_cancel_before_validation(studio):
    use_case, _, progress, _ = studio
    progress.request_cancel()
    with pytest.raises(MissingPrompt):
        use_case.execute_batch([request(prompt=" ")], lambda *_: None, lambda *_: None, lambda: False)


def test_native_batch_publishes_fresh_item_progress_before_the_start_callback(studio):
    use_case, _, progress, _ = studio
    snapshots = []

    def started(index, total):
        state = progress.snapshot()
        snapshots.append((state.running, state.stage, state.step, state.total, state.label))

    use_case.execute_batch([request(), request()], lambda *_: None, started, lambda: False)
    assert snapshots == [(True, "preparing", 0, 0, "1 of 2"), (True, "preparing", 0, 0, "2 of 2")]


def test_a_cancel_at_the_item_start_survives_the_progress_reset(studio):
    use_case, backend, progress, _ = studio

    def started(index, total):
        if index == 2:
            progress.request_cancel()

    with pytest.raises(Cancelled):
        use_case.execute_batch([request(), request()], lambda *_: None, started, lambda: False)
    assert len(backend.jobs) == 1


def offer_loras(backend):
    from studio.l1_entities.lora import Lora

    generate = replace(
        backend.caps.modes[0],
        loras=(Lora("example_warm", "Warm", strength=0.8), Lora("example_grain", "Grain", trigger="film grain")),
        max_loras=2,
    )
    backend.caps = replace(backend.caps, modes=(generate, *backend.caps.modes[1:]))


def test_a_lora_pick_reaches_the_job_with_its_trigger_words(studio):
    from studio.l1_entities.lora import LoraUse

    use_case, backend, _, _ = studio
    offer_loras(backend)
    loras = '[{"id": "example_grain", "strength": 0.6}, {"id": "example_warm"}]'
    response = use_case.execute(request(options={"steps": "2", "loras": loras}))

    job = backend.jobs[0]
    assert job.loras == (LoraUse("example_grain", 0.6), LoraUse("example_warm", 0.8))
    assert job.prompt == "a red apple, film grain"
    assert job.options == {"steps": 2, "guidance": 1.0}
    # The page finds the result's run by the words it sent, so the triggers stay in the job.
    assert response.prompt == "a red apple"
    # The result records what ran: the pick that named no strength got the LoRA's own.
    assert response.loras == job.loras


def test_a_blank_prompt_with_a_lora_is_still_refused(studio):
    use_case, backend, _, _ = studio
    offer_loras(backend)
    with pytest.raises(MissingPrompt):
        use_case.execute(request(prompt=" ", options={"loras": '[{"id": "example_grain"}]'}))


def test_a_mode_with_no_loras_refuses_a_pick(studio):
    use_case, backend, _, _ = studio
    with pytest.raises(InvalidJob, match="offers no LoRAs"):
        use_case.execute(request(options={"loras": '[{"id": "example_warm"}]'}))
    assert backend.jobs == []


def test_each_image_of_a_batch_takes_the_same_loras(studio):
    use_case, backend, _, _ = studio
    offer_loras(backend)
    loras = '[{"id": "example_grain"}]'
    first = use_case.execute(request(total=2, options={"steps": "1", "loras": loras}))

    assert first.next_run.options == {"steps": "1", "loras": loras}
    assert first.next_run.prompt == "a red apple"
    second = next_of(use_case, first)
    assert second.prompt == "a red apple"
    assert [job.loras for job in backend.jobs] == [backend.jobs[0].loras] * 2
    assert [job.prompt for job in backend.jobs] == ["a red apple, film grain"] * 2


def test_a_batch_of_a_mode_with_no_loras_drops_a_stray_field(studio):
    use_case, _, _, _ = studio
    response = use_case.execute(request(total=2, options={"steps": "1", "loras": ""}))
    assert response.next_run.options == {"steps": "1"}


def test_a_batch_refuses_two_lora_sets_in_one_mode_before_any_engine_work(studio):
    use_case, backend, _, _ = studio
    offer_loras(backend)
    warm = request(options={"loras": '[{"id": "example_warm"}]'})
    grain = request(options={"loras": '[{"id": "example_grain"}]'})

    # One set builds the model; a second set in the same mode would rebuild it for each image.
    with pytest.raises(InvalidJob, match="in one mode must use the same LoRAs"):
        use_case.execute_batch([warm, grain], lambda *_: None, lambda *_: None, lambda: False)
    assert backend.jobs == []
    assert not use_case._engine_lock.locked()


class KeepingResidency(FakeModelResidencyGateway):
    """A residency that keeps the rewriter, and so frees it itself when a claim needs room."""

    def holds(self, backend_id: str) -> bool:
        return backend_id == "fake:rewriter"


def test_a_rewriter_the_residency_keeps_is_left_to_the_claim():
    log: list[str] = []
    backend = FakeBackendGateway()
    backend.stop_check = lambda step: log.append(f"engine step {step}")
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, default_id="fake", visible_ids=("fake",))
    use_case = RunImageUseCase(
        catalog,
        InMemoryProgressGateway(),
        InMemoryReferenceStoreGateway(),
        rewriter=RecordingRewriter(log),
        residency=KeepingResidency(),
        rewriter_slots=("fake:rewriter",),
    )
    use_case.execute(request(options={"steps": "1"}))
    assert log == ["engine step 1"]


def test_a_native_batch_leaves_a_kept_rewriter_to_the_claim(studio):
    use_case, _, _, _ = studio
    events = []
    use_case._rewriter = RecordingRewriter(events)
    use_case._residency = KeepingResidency()
    use_case._rewriter_slots = ("fake:rewriter",)
    use_case.execute_batch([request()], lambda *_: None, lambda *_: None, lambda: False)
    assert "rewriter release" not in events


def test_continuation_references_are_read_from_the_memory_store(studio):
    use_case, _, _, store = studio
    token = store.add((PHOTO, SECOND))

    assert use_case.continuation_references(token) == (PHOTO, SECOND)
    with pytest.raises(ReferenceExpired):
        use_case.continuation_references("missing")


@pytest.mark.parametrize("stage", ["single", "batch", "prepare"])
@pytest.mark.parametrize(
    ("failure", "kept"), [(RejectedInput("unreadable picture"), True), (InvalidJob("no image"), False)]
)
def test_only_a_rejected_input_keeps_the_image_model_loaded(stage, failure, kept, monkeypatch):
    backend = FakeBackendGateway(fail_with=failure)
    residency = InMemoryModelResidencyGateway({"fake": backend})
    catalog = InMemoryBackendCatalogGateway({"fake": backend}, "fake", ("fake",))
    run = RunImageUseCase(catalog, InMemoryProgressGateway(), InMemoryReferenceStoreGateway(), residency=residency)

    def fail_preparation(*args):
        raise failure

    if stage == "prepare":
        monkeypatch.setattr(backend, "prepare_batch", fail_preparation)

    with pytest.raises(InvalidJob):
        if stage != "single":
            run.execute_batch([request()], lambda *args: None, lambda *args: None, lambda: False)
        else:
            run.execute(request())

    assert residency.resident_ids() == (("fake",) if kept else ())
    assert backend.events == ([] if kept else ["release"])
