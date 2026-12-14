"""Memory estimation and admission regression coverage, without engines."""

from collections.abc import Mapping
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InsufficientMemory
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded, MemoryEstimateGateway
from studio.l3_interface_adapters.api.resource_admission import GIB, ResourceAdmission
from tests.support.memory_estimates import admission_for as admission_for
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib
from tests.support.memory_estimates import json_list_reference as json_list_reference


def test_admission_allows_qwen_when_quantization_is_not_calibrated():
    admission = admission_for(lambda: (64 * GIB, 64 * GIB), qwen_turbo_quantize=8, enabled=False)

    assert admission({"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "1024x1024"}) is None


def test_qwen_generation_blocks_when_free_memory_cannot_hold_the_peak_and_reserve():
    admission = admission_for(lambda: (64 * GIB, 59 * GIB))

    with pytest.raises(InsufficientMemory):
        admission(
            {
                "kind": "image",
                "backend": "qwen_image_2_1_turbo",
                "mode": "generate",
                "size": "1024x1024",
            }
        )


def test_a_refusal_after_credits_states_the_held_memory_and_the_whole_peak():
    """Spark, 2026-12-06: an LTX 116.6 GiB run beside a 60.4 GiB H3 credit read
    "needs about 56.2 GiB ... about 57.0 GiB is available", which looks like a near fit."""
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 116.6
    admission = ResourceAdmission(
        lambda: (128 * GIB, 57 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        reclaimable_gib=lambda backend: 60.4,
    )

    with pytest.raises(InsufficientMemory) as rejected:
        admission.check({"backend": "ltx_2_5"})

    message = str(rejected.value)
    assert "needs about 56.2 GiB on top of the 60.4 GiB of its 116.6 GiB peak that loaded models" in message
    assert "8 GiB reserved" in message and "57.0 GiB is available" in message


def test_a_refusal_whose_peak_is_all_held_blames_only_the_reserve():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 5.0
    admission = ResourceAdmission(
        lambda: (128 * GIB, 3 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        reclaimable_gib=lambda backend: 60.0,
    )

    with pytest.raises(InsufficientMemory) as rejected:
        admission.check({"backend": "model"})

    message = str(rejected.value)
    assert "needs about 0.0 GiB on top of the 5.0 GiB of its 5.0 GiB peak" in message
    assert "8 GiB reserved" in message and "3.0 GiB is available" in message


def test_memory_rejection_explains_the_shortfall_and_how_to_retry():
    admission = admission_for(lambda: (64 * GIB, 59 * GIB))

    with pytest.raises(InsufficientMemory) as rejected:
        admission({"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "1024x1024"})

    message = str(rejected.value)
    assert "Not enough memory to start" in message
    assert "52.0 GiB" in message and "8 GiB reserved" in message
    assert "59.0 GiB is available" in message
    assert "Close other memory-heavy apps" in message
    assert "release the loaded model" in message
    assert "smaller output or fewer references" in message
    assert "reserved for the operating system" in message
    assert "on top of" not in message


def test_admission_accepts_a_request_that_fits_with_the_reserve():
    admission = admission_for(lambda: (64 * GIB, 50 * GIB))

    assert admission({"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "512x512"}) is None


class FixedEstimate(MemoryEstimateGateway):
    def __init__(self, peak: float):
        self._peak = peak

    def estimate(self, payload: Mapping[str, object], total_memory_gib: float) -> float | None:
        return self._peak


@pytest.mark.parametrize("mode", ("generate", "plan", "transcribe", "cover"))
def test_yue2_admission_credits_only_the_pre_transcription_idle(mode):
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    payload = {"kind": "music", "backend": "yue_2_nvfp4", "mode": mode, "style": "piano", "lyrics": "hello"}
    admission = ResourceAdmission(
        lambda: (128 * GIB, 14 * GIB),
        FixedEstimate(13.9),
        InMemoryStudioSettingsGateway(True),
        resident_gib=lambda backend_id: 7.2 if backend_id == "yue_2_nvfp4" else 0.0,
    )
    with pytest.raises(InsufficientMemory, match=r"about 6\.7 GiB"):
        admission(payload)

    upper = ResourceAdmission(
        lambda: (128 * GIB, 14 * GIB),
        FixedEstimate(13.9),
        InMemoryStudioSettingsGateway(True),
        resident_gib=lambda backend_id: 10.3 if backend_id == "yue_2_nvfp4" else 0.0,
    )
    assert upper(payload) is None


def test_the_mlx_yue2_worker_is_not_credited_with_released_weights():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    payload = {"kind": "music", "backend": "yue_2", "mode": "transcribe"}
    admission = ResourceAdmission(
        lambda: (64 * GIB, 20 * GIB),
        FixedEstimate(16.0),
        InMemoryStudioSettingsGateway(True),
        resident_gib=lambda backend_id: 0.0,
    )
    with pytest.raises(InsufficientMemory, match=r"about 16\.0 GiB"):
        admission(payload)

    old = ResourceAdmission(
        lambda: (64 * GIB, 20 * GIB),
        FixedEstimate(16.0),
        InMemoryStudioSettingsGateway(True),
        resident_gib=lambda backend_id: 10.0,
    )
    assert old(payload) is None


def test_a_claim_credits_only_the_lower_bound_it_can_reclaim():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "512x512"}
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        FixedEstimate(20.0),
        InMemoryStudioSettingsGateway(True),
        reclaimable_gib=lambda backend_id: 7.2,
    )
    with pytest.raises(InsufficientMemory, match=r"about 12\.8 GiB"):
        admission(payload)

    upper = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        FixedEstimate(20.0),
        InMemoryStudioSettingsGateway(True),
        reclaimable_gib=lambda backend_id: 10.3,
    )
    assert upper(payload) is None


def test_queue_admission_defers_the_memory_comparison_until_execution():
    admission = admission_for(lambda: (64 * GIB, GIB))
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "1024x1024"}

    assert admission.coverage(payload) == "measured"
    with pytest.raises(InsufficientMemory):
        admission.check(payload)


def test_admission_allows_a_request_without_a_measured_model_estimate():
    admission = admission_for(lambda: (64 * GIB, 64 * GIB), enabled=False)

    assert admission({"kind": "image", "backend": "optional-model"}) is None


@pytest.mark.parametrize("resolution", ("match", "512", "768"))
@pytest.mark.parametrize("count", (1, 2))
def test_admission_charges_qwen_edits_for_their_measured_peak(resolution, count):
    payload = {
        "kind": "image",
        "backend": "qwen_image_2_1_turbo",
        "mode": "edit",
        "resolution": resolution,
        "references": [{"png_base64": encoded_png(512, 512)}] * count,
    }

    peak = estimate_peak_gib(payload, 64)
    assert peak is not None
    # Half a GiB short of the peak and the 8 GiB reserve is refused; the whole of it is admitted.
    with pytest.raises(InsufficientMemory):
        admission_for(lambda: (64 * GIB, int((peak + 7.5) * GIB)))(payload)
    assert admission_for(lambda: (64 * GIB, int((peak + 8) * GIB) + 1))(payload) is None


def test_a_loaded_model_is_subtracted_from_the_peak_of_the_run_that_uses_it():
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "1024x1024"}
    loaded = {"qwen_image_2_1_turbo": 28.0}

    cold = admission_for(lambda: (64 * GIB, 59 * GIB))
    warm = admission_for(lambda: (64 * GIB, 33 * GIB), resident_gib=loaded.get)

    with pytest.raises(InsufficientMemory, match=r"about 52\.0 GiB"):
        cold(payload)
    assert warm(payload) is None


def test_a_loaded_model_of_another_backend_is_charged_in_full():
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "1024x1024"}
    admission = admission_for(
        lambda: (64 * GIB, 33 * GIB), resident_gib=lambda backend_id: 40.0 if backend_id == "krea_2" else 0.0
    )

    with pytest.raises(InsufficientMemory, match=r"about 52\.0 GiB"):
        admission(payload)


def test_a_peak_below_the_loaded_model_still_reserves_the_system_memory():
    admission = admission_for(lambda: (64 * GIB, 7 * GIB), resident_gib=lambda backend_id: 99.0)

    with pytest.raises(InsufficientMemory, match=r"about 0\.0 GiB"):
        admission({"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "512x512"})


def test_a_drama_second_run_charges_only_what_the_loaded_weights_do_not_hold():
    payload = {"kind": "voice", "backend": "drama_3", "mode": "generate", "text": "Hello there."}
    admission = admission_for(lambda: (64 * GIB, 17 * GIB), resident_gib={"drama_3": 39.1}.get)

    assert admission(payload) is None


def test_krea2_needs_its_peak_and_the_reserve_free():
    fits = admission_for(lambda: (64 * GIB, 55 * GIB))
    short = admission_for(lambda: (64 * GIB, 54 * GIB))

    assert fits({"kind": "image", "backend": "krea_2", "size": "1024x1024"}) is None
    with pytest.raises(InsufficientMemory, match=r"about 47\.0 GiB"):
        short({"kind": "image", "backend": "krea_2", "size": "1024x1024"})


def test_an_unmeasured_setup_runs_and_says_the_check_did_not_cover_it():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.model_catalog.registry import build_memory_estimates
    from studio.l4_frameworks_and_drivers.config import Config

    settings = InMemoryStudioSettingsGateway(True)
    admission = ResourceAdmission(lambda: (64 * GIB, GIB), build_memory_estimates(Config("", (), "", (), {})), settings)
    unmeasured = {"kind": "video", "backend": "ltx_2_5", "references": ["unmeasured"]}
    measured = {"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "1024x1024"}

    admission(unmeasured)
    assert admission.coverage(unmeasured) == "unmeasured"
    assert admission.coverage(measured) == "measured"
    with pytest.raises(InsufficientMemory):
        admission(measured)
    settings.set_require_memory_estimate(False)
    admission(measured)
    assert admission.coverage(measured) is None


@pytest.mark.parametrize("method", ("check", "coverage"))
@pytest.mark.parametrize("payload", ({"kind": "image", "size": "1024x1024"}, {"items": [{"size": "1024x1024"}]}))
def test_disabled_policy_skips_memory_probe_and_estimates(method, payload):
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    headroom = Mock(side_effect=AssertionError("Memory probe must not run"))
    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.side_effect = AssertionError("Memory estimates must not run")
    resident = Mock(side_effect=AssertionError("Resident memory must not be read"))
    admission = ResourceAdmission(headroom, estimates, InMemoryStudioSettingsGateway(False), resident)

    assert getattr(admission, method)(payload) is None
    headroom.assert_not_called()
    estimates.estimate.assert_not_called()
    resident.assert_not_called()


def test_a_batch_checks_its_measured_items_and_names_an_unmeasured_one():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.model_catalog.registry import build_memory_estimates
    from studio.l4_frameworks_and_drivers.config import Config

    roomy, tight = (lambda: (64 * GIB, 64 * GIB)), (lambda: (64 * GIB, GIB))
    estimates = build_memory_estimates(Config("", (), "", (), {}))
    settings = InMemoryStudioSettingsGateway(True)
    measured = {"mode": "generate", "size": "512x512"}
    unmeasured = {"mode": "edit", "references": [{"png_base64": encoded_png(512, 512)}], "loras": [{"id": "x"}]}
    batch = {"kind": "image", "backend": "qwen_image_2_1_turbo", "items": [measured, unmeasured]}

    ResourceAdmission(roomy, estimates, settings)(batch)
    assert ResourceAdmission(roomy, estimates, settings).coverage(batch) == "unmeasured"
    assert ResourceAdmission(roomy, estimates, settings).coverage({**batch, "items": [measured]}) == "measured"
    with pytest.raises(InsufficientMemory):
        ResourceAdmission(tight, estimates, settings)(batch)


def test_admission_counts_a_model_the_run_will_unload_as_free():
    """With LTX loaded, about 40 GiB read free on Spark, and Qwen's 69 GiB peak was refused
    even though the run unloads LTX first."""
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 69.2
    headroom = lambda: (128 * GIB, int(40.3 * GIB))  # noqa: E731
    settings = InMemoryStudioSettingsGateway(True)
    payload = {"kind": "image", "backend": "qwen"}

    with pytest.raises(InsufficientMemory):
        ResourceAdmission(headroom, estimates, settings, lambda backend: 0.0)(payload)
    ResourceAdmission(headroom, estimates, settings, lambda backend: 0.0, lambda backend: 78.6)(payload)


def test_the_mac_checks_auk_flash_against_its_measured_peak():
    design = {"kind": "voice", "backend": "auk_flash", "mode": "design", "text": "Hello there.", "voice": "calm"}

    assert admission_for(lambda: (64 * GIB, 64 * GIB)).coverage(design) == "measured"
    admission_for(lambda: (64 * GIB, 34 * GIB))(design)
    with pytest.raises(InsufficientMemory):
        admission_for(lambda: (64 * GIB, 30 * GIB))(design)


def test_rewriter_can_make_room_for_a_run_when_memory_check_is_disabled():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    available = [20 * GIB]
    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock(side_effect=lambda backend: available.__setitem__(0, 50 * GIB) or True)
    admission = ResourceAdmission(
        lambda: (128 * GIB, available[0]),
        estimates,
        InMemoryStudioSettingsGateway(False),
        expendable_gib=lambda backend: 22,
        release_expendable=release,
    )

    admission.prepare({"backend": "model"})

    release.assert_called_once_with("model")


def test_check_counts_rewriter_that_will_be_freed_before_the_run():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, 30 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        expendable_gib=lambda backend: 22,
        release_expendable=Mock(),
    )

    admission.check({"backend": "model"})


def test_a_rewriter_is_retained_when_the_run_has_room():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, 60 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(False),
        expendable_gib=lambda backend: 22,
        release_expendable=release,
    )

    admission.prepare({"backend": "model"})

    release.assert_not_called()


def test_an_unmeasured_run_does_not_evict_a_rewriter():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = None
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, GIB),
        estimates,
        InMemoryStudioSettingsGateway(False),
        expendable_gib=lambda backend: 22,
        release_expendable=release,
    )

    admission.prepare({"backend": "model"})

    release.assert_not_called()


def test_actual_memory_is_checked_after_the_rewriter_is_freed():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    available = [20 * GIB]

    def release(backend):
        if available[0] != 20 * GIB:
            return False
        available[0] = 30 * GIB
        return True

    admission = ResourceAdmission(
        lambda: (128 * GIB, available[0]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        expendable_gib=lambda backend: 0,
        release_expendable=release,
    )

    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "model"})


