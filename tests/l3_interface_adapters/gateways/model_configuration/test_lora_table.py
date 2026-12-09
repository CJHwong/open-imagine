from pathlib import Path

import pytest

from studio.l3_interface_adapters.gateways.model_configuration.lora_table import parse_lora_tables, reject_lora_tables
from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import LoraTablePolicy
from studio.l3_interface_adapters.gateways.video.ltx_runtime.construction import validate_lora_section
from studio.l4_frameworks_and_drivers.config import ConfigError, load_config


def settings(tmp_path: Path, text: str):
    path = tmp_path / "studio.toml"
    path.write_text('default_backend = "qwen_image_2_1"\n' + text)
    return load_config(path)


def test_a_section_s_lora_tables_become_its_offer(tmp_path):
    config = settings(
        tmp_path,
        "[qwen_image_2_1]\nmax_loras = 2\n"
        '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "Warm"\npath = "loras/warm.safetensors"\n'
        "strength = 0.8\nmin_strength = -0.5\nmax_strength = 1.5\nstrength_step = 0.1\nrecommended = [0.6, 1]\n"
        'trigger = "warm light"\nhint = "Warmer light."\nmodes = ["generate"]\n',
    )

    files = lora_files(config, "qwen_image_2_1")

    entry = files.files[0]
    assert files.max_loras == 2
    assert entry.path == str((tmp_path / "loras/warm.safetensors").resolve())
    assert entry.modes == ("generate",)
    assert (entry.lora.id, entry.lora.label, entry.lora.strength) == ("example_warm", "Warm", 0.8)
    assert (entry.lora.min_strength, entry.lora.max_strength, entry.lora.strength_step) == (-0.5, 1.5, 0.1)
    assert entry.lora.recommended == (0.6, 1.0)
    assert (entry.lora.trigger, entry.lora.hint) == ("warm light", "Warmer light.")


