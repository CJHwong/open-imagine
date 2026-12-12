"""A provider-owned download or optional runtime, independent of its filesystem driver."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelAsset:
    label: str
    location: str
    kind: str = "weights"
    source: str = "directory"
    # For a pack: the fields its `pack.json` must hold for the engine to load it. It is read
    # when asked, because one field follows the hub cache, which a prepare changes.
    expected: Callable[[], Mapping] | None = field(default=None, compare=False, hash=False)
    # For a hub repository: glob patterns its snapshot must hold, and the revision the engine
    # pins. A folder takes the same patterns. Empty patterns mean any snapshot, or any folder
    # that holds a file, is enough. An empty revision means the snapshot
    # that `refs/main` names, which a model that follows the Hub uses.
    required: tuple[str, ...] = ()
    revision: str = ""
    # For an engine environment: the Python the run asks uv for, or empty for uv's own choice.
    python: str = ""
