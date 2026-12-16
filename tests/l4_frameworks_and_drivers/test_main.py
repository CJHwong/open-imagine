import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import StudioError
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.video_job import VideoJob
from studio.l2_use_cases.model_services import ModelServices
from studio.l3_interface_adapters.api.resource_admission import GIB, OS_RESERVE_GIB
from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.construction import PROVIDER as FLUX3_PROVIDER
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)
from studio.l3_interface_adapters.gateways.model_catalog.rewriters import build_rewriters as build_rewriters_of
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities
from studio.l4_frameworks_and_drivers import main as main_module
from studio.l4_frameworks_and_drivers.config import Config, ConfigError, load_config
from studio.l4_frameworks_and_drivers.main import (
    assemble_studio,
    build_image_backends,
    build_rewriters,
    build_video_backends,
    prepare_models,
)
from studio.l4_frameworks_and_drivers.subprocess_runner import SubprocessRunner
from studio.plugins import GatewayModelRegistration
from studio.plugins.language import MlxLanguageCheckpointRegistration
from tests.support.fakes import FakeBackendGateway
from tests.support.plugins import CHECKPOINT, PACK, checkpoint_entries, entry, fake_plugins, install, pack_entries


def settings(tmp_path: Path, text: str, **flags):
    path = tmp_path / "studio.toml"
    path.write_text(text)
    return load_config(path, **flags)


def test_only_the_offered_backends_are_built(tmp_path: Path):
    # One model that both engines offer, so this test says the same thing on the Mac and
    # the CUDA host. The MLX build reads model_dir; the CUDA build ignores it.
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\nvisible_backends = ["qwen_image_2_1_turbo"]\n'
        '[qwen_image_2_1_turbo]\nmodel_dir = "/weights"\n',
    )
    assert list(build_image_backends(config)) == ["qwen_image_2_1_turbo"]


def test_video_models_have_an_independent_default_and_visible_list(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_video_backend = "ltx_2_5"\n'
        'visible_video_backends = ["ltx_2_5"]\n'
        "[qwen_image_2_1]\nquantize = 0\n"
        '[mlx_video]\nmodel_ltx25 = "pack-25"\n',
    )

    assert config.default_video_backend == "ltx_2_5"
    assert config.visible_video_backends == ("ltx_2_5",)
    assert list(build_video_backends(config)) == ["ltx_2_5"]


def test_video_default_is_added_when_the_visible_list_omits_it(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_video_backend = "ltx_2_5"\n'
        'visible_video_backends = ["future-model"]\n'
        "[qwen_image_2_1]\nquantize = 0\n",
    )

    assert config.visible_video_backends == ("ltx_2_5", "future-model")


def test_a_video_backend_the_app_does_not_know_is_named(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\ndefault_video_backend = "mystery"\n[qwen_image_2_1]\nquantize = 0\n',
    )

    with pytest.raises(ConfigError, match="no video backend called mystery"):
        build_video_backends(config)


def test_a_missing_setting_is_named(tmp_path: Path):
    config = settings(
        tmp_path, 'default_backend = "qwen_image_2_1"\n[qwen_image_2_1]\nquantize = 0\n', backend="flux_2_klein"
    )
    with pytest.raises(ConfigError, match=r"model_dir under \[flux_2_klein\]"):
        build_image_backends(config)


def test_the_viggle_backend_offers_the_same_prompt_rewriters(tmp_path: Path):
    """The rewriters are models of their own and do not read the image engine, so a
    backend that draws the same model family offers them too. Leaving it out hid the
    toggle on a page that had every other control."""
    settings_text = (
        'default_backend = "viggle_turbo"\n'
        'visible_backends = ["qwen_image_2_1", "viggle_turbo"]\n'
        "[qwen_image_2_1]\nquantize = 0\n"
        '[viggle_turbo]\nquantize = 0\nlora_path = "turbo.safetensors"\n'
        'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'
    )
    built = build_rewriters(settings(tmp_path, settings_text))
    assert built["viggle_turbo"].modes() == ("generate", "edit")


def test_a_converted_rewriter_directory_replaces_the_repo_id(tmp_path: Path):
    """A converted checkpoint on disk is used as it stands, and the repo id stays in
    the map only for a machine that does not hold one."""
    local = tmp_path / "pe-q4"
    local.mkdir()
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n'
        '[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
        'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'
        f'rewrite_generate_local = "{local}"\n',
    )

    assert build_rewriters(config)["qwen_image_2_1_turbo"]._models["generate"] == str(local)


def test_a_missing_converted_directory_keeps_the_repo_id(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n'
        '[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
        'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'
        'rewrite_generate_local = "not/here"\n',
    )

    assert build_rewriters(config)["qwen_image_2_1_turbo"]._models["generate"] == "Qwen/PE-T2I"


def test_the_rewriter_is_quantized_as_its_backend_section_says(tmp_path: Path, monkeypatch):

    factory = Mock()
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration.Qwen21Rewriter", factory
    )
    models = 'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'
    head = 'default_backend = "qwen_image_2_1_turbo"\n[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'

    build_rewriters(settings(tmp_path, head + models + "rewrite_quantize = 8\n"))
    assert factory.call_args == (({"generate": "Qwen/PE-T2I", "edit": "Qwen/PE-I2I"},), {"quantize": 8, "seed": None})

    build_rewriters(settings(tmp_path, head + models))
    assert factory.call_args.kwargs == {"quantize": 0, "seed": None}  # a section without the key keeps bf16

    build_rewriters(settings(tmp_path, head + models + "rewrite_seed = 7\n"))
    assert factory.call_args.kwargs == {"quantize": 0, "seed": 7}  # a benchmark's seed, read from the file


@pytest.mark.parametrize("value", ["7", "16", '"8"', "true", "false", "-4"])
def test_a_rewrite_quantize_mlx_cannot_load_is_named_at_start(tmp_path: Path, value: str):
    """MLX quantizes to 2, 3, 4, 5, 6 or 8 bits. Any other value used to pass, load the
    card, then fail the first Rewrite with MLX's own message."""
    models = 'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'
    head = 'default_backend = "qwen_image_2_1_turbo"\n[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
    config = settings(tmp_path, head + models + f"rewrite_quantize = {value}\n")

    with pytest.raises(
        ConfigError, match=r"rewrite_quantize under \[qwen_image_2_1_turbo\] must be 0, 2, 3, 4, 5, 6 or 8"
    ):
        build_rewriters(config)


def test_a_backend_with_no_rewriter_settings_gets_none(tmp_path: Path):
    config = settings(tmp_path, 'default_backend = "qwen_image_2_1"\n[qwen_image_2_1]\nquantize = 0\n')
    assert build_rewriters(config)["qwen_image_2_1"].modes() == ()


def test_the_rewriter_is_the_provider_this_host_runs(tmp_path: Path):
    """A model id can name both builds. The rewriter must be the one this host runs,
    the same provider its backend uses, not the last entry of the full list. A CUDA
    host took the MLX image rewriter and failed the first Rewrite with a missing
    mlx_vlm."""
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n'
        'visible_backends = ["qwen_image_2_1_turbo"]\n'
        '[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
        'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n',
    )

    rewriter = build_rewriters(config)["qwen_image_2_1_turbo"]

    expected = ".cuda." if sys.platform == "linux" else ".qwen_runtime."
    assert expected in type(rewriter).__module__


def test_the_video_rewriter_is_the_provider_this_host_runs(tmp_path: Path):
    """The same rule for video: a CUDA host must not take the MLX Gemma enhancer, and
    a Mac must not take the CUDA child."""
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n'
        'default_video_backend = "ltx_2_5"\nvisible_video_backends = ["ltx_2_5"]\n'
        '[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
        '[ltx_2_5]\nmodel_dir = "weights"\n',
    )

    rewriter = build_rewriters_of(
        config, kind="video", names=("ltx_2_5",), services=ModelServices(Mock()), execute_process=Mock()
    )["ltx_2_5"]

    expected = ".cuda." if sys.platform == "linux" else ".gemma3."
    assert expected in type(rewriter).__module__