def test_a_section_without_tables_offers_none_and_one_table_takes_one_at_a_time(tmp_path):
    assert lora_files(settings(tmp_path, "[qwen_image_2_1]\n"), "qwen_image_2_1").files == ()
    config = settings(
        tmp_path, '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "Warm"\npath = "/w.safetensors"\n'
    )
    assert lora_files(config, "qwen_image_2_1").max_loras == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[qwen_image_2_1]\nloras = "warm"\n', "must be a list"),
        ("[qwen_image_2_1]\nloras = [1]\n", "must be a table"),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\ncolour = "red"\n',
            "does not know: colour",
        ),
        ('[[qwen_image_2_1.loras]]\nid = "example_warm"\npath = "/w"\n', "needs label"),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\nstrength = "high"\n',
            "must be numbers",
        ),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\nstrength = true\n',
            "must be numbers",
        ),
        ('[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\nrecommended = [1]\n', "two numbers"),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\nmin_strength = 0.1\n',
            "from 0 or below",
        ),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\nmodes = "edit"\n',
            "list of mode ids",
        ),
        (
            '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\ntrigger = 1\n',
            "trigger must be text",
        ),
        ('[[qwen_image_2_1.loras]]\nid = "Warm"\nlabel = "W"\npath = "/w"\n', "lowercase"),
        ('[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = ""\n', "needs path"),
        ('[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "  "\n', "needs path"),
        ('[qwen_image_2_1]\nmax_loras = "2"\n', "whole number"),
        ("[qwen_image_2_1]\nmax_loras = true\n", "whole number"),
        (
            '[qwen_image_2_1]\nmax_loras = 0\n[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\n',
            "at least 1",
        ),
    ],
)
def test_a_bad_table_stops_the_start_and_names_the_section(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        lora_files(settings(tmp_path, text), "qwen_image_2_1")


def test_a_backend_that_takes_no_loras_refuses_a_table(tmp_path):
    no_loras(settings(tmp_path, "[flux_2_klein]\n"), "flux_2_klein")
    config = settings(tmp_path, '[[flux_2_klein.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\n')
    with pytest.raises(ConfigError, match=r"\[flux_2_klein\] takes no LoRAs"):
        no_loras(config, "flux_2_klein")


def test_an_entry_that_is_not_a_table_keeps_its_shape_for_the_reader_to_refuse(tmp_path):
    config = settings(tmp_path, '[qwen_image_2_1]\nloras = ["warm"]\n')
    assert config.backend("qwen_image_2_1")["loras"] == ["warm"]


def test_a_video_table_refuses_modes_because_one_set_serves_every_mode(tmp_path):
    table = '[[ltx_2_5.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\n'
    assert lora_files(settings(tmp_path, table), "ltx_2_5", video=True).files[0].modes == ()
    with pytest.raises(ConfigError, match="applies to every mode, so remove modes"):
        lora_files(settings(tmp_path, table + 'modes = ["generate"]\n'), "ltx_2_5", video=True)


def test_a_video_table_under_the_engine_section_points_to_the_model_s_own(tmp_path):
    config = settings(tmp_path, '[[mlx_video.loras]]\nid = "example_warm"\nlabel = "W"\npath = "/w"\n')
    with pytest.raises(ConfigError, match=r"Put LoRA tables under \[ltx_2_3\], not \[mlx_video\]"):
        validate_lora_section(config, "ltx_2_3")


def test_a_path_that_links_to_a_cache_blob_keeps_its_own_name(tmp_path):
    blob = tmp_path / "blobs" / "41215670f21f"
    blob.parent.mkdir()
    blob.write_bytes(b"weights")
    link = tmp_path / "snapshots" / "pytorch_lora_weights.safetensors"
    link.parent.mkdir()
    link.symlink_to(blob)
    config = settings(
        tmp_path,
        '[[qwen_image_2_1.loras]]\nid = "example_warm"\nlabel = "W"\npath = "snapshots/x/../pytorch_lora_weights.safetensors"\n',
    )

    # MLX reads the format from the extension, and the blob has none.
    assert lora_files(config, "qwen_image_2_1").files[0].path == str(link)


def lora_files(config, backend_id, video=False):
    return parse_lora_tables(config.backend(backend_id), backend_id, policy=LoraTablePolicy(mode_scoped=not video))


def no_loras(config, backend_id):
    return reject_lora_tables(config.backend(backend_id), backend_id)


def test_a_provider_can_narrow_common_options_without_affecting_other_models():
    entry = {"id": "sample", "label": "Sample", "path": "/synthetic.safetensors", "trigger": "a trigger"}
    supported = LoraTablePolicy(mode_scoped=True)
    unsupported = LoraTablePolicy(mode_scoped=True, supported_options=supported.supported_options - {"trigger"})
    assert (
        parse_lora_tables({"loras": [entry]}, "supports_trigger", policy=supported).files[0].lora.trigger == "a trigger"
    )
    with pytest.raises(ConfigError, match="this model does not support trigger"):
        parse_lora_tables({"loras": [entry]}, "no_trigger", policy=unsupported)


def test_a_model_can_use_mode_scoped_tables_without_the_parser_knowing_its_workspace():
    entry = {"id": "sample", "label": "Sample", "path": "/synthetic.safetensors", "modes": ["a_custom_mode"]}
    files = parse_lora_tables({"loras": [entry]}, "custom_model", policy=LoraTablePolicy(mode_scoped=True))
    assert files.files[0].modes == ("a_custom_mode",)
    with pytest.raises(ConfigError, match="this model applies to every mode"):
        parse_lora_tables({"loras": [entry]}, "another_model", policy=LoraTablePolicy(mode_scoped=False))


def test_only_a_video_policy_takes_a_credit_line():
    from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import VIDEO_OPTION_FIELDS

    entry = {"id": "sample", "label": "Sample", "path": "/synthetic.safetensors", "credit": "Powered by Sample"}
    video = LoraTablePolicy(mode_scoped=True, supported_options=VIDEO_OPTION_FIELDS)
    assert parse_lora_tables({"loras": [entry]}, "a_video", policy=video).files[0].lora.credit == "Powered by Sample"
    with pytest.raises(ConfigError, match="this model does not support credit"):
        parse_lora_tables({"loras": [entry]}, "an_image", policy=LoraTablePolicy(mode_scoped=True))
    with pytest.raises(ConfigError, match="credit must be text"):
        parse_lora_tables({"loras": [{**entry, "credit": 3}]}, "a_video", policy=video)


def test_a_video_table_declares_the_keyframes_pictures_and_transformer_of_a_lora():
    from studio.l3_interface_adapters.gateways.model_configuration.lora_table_policy import VIDEO_OPTION_FIELDS

    entry = {
        "id": "remake",
        "label": "Remake",
        "path": "/synthetic.safetensors",
        "keyframes": [1, 4],
        "pictures": False,
        "transformer": "fl2va",
    }
    video = LoraTablePolicy(mode_scoped=True, supported_options=VIDEO_OPTION_FIELDS)
    files = parse_lora_tables({"loras": [entry, {**entry, "id": "plain", "transformer": ""}]}, "a_video", policy=video)
    remake = files.files[0]
    assert (remake.lora.keyframes, remake.lora.pictures, remake.transformer) == ((1, 4), False, "fl2va")
    assert files.transformers() == {"remake": "fl2va"}
    for wrong, message in (
        ({"keyframes": [1]}, "keyframes must be two whole numbers"),
        ({"keyframes": [4, 1]}, "fewest, most"),
        ({"pictures": "no"}, "pictures must be true or false"),
        ({"transformer": 3}, "transformer must be text"),
    ):
        with pytest.raises(ConfigError, match=message):
            parse_lora_tables({"loras": [{**entry, **wrong}]}, "a_video", policy=video)
