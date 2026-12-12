"""The rewriter factory shared by the Qwen image checkpoints."""

from unittest.mock import Mock

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter import Qwen21Rewriter
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
    build_rewriter,
    rewriter_cache,
)
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway


def configured_cards():
    config = Mock()
    config.backend.return_value = {
        "rewrite_generate_model": "Qwen/PE-T2I",
        "rewrite_edit_model": "Qwen/PE-I2I",
    }
    return config


def bare_config():
    config = Mock()
    config.backend.return_value = {}
    return config


def test_build_rewriter_uses_the_configured_cards():
    assert isinstance(build_rewriter(configured_cards(), "qwen_image_2_1"), Qwen21Rewriter)


def test_build_rewriter_falls_back_to_the_no_op():
    assert isinstance(build_rewriter(bare_config(), "qwen_image_2_1"), NoPromptRewriterGateway)


@pytest.mark.parametrize("invalid_bits", [True, 7])
def test_rewriter_rejects_an_invalid_quantization_setting(invalid_bits):
    config = configured_cards()
    config.backend.return_value["rewrite_quantize"] = invalid_bits

    with pytest.raises(ModelConfigurationError, match=r"rewrite_quantize under \[qwen_image_2_1\]"):
        build_rewriter(config, "qwen_image_2_1")


def test_rewriter_cache_names_the_configured_modes():
    assert rewriter_cache(configured_cards(), "qwen_image_2_1").startswith("Rewriters: ")
    assert rewriter_cache(bare_config(), "qwen_image_2_1") == ""


def test_a_rewriter_without_a_seed_samples_as_it_always_did():
    assert build_rewriter(configured_cards(), "qwen_image_2_1")._seed is None


@pytest.mark.parametrize("seed", [0, 7, 2**32 - 1])
def test_a_configured_seed_reaches_the_rewriter(seed):
    config = configured_cards()
    config.backend.return_value["rewrite_seed"] = seed

    assert build_rewriter(config, "qwen_image_2_1")._seed == seed


@pytest.mark.parametrize("seed", [True, -1, 2**32, 1.5, "7"])
def test_a_seed_outside_what_both_samplers_take_is_refused(seed):
    config = configured_cards()
    config.backend.return_value["rewrite_seed"] = seed

    with pytest.raises(ModelConfigurationError, match=r"rewrite_seed under \[qwen_image_2_1\] must be a whole number"):
        build_rewriter(config, "qwen_image_2_1")