def test_preparation_waits_for_released_memory(monkeypatch):
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    samples = iter([(128 * GIB, 20 * GIB), (128 * GIB, 20 * GIB), (128 * GIB, 50 * GIB)])
    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock(return_value=True)
    slept = Mock()
    monkeypatch.setattr(module.time, "sleep", slept)
    admission = module.ResourceAdmission(
        lambda: next(samples),
        estimates,
        InMemoryStudioSettingsGateway(False),
        expendable_gib=lambda backend: 22,
        release_expendable=release,
    )

    admission.prepare({"backend": "model"})

    release.assert_called_once_with("model")
    slept.assert_called_once()


def test_preparation_does_nothing_without_an_expendable_release():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    admission = ResourceAdmission(lambda: (128 * GIB, GIB), Mock(), InMemoryStudioSettingsGateway(True))

    admission.prepare({"backend": "model"})


class LoadedModels:
    """Releases that each detach one loaded model and return no memory, with a bound of
    `bound_each` per model still loaded, or no bound when it is None."""

    def __init__(self, count: int, bound_each: float | None):
        self.count = count
        self.bound_each = bound_each
        self.released = 0

    def bound(self, backend: str) -> float | None:
        return None if self.bound_each is None else self.count * self.bound_each

    def release(self, backend: str) -> bool:
        if not self.count:
            return False
        self.count -= 1
        self.released += 1
        return True


