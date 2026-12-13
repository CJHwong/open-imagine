from unittest.mock import Mock

import pytest

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.mlx.gemma_4_26b_a4b import construction


@pytest.mark.parametrize(
    "settings, repo, max_tokens",
    [
        ({}, "mlx-community/gemma-4-26b-a4b-it-4bit", 1536),
        ({"repo": "/weights/gemma", "max_tokens": 320}, "/weights/gemma", 320),
    ],
)
def test_gemma_4_reads_text_only_and_uses_the_checkpoint_cache(monkeypatch, settings, repo, max_tokens):
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = settings
    runtime = Mock()
    monkeypatch.setattr(construction, "MlxVlmLanguageModelGateway", runtime)

    assert construction.gemma4_26b_a4b_language_model(config) is runtime.return_value

    config.backend.assert_called_once_with("gemma_4_26b_a4b")
    caps, weights, sampling = runtime.call_args.args
    assert caps.backend_id == "gemma_4_26b_a4b"
    assert not caps.reads_images and caps.max_images == 0
    assert caps.max_output_tokens == max_tokens
    assert weights == repo
    assert sampling == {"temperature": 1.0, "top_p": 0.95, "top_k": 64}
    assert runtime.call_args.kwargs == {"checkpoint_cache": True, "thought_marks": ("<|channel>", "<channel|>")}


@pytest.mark.parametrize(
    "settings, expected",
    [
        pytest.param({}, 17.5, id="implicit-default"),
        pytest.param({"repo": "mlx-community/gemma-4-26b-a4b-it-4bit"}, 17.5, id="explicit-default"),
        pytest.param({"repo": "/weights/gemma"}, None, id="overridden-repo"),
    ],
)
def test_resident_estimate_applies_only_to_the_default_repo(settings, expected):
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = settings
    estimate = construction.PROVIDER.resident_gib_for_config
    assert estimate is not None

    assert estimate(config) == expected
