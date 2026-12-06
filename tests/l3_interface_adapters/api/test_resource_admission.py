"""Memory estimation and admission regression coverage, without engines."""

from collections.abc import Mapping
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InsufficientMemory
from studio.l2_use_cases.boundaries.memory_estimate_gateway import MemoryEstimateGateway
from studio.l3_interface_adapters.api.resource_admission import GIB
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


def test_preparation_stops_when_a_release_returns_no_memory(monkeypatch):
    import studio.l3_interface_adapters.api.resource_admission as module
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
    estimates.estimate.return_value = 40
    release = Mock(return_value=True)
    ticks = iter(range(1000))
    monkeypatch.setattr(module.time, "sleep", Mock())
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks) * 0.1)
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(False),
        expendable_gib=lambda backend: 22,
        release_expendable=release,
    )

    admission.prepare({"backend": "model"})

    release.assert_called_once_with("model")


def test_admission_refuses_before_a_release_when_no_release_could_make_room():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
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
    estimates.estimate.return_value = 40
    release = Mock(return_value=True)
    ticks = iter(range(1000))
    monkeypatch.setattr(module.time, "sleep", Mock())
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks) * 0.1)
    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 30,
        release_evictable=release,
    )

    with pytest.raises(InsufficientMemory, match=r"about 20\.0 GiB"):
        admission.prepare({"backend": "model"})
    release.assert_called_once_with("model")


def test_cancellation_ends_reclamation_before_the_next_release():
    from studio.l1_entities.errors import Cancelled
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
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
    estimates.estimate.return_value = 40
    checks = []

    def should_stop():
        checks.append(True)
        return len(checks) > 1

    admission = module.ResourceAdmission(
        lambda: (128 * GIB, 20 * GIB),
        estimates,
        InMemoryStudioSettingsGateway(True),
        evictable_gib=lambda backend: 60,
        release_evictable=lambda backend: True,
    )

    with pytest.raises(Cancelled):
        admission.prepare({"backend": "model"}, should_stop=should_stop)
    assert len(checks) == 2


def test_a_request_larger_than_the_machine_is_refused_before_any_release():
    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway

    estimates = Mock()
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
