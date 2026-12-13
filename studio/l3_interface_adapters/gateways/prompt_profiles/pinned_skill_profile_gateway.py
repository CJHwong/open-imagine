"""PinnedSkillProfileGateway: Prompt Profiles read from pinned, digest-checked skills."""

import hashlib
import os
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from studio.l1_entities.errors import GuideUnavailable
from studio.l1_entities.prompt_profile import PromptGuide, PromptProfile
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill import PinnedSkill


def fetch_url(url: str) -> bytes:
    """One document over HTTPS. Used once per document and revision."""
    from urllib.request import urlopen

    with urlopen(url, timeout=30) as response:  # only the declared https URLs reach here
        return response.read()


class PinnedSkillProfileGateway(PromptProfileGateway):
    def __init__(
        self,
        skills: Iterable[PinnedSkill],
        cache_root: Path,
        fetch: Callable[[str], bytes] = fetch_url,
    ):
        self._skills = {skill.profile.id: skill for skill in skills}
        self._cache_root = cache_root
        self._fetch = fetch
        # A document is checked once per process; the text then serves every request.
        self._texts: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()

    def profiles(self) -> tuple[PromptProfile, ...]:
        return tuple(skill.profile for skill in self._skills.values())

    def profile_for(self, target_model: str) -> PromptProfile | None:
        return next(
            (skill.profile for skill in self._skills.values() if target_model in skill.profile.target_models), None
        )

    def guide(self, profile_id: str, mode: str) -> PromptGuide:
        skill = self._skills[profile_id]
        documents = skill.profile.mode(mode).documents
        parts = [f'<document path="{name}">\n{self._text(skill, name).strip()}\n</document>' for name in documents]
        return PromptGuide(
            profile_id=profile_id,
            mode=mode,
            text="\n\n".join(parts),
            documents=documents,
            source=skill.profile.source,
        )

    def prepare(self) -> None:
        """Fetch and check every document of every profile, so no request downloads."""
        for skill in self._skills.values():
            for name in skill.digests:
                self._text(skill, name)

    def _text(self, skill: PinnedSkill, name: str) -> str:
        key = (skill.profile.id, name)
        with self._lock:
            if key not in self._texts:
                self._texts[key] = self._read(skill, name).decode("utf-8")
            return self._texts[key]

    def _read(self, skill: PinnedSkill, name: str) -> bytes:
        path = self._cache_root / skill.profile.id / skill.revision / name
        digest = skill.digests[name]
        if path.is_file():
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == digest:
                return data
        try:
            data = self._fetch(skill.base_url + name)
        except Exception as error:
            raise GuideUnavailable(
                f"The {skill.profile.name} guide is not on this machine, and {name} could not be fetched: {error}"
            ) from error
        if hashlib.sha256(data).hexdigest() != digest:
            raise GuideUnavailable(f"The fetched {name} of {skill.profile.name} does not match its pinned digest.")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside its final name and moved into place, so a reader never sees half a file.
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
        with os.fdopen(handle, "wb") as written:
            written.write(data)
        os.replace(temporary, path)
        return data
