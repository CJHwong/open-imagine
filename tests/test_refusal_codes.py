"""A refusal in a translated module carries a code, and each code has a sentence in every
locale. The English message stays for API clients; the page writes the code's sentence."""

import ast
import json
import re
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).parents[1]
I18N = ROOT / "studio" / "l4_frameworks_and_drivers" / "web" / "i18n"
REFUSALS = {
    "StudioError",
    "InvalidJob",
    "InvalidSetting",
    "RejectedInput",
    "UnsupportedMode",
    "BackendBusy",
    "BackendChanged",
}

# The modules whose every refusal reads in the page's language.
TRANSLATED = [
    "studio/l1_entities/video_capabilities.py",
    "studio/l1_entities/voice_capabilities.py",
    "studio/l2_use_cases/run_music_use_case.py",
    "studio/l2_use_cases/run_voice_use_case.py",
    "studio/l3_interface_adapters/controllers/music_controller.py",
    "studio/l3_interface_adapters/controllers/video_controller.py",
    "studio/l3_interface_adapters/controllers/video_media.py",
    "studio/l3_interface_adapters/controllers/voice_controller.py",
    "studio/l3_interface_adapters/gateways/music/cuda/yue_2/yue2_cuda_backend_gateway.py",
    "studio/l3_interface_adapters/gateways/music/mlx/yue_2/yue2_backend_gateway.py",
    "studio/l3_interface_adapters/gateways/voice/auk_runtime/auk_engine.py",
]


class Refusal(NamedTuple):
    line: int
    code: str | None
    """The code, None when the refusal passes none, or "" when the code is built at run time."""
    names: frozenset[str] | None
    """The values the refusal names, None when it passes them as a mapping."""


def _refusals(path):
    """Each refusal constructed in the module, with its code and the values it names."""
    for node in ast.walk(ast.parse((ROOT / path).read_text())):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") in REFUSALS):
            continue
        keyword = next((item.value for item in node.keywords if item.arg == "code"), None)
        code = node.args[1] if len(node.args) > 1 else keyword
        spread = any(item.arg is None for item in node.keywords)
        names = None if spread else frozenset(item.arg for item in node.keywords if item.arg and item.arg != "code")
        if isinstance(code, ast.Constant):
            yield Refusal(node.lineno, str(code.value), names)
        else:
            yield Refusal(node.lineno, "" if isinstance(code, ast.JoinedStr) else None, names)


def _tables():
    return {path.stem: json.loads(path.read_text()) for path in I18N.glob("*.json")}


@pytest.mark.parametrize("path", TRANSLATED)
def test_every_refusal_in_a_translated_module_carries_a_code(path):
    uncoded = [refusal.line for refusal in _refusals(path) if refusal.code is None]

    assert uncoded == [], f"{path} refuses without a code at lines {uncoded}"


@pytest.mark.parametrize("path", TRANSLATED)
def test_every_code_has_a_sentence_in_every_locale(path):
    codes = {refusal.code for refusal in _refusals(path) if refusal.code}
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


def _voice_records():
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import (
        auk_capabilities,
        auk_cuda_capabilities,
    )
    from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.capabilities import drama_cuda_capabilities
    from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

    return [
        auk_capabilities("flash"),
        auk_capabilities("base"),
        auk_cuda_capabilities("flash"),
        auk_cuda_capabilities("base"),
        drama_capabilities(),
        drama_cuda_capabilities(),
    ]


def _setting_words():
    """The page's map from a setting id to the word or key it shows, read from page.html."""
    page = (ROOT / "studio" / "l4_frameworks_and_drivers" / "web" / "page.html").read_text()
    match = re.search(r"const SETTING_WORDS = \{(.*?)\};", page, re.S)
    assert match is not None
    body = match.group(1)
    return dict(re.findall(r"(\w+): '([\w.]+)'", body))


def test_every_voice_setting_a_refusal_names_has_a_word_in_every_locale():
    """A Voice refusal names a mode setting or a template blank by its id. The page shows the
    table's word for that id, so a missing word puts the raw id, such as speaker, in a sentence."""
    words = _setting_words()
    ids = {
        spec.id
        for record in _voice_records()
        for mode in record.modes
        for spec in (*mode.params, *(field for template in mode.templates for field in template.fields))
    }
    missing = []
    for locale, table in sorted(_tables().items()):
        for setting in sorted(ids):
            word = words.get(setting, setting)
            keys = (
                [word]
                if "." in word
                else [f"voice.{kind}.{word}" for kind in ("field",)]
                + [f"{prefix}.{word}" for prefix in ("run.field", "label.param", "label.templatefield")]
            )
            if not any(key in table for key in keys):
                missing.append(f"{locale}: {setting}")

    assert ids and missing == []


@pytest.mark.parametrize("path", TRANSLATED)
def test_every_locale_names_only_values_its_refusal_sends(path):
    """A sentence that names a value the refusal never sends would show its placeholder."""
    tables = _tables()
    unsent = [
        f"{locale}: error.{refusal.code} at line {refusal.line} names {sorted(names)}"
        for refusal in _refusals(path)
        if refusal.code and refusal.names is not None
        for locale, table in sorted(tables.items())
        if (names := set(re.findall(r"\{(\w+)\}", table.get(f"error.{refusal.code}", ""))) - refusal.names)
    ]

    assert unsent == []


def test_model_conflicts_have_translated_messages():
    tables = _tables()
    conflicts = []
    for path in (ROOT / "studio/l2_use_cases").glob("*.py"):
        for call in ast.walk(ast.parse(path.read_text())):
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") in {"BackendBusy", "BackendChanged"}:
                conflicts.append((path.name, call))
    assert conflicts
    for name, call in conflicts:
        assert len(call.args) == 2, (name, call.lineno)
        key = "error." + ast.literal_eval(call.args[1])
        assert tables["en"][key] == ast.literal_eval(call.args[0])
        assert all(table[key] for table in tables.values())
