import re
import tomllib
from pathlib import Path

import pytest

from studio.l3_interface_adapters.gateways.model_catalog.registry import BUILTIN_PROVIDERS, builtin_section_keys
from studio.l4_frameworks_and_drivers.config import ConfigError, load_config

ROOT = Path(__file__).parents[4]


def commented_keys(text: str) -> set[tuple[str, str]]:
    """The keys the shipped files show as a commented example, with their table."""
    found, table = set(), ""
    for line in text.splitlines():
        heading = re.match(r"\s*#?\s*\[+([a-z0-9_]+)(?:\.loras)?\]+\s*$", line)
        if heading:
            table = heading.group(1)
            continue
        key = re.match(r"\s*#\s*([a-z_0-9]+)\s*=", line)
        if key and table:
            found.add((table, key.group(1)))
    return found


@pytest.mark.parametrize("name", ["studio.toml", "studio.cuda.toml"])
def test_every_key_a_shipped_file_sets_is_one_a_model_reads(name):
    config = load_config(ROOT / name)

    config.refuse_unknown_keys(builtin_section_keys(), plugin_sections=())


@pytest.mark.parametrize("name", ["studio.toml", "studio.cuda.toml"])
def test_every_key_a_shipped_file_shows_in_a_comment_is_one_a_model_reads(name):
    known = builtin_section_keys()
    host = {"memory", "queue", "private", "connect"}
    shown = {(table, key) for table, key in commented_keys((ROOT / name).read_text()) if table not in host}
    loras = {"id", "label", "path", "modes", "trigger", "hint", "recommended", "strength"}

    assert {(table, key) for table, key in shown if key not in known.get(table, ()) and key not in loras} == set()


def test_the_example_plugin_settings_load_with_its_plugins_owning_their_tables():
    config = load_config(ROOT / "examples" / "sample_models" / "studio.toml")
    owned = tuple(name for name, value in tomllib.loads(config_text()).items() if isinstance(value, dict))

    config.refuse_unknown_keys(builtin_section_keys(), plugin_sections=owned)


def config_text() -> str:
    return (ROOT / "examples" / "sample_models" / "studio.toml").read_text()


def test_every_built_in_model_s_own_table_is_known_even_when_it_reads_no_key():
    known = builtin_section_keys()

    assert {provider.backend_id for provider in BUILTIN_PROVIDERS} <= set(known)
    assert known["auk_base"] >= {"child_script"} and "minimax_h3_flash" in known


def test_one_table_takes_the_keys_of_every_engine_that_reads_it():
    """One file is copied between the Mac and the NVIDIA machine, so a table holds the keys of
    the MLX and the CUDA build of a model at once."""
    known = builtin_section_keys()

    assert {"model_dir", "model", "revision", "rewrite_generate_local"} <= known["qwen_image_2_1_turbo"]
    assert {"child_script", "python_path", "checkpoint", "revision"} <= known["drama_3"]


@pytest.mark.parametrize(
    "table",
    ["qwen21", "qwen21_turbo", "flux2", "ltx25", "yue2_cuda", "minimax_h3_image_cuda", "drama3"],
)
def test_a_table_from_before_the_model_ids_changed_is_refused(tmp_path, table):
    path = tmp_path / "studio.toml"
    path.write_text(f'default_backend = "qwen_image_2_1"\n[{table}]\nquantize = 8\n')

    with pytest.raises(ConfigError, match=rf"\[{table}\]"):
        load_config(path).refuse_unknown_keys(builtin_section_keys(), plugin_sections=())


# The model menus list each family together, its full model first. The image workspace keeps
# the Qwen models side by side, viggle included, because viggle is a Qwen distill.
MENU_ORDER = {
    "image": (
        "qwen_image_2_1",
        "qwen_image_2_1_turbo",
        "viggle_turbo",
        "flux_2_klein",
        "flux_3_klein",
        "krea_2",
        "minimax_h3_image",
    ),
    "video": ("ltx_2_5", "ltx_2_3", "minimax_h3", "minimax_h3_flash"),
    "voice": ("auk_base", "auk_flash", "drama_3"),
    "music": ("yue_2", "ace_music_v1_flash"),
}


@pytest.mark.parametrize("engine", ["mlx", "cuda"])
@pytest.mark.parametrize("kind", sorted(MENU_ORDER))
def test_each_model_menu_groups_a_family_with_its_full_model_first(kind, engine):
    listed = [p.backend_id for p in BUILTIN_PROVIDERS if p.kind == kind and p.engine == engine]

    assert listed == [backend_id for backend_id in MENU_ORDER[kind] if backend_id in listed]


@pytest.mark.parametrize("name", ["studio.toml", "studio.cuda.toml"])
def test_both_shipped_files_enable_yue2_and_ace_as_the_two_music_models(name):
    config = load_config(ROOT / name)

    assert config.default_music_backend == "yue_2"
    assert config.visible_music_backends == ("yue_2", "ace_music_v1_flash")


@pytest.mark.parametrize("name", ["studio.toml", "studio.cuda.toml"])
def test_a_shipped_file_offers_each_workspace_s_models_in_the_menu_order(name):
    """The page lists a file's models in the file's order, so the file keeps the menu order."""
    config = load_config(ROOT / name)
    offered = {
        "image": config.visible_backends,
        "video": config.visible_video_backends,
        "voice": config.visible_voice_backends,
        "music": config.visible_music_backends,
    }

    for kind, listed in offered.items():
        assert list(listed) == sorted(listed, key=MENU_ORDER[kind].index), kind
