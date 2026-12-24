"""A prepare installs the engine, the shared parts and one transformer, and fetches nothing twice."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import install as installer
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import FLASH_PROVIDER, PROVIDER
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import (
    BASE_PACK,
    ENGINE_COMMIT,
    FLASH_PACK,
    shared_ready,
    weights_ready,
)
from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway

GIB = 10**9


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def write_pack(folder, flash=False):
    write(folder / "config.json", "{}")
    write(folder / "quant_config.json", json.dumps({"bits": 8, "group_size": 64}))
    names = [f"model-{number:05d}-of-00007.safetensors" for number in range(1, 8)]
    for name in names:
        write(folder / name)
    write(folder / "model.safetensors.index.json", json.dumps({"weight_map": {name: name for name in names}}))
    if flash:
        write(folder / "flash.json", json.dumps({"hyperflow_gate": 1, "dropped_blocks": []}))


class Machine:
    """The hub, git and the converter. Each writes what the real one writes."""

    def __init__(self, tmp_path, monkeypatch):
        self.engine, self.models = tmp_path / "engines" / "h3", tmp_path / "models"
        self.fetched, self.steps = [], []
        self.commit, self.converts, self.free = ENGINE_COMMIT, True, 500 * GIB
        monkeypatch.setattr(installer, "fetch_repository", self.fetch)
        monkeypatch.setattr(installer, "run_step", self.step)
        monkeypatch.setattr(installer, "uv_path", lambda: "/bin/uv")
        monkeypatch.setattr(installer.subprocess, "run", self.head)
        monkeypatch.setattr(installer.shutil, "which", lambda name: f"/bin/{name}")
        monkeypatch.setattr(installer.shutil, "disk_usage", lambda path: SimpleNamespace(free=self.free))

    def fetch(self, repository, *, revision, allow_patterns, local_dir):
        assert len(revision) == 40
        self.fetched.append(Path(local_dir).relative_to(self.models).as_posix())
        if repository.startswith("pipenetwork/"):
            write_pack(Path(local_dir))
            return
        for name in allow_patterns:
            write(Path(local_dir) / name.replace("*", "part.safetensors"))

    def step(self, command, what):
        self.steps.append(what)
        if "clone" in command:
            write(Path(command[-1]) / "scripts" / "generate_staged.py")
        if "--out" in command and self.converts:
            source = Path(command[command.index("--src") + 1])
            assert (source / "part.safetensors").is_file()
            write_pack(Path(command[command.index("--out") + 1]), flash=True)

    def head(self, command, **_):
        return SimpleNamespace(stdout=self.commit + "\n")

    def install(self, pack):
        installer.install(self.engine, self.models, pack)

    def readiness(self, provider):
        config = SimpleNamespace(
            backend=lambda section: {"engine_dir": str(self.engine), "model_dir": str(self.models)}
        )
        assets = (*provider.storage_assets(config), *provider.ready_assets(config))
        return FileModelReadinessGateway({provider.backend_id: assets}, self.models).readiness(provider.backend_id)


@pytest.fixture
def machine(tmp_path, monkeypatch):
    return Machine(tmp_path, monkeypatch)


def test_flash_installs_the_engine_the_shared_parts_and_a_converted_pack(machine):
    assert machine.readiness(FLASH_PROVIDER).missing == ("Weights", "Text encoder and VAEs", "Engine source")

    machine.install(FLASH_PACK)

    assert machine.fetched == ["ddalcu-q8", "upstream-meta", "h3-flash-dit-q8/source"]
    assert machine.steps == [
        "download the H3 engine",
        "check out the pinned H3 engine",
        "convert the H3 Flash weights",
    ]
    assert weights_ready(machine.models, FLASH_PACK)
    assert not (machine.models / FLASH_PACK / "source").exists()
    assert (machine.models / FLASH_PACK / "LICENSE").is_file()
    assert machine.readiness(FLASH_PROVIDER).ready


def test_a_folder_with_only_flash_in_it_is_not_base_h3(machine):
    machine.install(FLASH_PACK)

    assert machine.readiness(PROVIDER).missing == ("Weights",)

    machine.install(BASE_PACK)
    assert machine.fetched[3:] == ["h3-dit-q8"]
    assert machine.readiness(PROVIDER).ready


def test_a_second_prepare_fetches_nothing(machine):
    machine.install(FLASH_PACK)
    machine.fetched.clear()
    machine.steps.clear()
    machine.free = 0

    machine.install(FLASH_PACK)

    assert machine.fetched == [] and machine.steps == []


def test_a_conversion_that_ends_early_keeps_its_source_and_never_reads_as_a_pack(machine):
    machine.converts = False

    with pytest.raises(StudioError, match="its pack is not complete"):
        machine.install(FLASH_PACK)

    assert (machine.models / FLASH_PACK / "source" / "LICENSE").is_file()
    assert machine.readiness(FLASH_PROVIDER).missing == ("Weights",)


@pytest.mark.parametrize(("pack", "needed"), [(FLASH_PACK, 72), (BASE_PACK, 71)])
def test_a_disk_without_room_refuses_before_the_first_byte(machine, pack, needed):
    machine.free = 40 * GIB

    with pytest.raises(StudioError, match=f"needs about {needed} GB.*has 40 GB free"):
        machine.install(pack)

    assert machine.fetched == [] and machine.steps == []


def test_a_folder_that_holds_another_commit_is_left_alone(machine):
    write(machine.engine / "scripts" / "generate_staged.py")
    machine.commit = "0" * 40

    with pytest.raises(StudioError, match="does not hold the pinned H3 engine"):
        machine.install(FLASH_PACK)

    assert machine.steps == []


def test_an_engine_folder_that_git_cannot_read_is_left_alone(machine, monkeypatch):
    machine.engine.mkdir(parents=True)

    def absent(*_, **__):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", absent)
    with pytest.raises(StudioError, match="does not hold the pinned H3 engine"):
        installer.install_engine(machine.engine)


def test_a_machine_without_git_is_told_so(machine, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)

    with pytest.raises(StudioError, match="Put git on PATH"):
        installer.install_engine(machine.engine)


def test_a_studio_outside_its_repository_names_the_missing_converter(machine, monkeypatch, tmp_path):
    monkeypatch.setattr(installer, "CONVERTER", tmp_path / "absent.py")

    with pytest.raises(StudioError, match="converter is not at"):
        machine.install(FLASH_PACK)


def test_the_converter_and_its_requirements_are_where_the_install_looks():
    assert installer.CONVERTER.is_file() and installer.REQUIREMENTS.is_file()


def test_a_shared_folder_that_cannot_be_read_is_not_ready(monkeypatch, tmp_path):
    def refuse(self):
        raise PermissionError(self)

    monkeypatch.setattr(Path, "is_file", refuse)
    assert not shared_ready(tmp_path)
