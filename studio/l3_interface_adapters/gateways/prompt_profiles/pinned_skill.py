"""A Prompt Profile whose documents are an agent skill pinned to one upstream revision."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from studio.l1_entities.prompt_profile import PromptProfile


@dataclass(frozen=True)
class PinnedSkill:
    profile: PromptProfile
    base_url: str
    """The URL of the skill's folder at the pinned revision. Each document is fetched from
    `base_url + name` and checked against its digest before the studio reads it."""
    revision: str
    digests: Mapping[str, str] = field(default_factory=dict)
    """The SHA-256 of every document the skill holds, by its path inside the skill."""

    def __post_init__(self) -> None:
        for mode in self.profile.modes:
            missing = [name for name in mode.documents if name not in self.digests]
            if missing:
                raise ValueError(f"profile {self.profile.id} mode {mode.id} reads undeclared {', '.join(missing)}")
