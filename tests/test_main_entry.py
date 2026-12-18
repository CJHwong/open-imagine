"""The command line entry, `studio/__main__.py`.

Its mirrored path would be `tests/__main__.py`, and pytest never collects that
name: `__main__.py` is the file pytest runs to start a session, so a test
written in it would not run. The test lives here instead.
"""

import os
import runpy
import signal
import sys
import warnings
from http.client import HTTPMessage
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import studio.__main__ as entry
from studio.l4_frameworks_and_drivers import engines
from studio.l4_frameworks_and_drivers.config import load_config

# One model that both engines offer, so the entry tests say the same thing on the Mac and
# the CUDA host. The MLX build reads model_dir; the CUDA build ignores it.
SETTINGS = (
    'default_backend = "qwen_image_2_1_turbo"\nvisible_backends = ["qwen_image_2_1_turbo"]\n'
    '[qwen_image_2_1_turbo]\nmodel_dir = "/weights"\n'
)

# The same, with the two rewriters named. A settings file written before they
# existed has no such keys and must still boot.
SETTINGS_WITH_REWRITERS = SETTINGS + 'rewrite_generate_model = "Qwen/PE-T2I"\nrewrite_edit_model = "Qwen/PE-I2I"\n'


def settings_file(tmp_path: Path, text: str = SETTINGS) -> Path:
    path = tmp_path / "studio.toml"
    path.write_text(text)
    return path


def argv(monkeypatch, *flags: str) -> None:
    monkeypatch.setattr(sys, "argv", ["studio", *flags])


def exit_message(exits) -> str:
    """The text `sys.exit` was given. `SystemExit.code` is an int when the call
    passed no message, and every path here passes one."""
    return str(exits.value.code)


def test_a_termination_signal_takes_the_orderly_stop_and_ignores_a_repeat(monkeypatch):
    """SIGTERM ends Python at once by default. Each engine child sits in its own session,
    so nothing forwards the signal to it, and the GPU stays busy behind a dead server."""
    installed = []
    monkeypatch.setattr(entry.signal, "signal", lambda number, handler: installed.append((number, handler)))

    with pytest.raises(KeyboardInterrupt):
        entry.stop_on_signal(signal.SIGTERM, None)

    assert installed == [(number, entry.stop_now_on_repeat) for number in entry.STOP_SIGNALS]


def test_a_copy_of_the_stop_is_ignored_and_a_later_press_ends_the_studio_at_once(monkeypatch):
    """A hung cleanup could only be ended by SIGKILL, because every later stop was ignored."""
    exits = []
    monkeypatch.setattr(entry.signal, "signal", lambda number, handler: None)
    monkeypatch.setattr(entry.os, "_exit", exits.append)
    clock = iter([100.0, 101.9, 102.1])
    monkeypatch.setattr(entry.time, "monotonic", lambda: next(clock))

    entry.ignore_repeats()
    entry.stop_now_on_repeat(signal.SIGTERM, None)
    assert exits == []
    entry.stop_now_on_repeat(signal.SIGINT, None)
    assert exits == [130]


def test_serving_handles_termination_signals_and_puts_the_old_handlers_back(tmp_path, monkeypatch):
    """A server that leaves its own handler behind changes how the process dies for
    whoever started it."""
    seen = []
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    real_signal = signal.signal

    def record(number, handler):
        seen.append((number, handler))
        return real_signal(number, handler)

    monkeypatch.setattr(entry.signal, "signal", record)
    argv(monkeypatch, "--stub", "--connect=off", "--config", str(settings_file(tmp_path)), "--port", "8933")

    entry.main()

    assert seen[:3] == [(number, entry.stop_on_signal) for number in entry.STOP_SIGNALS]
    # Shutdown ignores a repeat of the stop, then puts back what was there before this start.
    assert seen[3:6] == [(number, entry.stop_now_on_repeat) for number in entry.STOP_SIGNALS]
    assert [number for number, _ in seen[6:]] == list(entry.STOP_SIGNALS)
    assert all(handler not in (entry.stop_on_signal, entry.stop_now_on_repeat) for _, handler in seen[6:])


