from unittest.mock import Mock

import pytest

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.mlx_checkpoint import construction
from studio.plugins.language import MlxLanguageCheckpointRegistration


@pytest.mark.parametrize(
    "settings, repo, max_tokens",
    [({}, "owner/custom", 512), ({"repo": "/weights/local", "max_tokens": 256}, "/weights/local", 256)],
)
def test_plugin_checkpoint_keeps_its_identity_and_accepts_local_overrides(monkeypatch, settings, repo, max_tokens):
    checkpoint = MlxLanguageCheckpointRegistration(
        "custom",
        "Custom",
        "owner/custom",
        max_output_tokens=512,
        sampling=(("temperature", 0.5),),
        images=True,
        max_images=2,
    )
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = settings
    runtime = Mock()
    monkeypatch.setattr(construction, "MlxVlmLanguageModelGateway", runtime)

    assert construction.mlx_language_checkpoint(config, checkpoint=checkpoint) is runtime.return_value

    config.backend.assert_called_once_with("custom")
    caps, weights, sampling = runtime.call_args.args
    assert (caps.backend_id, caps.name, caps.max_images) == ("custom", "Custom", 2)
    assert caps.reads_images and caps.max_output_tokens == max_tokens
    assert weights == repo
    assert sampling == {"temperature": 0.5}