def test_preparation_stops_when_a_release_of_an_unbudgeted_model_returns_no_memory(monkeypatch):
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    loaded = LoadedModels(3, None)
    ticks = iter(range(1000))
    monkeypatch.setattr(module.time, "sleep", Mock())
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks) * 0.1)
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=loaded.bound,
        release_evictable=loaded.release,
    )

    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "model"})

    assert loaded.released == 1


def test_preparation_refuses_at_once_when_there_is_nothing_left_to_release():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    loaded = LoadedModels(0, None)
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=loaded.bound,
        release_evictable=loaded.release,
    )

    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "model"})

    assert loaded.released == 0


def test_admission_refuses_before_a_release_when_no_release_could_make_room():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 10,
        release_evictable=release,
    )

    with pytest.raises(InsufficientMemory, match=r"about 20\.0 GiB"):
        admission.check({"backend": "model"})
    release.assert_not_called()


def test_admission_leaves_the_refusal_to_the_release_plan_when_a_release_could_help():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
        release_evictable=release,
    )

    admission.check({"backend": "model"})
    release.assert_not_called()


def test_a_release_bound_without_a_release_is_not_counted():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
    )

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "model"})


def test_an_unbounded_release_defers_the_refusal_until_headroom_is_measured():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: None,
        release_evictable=release,
    )

    admission.check({"backend": "model"})
    release.assert_not_called()


