"""Build a language model that a plugin declares as data, on the studio's mlx-vlm runtime.

The gateway takes its identity from the record, as `image/qwen_checkpoint` does: the plugin
brings weights and a capability declaration, and the host brings the engine.
"""

from dataclasses import replace

from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)
from studio.l3_interface_adapters.gateways.model_registration.mlx_language_checkpoint_validation import capabilities
from studio.plugins.mlx_language_checkpoint_registration import MlxLanguageCheckpointRegistration


def mlx_language_checkpoint(
    config: ModelConfigurationGateway, *, checkpoint: MlxLanguageCheckpointRegistration, **_
) -> MlxVlmLanguageModelGateway:
    section = config.backend(checkpoint.backend_id)
    declared = capabilities(checkpoint)
    if section.get("max_tokens"):
        declared = replace(declared, max_output_tokens=int(section["max_tokens"]))
    return MlxVlmLanguageModelGateway(declared, str(section.get("repo") or checkpoint.repo), dict(checkpoint.sampling))
