import os

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash import construction
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.construction import PROVIDER
from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.storage_assets import (
    ALLOWED_BITS,
    DEFAULT_BITS,
    DEFAULT_MODEL_DIR,
    DEFAULT_SHEETSAGE2_DIR,
    configured_bits,
    configured_sheetsage2_dir,
    sheetsage2_ready,
    storage_assets,
    weights_required,
)

backend = construction.ace_music_mlx_backend


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        assert backend_id == "ace_music_v1_flash"
        return self._section

    def required(self, backend_id, key):
        return self.backend(backend_id)[key]


def test_the_provider_names_the_mlx_engine_and_the_music_kind():
    assert PROVIDER.backend_id == "ace_music_v1_flash"
    assert PROVIDER.engine == "mlx" and PROVIDER.kind == "music"
    assert PROVIDER.settings == (("ace_music_v1_flash", frozenset({"model_dir", "bits", "sheetsage2_dir"})),)
    assert PROVIDER.storage_name == "ACE Music v1 Flash"
    assert (PROVIDER.resident_gib, PROVIDER.resident_credit_gib) == (14.0, 0.0)
    assert ALLOWED_BITS == (4, 8)


def test_the_memory_estimator_covers_only_the_measured_four_bit_build():
    estimator = PROVIDER.estimator
    assert estimator is not None
    assert estimator(Config({}))({"mode": "generate"}) == 14.0
    assert estimator(Config({"bits": 8}))({"mode": "generate"}) is None


def test_the_command_runs_the_child_through_uv_with_the_native_layout(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend(Config({}))

    assert gateway._child._command[:3] == ["/bin/uv", "run", "--script"]
    assert gateway._child._command[3].endswith("ace_music_mlx_child.py")
    assert gateway._child._command[-10:-2] == [
        "--models",
        os.path.expanduser(DEFAULT_MODEL_DIR),
        "--bits",
        "4",
        "--backend",
        "mlx",
        "--lm-backend",
        "mlx",
    ]
    assert gateway._child._command[-2:] == ["--sheetsage2-dir", os.path.expanduser(DEFAULT_SHEETSAGE2_DIR)]
    assert gateway.capabilities().backend_id == "ace_music_v1_flash"
    assert gateway.capabilities().badge == "MLX 4-bit"


def test_the_section_can_select_eight_bit_weights_and_its_own_folder(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = backend(Config({"bits": 8, "model_dir": "/models/ace"}))

    assert gateway._child._command[-10:-2] == [
        "--models",
        "/models/ace",
        "--bits",
        "8",
        "--backend",
        "mlx",
        "--lm-backend",
        "mlx",
    ]
    assert gateway.capabilities().badge == "MLX 8-bit"


@pytest.mark.parametrize("value", [16, 2, "8x", None])
def test_a_width_the_mlx_child_does_not_offer_is_refused(value):
    with pytest.raises(ModelConfigurationError, match="bits"):
        configured_bits(Config({"bits": value}))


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
    assert environment[0].location.endswith("ace_music_mlx_child.py")
    assert environment[0].python == ""


def test_storage_declares_the_weights_it_reads_for_the_selected_width():
    plain = storage_assets(Config({}))[0]

    assert plain.location == DEFAULT_MODEL_DIR
    assert plain.required == weights_required(DEFAULT_BITS)
    assert "lm-mlx-4bit/config.json" in plain.required

    eight = storage_assets(Config({"bits": 8, "model_dir": "/models/ace"}))[0]
    assert eight.location == "/models/ace"
    assert "lm-mlx-8bit/config.json" in eight.required


def test_the_default_model_dir_is_expandable():
    assert DEFAULT_MODEL_DIR.startswith("~/")
    assert os.path.expanduser(DEFAULT_MODEL_DIR) != DEFAULT_MODEL_DIR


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
    # Windows-style Scripts/python.exe is also accepted.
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
