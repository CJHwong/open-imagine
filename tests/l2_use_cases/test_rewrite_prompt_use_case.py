import threading

import pytest

from studio.l1_entities.capabilities import Capabilities, Choice, ModeSpec, ParamSpec
from studio.l1_entities.errors import BackendBusy, Cancelled, InsufficientMemory, InvalidJob, StudioError
from studio.l1_entities.image_job import ImageJob, ImageResult, ReferenceImage
from studio.l1_entities.prompt_rewrite import PromptRewrite
from studio.l2_use_cases.boundaries.backend_catalog_gateway import BackendCatalogGateway
from studio.l2_use_cases.boundaries.image_backend_gateway import ImageBackendGateway
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.boundaries.rewrite_progress_gateway import RewriteProgressGateway
from studio.l2_use_cases.rewrite_prompt_use_case import RewritePromptUseCase, RewriteRequest
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
    InMemoryModelResidencyGateway,
)

SIZE = ParamSpec(
    id="size",
    kind="choice",
    default="1152x768",
    choices=(
        Choice("1024x1024", "1024 x 1024"),
        Choice("1152x768", "1152 x 768 (3:2)"),
        Choice("768x1152", "768 x 1152 (2:3)"),
        Choice("match", "Match reference"),
    ),
)
RESOLUTION = ParamSpec(
    id="resolution",
    kind="choice",
    default="match",
    choices=(Choice("match", "Match the reference"), Choice("512", "about 512 x 512")),
)
STEPS = ParamSpec(id="steps", kind="number", default=20, minimum=1, maximum=50, integer=True)
# The generate form carries its number knobs beside the size list. Only a choice
# names a width and a height, so the shape reader has to skip the rest.
GENERATE = ModeSpec(id="generate", label="Generate", params=(STEPS, SIZE), max_references=1)
EDIT = ModeSpec(id="edit", label="Edit", params=(RESOLUTION,), min_references=1, max_references=10)
CAPS = Capabilities(backend_id="fake", name="Fake", badge="bf16", modes=(GENERATE, EDIT), max_batch=1)


class Catalog(BackendCatalogGateway):
    def __init__(self):
        self._backends = {"fake": Backend()}

    def get(self, backend_id):
        return self._backends[backend_id]

    def visible_ids(self):
        return ("fake",)

    def active_id(self):
        return "fake"

    def set_active(self, backend_id):
        pass


class Backend(ImageBackendGateway):
    def __init__(self):
        self.releases = 0

    def capabilities(self):
        return CAPS

    def load(self):
        pass

    def run(self, job: ImageJob, on_step, should_stop) -> ImageResult:
        raise AssertionError("a rewrite never runs the image engine")

    def release(self):
        self.releases += 1


class Progress(RewriteProgressGateway):
    """The rewrite's own state, with the cancel flag the page can raise.

    It records the phases rather than storing them: the page reads the state
    through the gateway, and what this use case owes the page is the order.
    """

    def __init__(self, cancelling: bool = False, cancel_when_writing: bool = False):
        self.cancelling = cancelling
        self.cancel_when_writing = cancel_when_writing
        self.stages: list[str] = []
        self.cleared = 0

    def begin(self):
        self.stages.append("preparing")

    def writing(self):
        self.stages.append("writing")
        # The page can only press Cancel once it has read this phase, so a cancel
        # that belongs to this rewrite arrives here rather than before it starts.
        if self.cancel_when_writing:
            self.cancelling = True

    def finish(self):
        self.stages.append("finished")

    def request_cancel(self):
        self.cancelling = True

    def cancel_requested(self):
        return self.cancelling

    def clear_cancel(self):
        self.cleared += 1
        self.cancelling = False

    def snapshot(self):
        raise AssertionError("the use case publishes the state, it does not read it")


