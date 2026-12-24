"""Install what a run of H3 or H3 Flash reads: the engine source, the shared parts and one transformer.

A prepare calls this. Each step runs in a process a Cancel can kill, and a step whose files are
already in place does nothing, so a folder that a person filled by hand is left as it is.
"""

import shutil
import subprocess
from pathlib import Path

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways.preparation import fetch_repository, run_step, uv_path
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.download import BASE_SOURCE, SHARED_SOURCES
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import (
    BASE_PACK,
    ENGINE_COMMIT,
    FLASH_PACK,
    FLASH_SOURCE,
    shared_ready,
    weights_ready,
)

ENGINE_REPOSITORY = "https://github.com/mrbizarro/minimax-h3-mlx.git"
CONVERTER = Path(__file__).resolve().parents[6] / "scripts" / "convert_h3_flash.py"
REQUIREMENTS = Path(__file__).with_name("engine-requirements.txt")
FLASH_FOLDER = "fl2va_int8_convrot"
# The most each part takes on disk, in GB. Flash holds its 16 GB source beside the 20 GB pack
# until the conversion ends.
SHARED_GB = 35
BASE_GB = 36
FLASH_GB = 37


def install(engine: Path, models: Path, pack: str) -> None:
    """Everything that a run on `pack` reads, except the Python environment of the worker."""
    _check_space(models, pack)
    install_engine(engine)
    if not shared_ready(models):
        for source in SHARED_SOURCES:
            _fetch(models, source)
    if weights_ready(models, pack):
        return
    if pack == BASE_PACK:
        _fetch(models, BASE_SOURCE)
    else:
        _install_flash(engine, models)


def install_engine(engine: Path) -> None:
    """Clone the engine at its pinned commit. The clone gets its name only when it is complete."""
    if engine.exists():
        if _commit(engine) != ENGINE_COMMIT:
            raise StudioError(
                f"{engine} does not hold the pinned H3 engine, commit {ENGINE_COMMIT[:8]}. "
                "Move that folder away, then prepare the model again."
            )
        return
    git = shutil.which("git")
    if git is None:
        raise StudioError("Put git on PATH. The H3 engine is fetched with it.")
    partial = engine.with_name(f"{engine.name}.partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.parent.mkdir(parents=True, exist_ok=True)
    clone = [git, "clone", "--filter=blob:none", "--no-checkout", ENGINE_REPOSITORY, str(partial)]
    run_step(clone, "download the H3 engine")
    run_step([git, "-C", str(partial), "checkout", "--detach", ENGINE_COMMIT], "check out the pinned H3 engine")
    partial.rename(engine)


def _commit(engine: Path) -> str:
    try:
        answer = subprocess.run(["git", "-C", str(engine), "rev-parse", "HEAD"], capture_output=True, text=True)
    except OSError:
        return ""
    return answer.stdout.strip()


def _check_space(models: Path, pack: str) -> None:
    """Refuse before the first byte: a disk that fills up at 40 GB wastes an hour."""
    needed = 0 if shared_ready(models) else SHARED_GB
    if not weights_ready(models, pack):
        needed += BASE_GB if pack == BASE_PACK else FLASH_GB
    if not needed:
        return
    models.mkdir(parents=True, exist_ok=True)
    already = sum(path.stat().st_size for path in _downloads(models, pack)) / 1e9
    free = shutil.disk_usage(models).free / 1e9
    if free + already < needed:
        raise StudioError(
            f"The download needs about {needed - already:.0f} GB, and the disk of {models} has {free:.0f} GB free."
        )


def _downloads(models: Path, pack: str) -> list[Path]:
    """The files an earlier, unfinished install left in the folders this one fills."""
    folders = [pack, *(folder for _, _, folder, _ in SHARED_SOURCES)]
    return [path for folder in folders for path in (models / folder).rglob("*") if path.is_file()]


def _fetch(models: Path, source: tuple) -> None:
    repository, revision, folder, files = source
    fetch_repository(repository, revision=revision, allow_patterns=files, local_dir=models / folder)


def _install_flash(engine: Path, models: Path) -> None:
    """Download the INT8 release and convert it. No pack in the engine's layout is published.

    The converter writes `flash.json` last, and a run asks for that file, so a conversion that
    was cut short never reads as a pack. The source stays until the pack is complete, so the
    next try does not download it again.
    """
    if not CONVERTER.is_file():
        raise StudioError(f"The H3 Flash converter is not at {CONVERTER}. Run the studio from its repository.")
    repository, revision = FLASH_SOURCE
    pack = models / FLASH_PACK
    source = pack / "source"
    patterns = (f"{FLASH_FOLDER}/*", "LICENSE", "NOTICE")
    fetch_repository(repository, revision=revision, allow_patterns=patterns, local_dir=source)
    environment = [uv_path(), "run", "--no-project", "--python", "3.11", "--with-requirements", str(REQUIREMENTS)]
    paths = ["--engine", str(engine), "--src", str(source / FLASH_FOLDER), "--out", str(pack)]
    run_step([*environment, "python", str(CONVERTER), *paths], "convert the H3 Flash weights")
    if not weights_ready(models, FLASH_PACK):
        raise StudioError("The H3 Flash conversion ended, but its pack is not complete. Prepare the model again.")
    for terms in ("LICENSE", "NOTICE"):
        shutil.copyfile(source / terms, pack / terms)
    shutil.rmtree(source)
