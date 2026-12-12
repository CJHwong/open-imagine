"""A catalog can admit new estimators without knowing their model or runtime."""

import sys
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InsufficientMemory
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.api.resource_admission import GIB, ResourceAdmission
from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import CatalogMemoryEstimateGateway


def test_the_machine_probe_reads_the_soc_and_falls_back_empty(monkeypatch):
    from types import SimpleNamespace

    from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog

    monkeypatch.setattr(
        memory_catalog.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout="Apple M5 Pro\n")
    )
    assert memory_catalog._machine_name() == "Apple M5 Pro"

    def missing(*args, **kwargs):
        raise OSError("no sysctl")

    monkeypatch.setattr(memory_catalog.subprocess, "run", missing)
    assert memory_catalog._machine_name() == ""


def test_the_machine_probe_uses_the_resolved_path_then_the_system_fallback(monkeypatch):
    from types import SimpleNamespace

    from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog

    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(stdout="Apple M5 Pro\n")

    monkeypatch.setattr(memory_catalog.subprocess, "run", run)
    monkeypatch.setattr(memory_catalog.shutil, "which", lambda name: "/opt/homebrew/bin/sysctl")
    assert memory_catalog._machine_name() == "Apple M5 Pro"
    assert commands[-1] == ["/opt/homebrew/bin/sysctl", "-n", "machdep.cpu.brand_string"]

    monkeypatch.setattr(memory_catalog.shutil, "which", lambda name: None)
    assert memory_catalog._machine_name() == "Apple M5 Pro"
    assert commands[-1] == ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]


def test_the_host_probe_runs_once_when_the_catalog_is_built(monkeypatch):
    from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog

    monkeypatch.setattr(memory_catalog.sys, "platform", "darwin")
    calls = []

    def probe():
        calls.append(1)
        return "Apple M5 Pro"

    catalog = CatalogMemoryEstimateGateway(
        {("image", "new_model"): lambda payload: 12.0},
        machine="Apple M5 Pro",
        machine_name=probe,
    )
    assert calls == [1]

    assert catalog.estimate({"kind": "image", "backend": "new_model", "mode": "generate"}, 64) == 12.0
    assert catalog.estimate({"kind": "image", "backend": "new_model", "mode": "generate"}, 64) == 12.0
    assert calls == [1]


def test_custom_estimator_is_selected_without_importing_a_model(monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "darwin"
    )
    estimator = Mock(return_value=12.0)
    catalog = CatalogMemoryEstimateGateway({("image", "new_model"): estimator})
    request = {"kind": "image", "backend": "new_model", "mode": "edit"}
    ResourceAdmission(lambda: (64 * GIB, 32 * GIB), catalog, InMemoryStudioSettingsGateway(True))(request)
    estimator.assert_called_once_with(request)
    with pytest.raises(InsufficientMemory, match=r"12\.0 GiB"):
        ResourceAdmission(lambda: (64 * GIB, 16 * GIB), catalog, InMemoryStudioSettingsGateway(True))(request)


def test_unmeasured_models_do_not_call_an_unrelated_estimator(monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "darwin"
    )
    estimator = Mock(side_effect=AssertionError("wrong estimator"))
    catalog = CatalogMemoryEstimateGateway({("image", "other"): estimator})
    assert catalog.estimate({"kind": "image", "backend": "unmeasured"}, 64) is None
    estimator.assert_not_called()


def test_a_calibrated_host_tolerates_a_small_total_memory_difference(monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "linux"
    )
    catalog = CatalogMemoryEstimateGateway(
        {("image", "spark_model"): Mock(return_value=10.0)},
        platform="linux",
        total_memory_gib=121.687,
        tolerance_gib=0.5,
    )
    request = {"kind": "image", "backend": "spark_model", "mode": "generate"}

    assert catalog.estimate(request, 121.4) == 10.0
    assert catalog.estimate(request, 121.0) is None
    assert catalog.estimate(request, 64.0) is None


def ceiling_catalog(monkeypatch, machine="Apple M5 Pro", ceiling=lambda payload: payload.get("figure")):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "darwin"
    )
    return CatalogMemoryEstimateGateway(
        {}, ceilings={("video", "clip_model"): ceiling}, machine="Apple M5 Pro", machine_name=lambda: machine
    )


def test_a_ceiling_figure_applies_only_on_the_calibrated_machine_and_size(monkeypatch):
    request = {"kind": "video", "backend": "clip_model", "figure": 66.5}

    assert ceiling_catalog(monkeypatch).ceiling(request, lambda: 64.0) == 66.5
    assert ceiling_catalog(monkeypatch).ceiling(request, lambda: 128.0) is None
    assert ceiling_catalog(monkeypatch).ceiling(request, lambda: 32.0) is None
    assert ceiling_catalog(monkeypatch, machine="Apple M5 Max").ceiling(request, lambda: 64.0) is None
    assert ceiling_catalog(monkeypatch, machine="").ceiling(request, lambda: 64.0) is None
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "linux"
    )
    assert (
        CatalogMemoryEstimateGateway({}, ceilings={("video", "clip_model"): lambda payload: 66.5}).ceiling(
            request, lambda: 64.0
        )
        is None
    )


def test_a_model_without_a_ceiling_has_none_and_its_estimate_is_not_a_ceiling(monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway.sys.platform", "darwin"
    )
    catalog = CatalogMemoryEstimateGateway({("video", "other"): lambda payload: 99.0})

    assert catalog.ceiling({"kind": "video", "backend": "other"}, lambda: 64.0) is None
    assert catalog.ceiling({"kind": "video", "backend": "unknown"}, lambda: 64.0) is None


def test_a_batch_takes_the_largest_ceiling_figure_of_its_items(monkeypatch):
    catalog = ceiling_catalog(monkeypatch)
    batch = {"kind": "video", "backend": "clip_model", "items": [{"figure": 30.0}, {}, {"figure": 66.5}]}

    assert catalog.ceiling(batch, lambda: 64.0) == 66.5
    assert catalog.ceiling({**batch, "items": [{}, {}]}, lambda: 64.0) is None
    assert catalog.ceiling({**batch, "items": [None]}, lambda: 64.0) is None


def test_a_request_without_a_ceiling_figure_reads_no_memory_total(monkeypatch):
    def probe():
        raise AssertionError("no figure, so no total")

    assert ceiling_catalog(monkeypatch).ceiling({"kind": "video", "backend": "clip_model"}, probe) is None
    assert ceiling_catalog(monkeypatch).ceiling({"kind": "image", "backend": "other"}, probe) is None


@pytest.mark.parametrize(("second", "bounded"), ((Bounded(12.0), True), (12.0, False), (None, False)))
def test_a_batch_figure_stays_bounded_when_any_item_is(second, bounded):
    figures = {"a": 10.0, "b": second}
    catalog = CatalogMemoryEstimateGateway(
        {("image", "any"): lambda payload: figures[str(payload["id"])]}, platform=sys.platform
    )
    payload = {"kind": "image", "backend": "any", "items": [{"id": "a"}, {"id": "b"}]}

    figure = catalog.estimate(payload, 64.0)

    assert isinstance(figure, Bounded) is bounded
    assert figure == pytest.approx(max(10.0, second or 0) + 0.125)