@pytest.mark.parametrize("repeat", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_second_signal_during_shutdown_cannot_cut_the_cleanup_short(tmp_path, monkeypatch, repeat):
    """`uv run` forwards the SIGTERM its group already got, and a terminal sends Ctrl-C to
    every process in the foreground group, so the studio often sees the stop twice. The
    second one used to land inside `shutdown()` and abort it before the engines were freed;
    each engine child sits in its own session, so it kept the GPU memory behind a dead server."""
    freed = []

    def shutdown():
        os.kill(os.getpid(), repeat)
        freed.append("engines")

    studio = SimpleNamespace(handler=Mock(), shutdown=shutdown, expire=Mock(), start_connect=Mock(return_value=None))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path)))
    before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}

    assert entry.main() is None

    assert freed == ["engines"]
    server.server_close.assert_called_once_with()
    assert {number: signal.getsignal(number) for number in before} == before


@pytest.mark.parametrize("repeat", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_second_signal_before_shutdown_begins_cannot_skip_it(tmp_path, monkeypatch, repeat):
    """On the DGX Spark the forwarded SIGTERM landed while the studio printed "Stopped.",
    after the first stop and before shutdown() began, so it skipped the cleanup outright."""
    freed = []
    printed = []

    def note(*args, **kwargs):
        printed.append(args)
        if args and "Stopped." in str(args[0]):
            os.kill(os.getpid(), repeat)

    studio = SimpleNamespace(
        handler=Mock(), shutdown=lambda: freed.append("engines"), expire=Mock(), start_connect=Mock(return_value=None)
    )
    server = Mock()
    server.serve_forever.side_effect = lambda: os.kill(os.getpid(), signal.SIGTERM)
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    monkeypatch.setattr(entry, "print", note, raising=False)
    argv(monkeypatch, "--config", str(settings_file(tmp_path)))

    assert entry.main() is None

    assert freed == ["engines"]
    assert any("Stopped." in str(args[0]) for args in printed if args)


def test_a_good_run_serves_until_ctrl_c_then_frees_the_engine(tmp_path, monkeypatch, capsys):
    """Ctrl-C is the documented way to stop, so it has to return the model and
    close the socket before the process ends."""
    server = Mock()

    def serve():
        server.expire()
        raise KeyboardInterrupt

    server.serve_forever.side_effect = serve
    server_class = Mock(return_value=server)
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--stub", "--connect=off", "--config", str(settings_file(tmp_path)), "--port", "8931")

    assert entry.main() is None

    assert server_class.call_args.args[0] == ("127.0.0.1", 8931)
    server.serve_forever.assert_called_once_with()
    server.server_close.assert_called_once_with()
    printed = capsys.readouterr().out
    assert "Ready on http://127.0.0.1:8931" in printed and "Stopped." in printed
    assert "Models load on first use" in printed and "Loading Qwen" not in printed


def test_an_allowed_origin_reaches_the_handler_in_the_browser_form(tmp_path, monkeypatch, capsys):
    """A URL copied from the browser bar can end in a slash or name the default port,
    and an Origin header has neither."""
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    server_class = Mock(return_value=server)
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    proxy = "https://my-mac.example.ts.net"
    argv(
        monkeypatch,
        "--stub",
        "--connect=off",
        "--config",
        str(settings_file(tmp_path)),
        "--allow-origin",
        "HTTPS://My-Mac.example.ts.net:443/",
    )

    entry.main()

    headers = HTTPMessage()
    headers["Host"] = "my-mac.example.ts.net"
    headers["Origin"] = proxy
    request = SimpleNamespace(
        headers=headers,
        server=SimpleNamespace(server_address=("127.0.0.1", 8765)),
    )
    assert server_class.call_args.args[1]._from_this_page(request) is True
    assert f"Pages at {proxy} may post too." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("https://my-mac.example.ts.net:8765", "https://my-mac.example.ts.net:8765"),
        ("http://Studio.Local:80", "http://studio.local"),
        (" https://my-mac.example.ts.net:8765/ ", "https://my-mac.example.ts.net:8765"),
        ("http://[::1]:8765", "http://[::1]:8765"),
    ],
)
def test_an_allowed_origin_takes_the_form_a_browser_sends(value, origin):
    assert entry.allowed_origin(value) == origin


