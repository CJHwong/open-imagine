"""A local web studio for image, video and voice generation.

Public results remain in memory for ten minutes. Private results remain encrypted
on disk for one hour. The caller's key permits repeated downloads until deletion
or expiry. Engine scratch files last for the run that needs them. Browser Keep
controls local gallery storage. The server binds 127.0.0.1 by default.

USAGE:
    uv run studio                      # http://127.0.0.1:8765, official Qwen Turbo
    uv run studio --port 9000
    uv run studio --backend qwen_image_2_1 -q 8
    uv run studio --memory-policy boundary --memory-boundary-percent 84 --queue-max-size 8
    uv run studio --stub --port 8832   # the page on fake engines, for page work
    uv run studio --allow-origin https://my-mac.example.ts.net:8765   # behind a proxy
"""

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.gateways.model_catalog.registry import builtin_section_keys
from studio.l3_interface_adapters.gateways.model_catalog.rewriter_cache_status import (
    rewriter_cache_line as rewriter_cache_line,
)
from studio.l4_frameworks_and_drivers.config import ConfigError, load_config, phone_listener_port
from studio.l4_frameworks_and_drivers.connect import pair_url, qr_terminal
from studio.l4_frameworks_and_drivers.engines import EngineUnavailable
from studio.l4_frameworks_and_drivers.http_server import StudioHTTPServer
from studio.l4_frameworks_and_drivers.main import (
    IMAGE_BACKEND_FACTORIES,
    LANGUAGE_MODEL_FACTORIES,
    MUSIC_BACKEND_FACTORIES,
    VIDEO_BACKEND_FACTORIES,
    VOICE_BACKEND_FACTORIES,
    create_studio,
    discover_plugins,
    prepare_models,
)

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "studio.toml"
DEFAULT_PORTS = {"http": 80, "https": 443}


def allowed_origin(value: str) -> str:
    """One --allow-origin value, in the form a browser sends as its Origin.

    The check compares exact strings, so the scheme and host go to lower case, a
    default port goes, and a trailing slash goes. Any other value is refused at
    the start: `null` would let any site post from a sandboxed frame, and a path
    or a missing scheme would never match, so every POST would fail without a cause.
    """
    parts = urlsplit(value.strip())
    try:
        port = parts.port
    except ValueError:
        port = -1
    if (
        parts.scheme not in DEFAULT_PORTS
        or not parts.hostname
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or parts.username is not None
        or port == -1
    ):
        raise argparse.ArgumentTypeError(
            f"give scheme://host[:port], such as https://my-mac.example.ts.net:8765, not {value!r}"
        )
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    suffix = f":{port}" if port is not None and port != DEFAULT_PORTS[parts.scheme] else ""
    return f"{parts.scheme}://{host}{suffix}"


def memory_percent(value: str) -> int:
    """A whole percentage from 1 to 100, for the boundary policy."""
    try:
        percent = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"give a whole percentage, not {value!r}") from error
    if not 1 <= percent <= 100:
        raise argparse.ArgumentTypeError(f"give a percentage from 1 to 100, not {value!r}")
    return percent


def queue_size(value: str) -> int:
    """A whole number of waiting operations, zero or more."""
    try:
        size = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"give a whole number, not {value!r}") from error
    if size < 0:
        raise argparse.ArgumentTypeError(f"give zero or more, not {value!r}")
    return size