def test_a_backend_this_host_does_not_offer_gets_no_rewriter(tmp_path: Path):
    """A name from the full list that this host cannot run offers no toggle, the way a
    backend with no rewriter does."""
    config = settings(tmp_path, 'default_backend = "qwen_image_2_1_turbo"\nvisible_backends = ["mystery"]\n')

    assert build_rewriters(config)["mystery"].modes() == ()


def test_prepare_skips_a_model_this_host_cannot_run(tmp_path: Path, monkeypatch):
    """A host with no engine prepares nothing, rather than trying a provider it cannot
    load."""
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n',
    )
    monkeypatch.setattr("studio.l4_frameworks_and_drivers.main.available_engines", lambda: frozenset())

    assert prepare_models(config) == []


def test_an_unknown_backend_is_named(tmp_path: Path):
    config = settings(tmp_path, 'default_backend = "mystery"\n')
    with pytest.raises(ConfigError, match="no backend called mystery"):
        build_image_backends(config)


def test_the_viggle_backend_is_built_from_its_own_settings(tmp_path: Path):
    """The models are built here rather than in the backend package, because one
    backend package may not import another and Viggle drives qwen21's two models.
    Building one loads nothing."""
    config = settings(
        tmp_path,
        'default_backend = "viggle_turbo"\n[viggle_turbo]\nquantize = 0\nlora_path = "turbo.safetensors"\n',
    )
    backends = build_image_backends(config)
    assert list(backends) == ["viggle_turbo"]
    assert backends["viggle_turbo"]._edit._scheduler == "viggle_turbo"


def test_the_viggle_backend_cannot_be_built_without_its_adapter_path(tmp_path: Path):
    """The path is required the way every other backend's settings are, so a file
    that names the backend and not its adapter says so."""
    config = settings(tmp_path, 'default_backend = "viggle_turbo"\n[viggle_turbo]\nquantize = 0\n')
    with pytest.raises(ConfigError, match=r"lora_path under \[viggle_turbo\]"):
        build_image_backends(config)


def test_official_turbo_backend_is_built_from_its_local_weight_directory(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights/qwen-turbo"\n',
    )

    backend = build_image_backends(config)["qwen_image_2_1_turbo"]

    assert backend.capabilities().backend_id == "qwen_image_2_1_turbo"
    assert backend._model_dir == (tmp_path / "weights/qwen-turbo").resolve()
    assert backend._generator._restore_encoder is not None
    assert backend._generator._restore_encoder.keywords == {
        "model_path": str((tmp_path / "weights/qwen-turbo").resolve()),
        "quantize": None,
    }
    assert backend._edit._prepare_model.__name__ == "cache_edit_inputs"
    assert backend._edit._restore_encoder.func.__name__ == "restore_edit_text_encoder"
    assert backend._edit._restore_encoder.keywords == backend._generator._restore_encoder.keywords
    assert backend._memory_scope.__name__ == "active_mlx_memory"


def test_official_turbo_needs_a_local_weight_directory_setting(tmp_path: Path):
    config = settings(tmp_path, 'default_backend = "qwen_image_2_1_turbo"\n[qwen_image_2_1_turbo]\nquantize = 0\n')

    with pytest.raises(ConfigError, match=r"model_dir under \[qwen_image_2_1_turbo\]"):
        build_image_backends(config)


def test_official_turbo_gets_the_same_optional_prompt_rewriters(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1_turbo"\n'
        '[qwen_image_2_1_turbo]\nquantize = 0\nmodel_dir = "weights"\n'
        'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n',
    )

    assert build_rewriters(config)["qwen_image_2_1_turbo"].modes() == ("generate", "edit")


@pytest.fixture
def served():
    """A real server on a free port, over a backend whose run lasts until it is cancelled."""
    started = threading.Event()
    backend = FakeBackendGateway(stop_check=lambda step: started.set() or time.sleep(0.2))
    studio = assemble_studio({"fake": backend}, {"fake": NoPromptRewriterGateway()}, "fake", ("fake",))
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield studio, server, backend, started
    server.shutdown()
    server.server_close()


def post(server, path, body=b"", **headers):
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, ""


def test_shutdown_stops_the_run_before_it_frees_the_backend(served):
    """The frees wait in line on the GPU thread, behind any run, so a Ctrl-C that
    did not cancel first waited for the image to finish."""
    studio, server, backend, started = served
    answers = []
    run = threading.Thread(target=lambda: answers.append(post(server, "/generate", b"prompt=p&steps=50")))
    run.start()
    assert started.wait(5)
    began = time.monotonic()
    studio.shutdown()
    assert time.monotonic() - began < 2
    run.join(5)
    assert "Cancelled" in answers[0][1] and backend.events == ["release"]


def test_shutdown_without_a_rewriter_skips_unused_model_adapters(served):
    """The rewriter is optional, and an unused backend has no model memory to release."""
    studio, _, backend, _ = served
    replace(studio, rewriter=None).shutdown()
    assert backend.events == []


def test_the_two_mlx_packs_are_separate_video_backends(tmp_path: Path):
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_video_backend = "ltx_2_5"\n'
        'visible_video_backends = ["ltx_2_5", "ltx_2_3"]\n'
        "[qwen_image_2_1]\nquantize = 0\n"
        '[mlx_video]\ncli_path = "/tmp/ltx-2-mlx"\n'
        'model_ltx25 = "pack-25"\nmodel_ltx23 = "pack-23"\n',
    )

    video = build_video_backends(config)

    assert list(video) == ["ltx_2_5", "ltx_2_3"]
    assert video["ltx_2_5"].capabilities().name == "LTX-2.5"
    assert video["ltx_2_3"].capabilities().name == "LTX-2.3"
    assert video["ltx_2_5"]._runner._enhances is True
    assert video["ltx_2_3"]._runner._enhances is True
    assert video["ltx_2_5"]._runner._keyframe_two_stage is False
    assert video["ltx_2_3"]._runner._keyframe_two_stage is True


def test_a_pack_without_its_model_setting_fails_when_it_runs(tmp_path: Path):
    """A studio with no video settings still builds and serves images; only a video run
    names the missing pack."""
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_video_backend = "ltx_2_5"\n'
        'visible_video_backends = ["ltx_2_5"]\n'
        "[qwen_image_2_1]\nquantize = 0\n"
        '[mlx_video]\ncli_path = "/tmp/ltx-2-mlx"\n',
    )

    backend = build_video_backends(config)["ltx_2_5"]

    with pytest.raises(StudioError, match="model_ltx25"):
        backend.run(VideoJob("a cat", 384, 384, 121, 24, 7))


def test_voice_models_open_drama_by_default_and_keep_both_auk_models(tmp_path):
    from studio.l4_frameworks_and_drivers.main import build_voice_backends

    config = settings(tmp_path, 'default_backend="qwen_image_2_1"\n[qwen_image_2_1]\nquantize=0\n')
    assert config.default_voice_backend == "drama_3"
    assert config.visible_voice_backends == ("drama_3",)
    config = replace(config, visible_voice_backends=("drama_3", "auk_base", "auk_flash"))
    backends = build_voice_backends(config)
    assert [backend.capabilities().name for backend in backends.values()] == ["Drama-3", "AuK", "AuK Flash"]
    assert backends["auk_flash"]._engine._child._command[-1] == "flash"
    assert backends["auk_base"]._engine._child._command[-1] == "base"
    config = settings(
        tmp_path,
        'default_backend="qwen_image_2_1"\ndefault_voice_backend="auk_base"\nvisible_voice_backends=["auk_flash"]\n[qwen_image_2_1]\nquantize=0\n',
    )
    assert config.visible_voice_backends == ("auk_base", "auk_flash")
    with pytest.raises(ConfigError):
        build_voice_backends(replace(config, visible_voice_backends=("missing",)))


