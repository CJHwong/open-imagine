"""studio.toml, read once at start, with the command-line flags on top."""

import tomllib
from pathlib import Path

import pytest

from studio.l4_frameworks_and_drivers.config import ConfigError, load_config

SETTINGS = 'default_backend = "qwen_image_2_1"\nvisible_backends = ["qwen_image_2_1"]\n[qwen_image_2_1]\nquantize = 0\n'


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "studio.toml"
    path.write_text(text)
    return path


def test_the_file_names_the_backend_the_page_opens_with(tmp_path: Path):
    config = load_config(write(tmp_path, SETTINGS))
    assert config.default_backend == "qwen_image_2_1" and config.visible_backends == ("qwen_image_2_1",)


def test_the_shipping_config_opens_on_turbo_without_a_picker():
    """Optional Image models need an explicit visible list or command-line selection."""
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    assert config.default_backend == "qwen_image_2_1_turbo"
    assert config.visible_backends == ("qwen_image_2_1_turbo",)


def test_the_shipping_config_loads_the_image_weights_at_full_precision():
    """bf16 by default, because the 2026-10-19 measurement found no level faster than another:
    a quantized level costs accuracy and buys no time. `-q 8` asks for int8 when memory is the
    constraint."""
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    for backend_id in ("qwen_image_2_1", "flux_2_klein"):
        assert config.backend(backend_id)["quantize"] is None, backend_id


def test_the_shipping_config_loads_qwen_turbo_at_8_bit():
    """A 64 GB Mac had 43 to 53 GiB free. At 8-bit a 768 generate needs 35.2 GiB plus the 8 GiB
    reserve, and at bf16 41.7, which the check refuses below about 50 free."""
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    assert config.backend("qwen_image_2_1_turbo")["quantize"] == 8


def test_the_shipping_config_sets_the_preferences_file_at_the_top_level():
    """The loader reads settings_path only at the top level, so a copy under [connect] is ignored
    without an error."""
    for name in ("studio.toml", "studio.cuda.toml"):
        raw = tomllib.loads((Path(__file__).parents[2] / name).read_text())

        assert all("settings_path" not in section for section in raw.values() if isinstance(section, dict)), name
    assert "settings_path" in tomllib.loads((Path(__file__).parents[2] / "studio.toml").read_text())


def test_a_quantize_of_zero_means_the_full_precision_weights(tmp_path: Path):
    """studio.toml says 0 for bf16, and the engines take it as a quantize of none."""
    assert load_config(write(tmp_path, SETTINGS)).backend("qwen_image_2_1")["quantize"] is None


def test_a_path_setting_resolves_against_the_settings_file(tmp_path: Path):
    """A path in studio.toml is relative to the file, not to the shell's directory,
    so the server starts the same from any working directory."""
    config = load_config(
        write(tmp_path, 'default_backend = "flux_2_klein"\n[flux_2_klein]\nmodel_dir = "weights/klein"\n')
    )
    assert config.backend("flux_2_klein")["model_dir"] == str(tmp_path / "weights/klein")


@pytest.mark.parametrize("key", ["model_dir", "lora_path", "cli_path"])
def test_a_blank_path_setting_stays_blank(tmp_path: Path, key):
    """Resolved, a blank path names the folder of the settings file, which is always there."""
    config = load_config(write(tmp_path, f'default_backend = "flux_2_klein"\n[flux_2_klein]\n{key} = " "\n'))
    assert config.backend("flux_2_klein")[key] == " "


def test_a_tilde_path_setting_expands_to_the_home_directory(tmp_path: Path):
    config = load_config(write(tmp_path, 'default_backend = "flux_2_klein"\n[flux_2_klein]\nmodel_dir = "~/models"\n'))
    assert config.backend("flux_2_klein")["model_dir"] == str(Path("~/models").expanduser())


