"""The composition root: builds every part and wires them. No side effects beyond that."""

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

from studio.l2_use_cases.assist_prompt_use_case import AssistPromptUseCase
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.boundaries.studio_settings_gateway import StudioSettingsGateway
from studio.l2_use_cases.cancel_rewrite_use_case import CancelRewriteUseCase
from studio.l2_use_cases.cancel_run_use_case import CancelRunUseCase
from studio.l2_use_cases.complete_operation_use_case import CompleteOperationUseCase
from studio.l2_use_cases.describe_studio_use_case import DescribeStudioUseCase
from studio.l2_use_cases.inspect_model_storage_use_case import InspectModelStorageUseCase
from studio.l2_use_cases.model_readiness_gate import ReadyModelResidency, ReadyPromptRewriter
from studio.l2_use_cases.model_services import ModelServices
from studio.l2_use_cases.plan_image_use_case import PlanImageUseCase
from studio.l2_use_cases.plan_video_use_case import PlanVideoUseCase
from studio.l2_use_cases.prepare_batch_use_case import PrepareBatchUseCase
from studio.l2_use_cases.prepare_model_use_case import PrepareModelUseCase
from studio.l2_use_cases.prepare_models_use_case import PrepareModelsUseCase
from studio.l2_use_cases.read_progress_use_case import ReadProgressUseCase
from studio.l2_use_cases.read_rewrite_progress_use_case import ReadRewriteProgressUseCase
from studio.l2_use_cases.release_model_use_case import ReleaseModelUseCase
from studio.l2_use_cases.remove_model_assets_use_case import RemoveModelAssetsUseCase
from studio.l2_use_cases.rewrite_prompt_use_case import RewritePromptUseCase
from studio.l2_use_cases.run_image_use_case import RunImageUseCase
from studio.l2_use_cases.run_music_use_case import RunMusicUseCase
from studio.l2_use_cases.run_video_use_case import RunVideoUseCase
from studio.l2_use_cases.run_voice_use_case import RunVoiceUseCase
from studio.l2_use_cases.select_language_model_use_case import SelectLanguageModelUseCase
from studio.l2_use_cases.switch_backend_use_case import SwitchBackendUseCase
from studio.l2_use_cases.switch_music_backend_use_case import SwitchMusicBackendUseCase
from studio.l2_use_cases.switch_video_backend_use_case import SwitchVideoBackendUseCase
from studio.l2_use_cases.switch_voice_backend_use_case import SwitchVoiceBackendUseCase
from studio.l3_interface_adapters.api.json_api import JsonApi
from studio.l3_interface_adapters.api.resource_admission import OS_RESERVE_GIB, ResourceAdmission
from studio.l3_interface_adapters.controllers.form_controller import FormController
from studio.l3_interface_adapters.controllers.music_controller import MusicController
from studio.l3_interface_adapters.controllers.prompt_assistant_controller import PromptAssistantController
from studio.l3_interface_adapters.controllers.video_controller import VideoController
from studio.l3_interface_adapters.controllers.voice_controller import VoiceController
from studio.l3_interface_adapters.gateways.catalog_prompt_rewriter_gateway import CatalogPromptRewriterGateway
from studio.l3_interface_adapters.gateways.gpu_thread import GpuThread
from studio.l3_interface_adapters.gateways.image.thread_confined_backend_gateway import ThreadConfinedBackendGateway
from studio.l3_interface_adapters.gateways.in_memory.backend_catalog_gateway import InMemoryBackendCatalogGateway
from studio.l3_interface_adapters.gateways.in_memory.language_model_catalog_gateway import (
    InMemoryLanguageModelCatalogGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.model_residency_gateway import InMemoryModelResidencyGateway
from studio.l3_interface_adapters.gateways.in_memory.music_backend_catalog_gateway import (
    InMemoryMusicBackendCatalogGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway
from studio.l3_interface_adapters.gateways.in_memory.progress_gateway import InMemoryProgressGateway
from studio.l3_interface_adapters.gateways.in_memory.reference_store_gateway import InMemoryReferenceStoreGateway
from studio.l3_interface_adapters.gateways.in_memory.rewrite_progress_gateway import InMemoryRewriteProgressGateway
from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
    InMemoryVideoBackendCatalogGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.voice_backend_catalog_gateway import (
    InMemoryVoiceBackendCatalogGateway,
)
from studio.l3_interface_adapters.gateways.language.thread_confined_language_model_gateway import (
    ThreadConfinedLanguageModelGateway,
)
from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import CatalogMemoryEstimateGateway
from studio.l3_interface_adapters.gateways.model_catalog.composite_model_catalog_gateway import (
    CompositeModelCatalogGateway,
)
from studio.l3_interface_adapters.gateways.model_catalog.plugin_factories import plugin_factories
from studio.l3_interface_adapters.gateways.model_catalog.registry import (
    BUILTIN_PROVIDERS,
    backend_factories,
    build_memory_estimates,
    host_providers,
)
from studio.l3_interface_adapters.gateways.model_catalog.rewriters import build_rewriters as build_rewriters
from studio.l3_interface_adapters.gateways.model_catalog.storage_definitions import (
    protected_model_paths,
    storage_definitions,
)
from studio.l3_interface_adapters.gateways.model_registration.installed_model_catalog import InstalledModelCatalog
from studio.l3_interface_adapters.gateways.preparation import PREPARE_PROCESSES
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill_profile_gateway import PinnedSkillProfileGateway
from studio.l3_interface_adapters.gateways.prompt_profiles.registry import BUILTIN_PROFILES
from studio.l3_interface_adapters.gateways.rewriter_lifecycle_gateway import RewriterLifecycle
from studio.l3_interface_adapters.gateways.stub.image_backend_gateway import StubBackendGateway
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway
from studio.l3_interface_adapters.gateways.stub.music_backend_gateway import StubMusicBackendGateway
from studio.l3_interface_adapters.gateways.stub.video_backend_gateway import StubVideoBackendGateway
from studio.l3_interface_adapters.gateways.stub.voice_backend_gateway import StubVoiceBackendGateway
from studio.l3_interface_adapters.gateways.thread_confined_prompt_rewriter import ThreadConfinedPromptRewriter
from studio.l3_interface_adapters.presenters.html_presenter import HtmlPresenter
from studio.l3_interface_adapters.presenters.locale import LocaleCatalog
from studio.l4_frameworks_and_drivers.build_identity import build_identity
from studio.l4_frameworks_and_drivers.config import Config, ConfigError, phone_listener_port
from studio.l4_frameworks_and_drivers.connect import DumbpipeTransport
from studio.l4_frameworks_and_drivers.engines import EngineUnavailable, available_engines, require_engines
from studio.l4_frameworks_and_drivers.http_server import UploadBudget, make_handler
from studio.l4_frameworks_and_drivers.json_studio_settings_gateway import JsonStudioSettingsGateway
from studio.l4_frameworks_and_drivers.model_asset_storage_gateway import ModelAssetStorageGateway
from studio.l4_frameworks_and_drivers.model_readiness_gateway import (
    FileModelReadinessGateway,
    hub_cache,
    model_bundles,
)
from studio.l4_frameworks_and_drivers.python_entry_points import entry_points
from studio.l4_frameworks_and_drivers.studio import Studio as Studio
from studio.l4_frameworks_and_drivers.subprocess_runner import SubprocessRunner
from studio.l4_frameworks_and_drivers.system_memory import memory_headroom, mlx_allocation, reclaim_model_cache

IMAGE_BACKEND_FACTORIES = backend_factories("image", SubprocessRunner().execute)
VIDEO_BACKEND_FACTORIES = backend_factories("video", SubprocessRunner().execute)
VOICE_BACKEND_FACTORIES = backend_factories("voice", SubprocessRunner().execute)
MUSIC_BACKEND_FACTORIES = backend_factories("music", SubprocessRunner().execute)
LANGUAGE_MODEL_FACTORIES = backend_factories("language", SubprocessRunner().execute)

_build_rewriters = build_rewriters


def build_rewriters(config, plugins=None, stub=False):
    return _build_rewriters(config, plugins, stub, execute_process=SubprocessRunner().execute)


PAGE = Path(__file__).with_name("web") / "page.html"

# The Prompt Profiles' pinned documents, fetched once per revision and checked by digest.
PROMPT_PROFILE_CACHE = Path.home() / "Library/Caches/open-imagine/prompt-profiles"

GIB = 1024**3
# The stub has no GPU and no memory probe. A boundary policy still needs a number, and
# 64 GiB is the Mac the page is developed on. The estimators still select by host.
STUB_MEMORY_GIB = 64.0


def _configured(config) -> set[str]:
    return {
        *config.visible_backends,
        *config.visible_video_backends,
        *config.visible_voice_backends,
        *config.visible_music_backends,
        # A language model's child environment and weights are checked too: a prompt request
        # must not build a uv environment or read half a snapshot on the request thread.
        *getattr(config, "visible_language_models", ()),
    }


# Beside the private results: one empty file per model whose prepare has not finished.
UNFINISHED_PREPARES = Path.home() / ".local" / "share" / "open-imagine" / "unfinished-prepares"


def model_readiness(config) -> FileModelReadinessGateway:
    """Each configured built-in model's files, read from disk on every question."""
    providers = host_providers()
    return FileModelReadinessGateway(
        model_bundles(providers, config, _configured(config)),
        hub_cache(),
        unfinished_dir=UNFINISHED_PREPARES,
        setups={provider.backend_id: provider.setup for provider in providers if provider.setup},
    )


def prepare_models(config, on_start=lambda backend_id: None) -> list[tuple[str, float]]:
    """Build and prepare every configured built-in model and its prompt rewriter, freeing
    each before the next, and record each one as ready.

    A configured language model is prepared too: it fetches its weights in a child a Cancel
    can kill, so no prompt request downloads on the request thread. The Prompt Profiles'
    pinned guide is fetched in the same way once the models are ready.

    Plugins are not prepared: their provider owns its own runtime, and the page discovers
    them at start.
    """
    services = ModelServices(SubprocessRunner().execute)
    language_ids = set(getattr(config, "visible_language_models", ()))
    configured = _configured(config) | language_ids
    available = available_engines()
    targets = [
        (
            provider.backend_id,
            provider.create(config, execute_process=services.run_process, services=services),
            provider.rewriter(config, provider.backend_id, services=services) if provider.rewriter else None,
        )
        for provider in host_providers()
        if provider.backend_id in configured and provider.engine in {"", *available}
    ]
    report = PrepareModelsUseCase(model_readiness(config)).execute(targets, on_start)
    # The guide is fetched only when a language model this host can run was prepared, and in
    # the same process-group mechanism, so a Cancel can kill it.
    if language_ids & {backend_id for backend_id, _, _ in targets}:
        on_start("prompt_profiles")
        started = time.monotonic()
        PinnedSkillProfileGateway(BUILTIN_PROFILES, PROMPT_PROFILE_CACHE).prepare()
        report.append(("prompt_profiles", time.monotonic() - started))
    return report


def resident_memory(config: Config) -> dict[str, float]:
    """The boundary budget of each built-in model that declares one, and of each rewriter
    that declares one, under the rewriter's own slot. This is the most a model can hold."""
    providers = host_providers()
    return {
        **{
            provider.backend_id: footprint
            for provider in providers
            if (
                footprint := _declared_footprint(
                    provider.resident_gib_for_config(config)
                    if provider.resident_gib_for_config is not None
                    else provider.resident_gib
                )
            )
            is not None
        },
        **{
            rewriter_slot(provider.backend_id): footprint
            for provider in providers
            if (
                footprint := _rewriter_footprint(
                    provider.rewriter_resident_gib_for_config, config, provider.rewriter_resident_gib
                )
            )
            is not None
        },
    }


def resident_credits(config: Config) -> dict[str, float]:
    """The memory each built-in model certainly holds while loaded, for an admission credit
    and a reclaim, under the rewriter's own slot. Only a declared lower bound counts; a
    boundary budget is never a credit by default."""
    providers = host_providers()

    def declared(provider):
        if provider.resident_credit_gib_for_config is not None:
            return provider.resident_credit_gib_for_config(config)
        return provider.resident_credit_gib

    return {
        **{
            provider.backend_id: credit
            for provider in providers
            if (credit := _declared_footprint(declared(provider))) is not None
        },
        **{
            rewriter_slot(provider.backend_id): credit
            for provider in providers
            if (
                credit := _rewriter_footprint(
                    provider.rewriter_credit_gib_for_config, config, provider.rewriter_credit_gib
                )
            )
            is not None
        },
    }


def _declared_footprint(declared: float | Callable[[], float | None] | None) -> float | None:
    if callable(declared):
        return cast(Callable[[], float | None], declared)()
    return declared


def _rewriter_footprint(
    for_config: Callable[[Config], float | None] | None, config: Config, static: float | None
) -> float | None:
    """The rewriter figure for this configuration, or the static figure when the build
    does not change it."""
    return for_config(config) if for_config is not None else static


def rewriter_slot(backend_id: str) -> str:
    """The residency's name for a backend's prompt rewriter."""
    return f"{backend_id}:rewriter"


def build_image_backends(config: Config, plugins: InstalledModelCatalog | None = None, stub: bool = False) -> dict:
    """The backends the page offers, and no others: an unused one needs no settings.
    Each loads nothing until it is used."""
    registry = {**IMAGE_BACKEND_FACTORIES, **plugin_factories(plugins, "image", stub, SubprocessRunner().execute)}
    unknown = [backend_id for backend_id in config.visible_backends if backend_id not in registry]
    if unknown:
        raise ConfigError(f"no backend called {', '.join(unknown)}. Known: {', '.join(registry)}")
    return {backend_id: registry[backend_id](config) for backend_id in config.visible_backends}


def build_video_backends(
    config: Config,
    enhanced_prompt=None,
    plugins: InstalledModelCatalog | None = None,
    stub: bool = False,
    *,
    services=None,
) -> dict:
    registry = {
        **VIDEO_BACKEND_FACTORIES,
        **plugin_factories(plugins, "video", stub, SubprocessRunner().execute, services),
    }
    unknown = [backend_id for backend_id in config.visible_video_backends if backend_id not in registry]
    if unknown:
        raise ConfigError(f"no video backend called {', '.join(unknown)}. Known: {', '.join(registry)}")
    return {
        backend_id: registry[backend_id](config, enhanced_prompt=enhanced_prompt, services=services)
        for backend_id in config.visible_video_backends
    }


def build_voice_backends(config: Config, plugins: InstalledModelCatalog | None = None, stub: bool = False):
    registry = {**VOICE_BACKEND_FACTORIES, **plugin_factories(plugins, "voice", stub, SubprocessRunner().execute)}
    unknown = [name for name in config.visible_voice_backends if name not in registry]
    if unknown:
        raise ConfigError(f"no voice backend called {', '.join(unknown)}. Known: {', '.join(registry)}")
    return {name: registry[name](config) for name in config.visible_voice_backends}


def build_music_backends(config: Config, stub=False):
    unknown = set(config.visible_music_backends) - MUSIC_BACKEND_FACTORIES.keys()
    if unknown:
        raise ConfigError(f"no music backend called {', '.join(sorted(unknown))}")
    return {
        name: StubMusicBackendGateway(MUSIC_BACKEND_FACTORIES[name](config).capabilities())
        if stub
        else MUSIC_BACKEND_FACTORIES[name](config)
        for name in config.visible_music_backends
    }


def build_language_models(config: Config, plugins: InstalledModelCatalog | None = None, stub: bool = False):
    """The Prompt Assistant's language models. Built-ins and installed plugins share one id
    space, as the generation models do; each loads nothing until its first request."""
    registry = {
        **LANGUAGE_MODEL_FACTORIES,
        **plugin_factories(plugins, "language", stub, SubprocessRunner().execute),
    }
    # A built-in that runs on the other platform is left out, not refused: one studio.toml
    # serves the Mac and the NVIDIA machine, and the default list names the MLX models.
    elsewhere = {provider.backend_id for provider in BUILTIN_PROVIDERS if provider.kind == "language"} - set(registry)
    offered = [name for name in config.visible_language_models if name not in elsewhere]
    unknown = [name for name in offered if name not in registry]
    if unknown:
        raise ConfigError(f"no language model called {', '.join(unknown)}. Known: {', '.join(registry)}")
    models = {name: registry[name](config) for name in offered}
    if stub:
        return {name: StubLanguageModelGateway(model.capabilities()) for name, model in models.items()}
    return models


def discover_plugins() -> InstalledModelCatalog:
    return InstalledModelCatalog(
        {
            "image": IMAGE_BACKEND_FACTORIES,
            "video": VIDEO_BACKEND_FACTORIES,
            "voice": VOICE_BACKEND_FACTORIES,
            "music": MUSIC_BACKEND_FACTORIES,
            "language": LANGUAGE_MODEL_FACTORIES,
        },
        entry_points,
    )


def _offered_on_this_host(config: Config, catalog, stub: bool) -> Config:
    """Keep the models this host can run, so the page lists what will work here.

    The stub keeps every backend, because the page is worked on machines with no engine.
    A studio left with no Image backend is refused: the message names the engine the
    offered models need, and the flag that works anyway.
    """
    if stub:
        return config
    available = available_engines()

    def selected(kind: str, name: str):
        try:
            return catalog.provider(kind, name)
        except KeyError:
            return None

    def keep(kind: str, names: tuple[str, ...]) -> tuple[str, ...]:
        chosen = []
        for name in names:
            provider = selected(kind, name)
            if provider is not None and provider.engine in {"", *available}:
                chosen.append(name)
        return tuple(chosen)

    image = keep("image", config.visible_backends)
    if not image:
        required = {
            provider.engine for name in config.visible_backends if (provider := selected("image", name)) is not None
        } - {""}
        require_engines(required)
        raise EngineUnavailable("no Image backend is offered, and the studio needs one.")
    video = keep("video", config.visible_video_backends)
    voice = keep("voice", config.visible_voice_backends)
    music = keep("music", config.visible_music_backends)
    language = keep("language", config.visible_language_models)
    return replace(
        config,
        default_backend=_first_offered(config.default_backend, image),
        visible_backends=image,
        default_video_backend=_first_offered(config.default_video_backend, video),
        visible_video_backends=video,
        default_voice_backend=_first_offered(config.default_voice_backend, voice),
        visible_voice_backends=voice,
        default_music_backend=_first_offered(config.default_music_backend, music),
        visible_music_backends=music,
        default_language_model=_first_offered(config.default_language_model, language),
        visible_language_models=language,
    )


def _first_offered(default: str, offered: tuple[str, ...]) -> str:
    return default if default in offered else (offered[0] if offered else "")


def create_studio(
    config: Config,
    stub: bool = False,
    plugins: InstalledModelCatalog | None = None,
    allowed_origins: tuple[str, ...] = (),
    private_results_dir: Path | None = None,
    port: int | None = None,
) -> Studio:
    """With `stub`, each backend keeps its form and fakes its engine: for work on the page.
    `allowed_origins` are the pages at another address that may post, such as a proxy."""
    plugins = plugins if plugins is not None else discover_plugins()
    services = ModelServices(SubprocessRunner().execute)
    catalog = CompositeModelCatalogGateway(host_providers(), plugins, services.run_process)
    config = _offered_on_this_host(config, catalog, stub)
    backends = build_image_backends(config, plugins, stub)
    # Backend constructors and rewriters share only this instance's runtime resources.
    video_backends = build_video_backends(config, plugins=plugins, stub=stub, services=services)
    voice_backends = build_voice_backends(config, plugins, stub)
    music_backends = build_music_backends(config, stub)
    language_models = build_language_models(config, plugins, stub)
    rewriters = _build_rewriters(config, plugins, stub, execute_process=services.run_process, services=services)
    video_rewriters = _build_rewriters(
        config,
        plugins,
        stub,
        execute_process=services.run_process,
        services=services,
        kind="video",
        names=config.visible_video_backends,
    )
    if stub:
        voice_backends = {
            name: StubVoiceBackendGateway(backend.capabilities()) for name, backend in voice_backends.items()
        }
        backends = {name: StubBackendGateway(backend.capabilities()) for name, backend in backends.items()}
        video_backends = {
            name: StubVideoBackendGateway(backend.capabilities()) for name, backend in video_backends.items()
        }
    if private_results_dir is None and not stub:
        private_results_dir = Path.home() / ".local" / "share" / "open-imagine" / "private-results"
    total_memory_gib = None
    if config.memory_policy == "boundary":
        total_memory_gib = STUB_MEMORY_GIB if stub else memory_headroom()[0] / GIB
    connect = None
    if config.connect_identity_path is not None:
        studio_port = port or config.connect_studio_port
        connect = DumbpipeTransport(
            config.connect_dumbpipe_path or None,
            config.connect_identity_path,
            studio_port,
            phone_port=phone_listener_port(config, studio_port),
            allow=config.connect_allow,
        )
    return assemble_studio(
        backends,
        rewriters,
        config.default_backend,
        config.visible_backends,
        video_backends=video_backends,
        default_video_id=config.default_video_backend,
        visible_video_ids=config.visible_video_backends,
        music_backends=music_backends,
        default_music_id=config.default_music_backend,
        visible_music_ids=config.visible_music_backends,
        voice_backends=voice_backends,
        default_voice_id=config.default_voice_backend,
        visible_voice_ids=config.visible_voice_backends,
        video_rewriters=video_rewriters,
        allowed_origins=allowed_origins,
        private_results_dir=private_results_dir,
        private_max_bytes=config.private_results_max_bytes,
        resource_memory_headroom=None if stub else memory_headroom,
        resource_cache_reclaimer=None if stub else reclaim_model_cache,
        memory_estimates=build_memory_estimates(config),
        model_storage=None
        if stub
        else ModelAssetStorageGateway(
            storage_definitions(host_providers(), plugins, config),
            [
                Path.home() / "Library/Caches/models",
                Path.home() / "Library/Caches/open-imagine/engines",
                *(Path(root) for provider in host_providers() for root in provider.storage_roots),
            ],
            protected_paths=(*protected_model_paths(host_providers(), plugins, config), str(private_results_dir)),
        ),
        settings=(
            JsonStudioSettingsGateway(config.settings_path, config.require_memory_estimate)
            if config.settings_path is not None and not stub
            else InMemoryStudioSettingsGateway(config.require_memory_estimate)
        ),
        resident_memory=resident_memory(config),
        resident_credits=resident_credits(config),
        readiness=None if stub else model_readiness(config),
        memory_policy=config.memory_policy,
        memory_boundary_percent=config.memory_boundary_percent,
        total_memory_gib=total_memory_gib,
        queue_max_size=config.queue_max_size,
        queue_max_bytes=config.queue_max_bytes,
        upload_max_bytes=config.upload_max_bytes,
        connect=connect,
        language_models=language_models,
        default_language_id=config.default_language_model,
        prompt_profiles=PinnedSkillProfileGateway(BUILTIN_PROFILES, PROMPT_PROFILE_CACHE),
    )


def assemble_studio(
    backends: dict,
    rewriters: dict,
    default_id: str,
    visible_ids: tuple[str, ...],
    video_backends: dict | None = None,
    default_video_id: str | None = None,
    visible_video_ids: tuple[str, ...] = (),
    music_backends=None,
    default_music_id="yue_2",
    visible_music_ids=(),
    voice_backend=None,
    voice_backends=None,
    default_voice_id="auk_flash",
    visible_voice_ids=(),
    video_rewriter: PromptRewriterGateway | None = None,
    video_rewriters: dict | None = None,
    allowed_origins: tuple[str, ...] = (),
    private_results_dir: Path | None = None,
    resource_memory_headroom: Callable[[], tuple[int, int]] | None = None,
    resource_cache_reclaimer: Callable[[], None] | None = None,
    memory_estimates=None,
    settings: StudioSettingsGateway | None = None,
    model_storage=None,
    resident_memory: dict[str, float] | None = None,
    resident_credits: dict[str, float] | None = None,
    memory_policy: str = "immediate",
    memory_boundary_percent: int = 84,
    total_memory_gib: float | None = None,
    queue_max_size: int = 0,
    queue_max_bytes: int = 256 * 1024 * 1024,
    upload_max_bytes: int = 128 * 1024 * 1024,
    private_max_bytes: int = 0,
    connect=None,
    readiness: ModelReadinessGateway | None = None,
    language_models: dict | None = None,
    default_language_id: str = "",
    prompt_profiles: PromptProfileGateway | None = None,
) -> Studio:
    """Wire both model catalogs and one shared model-memory slot."""
    settings = settings if settings is not None else InMemoryStudioSettingsGateway()
    # No declared files: every model is ready, which is what the stub and a test want.
    readiness = readiness if readiness is not None else FileModelReadinessGateway({}, Path())
    gpu = GpuThread()
    engine_lock = threading.Lock()
    confined = {name: ThreadConfinedBackendGateway(backend, gpu) for name, backend in backends.items()}
    catalog = InMemoryBackendCatalogGateway(confined, default_id=default_id, visible_ids=visible_ids)
    video_catalog = None
    if video_backends:
        selected_video_id = default_video_id or next(iter(video_backends))
        offered_video_ids = visible_video_ids or tuple(video_backends)
        video_catalog = InMemoryVideoBackendCatalogGateway(
            video_backends,
            default_id=selected_video_id,
            visible_ids=offered_video_ids,
        )
    if voice_backend is not None:
        voice_backends = {"auk_flash": voice_backend}
    voice_catalog = None
    if voice_backends:
        voice_catalog = InMemoryVoiceBackendCatalogGateway(
            voice_backends, default_voice_id, visible_voice_ids or tuple(voice_backends)
        )
    if video_rewriters is not None and video_catalog is not None:
        video_rewriter = ReadyPromptRewriter(
            CatalogPromptRewriterGateway(video_rewriters, video_catalog), readiness, video_catalog.active_id
        )
    if video_rewriter is not None:
        video_rewriter = ThreadConfinedPromptRewriter(video_rewriter, gpu)
    music_catalog = None
    if music_backends:
        music_catalog = InMemoryMusicBackendCatalogGateway(
            music_backends, default_music_id, visible_music_ids or tuple(music_backends)
        )
    # A language model takes the same memory slot as every other model: a run of another
    # model frees it, and its own request frees the others when they do not fit beside it.
    confined_language = {
        name: ThreadConfinedLanguageModelGateway(model, gpu) for name, model in (language_models or {}).items()
    }
    runtimes = {
        **confined,
        **(video_backends or {}),
        **(voice_backends or {}),
        **(music_backends or {}),
        **confined_language,
    }
    boundary_gib = None
    if memory_policy == "boundary" and total_memory_gib is not None:
        boundary_gib = total_memory_gib * memory_boundary_percent / 100
    # A rewriter with a measured footprint gets a slot, so the residency counts it while it
    # stays loaded between presses. Its release runs on the GPU thread, like its rewrite.
    kept_rewriters = {
        rewriter_slot(backend_id): RewriterLifecycle(ThreadConfinedPromptRewriter(one, gpu))
        for backend_id, one in rewriters.items()
        if rewriter_slot(backend_id) in (resident_memory or {})
    }
    residency = InMemoryModelResidencyGateway(
        {**runtimes, **kept_rewriters},
        policy=memory_policy,
        boundary_gib=boundary_gib,
        footprints=resident_memory,
        credits=resident_credits,
        expendable=tuple(kept_rewriters),
        free_gib=(lambda: resource_memory_headroom()[1] / GIB - OS_RESERVE_GIB) if resource_memory_headroom else None,
    )
    # A run claims through the gate, so it never loads a model a prepare has not proved.
    gated = ReadyModelResidency(residency, readiness)
    resource_admission = (
        ResourceAdmission(
            resource_memory_headroom,
            memory_estimates if memory_estimates is not None else CatalogMemoryEstimateGateway({}),
            settings,
            residency.resident_gib,
            residency.reclaimable_gib,
            residency.expendable_gib,
            residency.release_expendable,
            residency.evictable_gib,
            residency.release_largest,
            residency.warm_release_gib,
            residency.free,
            reclaim_cache=resource_cache_reclaimer,
        )
        if resource_memory_headroom
        else None
    )
    rewriter = ThreadConfinedPromptRewriter(
        ReadyPromptRewriter(CatalogPromptRewriterGateway(rewriters, catalog), readiness, catalog.active_id), gpu
    )
    progress = InMemoryProgressGateway(external_cancel=lambda: api.cancellation_requested())
    # The rewrite publishes its own phase, because the page draws that button from
    # it: a rewrite is worth stopping, and only once the model is writing.
    rewrite_progress = InMemoryRewriteProgressGateway(external_cancel=lambda: api.cancellation_requested())
    cancel = CancelRunUseCase(progress, residency)
    video_controller = None
    if video_catalog is not None:
        video_controller = VideoController(
            RunVideoUseCase(video_catalog, progress, engine_lock, gated),
            video_catalog,
            SwitchVideoBackendUseCase(video_catalog, engine_lock, residency),
            PlanVideoUseCase(video_catalog),
        )
    controller = FormController(
        describe=DescribeStudioUseCase(catalog, rewriter, video_catalog, video_rewriter),
        run=RunImageUseCase(
            catalog,
            progress,
            InMemoryReferenceStoreGateway(),
            engine_lock=engine_lock,
            rewriter=rewriter,
            residency=gated,
            rewriter_slots=tuple(kept_rewriters),
        ),
        read_progress=ReadProgressUseCase(progress),
        cancel=cancel,
        switch=SwitchBackendUseCase(catalog, engine_lock, residency),
        rewrite=RewritePromptUseCase(
            rewriter,
            catalog,
            rewrite_progress,
            video_rewriter=video_rewriter,
            engine_lock=engine_lock,
            residency=gated,
            rewriter_slot=lambda workspace: (
                rewriter_slot(catalog.active_id())
                if workspace == "image" and rewriter_slot(catalog.active_id()) in kept_rewriters
                else None
            ),
        ),
        read_rewrite_progress=ReadRewriteProgressUseCase(rewrite_progress),
        cancel_rewrite=CancelRewriteUseCase(rewrite_progress),
        release_model=ReleaseModelUseCase(engine_lock, residency),
        plan=PlanImageUseCase(catalog),
    )
    presenter = HtmlPresenter(PAGE.read_text(encoding="utf-8"), LocaleCatalog(PAGE.parent / "i18n"))
    # The JSON API rides on the same controllers: one route map, two transports.
    voice_controller = None
    if voice_catalog is not None:
        backend = voice_catalog.get(voice_catalog.active_id())
        voice_controller = VoiceController(
            RunVoiceUseCase(backend, progress, engine_lock, gated, voice_catalog),
            backend.capabilities(),
            voice_catalog,
            SwitchVoiceBackendUseCase(voice_catalog, engine_lock, residency),
        )
    music_controller = None
    if music_catalog is not None:
        music_backend = music_catalog.get(music_catalog.active_id())
        music_controller = MusicController(
            RunMusicUseCase(music_backend, progress, engine_lock, gated, music_catalog),
            music_catalog,
            SwitchMusicBackendUseCase(music_catalog, engine_lock, residency),
        )
    # The prompt routes take the same slot as a run, through this queue, so a prompt never
    # evicts a queued or running operation. It is built first because both use cases read it.
    operations = InMemoryOperationGateway(
        private_directory=private_results_dir,
        max_queue=queue_max_size,
        max_queue_bytes=queue_max_bytes,
        private_max_bytes=private_max_bytes,
    )
    prompts = None
    if confined_language and prompt_profiles is not None:
        language_catalog = InMemoryLanguageModelCatalogGateway(confined_language, default_language_id)
        prompts = PromptAssistantController(
            AssistPromptUseCase(language_catalog, prompt_profiles, gated, engine_lock, operations=operations),
            SelectLanguageModelUseCase(
                language_catalog, prompt_profiles, residency, engine_lock, operations=operations
            ),
        )
    api = JsonApi(
        controller,
        video_controller,
        voice_controller,
        music=music_controller,
        operations=operations,
        completion=CompleteOperationUseCase(operations),
        batches=PrepareBatchUseCase(),
        resource_admission=resource_admission,
        settings=settings,
        inspect_storage=InspectModelStorageUseCase(model_storage) if model_storage else None,
        remove_assets=RemoveModelAssetsUseCase(model_storage, engine_lock, residency) if model_storage else None,
        memory_status=residency.status,
        mlx_status=mlx_allocation,
        build=build_identity(),
        prepare=PrepareModelUseCase(
            engine_lock,
            residency,
            runtimes,
            {
                backend_id: ThreadConfinedPromptRewriter(one, gpu)
                for backend_id, one in {**rewriters, **(video_rewriters or {})}.items()
            },
            readiness,
            PREPARE_PROCESSES,
            rewriter_slot=rewriter_slot,
        ),
        readiness=readiness,
        rewriters={**rewriters, **(video_rewriters or {})},
    )
    return Studio(
        handler=make_handler(
            controller,
            presenter,
            video_controller,
            api,
            allowed_origins,
            connect,
            upload_budget=UploadBudget(upload_max_bytes),
            prompts=prompts,
        ),
        catalog=catalog,
        video_catalog=video_catalog,
        residency=residency,
        cancel=cancel,
        operations=operations,
        rewriter=rewriter,
        video_rewriter=video_rewriter,
        connect=connect,
        close_gpu=gpu.close,
    )