def connection_switch(value: str) -> bool:
    if value == "on":
        return True
    if value == "off":
        return False
    raise argparse.ArgumentTypeError("the phone connection must be on or off")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Serve a local multimedia generation studio with temporary public and encrypted private results."
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port (default 8765)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings file (default studio.toml)")
    parser.add_argument(
        "--private-results-dir",
        type=Path,
        help="folder for encrypted private results; stub storage stays isolated unless this is set",
    )
    parser.add_argument("--backend", help="open on this backend instead of the configured default")
    parser.add_argument(
        "--memory-policy",
        choices=("immediate", "boundary"),
        help="free a model when another runs (immediate), or keep models under a memory boundary (boundary); "
        "default: the studio.toml value",
    )
    parser.add_argument(
        "--memory-boundary-percent",
        type=memory_percent,
        metavar="PERCENT",
        help="the share of physical memory loaded models may hold under the boundary policy; "
        "default: the studio.toml value",
    )
    parser.add_argument(
        "--queue-max-size",
        type=queue_size,
        metavar="N",
        help="how many asynchronous operations may wait behind the running one; 0 refuses instead of queuing; "
        "default: the studio.toml value",
    )
    parser.add_argument(
        "--all-backends",
        action="store_true",
        help="enable model selection for Image, Video, Voice and Music, including models studio.toml hides",
    )
    parser.add_argument(
        "-q",
        "--quantize",
        type=int,
        choices=[0, 3, 4, 5, 6, 8],
        help="quantize the weights of the backend the page opens with; 0 loads them at full precision, and omitting the flag takes the studio.toml setting",
    )
    parser.add_argument(
        "--connect",
        nargs="?",
        const=True,
        default=None,
        type=connection_switch,
        metavar="on|off",
        help="phone connection (off by default); --connect enables it for enrolled devices",
    )
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="load each configured model once, building anything it prepares, then exit",
    )
    parser.add_argument(
        "--stub",
        action="store_true",
        help="fake every engine: timed steps and placeholder images, no weights, no GPU. For work on the page",
    )
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        type=allowed_origin,
        metavar="URL",
        help="let a page at this origin post, such as a Tailscale serve URL. Repeat it for each origin",
    )
    return parser.parse_args()


STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def stop_on_signal(signum, frame):
    """Turn a termination request into one orderly stop.

    SIGTERM's default ends the process at once, so the engine children, each in its own
    session, keep the GPU. Raising here lands in the handler that shuts down and closes
    the socket. SIGHUP is the same story when a terminal window closes.

    The stop often arrives twice: `uv run` forwards the SIGTERM its group already got, and
    Ctrl-C reaches every process in the terminal's group. A repeat raised while the first
    was being handled skipped the cleanup, so the first one turns the rest off.
    """
    ignore_repeats()
    raise KeyboardInterrupt


REPEAT_WINDOW = 2.0
"""Seconds in which a stop counts as a copy of the first. `uv run` forwards its copy within
milliseconds; a person who presses Ctrl-C again takes longer."""
stopping = {"since": 0.0}


def ignore_repeats() -> None:
    """From now on a copy of the stop is ignored, so the cleanup runs to the end."""
    stopping["since"] = time.monotonic()
    for number in STOP_SIGNALS:
        signal.signal(number, stop_now_on_repeat)


def stop_now_on_repeat(signum, frame):
    """A copy of the first stop does nothing. A stop pressed later, while the cleanup hangs on
    an engine that will not end, ends the studio at once and leaves that engine running, as a
    second Ctrl-C does in other tools. Without it, only SIGKILL could end the studio."""
    if time.monotonic() - stopping["since"] < REPEAT_WINDOW:
        return
    print("\nStopping at once. An engine may still hold the GPU.", file=sys.stderr, flush=True)
    os._exit(130)


