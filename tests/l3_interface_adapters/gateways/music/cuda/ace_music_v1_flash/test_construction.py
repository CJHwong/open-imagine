import os

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash import construction
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.construction import PROVIDER
from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.storage_assets import (
    ALLOWED_BITS,
    ALLOWED_LM_BACKENDS,
    DEFAULT_BITS,
    DEFAULT_GPU_MEMORY_UTILIZATION,
    DEFAULT_LM_BACKEND,
    DEFAULT_MODEL_DIR,
    DEFAULT_SHEETSAGE2_DIR,
    configured_bits,
    configured_gpu_memory_utilization,
    configured_lm_backend,
    configured_sheetsage2_dir,
    language_model_folder,
    sheetsage2_ready,
    storage_assets,
    weights_required,
)

backend = construction.ace_music_cuda_backend


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        assert backend_id == "ace_music_v1_flash"
        return self._section

    def required(self, backend_id, key):
        return self.backend(backend_id)[key]


def test_the_provider_names_the_cuda_engine_and_the_music_kind():
    assert PROVIDER.backend_id == "ace_music_v1_flash"
    assert PROVIDER.engine == "cuda" and PROVIDER.kind == "music"
    assert PROVIDER.settings == (
        (
            "ace_music_v1_flash",
            frozenset({"model_dir", "bits", "lm_backend", "gpu_memory_utilization", "sheetsage2_dir"}),
        ),
    )
    assert PROVIDER.storage_name == "ACE Music v1 Flash"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (23.0, 0.0)
    assert ALLOWED_BITS == (4, 8, 16)
    assert ALLOWED_LM_BACKENDS == ("vllm", "transformers")
    assert (DEFAULT_LM_BACKEND, DEFAULT_BITS, DEFAULT_GPU_MEMORY_UTILIZATION) == ("vllm", 8, 0.35)


def test_the_memory_estimator_covers_only_the_measured_int8_vllm_build():
    estimator = PROVIDER.estimator
    assert estimator is not None
    assert estimator(Config({}))({"mode": "generate"}) == 28.0
    assert estimator(Config({"bits": 4}))({"mode": "generate"}) is None
    assert estimator(Config({"lm_backend": "transformers"}))({"mode": "generate"}) is None
    assert estimator(Config({"gpu_memory_utilization": 0.5}))({"mode": "generate"}) is None


def test_the_command_runs_the_child_through_uv_with_the_cuda_build(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend(Config({}))

    assert gateway._child._command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert gateway._child._command[5].endswith("ace_music_cuda_child.py")
    assert gateway._child._command[-12:-2] == [
        "--models",
        os.path.expanduser(DEFAULT_MODEL_DIR),
        "--bits",
        "8",
        "--backend",
        "pytorch",
        "--lm-backend",
        "vllm",
        "--gpu-memory-utilization",
        "0.35",
    ]
    assert gateway._child._command[-2:] == ["--sheetsage2-dir", os.path.expanduser(DEFAULT_SHEETSAGE2_DIR)]
    assert gateway.capabilities().backend_id == "ace_music_v1_flash"
    assert gateway.capabilities().badge == "CUDA INT8"


def test_the_section_can_select_a_bf16_transformers_build_and_its_own_folder(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend(
        Config(
            {
                "bits": 16,
                "lm_backend": "transformers",
                "model_dir": "/models/ace",
                "gpu_memory_utilization": 0.5,
            }
        )
    )

    assert gateway._child._command[-12:-2] == [
        "--models",
        "/models/ace",
        "--bits",
        "16",
        "--backend",
        "pytorch",
        "--lm-backend",
        "transformers",
        "--gpu-memory-utilization",
        "0.5",
    ]
    assert gateway.capabilities().badge == "CUDA BF16"


@pytest.mark.parametrize("value", [2, 3, 32, "8x", None])
def test_a_width_the_cuda_child_does_not_offer_is_refused(value):
    with pytest.raises(ModelConfigurationError, match="bits"):
        configured_bits(Config({"bits": value}), "vllm")


def test_transformers_requires_bf16_weights():
    with pytest.raises(ModelConfigurationError, match="BF16"):
        configured_bits(Config({"bits": 8, "lm_backend": "transformers"}), "transformers")
    assert configured_bits(Config({"lm_backend": "transformers"}), "transformers") == 16


def test_an_unknown_language_backend_is_refused():
    with pytest.raises(ModelConfigurationError, match="lm_backend"):
        configured_lm_backend(Config({"lm_backend": "cpp"}))


@pytest.mark.parametrize("value", [0, 1, 1.2, "x", None])
def test_a_gpu_share_outside_the_vllm_range_is_refused(value):
    with pytest.raises(ModelConfigurationError, match="gpu_memory_utilization"):
        configured_gpu_memory_utilization(Config({"gpu_memory_utilization": value}))


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        backend(Config({}))


def test_the_launcher_prefers_the_parents_uv(monkeypatch):
    monkeypatch.setenv("UV", "/from/parent/uv")
    assert construction.uv_launcher() == "/from/parent/uv"


def test_the_environment_asset_is_the_child_script():
    environments = PROVIDER.environments
    assert environments is not None
    environment = environments(Config({}))

    assert len(environment) == 1
    assert environment[0].location.endswith("ace_music_cuda_child.py")
    assert environment[0].python == "3.12"


def test_storage_declares_the_weights_it_reads_for_each_build():
    plain = storage_assets(Config({}))[0]

    assert plain.location == DEFAULT_MODEL_DIR
    assert plain.required == weights_required(DEFAULT_BITS, DEFAULT_LM_BACKEND)
    assert "lm-int8/config.json" in plain.required

    four = storage_assets(Config({"bits": 4, "model_dir": "/models/ace"}))[0]
    assert four.location == "/models/ace" and "lm-int4/config.json" in four.required

    bf16 = storage_assets(Config({"bits": 16, "lm_backend": "transformers"}))[0]
    assert "lm/config.json" in bf16.required
    assert language_model_folder(16, "vllm") == "lm"
    assert language_model_folder(8, "vllm") == "lm-int8"
    assert language_model_folder(16, "transformers") == "lm"


def test_sheetsage2_modes_are_offered_only_when_the_folder_is_ready(tmp_path):
    assert configured_sheetsage2_dir(Config({})) == os.path.expanduser(DEFAULT_SHEETSAGE2_DIR)
    assert configured_sheetsage2_dir(Config({"sheetsage2_dir": "/ss2"})) == "/ss2"
    assert sheetsage2_ready(tmp_path) is False
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    model = tmp_path / "SheetSage2"
    encoder = tmp_path / "MERT-v2-FullSong"
    model.mkdir()
    encoder.mkdir()
    for path in (model / "infer.py", model / "config.json", encoder / "model.safetensors"):
        path.write_text("")
    assert sheetsage2_ready(tmp_path) is True
    python.unlink()
    script = tmp_path / ".venv" / "Scripts" / "python.exe"
    script.parent.mkdir(parents=True)
    script.write_text("")
    assert sheetsage2_ready(tmp_path) is True


def test_a_ready_sheetsage2_folder_adds_transcribe_and_cover_modes(tmp_path, monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    monkeypatch.setattr(construction, "sheetsage2_ready", lambda directory: True)

    gateway = backend(Config({"sheetsage2_dir": str(tmp_path)}))

    assert gateway.capabilities().modes == ("generate", "plan", "transcribe", "cover")
    assert gateway._child._command[-2:] == ["--sheetsage2-dir", str(tmp_path)]