def test_python_path_keeps_a_virtual_environment_symlink(tmp_path: Path):
    python_target = tmp_path / "python-install" / "bin" / "python3"
    python_target.parent.mkdir(parents=True)
    python_target.write_text("python executable")
    python_link = tmp_path / "venv" / "bin" / "python"
    python_link.parent.mkdir(parents=True)
    python_link.symlink_to(python_target)

    config = load_config(
        write(tmp_path, 'default_backend = "qwen_image_2_1"\n[mlx_video]\ncli_path = "venv/bin/python"\n')
    )

    assert config.backend("mlx_video")["cli_path"] == str(python_link)


def test_a_flag_opens_the_page_on_a_backend_the_file_left_out(tmp_path: Path):
    """`--backend flux_2_klein` has to add it to the offered list as well. Otherwise
    the page opens on a backend its own picker cannot name."""
    config = load_config(write(tmp_path, SETTINGS), backend="flux_2_klein", quantize=8)
    assert config.default_backend == "flux_2_klein" and config.visible_backends == ("flux_2_klein", "qwen_image_2_1")
    assert config.backend("flux_2_klein")["quantize"] == 8


def test_the_flag_quantize_lands_on_the_backend_the_page_opens_with(tmp_path: Path):
    config = load_config(write(tmp_path, SETTINGS), quantize=4)
    assert config.default_backend == "qwen_image_2_1" and config.backend("qwen_image_2_1")["quantize"] == 4


def test_a_file_with_no_visible_list_offers_its_default(tmp_path: Path):
    config = load_config(write(tmp_path, 'default_backend = "flux_2_klein"\n'))
    assert config.visible_backends == ("flux_2_klein",)


def test_a_setting_that_is_present_comes_back(tmp_path: Path):
    config = load_config(write(tmp_path, SETTINGS))
    assert config.required("qwen_image_2_1", "quantize") is None  # 0 in the file, read as no quantization


def test_a_missing_setting_is_named_with_its_section(tmp_path: Path):
    """The message has to name the section, because the same key sits under both
    backends and a reader has to know which one to edit."""
    config = load_config(write(tmp_path, SETTINGS))
    with pytest.raises(ConfigError, match=r"no model_dir under \[flux_2_klein\]"):
        config.required("flux_2_klein", "model_dir")


def test_a_backends_settings_are_a_copy(tmp_path: Path):
    """The composition root reads one section and edits it. A shared dict would
    hand that edit to every later reader of the same section."""
    config = load_config(write(tmp_path, SETTINGS))
    config.backend("qwen_image_2_1")["quantize"] = 4
    assert config.backend("qwen_image_2_1")["quantize"] is None


def test_the_shipping_config_opens_voice_on_auk_flash_with_a_picker():
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    assert config.default_voice_backend == "auk_flash"
    assert config.visible_voice_backends == ("auk_flash", "drama_3")


@pytest.mark.parametrize(
    "name, visible",
    [
        ("studio.toml", ("ltx_2_5", "minimax_h3", "minimax_h3_flash")),
        ("studio.cuda.toml", ("ltx_2_5", "minimax_h3", "minimax_h3_flash")),
    ],
)
def test_the_shipping_configs_open_video_on_h3_flash_with_a_picker(name, visible):
    config = load_config(Path(__file__).parents[2] / name)

    assert config.default_video_backend == "minimax_h3_flash"
    assert config.visible_video_backends == visible


def test_the_shipping_cuda_config_opens_voice_on_auk_flash_with_a_picker():
    config = load_config(Path(__file__).parents[2] / "studio.cuda.toml")

    assert config.default_voice_backend == "auk_flash"
    assert config.visible_voice_backends == ("auk_flash", "drama_3")


@pytest.mark.parametrize("family", ["video", "voice", "music"])
@pytest.mark.parametrize("offered", [("other",), ("other", "selected")])
def test_model_lists_accept_startup_overrides_and_include_the_default(tmp_path, family, offered):
    path = write(
        tmp_path,
        f'default_backend = "qwen_image_2_1"\ndefault_{family}_backend = "selected"\nvisible_{family}_backends = ["hidden"]\n',
    )
    config = load_config(path, **{f"visible_{family}": offered})
    expected = offered if "selected" in offered else ("selected", *offered)
    assert getattr(config, f"visible_{family}_backends") == expected


