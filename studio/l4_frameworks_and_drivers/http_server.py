"""The HTTP routes. Each one hands the form to the controller and its answer to the presenter."""

import gzip
import hashlib
import ipaddress
import json
import logging
import re
import select
import socket
import socketserver
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from studio.l1_entities.errors import (
    BackendBusy,
    Cancelled,
    InvalidJob,
    ModelNotReady,
    OperationMissing,
    QueueFull,
    StudioError,
    UnreadableImage,
    UploadBusy,
    refusal_fields,
)
from studio.l1_entities.music_job import MusicResult
from studio.l1_entities.video_capabilities import MAX_CLIP_MEGABYTES
from studio.l1_entities.video_job import VideoResult
from studio.l1_entities.voice_job import SpeechResult
from studio.l3_interface_adapters.api.json_api import JsonApi
from studio.l3_interface_adapters.controllers.form_controller import FormController
from studio.l3_interface_adapters.controllers.image_import_controller import (
    MAX_IMAGE_IMPORT_BYTES,
    ImageImportController,
)
from studio.l3_interface_adapters.controllers.prompt_assistant_controller import PromptAssistantController
from studio.l3_interface_adapters.controllers.video_controller import VideoController
from studio.l3_interface_adapters.presenters.html_presenter import HtmlPresenter
from studio.l3_interface_adapters.presenters.json_presenter import (
    lora_document,
    lora_skip_document,
    rewrite_document,
)
from studio.l4_frameworks_and_drivers.connect import ConnectTransport, pair_url, qr_svg

# Where the page's own files live. GET /page/<name> serves one of them, and a
# test points WEB at a directory of its own to reach both rules below.
WEB = Path(__file__).with_name("web").resolve()

# Only what a browser loads as code. The documents that sit beside them, this
# design among them, are not served.
PAGE_ASSETS = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}

# The page is a folder of static files, served from the root. It carries its own examples,
# so it needs more types than /page/ hands out.
APP_ASSETS = PAGE_ASSETS | {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
}

# Text goes out compressed when the client says it can take it. The page is 1.4 MB of
# JavaScript, CSS and JSON, most of it text, and a link that carries 58 KB a second spends
# 25 seconds on it. Pictures, audio and clips are compressed already.
MINIMUM_COMPRESSED_BYTES = 1024
MAXIMUM_COMPRESSED_BYTES = 4 * 1024 * 1024
COMPRESSIBLE_TYPES = ("text/", "application/json")
COMPRESS_LEVEL = 6


