"""Composition factory for language/cuda/qwen3_4b_instruct: a text-only prompt writer."""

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

BACKEND_ID = "qwen3_4b_instruct"
REPO = "Qwen/Qwen3-4B-Instruct-2507"

# A bf16 load held 7.49 GiB on the DGX Spark; the budget allows for a longer guide and answer.
RESIDENT_GIB = 9.0
RESIDENT_CREDIT_GIB = 7.5

CAPABILITIES = LanguageCapabilities(
    backend_id=BACKEND_ID,
    name="Qwen3 4B Instruct",
    description="A small text-only model at bf16 on CUDA. The fastest prompt writer; it reads no pictures.",
    inputs=("text",),
    max_images=0,
    context_tokens=32_768,
    max_output_tokens=1_536,
    engine="cuda",
    resident_gib=RESIDENT_GIB,
)

# The model card's recommended sampling for the non-thinking Instruct-2507 build.
SAMPLING = {"temperature": 0.7, "top_p": 0.8, "top_k": 20}


def qwen3_4b_language_model(config: ModelConfigurationGateway, **_) -> CudaLanguageModelGateway:
    section = config.backend(BACKEND_ID)
    capabilities = CAPABILITIES
    if section.get("max_tokens"):
        capabilities = replace(CAPABILITIES, max_output_tokens=int(section["max_tokens"]))
    repo = str(section.get("repo") or REPO)
    command = language_child_command(repo, vision=False)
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
    qwen3_4b_language_model,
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
    """The measured figure holds for the default weights only."""
    return RESIDENT_GIB if _default_repo(config) else None


def resident_credit_gib(config: ModelConfigurationGateway) -> float | None:
    return RESIDENT_CREDIT_GIB if _default_repo(config) else None


def _default_repo(config: ModelConfigurationGateway) -> bool:
    repo = config.backend(BACKEND_ID).get("repo")
    return not repo or repo == REPO