class Rewriter(PromptRewriterGateway):
    def __init__(self, answer: PromptRewrite, modes=("generate", "edit"), fails: bool = False):
        self.answer = answer
        self._modes = modes
        self._fails = fails
        self.seen: tuple[str, str, tuple[ReferenceImage, ...]] | None = None
        self.releases = 0

    def modes(self):
        return self._modes

    def rewrite(self, prompt, mode, references, on_writing, should_stop):
        self.seen = (prompt, mode, references)
        # In the order a real adapter uses them: the phase once the weights are
        # resident, then the flag before each segment.
        on_writing()
        if self._fails:
            raise StudioError("the weights would not load")
        if should_stop():
            raise Cancelled("stopped while rewriting the prompt")
        return self.answer

    def release(self):
        self.releases += 1


def use_case(catalog, rewriter, progress=None, residency=None):
    if residency is None:
        residency = InMemoryModelResidencyGateway(
            {backend_id: catalog.get(backend_id) for backend_id in catalog.visible_ids()}
        )
        residency.claim(catalog.active_id())
    return RewritePromptUseCase(
        rewriter,
        catalog,
        progress if progress is not None else Progress(),
        clock=iter([10.0, 12.5]).__next__,
        engine_lock=threading.Lock(),
        residency=residency,
    )


def test_the_engines_are_freed_before_the_rewriter_runs():
    # The rewriter is a second model and does not fit beside an engine, so the
    # engines go first. Without this the edit pipeline is still resident when
    # 18.84 GB of rewriter asks for room.
    catalog = Catalog()
    use_case(catalog, Rewriter(PromptRewrite(prompt="longer"))).execute(RewriteRequest(prompt="a cat", mode="generate"))
    assert catalog.get("fake").releases == 1


def test_the_shape_the_rewriter_asked_for_becomes_a_declared_size():
    catalog = Catalog()
    response = use_case(catalog, Rewriter(PromptRewrite(prompt="longer", ratio="3:2"))).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert response.size == "1152x768"


def test_a_shape_this_mode_cannot_render_says_nothing():
    # 16:9 is a real shape and this mode has no size for it. Rendering a
    # different shape instead, without saying so, would be the wrong answer.
    catalog = Catalog()
    response = use_case(catalog, Rewriter(PromptRewrite(prompt="longer", ratio="16:9"))).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert response.size is None


def test_a_ratio_that_names_no_shape_says_nothing():
    # A malformed ratio has no shape to match. "3:0" carries no height to divide
    # by, and a size invented from it would render a shape nobody asked for.
    catalog = Catalog()
    response = use_case(catalog, Rewriter(PromptRewrite(prompt="longer", ratio="3:0"))).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert response.size is None


def test_a_video_rewrite_says_nothing_about_the_shape():
    # A video picks its shape from its own controls and its form has no size list,
    # so the generate rewriter's ratio is not looked up here: a size named now
    # would be an image size the video form never offered. The mode is the same
    # one an image generate rewrite uses, so only the workspace decides this.
    catalog = Catalog()
    response = use_case(catalog, Rewriter(PromptRewrite(prompt="longer", ratio="3:2"))).execute(
        RewriteRequest(prompt="a cat walking", mode="generate", workspace="video")
    )
    assert response.size is None


def test_a_mode_that_declares_no_size_says_nothing():
    # An edit mode sizes itself from the picture it is given, so it declares no
    # width and height at all. A ratio from the rewriter has nothing to match.
    catalog = Catalog()
    response = use_case(catalog, Rewriter(PromptRewrite(prompt="longer", ratio="1:1"))).execute(
        RewriteRequest(prompt="make it night", mode="edit")
    )
    assert response.size is None


def test_a_rewriter_that_follows_the_reference_sets_no_size():
    # An edit sizes itself from the picture it is given, and "match" is already
    # its default, so there is nothing for the rewrite to change.
    catalog = Catalog()
    rewriter = Rewriter(PromptRewrite(prompt="longer", ratio="", follow_reference=True))
    response = use_case(catalog, rewriter).execute(RewriteRequest(prompt="make it night", mode="edit"))
    assert response.size is None
    assert rewriter.seen is not None
    assert rewriter.seen[1] == "edit"


def test_the_elapsed_time_is_reported():
    catalog = Catalog()
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    response = use_case(catalog, rewriter).execute(RewriteRequest(prompt="a cat", mode="generate"))
    assert response.elapsed == 2.5 and rewriter.releases == 1


