"""studio.toml, read once at start, with the command-line flags on top."""

import os
import re
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from studio.l1_entities.model_configuration_error import ModelConfigurationError as ConfigError

HOST_KEYS = frozenset(
    {
        "default_backend",
        "visible_backends",
        "default_video_backend",
        "visible_video_backends",
        "default_voice_backend",
        "visible_voice_backends",
        "default_music_backend",
        "visible_music_backends",
        "default_language_model",
        "visible_language_models",
        "require_memory_estimate",
        "settings_path",
    }
)
"""The top-level keys this module reads. Every other top-level key is a model's table."""

HOST_TABLES = {
    "memory": frozenset({"policy", "boundary_percent"}),
    "queue": frozenset({"max_size", "max_megabytes", "max_in_flight_megabytes"}),
    "private": frozenset({"max_megabytes"}),
    "connect": frozenset(
        {"enabled", "transport", "studio_port", "phone_port", "dumbpipe_path", "identity_path", "allow"}
    ),
}
"""The tables this module owns, and the keys it reads from each."""

MOVED_KEYS = {("connect", "settings_path"): "it moved to the top level: put it above the first table"}
"""Keys an older release read in another place. An upgraded file that still carries one
gets the new place in its error, not only the refusal."""

REMOVED_MODELS = {
    "viggle_turbo": "Open Imagine no longer includes Viggle Turbo, so remove this table",
    "ltx_2_3": "Open Imagine no longer includes LTX-2.3, so remove this table",
    "model_ltx23": "Open Imagine no longer includes LTX-2.3, so remove this line",
}
"""Tables and keys of models an older release had. An upgraded file that still names one says what to do."""


@dataclass(frozen=True)
class Config:
    default_backend: str
    visible_backends: tuple[str, ...]
    default_video_backend: str
    visible_video_backends: tuple[str, ...]
    sections: dict
    default_voice_backend: str = "drama_3"
    visible_voice_backends: tuple[str, ...] = ("drama_3", "auk_base", "auk_flash")

    default_music_backend: str = "yue_2"
    visible_music_backends: tuple[str, ...] = ("yue_2",)

    default_language_model: str = "qwen3_4b_instruct"
    visible_language_models: tuple[str, ...] = ("qwen3_4b_instruct", "gemma_3_12b")
    """The Prompt Assistant's language models. A file without the key offers both built-ins."""

    require_memory_estimate: bool = False
    memory_policy: str = "immediate"
    memory_boundary_percent: int = 84
    queue_max_size: int = 0
    # How much media waiting requests may hold together. The GPU runs one at a time, so
    # the queue is where a series of pushed clips would otherwise fill memory.
    queue_max_bytes: int = 256 * 1024 * 1024
    # How many request bodies may be read at one time, in bytes. A near-limit clip is
    # about 93 MB while it arrives, before the queue counts anything.
    upload_max_bytes: int = 128 * 1024 * 1024
    # The encrypted bytes private results may hold on disk. They are age-pruned, and a
    # caller that keeps writing large ones would otherwise fill the disk first.
    private_results_max_bytes: int = 512 * 1024 * 1024
    # Enabled controls startup. An absent identity path disables access for the entire run.
    connect_enabled: bool = False
    connect_transport: str = "dumbpipe"
    connect_studio_port: int = 8765
    # The loopback port the phone listener forwards to. None means ten above the studio port.
    connect_phone_port: int | None = None
    connect_dumbpipe_path: str = ""
    connect_identity_path: Path | None = None
    connect_allow: tuple[str, ...] = ()
    settings_path: Path | None = None

    def backend(self, backend_id: str) -> dict:
        """One backend's settings. Paths are absolute, and a quantize of 0 means none."""
        return dict(self.sections.get(backend_id, {}))

    def refuse_unknown_keys(self, known: Mapping[str, frozenset[str]], plugin_sections: Collection[str]) -> None:
        """Refuse a key that no model reads, which would otherwise do nothing in silence.

        `known` maps each table a built-in model reads to the keys its code reads there. A
        model plugin owns the keys of its own table, so its table is not checked here."""
        for table, settings in self.sections.items():
            # An image default that no model has is named later as an unknown backend. The
            # --quantize flag writes its table, so naming that table here would blame the file.
            if (
                table in HOST_TABLES
                or table in plugin_sections
                or (table == self.default_backend and table not in known)
            ):
                continue
            if table in REMOVED_MODELS:
                raise ConfigError(f"studio.toml has [{table}]; {REMOVED_MODELS[table]}")
            if table not in known:
                raise ConfigError(
                    f"studio.toml has [{table}], a table that no installed model reads. "
                    "It may belong to a model plugin that is not installed here"
                )
            for key in settings:
                if key not in known[table]:
                    removed = REMOVED_MODELS.get(key)
                    suffix = f"; {removed}" if removed else ""
                    raise ConfigError(f"studio.toml has an unknown key {key} under [{table}]{suffix}")

    def required(self, backend_id: str, key: str):
        settings = self.backend(backend_id)
        if key not in settings:
            raise ConfigError(f"studio.toml has no {key} under [{backend_id}]")
        return settings[key]


