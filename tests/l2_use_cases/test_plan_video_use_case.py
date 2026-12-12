"""A video plan: the clip's settings and time, read from the model's capabilities alone."""

from dataclasses import replace

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.lora import Lora, LoraUse
from studio.l1_entities.video_capabilities import VideoAdapter, VideoEstimate, VideoMode
from studio.l2_use_cases.plan_video_use_case import PlanVideoRequest, PlanVideoUseCase
from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
    InMemoryVideoBackendCatalogGateway,
)
from tests.support.fakes import FakeVideoBackendGateway, fake_video_capabilities

MODEL = VideoEstimate(load=(10.0, 0.0), stage_1=(0.0, 0.0), stage_2=(0.0, 0.0), decode=(0.0, 0.0), fixed_seconds=50)
EFFECT = VideoAdapter(id="deblur", label="Deblur", hint="", mode="edit", file="deblur.safetensors")


def catalog_with(active="video-fake"):
    capabilities = replace(
        fake_video_capabilities(),
        modes=(VideoMode("generate", "Generate"), VideoMode("edit", "Edit", needs_clip=True)),
        adapters=(EFFECT,),
        loras=(Lora(id="motion", label="Motion"),),
        max_loras=1,
        estimate=MODEL,
    )
    backends = {
        "video-fake": FakeVideoBackendGateway(capabilities=capabilities),
        "video-other": FakeVideoBackendGateway("video-other", "Other video"),
        "video-hidden": FakeVideoBackendGateway("video-hidden"),
    }
    return InMemoryVideoBackendCatalogGateway(backends, active, ("video-fake", "video-other"))


def request(**fields):
    clip = PlanVideoRequest(backend="", mode="generate", width=960, height=544, num_frames=121, frame_rate=24)
    return replace(clip, **fields)


def test_a_generate_plan_holds_the_settings_the_loras_and_the_time():
    response = PlanVideoUseCase(catalog_with()).execute(
        request(enhance=False, fast_mode=True, loras=(LoraUse("motion", 1.0),))
    )

    assert response.backend == "video-fake"
    assert (response.mode, response.count) == ("generate", 1)
    assert response.effective_options == {
        "width": 960,
        "height": 544,
        "num_frames": 121,
        "frame_rate": 24,
        "enhance": False,
        "fast_mode": True,
        "include_audio": True,
    }
    assert response.loras == (LoraUse("motion", 1.0),)
    assert response.offers_loras is True
    assert response.estimate.basis == "provisional"
    assert response.estimate.total_seconds == 60.0


def test_an_edit_plan_names_its_effect_and_takes_the_effect_into_the_time():
    response = PlanVideoUseCase(catalog_with()).execute(request(mode="edit", adapter="deblur", adapter_strength=0.7))

    assert response.effective_options["adapter"] == "deblur"
    assert response.effective_options["adapter_strength"] == 0.7
    assert response.estimate.steps == 8


def test_a_model_without_constants_or_loras_says_so():
    response = PlanVideoUseCase(catalog_with()).execute(request(backend="video-other"))

    assert response.offers_loras is False
    assert response.estimate.basis == "unavailable"


def test_a_blank_backend_reads_the_active_model_and_leaves_it_active():
    catalog = catalog_with(active="video-other")

    backend_id, capabilities = PlanVideoUseCase(catalog).capabilities("")

    assert backend_id == "video-other"
    assert capabilities.backend_id == "video-other"
    assert catalog.active_id() == "video-other"


@pytest.mark.parametrize("backend_id", ["video-hidden", "video-missing"])
def test_a_model_that_is_not_offered_gets_no_plan(backend_id):
    with pytest.raises(InvalidJob, match=f"No video model is offered as {backend_id}"):
        PlanVideoUseCase(catalog_with()).capabilities(backend_id)


def test_a_plan_carries_the_load_and_the_first_run_cost_that_the_model_declares():
    from studio.l1_entities.estimate_stages import Stage

    catalog = catalog_with()
    backend = catalog.get("video-fake")
    compile_cost = (Stage("compile a new shape", 60.0),)
    backend._capabilities = replace(backend.capabilities(), load_seconds=40.0, may_add=compile_cost)

    estimate = PlanVideoUseCase(catalog).execute(request()).estimate

    assert (estimate.load_seconds, estimate.may_add) == (40.0, compile_cost)
    assert [stage.name for stage in estimate.stages] == ["fixed", "generation"]


