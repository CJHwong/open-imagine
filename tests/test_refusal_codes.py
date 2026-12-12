"""A refusal in a translated module carries a code, and each code has a sentence in every
locale. The English message stays for API clients; the page writes the code's sentence."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
I18N = ROOT / "studio" / "l4_frameworks_and_drivers" / "web" / "i18n"
REFUSALS = {"StudioError", "InvalidJob", "InvalidSetting", "RejectedInput", "UnsupportedMode"}

# The modules whose every refusal reads in the page's language.
TRANSLATED = [
    "studio/l1_entities/voice_capabilities.py",
    "studio/l3_interface_adapters/controllers/music_controller.py",
    "studio/l3_interface_adapters/controllers/voice_controller.py",
    "studio/l3_interface_adapters/gateways/music/cuda/yue_2/yue2_cuda_backend_gateway.py",
    "studio/l3_interface_adapters/gateways/music/mlx/yue_2/yue2_backend_gateway.py",
    "studio/l3_interface_adapters/gateways/voice/auk_runtime/auk_engine.py",
]


def _refusals(path):
    """Each refusal constructed in the module: its line and the code it passes, if any."""
    for node in ast.walk(ast.parse((ROOT / path).read_text())):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") in REFUSALS):
            continue
        keyword = next((item.value for item in node.keywords if item.arg == "code"), None)
        code = node.args[1] if len(node.args) > 1 else keyword
        yield node.lineno, code.value if isinstance(code, ast.Constant) else None


def _tables():
    return {path.stem: json.loads(path.read_text()) for path in I18N.glob("*.json")}


@pytest.mark.parametrize("path", TRANSLATED)
def test_every_refusal_in_a_translated_module_carries_a_code(path):
    uncoded = [line for line, code in _refusals(path) if not code]

    assert uncoded == [], f"{path} refuses without a code at lines {uncoded}"


@pytest.mark.parametrize("path", TRANSLATED)
def test_every_code_has_a_sentence_in_every_locale(path):
    codes = {code for _, code in _refusals(path) if code}
    missing = sorted(
        f"{locale}: error.{code}"
        for locale, table in _tables().items()
        for code in codes
        if f"error.{code}" not in table
    )

    assert codes and missing == []


def test_a_refusal_keeps_its_byte_unit_in_every_locale():
    """32 MiB is not 32 MB: a sentence that names a size names it in the server's unit."""
    tables = _tables()
    unit = re.compile(r"\b(?:[KMGT]i?B)\b")
    wrong = {
        (locale, key): (unit.findall(tables["en"][key]), unit.findall(text))
        for locale, table in tables.items()
        for key, text in table.items()
        if key.startswith("error.")
        and key in tables["en"]
        and sorted(unit.findall(text)) != sorted(unit.findall(tables["en"][key]))
    }
    assert wrong == {}
