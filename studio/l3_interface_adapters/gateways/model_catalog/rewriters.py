"""Build rewriters through the selected model providers."""

from studio.l3_interface_adapters.gateways.model_catalog.registry import host_providers
from studio.l3_interface_adapters.gateways.model_registration.registered_model_provider import (
    registered_model_provider,
)
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l3_interface_adapters.gateways.stub.prompt_rewriter_gateway import StubPromptRewriterGateway


def build_rewriters(config, plugins=None, stub=False, *, execute_process, kind="image", names=None, services=None):
    """The rewriter of each offered backend, from the provider this host runs.

    A model id can name both an MLX and a CUDA build. The full built-in list carries
    both, so its last entry won and a CUDA host took the MLX rewriter. Here the host
    list decides, the same list the backends are built from.
    """
    builtin = {(provider.kind, provider.backend_id): provider for provider in host_providers()}
    built = {}
    for name in config.visible_backends if names is None else names:
        provider = builtin.get((kind, name))
        if provider is None and plugins is not None:
            provider = registered_model_provider(plugins, kind, name, execute_process)
        if provider is None or provider.rewriter is None:
            built[name] = NoPromptRewriterGateway()
        elif stub:
            built[name] = StubPromptRewriterGateway()
        else:
            built[name] = provider.rewriter(config, name, services=services)
    return built