def main():
    args = parse_args()
    try:
        plugins = discover_plugins()
        config = load_config(
            args.config,
            backend=args.backend,
            quantize=args.quantize,
            visible=(*IMAGE_BACKEND_FACTORIES, *plugins.ids("image")) if args.all_backends else None,
            visible_video=(*VIDEO_BACKEND_FACTORIES, *plugins.ids("video")) if args.all_backends else None,
            visible_voice=(*VOICE_BACKEND_FACTORIES, *plugins.ids("voice")) if args.all_backends else None,
            visible_music=tuple(MUSIC_BACKEND_FACTORIES) if args.all_backends else None,
            visible_language=(*LANGUAGE_MODEL_FACTORIES, *plugins.ids("language")) if args.all_backends else None,
            memory_policy=args.memory_policy,
            memory_boundary_percent=args.memory_boundary_percent,
            queue_max_size=args.queue_max_size,
            connect_enabled=args.connect,
        )
        config.refuse_unknown_keys(
            builtin_section_keys(),
            plugin_sections={name for kind in ("image", "video", "voice", "language") for name in plugins.ids(kind)},
        )
        if args.prepare:
            if args.stub:
                sys.exit("--prepare loads the real engines, so it cannot run with --stub")
            report = prepare_models(
                config,
                on_start=lambda backend_id: print(f"preparing {backend_id}", flush=True),
            )
            for backend_id, seconds in report:
                print(f"prepared {backend_id} in {seconds:.1f}s", flush=True)
            if not report:
                print("nothing to prepare: none of the configured models loads on this machine", flush=True)
            return 0
        studio = create_studio(
            config,
            stub=args.stub,
            plugins=plugins,
            allowed_origins=tuple(args.allow_origin),
            private_results_dir=args.private_results_dir,
            port=args.port,
        )
    except ConfigError as error:
        sys.exit(f"Bad settings in {args.config}: {error}")
    except EngineUnavailable as error:
        sys.exit(f"Cannot run here: {error}")
    except StudioError as error:
        sys.exit(f"Cannot start the studio: {error}")
    # From here on a Studio exists and owns things. A termination signal raises the same
    # interrupt Ctrl-C does, and the one finally below closes both, whether the start
    # failed at the port, at the phone listener or after serving for hours.
    server = None
    phone = None
    previous = [(number, signal.signal(number, stop_on_signal)) for number in STOP_SIGNALS]
    try:
        # Bind before loading. The weights take a minute, and a busy port found
        # after that minute is a waste. Anything that connects during the load
        # waits in the listen backlog.
        try:
            server = StudioHTTPServer((args.host, args.port), studio.handler)
        except OSError as error:
            sys.exit(f"Cannot bind {args.host}:{args.port} ({error}). Pass --port for a free one.")
        phone = serve_phone(studio, phone_listener_port(config, args.port), args.port)
        rewriters = rewriter_cache_line(config)
        if rewriters:
            print(rewriters, flush=True)
        print(f"\nReady on http://{args.host}:{args.port}", flush=True)
        try:
            connection = studio.start_connect() if config.connect_enabled else None
        except StudioError as error:
            sys.exit(f"The phone connection is enabled, but it cannot start: {error}")
        if connection is not None and not connection.running:
            sys.exit(f"The phone connection is enabled, but it cannot start: {connection.error}")
        if config.connect_enabled and connection is None:
            print(
                "\nNo phone is paired yet. Open Settings, Phone, Manage phone access, Pair a phone on the page.\n",
                flush=True,
            )
        if connection is not None:
            print("\nScan this code with the Open Imagine phone app:\n", flush=True)
            print(qr_terminal(pair_url(connection)), flush=True)
        if args.allow_origin:
            print("Pages at " + ", ".join(args.allow_origin) + " may post too.", flush=True)
        print(
            "Models load on first use, once prepared. Switching workspaces releases inactive model memory. Ctrl-C to stop.\n",
            flush=True,
        )
        server.expire = studio.expire
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
    finally:
        # A stop that did not come from a signal turns the copies off here too, so none can
        # cut the cleanup short.
        ignore_repeats()
        try:
            studio.shutdown()
            if phone is not None:
                phone.shutdown()
                phone.server_close()
            if server is not None:
                server.server_close()
        finally:
            for number, handler in previous:
                signal.signal(number, handler)


def serve_phone(studio, phone_port: int, studio_port: int) -> StudioHTTPServer | None:
    """Open the loopback listener the phone pipe forwards to, when phone access exists.

    It serves the same page and API with no /connect route, so a paired phone cannot stop
    phone access, rotate its code or read the pairing QR. It is bound at start even with
    phone access off, because approving a phone on the page starts the pipe.
    """
    if getattr(studio, "connect", None) is None:
        return None
    try:
        phone = StudioHTTPServer(("127.0.0.1", phone_port), studio.handler)
    except OSError as error:
        sys.exit(f"Cannot bind 127.0.0.1:{phone_port} for the phone ({error}). Set connect.phone_port in studio.toml.")
    phone.phone_host_port = studio_port
    # The owner listener already expires old operations once a minute.
    phone.expire = lambda: None
    threading.Thread(target=phone.serve_forever, daemon=True).start()
    return phone


if __name__ == "__main__":
    main()