def test_singular_voice_backend_assembly_still_uses_shared_residency():
    from studio.l3_interface_adapters.gateways.stub.voice_backend_gateway import StubVoiceBackendGateway

    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": NoPromptRewriterGateway()},
        "fake",
        ("fake",),
        voice_backend=StubVoiceBackendGateway(auk_capabilities("flash")),
    )
    studio.residency.claim("auk_flash")
    assert studio.residency.active_id() == "auk_flash"
    studio.shutdown()


def test_a_boundary_assembly_keeps_two_models_that_fit_and_frees_the_oldest_first():
    studio = assemble_studio(
        {"first": FakeBackendGateway(), "second": FakeBackendGateway()},
        {"fake": NoPromptRewriterGateway()},
        "first",
        ("first", "second"),
        resident_memory={"first": 10.0, "second": 20.0},
        memory_policy="boundary",
        memory_boundary_percent=75,
        total_memory_gib=40.0,
    )
    studio.residency.claim("first")
    studio.residency.claim("second")

    assert studio.residency.resident_ids() == ("first", "second")
    assert studio.residency.status()["boundary_gib"] == 30.0
    studio.shutdown()


def test_a_static_credit_supplies_the_credit_and_a_footprint_alone_does_not(monkeypatch):
    providers = (
        SimpleNamespace(
            backend_id="static",
            resident_gib=10.0,
            resident_credit_gib=7.0,
            resident_gib_for_config=None,
            resident_credit_gib_for_config=None,
            rewriter_resident_gib=None,
            rewriter_credit_gib=None,
            rewriter_resident_gib_for_config=None,
            rewriter_credit_gib_for_config=None,
        ),
        SimpleNamespace(
            backend_id="configured",
            resident_gib=10.0,
            resident_credit_gib=None,
            resident_gib_for_config=lambda config: 9.0,
            resident_credit_gib_for_config=None,
            rewriter_resident_gib=None,
            rewriter_credit_gib=None,
            rewriter_resident_gib_for_config=None,
            rewriter_credit_gib_for_config=None,
        ),
    )
    monkeypatch.setattr(main_module, "host_providers", lambda: providers)
    config = cast(Config, object())

    assert main_module.resident_memory(config) == {"static": 10.0, "configured": 9.0}
    assert main_module.resident_credits(config) == {"static": 7.0}


def test_a_boundary_assembly_credits_the_lower_bound_and_budgets_the_footprint():
    studio = assemble_studio(
        {"first": FakeBackendGateway(), "second": FakeBackendGateway()},
        {"fake": NoPromptRewriterGateway()},
        "first",
        ("first", "second"),
        resident_memory={"first": 10.0, "second": 10.0},
        resident_credits={"first": 7.0, "second": 7.0},
        memory_policy="boundary",
        memory_boundary_percent=75,
        total_memory_gib=20.0,
    )
    studio.residency.claim("first")

    assert studio.residency.resident_gib("first") == 7.0
    assert studio.residency.reclaimable_gib("second") == 7.0
    studio.residency.claim("second")
    assert studio.residency.resident_ids() == ("second",)
    studio.shutdown()


def test_the_boundary_figures_follow_a_configured_quantization(monkeypatch):
    provider = SimpleNamespace(
        backend_id="yue_2",
        resident_gib=14.8,
        resident_credit_gib=11.8,
        resident_gib_for_config=lambda config: 10.3,
        resident_credit_gib_for_config=lambda config: 7.2,
        rewriter_resident_gib=None,
        rewriter_credit_gib=None,
        rewriter_resident_gib_for_config=None,
        rewriter_credit_gib_for_config=None,
    )
    monkeypatch.setattr(main_module, "host_providers", lambda: (provider,))

    config = cast(Config, object())
    assert main_module.resident_memory(config) == {"yue_2": 10.3}
    assert main_module.resident_credits(config) == {"yue_2": 7.2}


def test_a_configured_language_model_is_checked_for_readiness():
    """A prompt request must not start a child that has no environment or half its weights."""
    config = SimpleNamespace(
        visible_backends=set(),
        visible_video_backends=set(),
        visible_voice_backends=set(),
        visible_music_backends=set(),
        visible_language_models=("qwen3_4b_instruct",),
    )

    assert main_module._configured(config) == {"qwen3_4b_instruct"}


def test_readiness_carries_the_setup_each_provider_declares(monkeypatch, tmp_path):
    providers = (
        SimpleNamespace(backend_id="h3", setup="Install it by hand."),
        SimpleNamespace(backend_id="ltx", setup=""),
    )
    monkeypatch.setattr(main_module, "host_providers", lambda: providers)
    monkeypatch.setattr(main_module, "_configured", lambda config: {"h3", "ltx"})
    monkeypatch.setattr(main_module, "model_bundles", lambda providers, config, offered: {})
    monkeypatch.setattr(main_module, "hub_cache", lambda: tmp_path)

    readiness = main_module.model_readiness(cast(Config, object()))

    assert readiness.readiness("h3").setup == "Install it by hand."
    assert readiness.readiness("ltx").setup == ""


def test_the_rewriter_credit_is_the_idle_not_the_load(monkeypatch):
    provider = SimpleNamespace(
        backend_id="qwen_image_2_1_turbo",
        resident_gib=34.0,
        resident_credit_gib=None,
        resident_gib_for_config=None,
        resident_credit_gib_for_config=None,
        rewriter_resident_gib=22.5,
        rewriter_credit_gib=21.1,
        rewriter_resident_gib_for_config=None,
        rewriter_credit_gib_for_config=None,
    )
    monkeypatch.setattr(main_module, "host_providers", lambda: (provider,))

    config = cast(Config, object())
    assert main_module.resident_memory(config) == {
        "qwen_image_2_1_turbo": 34.0,
        "qwen_image_2_1_turbo:rewriter": 22.5,
    }
    assert main_module.resident_credits(config) == {"qwen_image_2_1_turbo:rewriter": 21.1}


def test_an_unmeasured_rewriter_build_gets_no_slot(monkeypatch):
    provider = SimpleNamespace(
        backend_id="qwen_image_2_1_turbo",
        resident_gib=34.0,
        resident_credit_gib=34.0,
        resident_gib_for_config=None,
        resident_credit_gib_for_config=None,
        rewriter_resident_gib=22.5,
        rewriter_credit_gib=21.1,
        rewriter_resident_gib_for_config=lambda config: None,
        rewriter_credit_gib_for_config=lambda config: None,
    )
    monkeypatch.setattr(main_module, "host_providers", lambda: (provider,))

    config = cast(Config, object())
    assert main_module.resident_memory(config) == {"qwen_image_2_1_turbo": 34.0}
    assert main_module.resident_credits(config) == {"qwen_image_2_1_turbo": 34.0}


class CountingRewriter(NoPromptRewriterGateway):
    def __init__(self):
        self.releases = 0

    def release(self):
        self.releases += 1


def kept_rewriter_studio(free_gib):
    """Three 10 GiB models and an 8 GiB rewriter under a 30 GiB boundary."""
    rewriter = CountingRewriter()
    studio = assemble_studio(
        {"first": FakeBackendGateway(), "second": FakeBackendGateway(), "third": FakeBackendGateway()},
        {"first": rewriter, "second": NoPromptRewriterGateway(), "third": NoPromptRewriterGateway()},
        "first",
        ("first", "second", "third"),
        resident_memory={"first": 10.0, "second": 10.0, "third": 10.0, "first:rewriter": 8.0},
        memory_policy="boundary",
        memory_boundary_percent=75,
        total_memory_gib=40.0,
        resource_memory_headroom=lambda: (40 * GIB, int((free_gib + OS_RESERVE_GIB) * GIB)),
    )
    return studio, rewriter


def test_a_boundary_assembly_keeps_a_measured_rewriter_and_frees_it_first():
    studio, rewriter = kept_rewriter_studio(free_gib=8.0)
    studio.residency.claim("first")
    assert studio.residency.admit("first:rewriter")
    assert not studio.residency.can_keep("second:rewriter")
    studio.residency.claim("second")
    assert studio.residency.resident_ids() == ("first", "first:rewriter", "second")

    studio.residency.claim("third")

    assert rewriter.releases == 1
    assert studio.residency.resident_ids() == ("first", "second", "third")
    studio.shutdown()