def test_a_plan_with_unpriced_media_gives_no_seconds_and_names_them():
    plan = PlanVideoUseCase(catalog_with()).execute(request(unpriced=("Reference clips", "Source clip")))
    priced = PlanVideoUseCase(catalog_with()).execute(request())

    assert plan.estimate.basis == "unavailable"
    assert (plan.estimate.total_seconds, plan.estimate.setup_seconds, plan.estimate.per_item_seconds) == (
        None,
        None,
        None,
    )
    assert plan.estimate.stages == ()
    assert plan.estimate.excludes == (*priced.estimate.excludes, "Reference clips", "Source clip")


def drive_catalog(drive_first=False, **estimate):
    from studio.l1_entities.reference import AUDIO, PICTURE, ReferenceKind

    tracks = (
        ReferenceKind(AUDIO, 0, 1, role="reference", requires=(PICTURE,)),
        ReferenceKind(AUDIO, 0, 1, role="drive"),
    )
    mode = VideoMode(
        "generate",
        "Generate",
        references=(ReferenceKind(PICTURE, 0, 9), *(tracks[::-1] if drive_first else tracks)),
        default_audio_role="reference",
    )
    model = replace(MODEL, guided_factor=4.0, **estimate)
    capabilities = replace(fake_video_capabilities(), modes=(mode,), estimate=model)
    backends = {"video-fake": FakeVideoBackendGateway(capabilities=capabilities)}
    return InMemoryVideoBackendCatalogGateway(backends, "video-fake", ("video-fake",))


def test_a_drive_that_adds_no_time_is_priced_as_the_clip_without_a_track():
    plans = PlanVideoUseCase(drive_catalog(drive_adds_no_time=True))
    silent = plans.execute(request())

    driven = plans.execute(request(audio=True, audio_role="drive"))

    assert driven.estimate.total_seconds == silent.estimate.total_seconds
    assert "Track role" not in driven.estimate.excludes
    referenced = plans.execute(request(audio=True, audio_role="reference")).estimate.total_seconds
    assert referenced is not None and silent.estimate.total_seconds is not None
    assert referenced > silent.estimate.total_seconds


def test_a_track_that_adds_no_time_prices_the_pictures_as_the_clip_without_it():
    plans = PlanVideoUseCase(drive_catalog(track_adds_no_time=True, picture_tokens=4.0, stage_2=(1.0, 0.0)))
    pictured = plans.execute(request(pictures=1))
    silent = plans.execute(request()).estimate.total_seconds
    assert silent is not None and pictured.estimate.total_seconds is not None
    assert pictured.estimate.total_seconds > silent

    for role in ("reference", "drive"):
        tracked = plans.execute(request(pictures=1, audio=True, audio_role=role))
        assert tracked.estimate.total_seconds == pictured.estimate.total_seconds
        assert "Track role" not in tracked.estimate.excludes


@pytest.mark.parametrize("drive_first", [False, True])
def test_a_drive_on_a_model_whose_fit_prices_a_reference_is_unpriced(drive_first):
    plan = PlanVideoUseCase(drive_catalog(drive_first)).execute(request(audio=True, audio_role="drive"))

    assert (plan.estimate.total_seconds, plan.estimate.excludes[-1]) == (None, "Track role")


def test_a_reference_track_on_a_drive_first_model_is_unpriced():
    plan = PlanVideoUseCase(catalog_with()).execute(request(audio=True, audio_role="reference"))

    assert (plan.estimate.total_seconds, plan.estimate.excludes[-1]) == (None, "Track role")
    assert PlanVideoUseCase(catalog_with()).execute(request(audio=True, audio_role="drive")).estimate.total_seconds


def test_a_plan_returns_the_labels_it_was_given():
    from studio.l1_entities.reference import Labelled

    labels = (Labelled("picture", ("<Picture 1>",)),)

    assert PlanVideoUseCase(catalog_with()).execute(request(reference_labels=labels)).reference_labels == labels


