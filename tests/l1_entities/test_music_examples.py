"""Pinned ACE Music example prompt library tests."""

import hashlib
from pathlib import Path

from studio.l1_entities.music_examples import EXAMPLES_PATH, examples


def test_the_pinned_library_has_two_hundred_prompts_in_thirty_languages():
    assert hashlib.sha256(Path(EXAMPLES_PATH).read_bytes()).hexdigest() == (
        "43b3cdd2fd8517286669094d30ecdc56c2193462525158a776a7c693de382080"
    )
    data = examples()
    assert data["total"] == data["count"] == 200
    assert len(data["languages"]) == 31
    assert {"en", "zh", "ja", "instrumental"} <= set(data["languages"])
    assert len(data["families"]) == 28
    first = data["examples"][0]
    assert first["id"] == "001" and first["caption"] and first["lyrics"]


def test_filters_by_language_family_style_text_and_source():
    english = examples(language="EN")
    assert english["count"] and all(row["language"] == "en" for row in english["examples"])
    family = examples(family=english["examples"][0]["family"].upper())
    assert family["count"] and all(
        row["family"].lower() == english["examples"][0]["family"].lower() for row in family["examples"]
    )
    style = examples(style=english["examples"][0]["style"])
    assert style["count"] and all(row["style"] == english["examples"][0]["style"] for row in style["examples"])
    found = examples(query="boot-scootin")
    assert found["count"] >= 1
    assert any("boot-scootin" in row["caption"].lower() for row in found["examples"])
    assert examples(source="builtin")["count"] == 200
    assert examples(source="local")["count"] == 0
    assert examples(language="xx")["count"] == 0
    copied = examples(language="en")["examples"][0]
    copied["caption"] = "changed"
    assert examples()["examples"][0]["caption"] != "changed"