def test_a_rewriter_the_machine_has_no_room_for_is_not_kept():
    studio, _ = kept_rewriter_studio(free_gib=7.9)

    assert not studio.residency.admit("first:rewriter")
    studio.shutdown()


@pytest.mark.parametrize("dedicated", [False, True])
def test_drama_builder_keeps_the_engine_environment_separate(tmp_path, dedicated):
    from studio.l4_frameworks_and_drivers.main import build_voice_backends

    text = 'default_backend="qwen_image_2_1"\nvisible_voice_backends=["auk_base", "drama_3"]\n[qwen_image_2_1]\nquantize=0\n[drama_3]\n'
    if dedicated:
        text += 'python_path="runtime/bin/python"\nchild_script="drama.py"\n'
    config = settings(tmp_path, text)
    gateway = build_voice_backends(config)["drama_3"]
    assert gateway.capabilities().default_mode == "generate"
    command = gateway._child._command
    if dedicated:
        assert command == [str(tmp_path / "runtime/bin/python"), str(tmp_path / "drama.py")]
    else:
        assert command[:3] == ["uv", "run", "--script"] and command[-1].endswith("drama3_child.py")


def test_each_model_has_its_own_gateway_class_under_its_media_family():
    import sys
    from pathlib import Path

    from studio.l4_frameworks_and_drivers.main import (
        IMAGE_BACKEND_FACTORIES,
        VIDEO_BACKEND_FACTORIES,
        VOICE_BACKEND_FACTORIES,
    )

    config_name = "studio.cuda.toml" if sys.platform == "linux" else "studio.toml"
    config = load_config(Path(__file__).parents[2] / config_name)
    families = (
        ("image", IMAGE_BACKEND_FACTORIES),
        ("video", VIDEO_BACKEND_FACTORIES),
        ("voice", VOICE_BACKEND_FACTORIES),
    )
    packages = {}
    entries = 0
    for family, builders in families:
        for backend_id, builder in builders.items():
            gateway = builder(config)
            assert gateway.capabilities().backend_id == backend_id
            assert f".gateways.{family}." in type(gateway).__module__
            packages.setdefault(type(gateway), set()).add(type(gateway).__module__.rsplit(".", 1)[0])
            entries += 1
    # One gateway class serves one model package. A model that ships two builds, such as the
    # bf16 and NVFP4 entries of a CUDA backend, shares its class with its own other entry.
    assert all(len(owners) == 1 for owners in packages.values())
    assert entries == sum(len(builders) for _, builders in families)
    assert len(packages) <= entries


LORA_TABLE = '[[{id}.loras]]\nid = "example_warm"\nlabel = "Warm"\npath = "warm.safetensors"\n{modes}'


@pytest.mark.parametrize("backend_id", ["qwen_image_2_1", "qwen_image_2_1_turbo", "viggle_turbo"])
def test_a_qwen_backend_offers_the_loras_of_its_section(tmp_path: Path, backend_id):
    text = (
        f'default_backend = "{backend_id}"\n[{backend_id}]\nmodel_dir = "turbo"\nlora_path = "speed.safetensors"\n'
        + LORA_TABLE.format(id=backend_id, modes='modes = ["edit"]\n')
    )
    backend = build_image_backends(settings(tmp_path, text))[backend_id]

    record = backend.capabilities()
    assert [lora.id for lora in record.mode("edit").loras] == ["example_warm"]
    assert record.mode("generate").loras == ()


def test_flux3_offers_the_loras_of_its_section(tmp_path: Path):
    text = 'default_backend = "flux_3_klein"\n[flux_3_klein]\nmodel_dir = "klein"\n' + LORA_TABLE.format(
        id="flux_3_klein", modes='modes = ["edit"]\n'
    )
    backend = FLUX3_PROVIDER.create(settings(tmp_path, text), execute_process=Mock())

    record = backend.capabilities()
    assert [lora.id for lora in record.mode("edit").loras] == ["example_warm"]
    assert record.mode("generate").loras == ()


def test_a_lora_that_names_a_mode_the_model_lacks_stops_the_start(tmp_path: Path):
    text = 'default_backend = "qwen_image_2_1"\n' + LORA_TABLE.format(
        id="qwen_image_2_1", modes='modes = ["inpaint"]\n'
    )
    with pytest.raises(ConfigError, match=r"\[qwen_image_2_1\]: A LoRA names a mode"):
        build_image_backends(settings(tmp_path, text))


@pytest.mark.parametrize("backend_id", ["flux_2_klein", "krea_2", "minimax_h3_image"])
def test_a_flux_style_backend_refuses_a_lora_table(tmp_path: Path, backend_id):
    text = (
        f'default_backend = "{backend_id}"\n[{backend_id}]\nmodel_dir = "weights"\npython_path = "bin/python"\n'
        + LORA_TABLE.format(id=backend_id, modes="")
    )
    with pytest.raises(ConfigError, match="takes no LoRAs"):
        build_image_backends(settings(tmp_path, text))


KREA2 = 'default_backend = "krea_2"\n[krea_2]\nmodel_dir = "weights"\n'


@pytest.mark.parametrize(("section", "flags"), [("quantize = 4\n", {}), ("quantize = 0\n", {}), ("", {"quantize": 0})])
def test_krea2_refuses_a_quantize_it_would_ignore(tmp_path: Path, section, flags):
    # The weights are stored at int8 and mflux runs the stored bits. A bf16 or int4
    # request would start, show int8 and run int8, so it stops the start instead.
    with pytest.raises(ConfigError, match=r"\[krea_2\] runs its weights at int8"):
        build_image_backends(settings(tmp_path, KREA2 + section, **flags))


@pytest.mark.parametrize(("section", "flags"), [("", {}), ("quantize = 8\n", {}), ("", {"quantize": 8})])
def test_krea2_takes_no_quantize_or_its_own_eight(tmp_path: Path, section, flags):
    assert build_image_backends(settings(tmp_path, KREA2 + section, **flags))["krea_2"].capabilities().badge == "int8"


H3_IMAGE = 'default_backend = "minimax_h3_image"\n[minimax_h3_image]\nmodel_dir = "weights"\n'


@pytest.mark.parametrize(("section", "flags"), [("quantize = 4\n", {}), ("quantize = 0\n", {}), ("", {"quantize": 0})])
def test_minimax_h3_image_refuses_a_quantize_it_would_ignore(tmp_path: Path, section, flags):
    with pytest.raises(ConfigError, match=r"\[minimax_h3_image\] runs its weights at int8"):
        build_image_backends(settings(tmp_path, H3_IMAGE + section, **flags))


@pytest.mark.parametrize(("section", "flags"), [("", {}), ("quantize = 8\n", {}), ("", {"quantize": 8})])
def test_minimax_h3_image_takes_no_quantize_or_its_own_eight(tmp_path: Path, section, flags):
    backend = build_image_backends(settings(tmp_path, H3_IMAGE + section, **flags))["minimax_h3_image"]
    assert backend.capabilities().badge == "int8"


def test_minimax_h3_image_names_a_missing_model_dir(tmp_path: Path):
    text = "\n".join(line for line in H3_IMAGE.splitlines() if not line.startswith("model_dir")) + "\n"
    with pytest.raises(ConfigError, match=r"no model_dir under \[minimax_h3_image\]"):
        build_image_backends(settings(tmp_path, text))


@pytest.mark.parametrize("backend_id", ["ltx_2_5", "ltx_2_3"])
def test_a_video_backend_offers_the_loras_of_its_own_section(tmp_path: Path, backend_id):
    text = (
        f'default_backend = "qwen_image_2_1"\ndefault_video_backend = "{backend_id}"\n[qwen_image_2_1]\n'
        + LORA_TABLE.format(id=backend_id, modes="")
    )
    backend = build_video_backends(settings(tmp_path, text))[backend_id]

    assert [lora.id for lora in backend.capabilities().loras] == ["example_warm"]
    assert backend._runner._lora_files.files[0].path == str((tmp_path / "warm.safetensors").resolve())


