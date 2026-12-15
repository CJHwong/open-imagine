import re

from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import SKILL_PROFILE
from studio.l3_interface_adapters.gateways.prompt_profiles.registry import BUILTIN_PROFILES


def test_the_builtin_minimax_profile_pins_each_modes_official_documents():
    assert SKILL_PROFILE in BUILTIN_PROFILES
    assert SKILL_PROFILE.profile.target_models == ("minimax_h3", "minimax_h3_flash")
    assert {mode.id: mode.documents for mode in SKILL_PROFILE.profile.modes} == {
        "t2va": ("SKILL.md", "references/base-en.txt"),
        "i2va": ("SKILL.md", "references/base-en.txt"),
        "fl2va": ("SKILL.md", "references/base-en.txt"),
        "l2va": ("SKILL.md", "references/base-en.txt"),
        "ref2va": ("SKILL.md", "references/ref-en.txt"),
        "extend": ("SKILL.md", "references/base-en.txt"),
    }
    assert {document for mode in SKILL_PROFILE.profile.modes for document in mode.documents} == set(
        SKILL_PROFILE.digests
    )
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in SKILL_PROFILE.digests.values())
    assert re.fullmatch(r"[0-9a-f]{40}", SKILL_PROFILE.revision)
    assert f"/{SKILL_PROFILE.revision}/skills/h3-prompt-writing/" in SKILL_PROFILE.base_url


def test_extend_writes_the_new_part_and_gives_the_source_no_label():
    extend = SKILL_PROFILE.profile.mode("extend")
    assert "generates only the part after them" in extend.brief
    assert "The source has no label." in extend.brief
    # The source's last frame is for the writer only, and it is optional.
    assert (extend.min_images, extend.max_images, extend.picture_labels) == (0, 1, False)
    assert [label.name for label in extend.unattached_labels] == ["Audio", "Video"]
    assert all(mode.picture_labels and not mode.brief for mode in SKILL_PROFILE.profile.modes if mode.id != "extend")
