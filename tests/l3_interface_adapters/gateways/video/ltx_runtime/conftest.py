import pytest

from studio.l3_interface_adapters.gateways.video.ltx_runtime import runner


@pytest.fixture(autouse=True)
def hub_cache_holds_every_model(monkeypatch):
    """A hub model's runs read its cached snapshot. These tests own no cache, so each
    repository stands in a folder named after it."""
    monkeypatch.setattr(runner, "cached_snapshot", lambda repository, patterns=None: f"/hub/snapshots/{repository}")