def test_an_empty_prompt_is_refused_before_anything_loads():
    catalog = Catalog()
    with pytest.raises(InvalidJob, match="Write something to rewrite first"):
        use_case(catalog, Rewriter(PromptRewrite(prompt="longer"))).execute(
            RewriteRequest(prompt="   ", mode="generate")
        )
    assert catalog.get("fake").releases == 0


def test_a_mode_the_rewriter_does_not_serve_is_refused():
    catalog = Catalog()
    rewriter = Rewriter(PromptRewrite(prompt="longer"), modes=("generate",))
    with pytest.raises(InvalidJob, match="rewrites no edit prompt"):
        use_case(catalog, rewriter).execute(RewriteRequest(prompt="a cat", mode="edit"))


def test_the_rewrite_publishes_the_phase_the_page_draws_its_button_from():
    # The page locks its button while a rewrite is preparing, which is when a cold
    # rewriter loads its weights, and offers Cancel once it writes. That order is
    # the whole contract between this use case and the button.
    progress = Progress()
    use_case(Catalog(), Rewriter(PromptRewrite(prompt="longer")), progress).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert progress.stages == ["preparing", "writing", "finished"]


def test_a_cancel_from_before_the_rewrite_is_dropped_rather_than_obeyed():
    # A cancel that arrived when nothing was in flight belongs to the job that is
    # over. A rewrite that starts must not be born cancelled, which is the same
    # rule the run's use case applies to its own flag.
    progress = Progress(cancelling=True)
    response = use_case(Catalog(), Rewriter(PromptRewrite(prompt="longer")), progress).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert progress.cleared == 1 and response.cancelled is False


def test_a_cancel_stops_the_rewrite_and_gives_the_rewriter_back():
    # The rewriter is the one model the two jobs do not share, so freeing it is what
    # the cancel is for. The next rewrite then pays the load again, which is the
    # trade this makes on purpose.
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    response = use_case(Catalog(), rewriter, Progress(cancel_when_writing=True)).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert response.cancelled is True and rewriter.releases == 1


def test_a_cancelled_rewrite_carries_no_words_and_no_shape():
    # The page keeps what the prompt box already holds, so the answer has nothing to
    # apply. A shape here would move the size menu for a rewrite nobody asked for.
    response = use_case(
        Catalog(), Rewriter(PromptRewrite(prompt="longer")), Progress(cancel_when_writing=True)
    ).execute(RewriteRequest(prompt="a cat", mode="generate"))
    assert (response.prompt, response.size) == ("a cat", None)


def test_a_rewriter_that_fails_leaves_no_rewrite_in_flight():
    # The state is what the page polls, so a failure that never finished it would
    # leave the button locked on a job that is already over.
    progress = Progress()
    with pytest.raises(StudioError, match="would not load"):
        use_case(Catalog(), Rewriter(PromptRewrite(prompt="longer"), fails=True), progress).execute(
            RewriteRequest(prompt="a cat", mode="generate")
        )
    assert progress.stages == ["preparing", "writing", "finished"]


def test_a_rewrite_does_not_queue_behind_an_image_run():
    catalog = Catalog()
    runner = use_case(catalog, Rewriter(PromptRewrite(prompt="longer")))
    runner._engine_lock.acquire()

    with pytest.raises(BackendBusy, match="busy with a run"):
        runner.execute(RewriteRequest(prompt="a cat", mode="generate"))

    assert runner._rewriter.releases == 0
    runner._engine_lock.release()


def test_a_rewrite_releases_its_lock_if_it_cannot_release_the_previous_model():
    class FailedResidency(ModelResidencyGateway):
        def select(self, backend_id):
            raise AssertionError("a rewrite does not select a generator")

        def claim(self, backend_id):
            raise AssertionError("a rewrite does not claim a generator")

        def resident_gib(self, backend_id):
            raise AssertionError("a rewrite does not release a generator")

        def release_active(self):
            raise AssertionError("a rewrite does not release a generator")

        def release_idle(self):
            raise AssertionError("a rewrite does not release a generator")

        def release(self):
            raise StudioError("old model did not release")

        def can_keep(self, backend_id):
            return False

        def admit(self, backend_id):
            raise AssertionError("a rewrite that cannot be kept admits nothing")

        def holds(self, backend_id):
            return False

        def free(self, backend_id):
            raise AssertionError("a rewrite that cannot be kept frees nothing by name")

    progress = Progress()
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    runner = use_case(Catalog(), rewriter, progress, FailedResidency())

    with pytest.raises(StudioError, match="old model did not release"):
        runner.execute(RewriteRequest(prompt="a cat", mode="generate"))

    assert progress.stages == [] and rewriter.releases == 1
    assert runner._engine_lock.acquire(blocking=False)
    runner._engine_lock.release()