def test_memory_policy_defaults_and_app_preferences_location(tmp_path):
    config = load_config(write(tmp_path, SETTINGS))
    assert config.require_memory_estimate is False
    assert config.settings_path == (Path.home() / ".config/open-imagine/settings.json").resolve()
    config = load_config(write(tmp_path, 'require_memory_estimate = true\nsettings_path = "prefs.json"\n' + SETTINGS))
    assert config.require_memory_estimate is True
    assert config.settings_path == tmp_path / "prefs.json"


@pytest.mark.parametrize("value", ['"false"', "1", "[]"])
def test_memory_policy_requires_a_boolean(tmp_path, value):
    with pytest.raises(ConfigError, match=r"require_memory_estimate.*true or false"):
        load_config(write(tmp_path, f"require_memory_estimate = {value}\n" + SETTINGS))


def test_the_memory_release_policy_defaults_to_immediate_at_84_percent(tmp_path):
    config = load_config(write(tmp_path, SETTINGS))

    assert config.memory_policy == "immediate"
    assert config.memory_boundary_percent == 84


def test_a_boundary_policy_and_its_percent_load_from_the_file(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + '\n[memory]\npolicy = "boundary"\nboundary_percent = 70\n'))

    assert config.memory_policy == "boundary"
    assert config.memory_boundary_percent == 70


def test_an_unknown_memory_policy_is_refused(tmp_path):
    with pytest.raises(ConfigError, match=r"memory\.policy"):
        load_config(write(tmp_path, SETTINGS + '\n[memory]\npolicy = "lazy"\n'))


@pytest.mark.parametrize("value", ['"84"', "true", "0", "101", "84.5"])
def test_a_boundary_percent_outside_one_to_one_hundred_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match="boundary_percent"):
        load_config(write(tmp_path, SETTINGS + f"\n[memory]\nboundary_percent = {value}\n"))


def test_the_memory_table_must_be_a_table(tmp_path):
    with pytest.raises(ConfigError, match=r"\[memory\]"):
        load_config(write(tmp_path, 'memory = "boundary"\n' + SETTINGS))


def test_the_queue_is_off_unless_the_file_enables_it(tmp_path):
    assert load_config(write(tmp_path, SETTINGS)).queue_max_size == 0


def test_the_shipping_config_queues_requests(tmp_path):
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    assert config.queue_max_size == 8


def test_a_queue_size_loads_from_the_file(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "\n[queue]\nmax_size = 3\n"))

    assert config.queue_max_size == 3


@pytest.mark.parametrize("value", ["-1", '"8"', "true"])
def test_a_queue_size_below_zero_or_not_a_whole_number_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"queue\.max_size"):
        load_config(write(tmp_path, SETTINGS + f"\n[queue]\nmax_size = {value}\n"))


def test_the_queue_table_must_be_a_table(tmp_path):
    with pytest.raises(ConfigError, match=r"\[queue\]"):
        load_config(write(tmp_path, 'queue = "yes"\n' + SETTINGS))


def test_a_startup_flag_wins_over_the_memory_and_queue_values(tmp_path):
    path = write(
        tmp_path,
        SETTINGS + '\n[memory]\npolicy = "immediate"\nboundary_percent = 70\n\n[queue]\nmax_size = 2\n',
    )
    config = load_config(
        path,
        memory_policy="boundary",
        memory_boundary_percent=60,
        queue_max_size=9,
    )

    assert config.memory_policy == "boundary"
    assert config.memory_boundary_percent == 60
    assert config.queue_max_size == 9


def test_the_phone_connection_is_off_by_default(tmp_path):
    config = load_config(write(tmp_path, SETTINGS))

    assert config.connect_enabled is False
    assert config.connect_transport == "dumbpipe"
    assert config.connect_studio_port == 8765
    assert config.connect_identity_path == (Path.home() / ".config/open-imagine/dumbpipe-identity").expanduser()


