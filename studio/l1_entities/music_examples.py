"""The pinned ACE Music example prompt library, read without a model."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

EXAMPLES_PATH = Path(__file__).with_name("ace_examples.json")


@lru_cache(maxsize=1)
def _all_examples() -> tuple[dict[str, str], ...]:
    rows = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    return tuple(dict(row) for row in rows)


def examples(
    *, language: str = "", family: str = "", style: str = "", query: str = "", source: str = ""
) -> dict[str, Any]:
    """Filter the static library by language, family, style, source or text."""
    rows = _all_examples()
    wanted_language = language.strip().lower()
    wanted_family = family.strip().lower()
    wanted_style = style.strip().lower()
    wanted_query = query.strip().lower()
    if source.strip() and source.strip().lower() not in ("builtin", "ace", "upstream"):
        selected = []
    else:
        selected = [
            row
            for row in rows
            if (not wanted_language or row.get("language", "").lower() == wanted_language)
            and (not wanted_family or row.get("family", "").lower() == wanted_family)
            and (not wanted_style or row.get("style", "").lower() == wanted_style)
            and (
                not wanted_query
                or wanted_query in row.get("caption", "").lower()
                or wanted_query in row.get("lyrics", "").lower()
                or wanted_query in row.get("style", "").lower()
                or wanted_query in row.get("family", "").lower()
            )
        ]
    return {
        "total": len(rows),
        "count": len(selected),
        "languages": sorted({row.get("language", "") for row in rows if row.get("language")}),
        "families": sorted({row.get("family", "") for row in rows if row.get("family")}),
        "examples": [dict(row) for row in selected],
    }
