"""Composition factory for language/mlx/gemma_3_12b: a native multimodal prompt writer."""

from dataclasses import replace

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)

BACKEND_ID = "gemma_3_12b"
REPO = "mlx-community/gemma-3-12b-it-4bit"

# Peak memory 9.60 GiB in a 4.5k-token Enhance, 9.14 GiB in Ref2VA with one picture
# (M5 Pro 64 GB, mlx 0.32.2, mlx-vlm 0.7.3, 2026-12-11).
CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Gemma 3 12B",
    description="A native multimodal model, 4-bit, about 7.5 GB. Its own vision tower reads up to 4 pictures.",
    inputs=("text", "image"),
    max_images=4,
    context_tokens=32_768,
    max_output_tokens=1_536,
    resident_gib=9.7,
)

# Gemma 3's own generation config.
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}


def gemma3_language_model(config: ModelConfigurationGateway, **_) -> MlxVlmLanguageModelGateway:
    section = config.backend(BACKEND_ID)
    capabilities = CAPABILITIES
    if section.get("max_tokens"):
        capabilities = replace(CAPABILITIES, max_output_tokens=int(section["max_tokens"]))
    return MlxVlmLanguageModelGateway(capabilities, str(section.get("repo") or REPO), SAMPLING)


PROVIDER = ModelProvider(
    BACKEND_ID,
    "language",
    gemma3_language_model,
    settings=((BACKEND_ID, frozenset({"repo", "max_tokens"})),),
    resident_gib=CAPABILITIES.resident_gib,
    resident_gib_for_config=lambda config: resident_gib(config),
)


def resident_gib(config: ModelConfigurationGateway) -> float | None:
    """The measured footprint holds for the default weights only. Other weights in `repo` are
    unmeasured, so a boundary policy never keeps them beside another model."""
    repo = config.backend(BACKEND_ID).get("repo")
    return CAPABILITIES.resident_gib if not repo or repo == REPO else None
