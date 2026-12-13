from unittest.mock import Mock

import pytest

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.plugins import GatewayModelRegistration
from tests.support.plugins import entry, install


def test_a_language_plugin_cannot_register_a_separate_rewriter(monkeypatch):
    create, rewriter = Mock(), Mock()
    registration = GatewayModelRegistration(LanguageCapabilities("writer", "Writer"), create, rewriter)
    installed = install(monkeypatch, [entry("language", "writer", registration)])

    with pytest.raises(ModelConfigurationError, match="a language model writes prompts itself and takes no rewriter"):
        installed.declaration("language", "writer")

    create.assert_not_called()
    rewriter.assert_not_called()
