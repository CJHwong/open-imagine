"""Construct the built-in H3 integration without starting its worker."""

from dataclasses import replace
from functools import partial
from pathlib import Path
from types import MappingProxyType

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.model_factory_context import ModelFactoryContext
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import SECTION_KEYS as LORA_KEYS
from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import (
    VIDEO_OPTION_FIELDS,
    LoraTablePolicy,
)
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    CAPABILITIES,
    EDIT,
    REMAKE_FORWARDS,
    REMAKE_KEYFRAMES,
    TRANSFORMERS,
    flash_capabilities,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.memory_estimate import (
    estimate_peak_gib,
    flash_estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway import (
    MinimaxH3BackendGateway,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_flash_backend_gateway import (
    MinimaxH3FlashBackendGateway,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import (
    DEFAULT_MODELS,
    FLASH_PICTURE_PACK,
    weights_ready,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.storage_assets import (
    flash_storage_assets,
    storage_assets,
)

LORA_POLICY = LoraTablePolicy(mode_scoped=True, supported_options=VIDEO_OPTION_FIELDS)


def lora_tables(settings):
    """The section's LoRA tables, refused at start when one names a transformer H3 does not have,
    or scopes a transformer LoRA to anything but an edit the worker can run: the worker refuses
    the run only after the child starts, with words the person never sees."""
    loras = parse_lora_tables(settings, "minimax_h3", policy=LORA_POLICY)
    for item in loras.files:
        if item.transformer:
            _check_transformer(item)
    return loras


def _check_transformer(item):
    transformer, keyframes = item.transformer, item.lora.keyframes
    where = f"[[minimax_h3.loras]] {item.lora.id}"
    if transformer not in TRANSFORMERS:
        raise ModelConfigurationError(
            f"{where}: transformer must be one of {', '.join(TRANSFORMERS)}, not {transformer!r}"
        )
    fewest, most = REMAKE_KEYFRAMES
    if item.modes != (EDIT.id,) or keyframes[0] < fewest or keyframes[1] > most:
        raise ModelConfigurationError(
            f"{where}: a LoRA with transformer {transformer} runs on edit with {fewest} to {most} painted frames, "
            f'so set modes = ["edit"] and keyframes within [{fewest}, {most}]'
        )


def offer(loras, capabilities):
    """The model with its LoRA tables, a Remake table at the forwards its run takes, so the plan
    prices the run the gateway sends, and with its keyframes named as pictures, as the worker's
    remake_request shows them."""
    offered = loras.offer_video(capabilities)
    transformers = loras.transformers()
    priced = tuple(
        replace(lora, forwards=REMAKE_FORWARDS, keyframes_as_pictures=True) if lora.id in transformers else lora
        for lora in offered.loras
    )
    return replace(offered, loras=priced)


def minimax_h3_backend(config, *, execute_process, **_):
    loras = lora_tables(config.backend("minimax_h3"))
    return MinimaxH3BackendGateway(
        ModelFactoryContext(
            MappingProxyType(config.backend("minimax_h3")),
            execute_process,
            capabilities=_base_record(config),
            lora_paths=MappingProxyType({item.lora.id: item.path for item in loras.files}),
        ),
        transformers=loras.transformers(),
    )


def minimax_h3_flash_backend(config, *, execute_process, **_):
    """Flash runs on the engine and the model folder of the [minimax_h3] section. It offers the
    LoRAs of that section's tables. They were trained on base H3, and none was tried on Flash.
    A table that names a transformer is left out: its LoRA runs on H3 Base only, and Flash
    refuses it at run time.

    It offers pictures when the folder holds the picture pack at start. The pack is a second
    download, so a folder without it keeps every other kind of clip."""
    loras = _flash_loras(config)
    return MinimaxH3FlashBackendGateway(
        ModelFactoryContext(
            MappingProxyType(config.backend("minimax_h3")),
            execute_process,
            capabilities=_flash_record(config),
            lora_paths=MappingProxyType({item.lora.id: item.path for item in loras.files}),
        ),
        transformers=loras.transformers(),
    )


def _base_record(config):
    return offer(lora_tables(config.backend("minimax_h3")), CAPABILITIES)


def _flash_loras(config):
    tables = lora_tables(config.backend("minimax_h3"))
    return replace(tables, files=tuple(item for item in tables.files if not item.transformer))


def _flash_record(config):
    models = Path(config.backend("minimax_h3").get("model_dir", DEFAULT_MODELS)).expanduser()
    return offer(_flash_loras(config), flash_capabilities(weights_ready(models, FLASH_PICTURE_PACK)))


def memory_estimator(config):
    """The estimate on the record the run serves, so a track without a role is priced in the role
    the run gives it."""
    return partial(estimate_peak_gib, capabilities=_base_record(config))


def flash_memory_estimator(config):
    return partial(flash_estimate_peak_gib, capabilities=_flash_record(config))


def environments(config):
    return (engine_environment(Path(__file__).with_name("worker.py")),)


H3_KEYS = frozenset({"model_dir", "engine_dir"}) | LORA_KEYS
"""H3 and H3 Flash both read [minimax_h3] on the Mac."""

PROVIDER = ModelProvider(
    "minimax_h3",
    "video",
    minimax_h3_backend,
    settings=(("minimax_h3", H3_KEYS),),
    estimator=memory_estimator,
    storage_assets=storage_assets,
    storage_name="MiniMax H3",
    environments=environments,
    setup='Install them as "Install the engine" in the H3 setup guide says, or pick another Video model.',
)

# Flash peaks lower than base H3, and no run sampled a large Flash clip, so the gate charges the
# base figure as a bound: memory_estimate.flash_estimate_peak_gib.
FLASH_PROVIDER = ModelProvider(
    "minimax_h3_flash",
    "video",
    minimax_h3_flash_backend,
    settings=(("minimax_h3", H3_KEYS),),
    estimator=flash_memory_estimator,
    storage_assets=flash_storage_assets,
    storage_name="HyperFlow H3 Flash",
    environments=environments,
    setup='Install them as "Install the Flash pack" in the H3 setup guide says, or pick another Video model.',
)
