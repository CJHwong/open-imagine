from unittest.mock import Mock

import pytest

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.mlx.qwen3_4b_instruct import construction


@pytest.mark.parametrize(
    "settings, repo, max_tokens",
    [
        ({}, "mlx-community/Qwen3-4B-Instruct-2507-4bit", 1536),
        ({"repo": "/weights/qwen", "max_tokens": 640}, "/weights/qwen", 640),
    ],
)
def test_qwen_uses_text_only_capabilities_and_its_own_defaults(monkeypatch, settings, repo, max_tokens):
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = settings
    runtime = Mock()
    monkeypatch.setattr(construction, "MlxVlmLanguageModelGateway", runtime)

    assert construction.qwen3_4b_language_model(config) is runtime.return_value

    config.backend.assert_called_once_with("qwen3_4b_instruct")
    caps, weights, sampling = runtime.call_args.args
    assert caps.backend_id == "qwen3_4b_instruct"
    assert not caps.reads_images and caps.max_images == 0
    assert caps.max_output_tokens == max_tokens
    assert weights == repo
    assert sampling == {"temperature": 0.7, "top_p": 0.8, "top_k": 20}


@pytest.mark.parametrize(
    "settings, expected",
    [
        pytest.param({}, 4.2, id="implicit-default"),
        pytest.param({"repo": "mlx-community/Qwen3-4B-Instruct-2507-4bit"}, 4.2, id="explicit-default"),
        pytest.param({"repo": "/weights/qwen"}, None, id="overridden-repo"),
    ],
)
def test_resident_estimate_applies_only_to_the_default_repo(settings, expected):
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = settings
    estimate = construction.PROVIDER.resident_gib_for_config
    assert estimate is not None

    assert estimate(config) == expected
