"""Translate public SDK declarations to the inward provider record."""

from functools import partial

from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.image.qwen_checkpoint.construction import qwen_checkpoint_backend
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
    build_rewriter as qwen_rewriter,
)
from studio.l3_interface_adapters.gateways.language.mlx_checkpoint.construction import mlx_language_checkpoint
from studio.l3_interface_adapters.gateways.model_registration.mlx_language_checkpoint_validation import capabilities
from studio.l3_interface_adapters.gateways.model_registration.model_backend_factory import ModelBackendFactory
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway
from studio.l3_interface_adapters.gateways.video.ltx_checkpoint.construction import ltx_checkpoint_backend
from studio.l3_interface_adapters.gateways.video.ltx_runtime.rewriter_configuration import (
    build_rewriter as ltx_rewriter,
)
from studio.plugins.ltx_checkpoint_registration import LtxCheckpointRegistration
from studio.plugins.mlx_language_checkpoint_registration import MlxLanguageCheckpointRegistration
from studio.plugins.qwen_checkpoint_registration import QwenCheckpointRegistration


def registered_model_provider(catalog, kind, name, execute_process):
    registration = catalog.declaration(kind, name)
    if isinstance(registration, QwenCheckpointRegistration):
        return ModelProvider(
            name, kind, partial(qwen_checkpoint_backend, checkpoint=registration), rewriter=qwen_rewriter
        )
    if isinstance(registration, LtxCheckpointRegistration):
        return ModelProvider(name, kind, partial(ltx_checkpoint_backend, pack=registration), rewriter=ltx_rewriter)
    if isinstance(registration, MlxLanguageCheckpointRegistration):
        return ModelProvider(
            name,
            kind,
            partial(_language_checkpoint, checkpoint=registration),
            resident_gib=registration.resident_gib,
        )
    factory = ModelBackendFactory(catalog, execute_process)
    return ModelProvider(
        name,
        kind,
        partial(factory.build, kind, name),
        rewriter=(lambda config, backend_id, **kwargs: factory.rewriter(kind, name, config, **kwargs))
        if registration.rewriter
        else None,
        # A language model declares its engine on its record, so a host without that engine
        # never offers it. The other media keep "": their plugin owns its platform checks.
        engine=registration.capabilities.engine if kind == "language" else "",
    )


def _language_checkpoint(config, *, checkpoint: MlxLanguageCheckpointRegistration, stub=False, **_):
    """The stub keeps the declared record and loads nothing, as it does for every model."""
    if stub:
        return StubLanguageModelGateway(capabilities(checkpoint))
    return mlx_language_checkpoint(config, checkpoint=checkpoint)
