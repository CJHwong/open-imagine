"""Composition factory for language/cuda/gemma_4_e4b: a prompt writer that reads text and pictures."""

from dataclasses import replace

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.language.cuda.construction import (
    environments,
    language_child_command,
    weights_assets,
)
from studio.l3_interface_adapters.gateways.language.cuda.cuda_language_model_gateway import (
    CudaLanguageModelGateway,
)
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

BACKEND_ID = "gemma_4_e4b"
REPO = "google/gemma-4-E4B-it"

# The repository holds one safetensors file of 15,992,595,884 bytes, 14.89 GiB (checked
# 2026-12-14, revision 4ecc2ba63bcac23ba4a767fc87025b1450f84c9c). It is not sharded, so there
# is no index: the weight total is that file's size. The credit is the weight total only.
# No CUDA run has measured the idle peak. The budget allows for the vision tower, the context
# and the answer, as Gemma 3's does, and it is an allowance, not a measurement.
RESIDENT_GIB = 20.0
RESIDENT_CREDIT_GIB = 14.9

CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Gemma 4 E4B",
    description="A Gemma 4 model at bf16 on CUDA. It writes only the sections that change. It reads up to 9 pictures.",
    inputs=("text", "image"),
    max_images=9,
    context_tokens=32_768,
    max_output_tokens=1_536,
    engine="cuda",
    resident_gib=RESIDENT_GIB,
)

# Gemma 4's own generation config.
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}


def gemma4_e4b_language_model(config: ModelConfigurationGateway, **_) -> CudaLanguageModelGateway:
    section = config.backend(BACKEND_ID)
    capabilities = CAPABILITIES
    if section.get("max_tokens"):
        capabilities = replace(CAPABILITIES, max_output_tokens=int(section["max_tokens"]))
    repo = str(section.get("repo") or REPO)
    # Gemma 4 can write a thought block, so the child turns thinking off and removes one.
    command = language_child_command(repo, vision=True, thoughts=True)
    return CudaLanguageModelGateway(
        capabilities,
        repo,
        SAMPLING,
        StdioChild(command),
        StdioChild([*command, "--allow-download"]),
    )


PROVIDER = ModelProvider(
    BACKEND_ID,
    "language",
    gemma4_e4b_language_model,
    settings=((BACKEND_ID, frozenset({"repo", "max_tokens"})),),
    engine="cuda",
    storage_assets=weights_assets(BACKEND_ID, REPO),
    environments=environments,
    resident_gib=RESIDENT_GIB,
    resident_credit_gib=RESIDENT_CREDIT_GIB,
    resident_gib_for_config=lambda config: resident_gib(config),
    resident_credit_gib_for_config=lambda config: resident_credit_gib(config),
)


def resident_gib(config: ModelConfigurationGateway) -> float | None:
    """The budget holds for the default weights only."""
    return RESIDENT_GIB if _default_repo(config) else None


def resident_credit_gib(config: ModelConfigurationGateway) -> float | None:
    """The weight lower bound holds for the default weights only."""
    return RESIDENT_CREDIT_GIB if _default_repo(config) else None


def _default_repo(config: ModelConfigurationGateway) -> bool:
    repo = config.backend(BACKEND_ID).get("repo")
    return not repo or repo == REPO
