"""PyAV lives only in the script children's environments, never in the studio's own.

A module that is not a script child may import `av` lazily, inside a function, when a script child
loads it as a sibling, as the H3 Mac worker loads media.py. The studio process must never call such
a function: the import fails there, and only at run time, after every unit test with a fake `av`
passed. This test finds each such function, with the functions that reach it, and fails when a
studio-process module imports one of them.
"""

import ast
from pathlib import Path

import studio

ROOT = Path(studio.__file__).parent


def is_script_child(source):
    return "# /// script" in source


def modules():
    for path in sorted(ROOT.rglob("*.py")):
        source = path.read_text()
        yield path, source, ast.parse(source)


def imports_av(node):
    return any(
        (isinstance(item, ast.Import) and any(alias.name.split(".")[0] == "av" for alias in item.names))
        or (isinstance(item, ast.ImportFrom) and (item.module or "").split(".")[0] == "av")
        for item in ast.walk(node)
    )


def reaching_av(tree):
    """The top-level functions of a module that import `av`, or call one that does."""
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    calls = {
        name: {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and item.id in functions}
        for name, node in functions.items()
    }
    found = {name for name, node in functions.items() if imports_av(node)}
    while grown := {name for name, called in calls.items() if called & found} - found:
        found |= grown
    return found


def helper_name(path):
    return ".".join(path.relative_to(ROOT.parent).with_suffix("").parts)


def imported_names(tree, path, helper):
    """The names a module takes from `helper`, by an absolute or a relative import."""
    package = helper_name(path).rsplit(".", 1)[0]
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        base = package.rsplit(".", node.level - 1)[0] if node.level else ""
        module = ".".join(part for part in (base, node.module or "") if part)
        if module == helper:
            yield from (alias.name for alias in node.names)


def test_no_studio_module_calls_a_function_that_imports_av():
    parsed = list(modules())
    helpers = {
        helper_name(path): reaching_av(tree)
        for path, source, tree in parsed
        if not is_script_child(source) and imports_av(tree)
    }
    assert "studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.media" in helpers
    misuse = [
        f"{path.relative_to(ROOT.parent)} imports {name} from {helper}"
        for path, source, tree in parsed
        if not is_script_child(source)
        for helper, reaching in helpers.items()
        for name in imported_names(tree, path, helper)
        if name in reaching
    ]
    assert not misuse, misuse


def test_the_check_finds_a_studio_module_that_imports_a_pyav_function():
    helper = "studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.media"
    gateway = ROOT / "l3_interface_adapters/gateways/video/mlx/minimax_h3/minimax_h3_backend_gateway.py"
    tree = ast.parse("from .media import decode_audio, probe_media\n")
    media = ast.parse((ROOT / "l3_interface_adapters/gateways/video/mlx/minimax_h3/media.py").read_text())

    reaching = reaching_av(media)
    assert "decode_audio" in reaching and "probe_media" not in reaching
    assert [name for name in imported_names(tree, gateway, helper) if name in reaching] == ["decode_audio"]