@pytest.mark.parametrize(
    "value",
    [
        "null",  # a sandboxed frame on any site sends this
        "*",
        "my-mac.example.ts.net:8765",  # no scheme
        "ftp://my-mac.example.ts.net",
        "https://",
        "https://my-mac.example.ts.net/studio",
        "https://my-mac.example.ts.net/?a=1",
        "https://my-mac.example.ts.net/#top",
        "https://user@my-mac.example.ts.net",
        "https://my-mac.example.ts.net:99999",
    ],
)
def test_an_origin_that_can_never_match_or_lets_every_site_post_stops_the_start(value, monkeypatch, capsys):
    """A refused value stops the server before it binds, so a typo cannot leave every
    POST refused, and `null` cannot open the check to every site."""
    argv(monkeypatch, "--allow-origin", value)

    with pytest.raises(SystemExit) as exits:
        entry.parse_args()

    assert exits.value.code == 2
    assert "give scheme://host[:port]" in capsys.readouterr().err


def test_the_memory_and_queue_flags_parse(monkeypatch):
    argv(
        monkeypatch,
        "--memory-policy",
        "boundary",
        "--memory-boundary-percent",
        "70",
        "--queue-max-size",
        "4",
    )

    args = entry.parse_args()

    assert args.memory_policy == "boundary"
    assert args.memory_boundary_percent == 70
    assert args.queue_max_size == 4


def test_no_memory_or_queue_flag_leaves_the_file_values_in_charge(monkeypatch):
    argv(monkeypatch)

    args = entry.parse_args()

    assert args.memory_policy is None
    assert args.memory_boundary_percent is None
    assert args.queue_max_size is None


@pytest.mark.parametrize("value", ["0", "101", "abc", "50.5"])
def test_a_boundary_percent_flag_outside_one_to_one_hundred_stops_the_start(value, monkeypatch, capsys):
    argv(monkeypatch, "--memory-boundary-percent", value)

    with pytest.raises(SystemExit) as exits:
        entry.parse_args()

    assert exits.value.code == 2
    assert "percentage" in capsys.readouterr().err


@pytest.mark.parametrize(("value", "reason"), [("-1", "zero or more"), ("abc", "whole number")])
def test_a_queue_size_flag_below_zero_or_not_a_whole_number_stops_the_start(value, reason, monkeypatch, capsys):
    argv(monkeypatch, f"--queue-max-size={value}")

    with pytest.raises(SystemExit) as exits:
        entry.parse_args()

    assert exits.value.code == 2
    assert reason in capsys.readouterr().err


def test_the_startup_line_names_the_rewriters_before_the_click(tmp_path, monkeypatch, capsys):
    """The first rewrite in a mode fetches about 19 GB with the progress bar off, so
    the page looks merely busy. The wait has to be visible before the button is pressed."""
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(
        monkeypatch,
        "--stub",
        "--connect=off",
        "--config",
        str(settings_file(tmp_path, SETTINGS_WITH_REWRITERS)),
        "--port",
        "8932",
    )

    assert entry.main() is None

    printed = capsys.readouterr().out
    line = next(row for row in printed.splitlines() if row.startswith("Rewriters: "))
    assert line.startswith("Rewriters: generate ")
    assert ", edit " in line
    # The cache note appears before the ready line, before the user tries a rewrite.
    assert printed.index("Rewriters: ") < printed.index("Ready on http://127.0.0.1:8932")


