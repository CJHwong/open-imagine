"""A coded refusal every locale can write: each table holds its code, and names only values the
refusal sends."""

import json
import re
from pathlib import Path

I18N = Path(__file__).parents[2] / "studio" / "l4_frameworks_and_drivers" / "web" / "i18n"
TABLES = {path.stem: json.loads(path.read_text()) for path in I18N.glob("*.json")}


def unwritable(error) -> list[str]:
    """What keeps a locale from writing this refusal, one line per locale; empty when none."""
    key = f"error.{error.code}"
    problems = []
    for locale, table in sorted(TABLES.items()):
        if key not in table:
            problems.append(f"{locale} has no {key}")
            continue
        unsent = set(re.findall(r"\{(\w+)\}", table[key])) - set(error.values)
        if unsent:
            problems.append(f"{locale} {key} names {sorted(unsent)}, which the refusal does not send")
    return problems


def english_page_sentence(error) -> str:
    """The sentence the English page shows for this refusal, with the setting named by its id."""
    return re.sub(r"\{(\w+)\}", lambda match: str(error.values[match.group(1)]), TABLES["en"][f"error.{error.code}"])