def test_the_connect_flag_turns_the_connection_on_without_editing_the_file(tmp_path):
    config = load_config(write(tmp_path, SETTINGS), connect_enabled=True)

    assert config.connect_enabled is True
    assert config.connect_studio_port == 8765


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("override", [None, True, False])
def test_the_connect_override_wins_over_an_explicit_file_value(tmp_path, enabled, override):
    text = SETTINGS + f"\n[connect]\nenabled = {str(enabled).lower()}\n"
    config = load_config(write(tmp_path, text), connect_enabled=override)
    assert config.connect_enabled is (enabled if override is None else override)


def test_a_phone_connection_loads_its_fields_and_resolves_its_identity(tmp_path):
    text = SETTINGS + (
        '\n[connect]\nenabled = true\ntransport = "dumbpipe"\nstudio_port = 9000\n'
        'dumbpipe_path = "/opt/homebrew/bin/dumbpipe"\nidentity_path = "keys/phone"\n'
        'allow = ["' + "a" * 64 + '"]\n'
    )

    config = load_config(write(tmp_path, text))

    assert config.connect_enabled is True
    assert config.connect_studio_port == 9000
    assert config.connect_identity_path == tmp_path / "keys/phone"
    assert config.connect_allow == ("a" * 64,)


@pytest.mark.parametrize("value", ['"key"', "[1]", '["short"]'])
def test_the_phone_allowlist_requires_hexadecimal_keys(tmp_path, value):
    with pytest.raises(ConfigError, match=r"connect\.allow"):
        load_config(write(tmp_path, SETTINGS + f"\n[connect]\nallow = {value}\n"))


def test_the_tailcat_transport_is_not_built_yet(tmp_path):
    with pytest.raises(ConfigError, match="tailcat adapter is not built"):
        load_config(write(tmp_path, SETTINGS + '\n[connect]\ntransport = "tailcat"\n'))


@pytest.mark.parametrize("value", ["0", "70000", '"8765"', "true"])
def test_a_phone_port_outside_the_port_range_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"connect\.studio_port"):
        load_config(write(tmp_path, SETTINGS + f"\n[connect]\nstudio_port = {value}\n"))


def test_a_blank_dumbpipe_path_uses_the_bundled_binary(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + '\n[connect]\ndumbpipe_path = ""\n'))

    assert config.connect_dumbpipe_path == ""


def test_the_phone_connection_switch_must_be_a_boolean(tmp_path):
    with pytest.raises(ConfigError, match=r"connect\.enabled"):
        load_config(write(tmp_path, SETTINGS + '\n[connect]\nenabled = "yes"\n'))


def test_the_phone_connection_table_must_be_a_table(tmp_path):
    with pytest.raises(ConfigError, match=r"\[connect\]"):
        load_config(write(tmp_path, 'connect = "yes"\n' + SETTINGS))


def test_a_non_string_dumbpipe_path_is_refused(tmp_path):
    with pytest.raises(ConfigError, match=r"connect\.dumbpipe_path"):
        load_config(write(tmp_path, SETTINGS + "\n[connect]\ndumbpipe_path = 3\n"))


def test_an_empty_visible_list_offers_that_workspace_nothing(tmp_path):
    """A machine that cannot run Video says so in its file, instead of being refused."""
    config = load_config(
        write(
            tmp_path,
            'default_backend = "qwen_image_2_1"\nvisible_backends = ["qwen_image_2_1"]\n'
            "visible_video_backends = []\nvisible_voice_backends = []\nvisible_music_backends = []\n"
            "[qwen_image_2_1]\nquantize = 0\n",
        )
    )

    assert config.visible_video_backends == ()
    assert config.visible_voice_backends == ()
    assert config.visible_music_backends == ()