def load_config(
    path: Path,
    backend: str | None = None,
    quantize: int | None = None,
    visible: tuple[str, ...] | None = None,
    visible_video: tuple[str, ...] | None = None,
    visible_voice: tuple[str, ...] | None = None,
    visible_music: tuple[str, ...] | None = None,
    visible_language: tuple[str, ...] | None = None,
    memory_policy: str | None = None,
    memory_boundary_percent: int | None = None,
    queue_max_size: int | None = None,
    connect_enabled: bool | None = None,
) -> Config:
    """`backend` opens the page on that backend and makes sure the page offers it.
    `quantize` applies to the backend the page opens with. `visible` offers exactly the
    backends it names. The video and voice overrides follow the same rule. The memory and
    queue overrides are the command-line flags: a flag wins over the file. `connect_enabled`
    overrides the phone connection setting for this start."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    _refuse_unknown_host_keys(raw)
    default = backend or raw["default_backend"]
    visible = _offered(visible, raw, "visible_backends", default)
    default_video = raw.get("default_video_backend", "ltx_2_5")
    visible_video = _offered(visible_video, raw, "visible_video_backends", default_video)
    default_voice = raw.get("default_voice_backend", "drama_3")
    visible_voice = _offered(visible_voice, raw, "visible_voice_backends", default_voice)
    default_music = raw.get("default_music_backend", "yue_2")
    visible_music = _offered(visible_music, raw, "visible_music_backends", default_music)
    default_language = raw.get("default_language_model", Config.default_language_model)
    if not isinstance(default_language, str) or not default_language.strip():
        raise ConfigError("default_language_model in studio.toml must be a model id")
    visible_language = (
        _offered(visible_language, raw, "visible_language_models", default_language)
        if visible_language is not None or "visible_language_models" in raw
        else tuple(dict.fromkeys((default_language, *Config.visible_language_models)))
    )
    required = raw.get("require_memory_estimate", False)
    if not isinstance(required, bool):
        raise ConfigError("require_memory_estimate in studio.toml must be true or false")
    memory = raw.get("memory", {})
    if not isinstance(memory, dict):
        raise ConfigError("[memory] in studio.toml must be a table")
    policy = memory_policy if memory_policy is not None else memory.get("policy", "immediate")
    if policy not in ("immediate", "boundary"):
        raise ConfigError('memory.policy in studio.toml must be "immediate" or "boundary"')
    percent = memory_boundary_percent if memory_boundary_percent is not None else memory.get("boundary_percent", 84)
    if type(percent) is not int or not 1 <= percent <= 100:
        raise ConfigError("memory.boundary_percent in studio.toml must be a whole number from 1 to 100")
    queue = raw.get("queue", {})
    if not isinstance(queue, dict):
        raise ConfigError("[queue] in studio.toml must be a table")
    max_queue = queue_max_size if queue_max_size is not None else queue.get("max_size", 0)
    if type(max_queue) is not int or max_queue < 0:
        raise ConfigError("queue.max_size in studio.toml must be a whole number of zero or more")
    max_queue_megabytes = queue.get("max_megabytes", 256)
    if type(max_queue_megabytes) is not int or max_queue_megabytes < 0:
        raise ConfigError("queue.max_megabytes in studio.toml must be a whole number of zero or more")
    max_read_megabytes = queue.get("max_in_flight_megabytes", 128)
    if type(max_read_megabytes) is not int or max_read_megabytes < 0:
        raise ConfigError("queue.max_in_flight_megabytes in studio.toml must be a whole number of zero or more")
    private = raw.get("private", {})
    if not isinstance(private, dict):
        raise ConfigError("[private] in studio.toml must be a table")
    private_megabytes = private.get("max_megabytes", 512)
    if type(private_megabytes) is not int or private_megabytes < 0:
        raise ConfigError("private.max_megabytes in studio.toml must be a whole number of zero or more")
    connect = raw.get("connect", {})
    if not isinstance(connect, dict):
        raise ConfigError("[connect] in studio.toml must be a table")
    enabled_in_file = connect.get("enabled", False)
    if not isinstance(enabled_in_file, bool):
        raise ConfigError("connect.enabled in studio.toml must be true or false")
    if connect_enabled is not None:
        enabled_in_file = connect_enabled
    transport = connect.get("transport", "dumbpipe")
    if transport != "dumbpipe":
        raise ConfigError('connect.transport in studio.toml must be "dumbpipe"; the tailcat adapter is not built yet')
    connect_port = connect.get("studio_port", 8765)
    if type(connect_port) is not int or not 1 <= connect_port <= 65535:
        raise ConfigError("connect.studio_port in studio.toml must be a port number")
    phone_port = connect.get("phone_port")
    if phone_port is not None and (type(phone_port) is not int or not 1 <= phone_port <= 65535):
        raise ConfigError("connect.phone_port in studio.toml must be a port number")
    dumbpipe_path = connect.get("dumbpipe_path", "")
    if not isinstance(dumbpipe_path, str):
        raise ConfigError("connect.dumbpipe_path in studio.toml must be a path or blank")
    allow = connect.get("allow", [])
    if not isinstance(allow, list) or any(
        not isinstance(key, str) or re.fullmatch(r"[0-9a-f]{64}", key) is None for key in allow
    ):
        raise ConfigError("connect.allow in studio.toml must list hexadecimal device public keys")
    identity_path = Path(connect.get("identity_path", "~/.config/open-imagine/dumbpipe-identity")).expanduser()
    if not identity_path.is_absolute():
        identity_path = (path.parent / identity_path).resolve()
    settings_path = Path(raw.get("settings_path", "~/.config/open-imagine/settings.json")).expanduser()
    settings_path = (path.parent / settings_path).resolve()
    sections = {name: _settings(value, path.parent) for name, value in raw.items() if isinstance(value, dict)}
    if quantize is not None:
        sections.setdefault(default, {})["quantize"] = quantize or None
    return Config(
        default_backend=default,
        visible_backends=visible,
        default_video_backend=default_video,
        visible_video_backends=visible_video,
        sections=sections,
        require_memory_estimate=required,
        memory_policy=policy,
        memory_boundary_percent=percent,
        queue_max_size=max_queue,
        queue_max_bytes=max_queue_megabytes * 1024 * 1024,
        upload_max_bytes=max_read_megabytes * 1024 * 1024,
        private_results_max_bytes=private_megabytes * 1024 * 1024,
        connect_enabled=enabled_in_file,
        connect_transport=transport,
        connect_studio_port=connect_port,
        connect_phone_port=phone_port,
        connect_dumbpipe_path=dumbpipe_path,
        connect_identity_path=None if connect_enabled is False else identity_path,
        connect_allow=tuple(allow),
        settings_path=settings_path,
        default_voice_backend=default_voice,
        visible_voice_backends=visible_voice,
        default_music_backend=default_music,
        visible_music_backends=visible_music,
        default_language_model=default_language,
        visible_language_models=visible_language,
    )


def _refuse_unknown_host_keys(raw: dict) -> None:
    """A key the studio does not read was a setting that silently did nothing. A model's
    table is left to the models, which own their keys."""
    for key, value in raw.items():
        if key in HOST_TABLES and isinstance(value, dict):
            _refuse_unknown_table_keys(key, value)
        elif key not in HOST_KEYS and key not in HOST_TABLES and not isinstance(value, dict):
            raise ConfigError(f"studio.toml has an unknown key {key} at the top level")


def _refuse_unknown_table_keys(table: str, values: dict) -> None:
    for key in values:
        if key in HOST_TABLES[table]:
            continue
        moved = MOVED_KEYS.get((table, key))
        suffix = f"; {moved}" if moved else ""
        raise ConfigError(f"studio.toml has an unknown key {key} under [{table}]{suffix}")


def _offered(given, raw: dict, key: str, default: str) -> tuple[str, ...]:
    """The backends one workspace offers.

    A flag wins over the file. A list the file states is offered as it stands, and an
    empty one offers nothing: that is how a machine names the workspaces it can run.
    The default joins a list that does not name it, so a studio always opens on
    something it offers.
    """
    if given is not None:
        chosen = tuple(given)
    elif key in raw:
        value = raw[key]
        # `visible_backends = "qwen_image_2_1_turbo"` used to become a tuple of letters and fail
        # later as an unknown model. A list of model ids is the only shape this takes.
        if not isinstance(value, list) or not all(isinstance(one, str) and one.strip() for one in value):
            raise ConfigError(f"{key} in studio.toml must be an array of model ids")
        chosen = tuple(dict.fromkeys(value))
    else:
        chosen = (default,)
    if chosen and default not in chosen:
        chosen = (default, *chosen)
    return tuple(dict.fromkeys(chosen))


def _settings(section: dict, base: Path) -> dict:
    settings = {}
    for key, value in section.items():
        if _blank(value):
            # A blank path is a setting left empty. Resolved, it would name this file's folder.
            pass
        elif key in ("python_path", "cli_path"):
            # A venv's executable link selects the site-packages the runtime needs.
            value = str((base / Path(value).expanduser()).absolute())
        elif key.endswith(("_script", "_dir", "_path")):
            value = str((base / Path(value).expanduser()).resolve())
        if key == "quantize":
            value = value or None
        if key == "loras" and isinstance(value, list):
            # Each LoRA's file sits in a table of its own, so its path resolves here.
            value = [_lora_entry(entry, base) for entry in value]
        settings[key] = value
    return settings


def _blank(value) -> bool:
    return isinstance(value, str) and not value.strip()


def _lora_entry(entry, base: Path):
    if isinstance(entry, dict) and isinstance(entry.get("path"), str) and not _blank(entry["path"]):
        # Absolute, but not resolved: a Hugging Face cache file is a link to a blob without an
        # extension, and MLX reads the format from the extension of the name it is given.
        return {**entry, "path": os.path.abspath(base / Path(entry["path"]).expanduser())}
    return entry


def phone_listener_port(config: Config, studio_port: int) -> int:
    """The loopback port that serves the phone: the page and the API without /connect.

    The default sits ten above the studio port, or ten below it near the top of the range.
    """
    port = config.connect_phone_port
    if port is None:
        port = studio_port + 10 if studio_port + 10 <= 65535 else studio_port - 10
    if port == studio_port:
        raise ConfigError("connect.phone_port in studio.toml must differ from the studio port")
    return port
