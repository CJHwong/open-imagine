"""A host without uv cannot start the MiniMax H3-Image child."""

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image import construction


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        construction.uv_launcher()


def test_the_parent_uv_is_used(monkeypatch):
    monkeypatch.setenv("UV", "/from/parent/uv")
    assert construction.uv_launcher() == "/from/parent/uv"