def test_a_backend_with_no_rewriter_prints_no_line(tmp_path):
    """A backend that offers no rewriter has no wait to warn about."""
    path = settings_file(tmp_path, 'default_backend = "flux_2_klein"\nvisible_backends = ["qwen_image_2_1"]\n')
    assert entry.rewriter_cache_line(load_config(path)) == ""


def test_a_settings_file_without_rewriter_keys_prints_no_line(tmp_path):
    """A file written before the rewriters existed boots as it did, with no toggle."""
    assert entry.rewriter_cache_line(load_config(settings_file(tmp_path))) == ""


def test_bad_settings_exit_with_the_message_that_names_the_file(tmp_path, monkeypatch):
    """The user has to learn which file and which key are wrong, so the exit
    message carries both."""
    path = settings_file(tmp_path, 'default_backend = "mystery"\n')
    argv(monkeypatch, "--stub", "--config", str(path))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    message = exit_message(exits)
    assert message.startswith(f"Bad settings in {path}: ")
    assert "no backend called mystery" in message


@pytest.mark.parametrize("flags", [(), ("--prepare",)])
def test_a_key_no_model_reads_stops_the_start_before_any_model_is_built(tmp_path, monkeypatch, flags):
    """Before this, a misspelled key did nothing at all, and the run used the default."""
    path = settings_file(tmp_path, SETTINGS + "quantise = 4\n")
    built = Mock()
    monkeypatch.setattr(entry, "create_studio", built)
    monkeypatch.setattr(entry, "prepare_models", built)
    argv(monkeypatch, "--config", str(path), *flags)

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert exit_message(exits) == (
        f"Bad settings in {path}: studio.toml has an unknown key quantise under [qwen_image_2_1_turbo]"
    )
    built.assert_not_called()


def test_an_installed_plugin_owns_the_keys_of_its_table(tmp_path, monkeypatch):
    path = settings_file(tmp_path, SETTINGS + "[external_image]\nanything = 1\n")
    monkeypatch.setattr(
        entry, "discover_plugins", lambda: type("Plugins", (), {"ids": lambda self, kind: ("external_" + kind,)})()
    )
    monkeypatch.setattr(entry, "create_studio", Mock(side_effect=SystemExit("built")))
    argv(monkeypatch, "--stub", "--config", str(path))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert exit_message(exits) == "built"


def test_a_machine_with_no_engine_exits_before_the_port_is_bound(tmp_path, monkeypatch):
    """The refusal comes first, so a host that cannot run a model never occupies
    the port and never makes the user wait for a load that cannot happen."""
    server_class = Mock()
    monkeypatch.setattr(engines, "mlx_available", lambda: False)
    monkeypatch.setattr(engines, "cuda_available", lambda: False)
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--config", str(settings_file(tmp_path)))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    message = exit_message(exits)
    # The name of the engine depends on the host, so the test does not name one.
    assert message.startswith("Cannot run here: this machine has no ")
    assert "GPU, so the backends that need it cannot run" in message
    assert "PORTABILITY.md" in message  # the message names the remedy
    server_class.assert_not_called()


def test_a_busy_port_exits_with_the_message_that_names_the_flag(tmp_path, monkeypatch):
    """A taken port fails before the page starts, and the message names the fix."""
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(side_effect=OSError(48, "Address already in use")))
    argv(monkeypatch, "--stub", "--config", str(settings_file(tmp_path)), "--port", "8765")

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert exit_message(exits) == (
        "Cannot bind 127.0.0.1:8765 ([Errno 48] Address already in use). Pass --port for a free one."
    )


def test_startup_does_not_load_or_prewarm_a_model(tmp_path, monkeypatch, capsys):
    """The server starts without model memory; the first run loads its model."""
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path)))

    assert entry.main() is None

    studio.shutdown.assert_called_once_with()
    printed = capsys.readouterr().out
    assert "Ready on http://127.0.0.1:8765" in printed
    assert "Models load on first use" in printed