def pack_settings(tmp_path: Path, section: str = "") -> Config:
    """Plugin image and voice models, the example pack as the one video model, and its section."""
    return settings(
        tmp_path,
        'default_backend = "example_image"\n'
        'default_video_backend = "example_pack"\n'
        'default_voice_backend = "example_voice"\n'
        '[mlx_video]\ncli_path = "bin/ltx-2-mlx"\n' + section,
    )


@pytest.mark.parametrize("family", ["ltx25", "ltx23"])
def test_a_pack_is_built_like_the_base_packs_from_its_own_section(monkeypatch, tmp_path: Path, family):
    from studio.l3_interface_adapters.gateways.video.ltx_checkpoint.ltx_checkpoint_backend_gateway import (
        LtxCheckpointBackendGateway,
    )

    registry = install(monkeypatch, pack_entries(replace(PACK, family=family)))
    section = '[example_pack]\npack_dir = "pack"\n' + LORA_TABLE.format(id="example_pack", modes="")

    def enhanced(prompt, references):
        return False

    backend = build_video_backends(pack_settings(tmp_path, section), enhanced, registry)["example_pack"]

    assert isinstance(backend, LtxCheckpointBackendGateway)
    assert backend.capabilities().name == "Example pack"
    assert [lora.id for lora in backend.capabilities().loras] == ["example_warm"]
    runner = backend._runner
    assert (runner._model, runner._model_key) == (str((tmp_path / "pack").resolve()), "pack_dir")
    assert runner._cli == [str(tmp_path / "bin/ltx-2-mlx")]
    assert runner._enhances is True and runner._enhanced_prompt is enhanced
    assert runner._keyframe_two_stage is (family == "ltx23")
    assert runner._lora_files.files[0].path == str(tmp_path / "warm.safetensors")


def test_each_field_of_the_record_reaches_the_pack_s_capabilities(monkeypatch, tmp_path: Path):
    pack = replace(PACK, description="A pack.", precision="int4", edit=True, audio=True, fast_mode=True)
    backend = build_video_backends(pack_settings(tmp_path), plugins=install(monkeypatch, pack_entries(pack)))[
        "example_pack"
    ]

    record = backend.capabilities()
    assert (record.description, record.precision, record.fast_mode) == ("A pack.", "int4", True)
    assert [mode.id for mode in record.modes] == ["generate", "edit"]
    assert record.mode("generate").accepts_audio is True


def test_a_pack_that_its_record_cannot_build_stops_the_start(monkeypatch, tmp_path: Path):
    registry = install(monkeypatch, pack_entries(replace(PACK, family="ltx23", edit=True)))
    with pytest.raises(ConfigError, match="Cannot build the LTX pack example_pack: only an ltx25 pack"):
        build_video_backends(pack_settings(tmp_path), plugins=registry)


@pytest.mark.parametrize("section", ["", '[example_pack]\npack_dir = ""\n'])
def test_a_pack_with_no_folder_setting_still_starts_and_its_run_names_the_setting(monkeypatch, tmp_path, section):
    """`--all-backends` offers every installed pack, also one that the settings do not mention.
    A blank setting stays blank: resolved, it would name the folder of the settings file."""
    registry = install(monkeypatch, pack_entries())
    backend = build_video_backends(pack_settings(tmp_path, section), plugins=registry)["example_pack"]
    with pytest.raises(StudioError, match=r"Set pack_dir under \[example_pack\]"):
        backend.run(VideoJob("a cat", 384, 384, 121, 24, 7))


def test_a_pack_takes_the_base_packs_rewriter_and_only_visible_packs_are_imported(monkeypatch, tmp_path: Path):
    from studio.l4_frameworks_and_drivers import main

    entries = pack_entries(PACK, replace(PACK, backend_id="hidden_pack"))
    studio = main.create_studio(pack_settings(tmp_path), stub=True, plugins=install(monkeypatch, entries))
    try:
        assert studio.video_catalog is not None and studio.video_rewriter is not None
        assert studio.video_catalog.get("example_pack").capabilities().name == "Example pack"
        assert studio.video_rewriter.modes() == ("generate", "edit")
    finally:
        studio.shutdown()
    assert not next(item for item in entries if item.name == "hidden_pack").load.called


def test_a_real_pack_needs_the_host_platform_and_gets_the_gemma_rewriter(monkeypatch, tmp_path: Path):
    """A plugin of its own has no rewriter, so its modes are empty. The Gemma rewriter offers Generate."""
    from studio.l3_interface_adapters.gateways.video.ltx_checkpoint.ltx_checkpoint_backend_gateway import (
        LtxCheckpointBackendGateway,
    )
    from studio.l4_frameworks_and_drivers import main

    platform = Mock(return_value=frozenset({"mlx"}))
    monkeypatch.setattr(main, "available_engines", platform)
    studio = main.create_studio(
        pack_settings(tmp_path), plugins=install(monkeypatch, pack_entries()), private_results_dir=tmp_path / "private"
    )
    try:
        assert studio.video_catalog is not None and studio.video_rewriter is not None
        assert isinstance(studio.video_catalog.get("example_pack"), LtxCheckpointBackendGateway)
        assert studio.video_rewriter.modes() == ("generate",)
    finally:
        studio.shutdown()
    platform.assert_called_once_with()


def test_an_engine_error_names_the_pack_and_its_lora_by_id_and_never_by_path(monkeypatch, tmp_path: Path):
    """The runner rewords its LoRA paths, and the pack's gateway rewords its folder around it."""
    from studio.l1_entities.lora import LoraUse

    folder = tmp_path / "example-pack-q8"
    folder.mkdir()
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/ltx-2-mlx").write_text("")
    (tmp_path / "warm.safetensors").write_bytes(b"weights")
    section = '[example_pack]\npack_dir = "example-pack-q8"\n' + LORA_TABLE.format(id="example_pack", modes="")
    registry = install(monkeypatch, pack_entries())
    backend = build_video_backends(pack_settings(tmp_path, section), plugins=registry)["example_pack"]

    def engine(command, *arguments, **options):
        lora = command[command.index("--lora") + 1]
        raise StudioError(f"cannot open {command[command.index('--model') + 1]} | lora {lora}")

    backend._runner._execute_process = engine
    with pytest.raises(StudioError) as failed:
        backend.run(VideoJob("a cat", 384, 384, 49, 24, 7, loras=(LoraUse("example_warm", 1.0),)))

    assert str(failed.value) == "cannot open the example_pack pack | lora LoRA example_warm"
    assert str(tmp_path) not in str(failed.value)


def test_the_example_pack_is_a_valid_record(monkeypatch, tmp_path: Path):
    from importlib import import_module

    from studio.l3_interface_adapters.gateways.video.ltx_checkpoint.construction import ltx_checkpoint_backend

    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "examples/model_plugin"))
    pack = import_module("tests.support.checkpoint_declarations.ltx").plugin

    backend = ltx_checkpoint_backend(pack_settings(tmp_path), pack, execute_process=SubprocessRunner().execute)
    assert backend.capabilities().backend_id == "example_ltx"
    assert [mode.id for mode in backend.capabilities().modes] == ["generate"]


def checkpoint_settings(tmp_path: Path, section: str = "") -> Config:
    """Plugin video and voice models, the example checkpoint as the one image model, and its section."""
    return settings(
        tmp_path,
        'default_backend = "example_qwen"\n'
        'default_video_backend = "example_video"\n'
        'default_voice_backend = "example_voice"\n' + section,
    )


def checkpoint_folder(folder: Path) -> Path:
    for relative in (
        "processor/tokenizer.json",
        "text_encoder/model.safetensors.index.json",
        "text_encoder/model-00001-of-00001.safetensors",
        "transformer/diffusion_pytorch_model.safetensors",
        "vae/diffusion_pytorch_model.safetensors",
    ):
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_bytes(b"")
    return folder


