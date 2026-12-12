import re

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import construction
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.construction import (
    FLASH_PROVIDER,
    PROVIDER,
    minimax_h3_cuda_backend,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.storage_assets import (
    DEFAULT_MODEL,
    FLASH_MODEL,
    flash_storage_assets,
    storage_assets,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return self._section[key]


def test_the_provider_names_the_cuda_engine_the_video_kind_and_its_storage():
    assert (PROVIDER.backend_id, PROVIDER.kind, PROVIDER.engine) == ("minimax_h3", "video", "cuda")
    assert PROVIDER.storage_name == "MiniMax H3"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (62.3, 62.3)
    assert [asset.location for asset in storage_assets(Config({}))] == [DEFAULT_MODEL]


def test_the_command_runs_the_child_with_the_model_and_a_pinned_revision_only_when_set(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    command = minimax_h3_cuda_backend(Config({}))._child._command
    assert command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert command[-2:] == ["--model", DEFAULT_MODEL]
    command = minimax_h3_cuda_backend(Config({"model": "me/h3", "revision": "abc"}))._child._command
    assert command[-4:] == ["--model", "me/h3", "--revision", "abc"]


def test_both_entries_count_clips_on_a_child_of_the_same_model_that_loads_no_weights(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    config = Config({"model": "me/h3"})
    for gateway in (minimax_h3_cuda_backend(config), construction.minimax_h3_flash_cuda_backend(config)):
        assert gateway._probe._command == [*construction.child_command(config), "--probe"]


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)
    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        minimax_h3_cuda_backend(Config({}))
    monkeypatch.setenv("UV", "/opt/uv")
    assert construction.uv_launcher() == "/opt/uv"


def test_flash_runs_the_same_child_with_its_flag_and_owns_only_its_transformers(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    gateway = construction.minimax_h3_flash_cuda_backend(Config({"model": "me/h3"}))
    assert gateway._child._command[-3:] == ["--model", "me/h3", "--flash"]
    assert gateway.capabilities().backend_id == "minimax_h3_flash"
    provider = construction.FLASH_PROVIDER
    assert (provider.backend_id, provider.kind, provider.engine) == ("minimax_h3_flash", "video", "cuda")
    assert provider.storage_name == "HyperFlow H3 Flash" and provider.resident_gib == 43.8
    assert provider.resident_credit_gib == 43.8
    assert [asset.location for asset in flash_storage_assets(Config({}))] == [DEFAULT_MODEL, FLASH_MODEL]


def test_the_flash_entry_declares_the_memory_estimator():
    factory = FLASH_PROVIDER.estimator
    assert factory is not None
    estimator = factory(Config({}))

    assert estimator({"mode": "generate", "width": 512, "height": 288, "num_frames": 124}) == 50.5


def test_the_base_entry_declares_the_memory_estimator():
    factory = PROVIDER.estimator
    assert factory is not None
    estimator = factory(Config({}))

    assert estimator({"mode": "generate", "width": 512, "height": 288, "num_frames": 124}) == 71.8


def test_base_h3_requires_the_transformers_and_flash_requires_only_the_shared_files():
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import (
        minimax_h3_cuda_child as child,
    )

    base = storage_assets(Config({}))[0]
    assert base.revision == child.DEFAULT_REVISION
    assert "transformer/*.safetensors" in base.required and "transformer_ref/*.safetensors" in base.required

    shared, flash = flash_storage_assets(Config({}))
    assert "transformer/*.safetensors" not in shared.required
    assert "text_encoder/*.safetensors" in shared.required
    assert flash.revision == child.FLASH_REVISION and "fl2va_bf16/*.safetensors" in flash.required


def test_another_model_or_revision_gets_no_budget_and_no_credit():
    custom = Config({"model": "me/h3"})
    revision = Config({"revision": "abc"})

    for provider in (PROVIDER, FLASH_PROVIDER):
        assert provider.resident_gib_for_config is not None
        assert provider.resident_credit_gib_for_config is not None
        assert provider.resident_gib_for_config(custom) is None
        assert provider.resident_credit_gib_for_config(custom) is None
        assert provider.resident_gib_for_config(revision) is None
        assert provider.resident_credit_gib_for_config(revision) is None
        assert provider.resident_gib_for_config(Config({})) == provider.resident_gib
        assert provider.resident_credit_gib_for_config(Config({})) == provider.resident_credit_gib


@pytest.mark.parametrize("provider", [PROVIDER, FLASH_PROVIDER])
@pytest.mark.parametrize("section", [{"model": "someone/H3-finetune"}, {"revision": "0123abc"}])
def test_an_unmeasured_model_or_revision_has_no_memory_figure(provider, section):
    payload = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}
    assert provider.estimator(Config({}))(payload) is not None
    assert provider.estimator(Config(section))(payload) is None


def test_a_reference_clips_edge_comes_from_the_section_or_the_measured_default(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    assert minimax_h3_cuda_backend(Config({}))._reference_edge == construction.REFERENCE_EDGE
    assert construction.minimax_h3_flash_cuda_backend(Config({"reference_edge": 384}))._reference_edge == 384
    for edge in (224, 300):
        with pytest.raises(ModelConfigurationError, match="reference_edge is a multiple of 32, at least 256"):
            minimax_h3_cuda_backend(Config({"reference_edge": edge}))


@pytest.mark.parametrize("factory", ["minimax_h3_cuda_backend", "minimax_h3_flash_cuda_backend"])
def test_the_plan_prices_an_edit_source_on_the_edge_the_run_sends(monkeypatch, factory):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    for section, edge in (({}, 288), ({"reference_edge": 384}, 384)):
        backend = getattr(construction, factory)(Config(section))
        estimate = backend.capabilities().estimate
        assert estimate is not None and estimate.source_edge == backend._reference_edge == edge


@pytest.mark.parametrize("factory", ["minimax_h3_cuda_backend", "minimax_h3_flash_cuda_backend"])
def test_base_and_flash_offer_the_lora_tables_of_the_h3_section(monkeypatch, tmp_path, factory):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    path = tmp_path / "old_film.safetensors"
    path.write_bytes(b"weights")
    section = {"loras": [{"id": "old_film", "label": "Old film", "path": str(path)}], "max_loras": 2}

    gateway = getattr(construction, factory)(Config(section))

    assert [lora.id for lora in gateway.capabilities().loras] == ["old_film"]
    assert gateway.capabilities().max_loras == 2
    assert gateway._loras.paths(()) == ()
    assert "loras" in construction.H3_KEYS and "max_loras" in construction.H3_KEYS


@pytest.mark.parametrize("factory", ["minimax_h3_cuda_backend", "minimax_h3_flash_cuda_backend"])
def test_a_table_with_modes_and_a_credit_loads_as_on_the_mac(monkeypatch, tmp_path, factory):
    # One [[minimax_h3.loras]] list serves the Mac and CUDA, so CUDA reads the same keys.
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    path = tmp_path / "old_film.safetensors"
    path.write_bytes(b"weights")
    table = {"id": "old_film", "label": "Old film", "path": str(path), "modes": ["generate"], "credit": "by someone"}

    lora = getattr(construction, factory)(Config({"loras": [table]})).capabilities().loras[0]

    assert lora.modes == ("generate",)
    assert lora.credit == "by someone"


def test_without_tables_neither_offers_a_lora(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    assert construction.minimax_h3_cuda_backend(Config({})).capabilities().loras == ()
    assert construction.minimax_h3_flash_cuda_backend(Config({})).capabilities().loras == ()


@pytest.mark.parametrize("factory", ["minimax_h3_cuda_backend", "minimax_h3_flash_cuda_backend"])
def test_the_gateway_gets_each_tables_declared_transformer(monkeypatch, tmp_path, factory):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    for name in ("remake", "old_film"):
        (tmp_path / f"{name}.safetensors").write_bytes(b"weights")
    tables = [
        {"id": "remake", "label": "Remake", "path": str(tmp_path / "remake.safetensors"), "transformer": "fl2va"},
        {"id": "old_film", "label": "Old film", "path": str(tmp_path / "old_film.safetensors")},
    ]
    gateway = getattr(construction, factory)(Config({"loras": tables}))
    assert gateway._transformers == {"remake": "fl2va"}


@pytest.mark.parametrize("factory", ["minimax_h3_cuda_backend", "minimax_h3_flash_cuda_backend"])
def test_a_table_naming_a_transformer_h3_does_not_have_stops_the_studio_at_start(monkeypatch, tmp_path, factory):
    # Base and Flash read one list, so both refuse it, and both start with a known one.
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    (tmp_path / "remake.safetensors").write_bytes(b"weights")
    table = {"id": "remake", "label": "Remake", "path": str(tmp_path / "remake.safetensors")}
    with pytest.raises(
        ModelConfigurationError,
        match=re.escape("[[minimax_h3.loras]] remake names transformer ref2va. H3 on CUDA knows fl2va."),
    ):
        getattr(construction, factory)(Config({"loras": [{**table, "transformer": "ref2va"}]}))
    assert getattr(construction, factory)(Config({"loras": [{**table, "transformer": "fl2va"}]}))._transformers == {
        "remake": "fl2va"
    }


def test_a_remake_table_is_offered_at_the_forwards_its_run_takes(monkeypatch, tmp_path):
    # The plan prices a Remake pick from the offered record; the gateway sends the same count.
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import TRANSFORMER_RUNS

    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    for name in ("remake", "old_film"):
        (tmp_path / f"{name}.safetensors").write_bytes(b"weights")
    tables = [
        {"id": "remake", "label": "Remake", "path": str(tmp_path / "remake.safetensors"), "transformer": "fl2va"},
        {"id": "old_film", "label": "Old film", "path": str(tmp_path / "old_film.safetensors")},
    ]
    offered = {
        lora.id: lora.forwards for lora in minimax_h3_cuda_backend(Config({"loras": tables})).capabilities().loras
    }
    assert offered == {"remake": TRANSFORMER_RUNS["fl2va"]["forwards"], "old_film": 0}
    # remake_payload shows the painted frames as pictures; the plan names them so.
    shown = {
        lora.id: lora.keyframes_as_pictures
        for lora in minimax_h3_cuda_backend(Config({"loras": tables})).capabilities().loras
    }
    assert shown == {"remake": True, "old_film": False}
    assert TRANSFORMER_RUNS["fl2va"]["forwards"] == 6


def test_flash_offers_no_table_whose_transformer_only_base_runs(monkeypatch, tmp_path):
    # Flash refuses a Remake pick at its run, so its record does not offer one. Base keeps it.
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    for name in ("remake", "old_film"):
        (tmp_path / f"{name}.safetensors").write_bytes(b"weights")
    tables = [
        {"id": "remake", "label": "Remake", "path": str(tmp_path / "remake.safetensors"), "transformer": "fl2va"},
        {"id": "old_film", "label": "Old film", "path": str(tmp_path / "old_film.safetensors")},
    ]
    config = Config({"loras": tables})
    flash = construction.minimax_h3_flash_cuda_backend(config)

    assert [lora.id for lora in flash.capabilities().loras] == ["old_film"]
    assert [lora.id for lora in minimax_h3_cuda_backend(config).capabilities().loras] == ["remake", "old_film"]
    # A caller that names it anyway still gets the run's refusal, which needs the declaration.
    assert flash._transformers == {"remake": "fl2va"}


@pytest.mark.parametrize("provider", (PROVIDER, FLASH_PROVIDER))
def test_each_entry_estimates_a_clip_on_the_configured_reference_edge(provider, monkeypatch):
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import flash_memory_estimate, memory_estimate

    seen = []
    for module in (memory_estimate, flash_memory_estimate):
        monkeypatch.setattr(module, "estimate_with", lambda fit, payload, edge: seen.append(edge))
    assert provider.estimator is not None
    provider.estimator(Config({"reference_edge": 448}))({"mode": "generate"})
    provider.estimator(Config({}))({"mode": "generate"})

    assert seen == [448, 288]


def remake_config(tmp_path, transformer="fl2va"):
    (tmp_path / "remake.safetensors").write_bytes(b"weights")
    table = {"id": "remake", "label": "Remake", "path": str(tmp_path / "remake.safetensors")}
    return Config({"loras": [{**table, "transformer": transformer}]})


def test_a_remake_table_budgets_the_bf16_idle_and_keeps_the_nvfp4_credit(tmp_path):
    assert PROVIDER.resident_gib_for_config is not None and PROVIDER.resident_credit_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(remake_config(tmp_path)) == 87.2
    assert PROVIDER.resident_credit_gib_for_config(remake_config(tmp_path)) == 62.3
    assert PROVIDER.resident_gib_for_config(Config({})) == 62.3


def test_the_base_estimator_prices_an_edit_on_a_remake_table_at_the_remake_peak(tmp_path):
    payload = {**R12_REMAKE, "loras": [{"id": "remake"}]}
    factory = PROVIDER.estimator
    assert factory is not None
    assert factory(remake_config(tmp_path))(payload) == 111.4
    assert factory(Config({}))(payload) is None


def test_a_remake_table_keeps_the_configured_reference_edge_for_other_runs(tmp_path, monkeypatch):
    from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import memory_estimate

    seen = []
    monkeypatch.setattr(memory_estimate, "estimate_with", lambda fit, payload, edge: seen.append(edge))
    config = Config({**remake_config(tmp_path)._section, "reference_edge": 448})
    factory = PROVIDER.estimator
    assert factory is not None
    estimate = factory(config)

    estimate({"mode": "generate"})
    payload = {**R12_REMAKE, "loras": [{"id": "remake"}]}
    assert estimate(payload) == 111.4

    assert seen == [448]


def painted(*frames: int) -> list[dict]:
    """The runs' 832 x 480 painted frames, as the Run check reads each one's header."""
    return [{"kind": "keyframe", "frame_index": frame, "width": 832, "height": 480} for frame in frames]


# R12 and R14 as the Run check reads them, with the decoded size of their shared source.
R12_REMAKE = {
    "kind": "video",
    "backend": "minimax_h3",
    "mode": "edit",
    "width": 832,
    "height": 480,
    "num_frames": 226,
    "loras": [{"id": "remake", "strength": 1.0}],
    "source_width": 832,
    "source_height": 480,
    "source_frames": 226,
    "references": painted(12, 184),
}
R14_REMAKE = {**R12_REMAKE, "width": 1280, "height": 704, "num_frames": 124, "references": painted(12)}


def spark_admission(config, enabled, machine_name):
    import sys

    from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import (
        CatalogMemoryEstimateGateway,
    )
    from studio.l3_interface_adapters.gateways.model_catalog.registry import SPARK_TOTAL_MEMORY_GIB, UNIFIED_MEMORY

    assert PROVIDER.estimator is not None and PROVIDER.ceiling is not None
    estimates = CatalogMemoryEstimateGateway(
        {("video", "minimax_h3"): PROVIDER.estimator(config)},
        ceilings={("video", "minimax_h3"): PROVIDER.ceiling(config)},
        platform=sys.platform,
        total_memory_gib=SPARK_TOTAL_MEMORY_GIB,
        tolerance_gib=0.5,
        machine=UNIFIED_MEMORY,
        machine_name=lambda: machine_name or UNIFIED_MEMORY,
    )
    total = int(SPARK_TOTAL_MEMORY_GIB * 1024**3)
    return ResourceAdmission(lambda: (total, total), estimates, InMemoryStudioSettingsGateway(enabled))


@pytest.mark.parametrize("enabled", (True, False))
def test_a_remake_past_the_spark_is_refused_with_its_limit_whether_or_not_the_check_is_on(tmp_path, enabled):
    """R14 completed with 3.38 GiB free, inside the 8 GiB reserve: this branch refuses its size."""
    from studio.l1_entities.errors import InvalidJob

    admission = spark_admission(remake_config(tmp_path), enabled, "")

    with pytest.raises(InvalidJob) as refused:
        admission.check(R14_REMAKE)
    assert str(refused.value) == (
        "This request needs about 117.1 GiB. The figure extends the measurements on this machine model "
        "past the largest request measured, so it is an estimate, not a measured peak. It passes the "
        "113.7 GiB this machine can give a run: 121.7 GiB less 8 GiB reserved for the operating system. "
        "Choose a smaller size or fewer frames."
    )


@pytest.mark.parametrize("enabled", (True, False))
def test_the_measured_remake_and_a_plain_edit_of_r14_size_pass_the_ceiling(tmp_path, enabled):
    admission = spark_admission(remake_config(tmp_path), enabled, "")
    plain = {key: value for key, value in R14_REMAKE.items() if key != "loras"}

    assert admission.check(R12_REMAKE) is None
    assert admission.check(plain) is None
    assert admission.check({**R14_REMAKE, "loras": []}) is None


def sent(width: int, height: int, frames: int, count: int) -> dict:
    """A Remake as a client sends it: no source size, and painted frames without their size."""
    references = [{"kind": "keyframe", "frame_index": frame} for frame in range(count)]
    payload = {key: value for key, value in R12_REMAKE.items() if not key.startswith("source_")}
    return {**payload, "width": width, "height": height, "num_frames": frames, "references": references}


@pytest.mark.parametrize("enabled", (True, False))
def test_a_remake_that_fits_at_its_fewest_rows_passes_the_ceiling_before_it_runs(tmp_path, enabled):
    """At its widest sizes this request reads 114.1 GiB; with square sources it reads 111.4."""
    admission = spark_admission(remake_config(tmp_path), enabled, "")

    assert admission.refuse_never_fits(sent(832, 480, 226, 3)) is None


@pytest.mark.parametrize("enabled", (True, False))
def test_a_remake_whose_decoded_sizes_pass_the_spark_is_refused_at_run(tmp_path, enabled):
    """The Run check reads the decoded sizes: a 1408 x 480 source and 1920 x 480 painted frames."""
    from studio.l1_entities.errors import InvalidJob

    admission = spark_admission(remake_config(tmp_path), enabled, "")
    decoded = {
        **sent(832, 480, 226, 3),
        "source_width": 1408,
        "source_height": 480,
        "source_frames": 226,
        "references": [{**entry, "width": 1920, "height": 480} for entry in sent(832, 480, 226, 3)["references"]],
    }

    with pytest.raises(InvalidJob, match=r"needs about 114\.1 GiB"):
        admission.check(decoded)


@pytest.mark.parametrize("enabled", (True, False))
def test_a_remake_past_the_spark_at_its_fewest_rows_is_refused_before_it_runs(tmp_path, enabled):
    from studio.l1_entities.errors import InvalidJob

    admission = spark_admission(remake_config(tmp_path), enabled, "")

    with pytest.raises(InvalidJob, match=r"needs about 115\.5 GiB"):
        admission.refuse_never_fits(sent(1280, 704, 243, 0))


def test_the_remake_ceiling_holds_on_the_calibrated_host_only(tmp_path):
    admission = spark_admission(remake_config(tmp_path), False, "a discrete CUDA device")

    assert admission.check(R14_REMAKE) is None


def test_a_remake_ceiling_reads_the_measured_model_only(tmp_path):
    assert PROVIDER.ceiling is not None
    assert PROVIDER.ceiling(Config({**remake_config(tmp_path)._section, "revision": "main"}))(R14_REMAKE) is None
    assert PROVIDER.ceiling(Config({}))(R14_REMAKE) is None