def test_video_rewrite_uses_its_own_enhancer_and_releases_it():
    image = Rewriter(PromptRewrite(prompt="image words"))
    video = Rewriter(PromptRewrite(prompt="video motion"))
    runner = use_case(Catalog(), image, Progress())
    runner._video_rewriter = video
    result = runner.execute(RewriteRequest("A cup", "generate", workspace="video"))
    assert result.prompt == "video motion"
    assert image.releases == 0 and video.releases == 1
    image_runner = use_case(Catalog(), image, Progress())
    image_runner._video_rewriter = video
    assert image_runner.execute(RewriteRequest("A cup", "generate")).prompt == "image words"


class InsideRewriter(Rewriter):
    """A rewriter that runs inside a model the studio already holds, as LTX-2.5's enhancer
    runs inside its video child on CUDA."""

    def resident_in(self):
        return "fake"


class Residency(ModelResidencyGateway):
    def __init__(self):
        self.calls = []

    def resident_gib(self, backend_id):
        return 0.0

    def select(self, backend_id):
        self.calls.append(("select", backend_id))

    def claim(self, backend_id):
        self.calls.append(("claim", backend_id))
        return ()

    def release_active(self):
        self.calls.append(("release_active",))

    def release_idle(self):
        self.calls.append(("release_idle",))

    def release(self):
        self.calls.append(("release",))

    def can_keep(self, backend_id):
        return False

    def admit(self, backend_id):
        return False

    def holds(self, backend_id):
        return False

    def free(self, backend_id):
        pass


def test_a_rewriter_inside_a_model_claims_that_model_instead_of_freeing_it():
    # Freeing every model first would unload the 80 GB video child the enhancer lives in,
    # and the next clip would load it again.
    residency = Residency()
    use_case(Catalog(), InsideRewriter(PromptRewrite(prompt="longer")), residency=residency).execute(
        RewriteRequest(prompt="a cat", mode="generate", workspace="video")
    )
    assert residency.calls == [("claim", "fake")]


def test_a_second_model_still_frees_the_engines_first():
    residency = Residency()
    use_case(Catalog(), Rewriter(PromptRewrite(prompt="longer")), residency=residency).execute(
        RewriteRequest(prompt="a cat", mode="generate")
    )
    assert residency.calls == [("release",)]


def test_a_failed_rewrite_inside_a_model_frees_it_as_a_failed_run_does():
    residency = Residency()
    with pytest.raises(StudioError, match="would not load"):
        use_case(Catalog(), InsideRewriter(PromptRewrite(prompt="longer"), fails=True), residency=residency).execute(
            RewriteRequest(prompt="a cat", mode="generate")
        )
    assert residency.calls == [("claim", "fake"), ("release_active",)]


def test_a_cancelled_rewrite_inside_a_model_frees_it_because_the_cancel_stopped_its_child():
    residency = Residency()
    response = use_case(
        Catalog(), InsideRewriter(PromptRewrite(prompt="longer")), Progress(cancel_when_writing=True), residency
    ).execute(RewriteRequest(prompt="a cat", mode="generate"))
    assert response.cancelled is True
    assert residency.calls == [("claim", "fake"), ("release_active",)]


def test_a_rewriter_is_a_second_model_unless_it_says_otherwise():
    assert Rewriter(PromptRewrite(prompt="longer")).resident_in() is None