def studio_revision(studio: dict) -> str:
    """A short digest of the studio block, which changes whenever any part of it does."""
    encoded = json.dumps(studio, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def accepts_gzip(header: str) -> bool:
    """Whether the client named gzip and did not refuse it with `q=0`.

    `gzip;q=0.5` is accepted and `gzip;q=0` is not, so the quality is read as a number and
    not by its first character.
    """
    for part in header.split(","):
        name, _, quality = part.partition(";")
        if name.strip().lower() != "gzip":
            continue
        value = quality.strip().lower()
        if not value.startswith("q="):
            return True
        try:
            return float(value.removeprefix("q=")) > 0
        except ValueError:
            return True
    return False


def compressible(content_type: str, size: int) -> bool:
    """Whether an answer of this type and size is worth compressing."""
    return MINIMUM_COMPRESSED_BYTES <= size <= MAXIMUM_COMPRESSED_BYTES and content_type.split(";")[
        0
    ].strip().lower().startswith(COMPRESSIBLE_TYPES)


# A clip crosses as base64 inside JSON, which costs four bytes for every three. A body cap
# below the encoded size refuses a clip the validator would accept, so this follows the
# advertised limit instead of being picked by hand. The margin holds the audio track, the
# prompt and the rest of the request.
MAX_CLIP_BYTES = int(MAX_CLIP_MEGABYTES * 1024 * 1024)
MAX_VIDEO_REQUEST_BYTES = (MAX_CLIP_BYTES + 2) // 3 * 4 + 8 * 1024 * 1024
MAX_VIDEO_REQUEST_MEGABYTES = MAX_VIDEO_REQUEST_BYTES // (1024 * 1024)


def body_read_seconds(length: int) -> float:
    """How long a body of this size may take: the idle timeout plus the slowest rate.

    A small body still gets the idle timeout, so a stalled header is caught in seconds. A
    large one gets the time its size needs at the slowest supported throughput, up to a
    bound, so a slow but working link is not refused for being slow.
    """
    return min(MAXIMUM_BODY_READ_SECONDS, REQUEST_READ_TIMEOUT_SECONDS + length / MINIMUM_BODY_BYTES_PER_SECOND)


REQUEST_READ_TIMEOUT_SECONDS = 30.0
# The slowest upload a request may take, in bytes per second. The size cap admits a 64 MB
# clip, which crosses as about 93 MB of base64, and the old fixed 30 second deadline
# refused that from a phone on a slow link while accepting it from a fast one. The deadline
# therefore follows the size, and a client that stops sending still fails on the idle
# timeout above.
MINIMUM_BODY_BYTES_PER_SECOND = 1024 * 1024
MAXIMUM_BODY_READ_SECONDS = 300.0
# The most fields one form may carry. A body under the byte cap can still hold
# hundreds of thousands of tiny ones, and parsing them costs more than the bytes.
MAX_FORM_FIELDS = 500
# How long a body waits for room to be read. Every request body is read against one
# budget, because a near-limit clip is about 93 MB while it arrives and the JSON decode
# makes more copies from it. The queue's byte cap counts only what waits for the GPU,
# after parsing, so it cannot bound the read. A client that waits this long and still
# finds the budget full is told to come back, rather than held on a socket.
UPLOAD_WAIT_SECONDS = 10.0


class UploadBudget:
    """The request bodies that may be read at one time, counted in bytes.

    `acquire` adds a body's length when the budget has room, and waits a bounded time
    while it does not. A body larger than the whole budget is read alone, when nothing
    else holds it: a 64 MB clip must not be refused for being big.

    A body waits here only while it is read. Its parsed form is the queue's to count,
    and the queue's byte cap already does. A limit of `0` removes the budget, the way
    `0` removes the queue's byte cap.
    """

    def __init__(self, limit: int):
        if limit < 0:
            raise ValueError("an upload budget must be zero or more bytes")
        self._limit = limit
        self._held = 0
        self._readers = 0
        self._lock = threading.Condition()

    def acquire(self, size: int, timeout: float = UPLOAD_WAIT_SECONDS) -> bool:
        if not self._limit:
            return True
        deadline = time.monotonic() + timeout
        with self._lock:
            while self._held and self._held + size > self._limit:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
            self._held += size
            self._readers += 1
            return True

    def release(self, size: int) -> None:
        if not self._limit:
            return
        with self._lock:
            self._held = max(0, self._held - size)
            self._readers = max(0, self._readers - 1)
            self._lock.notify_all()

    def status(self) -> dict[str, int]:
        """What an operator needs to see about reads in flight. Read-only."""
        with self._lock:
            return {"limit_bytes": self._limit, "held_bytes": self._held, "readers": self._readers}


# A caller that sends this header owns private operations. The routes below are the
# only ones that can keep that promise, so any other route refuses the header.
PRIVATE_KEY_HEADER = "X-Studio-Private-Key"

# The Prompt Assistant's routes and the controller method each one calls. None takes a
# private key: a private caller's prompt would pass through a shared, resident model.
PROMPT_ROUTES = {
    "/api/v1/prompts/enhance": "enhance",
    "/api/v1/prompts/refine": "refine",
    "/api/v1/prompts/model": "select",
}
PRIVATE_KEY_ELSEWHERE = f"{PRIVATE_KEY_HEADER} works only with POST /api/v1/operations."

LOGGER = logging.getLogger("studio.http")


def _not_ready(error: ModelNotReady, line: str) -> dict[str, str]:
    """A refusal the page acts on: it prepares the named model, then sends the request again."""
    return {"error": line, "code": "model_not_ready", "backend": error.backend_id}


def unexpected_answer(path: str) -> dict[str, str]:
    """The sentence an unexpected failure gets, and the log line that keeps the cause.

    An upstream exception can carry a filesystem path, an account name or a library's own
    words. The caller gets one request-scoped sentence that names none of them. The cause
    goes to this machine's log, where an operator can read it.
    """
    LOGGER.exception("unexpected error while answering %s", path)
    return {"error": "The studio hit an unexpected error. Its log names the cause."}


class StudioHTTPServer(ThreadingHTTPServer):
    expire: Callable[[], None]
    _next_expiry_check = 0.0
    # Set on the listener the phone pipe forwards to: the studio port the phone binds on its
    # own side, which its Host header names. That listener serves no /connect route.
    phone_host_port: int | None = None
    # Connections that wait to be accepted. The default is 5, and a browser opens 6 at once.
    request_queue_size = 128

    def server_bind(self) -> None:
        """Bind without asking a resolver to name this address.

        `HTTPServer.server_bind` stores `socket.getfqdn(host)` in `server_name`. That is
        a reverse lookup with no timeout. It was in the sample of the stalled Mac suite on
        2026-12-05. No route reads `server_name`: the Host check compares the request's
        header with the bound address. The bound host serves the field instead.
        """
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host.decode() if isinstance(host, (bytes, bytearray)) else host
        self.server_port = port

    def service_actions(self) -> None:
        now = time.monotonic()
        if now < self._next_expiry_check:
            return
        self._next_expiry_check = now + 60
        self.expire()


def make_handler(
    controller: FormController,
    presenter: HtmlPresenter,
    video_controller: VideoController | None = None,
    api: JsonApi | None = None,
    allowed_origins: tuple[str, ...] = (),
    connect: ConnectTransport | None = None,
    upload_budget: UploadBudget | None = None,
    prompts: PromptAssistantController | None = None,
) -> type[BaseHTTPRequestHandler]:
    """`allowed_origins` are pages at another address that may post here, such as
    a Tailscale serve URL that proxies to this port. `upload_budget` bounds the request
    bodies read at one time; without one, every body is read as it arrives."""
    budget = upload_budget if upload_budget is not None else UploadBudget(0)

    class StudioHandler(BaseHTTPRequestHandler):
        # The budget the class was built with, for a test that reads what a failed
        # body released.
        read_budget = budget

        # One connection carries many requests. A phone reaches the studio through a pipe
        # that pays a fresh handshake for every connection, so a page that opened one per
        # file and per poll crawled: 66 new connections for one page load, measured.
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            super().setup()
            self.connection.settimeout(REQUEST_READ_TIMEOUT_SECONDS)

        def log_message(self, format: str, *args) -> None:
            """Silence the access log. Prompts live in POST bodies, and none of
            this is wanted on disk or on the terminal."""

        def do_GET(self):
            if not self._trusted_host():
                self._send("forbidden", status=403, content_type="text/plain")
                return
            path = urlsplit(self.path).path
            if path.startswith("/connect/") and self._phone_view():
                self._send("forbidden", status=403, content_type="text/plain")
                return
            if path == "/connect/status":
                if not self._refused_private_key():
                    self._connect_status()
                return
            if path in ("/connect/pair/status", "/connect/pair/qr.svg"):
                if not self._refused_private_key():
                    self._pair_phone(path.rsplit("/", 1)[-1])
                return
            if path == "/connect/qr.svg":
                self._connect_qr()
                return
            if path == "/connect/devices":
                self._connect_devices()
                return
            if path.startswith("/api/v1/"):
                if path == "/api/v1/music/examples":
                    self._music_examples(parse_qs(urlsplit(self.path).query))
                else:
                    self._api_get(path)
                return
            if self._refused_private_key():
                return
            if path == "/old":
                # The page before this one, kept for a while. A handler without the API offers no optional workspace, and
                # the presenter draws no tab for one it was not told about.
                query = parse_qs(urlsplit(self.path).query)
                self._send_revalidated(
                    presenter.page(
                        controller.page(),
                        api.workspaces() if api else None,
                        presenter.locale_for(
                            requested=(query.get("lang") or [None])[0],
                            cookie=self.headers.get("Cookie"),
                            accept_language=self.headers.get("Accept-Language"),
                        ),
                        phone_view=self._phone_view(),
                    )
                )
            elif path == "/api/docs":
                self._send((WEB / "api-docs.html").read_text())
            elif path == "/progress":
                self._send_shared(lambda: presenter.progress(api.progress_snapshot() if api else controller.progress()))
            elif path == "/video/progress":
                self._send_shared(
                    lambda: presenter.video_progress(api.progress_snapshot() if api else controller.progress()),
                    content_type="application/json",
                )
            elif path == "/rewrite/state":
                # The page polls this while a rewrite is in flight, so it is data
                # the page reads, not a fragment it appends.
                self._send_shared(
                    lambda: presenter.rewrite_state(api.rewrite_snapshot() if api else controller.rewrite_state()),
                    content_type="application/json",
                )
            elif path.startswith("/page/"):
                self._send_page_asset(path.removeprefix("/page/"))
            else:
                self._send_app_file(path.removeprefix("/") or "index.html")

        def do_DELETE(self):
            if not self._from_this_page():
                self._send("forbidden", status=403, content_type="text/plain")
                return
            path = urlsplit(self.path).path
            if not path.startswith("/api/v1/"):
                if not self._refused_private_key():
                    self._send_json({"error": "Not found"}, status=404)
                return
            if api is None:
                self._send_json({"error": "The JSON API is not configured."}, status=503)
                return
            viewer, status = self._api_result(self._viewer)
            if status != 200:
                self._send_json(viewer, status=status)
                return
            suffix = path.removeprefix("/api/v1/operations/")
            if path == "/api/v1/operations/" + suffix and suffix and "/" not in suffix:
                body, status = self._api_result(lambda: api.delete_operation(suffix, viewer))
                if status == 200:
                    self._send_bytes(b"", status=204)
                else:
                    self._send_json(body, status=status)
                return
            self._send_json({"error": PRIVATE_KEY_ELSEWHERE if viewer else "Not found"}, status=400 if viewer else 404)

        def do_POST(self):
            if not self._from_this_page():
                self._send("forbidden", status=403, content_type="text/plain")
                return
            path = urlsplit(self.path).path
            if path.startswith("/connect/") and self._phone_view():
                self._send("forbidden", status=403, content_type="text/plain")
                return
            if path.startswith("/api/v1/"):
                self._api_post(path)
                return
            if self._refused_private_key():
                return
            if path in ("/connect/pair/start", "/connect/pair/approve", "/connect/pair/cancel"):
                self._pair_phone(path.rsplit("/", 1)[-1])
                return
            if path in ("/connect/start", "/connect/stop", "/connect/refresh"):
                self._change_connect(path)
                return
            if path == "/connect/devices/remove":
                self._remove_device()
                return
            if path == "/image/normalize":
                self._normalize_image()
                return
            if path in ("/voice/operations", "/image/operations", "/music/operations", "/video/operations"):
                self._start_operation(source="ui")
                return
            if path == "/video/generate":
                self._run_video()
                return
            if path == "/video/cancel":
                self._cancel_video()
                return
            try:
                form = self._read_form()
            except InvalidJob as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
                return
            except UploadBusy as error:
                self._send_busy(error)
                return
            if path == "/generate":
                self._send(self._outcome(lambda: self._run_image_form(form)))
            elif path == "/cancel":
                self._send_shared(
                    lambda: api.cancel_image() if api else controller.cancel(), success=204, content_type="text/plain"
                )
            elif path == "/backend":
                self._send(
                    self._outcome(lambda: (api.switch_backend(form, "image") if api else controller.switch(form)) or "")
                )
            elif path == "/video/backend":
                if video_controller is None:
                    self._send_json({"error": "Video generation is not configured."}, status=503)
                else:
                    self._send(
                        self._outcome(
                            lambda: (api.switch_backend(form, "video") if api else video_controller.switch(form)) or ""
                        )
                    )
            elif path in ("/voice/backend", "/music/backend"):
                self._send(
                    self._outcome(
                        lambda: api.switch_backend(form, "music" if path == "/music/backend" else "voice") or ""
                    )
                    if api
                    else "Voice generation is not configured."
                )
            elif path == "/workspace":
                self._send(self._outcome(lambda: (api.leave_workspace() if api else controller.release_model()) or ""))
            elif path == "/rewrite":
                # The page reads this one as data, so a failure arrives as JSON
                # too. The other routes send HTML, which the page appends or toasts.
                self._send(
                    self._outcome(
                        lambda: presenter.rewrite(
                            api.observe(
                                "rewrite", form, lambda: controller.rewrite(form), rewrite_document, source="ui"
                            )
                            if api
                            else controller.rewrite(form)
                        ),
                        as_json=True,
                    ),
                    content_type="application/json",
                )
            elif path == "/rewrite/cancel":
                # The rewrite answers on its own request, so this one only asks for
                # the stop, the way `/cancel` does for a run.
                self._send_shared(
                    lambda: api.cancel_rewrite() if api else controller.cancel_rewrite(),
                    success=204,
                    content_type="text/plain",
                )
            elif path == "/hidden/cancel" and api is not None:
                # The page cannot see a private run, but that run holds the one GPU.
                # This stop frees it, and its answer names nothing about the run.
                self._send_shared(api.cancel_hidden, success=204, content_type="text/plain")
            else:
                self._send("not found", status=404, content_type="text/plain")

        def _connect_status(self) -> None:
            try:
                self._send_json(
                    {
                        "available": connect is not None,
                        "running": connect is not None and connect.status().running,
                        "hasDevices": connect is not None and connect.has_devices(),
                    }
                )
            except StudioError as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=503)

        def _phone_view(self) -> bool:
            """True on the listener the phone pipe forwards to."""
            return getattr(self.server, "phone_host_port", None) is not None

        def _local_operator(self) -> bool:
            host = self.headers.get("Host", "")
            port = self.connection.getsockname()[1]
            return (
                ipaddress.ip_address(self.client_address[0]).is_loopback
                and host in {f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}
                and self.headers.get_all("Origin", []) in ([], [f"http://{host}"])
                and self.headers.get("Sec-Fetch-Site") != "cross-site"
                and not any(name in self.headers for name in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host"))
            )

        def _pair_phone(self, action: str) -> None:
            if connect is None:
                self._send_json({"error": "Phone access is disabled."}, status=404)
                return
            if not self._local_operator() or connect.status().running:
                self._send_json({"error": "Pair on this computer with phone access stopped."}, status=403)
                return
            try:
                if action == "qr.svg":
                    self._send(qr_svg(connect.pairing_uri()), content_type="image/svg+xml")
                    return
                if action == "approve":
                    request_id = self._read_json(include_identity=False).get("requestId")
                    if not isinstance(request_id, str) or not request_id:
                        raise InvalidJob("A phone request ID is required.")
                    connect.pairing_approve(request_id)
                elif action == "start":
                    connect.pairing_start()
                elif action == "cancel":
                    connect.pairing_cancel()
                self._send_json(connect.pairing_status())
            except InvalidJob as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
            except StudioError as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=409)

        def _connect_qr(self) -> None:
            if connect is None or not connect.status().running:
                self._send(
                    "Phone access is off.",
                    status=404,
                    content_type="text/plain",
                )
                return
            self._send(qr_svg(pair_url(connect.status())), status=200, content_type="image/svg+xml")

        def _connect_devices(self) -> None:
            devices = [] if connect is None else connect.devices()
            self._send_json(
                {
                    "devices": devices,
                    "active": sum(1 for device in devices if device.get("active")),
                    "total": len(devices),
                    "phones": [] if connect is None else connect.paired_devices(),
                }
            )

        def _remove_device(self) -> None:
            """Forget one paired phone. Only someone at this computer may do it."""
            if connect is None:
                self._send("The phone connection is off.", status=404, content_type="text/plain")
                return
            if not self._local_operator():
                self._send_json({"error": "Remove a phone on this computer."}, status=403)
                return
            try:
                key = self._read_json(include_identity=False).get("key")
                if not isinstance(key, str) or not key:
                    raise InvalidJob("A phone key is required.")
                connect.remove_device(key)
                self._send_json({"phones": connect.paired_devices()})
            except InvalidJob as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
            except StudioError as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=409)

        def _change_connect(self, path: str) -> None:
            if connect is None:
                self._send("The phone connection is off.", status=404, content_type="text/plain")
                return
            try:
                if path == "/connect/stop":
                    connect.stop()
                    self._send("", status=204, content_type="text/plain")
                    return
                status = connect.start() if path == "/connect/start" else connect.refresh()
            except StudioError as error:
                self._send(str(error), status=503, content_type="text/plain")
                return
            if not status.running:
                self._send(status.error or "The listener did not start.", status=503, content_type="text/plain")
                return
            self._send("", status=204, content_type="text/plain")

        def _state_document(self, viewer: str) -> dict[str, Any]:
            """The API's state, with the bodies being read added here: that is this
            transport's own fact, and the queue's occupancy is the API's."""
            assert api is not None
            document = api.state(viewer)
            document["uploads"] = budget.status()
            # The studio block is most of the answer and rarely changes. A poller that names
            # the revision it holds gets the block only when that revision is out of date.
            revision = studio_revision(document["studio"])
            document["studio_revision"] = revision
            if parse_qs(urlsplit(self.path).query).get("studio") == [revision]:
                del document["studio"]
            return document

        def _run_image_form(self, form) -> str:
            if api is None:
                return presenter.run(controller.run(form))
            result, operation = api.image_form_run(form)
            markup = presenter.run(result)
            attributes = f' data-operation-id="{operation["id"]}" data-operation-started="{operation["started_at"]}"'
            attributes += f' data-operation-completed="{operation["result_completed_at"]}"'
            return markup.replace('class="item', attributes + ' class="item', 1)

        def _api_get(self, path: str) -> None:
            if api is None:
                self._send_json({"error": "The JSON API is not configured."}, status=503)
                return
            viewer, status = self._api_result(self._viewer)
            if status != 200:
                self._send_json(viewer, status=status)
                return
            if (
                path in ("/api/v1/settings", "/api/v1/model-storage", "/api/v1/models", "/api/v1/prompts")
                and self._refused_private_key()
            ):
                return
            readers = {
                "/api/v1/openapi.json": api.openapi,
                "/api/v1/health": lambda: {"ok": True, "host": socket.gethostname()},
                "/api/v1/studio": api.studio,
                "/api/v1/settings": api.settings,
                "/api/v1/model-storage": api.model_storage,
                "/api/v1/models": api.models,
                "/api/v1/voice/capabilities": api.voice_capabilities,
                "/api/v1/music/capabilities": api.music_capabilities,
                "/api/v1/music/examples": lambda: api.music_examples({}),
                "/api/v1/progress": lambda: api.progress(viewer),
                "/api/v1/state": lambda: self._state_document(viewer),
                "/api/v1/rewrite/state": lambda: api.rewrite_state(viewer),
                "/api/v1/prompts": lambda: self._prompts().describe(),
            }
            if (
                path.startswith(
                    (
                        "/api/v1/images/backends/",
                        "/api/v1/videos/backends/",
                        "/api/v1/voice/backends/",
                        "/api/v1/music/backends/",
                    )
                )
                and path.count("/") == 5
            ):
                workspace = (
                    "music"
                    if "/music/" in path
                    else "voice"
                    if "/voice/" in path
                    else "image"
                    if "/images/" in path
                    else "video"
                )
                body, status = self._api_result(lambda: api.backend_capabilities(workspace, path.rsplit("/", 1)[1]))
                self._send_json(body, status=status)
                return
            if path.startswith("/api/v1/operations/"):
                self._operation_get(path, viewer)
                return
            reader = readers.get(path)
            if reader is None:
                self._send_json({"error": "not found"}, status=404)
                return
            body, status = self._api_result(reader)
            self._send_json(body if body is not None else {}, status=status)

        def _api_post(self, path: str) -> None:
            """The API's own routes. A JSON body goes to the same controller the page
            uses, and every failure comes back as JSON with the status that names it."""
            if api is None:
                self._send_json({"error": "The JSON API is not configured."}, status=503)
                return
            viewer, status = self._api_result(self._viewer)
            if status != 200:
                self._send_json(viewer, status=status)
                return
            cancel = path.startswith("/api/v1/operations/") and path.endswith("/cancel")
            if viewer and path != "/api/v1/operations" and not cancel:
                self._send_json({"error": PRIVATE_KEY_ELSEWHERE}, status=400)
                return
            if path == "/api/v1/audio/trim":
                result, status = self._api_result(lambda: api.trim_audio(self._read_json()))
                if status == 200:
                    audio, seconds = result
                    self._send_bytes(audio, content_type="audio/wav", headers={"X-Studio-Duration": str(seconds)})
                else:
                    self._send_json(result, status=status)
                return
            if path == "/api/v1/music/generate":
                self._run_voice(kind="music")
                return
            if path == "/api/v1/voice/generate":
                self._run_voice()
                return
            if path == "/api/v1/operations":
                self._start_operation(owner=viewer)
                return
            if path in PROMPT_ROUTES:
                self._run_prompt_request(PROMPT_ROUTES[path])
                return
            if cancel:
                operation_id = path.removeprefix("/api/v1/operations/").removesuffix("/cancel")
                body, status = self._api_result(lambda: api.cancel_operation(operation_id, viewer))
            elif path in (
                "/api/v1/images/backend",
                "/api/v1/videos/backend",
                "/api/v1/voice/backend",
                "/api/v1/music/backend",
            ):
                workspace = (
                    "music"
                    if "/music/" in path
                    else "voice"
                    if "/voice/" in path
                    else "image"
                    if "/images/" in path
                    else "video"
                )
                body, status = self._api_result(lambda: api.switch_backend(self._read_json(), workspace))
            elif path == "/api/v1/settings":
                body, status = self._api_result(lambda: api.update_settings(self._read_json(include_identity=False)))
            elif path == "/api/v1/model-storage/plan":
                body, status = self._api_result(lambda: api.storage_plan(self._read_json(include_identity=False)))
            elif path == "/api/v1/model-storage/remove":
                body, status = self._api_result(
                    lambda: api.remove_model_assets(self._read_json(include_identity=False))
                )
            elif path == "/api/v1/memory/release":
                body, status = self._api_result(api.release_model)
            elif path in ("/api/v1/images/generate", "/api/v1/images/edit"):
                mode = "edit" if path.endswith("edit") else "generate"
                body, status = self._api_result(lambda: api.image_run(self._read_json(), mode))
            elif path == "/api/v1/images/plan":
                body, status = self._api_result(lambda: api.image_plan(self._read_json()))
            elif path == "/api/v1/videos/plan":
                body, status = self._api_result(lambda: api.video_plan(self._read_json()))
            elif path == "/api/v1/voice/plan":
                body, status = self._api_result(lambda: api.voice_plan(self._read_json()))
            elif path == "/api/v1/music/plan":
                body, status = self._api_result(lambda: api.music_plan(self._read_json()))
            elif path == "/api/v1/music/score/transform":
                body, status = self._api_result(lambda: api.score_transform(self._read_json(include_identity=False)))
            elif path == "/api/v1/music/score/mashup":
                body, status = self._api_result(lambda: api.score_mashup(self._read_json(include_identity=False)))
            elif path == "/api/v1/images/rewrite":
                body, status = self._api_result(lambda: api.image_rewrite(self._read_json()))
            elif path == "/api/v1/videos/rewrite":
                body, status = self._api_result(lambda: api.video_rewrite(self._read_json()))
            elif path == "/api/v1/images/cancel":
                body, status = self._api_result(api.cancel_image)
            elif path == "/api/v1/rewrite/cancel":
                body, status = self._api_result(api.cancel_rewrite)
            elif path == "/api/v1/videos/generate":
                self._run_video(mode="generate")
                return
            elif path == "/api/v1/videos/edit":
                self._run_video(mode="edit")
                return
            elif path == "/api/v1/videos/cancel":
                self._cancel_video(via_api=True)
                return
            else:
                self._send_json({"error": "not found"}, status=404)
                return
            if body is None:
                self._send("", status=204, content_type="text/plain")
            else:
                self._send_json(body, status=status)

        def _start_operation(self, source="api", owner="") -> None:
            assert api is not None
            payload = {}

            def reserve():
                # A source that names an earlier result is read now, while the caller's key
                # is at hand. The studio does not keep the key for the run to read it later.
                payload.update(api.resolve_sources(self._read_json(), owner))
                return api.reserve(payload, source=source, owner=owner, queued=True)

            operation, status = self._api_result(reserve)
            if status != 200:
                self._send_json(operation, status=status)
                return
            try:
                worker = threading.Thread(target=self._perform_operation, args=(operation, payload), daemon=True)
                worker.start()
            except RuntimeError as error:
                # The reservation is recorded and no worker exists to finish it. Ending the
                # operation here is what keeps the studio from staying busy for ever.
                api.abandon_operation(operation["id"], error)
                self._send_json({"error": "The studio could not start this operation."}, status=503)
                return
            self._send_json(operation, status=202, headers={"Location": operation["status_url"]})

        @staticmethod
        def _perform_operation(operation, payload) -> None:
            assert api is not None
            try:
                api.execute_operation(operation, payload)
            except Exception:
                # complete() records the failure for polling clients.
                return

        def _music_examples(self, query: dict[str, list[str]]) -> None:
            if api is None:
                self._send_json({"error": "The JSON API is not configured."}, status=503)
                return
            body, status = self._api_result(lambda: api.music_examples(query))
            self._send_json(body, status=status)

        def _send_music_stream(self, stream) -> None:
            self.connection.settimeout(None)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                for item in stream:
                    data = (json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8")
                    self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except OSError:
                return

        def _operation_get(self, path: str, viewer: str) -> None:
            assert api is not None
            suffix = path.removeprefix("/api/v1/operations/")
            if suffix.endswith("/stream"):
                operation_id = suffix.removesuffix("/stream")
                query = parse_qs(urlsplit(self.path).query)
                try:
                    after = int((query.get("after") or ["0"])[0])
                except ValueError:
                    self._send_json({"error": "after must be a whole number"}, status=400)
                    return
                if after < 0:
                    self._send_json({"error": "after must be zero or more"}, status=400)
                    return
                stream, status = self._api_result(lambda: api.music_stream(operation_id, viewer, after))
                if status != 200:
                    self._send_json(stream, status=status)
                    return
                self._send_music_stream(stream)
                return
            if suffix.endswith("/flac"):
                operation_id = suffix.removesuffix("/flac")
                body, status = self._api_result(lambda: api.music_flac(operation_id, viewer))
                if status == 200:
                    self._send_bytes(
                        body,
                        content_type="audio/flac",
                        headers={"Content-Disposition": f'attachment; filename="music-{operation_id}.flac"'},
                    )
                else:
                    self._send_json(body, status=status)
                return
            if suffix.endswith("/plan"):
                operation_id = suffix.removesuffix("/plan")
                body, status = self._api_result(lambda: api.operation_plan(operation_id, viewer))
                self._send_json(body, status=status)
                return
            if suffix.endswith("/metadata"):
                owner = suffix.removesuffix("/metadata")

                def read_metadata():
                    result = (
                        api.item_result(*owner.split("/items/", 1), viewer=viewer)
                        if "/items/" in owner
                        else api.operation_result(owner, viewer)
                    )
                    if not isinstance(result, MusicResult):
                        raise InvalidJob("This operation has no Music metadata.")
                    return {
                        "score": result.score,
                        "metadata": result.metadata,
                        "stub": result.stub,
                        "seed": result.seed,
                        "seconds": result.seconds,
                        "sample_rate": result.sample_rate,
                    }

                body, status = self._api_result(read_metadata)
                self._send_json(body, status=status)
                return
            if suffix.endswith("/result"):
                operation_id = suffix.removesuffix("/result")
                if "/items/" in operation_id:
                    owner, index = operation_id.split("/items/", 1)
                    result, status = self._api_result(lambda: api.item_result(owner, index, viewer))
                else:
                    result, status = self._api_result(lambda: api.operation_result(operation_id, viewer))
                if isinstance(result, VideoResult):
                    self._send_video_result(result)
                elif isinstance(result, (MusicResult, SpeechResult)):
                    self._send_voice_result(result)
                else:
                    self._send_json(result, status=status)
                return
            body, status = self._api_result(lambda: api.operation(suffix, viewer))
            self._send_json(body, status=status)

        def _prompts(self) -> PromptAssistantController:
            if prompts is None:
                raise StudioError("The Prompt Assistant is not configured: this studio offers no language model.")
            return prompts

        def _refused_private_key(self) -> bool:
            """The page's own routes keep no owner. A key sent to one of them would start
            shared work, so the route refuses the key and does not drop it."""
            if self.headers.get(PRIVATE_KEY_HEADER) is None:
                return False
            self._send_json({"error": PRIVATE_KEY_ELSEWHERE}, status=400)
            return True

        def _viewer(self) -> str:
            """Validate the caller's key. The API stores its digest and uses the key only for encryption."""
            key = self.headers.get(PRIVATE_KEY_HEADER)
            if key is None:
                return ""
            if not 32 <= len(key) <= 512 or not all("!" <= character <= "~" for character in key):
                raise InvalidJob(f"{PRIVATE_KEY_HEADER} must be 32 to 512 visible ASCII characters.")
            return key

        def _run_voice(self, kind="voice"):
            assert api is not None
            operation = {}

            def run():
                payload = self._read_json()
                operation.update(api.reserve({**payload, "kind": kind}))
                return api.execute_operation(operation, payload)

            result, status = self._api_result(run)
            if not isinstance(result, (SpeechResult, MusicResult)):
                self._send_json(result, status=status)
                return
            self._send_voice_result(
                result, {"X-Studio-Operation": operation["id"], "X-Studio-Completed": str(operation["finished_at"])}
            )

        def _send_voice_result(self, result, headers=None):
            if isinstance(result, MusicResult) and not result.wav:
                self._send_json(
                    {
                        "score": result.score,
                        "metadata": result.metadata,
                        "stub": result.stub,
                        "seed": result.seed,
                        "seconds": result.seconds,
                        "sample_rate": result.sample_rate,
                    },
                    headers=headers,
                )
                return
            headers = {
                **(headers or {}),
                "X-Studio-Seed": str(result.seed),
                "X-Studio-Duration": str(result.seconds),
                "X-Studio-Sample-Rate": str(result.sample_rate),
                "X-Studio-Stub": str(getattr(result, "stub", False)).lower(),
            }
            self._send_bytes(result.wav, content_type="audio/wav", headers=headers)

        def _send_video_result(self, result, headers: dict[str, str] | None = None) -> None:
            headers = dict(headers or {})
            if result.stub:
                self._send_json(
                    {
                        "stub": True,
                        "width": result.width,
                        "height": result.height,
                        "num_frames": result.num_frames,
                        "frame_rate": result.frame_rate,
                        "duration": round(result.seconds, 4),
                        "seed": result.seed,
                        "loras": lora_document(result.loras),
                        "lora_skips": lora_skip_document(result.lora_skips),
                    },
                    headers=headers,
                )
            elif result.mp4 is None:
                self._send_json({"error": "The video backend returned no MP4 file."}, status=500)
            else:
                if result.seed is not None:
                    headers["X-Studio-Seed"] = str(result.seed)
                if result.loras:
                    headers["X-Studio-Loras"] = json.dumps(lora_document(result.loras))
                self._send_bytes(result.mp4, content_type="video/mp4", headers=headers)

        def _send_shared(self, action, *, success=200, content_type="text/html; charset=utf-8") -> None:
            body, status = self._api_result(action)
            if status != 200:
                self._send_json(body, status=status)
            else:
                self._send(body or "", status=success, content_type=content_type)

        def _api_result(self, action) -> tuple[Any, int]:
            """One answer shape for every API route: the document and its status, or an
            error object and the status that names the failure."""
            try:
                return action(), 200
            except OperationMissing as error:
                return {"error": str(error), **refusal_fields(error)}, 404
            except Cancelled:
                return {"error": "Cancelled"}, 409
            except (InvalidJob, UnreadableImage) as error:
                return {"error": str(error), **refusal_fields(error)}, 400
            except ModelNotReady as error:
                return _not_ready(error, str(error)), 409
            except BackendBusy as error:
                return {"error": str(error), **refusal_fields(error)}, 409
            except QueueFull as error:
                return {"error": str(error), **refusal_fields(error)}, 429
            except StudioError as error:
                return {"error": str(error), **refusal_fields(error)}, 503
            except Exception:
                return unexpected_answer(self.path), 500

        def _run_prompt_request(self, action: str) -> None:
            def run():
                assistant = self._prompts()
                payload = self._read_json(include_identity=False)
                if action == "select":
                    return assistant.select(payload)
                if action == "enhance":
                    return assistant.enhance(payload, self._prompt_disconnected)
                return assistant.refine(payload, self._prompt_disconnected)

            body, status = self._api_result(run)
            if self._prompt_disconnected():
                self.close_connection = True
                return
            try:
                self._send_json(body, status=status)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def _prompt_disconnected(self) -> bool:
            # This request has read its body and the socket has no other reader until it
            # returns. A non-consuming read leaves any next HTTP request intact.
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True

        def _run_video(self, mode: str | None = None) -> None:
            if video_controller is None:
                self._send_json({"error": "Video generation is not configured."}, status=503)
                return
            try:
                payload = api.resolve_sources(self._read_json()) if api else self._read_json()
                operation = (
                    api.reserve(
                        {**payload, "kind": "video", "mode": mode or payload.get("mode", "generate")},
                        source="ui" if mode is None else "api",
                    )
                    if api
                    else None
                )
                if operation is not None:
                    assert api is not None
                    if mode is None:
                        result = api.complete(
                            operation["id"], lambda: video_controller.run(payload), observed=operation, payload=payload
                        )
                    else:
                        result = api.execute_operation(operation, payload)
                else:
                    result = video_controller.run(payload)
            except Cancelled:
                self._send_json({"cancelled": True})
                return
            except UploadBusy as error:
                self._send_busy(error)
                return
            except (InvalidJob, UnreadableImage) as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
                return
            except OperationMissing as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=404)
                return
            except ModelNotReady as error:
                self._send_json(_not_ready(error, str(error)), status=409)
                return
            except BackendBusy as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=409)
                return
            except StudioError as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=503)
                return
            except Exception:
                self._send_json(unexpected_answer(self.path), status=500)
                return
            headers = {"X-Studio-Operation": operation["id"]} if operation else None
            if headers is not None and operation is not None and operation.get("finished_at") is not None:
                headers["X-Studio-Completed"] = str(operation["finished_at"])
            self._send_video_result(result, headers)

        def _cancel_video(self, via_api: bool = False) -> None:
            if video_controller is None:
                self._send_json({"error": "Video generation is not configured."}, status=503)
                return
            try:
                payload = self._read_json()
                if api is not None:
                    cancelled = api.cancel_video(payload, allow_implicit=via_api)
                else:
                    cancelled = video_controller.cancel(payload)
            except OperationMissing as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=404)
                return
            except BackendBusy as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=409)
                return
            except InvalidJob as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
                return
            if not cancelled:
                self._send_json({"error": "This video render is no longer active."}, status=409)
                return
            self._send("", status=204, content_type="text/plain")

        def _trusted_host(self, *, allow_proxy: bool = True) -> bool:
            hosts = self.headers.get_all("Host", [])
            if len(hosts) != 1 or not isinstance(self.server.server_address, tuple):
                return False
            bound, port = self.server.server_address[:2]
            # The phone names the port it bound on its own side, not this listener's port.
            port = getattr(self.server, "phone_host_port", None) or port
            if bound in ("0.0.0.0", "::"):
                bound = self.connection.getsockname()[0]
            trusted = {f"{bound}:{port}", f"[{bound}]:{port}", f"localhost:{port}"}
            if allow_proxy:
                trusted.update(urlsplit(origin).netloc for origin in allowed_origins)
            return hosts[0] in trusted

        def _from_this_page(self) -> bool:
            """Any site open in the browser can post here. Its page sends its own
            Origin. With DNS rebinding its host name points here, and then its
            Host header names that site. So a POST must name this server in both.

            A proxy such as Tailscale serve
            gives the page an https origin and a host name that this server did not
            bind. Only a configured proxy host and origin can use that exception."""
            if not StudioHandler._trusted_host(self):
                return False
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if origin is not None and origin in allowed_origins:
                return True
            if origin is not None and origin != f"http://{host}":
                return False
            return StudioHandler._trusted_host(self, allow_proxy=False)

        @staticmethod
        def _outcome(action, as_json: bool = False) -> str:
            try:
                return action()
            except Exception as error:  # every failure reaches the page as one line
                if as_json:
                    line = f"{type(error).__name__}: {error}"
                    if isinstance(error, ModelNotReady):
                        document = _not_ready(error, line)
                    else:
                        document = {"error": line, **refusal_fields(error)}
                    return json.dumps(document, ensure_ascii=False)
                return presenter.failure(error)

        def _normalize_image(self) -> None:
            try:
                contents = self._read_body(MAX_IMAGE_IMPORT_BYTES, "The image size must be between 1 byte and 64 MB.")
                image, media_type = ImageImportController().for_browser(contents)
            except UploadBusy as error:
                self._send_busy(error)
                return
            except StudioError as error:
                self._send_json({"error": str(error), **refusal_fields(error)}, status=400)
                return
            self._send_bytes(image, 200, media_type)

        def _read_form(self) -> dict[str, str]:
            try:
                body = self._read_body(
                    MAX_VIDEO_REQUEST_BYTES,
                    f"The form request size must be between 0 bytes and {MAX_VIDEO_REQUEST_MEGABYTES} MB",
                    allow_empty=True,
                ).decode("utf-8")
            except UnicodeDecodeError:
                raise InvalidJob("The form request must contain valid UTF-8") from None
            try:
                fields = parse_qs(body, keep_blank_values=True, max_num_fields=MAX_FORM_FIELDS)
            except ValueError:
                raise InvalidJob(f"The form has more than {MAX_FORM_FIELDS} fields.") from None
            form = {key: values[0] for key, values in fields.items()}
            form["client_id"] = self.headers.get("X-Studio-Client", "")
            form["library_id"] = self.headers.get("X-Studio-Library", "")
            return form

        def _read_json(self, *, include_identity: bool = True) -> dict:
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                raise InvalidJob("The request must use application/json")
            contents = self._read_body(
                MAX_VIDEO_REQUEST_BYTES,
                f"The request size must be between 1 byte and {MAX_VIDEO_REQUEST_MEGABYTES} MB",
            )
            try:
                payload = json.loads(contents.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise InvalidJob("The request must contain valid JSON") from None
            if not isinstance(payload, dict):
                raise InvalidJob("The request must be a JSON object")
            if include_identity:
                payload["client_id"] = self.headers.get("X-Studio-Client") or payload.get("client_id", "")
                payload["library_id"] = self.headers.get("X-Studio-Library") or payload.get("library_id", "")
            return payload

        def _read_body(self, maximum: int, size_error: str, *, allow_empty: bool = False) -> bytes:
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") is not None:
                raise InvalidJob("The request must not use Transfer-Encoding")
            if not lengths and allow_empty:
                return b""
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                raise InvalidJob(size_error)
            if len(lengths[0]) > 10:
                raise InvalidJob(size_error)
            length = int(lengths[0])
            minimum = 0 if allow_empty else 1
            if not minimum <= length <= maximum:
                raise InvalidJob(size_error)
            if not budget.acquire(length):
                # A client that is refused mid-send cannot read the answer: its body is
                # still going out, and closing the socket under it is a broken pipe, not
                # a `429`. The body is read and dropped, one chunk at a time, so the
                # memory stays small and the client gets the sentence it needs.
                self._discard_body(length)
                raise UploadBusy("The studio is reading other uploads. Try again in a moment.")
            try:
                return self._read_body_bytes(length)
            finally:
                budget.release(length)

        def _discard_body(self, length: int) -> None:
            """Read a body that will not be kept, under the same deadline as a kept one.

            A refused upload costs its network time and nothing else: one 64 KB chunk is
            held, never the body. The client that stops sending ends the discard.
            """
            deadline = time.monotonic() + body_read_seconds(length)
            previous_timeout = self.connection.gettimeout()
            left = length
            try:
                while left > 0:
                    slice = deadline - time.monotonic()
                    if slice <= 0:
                        self.close_connection = True
                        return
                    self.connection.settimeout(min(slice, REQUEST_READ_TIMEOUT_SECONDS))
                    chunk = self.rfile.read1(min(left, 64 * 1024))
                    if not chunk:
                        self.close_connection = True
                        return
                    left -= len(chunk)
            except (TimeoutError, OSError):
                self.close_connection = True
            finally:
                self.connection.settimeout(previous_timeout)

        def _read_body_bytes(self, length: int) -> bytes:
            deadline = time.monotonic() + body_read_seconds(length)
            previous_timeout = self.connection.gettimeout()
            contents = bytearray()
            ran_out = False
            try:
                while len(contents) < length:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        ran_out = True
                        raise TimeoutError
                    # The socket waits no longer than the idle timeout, so a client that
                    # stops altogether is told so in seconds, not minutes.
                    self.connection.settimeout(min(left, REQUEST_READ_TIMEOUT_SECONDS))
                    chunk = self.rfile.read1(min(length - len(contents), 64 * 1024))
                    if not chunk:
                        raise InvalidJob("The request body is shorter than Content-Length")
                    contents.extend(chunk)
            except TimeoutError:
                if ran_out:
                    raise InvalidJob(
                        f"The request body did not arrive within {body_read_seconds(length):.0f} seconds, "
                        "which is the time this size is given at the slowest supported rate"
                    ) from None
                raise InvalidJob(
                    "The request body stopped arriving. The read deadline is "
                    f"{REQUEST_READ_TIMEOUT_SECONDS:.0f} seconds without a byte"
                ) from None
            finally:
                self.connection.settimeout(previous_timeout)
            return bytes(contents)

        def _send_page_asset(self, name: str) -> None:
            """One module or stylesheet out of web/. Two rules keep it to those:
            the resolved path stays inside web/, so `..` cannot escape it, and
            only .js and .css are handed out. Without both, every document in
            that directory would be readable."""
            asset = (WEB / name).resolve()
            if not asset.is_relative_to(WEB) or asset.suffix not in PAGE_ASSETS or not asset.is_file():
                self._send("not found", status=404, content_type="text/plain")
                return
            self._send_revalidated(asset.read_text(encoding="utf-8"), PAGE_ASSETS[asset.suffix])

        def _send_app_file(self, name: str) -> None:
            """One file of the page. The rules of `_send_page_asset` hold here too: the path
            stays inside web/app/, and only a type the page uses goes out. A clip goes out in
            parts, or Safari refuses it. A folder answers with its own index.html, if it has one."""
            root = WEB / "app"
            asset = (root / unquote(name)).resolve()
            if asset.is_dir():
                asset = asset / "index.html"
            if not asset.is_relative_to(root) or asset.suffix not in APP_ASSETS or not asset.is_file():
                self._send("not found", status=404, content_type="text/plain")
                return
            content_type = APP_ASSETS[asset.suffix]
            if content_type.startswith(("video/", "audio/")):
                self._send_media_part(asset.read_bytes(), content_type)
                return
            self._send_file_revalidated(asset.read_bytes(), content_type)

        def _send_media_part(self, payload: bytes, content_type: str) -> None:
            """The bytes a player asked for, or the whole file when it named no usable range."""
            headers = {"Accept-Ranges": "bytes"}
            asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if asked is None or int(asked[1]) >= len(payload):
                self._send_bytes(payload, 200, content_type, headers, cache="no-cache")
                return
            first, last = int(asked[1]), min(int(asked[2] or len(payload)), len(payload) - 1)
            headers["Content-Range"] = f"bytes {first}-{last}/{len(payload)}"
            self._send_bytes(payload[first : last + 1], 206, content_type, headers, cache="no-cache")

        def _send_revalidated(self, body: str, content_type: str = "text/html; charset=utf-8") -> None:
            """The page and its modules, which a phone fetches over a slow pipe on every open.
            The browser keeps a copy and asks before each use whether it still holds. An
            unchanged file answers `304` with no body, and a changed one goes out whole, so a
            restart that changed a file is never served from the old copy."""
            self._send_file_revalidated(body.encode("utf-8"), content_type)

        def _send_file_revalidated(self, payload: bytes, content_type: str) -> None:
            tag = '"' + hashlib.sha256(payload).hexdigest()[:32] + '"'
            headers = {"ETag": tag}
            if tag in (one.strip() for one in self.headers.get("If-None-Match", "").split(",")):
                self.send_response(304)
                self.send_header("ETag", tag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            self._send_bytes(payload, 200, content_type, headers, cache="no-cache")

        def _send(self, body: str, status: int = 200, content_type: str = "text/html; charset=utf-8"):
            self._send_bytes(body.encode("utf-8"), status, content_type)

        def _send_busy(self, error: UploadBusy) -> None:
            """A body refused for room to be read. It is the answer a full queue gets, so
            a client treats both the same way: wait for the studio, then ask again."""
            self._send_json({"error": str(error), **refusal_fields(error)}, status=429)

        def _send_json(self, payload: dict, status: int = 200, headers: dict[str, str] | None = None) -> None:
            self._send_bytes(
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                status,
                "application/json; charset=utf-8",
                headers,
            )

        def _send_bytes(
            self,
            payload: bytes,
            status: int = 200,
            content_type: str = "application/octet-stream",
            headers: dict[str, str] | None = None,
            cache: str = "no-store",
        ):
            # A response can be large, so the write has no deadline. The socket goes back
            # to the read deadline afterwards, so an idle keep-alive connection ends
            # instead of holding a thread open for ever.
            body = payload
            encoding = None
            if compressible(content_type, len(payload)) and accepts_gzip(self.headers.get("Accept-Encoding", "")):
                # Content-Length names the compressed bytes: the client frames the answer
                # by that number, so a keep-alive connection reads the next request where
                # this one ends.
                body = gzip.compress(payload, COMPRESS_LEVEL)
                encoding = "gzip"
            self.connection.settimeout(None)
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                if encoding is not None:
                    self.send_header("Content-Encoding", encoding)
                # The studio serves files that change between restarts, and it sent no cache
                # header at all, so a browser was free to keep an old page.css or module and
                # show a form the server no longer had. Answers are not stored, except the
                # page's own files, which are kept only on the condition that they are
                # checked again before each use.
                self.send_header("Cache-Control", cache)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
            finally:
                self.connection.settimeout(REQUEST_READ_TIMEOUT_SECONDS)

    return StudioHandler
