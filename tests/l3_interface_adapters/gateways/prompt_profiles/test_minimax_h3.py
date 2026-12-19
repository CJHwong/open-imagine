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
    assert "give it no `<Picture N>` label" in extend.brief
    # The ending frame on the last new frame is the target's last-frame anchor, and it is optional.
    assert extend.images == "the ending frame on the last new frame of the extended clip"
    assert (extend.min_images, extend.max_images, extend.picture_labels) == (0, 1, False)
    assert [label.name for label in extend.unattached_labels] == ["Audio", "Video"]
    assert all(mode.picture_labels for mode in SKILL_PROFILE.profile.modes if mode.id != "extend")


def test_ref2va_says_a_picture_is_a_reference_and_not_a_frame():
    ref2va = SKILL_PROFILE.profile.mode("ref2va")
    assert "Each picture of this mode is a reference" in ref2va.reference_brief
    assert "Do not choose `keyframe completion` for it." in ref2va.reference_brief
    # A caller can still name a picture as a frame, in the request text.
    assert "names as the first frame, the last frame or a keyframe" in ref2va.reference_brief
    # The guide's own keyframe modes need no brief, and only Ref2VA takes reference pictures.
    assert all(not mode.brief for mode in SKILL_PROFILE.profile.modes if mode.id != "extend")
    assert all(not mode.reference_brief for mode in SKILL_PROFILE.profile.modes if mode.id != "ref2va")
