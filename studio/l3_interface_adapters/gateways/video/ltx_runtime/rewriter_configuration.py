"""LTX's shared enhancer belongs to one Studio instance."""

from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.video.gemma3.gemma3_prompt_rewriter_gateway import (
    Gemma3PromptRewriterGateway,
)
from studio.l3_interface_adapters.gateways.video.gemma3.prompt_enhancer import CHILD, Gemma3PromptEnhancer
from studio.l3_interface_adapters.gateways.video.shared.engine_paths import WRAPPER


def enhancer(services):
    key = "ltx_prompt_enhancer"
    if key not in services.shared:
        services.shared[key] = Gemma3PromptEnhancer(services.run_process)
    return services.shared[key]


def build_rewriter(config, backend_id, *, services):
    return Gemma3PromptRewriterGateway(enhancer(services))


def environments(config):
    """The engine wrapper, unless `[mlx_video].cli_path` runs an installed engine, and the
    enhancer, which the rewriter starts on every LTX model."""
    enhancer_environment = engine_environment(CHILD, label="Rewriter engine")
    if config.backend("mlx_video").get("cli_path"):
        return (enhancer_environment,)
    return (engine_environment(WRAPPER), enhancer_environment)
