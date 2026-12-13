import base64
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import GuideUnavailable, StudioError
from studio.l1_entities.prompt_profile import ProfileMode, PromptGuide, PromptProfile
from studio.l3_interface_adapters.gateways.preparation import FETCH_DOCUMENT_CHILD, fetch_document
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill import PinnedSkill
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill_profile_gateway import (
    PinnedSkillProfileGateway,
)

DOCUMENTS = {
    "SKILL.md": b" Writing rules\n",
    "references/base.txt": b"Text reference",
    "references/vision.txt": b"Vision reference",
}


@pytest.fixture
def skill():
    return PinnedSkill(
        PromptProfile(
            "test_profile",
            "Test Profile",
            ("first_target", "second_target"),
            (
                ProfileMode("text", "Text", ("SKILL.md", "references/base.txt")),
                ProfileMode(
                    "vision", "Vision", ("references/vision.txt", "SKILL.md"), images="a subject", max_images=1
                ),
            ),
            "text",
            "vision",
            "Pinned test guide",
        ),
        "https://example.invalid/pinned/",
        "test-revision",
        {name: hashlib.sha256(data).hexdigest() for name, data in DOCUMENTS.items()},
    )


def fixture_fetch(skill):
    def read(url):
        assert url.startswith(skill.base_url)
        return DOCUMENTS[url.removeprefix(skill.base_url)]

    return Mock(side_effect=read)


def write_documents(folder):
    for name, data in DOCUMENTS.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_valid_disk_cache_serves_all_documents_in_the_mode_order(skill, tmp_path):
    write_documents(tmp_path / skill.profile.id / skill.revision)
    fetch = Mock(side_effect=AssertionError("the verified cache should serve the guide"))
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, fetch)

    assert gateway.profiles() == (skill.profile,)
    assert gateway.profile_for("second_target") == skill.profile
    assert gateway.profile_for("missing") is None
    assert gateway.guide(skill.profile.id, "vision") == PromptGuide(
        skill.profile.id,
        "vision",
        '<document path="references/vision.txt">\nVision reference\n</document>\n\n'
        '<document path="SKILL.md">\nWriting rules\n</document>',
        ("references/vision.txt", "SKILL.md"),
        skill.profile.source,
    )
    fetch.assert_not_called()


def test_a_missing_guide_is_refused_without_a_fetch(skill, tmp_path):
    fetch = fixture_fetch(skill)
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, fetch)

    with pytest.raises(GuideUnavailable, match=r"not on this machine.*studio --prepare"):
        gateway.guide(skill.profile.id, "text")

    fetch.assert_not_called()


def test_prepare_fetches_missing_documents_to_atomic_revision_cache_then_reuses_text(skill, tmp_path, monkeypatch):
    fetch = fixture_fetch(skill)
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, fetch)
    folder = tmp_path / skill.profile.id / skill.revision
    replaced = []
    real_replace = os.replace

    def checked_replace(source, destination):
        source = Path(source)
        assert source.parent == destination.parent
        assert not destination.exists()
        assert source.read_bytes() == DOCUMENTS[destination.relative_to(folder).as_posix()]
        real_replace(source, destination)
        replaced.append(destination)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", checked_replace)
        gateway.prepare()

    assert replaced == [folder / name for name in DOCUMENTS]
    assert set(p for p in folder.rglob("*") if p.is_file()) == set(replaced)
    assert [call.args[0] for call in fetch.call_args_list] == [skill.base_url + name for name in DOCUMENTS]
    for path in replaced:
        path.unlink()
    gateway.prepare()
    assert "Text reference" in gateway.guide(skill.profile.id, "text").text
    assert "Vision reference" in gateway.guide(skill.profile.id, "vision").text
    assert fetch.call_count == len(DOCUMENTS)


def test_prepare_reads_a_matching_cache_without_the_network(skill, tmp_path):
    write_documents(tmp_path / skill.profile.id / skill.revision)
    fetch = Mock(side_effect=AssertionError("a matching cache should need no network"))
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, fetch)

    gateway.prepare()

    fetch.assert_not_called()


def test_invalid_disk_cache_is_replaced_by_the_pinned_document(skill, tmp_path):
    folder = tmp_path / skill.profile.id / skill.revision
    write_documents(folder)
    path = folder / "SKILL.md"
    path.write_bytes(b"stale rules")
    fetch = fixture_fetch(skill)
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, fetch)

    gateway.prepare()

    fetch.assert_called_once_with(skill.base_url + "SKILL.md")
    assert path.read_bytes() == DOCUMENTS["SKILL.md"]


def test_a_download_with_the_wrong_digest_is_refused_without_caching_it(skill, tmp_path):
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, Mock(return_value=b"tampered"))

    with pytest.raises(GuideUnavailable, match=r"SKILL\.md .* does not match its pinned digest"):
        gateway.prepare()

    assert not list(tmp_path.iterdir())


def test_a_fetch_error_names_the_missing_document_and_leaves_the_cache_empty(skill, tmp_path):
    gateway = PinnedSkillProfileGateway((skill,), tmp_path, Mock(side_effect=OSError("offline")))

    with pytest.raises(GuideUnavailable, match=r"SKILL\.md could not be fetched: offline"):
        gateway.prepare()

    assert not list(tmp_path.iterdir())


def test_fetch_document_reads_base64_from_a_child_process():
    url = "https://example.invalid/guide"
    run = Mock(return_value=subprocess.CompletedProcess([], 0, base64.b64encode(b"guide").decode(), ""))

    assert fetch_document(url, run=run) == b"guide"
    command = run.call_args.args[0]
    assert command[:3] == [sys.executable, "-c", FETCH_DOCUMENT_CHILD]
    assert command[3] == url


def test_fetch_document_refuses_unreadable_output():
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "not base64!!", ""))

    with pytest.raises(StudioError, match="the download was not readable"):
        fetch_document("https://example.invalid/guide", run=run)


def test_fetch_document_names_a_failed_download():
    run = Mock(return_value=subprocess.CompletedProcess([], 1, "", "offline"))

    with pytest.raises(StudioError, match=r"Could not fetch https://example\.invalid/guide: offline"):
        fetch_document("https://example.invalid/guide", run=run)