def test_a_rewriter_that_cannot_name_its_model_gives_the_lock_back():
    class Broken(Rewriter):
        def resident_in(self):
            raise StudioError("no host")

    runner = use_case(Catalog(), Broken(PromptRewrite(prompt="longer")), residency=Residency())
    with pytest.raises(StudioError, match="no host"):
        runner.execute(RewriteRequest(prompt="a cat", mode="generate"))
    assert runner._engine_lock.acquire(blocking=False)


class Pen(ModelLifecycleGateway):
    """The rewriter's place in the residency: releasing it releases the rewriter."""

    def __init__(self, rewriter):
        self.rewriter = rewriter

    def load(self):
        pass

    def release(self):
        self.rewriter.release()


def keeping_case(rewriter, *, pen_gib=20.0, boundary_gib=50.0, free_gib=100.0):
    catalog = Catalog()
    residency = InMemoryModelResidencyGateway(
        {"fake": catalog.get("fake"), "fake:rewriter": Pen(rewriter)},
        policy="boundary",
        boundary_gib=boundary_gib,
        footprints={"fake": 25.0, "fake:rewriter": pen_gib},
        expendable=("fake:rewriter",),
        free_gib=lambda: free_gib,
    )
    residency.claim("fake")
    case = RewritePromptUseCase(
        rewriter,
        catalog,
        Progress(),
        clock=iter([10.0, 12.5]).__next__,
        engine_lock=threading.Lock(),
        residency=residency,
        rewriter_slot=lambda workspace: "fake:rewriter" if workspace == "image" else None,
    )
    return case, catalog, residency


def test_a_kept_rewriter_runs_beside_the_image_model_and_stays():
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    case, catalog, residency = keeping_case(rewriter)

    assert case.execute(RewriteRequest(prompt="a cat", mode="generate")).prompt == "longer"

    assert catalog.get("fake").releases == 0
    assert rewriter.releases == 0
    assert residency.resident_ids() == ("fake", "fake:rewriter")


def test_a_rewriter_that_does_not_fit_is_refused_and_frees_nothing():
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    case, catalog, residency = keeping_case(rewriter, pen_gib=30.0)

    with pytest.raises(InsufficientMemory, match="Release memory"):
        case.execute(RewriteRequest(prompt="a cat", mode="generate"))

    assert rewriter.seen is None and rewriter.releases == 0
    assert catalog.get("fake").releases == 0
    assert residency.resident_ids() == ("fake",)
    assert case._engine_lock.acquire(blocking=False)


@pytest.mark.parametrize("failing", ["fails", "cancel"])
def test_a_kept_rewriter_that_fails_or_stops_is_freed(failing):
    rewriter = Rewriter(PromptRewrite(prompt="longer"), fails=failing == "fails")
    case, catalog, residency = keeping_case(rewriter)
    case._progress = Progress(cancel_when_writing=failing == "cancel")

    if failing == "fails":
        with pytest.raises(StudioError):
            case.execute(RewriteRequest(prompt="a cat", mode="generate"))
    else:
        assert case.execute(RewriteRequest(prompt="a cat", mode="generate")).cancelled

    assert rewriter.releases == 1
    assert residency.resident_ids() == ("fake",)
    assert catalog.get("fake").releases == 0


def test_a_workspace_with_no_slot_keeps_the_old_order():
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    case, catalog, residency = keeping_case(rewriter)

    case.execute(RewriteRequest(prompt="a cat", mode="generate", workspace="video"))

    assert catalog.get("fake").releases == 1
    assert rewriter.releases == 1
    assert residency.resident_ids() == ()


def test_a_policy_that_cannot_keep_the_rewriter_keeps_the_old_order():
    catalog = Catalog()
    rewriter = Rewriter(PromptRewrite(prompt="longer"))
    residency = InMemoryModelResidencyGateway({"fake": catalog.get("fake"), "fake:rewriter": Pen(rewriter)})
    residency.claim("fake")
    case = RewritePromptUseCase(
        rewriter,
        catalog,
        Progress(),
        clock=iter([10.0, 12.5]).__next__,
        engine_lock=threading.Lock(),
        residency=residency,
        rewriter_slot=lambda workspace: "fake:rewriter",
    )

    case.execute(RewriteRequest(prompt="a cat", mode="generate"))

    assert catalog.get("fake").releases == 1
    assert rewriter.releases == 1