def test_preparation_admits_a_request_that_fits_only_after_another_model_is_freed():
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    available = [20 * GIB]
    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    released = []
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, available[0]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
        release_evictable=lambda backend: released.append(backend) or available.__setitem__(0, 50 * GIB) or True,
    )

    admission.prepare({"backend": "model"})

    assert released == ["model"]
    assert available[0] == 50 * GIB


def test_the_final_check_refuses_from_measured_headroom_when_a_release_returns_nothing(monkeypatch):
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    loaded = LoadedModels(1, 30)
    ticks = iter(range(1000))
    monkeypatch.setattr(module.time, "sleep", Mock())
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks) * 0.1)
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=loaded.bound,
        release_evictable=loaded.release,
    )

    with pytest.raises(InsufficientMemory, match=r"about 20\.0 GiB"):
        admission.prepare({"backend": "model"})
    assert loaded.released == 1


def test_cancellation_ends_reclamation_before_the_next_release():
    from studio.l1_entities.errors import Cancelled
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    release = Mock()
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
        release_evictable=release,
    )

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "model"}, should_stop=lambda: True)
    release.assert_not_called()


def test_cancellation_after_one_release_stops_before_the_next():
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l1_entities.errors import Cancelled
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    available = [20 * GIB]
    stopping = [False]

    def release(backend):
        available[0] += 5 * GIB
        stopping[0] = True
        return True

    released = Mock(side_effect=release)
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, available[0]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 60,
        release_evictable=released,
    )

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "model"}, should_stop=lambda: stopping[0])
    assert released.call_count == 1


def test_cancellation_ends_the_wait_for_released_memory():
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l1_entities.errors import Cancelled
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    checks = []

    loaded = LoadedModels(3, 20)

    def should_stop():
        checks.append(True)
        return len(checks) > 1

    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=loaded.bound,
        release_evictable=loaded.release,
    )

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "model"}, should_stop=should_stop)
    assert len(checks) == 2
    assert loaded.released == 1


def test_a_request_larger_than_the_machine_is_refused_before_any_release():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 90
    release = Mock()
    admission = ResourceAdmission(
        lambda: (64 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: None,
        release_evictable=release,
    )

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "model"})
    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "model"})
    release.assert_not_called()


class SimulatedMachine:
    """Physical memory that the loaded models hold and give back when they are released."""

    def __init__(self, total_gib: float, free_gib: float):
        self.total_gib = total_gib
        self.free_gib = free_gib

    def headroom(self) -> tuple[int, int]:
        return int(self.total_gib * GIB), int(self.free_gib * GIB)


class SimulatedModel:
    """A loaded model that returns `returns_gib` to the machine when it is released, or
    raises when `fails` is set. Calling `release` twice returns nothing the second time."""

    def __init__(self, machine: SimulatedMachine, returns_gib: float, *, fails: bool = False):
        self.machine = machine
        self.returns_gib = returns_gib
        self.fails = fails
        self.releases = 0

    def load(self) -> None:
        pass

    def prepare(self) -> None:
        pass

    def release(self) -> None:
        if self.fails:
            raise RuntimeError("the engine would not free")
        self.releases += 1
        self.machine.free_gib += self.returns_gib
        self.returns_gib = 0.0