def test_a_picked_lora_with_its_own_forwards_prices_the_clip_at_them():
    remake = Lora(id="remake", label="Remake", forwards=6)
    capabilities = replace(
        fake_video_capabilities(), loras=(Lora(id="motion", label="Motion"), remake), max_loras=1, estimate=MODEL
    )
    backends = {"video-fake": FakeVideoBackendGateway(capabilities=capabilities)}
    use_case = PlanVideoUseCase(InMemoryVideoBackendCatalogGateway(backends, "video-fake", ("video-fake",)))

    assert use_case.execute(request(loras=(LoraUse("remake", 1.0),))).estimate.steps == 6
    assert use_case.execute(request(loras=(LoraUse("motion", 1.0),))).estimate.steps != 6


def source_catalog(**estimate):
    from studio.l1_entities.reference import SOURCE, ReferenceKind

    edit = VideoMode("edit", "Edit", references=(ReferenceKind(SOURCE, 1, 1),), sized_source=True, takes_loras=True)
    model = replace(MODEL, **estimate)
    loras = (Lora(id="style", label="Style"), Lora(id="remake", label="Remake", forwards=6))
    capabilities = replace(fake_video_capabilities(), modes=(edit,), estimate=model, loras=loras, max_loras=1)
    backends = {"video-fake": FakeVideoBackendGateway(capabilities=capabilities)}
    return InMemoryVideoBackendCatalogGateway(backends, "video-fake", ("video-fake",))


def test_a_sized_source_is_priced_on_a_model_that_declares_its_edge():
    plans = PlanVideoUseCase(source_catalog(source_edge=288, source_seconds=(100.0, 0.0)))
    bare = plans.execute(request(mode="edit")).estimate

    sourced = plans.execute(request(mode="edit", source=True)).estimate

    assert sourced.basis == "provisional" and "Source clip" not in sourced.excludes
    assert bare.total_seconds is not None and sourced.total_seconds == bare.total_seconds + 100.0
    # A LoRA without its own recipe runs the same edit, on the same edge.
    styled = plans.execute(request(mode="edit", source=True, loras=(LoraUse("style", 1.0),))).estimate
    assert styled.basis == "provisional" and "Source clip" not in styled.excludes


def test_a_source_stays_unpriced_without_a_declared_edge_or_beside_a_lora_with_its_own_recipe():
    unmeasured = PlanVideoUseCase(source_catalog()).execute(request(mode="edit", source=True)).estimate
    remake = (
        PlanVideoUseCase(source_catalog(source_edge=288))
        .execute(request(mode="edit", source=True, loras=(LoraUse("remake", 1.0),)))
        .estimate
    )

    for estimate in (unmeasured, remake):
        assert estimate.basis == "unavailable" and estimate.excludes[-1] == "Source clip"


def mode_catalog(**mode_fields):
    from studio.l1_entities.reference import SOURCE, ReferenceKind

    edit = VideoMode("edit", "Edit", references=(ReferenceKind(SOURCE, 1, 1),), sized_source=True, **mode_fields)
    loras = (Lora(id="remake", label="Remake", forwards=6),)
    capabilities = replace(fake_video_capabilities(), modes=(edit,), estimate=MODEL, loras=loras, max_loras=1)
    backends = {"video-fake": FakeVideoBackendGateway(capabilities=capabilities)}
    return InMemoryVideoBackendCatalogGateway(backends, "video-fake", ("video-fake",))


def test_a_mode_with_its_own_constants_is_priced_by_them():
    own = replace(MODEL, fixed_seconds=200.0, source_edge=288)
    recipe = replace(MODEL, fixed_seconds=500.0, source_edge=1280)
    plans = PlanVideoUseCase(mode_catalog(estimate=own, lora_estimate=recipe))

    edit = plans.execute(request(mode="edit", source=True)).estimate
    remake = plans.execute(request(mode="edit", source=True, loras=(LoraUse("remake", 1.0),))).estimate

    assert edit.total_seconds == 210.0
    assert remake.total_seconds == 510.0 and "Source clip" not in remake.excludes


def test_an_extend_prices_its_source_by_its_own_length():
    window = replace(MODEL, source_edge=1280, source_area=0.0, source_seconds=(0.0, 10.0))
    plans = PlanVideoUseCase(mode_catalog(estimate=window))

    short = plans.execute(request(mode="edit", source=True, num_frames=73, source_frames=9)).estimate
    long = plans.execute(request(mode="edit", source=True, num_frames=73, source_frames=73)).estimate

    # 960 x 544 is 30 x 17 cells: 9 frames make 2 latent frames, 73 make 10.
    assert (short.total_seconds, long.total_seconds) == (70.0, 110.0)
