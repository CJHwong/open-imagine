from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import UnknownBackend
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l3_interface_adapters.gateways.in_memory.language_model_catalog_gateway import (
    InMemoryLanguageModelCatalogGateway,
)


def test_the_catalog_keeps_order_supports_selection_and_refuses_unoffered_models():
    first, second = Mock(spec=LanguageModelGateway), Mock(spec=LanguageModelGateway)
    catalog = InMemoryLanguageModelCatalogGateway({"first": first, "second": second}, default_id="second")
    assert catalog.ids() == ("first", "second")
    assert catalog.active_id() == "second"
    assert catalog.get("first") is first
    catalog.select("first")
    assert catalog.active_id() == "first"
    with pytest.raises(UnknownBackend, match="missing"):
        catalog.select("missing")
    assert catalog.active_id() == "first"
    first.load.assert_not_called()
    second.load.assert_not_called()


def test_the_catalog_falls_back_to_the_first_offered_model_or_no_selection():
    first = Mock(spec=LanguageModelGateway)
    assert InMemoryLanguageModelCatalogGateway({"first": first}, default_id="missing").active_id() == "first"
    assert InMemoryLanguageModelCatalogGateway({}).active_id() == ""