def test_the_default_backend_joins_a_list_that_does_not_name_it(tmp_path):
    config = load_config(
        write(
            tmp_path,
            'default_backend = "qwen_image_2_1"\nvisible_backends = ["qwen_image_2_1"]\nvisible_video_backends = ["minimax_h3"]\n',
        )
    )

    assert config.visible_video_backends == ("ltx_2_5", "minimax_h3")


def test_a_repeated_backend_is_named_once(tmp_path):
    config = load_config(
        write(tmp_path, 'default_backend = "qwen_image_2_1"\nvisible_backends = ["qwen_image_2_1", "qwen_image_2_1"]\n')
    )

    assert config.visible_backends == ("qwen_image_2_1",)


def test_a_flag_offers_exactly_what_it_names(tmp_path):
    path = write(tmp_path, SETTINGS)

    assert load_config(path, visible_video=()).visible_video_backends == ()
    assert load_config(path, visible=("qwen_image_2_1_turbo",)).visible_backends == (
        "qwen_image_2_1",
        "qwen_image_2_1_turbo",
    )


def test_the_queue_byte_budget_loads_from_the_file(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "\n[queue]\nmax_size = 3\nmax_megabytes = 32\n"))

    assert config.queue_max_bytes == 32 * 1024 * 1024


def test_the_shipping_config_bounds_what_the_queue_holds(tmp_path):
    config = load_config(Path(__file__).parents[2] / "studio.toml")

    assert config.queue_max_bytes >= 64 * 1024 * 1024
    assert config.upload_max_bytes == 128 * 1024 * 1024


@pytest.mark.parametrize("value", ["-1", '"8"', "true"])
def test_a_queue_byte_budget_below_zero_or_not_a_whole_number_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"queue\.max_megabytes"):
        load_config(write(tmp_path, SETTINGS + f"\n[queue]\nmax_megabytes = {value}\n"))


@pytest.mark.parametrize("value", ['"qwen_image_2_1_turbo"', '["qwen_image_2_1", ""]', '["qwen_image_2_1", 7]', "{}"])
def test_a_visible_backend_list_that_is_not_a_list_of_model_ids_is_refused(tmp_path, value):
    """A scalar used to become a tuple of letters, and the studio then failed with an
    unknown model instead of naming the line."""
    with pytest.raises(ConfigError, match="array of model ids"):
        load_config(write(tmp_path, f'default_backend = "qwen_image_2_1"\nvisible_backends = {value}\n'))


def test_the_read_budget_defaults_to_128_megabytes_and_loads_from_the_file(tmp_path):
    assert load_config(write(tmp_path, SETTINGS)).upload_max_bytes == 128 * 1024 * 1024
    config = load_config(write(tmp_path, SETTINGS + "\n[queue]\nmax_size = 3\nmax_in_flight_megabytes = 16\n"))
    assert config.upload_max_bytes == 16 * 1024 * 1024


@pytest.mark.parametrize("value", ["-1", '"8"', "true"])
def test_a_read_budget_below_zero_or_not_a_whole_number_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"queue\.max_in_flight_megabytes"):
        load_config(write(tmp_path, SETTINGS + f"\n[queue]\nmax_in_flight_megabytes = {value}\n"))


def test_the_private_disk_budget_defaults_to_512_megabytes_and_loads_from_the_file(tmp_path):
    assert load_config(write(tmp_path, SETTINGS)).private_results_max_bytes == 512 * 1024 * 1024
    config = load_config(write(tmp_path, SETTINGS + "\n[private]\nmax_megabytes = 32\n"))
    assert config.private_results_max_bytes == 32 * 1024 * 1024


@pytest.mark.parametrize("value", ["-1", '"8"', "true"])
def test_a_private_budget_below_zero_or_not_a_whole_number_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"private\.max_megabytes"):
        load_config(write(tmp_path, SETTINGS + f"\n[private]\nmax_megabytes = {value}\n"))