def test_running_the_package_as_a_script_reaches_main(tmp_path, monkeypatch):
    """`python -m studio` starts the server through the guard at the bottom of
    the file. `uv run studio` goes through the console script instead, so this is
    the only way to run that line."""
    path = settings_file(tmp_path, 'default_backend = "mystery"\n')
    argv(monkeypatch, "--stub", "--config", str(path))

    # runpy says so itself: this file is already in sys.modules, because the
    # tests above import it. The re-execution is the point of the test.
    with warnings.catch_warnings(), pytest.raises(SystemExit) as exits:
        warnings.simplefilter("ignore", RuntimeWarning)
        runpy.run_module("studio", run_name="__main__")

    assert "no backend called mystery" in exit_message(exits)


def test_the_full_precision_flag_reaches_the_settings_file(tmp_path, monkeypatch):
    """`-q 0` is the documented way to load the full precision weights, and the settings reader
    has always treated a zero as no quantization, so the flag has to accept it. It refused it
    until 2026-10-19, which made two documented commands fail at argparse."""
    seen = {}

    def fake_load_config(
        path,
        backend=None,
        quantize=None,
        visible=None,
        visible_video=None,
        visible_voice=None,
        visible_music=None,
        visible_language=None,
        memory_policy=None,
        memory_boundary_percent=None,
        queue_max_size=None,
        connect_enabled=None,
    ):
        seen["quantize"] = quantize
        raise SystemExit(0)

    monkeypatch.setattr(entry, "load_config", fake_load_config)
    argv(monkeypatch, "--stub", "--config", str(settings_file(tmp_path)), "-q", "0")

    with pytest.raises(SystemExit):
        entry.main()

    assert seen["quantize"] == 0


def test_the_all_backends_flag_offers_every_model_the_studio_can_build(tmp_path, monkeypatch):
    """A settings file that offers one model hides the page's picker, which is the default. The
    flag is how a person asks for the lot without editing the file, and what it hands over is
    the registry's own list, so a backend added later is offered by the same flag."""
    seen = {}

    def fake_load_config(
        path,
        backend=None,
        quantize=None,
        visible=None,
        visible_video=None,
        visible_voice=None,
        visible_music=None,
        visible_language=None,
        memory_policy=None,
        memory_boundary_percent=None,
        queue_max_size=None,
        connect_enabled=None,
    ):
        seen["visible"] = visible
        seen["visible_video"] = visible_video
        seen["visible_voice"] = visible_voice
        seen["visible_music"] = visible_music
        seen["visible_language"] = visible_language
        raise SystemExit(0)

    monkeypatch.setattr(entry, "load_config", fake_load_config)
    argv(monkeypatch, "--stub", "--config", str(settings_file(tmp_path)), "--all-backends")

    with pytest.raises(SystemExit):
        entry.main()

    assert seen["visible"] == tuple(entry.IMAGE_BACKEND_FACTORIES)
    assert "qwen_image_2_1_turbo" in seen["visible"]
    assert seen["visible_video"] == tuple(entry.VIDEO_BACKEND_FACTORIES)
    assert seen["visible_voice"] == tuple(entry.VOICE_BACKEND_FACTORIES)
    assert seen["visible_music"] == tuple(entry.MUSIC_BACKEND_FACTORIES)
    assert seen["visible_language"] == tuple(entry.LANGUAGE_MODEL_FACTORIES)


