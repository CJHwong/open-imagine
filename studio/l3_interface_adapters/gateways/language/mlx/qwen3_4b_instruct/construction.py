"""Composition factory for language/mlx/qwen3_4b_instruct: a text-only prompt writer."""

from dataclasses import replace

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)

BACKEND_ID = "qwen3_4b_instruct"
REPO = "mlx-community/Qwen3-4B-Instruct-2507-4bit"

# Peak memory 4.14 GiB in a 4.4k-token Enhance (M5 Pro 64 GB, mlx 0.32.2, mlx-vlm 0.7.3, 2026-12-11).
CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Qwen3 4B Instruct",
    description="A small text-only model, 4-bit, about 2.1 GB. The fastest prompt writer; it reads no pictures.",
    inputs=("text",),
    max_images=0,
    context_tokens=32_768,
    max_output_tokens=1_536,
    resident_gib=4.2,
)

# The model card's recommended sampling for the non-thinking Instruct-2507 build.
SAMPLING = {"temperature": 0.7, "top_p": 0.8, "top_k": 20}


def qwen3_4b_language_model(config: ModelConfigurationGateway, **_) -> MlxVlmLanguageModelGateway:
    section = config.backend(BACKEND_ID)
    capabilities = CAPABILITIES
    if section.get("max_tokens"):
        capabilities = replace(CAPABILITIES, max_output_tokens=int(section["max_tokens"]))
    return MlxVlmLanguageModelGateway(capabilities, str(section.get("repo") or REPO), SAMPLING)


PROVIDER = ModelProvider(
    BACKEND_ID,
    "language",
    qwen3_4b_language_model,
    settings=((BACKEND_ID, frozenset({"repo", "max_tokens"})),),
    resident_gib=CAPABILITIES.resident_gib,
    resident_gib_for_config=lambda config: resident_gib(config),
)


def resident_gib(config: ModelConfigurationGateway) -> float | None:
    """The measured footprint holds for the default weights only. Other weights in `repo` are
    unmeasured, so a boundary policy never keeps them beside another model."""
    repo = config.backend(BACKEND_ID).get("repo")
    return CAPABILITIES.resident_gib if not repo or repo == REPO else None