@pytest.mark.parametrize(
    ("scheduler", "sampler", "generate", "edit", "hooks"),
    [
        ("linear", "euler", "linear", "linear", 0),
        ("linear_quadratic", "euler", "qwen_linear_quadratic", "qwen_linear_quadratic", 0),
        ("linear_quadratic", "euler_ancestral", "qwen_linear_quadratic_euler_ancestral", "qwen_linear_quadratic", 1),
    ],
)
def test_a_checkpoint_is_built_like_the_qwen_models_from_its_own_section(
    monkeypatch, tmp_path: Path, scheduler, sampler, generate, edit, hooks
):
    from studio.l3_interface_adapters.gateways.image.qwen_checkpoint.qwen_checkpoint_backend_gateway import (
        QwenCheckpointBackendGateway,
    )
    from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import base_model_config
    from studio.l3_interface_adapters.gateways.image.shared.qwen_schedules import AncestralSeedHook

    registry = install(
        monkeypatch, checkpoint_entries(replace(CHECKPOINT, scheduler=scheduler, generate_sampler=sampler))
    )
    section = '[example_qwen]\nmodel_dir = "checkpoint"\nquantize = 8\n' + LORA_TABLE.format(
        id="example_qwen", modes='modes = ["edit"]\n'
    )

    backend = build_image_backends(checkpoint_settings(tmp_path, section), registry)["example_qwen"]

    assert isinstance(backend, QwenCheckpointBackendGateway)
    record = backend.capabilities()
    assert (record.name, record.badge) == ("Example Qwen checkpoint", "int8")
    assert record.mode("generate").loras == ()
    assert [lora.id for lora in record.mode("edit").loras] == ["example_warm"]
    folder = str((tmp_path / "checkpoint").resolve())
    assert backend._model_dir == folder and backend._edit_scheduler == edit
    generator, editor = backend._generator, backend._edit
    assert (generator._model_path, editor._model_path) == (folder, folder)
    assert (generator._quantize, editor._quantize) == (8, 8)
    assert generator._scheduler == generate
    assert generator._build.keywords["model_config"] is base_model_config
    assert editor._build.keywords == {"model_config": base_model_config}
    assert [type(hook) for hook in generator._build.keywords["callbacks"]] == [AncestralSeedHook] * hooks
    assert generator._lora_files.files[0].path == str(tmp_path / "warm.safetensors")


def test_each_field_of_the_record_reaches_the_checkpoint_s_capabilities(monkeypatch, tmp_path: Path):
    checkpoint = replace(
        CHECKPOINT, description="A finetune.", steps=(12, 8, 40), generate_size="1024x1536", max_edit_references=3
    )
    backend = build_image_backends(checkpoint_settings(tmp_path), install(monkeypatch, checkpoint_entries(checkpoint)))[
        "example_qwen"
    ]

    record = backend.capabilities()
    assert (record.description, record.badge) == ("A finetune.", "bf16")
    generate = record.mode("generate")
    assert [(param.id, param.default) for param in generate.params[:2]] == [("size", "1024x1536"), ("steps", 12)]
    assert record.mode("edit").max_references == 3


def test_a_checkpoint_that_its_record_cannot_build_stops_the_start(monkeypatch, tmp_path: Path):
    registry = install(monkeypatch, checkpoint_entries(replace(CHECKPOINT, generate_sampler="euler_ancestral")))
    with pytest.raises(ConfigError, match="Cannot build the Qwen checkpoint example_qwen: generate_sampler"):
        build_image_backends(checkpoint_settings(tmp_path), registry)


@pytest.mark.parametrize("section", ["", '[example_qwen]\nmodel_dir = ""\n'])
def test_a_checkpoint_with_no_folder_setting_still_starts_and_its_run_names_the_setting(monkeypatch, tmp_path, section):
    from studio.l1_entities.image_job import ImageJob

    registry = install(monkeypatch, checkpoint_entries())
    backend = build_image_backends(checkpoint_settings(tmp_path, section), registry)["example_qwen"]
    with pytest.raises(StudioError, match=r"Set model_dir under \[example_qwen\]"):
        backend.run(
            ImageJob("generate", "a pear", 5, {"size": "1024x1024", "steps": 40, "strength": 0.4}, ()), None, None
        )


def test_a_checkpoint_s_table_that_names_a_missing_mode_stops_the_start(monkeypatch, tmp_path: Path):
    section = LORA_TABLE.format(id="example_qwen", modes='modes = ["inpaint"]\n')
    with pytest.raises(ConfigError, match=r"\[example_qwen\]: A LoRA names a mode"):
        build_image_backends(checkpoint_settings(tmp_path, section), install(monkeypatch, checkpoint_entries()))


def test_a_checkpoint_gets_a_stub_rewriter_on_the_stub_and_hidden_ones_are_not_imported(monkeypatch, tmp_path: Path):
    from studio.l3_interface_adapters.gateways.stub.prompt_rewriter_gateway import StubPromptRewriterGateway
    from studio.l4_frameworks_and_drivers import main

    entries = checkpoint_entries(CHECKPOINT, replace(CHECKPOINT, backend_id="hidden_qwen"))
    studio = main.create_studio(checkpoint_settings(tmp_path), stub=True, plugins=install(monkeypatch, entries))
    try:
        assert studio.catalog.get("example_qwen").capabilities().name == "Example Qwen checkpoint"
        catalog = studio.rewriter._rewriter._rewriter  # ty: ignore[unresolved-attribute] - thread wrapper, gate, catalog
        assert isinstance(catalog._rewriters["example_qwen"], StubPromptRewriterGateway)
    finally:
        studio.shutdown()
    assert not next(item for item in entries if item.name == "hidden_qwen").load.called


@pytest.mark.parametrize("named", [True, False])
def test_a_real_checkpoint_needs_the_host_platform_and_gets_the_qwen_rewriter_its_section_names(
    monkeypatch, tmp_path: Path, named
):
    from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter import Qwen21Rewriter
    from studio.l4_frameworks_and_drivers import main

    section = (
        '[example_qwen]\nrewrite_generate_model = "Qwen/Qwen-Image-2.1-PE-T2I"\n'
        'rewrite_edit_model = "Qwen/Qwen-Image-2.1-PE-I2I"\n'
        if named
        else ""
    )
    platform = Mock(return_value=frozenset({"mlx"}))
    monkeypatch.setattr(main, "available_engines", platform)
    rewriters = main.build_rewriters(checkpoint_settings(tmp_path, section), install(monkeypatch, checkpoint_entries()))
    assert isinstance(rewriters["example_qwen"], Qwen21Rewriter if named else NoPromptRewriterGateway)

    studio = main.create_studio(
        checkpoint_settings(tmp_path, section),
        plugins=install(monkeypatch, checkpoint_entries()),
        private_results_dir=tmp_path / "private",
    )
    studio.shutdown()
    platform.assert_called_once_with()


def test_an_engine_error_names_the_checkpoint_and_its_lora_by_id_and_never_by_path(monkeypatch, tmp_path: Path):
    """The engines reword their LoRA paths, and the checkpoint's gateway rewords its folder around them."""
    from studio.l1_entities.image_job import ImageJob
    from studio.l1_entities.lora import LoraUse
    from studio.l3_interface_adapters.gateways.image.qwen_checkpoint import qwen_checkpoint_backend_gateway

    monkeypatch.setattr(qwen_checkpoint_backend_gateway, "register_schedules", lambda: None)
    checkpoint_folder(tmp_path / "example-checkpoint")
    (tmp_path / "warm.safetensors").write_bytes(b"weights")
    section = '[example_qwen]\nmodel_dir = "example-checkpoint"\n' + LORA_TABLE.format(id="example_qwen", modes="")
    backend = build_image_backends(checkpoint_settings(tmp_path, section), install(monkeypatch, checkpoint_entries()))[
        "example_qwen"
    ]

    def engine(quantize, hook, lora_path=None, model_path=None, loras: tuple = ()):
        raise StudioError(f"cannot open {model_path} | lora {loras[0][0]}")

    backend._generator._build = engine
    job = ImageJob(
        "generate",
        "a pear",
        5,
        {"size": "1024x1024", "steps": 40, "strength": 0.4},
        (),
        loras=(LoraUse("example_warm", 1.0),),
    )
    with pytest.raises(StudioError) as failed:
        backend.run(job, Mock(), Mock(return_value=False))

    assert str(failed.value) == "cannot open the example_qwen checkpoint | lora LoRA example_warm"
    assert str(tmp_path) not in str(failed.value)