def simulated_studio(monkeypatch, machine, models, *, policy="boundary", footprints=None, credits=None, expendable=()):
    """The real residency and admission over a simulated machine. Time is a counter, so
    a wait for released memory that never comes ends at once and deterministically."""
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import (
        InMemoryModelResidencyGateway,
    )
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    ticks = iter(range(100_000))
    monkeypatch.setattr(module.time, "sleep", Mock())
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks) * 0.1)
    residency = InMemoryModelResidencyGateway(
        models,
        policy=policy,
        boundary_gib=machine.total_gib * 0.84 if policy == "boundary" else None,
        footprints=footprints,
        credits=credits,
        expendable=expendable,
    )
    estimates = Mock()
    estimates.ceiling.return_value = None
    admission = module.ResourceAdmission(
        machine.headroom,
        estimates,
        InMemoryStudioSettingsGateway(True),
        residency.resident_gib,
        residency.reclaimable_gib,
        residency.expendable_gib,
        residency.release_expendable,
        residency.evictable_gib,
        residency.release_evictable,
        residency.warm_release_gib,
        residency.free,
    )
    return residency, admission, estimates


def admit_and_prepare(admission, backend):
    admission.check({"backend": backend})
    admission.prepare({"backend": backend})


def test_simulated_a_run_releases_two_models_when_one_is_not_enough(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {name: SimulatedModel(machine, 12) for name in ("older", "newer", "kept", "next")}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"older": 12, "newer": 12, "kept": 12, "next": 30}
    )
    for name in ("older", "newer", "kept"):
        residency.claim(name)
    estimates.estimate.return_value = 30

    admit_and_prepare(admission, "next")

    assert residency.resident_ids() == ("kept",)
    assert machine.free_gib == 44
    assert models["kept"].releases == 0


def test_simulated_a_release_that_returns_nothing_does_not_end_the_reclaim_while_another_model_could_help(monkeypatch):
    # The oldest model holds nothing it can give back now, for example a worker whose
    # weights an earlier mode already freed. The next model holds enough for the run.
    machine = SimulatedMachine(64, 20)
    models = {
        "empty": SimulatedModel(machine, 0),
        "large": SimulatedModel(machine, 20),
        "next": SimulatedModel(machine, 0),
    }
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"empty": 9, "large": 20, "next": 30}
    )
    residency.claim("empty")
    residency.claim("large")
    estimates.estimate.return_value = 30

    admit_and_prepare(admission, "next")

    assert residency.resident_ids() == ()
    assert machine.free_gib == 40


def test_simulated_a_run_that_no_release_could_fit_keeps_the_warm_models(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {name: SimulatedModel(machine, 10) for name in ("warm", "other", "next")}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"warm": 10, "other": 10, "next": 50}
    )
    residency.claim("warm")
    residency.claim("other")
    estimates.estimate.return_value = 50

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "next"})

    assert residency.resident_ids() == ("warm", "other")
    assert all(model.releases == 0 for model in models.values())


def test_simulated_a_run_larger_than_the_machine_releases_nothing_even_beside_an_unbudgeted_model(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {
        "warm": SimulatedModel(machine, 10),
        "unbudgeted": SimulatedModel(machine, 10),
        "next": SimulatedModel(machine, 0),
    }
    residency, admission, estimates = simulated_studio(monkeypatch, machine, models, footprints={"warm": 10})
    residency.claim("warm")
    estimates.estimate.return_value = 60

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "next"})
    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "next"})

    assert residency.resident_ids() == ("warm",)
    assert models["warm"].releases == 0


def test_simulated_a_budget_that_overstates_the_release_is_refused_from_measured_headroom(monkeypatch):
    # The budget says 30 GiB could come back, so the check lets the plan try; the
    # release returns 4, and the final decision is the measured one.
    machine = SimulatedMachine(64, 20)
    models = {"warm": SimulatedModel(machine, 4), "next": SimulatedModel(machine, 0)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"warm": 30, "next": 40}
    )
    residency.claim("warm")
    estimates.estimate.return_value = 40

    admission.check({"backend": "next"})
    with pytest.raises(InsufficientMemory, match=r"about 24\.0 GiB is available"):
        admission.prepare({"backend": "next"})

    assert residency.resident_ids() == ()


def test_simulated_a_claim_credit_and_its_budget_are_counted_once(monkeypatch):
    # Under immediate the claim frees the other model: its 10 GiB credit counts as free,
    # and only the 5 GiB above it may count as a possible release.
    machine = SimulatedMachine(64, 20)
    models = {"warm": SimulatedModel(machine, 15), "next": SimulatedModel(machine, 0)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"warm": 15}, credits={"warm": 10}
    )
    residency.claim("warm")

    assert residency.reclaimable_gib("next") == 10
    assert residency.evictable_gib("next") == 5
    models["warm"].returns_gib = 10  # the budget overstated it: only the credit comes back
    estimates.estimate.return_value = 27
    admission.check({"backend": "next"})
    with pytest.raises(InsufficientMemory, match=r"about 30\.0 GiB is available"):
        admission.prepare({"backend": "next"})


def test_simulated_a_claim_credit_and_its_budget_are_counted_once_when_the_budget_holds(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {"warm": SimulatedModel(machine, 15), "next": SimulatedModel(machine, 0)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"warm": 15}, credits={"warm": 10}
    )
    residency.claim("warm")

    assert residency.reclaimable_gib("next") == 10
    assert residency.evictable_gib("next") == 5
    estimates.estimate.return_value = 33  # needs 23 + 8 after the credit: 31 > 20 + 5 + 10 - 10
    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "next"})
    estimates.estimate.return_value = 27  # needs 17 + 8 = 25 <= 20 + 5
    admit_and_prepare(admission, "next")
    assert residency.resident_ids() == ()
    assert machine.free_gib == 35