def test_the_private_table_must_be_a_table(tmp_path):
    with pytest.raises(ConfigError, match=r"\[private\]"):
        load_config(write(tmp_path, 'private = "512"\n' + SETTINGS))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("allow_unmeasured_setups = true\n", "allow_unmeasured_setups at the top level"),
        ("[memory]\npolicy = 'immediate'\nboundary = 80\n", r"boundary under \[memory\]"),
        ("[queue]\nmax_bytes = 1\n", r"max_bytes under \[queue\]"),
        ("[private]\nmax_mb = 1\n", r"max_mb under \[private\]"),
        ("[connect]\nport = 8765\n", r"port under \[connect\]"),
    ],
)
def test_an_unknown_host_key_is_refused_with_its_section(tmp_path, text, message):
    with pytest.raises(ConfigError, match=f"unknown key {message}"):
        load_config(write(tmp_path, SETTINGS.replace("[qwen_image_2_1]", text + "[qwen_image_2_1]", 1)))


def test_the_old_place_of_the_preferences_file_points_to_the_new_one(tmp_path):
    text = SETTINGS + "[connect]\nsettings_path = 'prefs.json'\n"

    with pytest.raises(ConfigError, match=r"settings_path under \[connect\].*top level"):
        load_config(write(tmp_path, text))


def test_every_host_key_the_reference_names_is_accepted(tmp_path):
    text = (
        'default_backend = "qwen_image_2_1"\nvisible_backends = ["qwen_image_2_1"]\n'
        'default_video_backend = "ltx_2_5"\nvisible_video_backends = ["ltx_2_5"]\n'
        'default_voice_backend = "drama_3"\nvisible_voice_backends = ["drama_3"]\n'
        'default_music_backend = "yue_2"\nvisible_music_backends = ["yue_2"]\n'
        'require_memory_estimate = false\nsettings_path = "prefs.json"\n'
        '[memory]\npolicy = "boundary"\nboundary_percent = 80\n'
        "[queue]\nmax_size = 1\nmax_megabytes = 1\nmax_in_flight_megabytes = 1\n"
        "[private]\nmax_megabytes = 1\n"
        '[connect]\nenabled = false\ntransport = "dumbpipe"\nstudio_port = 8765\n'
        'dumbpipe_path = ""\nidentity_path = "id"\n'
    )

    assert load_config(write(tmp_path, text)).memory_boundary_percent == 80


KNOWN = {"qwen_image_2_1": frozenset({"quantize", "loras"}), "mlx_video": frozenset({"cli_path"})}


def test_a_model_table_keeps_only_the_keys_its_models_read(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "[mlx_video]\ncli_path = ''\n"))

    config.refuse_unknown_keys(KNOWN, plugin_sections=())


def test_an_unknown_key_in_a_model_table_is_refused_with_its_table(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "steps = 20\n"))

    with pytest.raises(ConfigError, match=r"unknown key steps under \[qwen_image_2_1\]"):
        config.refuse_unknown_keys(KNOWN, plugin_sections=())


def test_a_table_that_no_model_reads_is_refused(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "[qwen21_turbo]\nquantize = 8\n"))

    with pytest.raises(
        ConfigError, match=r"\[qwen21_turbo\], a table that no installed model reads\. It may belong to a model plugin"
    ):
        config.refuse_unknown_keys(KNOWN, plugin_sections=())


def test_a_plugin_owns_the_keys_of_its_table(tmp_path):
    config = load_config(write(tmp_path, SETTINGS + "[example_image]\nanything = 1\n"))

    config.refuse_unknown_keys(KNOWN, plugin_sections=("example_image",))


def test_the_flag_quantize_is_a_key_the_model_reads(tmp_path):
    config = load_config(write(tmp_path, SETTINGS), quantize=8)

    config.refuse_unknown_keys(KNOWN, plugin_sections=())


def test_an_unknown_default_is_left_to_the_unknown_backend_error(tmp_path):
    """--backend with --quantize writes a table for the default. When no model has that id the
    studio names the unknown backend later, not a table the file never had."""
    config = load_config(write(tmp_path, SETTINGS), backend="mystery", quantize=8)

    config.refuse_unknown_keys(KNOWN, plugin_sections=())