def test_the_example_checkpoint_is_a_valid_record(monkeypatch, tmp_path: Path):
    from importlib import import_module

    from studio.l3_interface_adapters.gateways.image.qwen_checkpoint.construction import qwen_checkpoint_backend

    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "examples/model_plugin"))
    checkpoint = import_module("tests.support.checkpoint_declarations.qwen").plugin

    backend = qwen_checkpoint_backend(checkpoint_settings(tmp_path), checkpoint)
    assert backend.capabilities().backend_id == "example_qwen"
    assert backend._generator._scheduler == "linear"


@pytest.mark.parametrize("backend_id", ("auk_flash", "auk_base", "drama_3"))
def test_shipping_voice_factories_launch_existing_child_scripts(backend_id):
    from studio.l4_frameworks_and_drivers.main import VOICE_BACKEND_FACTORIES

    config = load_config(Path(__file__).parents[2] / "studio.toml")
    gateway = VOICE_BACKEND_FACTORIES[backend_id](config)
    child = cast(Any, getattr(gateway, "_engine", gateway))._child
    script = next(Path(argument) for argument in child._command if argument.endswith(".py"))
    assert script.is_file(), f"{backend_id} starts a missing child script: {script}"


@pytest.mark.parametrize("stub", [False, True])
@pytest.mark.parametrize("required", [False, True])
def test_startup_wires_app_memory_settings_and_isolates_the_stub(tmp_path, monkeypatch, stub, required):
    from studio.l4_frameworks_and_drivers import main
    from studio.l4_frameworks_and_drivers.json_studio_settings_gateway import JsonStudioSettingsGateway

    path = tmp_path / "app-settings.json"
    JsonStudioSettingsGateway(path).set_require_memory_estimate(not required)
    config = replace(pack_settings(tmp_path), settings_path=path, require_memory_estimate=required)
    assembly = Mock()
    monkeypatch.setattr(main, "assemble_studio", assembly)
    monkeypatch.setattr(main, "available_engines", lambda: frozenset({"mlx"}))
    main.create_studio(config, stub=stub, plugins=install(monkeypatch, pack_entries()))
    preferences = assembly.call_args.kwargs["settings"]
    assert preferences.require_memory_estimate() is (required if stub else not required)


def test_shutdown_stops_the_phone_listener():
    from studio.l4_frameworks_and_drivers.studio import Studio

    connect = Mock()
    studio = Studio(
        handler=Mock(),
        catalog=Mock(),
        video_catalog=None,
        residency=Mock(),
        cancel=Mock(),
        operations=Mock(),
        connect=connect,
    )

    studio.shutdown()

    connect.stop.assert_called_once_with()


def test_start_connect_preflights_before_it_starts():
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus
    from studio.l4_frameworks_and_drivers.studio import Studio

    connect = Mock()
    studio = Studio(
        handler=Mock(),
        catalog=Mock(),
        video_catalog=None,
        residency=Mock(),
        cancel=Mock(),
        operations=Mock(),
        connect=connect,
    )
    status = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)
    connect.start.return_value = status

    assert studio.start_connect() == status
    connect.preflight.assert_called_once_with()

    connect.preflight.side_effect = StudioError("missing")
    with pytest.raises(StudioError, match="missing"):
        studio.start_connect()
    connect.start.assert_called_once_with()


def test_start_connect_leaves_the_listener_off_until_a_phone_is_paired():
    """With no paired phone the studio still starts. The page pairs the first phone, and its
    approval starts the listener."""
    from studio.l4_frameworks_and_drivers.studio import Studio

    connect = Mock()
    connect.has_devices.return_value = False
    studio = Studio(
        handler=Mock(),
        catalog=Mock(),
        video_catalog=None,
        residency=Mock(),
        cancel=Mock(),
        operations=Mock(),
        connect=connect,
    )

    assert studio.start_connect() is None
    connect.preflight.assert_called_once_with()
    connect.start.assert_not_called()


def test_every_cuda_provider_declares_a_footprint():
    """A model with no footprint is never kept under the boundary policy."""
    from studio.l3_interface_adapters.gateways.model_catalog.registry import BUILTIN_PROVIDERS

    missing = [
        provider.backend_id
        for provider in BUILTIN_PROVIDERS
        if provider.engine == "cuda" and provider.resident_gib is None
    ]

    assert missing == []


class Marks:
    """The record of prepared models, kept in the test: a real one writes beside the
    user's settings file."""

    def __init__(self):
        self.marked = []

    def mark_prepared(self, backend_id):
        self.marked.append(backend_id)


def test_prepare_models_builds_and_frees_every_configured_model(monkeypatch):
    from types import SimpleNamespace

    from studio.l4_frameworks_and_drivers import main

    calls = []
    marks = Marks()
    monkeypatch.setattr(main, "model_readiness", lambda config: marks)

    class Model:
        def prepare(self):
            calls.append("load")

        def release(self):
            calls.append("release")

    dependencies = []

    def create(config, *, execute_process, services):
        dependencies.append((execute_process, services))
        return Model()

    class Rewriter:
        def prepare(self):
            calls.append("rewriter")

    providers = [
        SimpleNamespace(backend_id=name, create=create, rewriter=rewriter, engine="")
        for name, rewriter in (("a", lambda config, name, services: Rewriter()), ("b", None), ("c", None))
    ]
    monkeypatch.setattr(main, "host_providers", lambda: providers)
    config = SimpleNamespace(
        visible_backends=("a",),
        visible_video_backends=("b",),
        visible_voice_backends=(),
        visible_music_backends=(),
    )

    report = main.prepare_models(config)

    assert [name for name, _ in report] == ["a", "b"]
    assert calls == ["load", "release", "rewriter", "load", "release"]
    assert marks.marked == ["a", "b"]
    assert len(dependencies) == 2
    assert dependencies[0][1] is dependencies[1][1]
    assert all(execute is services.run_process for execute, services in dependencies)


@pytest.mark.parametrize("config_name", ["studio.toml", "studio.cuda.toml", "all builtins"])
def test_prepare_constructs_real_provider_factories_with_fake_lifecycles(monkeypatch, config_name):
    import sys

    from studio.l4_frameworks_and_drivers import main

    if config_name == "studio.toml" and sys.platform == "linux":
        pytest.skip("the Mac configuration on the CUDA host")
    if config_name == "studio.cuda.toml" and sys.platform != "linux":
        pytest.skip("the CUDA configuration on the Mac")
    root = Path(__file__).resolve().parents[2]
    host_config = "studio.cuda.toml" if sys.platform == "linux" else "studio.toml"
    config = load_config(root / (host_config if config_name == "all builtins" else config_name))
    if config_name == "all builtins":
        by_kind = {
            kind: tuple(provider.backend_id for provider in main.host_providers() if provider.kind == kind)
            for kind in ("image", "video", "voice", "music", "language")
        }
        config = replace(
            config,
            visible_backends=by_kind["image"],
            visible_video_backends=by_kind["video"],
            visible_voice_backends=by_kind["voice"],
            visible_music_backends=by_kind["music"],
            visible_language_models=by_kind["language"],
        )
    lifecycle = main.PrepareModelsUseCase.execute
    calls = []
    prepared = []
    rewritten = set()
    monkeypatch.setattr(main, "model_readiness", lambda config: Marks())
    guide = SimpleNamespace(prepare=Mock())
    monkeypatch.setattr(main, "PinnedSkillProfileGateway", lambda skills, cache: guide)

    def execute(use_case, targets, on_start):
        for name, model, rewriter in targets:
            prepared.append(name)
            monkeypatch.setattr(model, "prepare", lambda name=name: calls.append((name, "load")))
            # A run's load would start the real engine; a prepare must never reach it.
            monkeypatch.setattr(model, "load", lambda name=name: calls.append((name, "run load")))
            monkeypatch.setattr(model, "release", lambda name=name: calls.append((name, "release")))
            if rewriter is not None:
                rewritten.add(name)
                monkeypatch.setattr(rewriter, "prepare", lambda name=name: calls.append((name, "rewriter")))
        return lifecycle(use_case, targets, on_start)

    monkeypatch.setattr(main.PrepareModelsUseCase, "execute", execute)

    report = main.prepare_models(config)

    report_names = {name for name, _ in report}
    assert report_names == set(prepared) | ({"prompt_profiles"} if "prompt_profiles" in report_names else set())
    assert calls == [
        event
        for name in prepared
        for event in [(name, "load"), (name, "release"), *([(name, "rewriter")] if name in rewritten else [])]
    ]
    if "prompt_profiles" in report_names:
        guide.prepare.assert_called_once_with()


