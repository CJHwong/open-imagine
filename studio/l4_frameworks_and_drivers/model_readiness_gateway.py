"""Read each model's declared files on disk to tell whether it can run without a download."""

import json
import os
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l4_frameworks_and_drivers.script_environment import environment_gap

REQUIRED_KINDS = ("weights", "pack")
ENVIRONMENT = "environment"
PACK_MANIFEST = "pack.json"
STALE = "Pack for this build"
"""The label a model carries while a run has found its pack out of date."""
UNFINISHED = "Download not finished"
"""The label a model carries from the start of a prepare until a prepare finishes."""


class FileModelReadinessGateway(ModelReadinessGateway):
    """Ready means every declared file of the model is on disk.

    A model that declares nothing, such as a plugin or the stub's fake engines, is ready.
    A pack is present when its directory holds a `pack.json`, and current when that file
    holds every field the engine declares it will check. A run that still finds the pack
    unusable marks the model, in memory, until a prepare succeeds.

    An engine environment is present when uv would run its script without installing a
    package. Each answer holds until the script changes or a prepare finishes, because the
    page asks for readiness on every poll and only a prepare builds an environment.
    """

    def __init__(
        self,
        bundles: Mapping[str, tuple[ModelAsset, ...]],
        hub_cache: Path,
        environment_gap: Callable[[str, str], str | None] = environment_gap,
        unfinished_dir: Path | None = None,
        setups: Mapping[str, str] | None = None,
    ):
        self._bundles = dict(bundles)
        self._setups = dict(setups or {})
        # One empty file per model whose prepare has not finished. On disk, because a stopped
        # download outlives the studio: a restart must not read its partial files as ready.
        self._unfinished_dir = unfinished_dir
        self._hub_cache = hub_cache
        self._environment_gap = environment_gap
        self._lock = threading.Lock()
        self._stale: set[str] = set()
        self._unfinished: set[str] = set()
        self._environments: dict[tuple[str, str], tuple[float, str | None]] = {}

    def readiness(self, backend_id: str) -> ModelReadiness:
        present, missing = 0, []
        for asset in self._bundles.get(backend_id, ()):
            if asset.kind == ENVIRONMENT:
                gap = self._gap(asset)
                if gap is not None:
                    missing.append(f"{asset.label} ({gap})")
                continue
            if asset.kind not in REQUIRED_KINDS:
                continue
            size = self._size(asset)
            if size is None:
                missing.append(asset.label)
                present += _unfinished_bytes(asset)
                continue
            present += size
            difference = out_of_date(asset)
            if difference:
                missing.append(f"{asset.label} out of date ({difference})")
        with self._lock:
            if backend_id in self._stale:
                missing.append(STALE)
            unfinished = backend_id in self._unfinished
        if unfinished or (self._unfinished_dir is not None and (self._unfinished_dir / backend_id).exists()):
            missing.append(UNFINISHED)
        state = MISSING if missing else READY
        return ModelReadiness(backend_id, state, present, tuple(missing), self._setups.get(backend_id, ""))

    def mark_prepared(self, backend_id: str) -> None:
        with self._lock:
            self._stale.discard(backend_id)
            self._unfinished.discard(backend_id)
            self._environments.clear()
        if self._unfinished_dir is not None:
            (self._unfinished_dir / backend_id).unlink(missing_ok=True)

    def mark_unfinished(self, backend_id: str) -> None:
        with self._lock:
            self._unfinished.add(backend_id)
        if self._unfinished_dir is not None:
            self._unfinished_dir.mkdir(parents=True, exist_ok=True)
            (self._unfinished_dir / backend_id).touch()

    def mark_unprepared(self, backend_id: str) -> None:
        with self._lock:
            self._stale.add(backend_id)
            self._environments.clear()

    def _gap(self, asset: ModelAsset) -> str | None:
        """Why the asset's environment is not built, asked of uv once per script version."""
        key = (asset.location, asset.python)
        try:
            changed = Path(asset.location).stat().st_mtime
        except OSError:
            return "its script is missing"
        with self._lock:
            known = self._environments.get(key)
        if known is not None and known[0] == changed:
            return known[1]
        gap = self._environment_gap(asset.location, asset.python)
        with self._lock:
            self._environments[key] = (changed, gap)
        return gap

    def _size(self, asset: ModelAsset) -> int | None:
        """The bytes this asset holds on disk, or None when it is not there."""
        if asset.source == "hub":
            repository = self._hub_cache / f"models--{asset.location.replace('/', '--')}"
            snapshots = repository / "snapshots"
            if not snapshots.is_dir():
                return None
            candidates = [path for path in snapshots.iterdir() if path.is_dir()]
            if asset.revision:
                candidates = [path for path in candidates if path.name == asset.revision]
            if not candidates:
                return None
            # A cached snapshot links each file into the blob store. A link that points
            # nowhere is a file a cleanup removed, and the engine cannot load the model.
            complete = [path for path in candidates if _snapshot_has(path, asset.required)]
            if not complete or not any(_snapshot_files_resolve(path) for path in complete):
                return None
            return _bytes_under(repository / "blobs")
        path = Path(asset.location).expanduser()
        if asset.kind == "pack":
            return _bytes_under(path) if (path / PACK_MANIFEST).is_file() else None
        if path.is_file():
            return path.stat().st_size
        # A folder that names its files is present only with each of them: a download cut
        # short leaves a file out, and a run would fail on it.
        if path.is_dir() and any(path.iterdir()) and _snapshot_has(path, asset.required):
            return _bytes_under(path)
        return None