def test_the_all_backends_flag_includes_installed_plugins(tmp_path, monkeypatch):
    """A settings file that offers one model hides the page's picker, which is the default. The
    flag is how a person asks for the lot without editing the file, and what it hands over is
    the registry's own list, so a backend added later is offered by the same flag."""
    seen = {}
    monkeypatch.setattr(
        entry, "discover_plugins", lambda: type("Plugins", (), {"ids": lambda self, kind: ("external_" + kind,)})()
    )

    def fake_load_config(
        path,
        backend=None,
        quantize=None,
        visible=None,
        visible_video=None,
        visible_voice=None,
        visible_music=None,
        visible_language=None,
        memory_policy=None,
        memory_boundary_percent=None,
        queue_max_size=None,
        connect_enabled=None,
    ):
        seen["visible"] = visible
        seen["visible_video"] = visible_video
        seen["visible_voice"] = visible_voice
        seen["visible_music"] = visible_music
        seen["visible_language"] = visible_language
        raise SystemExit(0)

    monkeypatch.setattr(entry, "load_config", fake_load_config)
    argv(monkeypatch, "--stub", "--config", str(settings_file(tmp_path)), "--all-backends")

    with pytest.raises(SystemExit):
        entry.main()

    assert seen["visible"] == (*entry.IMAGE_BACKEND_FACTORIES, "external_image")
    assert "qwen_image_2_1_turbo" in seen["visible"]
    assert seen["visible_video"] == (*entry.VIDEO_BACKEND_FACTORIES, "external_video")
    assert seen["visible_voice"] == (*entry.VOICE_BACKEND_FACTORIES, "external_voice")
    assert seen["visible_music"] == tuple(entry.MUSIC_BACKEND_FACTORIES)
    assert seen["visible_language"] == (*entry.LANGUAGE_MODEL_FACTORIES, "external_language")


def test_without_the_flag_the_settings_file_decides_what_is_offered(tmp_path, monkeypatch):
    seen = {}

    def fake_load_config(
        path,
        backend=None,
        quantize=None,
        visible=None,
        visible_video=None,
        visible_voice=None,
        visible_music=None,
        visible_language=None,
        memory_policy=None,
        memory_boundary_percent=None,
        queue_max_size=None,
        connect_enabled=None,
    ):
        seen["visible"] = visible
        seen["visible_video"] = visible_video
        seen["visible_voice"] = visible_voice
        seen["visible_music"] = visible_music
        seen["visible_language"] = visible_language
        raise SystemExit(0)

    monkeypatch.setattr(entry, "load_config", fake_load_config)
    argv(monkeypatch, "--stub", "--config", str(settings_file(tmp_path)))

    with pytest.raises(SystemExit):
        entry.main()

    assert seen["visible"] is None
    assert seen["visible_video"] is None
    assert seen["visible_voice"] is None
    assert seen["visible_music"] is None
    assert seen["visible_language"] is None


def test_a_named_list_of_backends_is_what_the_page_offers(tmp_path):
    """The loader takes the list outright for the flag above, and the default still comes from
    the file when it is not handed one."""
    path = settings_file(tmp_path)

    assert load_config(path).visible_backends == ("qwen_image_2_1_turbo",)
    assert load_config(path, visible=("flux_2_klein", "qwen_image_2_1")).visible_backends == (
        "qwen_image_2_1_turbo",
        "flux_2_klein",
        "qwen_image_2_1",
    )


def test_startup_reports_private_storage_ownership_errors(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError

    monkeypatch.setattr(entry, "create_studio", Mock(side_effect=StudioError("private storage already in use")))
    argv(
        monkeypatch,
        "--stub",
        "--config",
        str(settings_file(tmp_path)),
        "--private-results-dir",
        str(tmp_path / "private"),
    )
    with pytest.raises(SystemExit) as exits:
        entry.main()
    assert exit_message(exits) == "Cannot start the studio: private storage already in use"


def test_startup_prints_the_phone_qr_when_the_listener_runs(tmp_path, monkeypatch, capsys):
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    status = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=status))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")))

    entry.main()

    assert "Scan this code with the Open Imagine phone app" in capsys.readouterr().out


