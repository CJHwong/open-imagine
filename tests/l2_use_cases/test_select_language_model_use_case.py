import threading
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import BackendBusy, InvalidJob
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l2_use_cases.select_language_model_use_case import SelectLanguageModelUseCase
from studio.l3_interface_adapters.gateways.in_memory.language_model_catalog_gateway import (
    InMemoryLanguageModelCatalogGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway


@pytest.fixture
def selection():
    models = {name: StubLanguageModelGateway(LanguageCapabilities(name, name.title())) for name in ("first", "second")}
    models["first"].load()
    catalog = InMemoryLanguageModelCatalogGateway(models, "first")
    profiles = Mock(spec=PromptProfileGateway)
    profiles.profiles.return_value = (PROFILE,)
    residency = Mock(spec=ModelResidencyGateway)
    residency.free.side_effect = lambda name: models[name].release()
    lock = threading.Lock()
    return SelectLanguageModelUseCase(catalog, profiles, residency, lock), residency, lock


def test_switching_frees_the_previous_model_and_describes_both_without_loading_the_new_one(selection):
    use_case, residency, lock = selection
    assert [entry.loaded for entry in use_case.describe().models] == [True, False]

    description = use_case.select("second")

    residency.free.assert_called_once_with("first")
    assert description.selected == "second"
    assert [entry.capabilities.backend_id for entry in description.models] == ["first", "second"]
    assert [entry.loaded for entry in description.models] == [False, False]
    assert description.profiles == (PROFILE,)
    assert not lock.locked()


def test_selecting_the_same_model_keeps_it_warm(selection):
    use_case, residency, _ = selection
    assert use_case.select("first").models[0].loaded is True
    residency.free.assert_not_called()


def test_switching_releases_a_previous_model_that_residency_did_not_free(selection):
    use_case, residency, _ = selection
    residency.free.side_effect = None
    assert use_case.describe().models[0].loaded

    description = use_case.select("second")

    residency.free.assert_called_once_with("first")
    assert description.selected == "second"
    assert [entry.loaded for entry in description.models] == [False, False]


def test_unknown_model_lists_the_choices(selection):
    use_case, residency, _ = selection
    with pytest.raises(InvalidJob, match=r"No language model called missing. Offered: first, second"):
        use_case.select("missing")
    assert use_case.describe().selected == "first"
    residency.free.assert_not_called()


def test_busy_engine_prevents_switching_or_freeing_a_model(selection):
    use_case, residency, lock = selection
    with lock, pytest.raises(BackendBusy):
        use_case.select("second")
    assert use_case.describe().selected == "first"
    residency.free.assert_not_called()


def test_a_switch_takes_the_operation_slot_when_the_slot_is_free(selection):
    use_case, residency, lock = selection
    operations = InMemoryOperationGateway(max_queue=8)
    with_queue = SelectLanguageModelUseCase(
        use_case._catalog, use_case._profiles, residency, lock, operations=operations
    )

    assert with_queue.select("second").selected == "second"

    assert not operations.busy()
    residency.free.assert_called_once_with("first")
    assert not lock.locked()


def test_a_queued_operation_keeps_the_slot_and_the_switch_is_refused(selection):
    use_case, residency, lock = selection
    operations = InMemoryOperationGateway(max_queue=8)
    operations.begin({"kind": "image", "workspace": "image", "mode": "generate"})
    video = operations.begin({"kind": "video", "workspace": "video", "mode": "generate"}, queued=True)
    with_queue = SelectLanguageModelUseCase(
        use_case._catalog, use_case._profiles, residency, lock, operations=operations
    )

    with pytest.raises(BackendBusy, match="studio is busy"):
        with_queue.select("second")

    assert operations.get(video["id"])["status"] == "queued"
    residency.free.assert_not_called()
    assert not lock.locked()