def test_a_configured_model_is_ready_once_its_files_are_on_disk(monkeypatch, tmp_path):
    import json
    import sys

    from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.storage_assets import storage_assets_for
    from studio.l4_frameworks_and_drivers import main

    if sys.platform != "linux":
        pytest.skip("the CUDA readiness check")
    monkeypatch.setattr(main, "hub_cache", lambda: tmp_path)
    monkeypatch.setattr(main, "UNFINISHED_PREPARES", tmp_path / "unfinished")
    # The engine environments are uv's, one per script path, so a fresh checkout has none
    # built. This test is about the weights; it takes every environment as built.
    built = main.FileModelReadinessGateway
    monkeypatch.setattr(
        main,
        "FileModelReadinessGateway",
        lambda *args, **kwargs: built(*args, environment_gap=lambda script, python: None, **kwargs),
    )
    from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo import construction

    monkeypatch.setattr(construction, "DEFAULT_REWRITER_PACK_DIR", str(tmp_path / "packs"))
    config = load_config(Path(__file__).resolve().parents[2] / "studio.cuda.toml")

    # The shipped config runs the rewriter at fp8, so its two packs count as well: a prepare
    # builds them, and a run reads them.
    packs = ("Generate rewriter pack", "Edit rewriter pack")
    assert main.model_readiness(config).readiness("qwen_image_2_1_turbo").missing == ("Weights", *packs)
    asset = storage_assets_for("qwen_image_2_1_turbo")(config)[0]
    snapshot = tmp_path / f"models--{asset.location.replace('/', '--')}" / "snapshots" / asset.revision
    for pattern in asset.required:
        target = snapshot / pattern.replace("*", "model")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}")
    assert main.model_readiness(config).readiness("qwen_image_2_1_turbo").missing == packs
    for pack in construction.rewriter_pack_assets(config):
        folder = Path(pack.location)
        folder.mkdir(parents=True)
        (folder / "pack.json").write_text(json.dumps(pack.expected()))
    assert main.model_readiness(config).readiness("qwen_image_2_1_turbo").ready


def test_the_cuda_ltx_backend_and_its_rewriter_share_one_child_in_a_studio(tmp_path: Path):
    """The studio builds both with one ModelServices. Two children would each load the 80 GB
    video model, the second one for every rewrite."""
    import sys

    from studio.l2_use_cases.model_services import ModelServices
    from studio.l4_frameworks_and_drivers import main

    if sys.platform != "linux":
        pytest.skip("the CUDA LTX child")
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\ndefault_video_backend = "ltx_2_5"\n'
        'visible_video_backends = ["ltx_2_5"]\n[qwen_image_2_1]\nquantize = 0\n',
    )
    services = ModelServices(Mock())

    backend = build_video_backends(config, services=services)["ltx_2_5"]
    rewriter = main._build_rewriters(
        config, None, False, execute_process=Mock(), services=services, kind="video", names=("ltx_2_5",)
    )["ltx_2_5"]

    assert rewriter._child is backend._child
    assert rewriter.resident_in() == "ltx_2_5"


def test_an_unknown_language_model_lists_the_known_ids(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "LANGUAGE_MODEL_FACTORIES", {"writer": Mock()})
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_language_model = "missing"\nvisible_language_models = ["missing"]\n',
    )

    with pytest.raises(ConfigError, match=r"no language model called missing\. Known: writer"):
        main_module.build_language_models(config)


@pytest.mark.parametrize("stub, gateway_type", [(False, MlxVlmLanguageModelGateway), (True, StubLanguageModelGateway)])
def test_build_language_models_wires_the_visible_installed_checkpoint(monkeypatch, tmp_path, stub, gateway_type):
    record = MlxLanguageCheckpointRegistration("writer", "Writer", "owner/writer")
    offered = entry("language", "writer", record)
    hidden = entry("language", "hidden", replace(record, backend_id="hidden"))
    plugins = install(monkeypatch, [offered, hidden])
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\ndefault_language_model = "writer"\nvisible_language_models = ["writer"]\n',
    )

    models = main_module.build_language_models(config, plugins, stub)

    assert list(models) == ["writer"]
    assert isinstance(models["writer"], gateway_type)
    assert not models["writer"].is_loaded()
    offered.load.assert_called_once_with()
    hidden.load.assert_not_called()


def test_build_language_models_skips_built_ins_for_the_other_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "LANGUAGE_MODEL_FACTORIES", {})
    capabilities = LanguageCapabilities("writer", "Writer", engine="cuda")
    gateway = StubLanguageModelGateway(capabilities)
    plugins = install(
        monkeypatch, [entry("language", "writer", GatewayModelRegistration(capabilities, lambda _: gateway))]
    )
    config = settings(
        tmp_path,
        'default_backend = "qwen_image_2_1"\n'
        'default_language_model = "qwen3_4b_instruct"\n'
        'visible_language_models = ["qwen3_4b_instruct", "gemma_3_12b", "writer"]\n',
    )

    assert main_module.build_language_models(config, plugins) == {"writer": gateway}


def test_a_host_without_mlx_keeps_a_language_plugin_with_its_own_engine(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "available_engines", lambda: frozenset())
    caps = LanguageCapabilities("writer", "Writer", engine="")
    gateway = StubLanguageModelGateway(caps)
    create = Mock(return_value=gateway)
    plugins = install(
        monkeypatch,
        [
            entry("image", "example_image", fake_plugins()["image"]),
            entry("language", "writer", GatewayModelRegistration(caps, create)),
        ],
    )
    config = settings(
        tmp_path,
        'default_backend = "example_image"\n'
        'visible_language_models = ["qwen3_4b_instruct", "writer"]\n'
        "visible_video_backends = []\nvisible_voice_backends = []\nvisible_music_backends = []\n",
    )
    studio = main_module.create_studio(config, plugins=plugins, private_results_dir=tmp_path / "private")
    try:
        handler: Any = object.__new__(studio.handler)
        description = handler._prompts().describe()
        assert description["selected"] == "writer"
        assert [(model["id"], model["loaded"]) for model in description["models"]] == [("writer", False)]
        create.assert_called_once()
    finally:
        studio.shutdown()


def test_the_phone_transport_forwards_to_the_phone_listener(tmp_path, monkeypatch):
    """The pipe reaches the listener without /connect routes. The link keeps the studio port."""
    from studio.l4_frameworks_and_drivers import main

    assembly = Mock()
    monkeypatch.setattr(main, "assemble_studio", assembly)
    monkeypatch.setattr(main, "available_engines", lambda: frozenset({"mlx"}))
    config = replace(pack_settings(tmp_path), connect_identity_path=tmp_path / "identity")
    main.create_studio(config, stub=True, plugins=install(monkeypatch, pack_entries()), port=8766)
    connect = assembly.call_args.kwargs["connect"]
    assert connect._phone_port == 8776
    assert connect.status().port == 8766