def test_the_prompt_assistant_offers_both_builtin_language_models_by_default(tmp_path):
    config = load_config(write(tmp_path, SETTINGS))

    assert config.default_language_model == "qwen3_4b_instruct"
    assert config.visible_language_models == ("qwen3_4b_instruct", "gemma_3_12b")


def test_an_explicit_language_model_list_is_independent_of_other_workspaces(tmp_path):
    config = load_config(
        write(
            tmp_path, 'default_language_model = "gemma_3_12b"\nvisible_language_models = ["gemma_3_12b"]\n' + SETTINGS
        )
    )

    assert config.default_language_model == "gemma_3_12b"
    assert config.visible_language_models == ("gemma_3_12b",)
    assert config.default_backend != config.default_language_model


def test_a_startup_language_model_list_overrides_the_file(tmp_path):
    config = load_config(
        write(tmp_path, 'visible_language_models = ["qwen3_4b_instruct"]\n' + SETTINGS),
        visible_language=("gemma_3_12b", "writer"),
    )

    assert config.visible_language_models == ("qwen3_4b_instruct", "gemma_3_12b", "writer")


@pytest.mark.parametrize("value", ["123", '" "'])
def test_default_language_model_must_be_a_nonblank_id(tmp_path, value):
    path = write(tmp_path, f"default_language_model = {value}\n" + SETTINGS)

    with pytest.raises(ConfigError, match=r"default_language_model in studio\.toml must be a model id"):
        load_config(path)


def test_the_phone_listener_port_defaults_to_ten_above_the_studio_port(tmp_path):
    from studio.l4_frameworks_and_drivers.config import phone_listener_port

    config = load_config(write(tmp_path, SETTINGS))

    assert config.connect_phone_port is None
    assert phone_listener_port(config, 8765) == 8775
    assert phone_listener_port(config, 8766) == 8776


def test_a_configured_phone_listener_port_is_used(tmp_path):
    from studio.l4_frameworks_and_drivers.config import phone_listener_port

    config = load_config(write(tmp_path, SETTINGS + "\n[connect]\nphone_port = 9100\n"))

    assert config.connect_phone_port == 9100
    assert phone_listener_port(config, 8765) == 9100


@pytest.mark.parametrize("value", ["0", "70000", '"8775"', "true"])
def test_a_phone_listener_port_outside_the_port_range_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"connect\.phone_port"):
        load_config(write(tmp_path, SETTINGS + f"\n[connect]\nphone_port = {value}\n"))


def test_the_phone_listener_cannot_share_the_studio_port(tmp_path):
    from studio.l4_frameworks_and_drivers.config import phone_listener_port

    config = load_config(write(tmp_path, SETTINGS + "\n[connect]\nphone_port = 8765\n"))

    with pytest.raises(ConfigError, match=r"connect\.phone_port"):
        phone_listener_port(config, 8765)
    assert phone_listener_port(config, 9000) == 8765


def test_a_studio_port_near_the_top_wraps_its_phone_listener_below_it(tmp_path):
    from studio.l4_frameworks_and_drivers.config import phone_listener_port

    config = load_config(write(tmp_path, SETTINGS))

    assert phone_listener_port(config, 65530) == 65520


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ("[viggle_turbo]\nquantize = 0\n", r"\[viggle_turbo\]; Open Imagine no longer includes Viggle Turbo"),
        (
            '[mlx_video]\nmodel_ltx23 = "a/b"\n',
            r"model_ltx23 under \[mlx_video\]; Open Imagine no longer includes LTX-2.3",
        ),
    ],
)
def test_a_setting_of_a_removed_model_says_what_to_do(tmp_path, section, message):
    from studio.l3_interface_adapters.gateways.model_catalog.registry import builtin_section_keys

    config = load_config(write(tmp_path, 'default_backend = "qwen_image_2_1"\n' + section))
    with pytest.raises(ConfigError, match=message):
        config.refuse_unknown_keys(builtin_section_keys(), plugin_sections=())