def test_simulated_a_failed_release_keeps_the_model_owned_and_resident_and_refuses(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {
        "stuck": SimulatedModel(machine, 20, fails=True),
        "warm": SimulatedModel(machine, 20),
        "next": SimulatedModel(machine, 0),
    }
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"stuck": 20, "warm": 20, "next": 30}
    )
    residency.claim("stuck")
    residency.claim("warm")
    estimates.estimate.return_value = 30

    with pytest.raises(RuntimeError):
        admit_and_prepare(admission, "next")

    assert residency.resident_ids() == ("stuck", "warm")
    assert residency.active_id() == "warm"
    assert machine.free_gib == 20


def test_simulated_a_cancel_after_one_release_keeps_the_remaining_models(monkeypatch):
    from studio.l1_entities.errors import Cancelled

    machine = SimulatedMachine(64, 20)
    models = {name: SimulatedModel(machine, 5) for name in ("first", "second", "third", "next")}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"first": 5, "second": 5, "third": 5, "next": 30}
    )
    for name in ("first", "second", "third"):
        residency.claim(name)
    estimates.estimate.return_value = 30

    def stop_after_the_first_release():
        return models["first"].releases > 0

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "next"}, should_stop=stop_after_the_first_release)

    assert residency.resident_ids() == ("second", "third")


def test_simulated_a_warm_run_refused_for_the_weights_it_holds_releases_them_and_runs_cold(monkeypatch):
    # The office's 8-bit Qwen, 2026-12-06: warm g768 after g512, 35.9 GiB free, the
    # model holds 7.6, and the run needs 35.2 + 8.
    machine = SimulatedMachine(64, 35.9)
    models = {"qwen": SimulatedModel(machine, 7.6)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    admit_and_prepare(admission, "qwen")

    assert models["qwen"].releases == 1
    assert residency.resident_ids() == ()
    assert residency.claim("qwen") == ()
    assert residency.resident_ids() == ("qwen",)


def test_simulated_a_warm_run_that_fits_keeps_its_model(monkeypatch):
    machine = SimulatedMachine(64, 40)
    models = {"qwen": SimulatedModel(machine, 7.6)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    residency.claim("qwen")
    estimates.estimate.return_value = 26.3

    admit_and_prepare(admission, "qwen")

    assert models["qwen"].releases == 0
    assert residency.resident_ids() == ("qwen",)


def test_simulated_a_warm_run_that_cannot_fit_even_cold_keeps_its_model(monkeypatch):
    machine = SimulatedMachine(64, 20)
    models = {"warm": SimulatedModel(machine, 10)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"warm": 10}
    )
    residency.claim("warm")
    estimates.estimate.return_value = 40

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "warm"})
    with pytest.raises(InsufficientMemory):
        admission.prepare({"backend": "warm"})

    assert models["warm"].releases == 0
    assert residency.resident_ids() == ("warm",)


def test_simulated_a_warm_release_that_returns_too_little_is_refused_from_measured_headroom(monkeypatch):
    machine = SimulatedMachine(64, 35.9)
    models = {"qwen": SimulatedModel(machine, 3)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    admission.check({"backend": "qwen"})
    with pytest.raises(InsufficientMemory, match=r"about 38\.9 GiB is available"):
        admission.prepare({"backend": "qwen"})

    assert models["qwen"].releases == 1


def test_simulated_a_warm_model_is_released_only_after_the_other_models(monkeypatch):
    machine = SimulatedMachine(64, 35)
    models = {"other": SimulatedModel(machine, 2), "qwen": SimulatedModel(machine, 8)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"other": 2, "qwen": 27.94}
    )
    residency.claim("other")
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    admit_and_prepare(admission, "qwen")

    assert (models["other"].releases, models["qwen"].releases) == (1, 1)
    assert machine.free_gib == 45


def test_simulated_a_warm_model_stays_while_an_unbudgeted_model_is_still_loaded(monkeypatch):
    # The first unbudgeted release returns nothing, which ends the reclaim with the
    # second still loaded, so the warm model is not the next to go.
    machine = SimulatedMachine(64, 35.9)
    models = {
        "first": SimulatedModel(machine, 0),
        "second": SimulatedModel(machine, 0),
        "qwen": SimulatedModel(machine, 7.6),
    }
    residency, admission, estimates = simulated_studio(monkeypatch, machine, models, footprints={"qwen": 27.94})
    residency.claim("qwen")
    residency._resident[:0] = ["first", "second"]  # loaded without a budget
    estimates.estimate.return_value = 35.2

    with pytest.raises(InsufficientMemory):
        admit_and_prepare(admission, "qwen")

    assert (models["first"].releases, models["second"].releases, models["qwen"].releases) == (1, 0, 0)


