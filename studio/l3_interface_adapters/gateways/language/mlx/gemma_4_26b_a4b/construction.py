"""Composition factory for language/mlx/gemma_4_26b_a4b: a prompt writer that reads text and pictures."""

from dataclasses import replace

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)

BACKEND_ID = "gemma_4_26b_a4b"
REPO = "mlx-community/gemma-4-26b-a4b-it-4bit"

# Peak memory 16.63 to 17.42 GiB in a Ref2VA request of 6.4k to 7.3k tokens (Apple M5 Pro, 64 GB,
# mlx-vlm 0.7.3, 2026-12-14). With pictures the peak is higher: 18.37 GiB with 1 picture,
# 20.06 GiB with 9. `resident_gib` stays the footprint of a text request.
# A request with pictures cannot use the prefix cache, so the model reads the whole guide
# again. The caller sends pictures only when it wants the model to read them.
CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Gemma 4 26B-A4B",
    description="A Gemma 4 mixture-of-experts model, 4-bit, about 15 GB. It writes only the sections that change. It reads up to 9 pictures.",
    inputs=("text", "image"),
    max_images=9,
    context_tokens=32_768,
    max_output_tokens=1_536,
    resident_gib=17.5,
)

# Gemma 4's own generation config.
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}

# Gemma 4 can write a thought block, also when the request does not turn thinking on.
THOUGHT_MARKS = ("<|channel>", "<channel|>")


def gemma4_26b_a4b_language_model(config: ModelConfigurationGateway, **_) -> MlxVlmLanguageModelGateway:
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
    gemma4_26b_a4b_language_model,
    settings=((BACKEND_ID, frozenset({"repo", "max_tokens"})),),
    resident_gib=CAPABILITIES.resident_gib,
    resident_gib_for_config=lambda config: resident_gib(config),
)


def resident_gib(config: ModelConfigurationGateway) -> float | None:
    """The measured footprint holds for the default weights only. Other weights in `repo` are
    unmeasured, so a boundary policy never keeps them beside another model."""
    repo = config.backend(BACKEND_ID).get("repo")
    return CAPABILITIES.resident_gib if not repo or repo == REPO else None
