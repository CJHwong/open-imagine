"""PinnedSkillProfileGateway: Prompt Profiles read from pinned, digest-checked skills.

A request never fetches a guide. The guide is fetched during prepare, in a child process
a Cancel can kill, and checked against its pinned digest before it is cached. A request
reads the verified cache only, so an unprepared guide answers 503 and blocks no longer
than the disk read.
"""

import hashlib
import os
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from studio.l1_entities.errors import GuideUnavailable
from studio.l1_entities.prompt_profile import PromptGuide, PromptProfile
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l3_interface_adapters.gateways.preparation import fetch_document
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill import PinnedSkill


class PinnedSkillProfileGateway(PromptProfileGateway):
    def __init__(
        self,
        skills: Iterable[PinnedSkill],
        cache_root: Path,
        fetch: Callable[[str], bytes] = fetch_document,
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
        """The guide from the verified cache. It never fetches: a request must not wait on
        the network, and a download belongs to prepare, where a Cancel can reach it."""
        skill = self._skills[profile_id]
        documents = skill.profile.mode(mode).documents
        parts = [
            f'<document path="{name}">\n{self._cached_text(skill, name).strip()}\n</document>' for name in documents
        ]
        return PromptGuide(
            profile_id=profile_id,
            mode=mode,
            text="\n\n".join(parts),
            documents=documents,
            source=skill.profile.source,
        )

    def prepare(self) -> None:
        """Fetch and check every document of every profile, so no request downloads.

        A cached document with the matching SHA-256 is read from disk and the network is
        left alone. A missing or stale document is fetched in a child process, checked,
        then written beside its final name and moved into place.
        """
        for skill in self._skills.values():
            for name in skill.digests:
                self._prepared_text(skill, name)

    def _cached_text(self, skill: PinnedSkill, name: str) -> str:
        key = (skill.profile.id, name)
        with self._lock:
            if key in self._texts:
                return self._texts[key]
        data = self._read_cache(skill, name)
        if data is None:
            raise GuideUnavailable(
                f"The {skill.profile.name} guide is not on this machine. Prepare it with `uv run studio --prepare`."
            )
        return self._remember(key, data)

    def _prepared_text(self, skill: PinnedSkill, name: str) -> str:
        key = (skill.profile.id, name)
        with self._lock:
            if key in self._texts:
                return self._texts[key]
        data = self._read_cache(skill, name)
        if data is None:
            try:
                data = self._fetch(skill.base_url + name)
            except Exception as error:
                raise GuideUnavailable(
                    f"The {skill.profile.name} guide is not on this machine, and {name} could not be fetched: {error}"
                ) from error
            if hashlib.sha256(data).hexdigest() != skill.digests[name]:
                raise GuideUnavailable(f"The fetched {name} of {skill.profile.name} does not match its pinned digest.")
            self._store(skill, name, data)
        return self._remember(key, data)

    def _read_cache(self, skill: PinnedSkill, name: str) -> bytes | None:
        path = self._cache_root / skill.profile.id / skill.revision / name
        if not path.is_file():
            return None
        data = path.read_bytes()
        return data if hashlib.sha256(data).hexdigest() == skill.digests[name] else None

    def _remember(self, key: tuple[str, str], data: bytes) -> str:
        text = data.decode("utf-8")
        with self._lock:
            self._texts[key] = text
        return text

    def _store(self, skill: PinnedSkill, name: str, data: bytes) -> None:
        path = self._cache_root / skill.profile.id / skill.revision / name
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside its final name and moved into place, so a reader never sees half a file.
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
        with os.fdopen(handle, "wb") as written:
            written.write(data)
        os.replace(temporary, path)