def test_the_connect_flag_starts_the_phone_listener_without_editing_the_file(tmp_path, monkeypatch, capsys):
    """The flag turns the connection on for one start, so a settings file nobody
    edited still prints a ticket."""
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    status = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=status))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    arguments = {}
    real_load = entry.load_config

    def record(path, **options):
        arguments.update(options)
        return real_load(path, **options)

    monkeypatch.setattr(entry, "load_config", record)
    argv(monkeypatch, "--connect", "--config", str(settings_file(tmp_path)))

    entry.main()

    assert arguments["connect_enabled"] is True
    assert "Scan this code with the Open Imagine phone app" in capsys.readouterr().out


def test_the_connect_flag_keeps_the_default_and_accepts_on_or_off(tmp_path, monkeypatch):
    argv(monkeypatch)
    assert entry.parse_args().connect is None
    assert load_config(settings_file(tmp_path), connect_enabled=entry.parse_args().connect).connect_enabled is False
    argv(monkeypatch, "--connect")
    assert entry.parse_args().connect is True
    argv(monkeypatch, "--connect=on")
    assert entry.parse_args().connect is True
    argv(monkeypatch, "--connect=off")
    assert entry.parse_args().connect is False


def test_the_connect_flag_rejects_an_unknown_switch(monkeypatch, capsys):
    argv(monkeypatch, "--connect=maybe")
    with pytest.raises(SystemExit):
        entry.parse_args()
    assert "on or off" in capsys.readouterr().err


def test_default_start_waits_for_the_phone_button(tmp_path, monkeypatch):
    studio = Mock()
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    # The second listener is the phone's. It serves in its own thread.
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(side_effect=[server, Mock()]))
    argv(monkeypatch, "--config", str(settings_file(tmp_path)))
    entry.main()
    studio.start_connect.assert_not_called()


def test_the_connect_off_flag_overrides_an_enabled_file(tmp_path, monkeypatch):
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    created = Mock(return_value=studio)
    monkeypatch.setattr(entry, "create_studio", created)
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    path = settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")
    argv(monkeypatch, "--connect=off", "--config", str(path))
    entry.main()
    assert created.call_args.args[0].connect_enabled is False
    assert created.call_args.args[0].connect_identity_path is None
    studio.start_connect.assert_not_called()


def test_startup_with_no_paired_phone_serves_and_points_at_the_page(tmp_path, monkeypatch, capsys):
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")))

    entry.main()

    studio.start_connect.assert_called_once_with()
    server.serve_forever.assert_called_once_with()
    printed = capsys.readouterr().out
    assert "No phone is paired yet" in printed
    assert "Pair a phone" in printed
    assert "Scan this code" not in printed


def test_startup_exits_when_the_phone_listener_cannot_start(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    status = ConnectStatus(True, False, "dumbpipe", "", 8765, "no dumbpipe")
    studio = SimpleNamespace(handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=status))
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert "cannot start: no dumbpipe" in exit_message(exits)
    studio.shutdown.assert_called_once_with()