def test_simulated_a_warm_model_is_not_released_with_the_check_off(monkeypatch):
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    machine = SimulatedMachine(64, 35.9)
    models = {"qwen": SimulatedModel(machine, 7.6)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    admission._settings = InMemoryStudioSettingsGateway(False)
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    admit_and_prepare(admission, "qwen")

    assert models["qwen"].releases == 0


def test_simulated_a_cancel_before_the_warm_release_keeps_the_model(monkeypatch):
    from studio.l1_entities.errors import Cancelled

    machine = SimulatedMachine(64, 35.9)
    models = {"qwen": SimulatedModel(machine, 7.6)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    checks = []

    def stop_at_the_warm_release():
        checks.append(True)
        return len(checks) > 1

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "qwen"}, should_stop=stop_at_the_warm_release)

    assert len(checks) == 2
    assert models["qwen"].releases == 0
    assert residency.resident_ids() == ("qwen",)


def test_simulated_other_models_go_first_while_they_and_the_warm_model_together_could_fit(monkeypatch):
    machine = SimulatedMachine(64, 10)
    models = {
        "first": SimulatedModel(machine, 5),
        "second": SimulatedModel(machine, 5),
        "warm": SimulatedModel(machine, 30),
    }
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"first": 5, "second": 5, "warm": 30}
    )
    for name in ("first", "second", "warm"):
        residency.claim(name)
    estimates.estimate.return_value = 40

    admit_and_prepare(admission, "warm")

    assert [model.releases for model in models.values()] == [1, 1, 1]
    assert machine.free_gib == 50


def test_simulated_a_warm_model_without_a_budget_is_not_released(monkeypatch):
    machine = SimulatedMachine(64, 35.9)
    models = {"warm": SimulatedModel(machine, 7.6)}
    residency, admission, estimates = simulated_studio(monkeypatch, machine, models, policy="immediate")
    residency.claim("warm")
    estimates.estimate.return_value = 35.2

    with pytest.raises(InsufficientMemory):
        admit_and_prepare(admission, "warm")

    assert models["warm"].releases == 0


def test_simulated_a_warm_release_that_fails_keeps_the_model_owned_and_resident(monkeypatch):
    machine = SimulatedMachine(64, 35.9)
    models = {"qwen": SimulatedModel(machine, 7.6, fails=True)}
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, policy="immediate", footprints={"qwen": 27.94}
    )
    residency.claim("qwen")
    estimates.estimate.return_value = 35.2

    with pytest.raises(RuntimeError):
        admit_and_prepare(admission, "qwen")

    assert residency.resident_ids() == ("qwen",)
    assert residency.active_id() == "qwen"
    models["qwen"].fails = False
    residency.release_active()
    assert residency.resident_ids() == ()


def test_simulated_with_the_check_off_every_expendable_goes_while_each_returns_memory(monkeypatch):
    # The expendables' figure is their credits, a floor: it may not stop the reclaim.
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    machine = SimulatedMachine(64, 10)
    models = {"one": SimulatedModel(machine, 6), "two": SimulatedModel(machine, 6), "next": SimulatedModel(machine, 0)}
    residency, admission, estimates = simulated_studio(
        monkeypatch,
        machine,
        models,
        footprints={"one": 6, "two": 6, "next": 20},
        expendable=("one", "two"),
    )
    admission._settings = InMemoryStudioSettingsGateway(False)
    residency.claim("one")
    residency.claim("two")
    estimates.estimate.return_value = 20

    admission.prepare({"backend": "next"})

    assert (models["one"].releases, models["two"].releases) == (1, 1)
    assert machine.free_gib == 22


def test_simulated_a_failed_expendable_release_restores_the_owner(monkeypatch):
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    machine = SimulatedMachine(64, 10)
    models = {
        "rewriter": SimulatedModel(machine, 6, fails=True),
        "image": SimulatedModel(machine, 0),
        "next": SimulatedModel(machine, 0),
    }
    residency, admission, estimates = simulated_studio(
        monkeypatch, machine, models, footprints={"rewriter": 6, "image": 1, "next": 20}, expendable=("rewriter",)
    )
    admission._settings = InMemoryStudioSettingsGateway(False)
    residency.claim("rewriter")
    residency.claim("image")
    estimates.estimate.return_value = 20

    with pytest.raises(RuntimeError):
        admission.prepare({"backend": "next"})

    assert residency.resident_ids() == ("rewriter", "image")
    residency.release_active()
    assert residency.resident_ids() == ("rewriter",)


class CeilingOnly(MemoryEstimateGateway):
    """No measured figure, only an extrapolated one, as for a clip past the largest measured."""

    def __init__(self, figure):
        self.figure = figure

    def estimate(self, payload, total_memory_gib):
        return None

    def ceiling(self, payload, total_memory_gib):
        return self.figure


@pytest.mark.parametrize("enabled", (True, False))
def test_a_request_the_machine_can_never_hold_is_refused_whether_or_not_the_check_is_on(enabled):
    from studio.l1_entities.errors import InvalidJob
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    admission = ResourceAdmission(
        lambda: (64 * GIB, 60 * GIB), CeilingOnly(66.5), InMemoryStudioSettingsGateway(enabled)
    )

    with pytest.raises(InvalidJob) as refused:
        admission.check({"kind": "video", "backend": "ltx_2_5"})
    assert str(refused.value) == (
        "This request needs about 66.5 GiB. The figure extends the measurements on this machine model "
        "past the largest request measured, so it is an estimate, not a measured peak. It passes the "
        "56.0 GiB this machine can give a run: 64.0 GiB less 8 GiB reserved for the operating system. "
        "Choose a smaller size or fewer frames."
    )
    with pytest.raises(InvalidJob):
        admission.refuse_never_fits({"kind": "video", "backend": "ltx_2_5"})


