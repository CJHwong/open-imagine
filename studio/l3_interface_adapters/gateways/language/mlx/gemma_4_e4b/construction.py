"""Composition factory for language/mlx/gemma_4_e4b: a prompt writer that reads text and pictures."""

from dataclasses import replace

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)

BACKEND_ID = "gemma_4_e4b"
REPO = "mlx-community/gemma-4-e4b-it-4bit"

# Peak memory 6.18 GiB in a 7.1k-token Ref2VA Refine (Apple M1 Pro, 32 GB, mlx-vlm 0.7.3, 2026-12-12).
# With 9 pictures the peak is the same, 6.18 GiB (same machine, 2026-12-13).
# A request with pictures cannot use the prefix cache, so the model reads the whole guide
# again. The caller sends pictures only when it wants the model to read them.
CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Gemma 4 E4B",
    description="A small Gemma 4 model, 4-bit, about 5.2 GB. It writes only the sections that change. It reads up to 9 pictures.",
    inputs=("text", "image"),
    max_images=9,
    context_tokens=32_768,
    max_output_tokens=1_536,
    resident_gib=6.3,
)

# Gemma 4's own generation config.
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}

# Gemma 4 can write a thought block, also when the request does not turn thinking on.
THOUGHT_MARKS = ("<|channel>", "<channel|>")


def gemma4_e4b_language_model(config: ModelConfigurationGateway, **_) -> MlxVlmLanguageModelGateway:
    section = config.backend(BACKEND_ID)
    capabilities = CAPABILITIES
    if section.get("max_tokens"):
        capabilities = replace(CAPABILITIES, max_output_tokens=int(section["max_tokens"]))
    # Gemma 4 has sliding-window layers, so its prefix cache needs checkpoints.
    return MlxVlmLanguageModelGateway(
        capabilities,
        str(section.get("repo") or REPO),
        SAMPLING,
        checkpoint_cache=True,
        thought_marks=THOUGHT_MARKS,
    )


PROVIDER = ModelProvider(
    BACKEND_ID,
    "language",
    gemma4_e4b_language_model,
    settings=((BACKEND_ID, frozenset({"repo", "max_tokens"})),),
    resident_gib=CAPABILITIES.resident_gib,
    resident_gib_for_config=lambda config: resident_gib(config),
)


def resident_gib(config: ModelConfigurationGateway) -> float | None:
    """The measured footprint holds for the default weights only. Other weights in `repo` are
    unmeasured, so a boundary policy never keeps them beside another model."""
    repo = config.backend(BACKEND_ID).get("repo")
    return CAPABILITIES.resident_gib if not repo or repo == REPO else None
