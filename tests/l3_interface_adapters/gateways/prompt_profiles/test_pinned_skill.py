from dataclasses import replace

import pytest

from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import SKILL_PROFILE


def test_every_document_a_mode_needs_must_have_a_declared_digest():
    with pytest.raises(ValueError, match=r"mode ref2va reads undeclared references/ref-en\.txt"):
        replace(
            SKILL_PROFILE,
            digests={name: digest for name, digest in SKILL_PROFILE.digests.items() if name != "references/ref-en.txt"},
        )
