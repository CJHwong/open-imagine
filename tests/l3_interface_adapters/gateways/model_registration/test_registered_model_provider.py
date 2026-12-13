import pytest

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)
from studio.l3_interface_adapters.gateways.model_registration.registered_model_provider import registered_model_provider
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway
from studio.l4_frameworks_and_drivers.config import Config
from studio.plugins import GatewayModelRegistration
from studio.plugins.language import MlxLanguageCheckpointRegistration
from tests.support.plugins import entry, install


@pytest.mark.parametrize("stub, gateway_type", [(False, MlxVlmLanguageModelGateway), (True, StubLanguageModelGateway)])
def test_installed_language_checkpoint_builds_the_requested_gateway_without_loading_weights(
    monkeypatch, stub, gateway_type
):
    record = MlxLanguageCheckpointRegistration(
        "writer", "Writer", "owner/writer", images=True, max_images=2, resident_gib=3.0
    )
    plugin = entry("language", "writer", record)
    assert plugin.group == "open_imagine.models.language"
    installed = install(monkeypatch, [plugin])
    assert installed.ids("language") == ("writer",)
    plugin.load.assert_not_called()
    provider = registered_model_provider(installed, "language", "writer", None)

    gateway = provider.create(Config("fake", ("fake",), "video", (), {}), stub=stub)

    plugin.load.assert_called_once_with()
    assert isinstance(gateway, gateway_type)
    assert not gateway.is_loaded()
    assert gateway.capabilities().backend_id == "writer"
    assert gateway.capabilities().reads_images
    assert gateway.capabilities().max_images == 2
    assert provider.resident_gib == 3.0
    assert provider.rewriter is None


def test_registered_language_gateway_keeps_its_declared_engine(monkeypatch):
    capabilities = LanguageCapabilities("writer", "Writer", engine="cuda")
    record = GatewayModelRegistration(capabilities, lambda _: StubLanguageModelGateway(capabilities))
    installed = install(monkeypatch, [entry("language", "writer", record)])

    provider = registered_model_provider(installed, "language", "writer", None)

    assert provider.engine == "cuda"