def test_startup_exits_when_the_pipe_preflight_fails(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError

    studio = SimpleNamespace(
        handler=Mock(),
        shutdown=Mock(),
        expire=Mock(),
        start_connect=Mock(side_effect=StudioError("the transport is missing")),
    )
    server = Mock()
    server.serve_forever.side_effect = KeyboardInterrupt
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert "cannot start: the transport is missing" in exit_message(exits)


def test_prepare_reports_each_model_and_returns(tmp_path, monkeypatch, capsys):
    def fake_prepare(config, on_start):
        on_start("a")
        return [("a", 1.5), ("b", 2.4)]

    monkeypatch.setattr(entry, "prepare_models", fake_prepare)
    argv(monkeypatch, "--prepare", "--config", str(settings_file(tmp_path)))

    assert entry.main() == 0

    printed = capsys.readouterr().out
    assert "preparing a" in printed
    assert "prepared a in 1.5s" in printed and "prepared b in 2.4s" in printed


def test_prepare_says_so_when_nothing_loads(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(entry, "prepare_models", lambda config, on_start: [])
    argv(monkeypatch, "--prepare", "--config", str(settings_file(tmp_path)))

    assert entry.main() == 0

    assert "nothing to prepare" in capsys.readouterr().out


def test_prepare_refuses_the_stub(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(entry, "prepare_models", lambda config, on_start: [])
    argv(monkeypatch, "--stub", "--prepare", "--config", str(settings_file(tmp_path)))

    with pytest.raises(SystemExit, match="cannot run with --stub"):
        entry.main()

    capsys.readouterr()


def test_prepare_does_not_serve(tmp_path, monkeypatch):
    monkeypatch.setattr(entry, "prepare_models", lambda config, on_start: [("a", 1.0)])
    server_class = Mock()
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--prepare", "--config", str(settings_file(tmp_path)))

    assert entry.main() == 0

    server_class.assert_not_called()


def test_termination_signals_are_handled_before_the_phone_listener_starts(tmp_path, monkeypatch):
    """The listener can take seconds, and a Studio already owns models and storage by
    then. A termination in that window must take the same orderly path."""
    from studio.l1_entities.errors import StudioError

    seen = []
    real_signal = signal.signal

    def record(number, handler):
        seen.append((number, handler))
        return real_signal(number, handler)

    monkeypatch.setattr(entry.signal, "signal", record)
    studio = SimpleNamespace(
        handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(side_effect=StudioError("no pipe"))
    )
    server = Mock()
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", Mock(return_value=server))
    argv(monkeypatch, "--config", str(settings_file(tmp_path, SETTINGS + "\n[connect]\nenabled = true\n")))

    with pytest.raises(SystemExit) as exits:
        entry.main()

    assert "cannot start: no pipe" in exit_message(exits)
    assert seen[0] == (signal.SIGTERM, entry.stop_on_signal)
    studio.shutdown.assert_called_once_with()
    server.server_close.assert_called_once_with()


def test_the_phone_listener_serves_the_studio_on_its_own_port(tmp_path, monkeypatch):
    """The pipe forwards here. It names the studio port the phone binds, and it has no
    /connect route."""
    studio = SimpleNamespace(
        handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None), connect=Mock()
    )
    owner, phone = Mock(), Mock()
    owner.serve_forever.side_effect = KeyboardInterrupt
    server_class = Mock(side_effect=[owner, phone])
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--connect=off", "--config", str(settings_file(tmp_path)), "--port", "8935")

    entry.main()

    assert server_class.call_args_list[1].args == (("127.0.0.1", 8945), studio.handler)
    assert phone.phone_host_port == 8935
    phone.expire()
    studio.expire.assert_not_called()
    phone.shutdown.assert_called_once_with()
    phone.server_close.assert_called_once_with()


def test_a_studio_without_phone_access_opens_no_phone_listener(tmp_path, monkeypatch):
    studio = SimpleNamespace(
        handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None), connect=None
    )
    owner = Mock()
    owner.serve_forever.side_effect = KeyboardInterrupt
    server_class = Mock(return_value=owner)
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--connect=off", "--config", str(settings_file(tmp_path)), "--port", "8936")

    entry.main()

    assert server_class.call_count == 1


def test_a_busy_phone_port_exits_with_the_setting_that_moves_it(tmp_path, monkeypatch):
    studio = SimpleNamespace(
        handler=Mock(), shutdown=Mock(), expire=Mock(), start_connect=Mock(return_value=None), connect=Mock()
    )
    owner = Mock()
    server_class = Mock(side_effect=[owner, OSError(48, "Address already in use")])
    monkeypatch.setattr(entry, "create_studio", Mock(return_value=studio))
    monkeypatch.setattr(entry, "StudioHTTPServer", server_class)
    argv(monkeypatch, "--connect=off", "--config", str(settings_file(tmp_path)), "--port", "8937")

    with pytest.raises(SystemExit, match=r"127\.0\.0\.1:8947.*connect\.phone_port"):
        entry.main()
    studio.shutdown.assert_called_once_with()
    owner.server_close.assert_called_once_with()