def out_of_date(asset: ModelAsset) -> str | None:
    """Why a present pack is not the one its engine would load, or None when it is."""
    if asset.kind != "pack" or asset.expected is None:
        return None
    try:
        manifest = json.loads((Path(asset.location).expanduser() / PACK_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return f"its {PACK_MANIFEST} cannot be read"
    if not isinstance(manifest, dict):
        return f"its {PACK_MANIFEST} is not a manifest"
    return first_difference(manifest, asset.expected())


def first_difference(manifest: dict, expected) -> str | None:
    """The first field the engine checks that this manifest holds otherwise, named for a person.

    The engine compares each field whole, so a nested field that differs only by an extra
    entry still differs, and is named whole."""
    for key, wanted in expected.items():
        found = manifest.get(key)
        if found == wanted:
            continue
        if isinstance(wanted, dict) and isinstance(found, dict):
            part = next((name for name, value in wanted.items() if found.get(name) != value), None)
            if part is not None:
                return f"{key}.{part} is {found.get(part)}, this build needs {wanted[part]}"
        return f"{key} is {found}, this build needs {wanted}"
    return None


def model_bundles(providers, config, offered) -> dict[str, tuple[ModelAsset, ...]]:
    """The files each offered built-in model reads: its declared downloads, and the files a
    prepare builds that a run then reads, such as a pack of quantized weights."""
    bundles = {}
    for provider in providers:
        if provider.backend_id not in offered:
            continue
        declared = provider.storage_assets(config) if provider.storage_assets is not None else ()
        built = provider.ready_assets(config) if provider.ready_assets is not None else ()
        engines = provider.environments(config) if provider.environments is not None else ()
        bundles[provider.backend_id] = (*declared, *built, *engines)
    return bundles


def _unfinished_bytes(asset: ModelAsset) -> int:
    """What a download into a folder of its own has written so far, so its progress shows."""
    if asset.source != "directory" or asset.kind == "pack":
        return 0
    return _bytes_under(Path(asset.location).expanduser())


def hub_cache() -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE)


def _bytes_under(path: Path) -> int:
    """The bytes of every file under `path`, each real file once. A link counts the file it
    points to, because a deduplicating hub cache links each repo's blobs into a shared store,
    and a link that points nowhere counts nothing."""
    seen = set()
    for parent, _, files in os.walk(path):
        for name in files:
            target = (Path(parent) / name).resolve()
            if target.is_file():
                seen.add(target)
    return sum(target.stat().st_size for target in seen)


def _snapshot_has(snapshot: Path, required: tuple[str, ...]) -> bool:
    """Whether a snapshot holds every declared file pattern."""
    return all(any(snapshot.glob(pattern)) for pattern in required)


def _snapshot_files_resolve(snapshot: Path) -> bool:
    """Whether every file in a cached snapshot is there.

    A hub cache links each snapshot file to a blob. A link that points to a removed blob is
    a file the engine will fail to open, even though the snapshot directory still exists.
    """
    found = False
    for parent, _, files in os.walk(snapshot):
        for name in files:
            found = True
            path = Path(parent) / name
            if path.is_symlink() and not path.resolve().is_file():
                return False
    return found