@pytest.mark.parametrize("enabled", (True, False))
def test_a_ceiling_figure_that_fits_the_machine_neither_refuses_nor_admits(enabled):
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    # 56.0 is the most a 64 GiB machine gives a run: the figure must pass it to refuse. Free
    # memory is far below it, and still nothing refuses: the figure is not a measured peak.
    admission = ResourceAdmission(
        lambda: (64 * GIB, 1 * GIB), CeilingOnly(56.0), InMemoryStudioSettingsGateway(enabled)
    )

    assert admission.check({"kind": "video", "backend": "ltx_2_5"}) is None
    assert admission.coverage({"kind": "video", "backend": "ltx_2_5"}) == ("unmeasured" if enabled else None)


def test_a_gateway_without_ceilings_answers_none():
    class MeasuredOnly(MemoryEstimateGateway):
        def estimate(self, payload, total_memory_gib):
            return 10.0

    assert MeasuredOnly().ceiling({"kind": "video"}, lambda: 64.0) is None


def test_the_reserve_counts_against_the_machine_at_the_boundary():
    from studio.l1_entities.errors import InvalidJob
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    admission = ResourceAdmission(lambda: (64 * GIB, 64 * GIB), CeilingOnly(56.1), InMemoryStudioSettingsGateway(False))

    with pytest.raises(InvalidJob, match=r"56\.1 GiB"):
        admission.refuse_never_fits({"kind": "video", "backend": "ltx_2_5"})


class Figures(MemoryEstimateGateway):
    """Each item's figure by its id: a number, a Bounded number, or None."""

    def __init__(self, figures):
        self.figures = figures

    def estimate(self, payload, total_memory_gib):
        return self.figures[payload["id"]]


@pytest.mark.parametrize(
    ("figures", "coverage"),
    (
        ((10.0,), "measured"),
        ((Bounded(10.0),), "bounded"),
        ((None,), "unmeasured"),
        ((10.0, Bounded(12.0)), "bounded"),
        ((Bounded(12.0), None), "unmeasured"),
        ((10.0, 11.0), "measured"),
    ),
)
def test_coverage_names_a_bounded_figure_and_an_unmeasured_item_outranks_it(figures, coverage):
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    by_id = dict(enumerate(figures))
    admission = ResourceAdmission(lambda: (64 * GIB, 64 * GIB), Figures(by_id), InMemoryStudioSettingsGateway(True))
    payload = {"kind": "image", "backend": "any", "items": [{"id": index} for index in by_id]}

    assert admission.coverage(payload) == coverage
    if len(figures) == 1:
        assert admission.coverage({"kind": "image", "backend": "any", "id": 0}) == coverage


@pytest.mark.parametrize("free_gib", (37.9, 38.1))
def test_a_bounded_figure_is_charged_exactly_like_a_measured_one(free_gib):
    """30 GiB plus the 8 GiB reserve needs 38 free: both figures give the same answer either side."""
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    def answer(figure):
        admission = ResourceAdmission(
            lambda: (64 * GIB, int(free_gib * GIB)), Figures({0: figure}), InMemoryStudioSettingsGateway(True)
        )
        try:
            admission({"kind": "image", "backend": "any", "id": 0})
        except InsufficientMemory:
            return "refused"
        return "admitted"

    assert answer(Bounded(30.0)) == answer(30.0) == ("refused" if free_gib < 38 else "admitted")


def test_prepare_evicts_a_warm_model_before_dropping_the_file_cache():
    """GB10, 2026-12-14: the load that follows reads the cached model files again."""
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    state = {"available": 20 * GIB}
    reclaimed, evicted = Mock(), Mock()

    def evict(backend):
        evicted(backend)
        state["available"] = 80 * GIB
        return True

    def reclaim():
        reclaimed()
        state["available"] = 80 * GIB

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, state["available"]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
        release_evictable=evict,
        reclaim_cache=reclaim,
    )

    admission.prepare({"backend": "model"})

    evicted.assert_called_once_with("model")
    reclaimed.assert_not_called()


def test_prepare_drops_the_file_cache_when_no_model_is_left_to_evict():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    state = {"available": 20 * GIB}
    reclaimed = Mock()

    def reclaim():
        reclaimed()
        state["available"] = 80 * GIB

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, state["available"]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 0.0,
        release_evictable=Mock(return_value=False),
        reclaim_cache=reclaim,
    )

    admission.prepare({"backend": "model"})

    reclaimed.assert_called_once_with()


def test_check_reclaims_before_refusing_a_run_that_fits_after_the_cache_is_freed():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    state = {"available": 20 * GIB}
    reclaimed = Mock()

    def reclaim():
        reclaimed()
        state["available"] = 80 * GIB

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, state["available"]),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 0.0,
        release_evictable=Mock(),
        reclaim_cache=reclaim,
    )

    admission.check({"backend": "model"})

    reclaimed.assert_called_once_with()


def test_without_a_reclaimer_a_short_run_is_still_refused():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.ceiling.return_value = None
    estimates.estimate.return_value = 40
    admission = ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 0.0,
        release_evictable=Mock(),
    )

    with pytest.raises(InsufficientMemory):
        admission.check({"backend": "model"})
