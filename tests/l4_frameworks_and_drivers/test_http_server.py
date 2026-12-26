"""The HTTP routes: a form goes to the controller, the answer goes to the presenter."""

import base64
import gzip
import io
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from email.message import Message
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
from PIL import Image

from studio.l1_entities.errors import BackendBusy, Cancelled, GuideUnavailable, StudioError
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.lora import Lora
from studio.l1_entities.prompt_profile import PromptGuide
from studio.l1_entities.video_capabilities import VideoAdapter, VideoMode
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l3_interface_adapters.gateways.model_catalog.registry import build_memory_estimates
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway
from studio.l3_interface_adapters.gateways.stub.prompt_rewriter_gateway import StubPromptRewriterGateway
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities
from studio.l4_frameworks_and_drivers import http_server
from studio.l4_frameworks_and_drivers.config import Config
from studio.l4_frameworks_and_drivers.main import assemble_studio
from tests.support.fakes import FakeBackendGateway, FakeVideoBackendGateway, fake_video_capabilities


def fast(rewriter):
    """Set the stub's two clocks to zero on the instance, so a route answers at once."""
    rewriter.PREPARING_SECONDS = 0
    rewriter.WRITING_SLICE_SECONDS = 0
    return rewriter


class FakeVideoBackend(FakeVideoBackendGateway):
    def __init__(self):
        super().__init__("video-fake", "Fake video")
        self.failure = None
        self.result = None

    def run(self, job: VideoJob, progress=None, cancelled=None) -> VideoResult:
        self.jobs.append(job)
        if self.failure is not None:
            raise self.failure
        if progress:
            progress(4, 8, 1)
        if self.result is not None:
            return self.result
        return VideoResult(b"fake mp4 bytes", job.width, job.height, job.num_frames, job.frame_rate, job.seed)


@pytest.fixture
def served():
    """A real server on a free port over two fake backends, so a route runs for real.

    The stub's rewriter sleeps while it writes, so the fixture sets the stub's two
    clocks to zero. A route test reads status and body, and never the clock.
    """
    backends = {"fake": FakeBackendGateway(), "other": FakeBackendGateway("other", "Other")}
    rewriters = {name: fast(StubPromptRewriterGateway()) for name in backends}
    video_backend = FakeVideoBackend()
    other_video = FakeVideoBackendGateway("video-other", "Other video")
    studio = assemble_studio(
        backends,
        rewriters,
        "fake",
        ("fake", "other"),
        video_backends={"video-fake": video_backend, "video-other": other_video},
        default_video_id="video-fake",
        visible_video_ids=("video-fake", "video-other"),
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield studio, server, video_backend, other_video
    server.shutdown()
    server.server_close()


def call(server, path, body=None, method=None, **headers):
    """One request, answered as (status, content type, body)."""
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    request = urllib.request.Request(
        url, data=body, headers=headers, method=method or ("POST" if body is not None else "GET")
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.headers["Content-Type"], answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.headers["Content-Type"], error.read().decode()


def image_import_call(server, body, **headers):
    url = f"http://127.0.0.1:{server.server_address[1]}/image/normalize"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers["Content-Type"], response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers["Content-Type"], error.read()


def test_the_image_import_route_normalizes_image_bytes_without_an_operation(served):
    contents = io.BytesIO()
    Image.new("RGB", (32, 24), (200, 30, 20)).save(contents, format="PNG")

    status, content_type, output = image_import_call(served[1], contents.getvalue())

    assert (status, content_type) == (200, "image/jpeg")
    with Image.open(io.BytesIO(output)) as image:
        assert image.size == (32, 24)
        pixel = image.getpixel((16, 12))
        assert isinstance(pixel, tuple)
        assert all(abs(got - want) <= 4 for got, want in zip(pixel, (200, 30, 20), strict=True))
    assert json.loads(call(served[1], "/api/v1/state")[2])["active"] is None


def test_the_image_import_route_names_the_png_it_sends_for_a_transparent_picture(served):
    contents = io.BytesIO()
    Image.new("RGBA", (32, 24), (200, 30, 20, 128)).save(contents, format="PNG")

    status, content_type, output = image_import_call(served[1], contents.getvalue())

    assert (status, content_type) == (200, "image/png")
    with Image.open(io.BytesIO(output)) as image:
        assert image.getpixel((16, 12)) == (200, 30, 20, 128)


@pytest.mark.parametrize("length", ["0", "67108865", "invalid", "-1"])
def test_the_image_import_route_bounds_the_body_before_reading(served, length):
    status, content_type, body = image_import_call(served[1], b"", **{"Content-Length": length})

    assert status == 400 and content_type == "application/json; charset=utf-8"
    assert "64 MB" in json.loads(body)["error"]


def test_the_image_import_route_refuses_a_private_key(served):
    status, content_type, body = image_import_call(served[1], b"synthetic", **{"X-Studio-Private-Key": "test-key"})

    assert status == 400 and content_type == "application/json; charset=utf-8"
    assert "works only with POST /api/v1/operations" in json.loads(body)["error"]


def test_the_image_import_route_refuses_foreign_origins(served):
    status, content_type, body = image_import_call(served[1], b"synthetic", Origin="https://foreign.invalid")

    assert (status, content_type, body) == (403, "text/plain", b"forbidden")


def test_the_image_import_route_reports_decode_failure_without_echoing_bytes(served):
    status, content_type, body = image_import_call(served[1], b"synthetic invalid image")

    assert status == 400 and content_type == "application/json; charset=utf-8"
    assert json.loads(body) == {"error": "Could not read that image."}


def test_the_old_page_keeps_an_address_of_its_own(served):
    status, content_type, body = call(served[1], "/old")
    assert status == 200 and content_type == "text/html; charset=utf-8"
    assert "<title>Open Imagine</title>" in body
    assert '<input type="hidden" name="backend" value="fake">' in body
    studio, _ = json.JSONDecoder().raw_decode(body.split("const STUDIO = ", 1)[1])
    assert (studio["backend"]["id"], studio["backend"]["name"]) == ("fake", "Fake")


def test_every_response_forbids_a_stale_copy(served):
    """The page, its modules and its stylesheet are files that change with the tree, and they
    shipped with no cache header at all. A browser was then free to keep an old page.css across
    a restart and draw a form the server no longer had, which read as a fix that never landed.
    The page's own files may be kept, but only on the condition that they are checked first."""
    url = f"http://127.0.0.1:{served[1].server_address[1]}"
    for path in ("/", "/old", "/page/page.css", "/page/components/run-button.js"):
        with urllib.request.urlopen(url + path, timeout=30) as answer:
            assert answer.headers["Cache-Control"] == "no-cache", path
            assert answer.headers["ETag"], path
    with urllib.request.urlopen(url + "/progress", timeout=30) as answer:
        assert answer.headers["Cache-Control"] == "no-store"
        assert answer.headers["ETag"] is None


def test_an_unchanged_page_file_answers_not_modified(served):
    """A phone opens the page over a slow pipe. A file it already holds costs a short answer,
    not the whole file again, and a copy that no longer matches is sent whole."""
    url = f"http://127.0.0.1:{served[1].server_address[1]}/page/page.css"
    with urllib.request.urlopen(url, timeout=30) as answer:
        tag = answer.headers["ETag"]
        whole = answer.read()
    request = urllib.request.Request(url, headers={"If-None-Match": tag})
    with pytest.raises(urllib.error.HTTPError) as unchanged:
        urllib.request.urlopen(request, timeout=30)
    assert unchanged.value.code == 304
    assert unchanged.value.headers["ETag"] == tag
    assert unchanged.value.read() == b""
    request = urllib.request.Request(url, headers={"If-None-Match": '"stale"'})
    with urllib.request.urlopen(request, timeout=30) as answer:
        assert answer.status == 200 and answer.read() == whole


def test_the_root_route_keeps_the_selected_workspace_in_the_url(served):
    status, content_type, body = call(served[1], "/old?workspace=video")

    assert status == 200 and content_type == "text/html; charset=utf-8"
    assert '"video": {"backend": {"id": "video-fake"' in body


def test_the_progress_route_hands_back_the_next_poll(served):
    """The poller clocks itself: every progress answer carries the request that asks again."""
    status, _, body = call(served[1], "/progress")
    assert status == 200 and 'hx-get="/progress" hx-trigger="load delay:800ms"' in body


def test_the_video_progress_route_returns_json(served):
    status, content_type, body = call(served[1], "/video/progress")

    assert status == 200 and content_type == "application/json"
    assert json.loads(body) == {
        "running": False,
        "stage": "",
        "step": 0,
        "total": 0,
        "phase": 0,
        "kind": "",
        "stopping": False,
        "request_id": None,
    }


def test_a_get_to_an_unknown_path_is_a_plain_not_found(served):
    status, content_type, body = call(served[1], "/nope")
    assert (status, content_type, body) == (404, "text/plain", "not found")


def test_a_page_script_is_served_from_the_page_directory(served, tmp_path, monkeypatch):
    """The page loads its modules through this route, so it hands back the file's
    own bytes with the type a browser runs as code. The modules live in
    subdirectories of their own, so a name keeps its path."""
    root = tmp_path / "web"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "state.js").write_text("export const one = 1;\n", encoding="utf-8")
    monkeypatch.setattr(http_server, "WEB", root)
    status, content_type, body = call(served[1], "/page/lib/state.js")
    assert (status, content_type, body) == (200, "text/javascript; charset=utf-8", "export const one = 1;\n")


def test_the_page_stylesheet_is_served_from_the_page_directory(served):
    """The page holds no CSS of its own, so this one fetch is the whole of how it
    looks. The stylesheet's own type, and many rules inside it, or the page is bare."""
    status, content_type, body = call(served[1], "/page/page.css")
    assert (status, content_type) == (200, "text/css; charset=utf-8")
    assert body.count("{") > 100


def test_a_traversal_out_of_the_page_directory_is_refused(served, tmp_path, monkeypatch):
    """A name is not a path. `..` resolves above the directory the route serves
    from, and a stylesheet that lives there must not go out."""
    root = tmp_path / "web"
    root.mkdir()
    (tmp_path / "outside.css").write_text("body { color: red; }\n", encoding="utf-8")
    monkeypatch.setattr(http_server, "WEB", root)
    assert call(served[1], "/page/../outside.css") == (404, "text/plain", "not found")


def test_the_page_directory_does_not_hand_out_its_own_documents(served):
    """PAGE-REFACTOR.md sits beside the assets. It is the design for the page, and
    the browser never loads it."""
    assert call(served[1], "/page/PAGE-REFACTOR.md") == (404, "text/plain", "not found")


def test_the_root_route_serves_the_page(served):
    status, content_type, body = call(served[1], "/")
    assert (status, content_type) == (200, "text/html; charset=utf-8")
    assert 'src="app.js"' in body
    assert call(served[1], "/app.js")[:2] == (200, "text/javascript; charset=utf-8")


def test_a_page_that_opens_many_files_at_once_loses_none():
    """A browser opens six connections at once. The waiting line of Python's server holds five,
    and the system resets the rest: a page then misses a file and stays blank."""
    server = http_server.StudioHTTPServer(("127.0.0.1", 0), http_server.BaseHTTPRequestHandler)
    waiting = []
    try:
        for _ in range(48):
            waiting.append(socket.create_connection(("127.0.0.1", server.server_port), timeout=2))
    finally:
        for connection in waiting:
            connection.close()
        server.server_close()
    assert len(waiting) == 48


@pytest.mark.parametrize("path", ["/film/", "/film"])
def test_a_folder_of_the_page_answers_with_its_own_page(served, path):
    """The film editor lives in a folder, and `/film/` said "not found"."""
    status, content_type, body = call(served[1], path)
    assert (status, content_type) == (200, "text/html; charset=utf-8")
    assert 'src="film/editor.js"' in body


def test_every_file_of_the_page_has_a_type_the_route_knows():
    """A file with an unknown type answers 404, and the page then misses it in silence."""
    files = [path for path in (http_server.WEB / "app").rglob("*") if path.is_file()]
    assert len(files) > 100
    assert [str(path) for path in files if path.suffix not in http_server.APP_ASSETS] == []


def test_an_unchanged_file_of_the_page_answers_not_modified(served):
    url = f"http://127.0.0.1:{served[1].server_address[1]}/logo.svg"
    with urllib.request.urlopen(url, timeout=30) as answer:
        assert answer.headers["Content-Type"] == "image/svg+xml"
        tag = answer.headers["ETag"]
    with pytest.raises(urllib.error.HTTPError) as unchanged:
        urllib.request.urlopen(urllib.request.Request(url, headers={"If-None-Match": tag}), timeout=30)
    assert unchanged.value.code == 304


@pytest.mark.parametrize(
    ("asked", "status", "content_range"),
    [
        (None, 200, None),
        ("bytes=0-1", 206, "bytes 0-1/{size}"),
        ("bytes=5-", 206, "bytes 5-{last}/{size}"),
        ("bytes=999999999-", 200, None),
        ("bytes=-5", 200, None),
    ],
)
def test_a_sound_of_the_page_goes_out_in_the_part_that_was_asked_for(served, asked, status, content_range):
    """Safari plays a sound or a clip only from a server that answers a range."""
    whole = (http_server.WEB / "app" / "examples" / "voice.m4a").read_bytes()
    url = f"http://127.0.0.1:{served[1].server_address[1]}/examples/voice.m4a"
    request = urllib.request.Request(url, headers={"Range": asked} if asked else {})
    with urllib.request.urlopen(request, timeout=30) as answer:
        body = answer.read()
        assert answer.status == status
        assert answer.headers["Content-Type"] == "audio/mp4"
        expected = content_range and content_range.format(size=len(whole), last=len(whole) - 1)
        assert answer.headers["Content-Range"] == expected
    assert body == {"bytes=0-1": whole[:2], "bytes=5-": whole[5:]}.get(asked or "", whole)


@pytest.mark.parametrize("name", ["../page.css", "%2e%2e/page.css", "absent.js", "examples", "secret.py"])
def test_the_page_hands_out_nothing_else(served, tmp_path, monkeypatch, name):
    root = tmp_path / "web"
    (root / "app" / "examples").mkdir(parents=True)
    (root / "page.css").write_text("body {}\n", encoding="utf-8")
    (root / "app" / "secret.py").write_text("key = 1\n", encoding="utf-8")
    monkeypatch.setattr(http_server, "WEB", root)
    assert call(served[1], f"/{name}") == (404, "text/plain", "not found")


def test_a_page_asset_that_is_not_there_is_a_plain_not_found(served):
    assert call(served[1], "/page/absent.css") == (404, "text/plain", "not found")


@pytest.mark.parametrize(
    ("header", "accepted"),
    [
        ("gzip, deflate, br", True),
        ("gzip;q=0", False),
        ("br", False),
        ("", False),
        ("deflate, gzip;q=0.5", True),
        ("gzip;q=words", True),
    ],
)
def test_a_client_that_asks_for_gzip_is_read_from_its_header(header, accepted):
    assert http_server.accepts_gzip(header) is accepted


@pytest.mark.parametrize(
    ("content_type", "size", "wanted"),
    [
        ("text/css; charset=utf-8", 4096, True),
        ("application/json; charset=utf-8", 4096, True),
        ("image/png", 4096, False),
        ("video/mp4", 4096, False),
        ("text/css; charset=utf-8", 10, False),
        ("text/css; charset=utf-8", 5 * 1024 * 1024, False),
    ],
)
def test_only_text_of_a_useful_size_is_worth_compressing(content_type, size, wanted):
    assert http_server.compressible(content_type, size) is wanted


def test_a_text_answer_goes_out_compressed_when_the_client_asks(served):
    """The page is 1.4 MB of text and a slow link carries 58 KB a second. Content-Length
    must name the compressed bytes, or a keep-alive client reads the next answer where
    this one ends."""
    url = f"http://127.0.0.1:{served[1].server_address[1]}/page/page.css"
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})

    with urllib.request.urlopen(request, timeout=30) as answer:
        body = answer.read()
        assert answer.headers["Content-Encoding"] == "gzip"
        assert int(answer.headers["Content-Length"]) == len(body)
        assert gzip.decompress(body) == (http_server.WEB / "page.css").read_bytes()


def test_a_small_answer_is_not_compressed_even_when_the_client_asks(served):
    url = f"http://127.0.0.1:{served[1].server_address[1]}/video/progress"
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})

    with urllib.request.urlopen(request, timeout=30) as answer:
        assert answer.headers["Content-Encoding"] is None


def test_a_picture_is_not_compressed_even_when_the_client_asks(served):
    contents = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 20, 30)).save(contents, format="PNG")
    url = f"http://127.0.0.1:{served[1].server_address[1]}/image/normalize"
    request = urllib.request.Request(url, data=contents.getvalue(), headers={"Accept-Encoding": "gzip"}, method="POST")

    with urllib.request.urlopen(request, timeout=30) as answer:
        assert answer.headers["Content-Type"] == "image/jpeg"
        assert answer.headers["Content-Encoding"] is None


def video_request(**updates):
    payload = {
        "prompt": "A kite rises",
        "width": 960,
        "height": 544,
        "num_frames": 145,
        "frame_rate": 24,
        "seed": 42,
        "request_id": "run-a",
        "references": [],
    }
    payload.update(updates)
    return json.dumps(payload).encode()


def post_video(server, body):
    return call(server, "/video/generate", body, **{"Content-Type": "application/json"})


def post_video_cancel(server, request_id):
    body = json.dumps({"request_id": request_id}).encode()
    return call(server, "/video/cancel", body, **{"Content-Type": "application/json"})


def post_video_with_length(server, body, length):
    url = f"http://127.0.0.1:{server.server_address[1]}/video/generate"
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Content-Length": str(length)},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.headers["Content-Type"], answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.headers["Content-Type"], error.read().decode()


def test_video_route_returns_mp4_bytes_from_the_backend(served):
    url = f"http://127.0.0.1:{served[1].server_address[1]}/video/generate"
    request = urllib.request.Request(
        url,
        data=video_request(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        status, content_type, body = answer.status, answer.headers["Content-Type"], answer.read().decode()
        seed = answer.headers.get("X-Studio-Seed")
        completed_at = float(answer.headers["X-Studio-Completed"])

    assert (status, content_type, body) == (200, "video/mp4", "fake mp4 bytes")
    assert seed == "42"
    assert served[2].jobs[0].prompt == "A kite rises"
    _, _, state = call(served[1], "/api/v1/state")
    assert completed_at == json.loads(state)["operations"][0]["finished_at"]


def test_video_route_returns_cancellation_as_a_successful_result(served):
    served[2].failure = Cancelled("video generation was cancelled")

    status, content_type, body = post_video(served[1], video_request())

    assert status == 200 and content_type == "application/json; charset=utf-8"
    assert json.loads(body) == {"cancelled": True}


def test_video_cancel_only_stops_the_matching_request(served):
    entered = threading.Event()
    waiting = threading.Event()
    result = []

    def wait_for_cancel(job, progress=None, cancelled=None):
        assert cancelled is not None
        entered.set()
        while not cancelled():
            waiting.wait(0.01)
        raise Cancelled("video generation was cancelled")

    served[2].run = wait_for_cancel
    worker = threading.Thread(target=lambda: result.append(post_video(served[1], video_request(request_id="run-a"))))
    worker.start()
    assert entered.wait(5)

    progress = json.loads(call(served[1], "/video/progress")[2])
    wrong_request = post_video_cancel(served[1], "run-b")
    legacy_cancel = call(served[1], "/cancel", b"")
    progress_after_legacy_cancel = json.loads(call(served[1], "/video/progress")[2])
    matching_request = post_video_cancel(served[1], "run-a")
    worker.join(timeout=5)
    inactive_request = post_video_cancel(served[1], "run-a")

    assert progress["request_id"] == "run-a"
    assert wrong_request[0] == 409
    assert legacy_cancel[0] == 204
    assert progress_after_legacy_cancel["running"] is True
    assert progress_after_legacy_cancel["stopping"] is False
    assert matching_request[0] == 204
    assert not worker.is_alive()
    assert result[0][0] == 200 and json.loads(result[0][2]) == {"cancelled": True}
    assert inactive_request[0] == 409


def test_video_cancel_rejects_a_request_without_an_id(served):
    response = call(served[1], "/video/cancel", b"{}", **{"Content-Type": "application/json"})

    assert response[0] == 400
    assert "request_id" in json.loads(response[2])["error"]


def test_video_stub_route_returns_metadata_only(served):
    served[2].result = VideoResult(None, 768, 768, 145, 24, None, stub=True)

    status, content_type, body = post_video(served[1], video_request(width=768, height=768, seed=None))

    assert status == 200 and content_type == "application/json; charset=utf-8"
    assert json.loads(body) == {
        "stub": True,
        "width": 768,
        "height": 768,
        "num_frames": 145,
        "frame_rate": 24,
        "duration": round(145 / 24, 4),
        "seed": None,
        "loras": [],
        "lora_skips": [],
    }


def test_video_route_rejects_invalid_json_and_wrong_content_type(served):
    invalid_json = call(served[1], "/video/generate", b"not json", **{"Content-Type": "application/json"})
    wrong_type = call(served[1], "/video/generate", b"{}", **{"Content-Type": "text/plain"})

    assert invalid_json[0] == 400
    assert json.loads(invalid_json[2])["error"] == "The request must contain valid JSON"
    assert wrong_type[0] == 400
    assert "application/json" in json.loads(wrong_type[2])["error"]


@pytest.mark.parametrize(
    ("body", "headers", "length", "message"),
    [
        (
            b"",
            {"Content-Type": "application/json"},
            None,
            f"between 1 byte and {http_server.MAX_VIDEO_REQUEST_MEGABYTES} MB",
        ),
        (b"\xff", {"Content-Type": "application/json"}, None, "valid JSON"),
        (b"[]", {"Content-Type": "application/json"}, None, "JSON object"),
        (b"{}", {}, None, "application/json"),
    ],
)
def test_video_route_rejects_invalid_request_shapes(served, body, headers, length, message):
    if length is None:
        response = call(served[1], "/video/generate", body, **headers)
    else:
        response = post_video_with_length(served[1], body, length)

    assert response[0] == 400 and message in json.loads(response[2])["error"]


def test_video_route_rejects_an_oversized_body_before_reading_it(served):
    response = post_video_with_length(served[1], b"x", http_server.MAX_VIDEO_REQUEST_BYTES + 1)

    assert response[0] == 400
    assert f"between 1 byte and {http_server.MAX_VIDEO_REQUEST_MEGABYTES} MB" in json.loads(response[2])["error"]


def test_the_body_cap_clears_the_largest_clip_at_base64_cost():
    """A clip crosses as base64 inside JSON: four bytes for every three. A cap sized to the
    clip itself refuses a clip the validator would accept."""
    encoded = (http_server.MAX_CLIP_BYTES + 2) // 3 * 4

    assert encoded <= http_server.MAX_VIDEO_REQUEST_BYTES


def test_a_body_above_the_old_64_mb_cap_reaches_the_controller(served):
    """This body used to be refused by the reader before anything looked inside it."""
    payload = {**json.loads(video_request()), "prompt": "x" * (70 * 1024 * 1024)}
    body = json.dumps(payload).encode()

    status, _, answer = call(served[1], "/api/v1/videos/generate", body, **{"Content-Type": "application/json"})

    assert "between 1 byte and" not in answer
    assert status in (200, 201), answer[:200]


@pytest.mark.parametrize(
    ("video_body", "message"),
    [
        (video_request(prompt=" "), "A video prompt is required."),
        (
            video_request(references=[{"name": "broken", "image": "bad", "frame_index": 0, "strength": 1}]),
            "Could not read that video reference image.",
        ),
    ],
)
def test_video_route_returns_controller_errors_as_bad_requests(served, video_body, message):
    response = post_video(served[1], video_body)

    assert response[0] == 400 and json.loads(response[2])["error"] == message


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (BackendBusy("The model is busy"), 409),
        (StudioError("local weights are missing"), 503),
        (RuntimeError("pipeline failed"), 500),
    ],
)
def test_video_route_reports_pipeline_errors_as_json(served, failure, status):
    served[2].failure = failure

    response = post_video(served[1], video_request())

    assert response[0] == status and json.loads(response[2])["error"]


def test_video_route_rejects_a_video_result_without_mp4_bytes(served):
    served[2].result = VideoResult(None, 960, 544, 145, 24, None)

    response = post_video(served[1], video_request(seed=None))

    assert response[0] == 500
    assert json.loads(response[2])["error"] == "The video backend returned no MP4 file."


def test_video_model_route_changes_only_the_video_selection(served):
    status, _, body = call(served[1], "/video/backend", b"backend=video-other")
    page_status, _, page = call(served[1], "/old")

    assert status == 200 and body == ""
    assert page_status == 200 and '"id": "video-other"' in page
    assert served[0].catalog.active_id() == "fake"
    assert served[0].video_catalog.active_id() == "video-other"
    assert served[3].jobs == []


def test_workspace_route_releases_the_resident_model(served):
    image_status, _, _ = call(served[1], "/generate", b"prompt=a cat&steps=1")
    release_status, _, release_body = call(served[1], "/workspace", b"workspace=video")

    assert image_status == 200 and release_status == 200 and release_body == ""
    assert served[0].residency.active_id() is None
    assert served[0].catalog.get("fake")._backend.events == ["release"]


def test_video_route_is_unavailable_without_a_video_backend():
    backends = {"fake": FakeBackendGateway()}
    rewriters = {"fake": fast(StubPromptRewriterGateway())}
    studio = assemble_studio(backends, rewriters, "fake", ("fake",))
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        response = post_video(server, video_request())
        cancel_response = post_video_cancel(server, "run-a")
    finally:
        server.shutdown()
        server.server_close()

    assert response[0] == 503
    assert json.loads(response[2])["error"] == "Video generation is not configured."
    assert cancel_response[0] == 503
    assert json.loads(cancel_response[2])["error"] == "Video generation is not configured."


def test_video_model_switch_is_unavailable_without_a_video_backend():
    backends = {"fake": FakeBackendGateway()}
    rewriters = {"fake": fast(StubPromptRewriterGateway())}
    studio = assemble_studio(backends, rewriters, "fake", ("fake",))
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        response = call(server, "/video/backend", b"backend=ltx25")
    finally:
        server.shutdown()
        server.server_close()

    assert response[0] == 503
    assert json.loads(response[2])["error"] == "Video generation is not configured."


def test_a_generate_route_answers_with_the_image_fragment(served):
    status, _, body = call(served[1], "/generate", b"prompt=a cat&steps=3&seed=7")
    assert status == 200 and base64.b64encode(b"png").decode() in body and 'data-mode="generate"' in body


def test_a_form_the_engine_refuses_arrives_as_one_error_line(served):
    """A bad form value is the page's fault, not the server's, so it answers 200
    with a fragment the page can show."""
    status, _, body = call(served[1], "/generate", b"prompt=a cat&count=two")
    assert status == 200 and body == '<div class="err" data-form="1">count must be a whole number</div>'


def test_the_cancel_route_answers_with_no_content(served):
    assert call(served[1], "/cancel", b"")[:2] == (204, "text/plain")


def test_the_rewrite_state_route_answers_the_three_fields_the_page_reads(served):
    """The page polls this while a rewrite is in flight, so it is JSON and not a
    fragment. With nothing in flight it reports the idle state."""
    status, content_type, body = call(served[1], "/rewrite/state")
    assert status == 200 and content_type == "application/json"
    assert json.loads(body) == {"running": False, "stage": "idle", "stopping": False}


def test_the_rewrite_cancel_route_answers_with_no_content(served):
    """The stop is a flag the rewriter reads, so the route reports nothing back."""
    assert call(served[1], "/rewrite/cancel", b"") == (204, "text/plain", "")


def test_the_backend_route_switches_the_page_to_the_other_backend(served):
    status, _, body = call(served[1], "/backend", b"backend=other")
    assert (status, body) == (200, "")
    body = call(served[1], "/old")[2]
    assert "<title>Open Imagine</title>" in body
    assert '<input type="hidden" name="backend" value="other">' in body
    studio, _ = json.JSONDecoder().raw_decode(body.split("const STUDIO = ", 1)[1])
    assert (studio["backend"]["id"], studio["backend"]["name"]) == ("other", "Other")


def test_the_rewrite_route_answers_as_json(served):
    """The page reads this one into the prompt box, so it is data and not a fragment."""
    status, content_type, body = call(served[1], "/rewrite", b"prompt=a cat&mode=generate")
    assert status == 200 and content_type == "application/json"
    assert json.loads(body) == {
        "prompt": "a cat A longer version of it, written for the stub.",
        "size": None,
        "elapsed": 0.0,
    }


def test_a_failed_rewrite_is_json_too(served):
    """The other routes send HTML. This one has to send JSON even when it fails,
    or the page would read an error fragment as a prompt."""
    status, content_type, body = call(served[1], "/rewrite", b"prompt=&mode=generate")
    assert status == 200 and content_type == "application/json"
    assert json.loads(body)["error"] == "InvalidJob: Write something to rewrite first."


def test_a_coded_rewrite_refusal_carries_its_code_in_the_json(served, monkeypatch):
    """The rewrite route answers in JSON, so its refusal carries the code the other routes send."""
    from studio.l3_interface_adapters.controllers.form_controller import FormController

    def refuse(self, form):
        raise StudioError("prompt must be a string", "setting.string", setting="prompt")

    monkeypatch.setattr(FormController, "rewrite", refuse)
    status, content_type, body = call(served[1], "/rewrite", b"prompt=a pear&mode=generate")
    assert (status, content_type) == (200, "application/json")
    assert json.loads(body) == {
        "error": "StudioError: prompt must be a string",
        "error_code": "setting.string",
        "error_values": {"setting": "prompt"},
    }


def test_a_post_to_an_unknown_path_is_a_plain_not_found(served):
    assert call(served[1], "/nope", b"") == (404, "text/plain", "not found")


def test_a_post_from_another_site_is_refused(served):
    """Any page open in the browser can post here, so the Origin and the Host
    both have to name this server."""
    server = served[1]
    own = f"http://127.0.0.1:{server.server_address[1]}"
    assert call(server, "/cancel", b"", Origin=own)[0] == 204
    assert call(server, "/cancel", b"")[0] == 204  # no Origin: not a browser page
    assert call(server, "/cancel", b"", Origin="http://evil.example")[0] == 403
    assert call(server, "/cancel", b"", Host=f"evil.example:{server.server_address[1]}")[0] == 403


def from_this_page(studio, address, host):
    """The handler's own check, against a server address I choose.

    A ThreadingHTTPServer always has a (host, port) address, so the branches for
    another shape are reached with a stand-in instead of a socket.
    """
    headers = Message()
    headers["Host"] = host
    local_address = "::1" if address[0] == "::" else "192.168.1.4"
    handler = SimpleNamespace(
        headers=headers,
        server=SimpleNamespace(server_address=address),
        connection=SimpleNamespace(getsockname=lambda: (local_address, 8765)),
    )
    return studio.handler._from_this_page(handler)


def test_a_server_on_every_address_accepts_the_local_socket_host(served):
    """A wildcard listener accepts the address that received the connection."""
    assert from_this_page(served[0], ("0.0.0.0", 8765), "192.168.1.4:8765") is True
    assert from_this_page(served[0], ("::", 8765), "[::1]:8765") is True


def test_a_server_with_no_tcp_address_refuses_the_post(served):
    """A unix socket server has no host and port to compare, so nothing proves
    the POST came from this page."""
    assert from_this_page(served[0], "/tmp/studio.sock", "localhost:8765") is False


def test_only_the_bound_names_accept_the_post(served):
    """With DNS rebinding a foreign page reaches this port while its own host
    name sits in the Host header, so that name has to fail the check."""
    port = served[1].server_address[1]
    assert from_this_page(served[0], ("127.0.0.1", port), f"127.0.0.1:{port}") is True
    assert from_this_page(served[0], ("127.0.0.1", port), f"localhost:{port}") is True
    assert from_this_page(served[0], ("127.0.0.1", port), f"evil.example:{port}") is False


def test_an_allowed_origin_posts_through_a_proxy():
    """Tailscale serve gives the page an https origin and a host name that this
    server did not bind, so only an origin named at the start lets it post."""
    proxy = "https://my-mac.example.ts.net:8765"
    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None), allowed_origins=(proxy,)))

    def posts(origin, host="my-mac.example.ts.net:8765"):
        headers = Message()
        headers["Host"] = host
        if origin is not None:
            headers["Origin"] = origin
        request = SimpleNamespace(headers=headers, server=SimpleNamespace(server_address=("127.0.0.1", 8765)))
        return handler._from_this_page(request)

    assert posts(proxy) is True
    assert posts("http://my-mac.example.ts.net:8765") is False  # the host is not one this server bound
    assert posts("https://evil.example") is False
    # The list opens the Origin check only: the proxy's host name alone proves nothing.
    assert posts(None) is False
    # The page on the bound address keeps the rule it had before the list.
    assert posts("http://127.0.0.1:8765", host="127.0.0.1:8765") is True


# ---- The JSON API -----------------------------------------------------------
# The routes the page does not use. They ride the same controller, so these
# tests check the transport and the document, not a second set of rules.
def post_json(server, path, payload=None):
    body = json.dumps(payload if payload is not None else {}).encode()
    return call(server, path, body, **{"Content-Type": "application/json"})


def test_the_studio_route_names_the_models_and_their_modes(served):
    status, content_type, body = call(served[1], "/api/v1/studio")
    document = json.loads(body)

    assert status == 200 and content_type == "application/json; charset=utf-8"
    assert document["image"]["active"] == "fake"
    assert [mode["id"] for mode in document["image"]["capabilities"]["modes"]] == ["generate", "edit"]
    assert document["video"]["active"] == "video-fake"


def test_the_image_route_answers_every_image_of_the_batch_as_json(served):
    status, content_type, body = post_json(
        served[1],
        "/api/v1/images/generate",
        {"prompt": "a pear", "count": 2, "seed": 4},
    )
    document = json.loads(body)

    assert status == 200 and content_type == "application/json; charset=utf-8"
    assert [image["seed"] for image in document["images"]] == [4, 5]
    assert base64.b64decode(document["images"][0]["png_base64"]) == b"png"
    assert document["images"][0]["prompt"] == "a pear"


def test_the_edit_route_needs_a_reference(served):
    status, _, body = post_json(served[1], "/api/v1/images/edit", {"prompt": "make it blue"})

    assert status == 400
    assert "reference" in json.loads(body)["error"]


def test_the_image_rewrite_route_answers_the_longer_words(served):
    status, _, body = post_json(served[1], "/api/v1/images/rewrite", {"prompt": "a pear"})

    assert status == 200
    assert json.loads(body)["prompt"]


def test_the_video_rewrite_route_is_the_video_workspace_of_the_same_rewriter(served):
    status, _, body = post_json(served[1], "/api/v1/videos/rewrite", {"prompt": "a clip"})

    assert status == 200
    assert json.loads(body)["prompt"]


def test_the_progress_route_reads_the_run_in_flight(served):
    status, _, body = call(served[1], "/api/v1/progress")

    assert status == 200
    assert json.loads(body)["running"] is False


def test_the_cancel_routes_answer_no_content(served):
    assert post_json(served[1], "/api/v1/images/cancel")[0] == 204
    assert post_json(served[1], "/api/v1/rewrite/cancel")[0] == 204


def test_the_video_generate_route_returns_the_mp4(served):
    url = f"http://127.0.0.1:{served[1].server_address[1]}/api/v1/videos/generate"
    request = urllib.request.Request(
        url,
        data=video_request(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        assert answer.status == 200
        assert answer.headers["Content-Type"] == "video/mp4"
        assert answer.headers["X-Studio-Seed"] == "42"
        assert answer.read() == b"fake mp4 bytes"
        assert "X-Studio-Loras" not in answer.headers  # a clip with no LoRA names none


def test_the_mp4_names_the_loras_it_ran_with(served):
    """The header carries the job's picks at the strength each got, whatever the gateway
    returned: a pick that names no strength records the LoRA's own."""
    served[2]._capabilities = replace(
        fake_video_capabilities(), loras=(Lora("mono", "Mono", strength=0.6),), max_loras=1
    )
    url = f"http://127.0.0.1:{served[1].server_address[1]}/api/v1/videos/generate"
    request = urllib.request.Request(
        url, data=video_request(loras=[{"id": "mono"}]), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        assert json.loads(answer.headers["X-Studio-Loras"]) == [{"id": "mono", "strength": 0.6}]


def test_the_video_routes_fix_the_mode_they_name(served):
    """Both routes carry the same body. The generate route runs it, and the edit route
    reads the same body as an edit and asks for the clip the mode needs."""
    served[2]._capabilities = replace(
        fake_video_capabilities(),
        modes=(VideoMode("generate", "Generate"), VideoMode("edit", "Edit", needs_clip=True)),
        adapters=(VideoAdapter(id="day", label="Day", hint="", mode="edit", file="a.safetensors"),),
    )

    status, _, _ = post_json(served[1], "/api/v1/videos/generate", json.loads(video_request()))
    assert status == 200
    edit_status, _, edit_body = post_json(served[1], "/api/v1/videos/edit", json.loads(video_request()))

    # Only an edit asks for an adapter, so the message is the proof the mode was read.
    assert edit_status == 400
    assert json.loads(edit_body)["error"] == "adapter must be one of day"


def test_a_video_stop_without_a_request_id_is_a_bad_request(served):
    status, _, body = post_json(served[1], "/api/v1/videos/cancel", {})

    assert status == 400
    assert "no video render" in json.loads(body)["error"].lower()


def test_an_unknown_api_route_is_a_json_not_found(served):
    status, content_type, body = call(served[1], "/api/v1/nothing")

    assert status == 404 and content_type == "application/json; charset=utf-8"
    assert json.loads(body) == {"error": "not found"}


def test_api_docs_renders_the_existing_spec_and_keeps_a_raw_link(served):
    status, content_type, body = call(served[1], "/api/docs")

    assert status == 200
    assert content_type == "text/html; charset=utf-8"
    assert 'id="swagger-ui"' in body
    assert 'url: "/api/v1/openapi.json"' in body
    assert 'href="/api/v1/openapi.json"' in body
    assert "validatorUrl: null" in body
    assert "filter: true" in body


def test_every_documented_path_is_a_route_this_server_serves(served):
    """The spec is written by hand, so this walks it: a path the document names and
    the server does not serve would be a promise the API does not keep."""
    _, _, body = call(served[1], "/api/v1/openapi.json")
    document = json.loads(body)

    assert document["openapi"].startswith("3.")
    post_json(served[1], "/api/v1/images/generate", {"prompt": "pear"})
    _, _, state = call(served[1], "/api/v1/state")
    operation_id = json.loads(state)["operations"][0]["id"]
    for path, operations in document["paths"].items():
        backend_id = "fake" if "/images/" in path else "video-fake"
        path = path.replace("{id}", backend_id if "/backends/" in path else operation_id)
        for method in operations:
            if method == "post":
                status, _, _ = post_json(served[1], path)
            else:
                status, _, _ = call(served[1], path, method=method.upper())
            assert status != 404, f"{method.upper()} {path} is documented but not served"


def test_the_api_reports_a_busy_gpu_as_conflict(served):
    served[0].catalog.get("fake")._backend.fail_with = BackendBusy("The model is busy")

    status, _, body = post_json(served[1], "/api/v1/images/generate", {"prompt": "a pear"})

    assert status == 409
    assert "error" in json.loads(body)


def test_the_api_reports_a_pipeline_error_as_unavailable(served):
    served[0].video_catalog.get("video-fake").failure = StudioError("the engine is missing")

    status, _, body = post_json(served[1], "/api/v1/videos/generate", json.loads(video_request()))

    assert status == 503
    assert json.loads(body)["error"] == "the engine is missing"


def test_the_api_reports_an_unexpected_error_as_a_server_error(served, caplog):
    served[0].video_catalog.get("video-fake").failure = ValueError("boom")

    with caplog.at_level(logging.ERROR, logger="studio.http"):
        status, _, body = post_json(served[1], "/api/v1/videos/generate", json.loads(video_request()))

    assert status == 500
    # The caller gets a sentence that names no internals, and this machine keeps the cause.
    assert json.loads(body)["error"] == "The studio hit an unexpected error. Its log names the cause."
    assert "boom" not in body
    assert "boom" in caplog.text


def test_an_unknown_api_post_is_a_json_not_found(served):
    status, _, body = post_json(served[1], "/api/v1/nothing", {})

    assert status == 404
    assert json.loads(body) == {"error": "not found"}


def test_the_api_reports_a_stopped_run_as_conflict(served):
    served[0].catalog.get("fake")._backend.fail_with = Cancelled("stopped at step 2")

    status, _, body = post_json(served[1], "/api/v1/images/generate", {"prompt": "a pear"})

    assert status == 409
    assert json.loads(body) == {"error": "Cancelled"}


def test_the_api_reports_an_unexpected_image_error_as_a_server_error(served):
    served[0].catalog.get("fake")._backend.fail_with = ValueError("boom")

    status, _, body = post_json(served[1], "/api/v1/images/generate", {"prompt": "a pear"})

    assert status == 500
    assert json.loads(body)["error"] == "The studio hit an unexpected error. Its log names the cause."
    assert "boom" not in body


def test_a_shared_route_keeps_an_unexpected_cause_out_of_the_body(served, monkeypatch, caplog):
    """The page routes that answer through the shared path hide the cause the same way."""
    from unittest.mock import Mock

    monkeypatch.setattr(served[0].operations, "active", Mock(side_effect=ValueError("boom")))

    with caplog.at_level(logging.ERROR, logger="studio.http"):
        status, _, body = call(served[1], "/progress")

    assert status == 500
    assert json.loads(body)["error"] == "The studio hit an unexpected error. Its log names the cause."
    assert "boom" not in body
    assert "boom" in caplog.text


def test_a_server_built_without_the_api_says_so_on_both_methods():
    """`make_handler` can be built without the JSON adapter, and then the API routes
    answer with the reason instead of failing somewhere deeper."""
    handler = http_server.make_handler(cast(Any, None), cast(Any, None))
    answers = []

    class Stub(handler):  # ty: ignore[unsupported-base]
        def __init__(self):
            pass

        def _send_json(self, payload, status=200):
            answers.append((payload, status))

    Stub()._api_get("/api/v1/studio")
    Stub()._api_post("/api/v1/images/generate")

    assert answers == [({"error": "The JSON API is not configured."}, 503)] * 2


def test_the_api_video_route_needs_no_request_id(served):
    """A caller that does not want to stop the render should not have to name it."""
    body = json.loads(video_request())
    body.pop("request_id", None)

    status, _, _ = post_json(served[1], "/api/v1/videos/generate", body)

    assert status == 200
    assert served[2].jobs[-1].prompt == "A kite rises"


def test_async_operations_return_shared_results_and_client_identity(served):
    import time

    server = served[1]
    status, _, body = post_json(
        server, "/api/v1/operations", {"kind": "image", "prompt": "pear", "seed": 12, "client_id": "client"}
    )
    assert status == 202
    operation = json.loads(body)
    for _ in range(100):
        status, _, body = call(server, "/api/v1/operations/" + operation["id"])
        if json.loads(body)["status"] == "succeeded":
            break
        time.sleep(0.01)
    assert json.loads(body)["client_id"] == "client"
    status, _, body = call(server, "/api/v1/state")
    state = json.loads(body)
    assert status == 200 and state["active"] is None
    assert state["operations"][0]["id"] == operation["id"]
    result = state["operations"][0]["result_url"]
    status, _, body = call(server, result)
    assert status == 200 and json.loads(body)["images"][0]["seed"] == 12
    assert call(server, "/api/v1/operations/missing")[0] == 404
    assert call(server, "/api/v1/operations/missing/result")[0] == 404
    assert post_json(server, "/api/v1/operations/" + operation["id"] + "/cancel")[0] == 409
    assert post_json(server, "/api/v1/operations/missing/cancel")[0] == 404
    assert post_json(server, "/api/v1/operations", {"kind": "invalid"})[0] == 400


def test_async_operations_hold_the_slot_and_target_cancel(served):
    import time

    server = served[1]
    entered, released = threading.Event(), threading.Event()
    backend = served[2]
    original = backend.run

    def run(job, progress=None, cancelled=None):
        entered.set()
        released.wait(5)
        assert cancelled is not None
        if cancelled():
            raise Cancelled("stopped")
        return original(job, progress, cancelled)

    backend.run = run
    payload = {**json.loads(video_request()), "kind": "video"}
    status, _, body = post_json(server, "/api/v1/operations", payload)
    assert status == 202
    operation = json.loads(body)
    try:
        assert entered.wait(3)
        assert post_json(server, "/api/v1/operations", payload)[0] == 409
        assert post_json(server, "/api/v1/images/generate", {"prompt": "pear"})[0] == 409
        assert post_json(server, "/api/v1/images/backend", {"backend": "other"})[0] == 409
        assert post_json(server, "/api/v1/memory/release")[0] == 409
        from studio.l3_interface_adapters.api.openapi import openapi_document

        trim_example = openapi_document()["paths"]["/api/v1/audio/trim"]["post"]["requestBody"]["content"][
            "application/json"
        ]["examples"]["middle_second"]["value"]
        assert post_json(server, "/api/v1/audio/trim", trim_example)[0] == 200
        assert call(server, "/api/v1/operations/" + operation["id"] + "/result")[0] == 409
        status, _, body = call(server, "/api/v1/state")
        assert json.loads(body)["active"]["id"] == operation["id"]
        assert post_json(server, "/api/v1/operations/" + operation["id"] + "/cancel")[0] == 204
    finally:
        released.set()
    for _ in range(100):
        _, _, body = call(server, "/api/v1/operations/" + operation["id"])
        if json.loads(body)["status"] == "cancelled":
            break
        time.sleep(0.01)
    assert json.loads(body)["status"] == "cancelled"


def test_json_backend_selection_and_rewrite_state(served):
    server = served[1]
    assert post_json(server, "/api/v1/images/backend", {"backend": "other"})[0] == 204
    assert post_json(server, "/api/v1/videos/backend", {"backend": "video-other"})[0] == 204
    assert post_json(server, "/api/v1/memory/release")[0] == 204
    status, _, body = call(server, "/api/v1/rewrite/state")
    assert status == 200 and json.loads(body)["stage"] == "idle"


def test_native_ui_image_results_include_shared_operation_identity(served):
    status, _, body = call(
        served[1],
        "/generate",
        b"prompt=pear",
        **{
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Studio-Client": "tab-client",
            "X-Studio-Library": "browser-library",
        },
    )
    assert status == 200 and "data-operation-id=" in body and "data-operation-started=" in body
    assert "data-operation-completed=" in body
    _, _, state = call(served[1], "/api/v1/state")
    operation = json.loads(state)["operations"][0]
    assert operation["client_id"] == "tab-client"
    assert operation["library_id"] == "browser-library"


def test_video_results_can_be_read_from_another_client(served):
    status, _, _ = post_json(served[1], "/api/v1/videos/generate", json.loads(video_request()))
    assert status == 200
    _, _, state = call(served[1], "/api/v1/state")
    operation = json.loads(state)["operations"][0]
    status, content_type, body = call(served[1], operation["result_url"])
    assert status == 200 and content_type == "video/mp4" and body == "fake mp4 bytes"


def test_optional_api_keeps_legacy_image_and_video_routes():
    controller = SimpleNamespace(run=lambda form: "image")
    presenter = SimpleNamespace(run=lambda result: result + " markup")
    video = SimpleNamespace(run=lambda payload: VideoResult(b"mp4", 8, 8, 9, 24, None), cancel=lambda payload: True)
    handler = http_server.make_handler(cast(Any, controller), cast(Any, presenter), cast(Any, video))
    answers = []

    class Stub(handler):  # ty: ignore[unsupported-base]
        def __init__(self):
            pass

        def _read_json(self):
            return {}

        def _send_bytes(self, payload, status=200, content_type="", headers=None):
            answers.append((payload, status, content_type, headers))

    instance = Stub()
    assert instance._run_image_form({}) == "image markup"
    instance._run_video()
    assert answers == [(b"mp4", 200, "video/mp4", {})]
    instance._cancel_video()
    assert answers[-1] == (b"", 204, "text/plain", None)


def test_video_cancel_reports_a_finished_reservation_as_conflict(served, monkeypatch):
    studio, server, *_ = served
    operation = studio.operations.begin({"kind": "video"})

    def finish_before_stop(operation_id):
        studio.operations.finish(operation_id, {})
        raise BackendBusy("This operation is no longer active.")

    monkeypatch.setattr(studio.operations, "stopping", finish_before_stop)
    status, _, body = post_json(server, "/api/v1/videos/cancel")
    assert status == 409 and "no longer active" in body
    assert studio.operations.get(operation["id"])["status"] == "succeeded"


def test_an_async_start_returns_its_status_location(served):
    url = f"http://127.0.0.1:{served[1].server_address[1]}/api/v1/operations"
    request = urllib.request.Request(
        url, data=json.dumps({"kind": "image", "prompt": "pear"}).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        operation = json.loads(answer.read())
        assert answer.status == 202
        assert answer.headers["Location"] == operation["status_url"] == "/api/v1/operations/" + operation["id"]


def test_a_worker_that_cannot_start_fails_the_operation_and_frees_the_slot(served, monkeypatch):
    """The reservation is recorded before the thread exists. A thread that cannot start
    leaves no worker to finish the operation, and the one slot would stay taken."""
    studio = served[0]

    class NoThreads:
        @staticmethod
        def Thread(*_args, **_options):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(http_server, "threading", NoThreads)

    status, _, body = post_json(served[1], "/api/v1/operations", {"kind": "image", "prompt": "pear"})

    assert status == 503 and "could not start" in body
    assert studio.operations.active() is None
    [record] = [one for one in studio.operations.recent() if one["status"] == "failed"]
    assert "can't start new thread" in record["error"]


def test_operation_sources_distinguish_native_and_api_requests(served):
    server = served[1]
    call(server, "/generate", b"prompt=pear", **{"Content-Type": "application/x-www-form-urlencoded"})
    call(
        server,
        "/video/generate",
        video_request(),
        **{"Content-Type": "application/json", "X-Studio-Library": "video-library"},
    )
    call(server, "/rewrite", b"prompt=pear", **{"Content-Type": "application/x-www-form-urlencoded"})
    _, _, state = call(server, "/api/v1/state")
    native = json.loads(state)["operations"]
    assert {one["kind"] for one in native} == {"image", "video", "rewrite"}
    assert all(one["source"] == "ui" for one in native)
    assert next(one for one in native if one["kind"] == "video")["library_id"] == "video-library"
    post_json(server, "/api/v1/images/generate", {"prompt": "api pear"})
    post_json(server, "/api/v1/videos/generate", json.loads(video_request()))
    post_json(server, "/api/v1/images/rewrite", {"prompt": "api pear"})
    _, _, state = call(server, "/api/v1/state")
    api_operations = json.loads(state)["operations"][:3]
    assert {one["kind"] for one in api_operations} == {"image", "video", "rewrite"}
    assert all(one["source"] == "api" for one in api_operations)


def test_the_native_video_timestamp_arrives_in_a_header_and_matches_the_record(served, monkeypatch):
    """The page reads the completion time from the answer's header, not only from the
    operation list. A one-byte cap cannot evict the newest finished result any more, so the
    record stays and the two sources of the same number have to agree."""
    from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway as Operations

    retain = Operations.retain

    def retain_with_small_limit(operations, operation_id, result):
        operations._max_bytes = 1
        retain(operations, operation_id, result)

    monkeypatch.setattr(Operations, "retain", retain_with_small_limit)
    url = f"http://127.0.0.1:{served[1].server_address[1]}/video/generate"
    request = urllib.request.Request(url, data=video_request(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        assert answer.status == 200
        assert answer.read() == b"fake mp4 bytes"
        completed = float(answer.headers["X-Studio-Completed"])
    _, _, state = call(served[1], "/api/v1/state")
    operations = json.loads(state)["operations"]

    assert completed > 0
    assert [one["finished_at"] for one in operations] == [completed]


@pytest.fixture
def voice_served():
    from studio.l3_interface_adapters.gateways.stub.voice_backend_gateway import StubVoiceBackendGateway

    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": fast(StubPromptRewriterGateway())},
        "fake",
        ("fake",),
        voice_backends={
            "auk_flash": StubVoiceBackendGateway(auk_capabilities("flash")),
            "auk_base": StubVoiceBackendGateway(auk_capabilities("base")),
        },
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()
    studio.shutdown()


def test_voice_capabilities_and_wav_routes(voice_served):
    status, _, body = call(voice_served, "/api/v1/voice/capabilities")
    assert status == 200 and json.loads(body)["name"] == "AuK Flash"
    assert json.loads(body)["loading"]["policy"] == "download_on_prepare"
    url = f"http://127.0.0.1:{voice_served.server_address[1]}/api/v1/voice/generate"
    request = urllib.request.Request(
        url,
        data=json.dumps({"text": "Hello", "voice": "a calm narrator"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as answer:
        assert answer.headers["Content-Type"] == "audio/wav"
        assert answer.read().startswith(b"RIFF")
        assert float(answer.headers["X-Studio-Duration"]) == 1
        operation_id = answer.headers["X-Studio-Operation"]
    with urllib.request.urlopen(
        f"http://127.0.0.1:{voice_served.server_address[1]}/api/v1/operations/{operation_id}/result"
    ) as answer:
        assert answer.read().startswith(b"RIFF")
    assert post_json(voice_served, "/api/v1/voice/generate", {"text": ""})[0] == 400


def test_the_voice_plan_route_answers_the_figure_without_a_run_and_refuses_a_private_key(voice_served):
    body = {"mode": "design", "text": "Hello", "voice": "a calm narrator", "seconds": 4}
    status, _, answer = post_json(voice_served, "/api/v1/voice/plan", body)

    assert status == 200
    plan = json.loads(answer)
    assert (plan["backend"], plan["mode"], plan["count"]) == ("auk_flash", "design", 1)
    assert plan["estimate"]["audio_seconds"] == 4.0
    assert json.loads(call(voice_served, "/api/v1/state")[2])["operations"] == []
    assert post_json(voice_served, "/api/v1/voice/plan", {**body, "text": ""})[0] == 400
    private = call(
        voice_served, "/api/v1/voice/plan", json.dumps(body).encode(), **{"Content-Type": "application/json"}, **PRIVATE
    )
    assert private[0] == 400 and "only with POST /api/v1/operations" in json.loads(private[2])["error"]


def test_batch_item_routes_return_retained_outputs(voice_served):
    import time

    status, _, body = post_json(
        voice_served,
        "/api/v1/operations",
        {
            "kind": "voice",
            "voice": "a calm narrator",
            "items": [{"text": "one"}, {"text": "two"}],
        },
    )
    operation = json.loads(body)
    assert status == 202
    for _ in range(100):
        _, _, state = call(voice_served, operation["status_url"])
        if json.loads(state)["status"] != "running":
            break
        time.sleep(0.02)
    with urllib.request.urlopen(
        f"http://127.0.0.1:{voice_served.server_address[1]}/api/v1/operations/{operation['id']}/items/1/result"
    ) as answer:
        assert answer.headers["Content-Type"] == "audio/wav"
    assert call(voice_served, f"/api/v1/operations/{operation['id']}/items/9/result")[0] == 404
    assert call(voice_served, f"/api/v1/operations/{operation['id']}/items/bad/result")[0] == 400


def test_voice_speed_template_routes_use_reference_duration_and_keep_the_instruction(voice_served):
    import time

    from tests.support.voice_audio import wav_b64

    payload = {"mode": "edit", "template": "Speed", "reference": {"wav_base64": wav_b64(seconds=3)}}
    request = urllib.request.Request(
        f"http://127.0.0.1:{voice_served.server_address[1]}/api/v1/voice/generate",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as response:
        assert response.read().startswith(b"RIFF")
        assert float(response.headers["X-Studio-Duration"]) == 2
        operation_id = response.headers["X-Studio-Operation"]
    _, _, encoded = call(voice_served, f"/api/v1/operations/{operation_id}")
    assert json.loads(encoded)["prompt"] == "Adjust the speech speed to 1.5x."
    status, _, encoded = post_json(
        voice_served,
        "/api/v1/operations",
        {
            **payload,
            "kind": "voice",
            "items": [{"template_values": {"speed": "0.5"}}, {"template_values": {"speed": "2.0"}}],
        },
    )
    assert status == 202
    operation = json.loads(encoded)
    for _ in range(100):
        _, _, encoded = call(voice_served, operation["status_url"])
        if json.loads(encoded)["status"] != "running":
            break
        time.sleep(0.02)
    state = json.loads(encoded)
    assert state["status"] == "succeeded"
    _, _, encoded = call(voice_served, state["result_url"])
    manifest = json.loads(encoded)
    assert [item["seconds"] for item in manifest["items"]] == [6, 1.5]
    assert [item["prompt"] for item in manifest["items"]] == [
        "Adjust the speech speed to 0.5x.",
        "Adjust the speech speed to 2.0x.",
    ]
    assert manifest["items"][0]["settings"]["template"] == "Speed"


def test_readonly_backend_discovery(served):
    for workspace, backend in [("images", "fake"), ("videos", "video-fake")]:
        status, _, body = call(served[1], f"/api/v1/{workspace}/backends/{backend}")
        assert status == 200 and json.loads(body)["backend_id"] == backend
        assert call(served[1], f"/api/v1/{workspace}/backends/missing")[0] == 404
    assert call(served[1], "/api/v1/unrelated/backends/fake")[0] == 404


def test_native_voice_operation_uses_browser_identity(voice_served):
    status, _, body = call(
        voice_served,
        "/voice/operations",
        json.dumps({"kind": "voice", "text": "Hello", "voice": "a calm narrator"}).encode(),
        **{"Content-Type": "application/json", "X-Studio-Client": "voice-tab", "X-Studio-Library": "voice-library"},
    )
    assert status == 202
    operation = json.loads(body)
    assert operation["source"] == "ui"
    assert operation["client_id"] == "voice-tab"
    assert operation["library_id"] == "voice-library"


def test_state_leaves_out_the_studio_block_the_poller_already_holds(served):
    _, _, body = call(served[1], "/api/v1/state")
    full = json.loads(body)
    revision = full["studio_revision"]
    assert full["studio"]
    _, _, body = call(served[1], f"/api/v1/state?studio={revision}")
    held = json.loads(body)
    assert "studio" not in held
    assert held["studio_revision"] == revision
    _, _, body = call(served[1], "/api/v1/state?studio=stale")
    assert json.loads(body)["studio"] == full["studio"]


def test_native_video_operation_answers_at_once_and_keeps_its_result(served):
    """The page starts a clip and follows it by polling, so a request that drops while the
    phone sleeps does not take the clip with it."""
    import time

    payload = {**json.loads(video_request()), "kind": "video", "mode": "generate"}
    status, _, body = call(
        served[1],
        "/video/operations",
        json.dumps(payload).encode(),
        **{"Content-Type": "application/json", "X-Studio-Client": "video-tab", "X-Studio-Library": "video-library"},
    )
    assert status == 202, body
    operation = json.loads(body)
    assert operation["kind"] == "video"
    assert operation["source"] == "ui"
    assert operation["client_id"] == "video-tab"
    assert operation["library_id"] == "video-library"
    for _ in range(100):
        _, _, body = call(served[1], operation["status_url"])
        state = json.loads(body)
        if state["status"] not in ("queued", "running"):
            break
        time.sleep(0.02)
    assert state["status"] == "succeeded", state
    url = f"http://127.0.0.1:{served[1].server_address[1]}{state['result_url']}"
    with urllib.request.urlopen(url, timeout=30) as answer:
        assert answer.headers["Content-Type"] == "video/mp4"
        assert answer.read()


def test_native_video_operation_refuses_a_model_changed_elsewhere(served):
    """The page drew its form for one model. A run for a model that another tab replaced is
    refused, not switched back, as the page's video route always did."""
    import time

    payload = {**json.loads(video_request()), "kind": "video", "backend": "video-other"}
    status, _, body = call(
        served[1], "/video/operations", json.dumps(payload).encode(), **{"Content-Type": "application/json"}
    )
    assert status == 202, body
    status_url = json.loads(body)["status_url"]
    for _ in range(100):
        state = json.loads(call(served[1], status_url)[2])
        if state["status"] not in ("queued", "running"):
            break
        time.sleep(0.02)
    assert state["status"] == "failed"
    assert "video model changed" in state["error"].lower()
    assert json.loads(call(served[1], "/api/v1/state")[2])["studio"]["video"]["active"] == "video-fake"


def test_api_explicit_image_backend_selects_model_before_generation(served):
    status, _, body = post_json(served[1], "/api/v1/images/generate", {"backend": "other", "prompt": "a pear"})
    assert status == 200, body
    _, _, state = call(served[1], "/api/v1/state")
    assert json.loads(state)["studio"]["image"]["active"] == "other"


def test_api_explicit_video_backend_selects_model_before_generation(served):
    payload = json.loads(video_request())
    payload["backend"] = "video-other"
    status, _, body = post_json(served[1], "/api/v1/videos/generate", payload)
    assert status == 200, body
    assert served[3].jobs


@pytest.mark.parametrize("kind,backend", [("image", "other"), ("video", "video-other")])
def test_async_batch_selects_the_requested_backend(served, kind, backend):
    import time

    item = {"prompt": "one"} if kind == "image" else json.loads(video_request())
    payload = {"kind": kind, "backend": backend, "items": [item, {**item, "prompt": "two"}]}
    status, _, body = post_json(served[1], "/api/v1/operations", payload)
    assert status == 202
    operation = json.loads(body)
    for _ in range(100):
        _, _, body = call(served[1], operation["status_url"])
        state = json.loads(body)
        if state["status"] not in ("running", "stopping"):
            break
        time.sleep(0.01)
    assert state["status"] == "succeeded", state
    _, _, body = call(served[1], state["result_url"])
    assert json.loads(body)["completed"] == 2


def test_native_image_page_still_refuses_a_stale_model(served):
    status, _, body = call(
        served[1], "/generate", b"backend=other&prompt=pear", **{"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert status == 200
    assert "The model changed in another tab." in body


def test_audio_trim_route_returns_pcm_without_reserving_an_operation(served):
    import io
    import wave

    samples = bytes(range(64))
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((2, 2, 8, 16, "NONE", "not compressed"))
        stream.writeframes(samples)
    raw = output.getvalue()
    payload = {
        "audio": {"name": "selection.wav", "data": base64.b64encode(raw).decode()},
        "start_seconds": 0.25,
        "end_seconds": 1.25,
    }
    port = served[1].server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1/audio/trim",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as answer:
        assert answer.status == 200
        assert answer.headers["Content-Type"] == "audio/wav"
        assert float(answer.headers["X-Studio-Duration"]) == 1
        with wave.open(io.BytesIO(answer.read()), "rb") as stream:
            assert stream.readframes(99) == samples[8:40]
    _, _, state = call(served[1], "/api/v1/state")
    assert json.loads(state)["active"] is None
    status, _, body = post_json(served[1], "/api/v1/audio/trim", {})
    assert status == 400 and json.loads(body)["error"]


def test_voice_models_switch_through_native_and_public_routes(voice_served):
    from studio.l3_interface_adapters.api.openapi import openapi_document

    _, _, body = call(voice_served, "/api/v1/studio")
    voice = json.loads(body)["voice"]
    assert voice["active"] == "auk_flash"
    assert [one["name"] for one in voice["backends"]] == ["AuK Flash", "AuK"]
    status, _, body = call(voice_served, "/api/v1/voice/backends/auk_base")
    assert status == 200 and json.loads(body)["backend_id"] == "auk_base"
    assert call(voice_served, "/api/v1/voice/backends/missing")[0] == 404
    assert post_json(voice_served, "/api/v1/voice/backend", {"backend": "auk_base"})[0] == 204
    _, _, body = call(voice_served, "/api/v1/voice/capabilities")
    assert json.loads(body)["name"] == "AuK"
    port = voice_served.server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1/voice/generate",
        data=json.dumps(
            {"mode": "design", "backend": "auk_flash", "text": "Switch back through a run.", "voice": "A warm voice."}
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as response:
        assert response.headers["Content-Type"] == "audio/wav"
    _, _, body = call(voice_served, "/api/v1/state")
    state = json.loads(body)
    assert state["studio"]["voice"]["active"] == "auk_flash"
    assert state["operations"][0]["model"] == "AuK Flash"
    status, _, _ = call(
        voice_served, "/voice/backend", b"backend=auk_base", **{"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert status == 200
    assert "/api/v1/voice/backends/{id}" in openapi_document()["paths"]
    assert "/api/v1/voice/backend" in openapi_document()["paths"]


def test_voice_batch_records_base_backend_and_refuses_a_switch_during_work(voice_served):
    import time

    payload = {
        "kind": "voice",
        "backend": "auk_base",
        "voice": "A warm narrator.",
        "items": [{"text": "One."}, {"text": "Two."}],
    }
    status, _, body = post_json(voice_served, "/api/v1/operations", payload)
    assert status == 202
    operation = json.loads(body)
    assert operation["model"] == "AuK" and operation["backend"] == "auk_base"
    assert post_json(voice_served, "/api/v1/voice/backend", {"backend": "auk_flash"})[0] == 409
    for _ in range(200):
        _, _, body = call(voice_served, operation["status_url"])
        state = json.loads(body)
        if state["status"] == "succeeded":
            break
        time.sleep(0.01)
    assert state["status"] == "succeeded", state
    _, _, body = call(voice_served, state["result_url"])
    assert all(item["settings"]["backend"] == "auk_base" for item in json.loads(body)["items"])
    assert post_json(voice_served, "/api/v1/voice/backend", {"backend": "auk_flash"})[0] == 204


@pytest.mark.parametrize("backend", [[], {}, True, False, None, ""])
def test_voice_routes_reject_invalid_model_types(voice_served, backend):
    status, _, body = post_json(
        voice_served, "/api/v1/voice/generate", {"backend": backend, "text": "One.", "voice": "A warm voice."}
    )
    assert status == 400 and "model id" in json.loads(body)["error"]
    status, _, body = post_json(voice_served, "/api/v1/voice/backend", {"backend": backend})
    assert status == 400 and json.loads(body)["error"]
    status, _, body = post_json(
        voice_served,
        "/api/v1/operations",
        {"kind": "voice", "backend": backend, "voice": "A warm voice.", "items": [{"text": "One."}]},
    )
    assert status == 400 and "model id" in json.loads(body)["error"]


@pytest.mark.parametrize("backend", ["auk_flash", "auk_base"])
def test_design_templates_discovery_single_and_batch_routes(voice_served, backend):
    import time

    _, _, encoded = call(voice_served, "/api/v1/voice/backends/" + backend)
    design = next(mode for mode in json.loads(encoded)["modes"] if mode["id"] == "design")
    assert len(design["templates"]) == 6
    payload = {"backend": backend, "mode": "design", "template": "Narration", "text": "The river flows.", "seed": 7}
    request = urllib.request.Request(
        f"http://127.0.0.1:{voice_served.server_address[1]}/api/v1/voice/generate",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request) as response:
        assert response.read().startswith(b"RIFF")
        operation_id = response.headers["X-Studio-Operation"]
    _, _, encoded = call(voice_served, "/api/v1/operations/" + operation_id)
    assert json.loads(encoded)["prompt"] == "The river flows."
    status, _, encoded = post_json(
        voice_served,
        "/api/v1/operations",
        {
            **payload,
            "kind": "voice",
            "items": [{"text": "First line."}, {"text": "Second line.", "template_values": {"tone": "bright"}}],
        },
    )
    assert status == 202
    operation = json.loads(encoded)
    for _ in range(100):
        _, _, encoded = call(voice_served, operation["status_url"])
        state = json.loads(encoded)
        if state["status"] != "running":
            break
        time.sleep(0.02)
    assert state["status"] == "succeeded"
    _, _, encoded = call(voice_served, state["result_url"])
    items = json.loads(encoded)["items"]
    assert [item["prompt"] for item in items] == ["First line.", "Second line."]
    assert items[1]["settings"]["template_values"] == {"tone": "bright"}
    assert post_json(voice_served, "/api/v1/voice/generate", {**payload, "text": ""})[0] == 400


def test_native_image_batch_prepares_all_jobs_once_and_retains_browser_identity(served, monkeypatch):
    import time

    prepared = []
    monkeypatch.setattr(FakeBackendGateway, "prepare_batch", lambda self, jobs, cancelled: prepared.append(jobs))
    status, _, body = call(
        served[1],
        "/image/operations",
        json.dumps(
            {
                "kind": "image",
                "steps": 2,
                "items": [
                    {"prompt": "a pear", "seed": 7},
                    {"prompt": "an apple", "seed": 8},
                ],
            }
        ).encode(),
        **{"Content-Type": "application/json", "X-Studio-Client": "image-tab", "X-Studio-Library": "image-library"},
    )
    assert status == 202
    operation = json.loads(body)
    assert (operation["source"], operation["client_id"], operation["library_id"]) == (
        "ui",
        "image-tab",
        "image-library",
    )
    for _ in range(100):
        _, _, body = call(served[1], operation["status_url"])
        if json.loads(body)["status"] != "running":
            break
        time.sleep(0.02)
    assert json.loads(body)["status"] == "succeeded"
    assert len(prepared) == 1
    assert [(job.prompt, job.seed) for job in prepared[0]] == [("a pear", 7), ("an apple", 8)]
    _, _, body = call(served[1], json.loads(body)["result_url"])
    manifest = json.loads(body)
    assert manifest["completed"] == 2
    assert [item["prompt"] for item in manifest["items"]] == ["a pear", "an apple"]


def test_the_image_plan_route_answers_the_settings_without_a_run(served):
    server = served[1]
    status, _, body = post_json(server, "/api/v1/images/plan", {"backend": "other", "count": 2, "steps": 5})

    assert status == 200
    document = json.loads(body)
    assert (document["backend"], document["mode"], document["count"]) == ("other", "generate", 2)
    assert document["effective_options"] == {"steps": 5, "guidance": 1.0}
    assert document["estimate"]["basis"] == "unavailable"
    assert post_json(server, "/api/v1/images/plan", {"backend": "missing"})[0] == 400
    assert json.loads(call(server, "/api/v1/studio")[2])["image"]["active"] == "fake"


def test_the_video_plan_route_answers_the_clip_without_a_run(served):
    _, server, video_backend, other_video = served
    clip = {"backend": "video-other", "width": 960, "height": 544, "num_frames": 121, "frame_rate": 24}
    status, _, body = post_json(server, "/api/v1/videos/plan", clip)

    assert status == 200
    document = json.loads(body)
    assert (document["backend"], document["mode"], document["count"]) == ("video-other", "generate", 1)
    assert document["effective_options"]["num_frames"] == 121
    assert video_backend.jobs == [] and other_video.jobs == []
    assert post_json(server, "/api/v1/videos/plan", {**clip, "num_frames": 4})[0] == 400


PRIVATE = {"X-Studio-Private-Key": "k" * 40}


@pytest.mark.parametrize(
    "path", ["/progress", "/video/progress", "/rewrite/state", "/api/v1/progress", "/api/v1/rewrite/state"]
)
def test_shared_progress_cannot_reveal_a_private_operation(served, path):
    import hashlib

    studio, server, *_ = served
    key = PRIVATE["X-Studio-Private-Key"]
    operation = studio.operations.begin({"kind": "video", "owner": hashlib.sha256(key.encode()).hexdigest()}, key)
    try:
        assert call(server, path)[0] == 404
        if path.startswith("/api/"):
            assert call(server, path, **PRIVATE)[0] == 200
            assert call(server, path, **{"X-Studio-Private-Key": "w" * 40})[0] == 404
    finally:
        studio.operations.finish(operation["id"], {"cancelled": True})


@pytest.mark.parametrize(
    "path",
    [
        "/cancel",
        "/rewrite/cancel",
        "/video/cancel",
        "/api/v1/images/cancel",
        "/api/v1/rewrite/cancel",
        "/api/v1/videos/cancel",
    ],
)
def test_shared_cancel_cannot_stop_a_private_operation(served, path):
    import hashlib

    studio, server, *_ = served
    key = PRIVATE["X-Studio-Private-Key"]
    operation = studio.operations.begin({"kind": "video", "owner": hashlib.sha256(key.encode()).hexdigest()}, key)
    try:
        assert call(server, path, b'{"request_id":"guess"}', **{"Content-Type": "application/json"})[0] == 404
        assert studio.operations.get(operation["id"])["status"] == "running"
    finally:
        studio.operations.finish(operation["id"], {"cancelled": True})


def test_the_page_stop_frees_a_private_operation_and_names_nothing_about_it(served):
    import hashlib

    studio, server, *_ = served
    key = PRIVATE["X-Studio-Private-Key"]
    status, _, body = call(server, "/hidden/cancel", b"")
    assert status == 409 and json.loads(body) == {"error": "No hidden operation is running."}
    operation = studio.operations.begin(
        {"kind": "video", "prompt": "", "owner": hashlib.sha256(key.encode()).hexdigest()}, key
    )
    try:
        assert call(server, "/hidden/cancel", b"", **PRIVATE)[0] == 400
        assert studio.operations.get(operation["id"])["status"] == "running"
        assert call(server, "/hidden/cancel", b"") == (204, "text/plain", "")
        assert studio.operations.get(operation["id"])["status"] == "stopping"
    finally:
        studio.operations.finish(operation["id"], {"cancelled": True})


def test_the_page_stop_leaves_a_visible_operation_to_its_own_cancel(served):
    studio, server, *_ = served
    operation = studio.operations.begin({"kind": "image"})
    try:
        assert call(server, "/hidden/cancel", b"")[0] == 409
        assert studio.operations.get(operation["id"])["status"] == "running"
    finally:
        studio.operations.finish(operation["id"], {"images": []})


def wait_for(server, operation_id, headers):
    import time

    for _ in range(200):
        status, _, body = call(server, "/api/v1/operations/" + operation_id, **headers)
        if status == 200 and json.loads(body)["status"] not in ("running", "stopping"):
            return json.loads(body)
        time.sleep(0.01)
    raise AssertionError("the operation did not finish")


def post_private(server, path, payload):
    return call(server, path, json.dumps(payload).encode(), **{"Content-Type": "application/json", **PRIVATE})


def test_a_private_operation_answers_only_its_key_and_keeps_downloads_readable(served):
    server = served[1]
    status, _, body = post_private(
        server, "/api/v1/operations", {"kind": "image", "prompt": "pear", "seed": 12, "client_id": "rx-1-1"}
    )
    assert status == 202
    operation = json.loads(body)
    assert operation["private"] is True and operation["prompt"] == "" and operation["settings"] == {}

    finished = wait_for(server, operation["id"], PRIVATE)
    assert finished["status"] == "succeeded" and finished["prompt"] == ""
    _, _, body = call(server, "/api/v1/state")
    assert json.loads(body)["operations"] == [] and "pear" not in body
    _, _, body = call(server, "/api/v1/state", **PRIVATE)
    assert [one["client_id"] for one in json.loads(body)["operations"]] == ["rx-1-1"]
    other = {"X-Studio-Private-Key": "o" * 40}
    for path in ("", "/result", "/items/1/result"):
        assert call(server, "/api/v1/operations/" + operation["id"] + path)[0] == 404
        assert call(server, "/api/v1/operations/" + operation["id"] + path, **other)[0] == 404
    assert post_json(server, "/api/v1/operations/" + operation["id"] + "/cancel")[0] == 404

    status, _, body = call(server, finished["result_url"], **PRIVATE)
    assert status == 200 and json.loads(body)["images"][0]["seed"] == 12
    assert call(server, finished["result_url"], **PRIVATE)[0] == 200
    assert post_private(server, "/api/v1/operations/" + operation["id"] + "/cancel", {})[0] == 409


@pytest.mark.parametrize("key", ["short", "k" * 513, "k" * 39 + " ", "k" * 39 + "é"])
def test_a_malformed_private_key_is_refused_on_reads_and_writes(served, key):
    server = served[1]
    status, _, body = call(server, "/api/v1/state", **{"X-Studio-Private-Key": key})
    assert status == 400 and "X-Studio-Private-Key" in json.loads(body)["error"]
    status, _, _ = call(
        server,
        "/api/v1/operations",
        json.dumps({"kind": "image"}).encode(),
        **{"Content-Type": "application/json", "X-Studio-Private-Key": key},
    )
    assert status == 400


@pytest.mark.parametrize(
    "path", ["/api/v1/images/generate", "/api/v1/images/backend", "/api/v1/memory/release", "/api/v1/videos/generate"]
)
def test_a_private_key_is_refused_where_the_studio_cannot_keep_it_private(served, path):
    status, _, body = post_private(served[1], path, {"prompt": "pear", "backend": "fake"})
    assert status == 400 and "only with POST /api/v1/operations" in json.loads(body)["error"]
    assert "pear" not in body


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/image/operations"),
        ("POST", "/voice/operations"),
        ("POST", "/video/operations"),
        ("POST", "/generate"),
        ("POST", "/video/generate"),
        ("POST", "/rewrite"),
        ("GET", "/progress"),
        ("GET", "/"),
        ("GET", "/old"),
    ],
)
def test_a_private_key_is_refused_on_the_pages_own_routes(served, method, path):
    """The page's routes keep no owner. A key sent there would start shared work, so the
    route refuses the key and does not drop it."""
    server = served[1]
    body = json.dumps({"kind": "image", "prompt": "pear"}).encode() if method == "POST" else None
    status, _, answer = call(server, path, body, **{"Content-Type": "application/json", **PRIVATE})
    assert status == 400 and "only with POST /api/v1/operations" in json.loads(answer)["error"]
    assert "pear" not in answer
    assert json.loads(call(server, "/api/v1/state")[2])["operations"] == []


def test_only_the_private_owner_can_delete_a_completed_operation(served):
    server = served[1]
    _, _, body = post_private(server, "/api/v1/operations", {"kind": "image", "prompt": "pear"})
    operation = wait_for(server, json.loads(body)["id"], PRIVATE)
    path = operation["status_url"]
    assert call(server, path, method="DELETE")[0] == 404
    assert call(server, path, method="DELETE", **{"X-Studio-Private-Key": "other" * 10})[0] == 404
    assert call(server, path, method="DELETE", **PRIVATE)[0] == 204
    assert call(server, operation["result_url"], **PRIVATE)[0] == 404


def test_active_private_operations_require_cancellation_before_deletion(served):
    import hashlib

    studio, server = served[:2]
    record = studio.operations.begin(
        {"kind": "image", "owner": hashlib.sha256(PRIVATE["X-Studio-Private-Key"].encode()).hexdigest()},
        private_key=PRIVATE["X-Studio-Private-Key"],
    )
    assert call(server, "/api/v1/operations/" + record["id"], method="DELETE", **PRIVATE)[0] == 409
    studio.operations.finish(record["id"], {"images": []})


def test_public_operation_deletion_is_refused(served):
    studio, server = served[:2]
    record = studio.operations.begin({"kind": "image"})
    studio.operations.finish(record["id"], {"images": []})
    assert call(server, "/api/v1/operations/" + record["id"], method="DELETE")[0] == 400


@pytest.mark.parametrize(
    "path,headers,status",
    [
        ("/missing", {}, 404),
        ("/missing", PRIVATE, 400),
        ("/api/v1/missing", {}, 404),
        ("/api/v1/missing", PRIVATE, 400),
        ("/api/v1/operations/", {}, 404),
        ("/api/v1/operations/nested/path", {}, 404),
        ("/api/v1/operations/missing", {"X-Studio-Private-Key": "short"}, 400),
        ("/api/v1/operations/missing", {"Origin": "http://evil.example"}, 403),
    ],
)
def test_delete_refuses_invalid_routes_keys_and_origins(served, path, headers, status):
    assert call(served[1], path, method="DELETE", **headers)[0] == status


def test_delete_without_an_api_reports_the_missing_configuration():
    handler = http_server.make_handler(cast(Any, None), cast(Any, None))
    answers = []

    class Stub(handler):  # ty: ignore[unsupported-base]
        def __init__(self):
            self.path = "/api/v1/operations/missing"

        def _from_this_page(self):
            return True

        def _send_json(self, payload, status=200):
            answers.append((payload, status))

    Stub().do_DELETE()
    assert answers == [({"error": "The JSON API is not configured."}, 503)]


def test_the_server_checks_expiry_at_most_once_per_minute(monkeypatch):
    from unittest.mock import Mock

    clock = [100.0]
    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    server = http_server.StudioHTTPServer(("127.0.0.1", 0), cast(Any, None))
    server.expire = Mock()
    try:
        server.service_actions()
        clock[0] = 159.9
        server.service_actions()
        server.expire.assert_called_once_with()
        clock[0] = 160.0
        server.service_actions()
        assert server.expire.call_count == 2
        clock[0] = 160.5
        server.service_actions()
        assert server.expire.call_count == 2
    finally:
        server.server_close()


def test_the_studio_server_binds_without_a_reverse_dns_lookup(monkeypatch):
    def refuse(host):
        raise AssertionError(f"the server resolved {host}")

    monkeypatch.setattr(socket, "getfqdn", refuse)
    server = http_server.StudioHTTPServer(("127.0.0.1", 0), cast(Any, None))
    try:
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.server_address[1]
    finally:
        server.server_close()


def test_app_settings_apply_to_other_callers_and_discovery(served):
    server = served[1]
    assert json.loads(call(server, "/api/v1/settings")[2]) == {"require_memory_estimate": False}
    status, _, body = post_json(server, "/api/v1/settings", {"require_memory_estimate": False})
    assert status == 200 and json.loads(body) == {"require_memory_estimate": False}
    assert json.loads(call(server, "/api/v1/settings")[2])["require_memory_estimate"] is False
    assert json.loads(call(server, "/api/v1/studio")[2])["settings"]["require_memory_estimate"] is False
    assert post_json(server, "/api/v1/settings", {"require_memory_estimate": True})[0] == 200


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"require_memory_estimate": "false"},
        {"require_memory_estimate": 0},
        {"require_memory_estimate": False, "other": True},
    ],
)
def test_app_settings_refuse_ambiguous_or_unknown_values(served, payload):
    assert post_json(served[1], "/api/v1/settings", payload)[0] == 400
    assert json.loads(call(served[1], "/api/v1/settings")[2])["require_memory_estimate"] is False


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_app_settings_refuse_private_keys(served, method):
    response = call(served[1], "/api/v1/settings", method=method, **{"X-Studio-Private-Key": "x" * 32})
    assert response[0] == 400


def test_app_policy_changes_admission_without_a_restart(tmp_path):
    from studio.l4_frameworks_and_drivers.json_studio_settings_gateway import JsonStudioSettingsGateway

    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": fast(StubPromptRewriterGateway())},
        "fake",
        ("fake",),
        settings=JsonStudioSettingsGateway(tmp_path / "settings.json", True),
        resource_memory_headroom=lambda: (64 * 1024**3, 64 * 1024**3),
        memory_estimates=build_memory_estimates(Config("", (), "", (), {})),
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        payload = {"kind": "image", "prompt": "a pear", "seed": 12}
        status, _, body = post_json(server, "/api/v1/operations", payload)
        assert status == 202 and json.loads(body)["memory_check"] == "unmeasured"
        wait_for(server, json.loads(body)["id"], {})
        assert post_json(server, "/api/v1/settings", {"require_memory_estimate": False})[0] == 200
        status, _, body = post_json(server, "/api/v1/operations", payload)
        assert status == 202 and "memory_check" not in json.loads(body)
        assert JsonStudioSettingsGateway(tmp_path / "settings.json").require_memory_estimate() is False
    finally:
        server.shutdown()
        server.server_close()
        studio.shutdown()


def test_model_storage_routes_and_private_header_rejection(tmp_path):
    from studio.l1_entities.model_asset import ModelAsset
    from studio.l4_frameworks_and_drivers.model_asset_storage_gateway import ModelAssetStorageGateway

    folder = tmp_path / "weights"
    folder.mkdir()
    (folder / "weights.bin").write_bytes(b"synthetic")
    storage = ModelAssetStorageGateway(
        [("fake", "Fake", "image", (ModelAsset("Weights", str(folder)),))], [tmp_path], scan_cache=lambda: None
    )
    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": fast(StubPromptRewriterGateway())},
        "fake",
        ("fake",),
        model_storage=storage,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, _, body = call(server, "/api/v1/model-storage")
        assert status == 200 and json.loads(body)["available"]
        assert call(server, "/api/v1/model-storage", **{"X-Studio-Private-Key": "private-test"})[0] == 400
        selection = {"models": ["fake"], "include_runtime": False}
        status, _, body = call(
            server, "/api/v1/model-storage/plan", json.dumps(selection).encode(), **{"Content-Type": "application/json"}
        )
        assert status == 200
        plan = json.loads(body)
        assert plan["bytes"] == 9 and folder.exists()
        status, _, body = call(
            server,
            "/api/v1/model-storage/remove",
            json.dumps({**selection, "revision": plan["revision"]}).encode(),
            **{"Content-Type": "application/json"},
        )
        assert status == 200 and json.loads(body)["bytes"] == 9 and not folder.exists()
    finally:
        server.shutdown()
        server.server_close()
        studio.shutdown()


def test_a_full_queue_failure_answers_429():
    from studio.l1_entities.errors import QueueFull

    handler = http_server.make_handler(cast(Any, None), cast(Any, None))

    class Stub(handler):  # ty: ignore[unsupported-base]
        def __init__(self):
            pass

    def refuse():
        raise QueueFull("The queue is full.")

    assert Stub()._api_result(refuse) == ({"error": "The queue is full."}, 429)


def _connect_stub(connect):
    from studio.l4_frameworks_and_drivers import http_server

    handler = http_server.make_handler(cast(Any, None), cast(Any, None), connect=cast(Any, connect))

    class Stub(handler):  # ty: ignore[unsupported-base]
        def __init__(self):
            self.sent = []

        def _send(self, body, status=200, content_type="text/html"):
            self.sent.append((body, status, content_type))

        def _send_json(self, payload, status=200):
            self.sent.append((json.dumps(payload), status, "application/json"))

    return Stub()


def test_the_page_qr_route_serves_only_a_running_listener():
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    running = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)

    class Fake:
        def status(self):
            return running

        def refresh(self):
            return running

    stub = _connect_stub(Fake())
    stub._connect_qr()
    body, status, content_type = stub.sent[0]
    assert status == 200 and "<svg" in body and content_type.startswith("image/svg")

    off = ConnectStatus(True, False, "dumbpipe", "", 8765, "off")

    class Off:
        def status(self):
            return off

    stub = _connect_stub(Off())
    stub._connect_qr()
    assert stub.sent[0][1] == 404

    stub = _connect_stub(None)
    stub._connect_qr()
    assert stub.sent[0][1] == 404


def test_the_page_refresh_route_reports_each_failure():
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    running = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)

    class Fake:
        def __init__(self, status=None, error=None):
            self._status = status
            self._error = error

        def refresh(self):
            if self._error is not None:
                raise self._error
            return self._status

    stub = _connect_stub(None)
    stub._change_connect("/connect/refresh")
    assert stub.sent[0][1] == 404

    stub = _connect_stub(Fake(error=StudioError("no identity")))
    stub._change_connect("/connect/refresh")
    assert stub.sent[0][1] == 503

    dead = ConnectStatus(True, False, "dumbpipe", "", 8765, "listener died")
    stub = _connect_stub(Fake(status=dead))
    stub._change_connect("/connect/refresh")
    assert stub.sent[0][1] == 503

    stub = _connect_stub(Fake(status=running))
    stub._change_connect("/connect/refresh")
    assert stub.sent[0][1] == 204


def test_disabled_phone_access_reports_status_and_refuses_management(served):
    server = served[1]
    code, _, body = call(server, "/connect/status")
    assert code == 200 and json.loads(body) == {"available": False, "running": False, "hasDevices": False}
    assert call(server, "/connect/status", **{"X-Studio-Private-Key": "k" * 32})[0] == 400
    assert call(server, "/connect/pair/status")[0] == 404
    for action in ("start", "stop", "refresh"):
        assert call(server, "/connect/" + action, b"")[0] == 404


def test_the_page_connect_routes_reach_the_transport():
    from studio.l4_frameworks_and_drivers import http_server
    from studio.l4_frameworks_and_drivers.connect import ConnectStatus

    running = ConnectStatus(True, True, "dumbpipe", "endpoint" + "a" * 60, 8765)

    class Fake:
        def __init__(self):
            self.refreshed = 0

        def has_devices(self):
            return True

        def status(self):
            return running

        def devices(self):
            return [{"id": "nodeabc", "active": True, "seen": 1}]

        def paired_devices(self):
            return []

        def refresh(self):
            self.refreshed += 1
            return running

        def preflight(self):
            return None

        def start(self):
            return running

        def stop(self):
            return None

    connect = Fake()
    handler = http_server.make_handler(cast(Any, None), cast(Any, None), connect=cast(Any, connect))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(base + "/connect/qr.svg", timeout=5) as answer:
            assert answer.status == 200
            assert answer.headers["Content-Type"].startswith("image/svg")
            assert b"<svg" in answer.read()
        with urllib.request.urlopen(base + "/connect/devices", timeout=5) as answer:
            assert answer.status == 200
            assert json.loads(answer.read())["total"] == 1
        with urllib.request.urlopen(base + "/connect/status", timeout=5) as answer:
            assert json.loads(answer.read()) == {"available": True, "running": True, "hasDevices": True}
        for action in ("start", "stop"):
            url = base + "/connect/" + action
            for headers, expected in (
                ({"Origin": "https://untrusted.example"}, 403),
                ({"X-Studio-Private-Key": "k" * 32}, 400),
            ):
                with pytest.raises(urllib.error.HTTPError) as rejected:
                    urllib.request.urlopen(urllib.request.Request(url, data=b"", headers=headers), timeout=5)
                assert rejected.value.code == expected
            with urllib.request.urlopen(urllib.request.Request(url, data=b""), timeout=5) as answer:
                assert answer.status == 204
        request = urllib.request.Request(base + "/connect/refresh", data=b"", method="POST")
        with urllib.request.urlopen(request, timeout=5) as answer:
            assert answer.status == 204
        assert connect.refreshed == 1
        refused = urllib.request.Request(
            base + "/connect/refresh",
            data=b"",
            method="POST",
            headers={"X-Studio-Private-Key": "k" * 32},
        )
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(refused, timeout=5)
        assert rejected.value.code == 400
        assert connect.refreshed == 1
    finally:
        server.shutdown()
        server.server_close()


def test_the_page_device_route_lists_the_listener_devices():
    class Fake:
        def devices(self):
            return [{"id": "nodeabc", "active": True, "seen": 2}]

        def paired_devices(self):
            return []

    stub = _connect_stub(Fake())
    stub._connect_devices()
    body, status, _ = stub.sent[0]
    assert status == 200
    assert json.loads(body) == {
        "devices": [{"id": "nodeabc", "active": True, "seen": 2}],
        "active": 1,
        "total": 1,
        "phones": [],
    }

    stub = _connect_stub(None)
    stub._connect_devices()
    assert json.loads(stub.sent[0][0]) == {"devices": [], "active": 0, "total": 0, "phones": []}


@pytest.mark.parametrize("path", ["/api/v1/state", "/connect/qr.svg", "/progress", "/", "/old"])
def test_get_rejects_a_foreign_host_before_dispatch(served, path):
    assert call(served[1], path, Host="foreign.example")[0] == 403


@pytest.mark.parametrize("path", ["/progress", "/video/progress", "/rewrite/state", "/page/lib/form.js"])
def test_get_accepts_query_strings_on_existing_resources(served, path):
    original = call(served[1], path)
    assert original[0] == 200
    assert call(served[1], path + "?v=2") == original


@pytest.mark.parametrize("path", ["/generate", "/api/v1/images/generate", "/video/generate", "/image/normalize"])
@pytest.mark.parametrize("length", ["invalid", "-1", str(http_server.MAX_VIDEO_REQUEST_BYTES + 1), "+2"])
def test_request_lengths_fail_before_body_read_or_model_work(served, path, length):
    status, _, _ = call(served[1], path, b"", **{"Content-Type": "application/json", "Content-Length": length})
    assert status == 400
    assert served[2].jobs == []


def test_form_rejects_invalid_utf8_before_model_work(served):
    assert call(served[1], "/generate", b"prompt=\xff")[0] == 400


@pytest.mark.parametrize("path", ["/generate", "/api/v1/images/generate", "/image/normalize"])
def test_request_rejects_unsupported_transfer_encoding(served, path):
    assert call(served[1], path, b"", **{"Transfer-Encoding": "chunked", "Content-Type": "application/json"})[0] == 400


def test_request_body_read_has_a_deadline(served, monkeypatch):
    import socket

    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.05, raising=False)
    port = served[1].server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.sendall(
            f"POST /generate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 100\r\n\r\nprompt=".encode()
        )
        response = connection.recv(4096)
    assert response.startswith(b"HTTP/1.1 400")
    assert served[2].jobs == []


def test_post_uses_the_parsed_path(served):
    assert call(served[1], "/cancel?v=2", b"")[0] == 204


def test_get_accepts_only_the_configured_proxy_host():
    proxy = "https://studio.example:8765"
    handler = http_server.make_handler(cast(Any, None), cast(Any, None), allowed_origins=(proxy,))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        assert call(server, "/connect/devices", Host="studio.example:8765")[0] == 200
        assert call(server, "/connect/devices", Host="foreign.example:8765", Origin=proxy)[0] == 403
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_get_on_a_wildcard_listener_checks_the_local_socket_host():
    handler = http_server.make_handler(cast(Any, None), cast(Any, None))
    server = ThreadingHTTPServer(("0.0.0.0", 0), handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        port = server.server_address[1]
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        connection.request("GET", "/connect/devices")
        assert connection.getresponse().status == 200
        connection.close()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        connection.request("GET", "/connect/devices", headers={"Host": "foreign.example"})
        assert connection.getresponse().status == 403
        connection.close()
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_body_rejects_duplicate_lengths_and_truncated_bytes(served):
    import socket

    port = served[1].server_address[1]
    for headers in ["Content-Length: 1\r\nContent-Length: 1", "Content-Length: 5"]:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.sendall(f"POST /generate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{headers}\r\n\r\nx".encode())
            connection.shutdown(socket.SHUT_WR)
            assert connection.recv(4096).startswith(b"HTTP/1.1 400")


def test_get_rejects_duplicate_hosts(served):
    import socket

    port = served[1].server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.sendall(
            f"GET /api/v1/state HTTP/1.1\r\nHost: localhost:{port}\r\nHost: foreign.example\r\n\r\n".encode()
        )
        assert connection.recv(4096).startswith(b"HTTP/1.1 403")


def test_the_phone_probe_reads_the_studio_only_when_its_host_names_the_port(served):
    """The phone sends this exact request. A Host without the port is refused, so a
    probe that leaves it out reads a healthy tunnel as a studio that has gone."""
    import socket

    port = served[1].server_address[1]

    def probe(host):
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.sendall(f"GET /api/v1/studio HTTP/1.0\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            return connection.recv(4096)

    assert probe(f"127.0.0.1:{port}").startswith(b"HTTP/1.1 200")
    assert probe("127.0.0.1").startswith(b"HTTP/1.1 403")


def test_body_deadline_also_stops_a_client_that_keeps_sending(monkeypatch):
    from unittest.mock import Mock

    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    connection = Mock()
    connection.gettimeout.return_value = 30
    request = SimpleNamespace(connection=connection, rfile=SimpleNamespace(read1=Mock(return_value=b"x")))
    clock = iter([0.0, 0.01, 0.06])
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(http_server.time, "monotonic", lambda: next(clock))
    with pytest.raises(http_server.InvalidJob, match="slowest supported rate"):
        handler._read_body_bytes(request, 10)
    request.rfile.read1.assert_called_once()
    first_wait = connection.settimeout.call_args_list[0].args[0]
    assert 0 < first_wait <= 0.05
    assert connection.settimeout.call_args_list[-1].args == (30,)


def test_headers_have_an_inactivity_timeout(served, monkeypatch):
    import socket

    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.05)
    with socket.create_connection(("127.0.0.1", served[1].server_address[1]), timeout=2) as connection:
        connection.sendall(b"POST /generate HTTP/1.1\r\nHost: ")
        assert connection.recv(4096) == b""


@pytest.mark.parametrize("path,status", [("/cancel", 204), ("/api/v1/images/generate", 400)])
def test_missing_length_keeps_empty_form_actions_but_refuses_json(served, path, status):
    import socket

    port = served[1].server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.sendall(
            f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n\r\n".encode()
        )
        assert connection.recv(4096).startswith(f"HTTP/1.1 {status}".encode())


def test_get_requires_a_tcp_listener():
    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    headers = Message()
    headers["Host"] = "localhost:8765"
    request = SimpleNamespace(headers=headers, server=SimpleNamespace(server_address="/tmp/studio.sock"))
    assert handler._trusted_host(request) is False


def test_request_refuses_a_length_that_cannot_be_safely_parsed(served):
    assert call(served[1], "/generate", b"", **{"Content-Length": "9" * 5000})[0] == 400


def test_read_deadlines_do_not_limit_response_writes():
    from unittest.mock import Mock

    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    connection = Mock()
    connection.gettimeout.return_value = 30

    def write(payload):
        assert connection.settimeout.call_args.args == (None,)

    request = SimpleNamespace(
        connection=connection,
        _response_timeout=None,
        send_response=Mock(),
        send_header=Mock(),
        end_headers=Mock(),
        wfile=SimpleNamespace(write=write),
    )
    handler._send_bytes(request, b"synthetic download")


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_wildcard_listener_rejects_matching_foreign_host_and_origin(method):
    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    server = ThreadingHTTPServer(("0.0.0.0", 0), handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=2)
        connection.request(
            method, "/cancel", body=b"", headers={"Host": "foreign.example", "Origin": "http://foreign.example"}
        )
        assert connection.getresponse().status == 403
        connection.close()
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_a_slow_download_can_outlive_the_request_read_deadline(monkeypatch):
    import http.client
    import socket
    import time

    payload = "x" * (2 * 1024 * 1024)
    presenter = SimpleNamespace(page=lambda *args, **kwargs: payload, locale_for=lambda **kwargs: None)
    controller = SimpleNamespace(page=lambda: None)
    handler = cast(Any, http_server.make_handler(cast(Any, controller), cast(Any, presenter)))
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.02)

    class DownloadHandler(handler):
        def setup(self):
            super().setup()
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)

    server = ThreadingHTTPServer(("127.0.0.1", 0), cast(Any, DownloadHandler))
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        connection.request("GET", "/old")
        response = connection.getresponse()
        received = bytearray()
        while chunk := response.read(4096):
            received.extend(chunk)
            time.sleep(0.001)
        assert bytes(received) == payload.encode()
        assert int(response.headers["Content-Length"]) == len(received)
    finally:
        connection.close()
        server.shutdown()
        worker.join()
        server.server_close()


def slow_post(server, body: bytes, chunks: int, gap: float) -> tuple[int, str]:
    """Send a request body in pieces, the way a phone on a slow link does."""
    host, port = server.server_address[:2]
    head = (
        b"POST /api/v1/operations HTTP/1.1\r\n"
        b"Host: 127.0.0.1:" + str(port).encode() + b"\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n"
    )
    step = max(1, len(body) // chunks)
    with socket.create_connection((host, port), timeout=10) as connection:
        connection.sendall(head)
        for start in range(0, len(body), step):
            connection.sendall(body[start : start + step])
            time.sleep(gap)
        answer = b""
        while b"\r\n" not in answer:
            piece = connection.recv(4096)
            if not piece:
                break
            answer += piece
    return int(answer.split(b" ")[1]), answer.decode("latin-1")


def test_a_body_may_take_longer_than_the_idle_timeout_when_it_keeps_arriving(served, monkeypatch):
    """A fixed deadline refused a legitimate large upload from a slow link while accepting
    it from a fast one. The deadline follows the size; the idle timeout still catches a
    client that stops."""
    # The deadline has to be wide enough that a loaded runner cannot miss it, and the
    # idle timeout narrow enough that the gaps cannot trip it. The send takes about three
    # seconds, which the old fixed two seconds would have refused.
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 2.0)
    monkeypatch.setattr(http_server, "MINIMUM_BODY_BYTES_PER_SECOND", 1)
    body = json.dumps({"kind": "image", "prompt": "pear"}).encode()

    status, _ = slow_post(served[1], body, chunks=6, gap=0.5)

    assert status == 202, "a body that kept arriving was refused for being slow"


def test_a_body_that_stops_arriving_is_refused_in_seconds(served, monkeypatch):
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.3)
    host, port = served[1].server_address[:2]
    with socket.create_connection((host, port), timeout=10) as connection:
        connection.sendall(
            b"POST /api/v1/operations HTTP/1.1\r\nHost: 127.0.0.1:" + str(port).encode() + b"\r\n"
            b'Content-Type: application/json\r\nContent-Length: 40\r\n\r\n{"kind"'
        )
        time.sleep(1.0)
        answer = connection.recv(4096).decode("latin-1")

    assert " 400 " in answer.splitlines()[0]
    assert "stopped arriving" in answer


def test_the_body_deadline_follows_the_size_and_stops_at_a_bound(monkeypatch):
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(http_server, "MINIMUM_BODY_BYTES_PER_SECOND", 1024 * 1024)
    monkeypatch.setattr(http_server, "MAXIMUM_BODY_READ_SECONDS", 300.0)

    assert http_server.body_read_seconds(1) == pytest.approx(30.0)
    assert http_server.body_read_seconds(10 * 1024 * 1024) == pytest.approx(40.0)
    assert http_server.body_read_seconds(10**12) == 300.0


def test_one_connection_carries_more_than_one_request(served):
    """A phone reaches the studio through a pipe that pays a fresh handshake for every
    connection. A page that opened one per file and per poll crawled, so the studio keeps
    the connection and answers the next request on it."""
    port = served[1].server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        for _ in range(3):
            connection.sendall(f"GET /api/v1/studio HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            answer = b""
            while b"\r\n\r\n" not in answer:
                answer += connection.recv(65536)
            head, _, body = answer.partition(b"\r\n\r\n")
            length = int(
                next(line for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")).split(b":")[1]
            )
            while len(body) < length:
                body += connection.recv(65536)
            assert head.startswith(b"HTTP/1.1 200")


def test_a_form_with_too_many_fields_is_refused(served):
    """A body under the byte cap can hold hundreds of thousands of tiny fields."""
    body = "&".join(f"f{index}=x" for index in range(http_server.MAX_FORM_FIELDS + 10)).encode()
    status, _, answer = call(served[1], "/generate", body, **{"Content-Type": "application/x-www-form-urlencoded"})

    assert status == 400
    assert "more than" in answer


# ---- The read budget --------------------------------------------------------
# A near-limit clip body is about 93 MB while it arrives, and the JSON decode makes
# more copies from it. The queue's byte cap counts what waits for the GPU, after
# parsing, so the read itself is bounded.


def test_upload_budget_reads_one_large_body_alone():
    budget = http_server.UploadBudget(100)
    assert budget.acquire(60, timeout=0.01)
    started = time.monotonic()
    assert budget.acquire(60, timeout=0.05) is False
    assert time.monotonic() - started >= 0.04
    assert budget.status() == {"limit_bytes": 100, "held_bytes": 60, "readers": 1}


def test_upload_budget_gives_a_waiter_the_room_a_reader_releases():
    budget = http_server.UploadBudget(100)
    assert budget.acquire(80, timeout=0.01)
    release = threading.Timer(0.05, budget.release, args=(80,))
    release.start()
    assert budget.acquire(80, timeout=2) is True
    assert budget.status()["readers"] == 1
    release.join()


def test_upload_budget_admits_a_body_as_large_as_the_whole_budget():
    """A 64 MB clip must not be refused for being big: the budget bounds what waits
    beside it, not what one body may be."""
    budget = http_server.UploadBudget(10)
    assert budget.acquire(10, timeout=0.01)
    budget.release(10)
    assert budget.status() == {"limit_bytes": 10, "held_bytes": 0, "readers": 0}


def test_upload_budget_of_zero_reads_every_body_as_it_arrives():
    """`0` removes the budget, the way it removes the queue's byte cap."""
    budget = http_server.UploadBudget(0)
    assert budget.acquire(1 << 30, timeout=0.01) is True
    budget.release(1 << 30)
    assert budget.status() == {"limit_bytes": 0, "held_bytes": 0, "readers": 0}


def test_upload_budget_refuses_a_negative_limit():
    with pytest.raises(ValueError, match="zero or more"):
        http_server.UploadBudget(-1)


@pytest.fixture
def small_budget():
    """A real server whose read budget holds 8 bytes, so an ordinary body cannot start."""
    backends = {"fake": FakeBackendGateway()}
    rewriters = {name: fast(StubPromptRewriterGateway()) for name in backends}
    studio = assemble_studio(
        backends,
        rewriters,
        "fake",
        ("fake",),
        video_backends={"video-fake": FakeVideoBackend()},
        default_video_id="video-fake",
        visible_video_ids=("video-fake",),
        upload_max_bytes=8,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield studio, server
    server.shutdown()
    server.server_close()


@pytest.fixture
def held_budget(small_budget):
    """The read budget held by one body, the way a slow upload holds it."""
    budget = small_budget[0].handler.read_budget
    assert budget.acquire(20, timeout=0.01)
    yield budget
    budget.release(20)


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/generate", {"Content-Type": "application/x-www-form-urlencoded"}),
        ("/image/normalize", {"Content-Type": "image/png"}),
        ("/video/generate", {"Content-Type": "application/json"}),
    ],
)
def test_a_body_with_no_room_to_be_read_answers_429(small_budget, held_budget, path, headers):
    status, content_type, body = call(small_budget[1], path, b'{"prompt": "a kite"}', **headers)

    assert status == 429
    assert content_type.startswith("application/json")
    assert "Try again in a moment" in json.loads(body)["error"]


def test_a_refused_body_leaves_the_budget_as_it_found_it(small_budget, held_budget):
    """The refusal comes before a byte is read, so nothing is added and the state,
    which the page polls, still answers."""
    assert call(small_budget[1], "/generate", b"prompt=abcdefghij")[0] == 429

    status, _, body = call(small_budget[1], "/api/v1/state")

    assert status == 200
    document = json.loads(body)
    assert document["uploads"] == {"limit_bytes": 8, "held_bytes": 20, "readers": 1}


def test_a_body_that_fails_mid_read_still_returns_its_room(served, monkeypatch):
    """A client that stops sending raises out of the read. The budget sees the release
    in its `finally`, so a failed upload never holds the room another one needs."""
    monkeypatch.setattr(http_server, "REQUEST_READ_TIMEOUT_SECONDS", 0.05, raising=False)
    port = served[1].server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.sendall(
            f"POST /generate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 100\r\n\r\nprompt=".encode()
        )
        assert connection.recv(4096).startswith(b"HTTP/1.1 400")

    assert served[0].handler.read_budget.status() == {
        "limit_bytes": 128 * 1024 * 1024,
        "held_bytes": 0,
        "readers": 0,
    }


class Discard:
    """The handler's own fields, for the body a refused upload drops."""

    def __init__(self, reads):
        self.reads = list(reads)
        self.close_connection = False
        self.connection = SimpleNamespace(gettimeout=lambda: 30.0, settimeout=lambda _: None)
        self.rfile = SimpleNamespace(read1=self.read1)

    def read1(self, size):
        outcome = self.reads.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def discard_with(reads, length):
    handler = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    target = Discard(reads)
    handler._discard_body(target, length)
    return target


def test_a_refused_body_is_dropped_a_chunk_at_a_time():
    target = discard_with([b"a" * 2048, b"b" * 1024], 3072)

    assert target.close_connection is False  # the body ended, and the answer is written


def test_a_refused_body_that_stops_early_closes_the_connection():
    target = discard_with([b"a" * 10, b""], 20)

    assert target.close_connection is True


def test_a_refused_body_that_fails_mid_read_closes_the_connection():
    target = discard_with([OSError("connection reset")], 10)

    assert target.close_connection is True


def test_a_refused_body_that_outlives_its_deadline_closes_the_connection(monkeypatch):
    monkeypatch.setattr(http_server, "body_read_seconds", lambda length: 0.0)

    target = discard_with([b"a" * 10], 10)

    assert target.close_connection is True


def test_a_model_that_is_not_prepared_answers_409_until_its_prepare_operation_ends(tmp_path):
    """The whole path on a real server: the models route, the refusal of a run, the
    prepare as an operation, and the run that the prepare lets through."""
    from studio.l1_entities.model_asset import ModelAsset
    from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway

    weights = tmp_path / "fake-weights"

    class Downloading(FakeBackendGateway):
        """A first load that fetches its weights, as a real engine's does."""

        def load(self):
            super().load()
            weights.mkdir(exist_ok=True)
            (weights / "model.safetensors").write_bytes(b"weights")

    image = Downloading()
    video = FakeVideoBackendGateway("video-fake", "Fake video")
    readiness = FileModelReadinessGateway(
        {
            "fake": (ModelAsset("Weights", str(weights)),),
            "video-fake": (ModelAsset("Weights", str(tmp_path / "video-weights")),),
        },
        tmp_path,
    )
    studio = assemble_studio(
        {"fake": image},
        {"fake": fast(StubPromptRewriterGateway())},
        "fake",
        ("fake",),
        video_backends={"video-fake": video},
        default_video_id="video-fake",
        visible_video_ids=("video-fake",),
        readiness=readiness,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, _, body = call(server, "/api/v1/models")
        assert status == 200
        assert [(one["id"], one["state"]) for one in json.loads(body)["models"]] == [
            ("fake", "missing"),
            ("video-fake", "missing"),
        ]
        assert call(server, "/api/v1/models", **{"X-Studio-Private-Key": "private-test"})[0] == 400
        # The page prepares a model on its first run, so each refusal names the model in a field
        # and the page does not parse the sentence.
        status, _, body = post_json(server, "/api/v1/operations", {"kind": "image", "prompt": "a pear"})
        refusal = json.loads(body)
        assert status == 409 and "--prepare" in refusal["error"]
        assert (refusal["code"], refusal["backend"]) == ("model_not_ready", "fake")
        status, _, body = post_json(server, "/api/v1/videos/generate", {"prompt": "a pear"})
        refusal = json.loads(body)
        assert status == 409 and "video-fake is not downloaded yet" in refusal["error"]
        assert (refusal["code"], refusal["backend"]) == ("model_not_ready", "video-fake")
        status, _, body = post_json(server, "/image/operations", {"kind": "image", "prompt": "a pear"})
        assert status == 409 and json.loads(body)["code"] == "model_not_ready"
        status, _, body = call(server, "/rewrite", b"prompt=a pear&mode=generate")
        refusal = json.loads(body)
        assert refusal["error"].startswith("ModelNotReady: fake is not downloaded yet")
        assert (refusal["code"], refusal["backend"]) == ("model_not_ready", "fake")

        status, _, body = post_json(server, "/api/v1/operations", {"kind": "prepare", "backend": "fake"})
        assert status == 202
        operation = json.loads(body)
        deadline = time.monotonic() + 10
        while studio.operations.get(operation["id"])["status"] != "succeeded" and time.monotonic() < deadline:
            time.sleep(0.01)
        status, _, body = call(server, f"/api/v1/operations/{operation['id']}/result")
        assert json.loads(body) == {"backend": "fake", "state": "ready", "bytes": 7}
        assert image.events[:2] == ["load", "release"]
        assert post_json(server, "/api/v1/operations", {"kind": "image", "prompt": "a pear"})[0] == 202
    finally:
        server.shutdown()
        server.server_close()
        studio.shutdown()


def test_a_source_result_answers_only_the_key_that_owns_it(served):
    """A source that names an earlier result reads it with the caller's key, on the request.
    The fake runtime offers no video-to-audio mode, so a source the caller may read gets past
    the read and meets that refusal, while every other caller gets the missing answer."""
    server = served[1]
    clip_body = {"kind": "video", "prompt": "a pear", "width": 960, "height": 544, "num_frames": 121, "frame_rate": 24}
    status, _, body = post_private(server, "/api/v1/operations", clip_body)
    assert status == 202
    finished = wait_for(server, json.loads(body)["id"], PRIVATE)
    assert finished["status"] == "succeeded"
    clip = finished["id"]
    run = {"kind": "video", "mode": "video_to_audio", "source": {"result_id": clip}}

    status, _, body = post_private(server, "/api/v1/operations", run)
    assert (status, json.loads(body)["error"]) == (400, "This mode is not offered for the selected workspace")
    other = {"Content-Type": "application/json", "X-Studio-Private-Key": "o" * 40}
    for headers in ({"Content-Type": "application/json"}, other):
        status, _, body = call(server, "/api/v1/operations", json.dumps(run).encode(), **headers)
        assert (status, json.loads(body)["error"]) == (404, "The operation expired or does not exist.")
    for path in ("/api/v1/videos/generate", "/video/generate"):
        status, _, body = post_json(server, path, {"prompt": "b", "source": {"result_id": clip}})
        assert (status, json.loads(body)["error"]) == (404, "The operation expired or does not exist.")


def test_a_reference_result_answers_another_caller_exactly_as_a_missing_one(served):
    """A listed reference, a picture and the track read a result as the source does. The answer
    for a result the caller cannot read is byte for byte the answer for one that never existed."""
    server = served[1]
    clip_body = {"kind": "video", "prompt": "a pear", "width": 960, "height": 544, "num_frames": 121, "frame_rate": 24}
    status, _, body = post_private(server, "/api/v1/operations", clip_body)
    assert status == 202
    clip = wait_for(server, json.loads(body)["id"], PRIVATE)["id"]
    other = {"Content-Type": "application/json", "X-Studio-Private-Key": "o" * 40}

    def answer(path, operation_id, field, **headers):
        named = {
            "references": [{"kind": "video", "result_id": operation_id}],
            "pictures": [{"result_id": operation_id}],
            "audio": {"result_id": operation_id},
        }[field]
        run = {"kind": "video", "prompt": "b", field: named}
        status, _, body = call(server, path, json.dumps(run).encode(), **headers)
        return status, body

    for field in ("references", "pictures", "audio"):
        for headers in ({"Content-Type": "application/json"}, other):
            assert answer("/api/v1/operations", clip, field, **headers) == answer(
                "/api/v1/operations", "no-such-operation", field, **headers
            )
        assert answer("/api/v1/operations", clip, field, **other)[0] == 404
        for path in ("/api/v1/videos/generate", "/video/generate"):
            plain = {"Content-Type": "application/json"}
            assert answer(path, clip, field, **plain) == answer(path, "no-such-operation", field, **plain)
            assert answer(path, clip, field, **plain)[0] == 404


def test_a_page_route_body_cannot_forge_where_its_media_came_from(served):
    """The page route runs a body as a video whatever kind it names. Origins a client wrote
    never reach the record, so a malformed one cannot break the run with a 500."""
    import base64
    import io

    from PIL import Image

    server = served[1]
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (20, 40, 60)).save(buffer, format="PNG")
    still = {"name": "a.png", "image": base64.b64encode(buffer.getvalue()).decode("ascii")}
    run = {
        "kind": "image",
        "prompt": "a pear",
        "width": 960,
        "height": 544,
        "num_frames": 121,
        "frame_rate": 24,
        "references": [{**still, "frame_index": 0, "strength": 1.0}],
        "_reference_origins": {"references": [{}]},
    }

    status, _, body = post_json(server, "/api/v1/videos/generate", run)

    assert status == 200, body
    state = json.loads(call(server, "/api/v1/state")[2])
    record = next(one for one in state["operations"] if one["kind"] == "video")
    assert record["references"][0]["origin"] == "upload"


@pytest.mark.parametrize("path", ["/api/v1/videos/generate", "/api/v1/videos/plan", "/video/generate"])
@pytest.mark.parametrize(
    "reference",
    [
        {"kind": ["video"], "result_id": "x"},
        {"kind": {"video": 1}, "result_id": "x"},
        {"kind": ["video"], "name": "a.mp4", "data": "AAAA"},
        {"kind": ["video"], "seconds": 2},
    ],
)
def test_a_reference_kind_that_is_no_string_is_refused_not_a_server_fault(served, path, reference):
    server = served[1]
    run = {"prompt": "a pear", "width": 960, "height": 544, "num_frames": 121, "references": [reference]}

    status, _, body = post_json(server, path, run)

    assert status == 400, body


def test_phone_enrollment_operator_routes_are_local_and_require_approval():
    from unittest.mock import Mock

    connect = Mock()
    connect.status.return_value.running = False
    connect.has_devices.return_value = False
    connect.pairing_status.return_value = {"state": "pending", "requestId": "request-1"}
    connect.pairing_uri.return_value = "open-imagine://pair?v=2&token=fixture"
    handler = http_server.make_handler(
        cast(Any, None), cast(Any, None), connect=connect, allowed_origins=("https://proxy.example",)
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            prefix = "/connect/pair/"
            assert call(server, prefix + "start", b"")[0] == 200
            connect.pairing_start.assert_called_once_with()
            assert json.loads(call(server, prefix + "status")[2]) == connect.pairing_status.return_value
            assert call(server, prefix + "qr.svg")[1] == "image/svg+xml"
            assert call(server, prefix + "status", **{"X-Studio-Private-Key": "k" * 32})[0] == 400
            assert call(server, prefix + "start", b"", Origin="https://proxy.example")[0] == 403
            for headers in (
                {"Host": "proxy.example"},
                {"X-Forwarded-For": "10.0.0.1"},
                {"Sec-Fetch-Site": "cross-site"},
            ):
                assert call(server, prefix + "status", **headers)[0] == 403
            assert call(server, prefix + "approve", b"[]", **{"Content-Type": "application/json"})[0] == 400
            assert call(server, prefix + "approve", b"{}", **{"Content-Type": "application/json"})[0] == 400
            assert (
                call(server, prefix + "approve", b'{"requestId":"request-1"}', **{"Content-Type": "application/json"})[
                    0
                ]
                == 200
            )
            connect.pairing_approve.assert_called_once_with("request-1")
            assert call(server, prefix + "cancel", b"")[0] == 200
            connect.pairing_cancel.assert_called_once_with()
            connect.pairing_start.side_effect = StudioError("No LAN interface is available.")
            assert call(server, prefix + "start", b"")[0] == 409
            connect.status.return_value.running = True
            assert call(server, prefix + "status")[0] == 403
            connect.has_devices.side_effect = StudioError("Cannot read enrolled devices.")
            assert call(server, "/connect/status")[0] == 503
        finally:
            server.shutdown()


def prompt_request(handler, method, path, payload=None, **headers):
    """Dispatch a request through the HTTP handler with an in-memory body and response."""
    body = json.dumps(payload).encode() if payload is not None else b""

    class Stub(handler):
        def __init__(self):
            self.path = path
            self.server = SimpleNamespace(server_address=("127.0.0.1", 8765))
            self.headers = Message()
            self.headers["Host"] = "127.0.0.1:8765"
            self.headers["Content-Type"] = "application/json"
            self.headers["Content-Length"] = str(len(body))
            for key, value in headers.items():
                self.headers[key] = value
            self.rfile = io.BytesIO(body)
            self.connection = Mock()
            self.answer = None

        def _prompt_disconnected(self):
            return False

        def _send_json(self, payload, status=200):
            self.answer = (status, payload)

        def _send_bytes(self, payload, status=200, content_type="", headers=None):
            self.answer = (status, payload)

    request = Stub()
    getattr(request, f"do_{method}")()
    return request.answer


@pytest.fixture
def prompt_profiles():
    profiles = Mock(spec=PromptProfileGateway)
    profiles.profiles.return_value = (PROFILE,)
    profiles.profile_for.return_value = PROFILE
    profiles.guide.return_value = PromptGuide(PROFILE.id, PROFILE.default_mode, "Guide text", (), PROFILE.source)
    return profiles


@pytest.fixture
def prompt_studio(prompt_profiles):
    models = {name: StubLanguageModelGateway(LanguageCapabilities(name, name.title())) for name in ("first", "second")}
    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {},
        "fake",
        ("fake",),
        language_models=models,
        default_language_id="first",
        prompt_profiles=prompt_profiles,
    )
    try:
        yield studio
    finally:
        studio.shutdown()


def test_writer_accepts_a_profile_without_a_video_backend(prompt_studio, prompt_profiles):
    status, body = prompt_request(
        prompt_studio.handler, "POST", "/api/v1/prompts/enhance", {"prompt": "A kite", "profile": PROFILE.id}
    )
    assert status == 200
    assert body["profile"] == PROFILE.id
    assert body["target_model"] == ""
    prompt_profiles.profile_for.assert_not_called()


def test_prompt_routes_describe_enhance_select_and_refine_on_the_shared_model_slot(prompt_studio):
    handler = prompt_studio.handler
    path = "/api/v1/prompts"
    payload = {"prompt": "A kite", "target_model": "minimax_h3"}

    status, described = prompt_request(handler, "GET", path)
    assert status == 200 and described["selected"] == "first"
    assert described["profiles"][0]["id"] == "minimax_h3"
    assert [model["loaded"] for model in described["models"]] == [False, False]

    status, enhanced = prompt_request(handler, "POST", path + "/enhance", payload, **{"X-Studio-Client": "browser"})
    assert status == 200
    assert enhanced["prompt"].startswith("[stub first ENHANCE, 0 picture(s)]")
    assert enhanced["target_mode"] == "t2va"
    assert enhanced["cold_start"] is True
    assert prompt_studio.residency.active_id() == "first"

    status, selected = prompt_request(handler, "POST", path + "/model", {"model": "second"})
    assert status == 200 and selected["selected"] == "second"
    assert [model["loaded"] for model in selected["models"]] == [False, False]

    status, refined = prompt_request(handler, "POST", path + "/refine", {**payload, "instruction": "Make it red"})
    assert status == 200
    assert refined["prompt"].startswith("[stub second REFINE, 0 picture(s)]")
    assert "CHANGE:" not in refined["prompt"]
    assert refined["note"] == "The stub changed nothing."
    assert refined["prompt"].endswith("Instruction:\nMake it red")
    assert prompt_studio.residency.active_id() == "second"

    assert prompt_request(handler, "POST", "/api/v1/memory/release") == (204, b"")
    assert prompt_studio.residency.active_id() is None


@pytest.mark.parametrize("route", ["enhance", "refine", "model"])
def test_posts_to_prompt_routes_refuse_a_private_key_before_claiming_a_model(prompt_studio, route):
    status, body = prompt_request(
        prompt_studio.handler, "POST", f"/api/v1/prompts/{route}", {}, **{http_server.PRIVATE_KEY_HEADER: "p" * 32}
    )

    assert (status, body) == (400, {"error": http_server.PRIVATE_KEY_ELSEWHERE})
    assert prompt_studio.residency.active_id() is None


def test_disconnecting_stops_the_prompt_writer_and_releases_the_shared_slot(prompt_studio, monkeypatch):
    started, stopped = threading.Event(), threading.Event()
    generate = StubLanguageModelGateway.generate

    def write(self, system, user, images, max_tokens, should_stop):
        if "A slow kite" in user:
            started.set()
            for _ in range(300):
                if should_stop():
                    stopped.set()
                    raise Cancelled("stopped")
                time.sleep(0.01)
            raise AssertionError("The writer did not see the HTTP disconnect")
        return generate(self, system, user, images, max_tokens, should_stop)

    monkeypatch.setattr(StubLanguageModelGateway, "generate", write)
    path = "/api/v1/prompts/enhance"
    payload = {"prompt": "A slow kite", "target_model": "minimax_h3"}
    with ThreadingHTTPServer(("127.0.0.1", 0), prompt_studio.handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            body = json.dumps(payload).encode()
            with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                client.sendall(
                    f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode()
                    + body
                )
                assert started.wait(2)
            assert stopped.wait(2)
            quick = json.dumps({**payload, "prompt": "A blue kite"}).encode()
            for _ in range(100):
                status, _, answer = call(server, path, quick, **{"Content-Type": "application/json"})
                if status != 409:
                    break
                time.sleep(0.01)
            assert status == 200, answer
        finally:
            server.shutdown()
            thread.join()


def test_get_prompts_refuses_a_private_key_before_describing_models(prompt_studio, prompt_profiles):
    status, body = prompt_request(
        prompt_studio.handler, "GET", "/api/v1/prompts", **{http_server.PRIVATE_KEY_HEADER: "p" * 32}
    )

    assert (status, body) == (400, {"error": http_server.PRIVATE_KEY_ELSEWHERE})
    prompt_profiles.profiles.assert_not_called()


def test_enhance_answers_503_when_the_prompt_guide_is_unavailable(prompt_studio, prompt_profiles):
    message = "The MiniMax H3 guide could not be fetched."
    prompt_profiles.guide.side_effect = GuideUnavailable(message)

    status, body = prompt_request(
        prompt_studio.handler, "POST", "/api/v1/prompts/enhance", {"prompt": "A kite", "target_model": "minimax_h3"}
    )

    assert (status, body) == (503, {"error": message})
    assert prompt_studio.residency.active_id() is None


@pytest.mark.parametrize("method, suffix", [("GET", ""), ("POST", "/enhance")])
def test_prompt_routes_report_when_the_prompt_assistant_is_unavailable(method, suffix):
    studio = assemble_studio({"fake": FakeBackendGateway()}, {}, "fake", ("fake",))
    try:
        status, body = prompt_request(studio.handler, method, "/api/v1/prompts" + suffix, {})
    finally:
        studio.shutdown()

    assert status == 503
    assert "The Prompt Assistant is not configured" in body["error"]


def test_a_prompt_answer_to_a_caller_that_left_mid_send_closes_the_connection(prompt_studio):
    handler = prompt_studio.handler.__new__(prompt_studio.handler)
    handler.close_connection = False
    handler._api_result = lambda run: ({"prompt": "A kite."}, 200)
    handler._prompt_disconnected = lambda: False

    def send(body, status):
        raise BrokenPipeError

    handler._send_json = send

    handler._run_prompt_request("enhance")

    assert handler.close_connection is True


def test_a_socket_that_cannot_be_polled_reads_as_a_disconnected_caller(prompt_studio):
    handler = prompt_studio.handler.__new__(prompt_studio.handler)
    connection = Mock()
    connection.fileno.side_effect = OSError("bad file descriptor")
    handler.connection = connection

    assert handler._prompt_disconnected() is True


def phone_server(handler, studio_port: int) -> http_server.StudioHTTPServer:
    """The listener the pipe forwards to. The phone names the studio port in its Host header,
    because it binds that port on its own side."""
    server = http_server.StudioHTTPServer(("127.0.0.1", 0), handler)
    server.phone_host_port = studio_port
    server.expire = lambda: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_the_phone_listener_serves_the_page_with_its_flag_and_no_connect_route(served):
    studio, owner = served[0], served[1]
    studio_port = owner.server_address[1]
    phone = phone_server(studio.handler, studio_port)
    try:
        host = {"Host": f"127.0.0.1:{studio_port}"}
        code, _, page = call(phone, "/old", **host)
        assert code == 200 and "data-phone-view" in page
        assert "data-phone-view" not in call(owner, "/old")[2]
        assert call(phone, "/", **host) == call(owner, "/")
        assert call(phone, "/app.js", **host)[0] == 200
        assert call(phone, "/api/v1/studio", **host)[0] == 200
        assert call(phone, "/page/page.css", **host)[0] == 200
        assert call(phone, "/", Host=f"127.0.0.1:{phone.server_address[1]}")[0] == 403
        for path in ("/connect/status", "/connect/devices", "/connect/qr.svg", "/connect/pair/status"):
            assert call(phone, path, **host)[0] == 403, path
        for path in ("/connect/start", "/connect/stop", "/connect/refresh", "/connect/pair/start"):
            assert call(phone, path, b"", **host)[0] == 403, path
        assert call(phone, "/connect/devices/remove", b"{}", **host, **{"Content-Type": "application/json"})[0] == 403
    finally:
        phone.shutdown()
        phone.server_close()


def test_the_phone_listener_refuses_every_connect_route_even_with_a_transport():
    connect = Mock()
    connect.status.return_value.running = True
    connect.has_devices.return_value = True
    handler = http_server.make_handler(cast(Any, None), cast(Any, None), connect=connect)
    phone = phone_server(handler, 8765)
    try:
        host = {"Host": "127.0.0.1:8765"}
        assert call(phone, "/connect/status", **host)[0] == 403
        assert call(phone, "/connect/stop", b"", **host)[0] == 403
        assert call(phone, "/connect/refresh", b"", **host)[0] == 403
        connect.stop.assert_not_called()
        connect.refresh.assert_not_called()
    finally:
        phone.shutdown()
        phone.server_close()


def test_health_names_this_host(served):
    code, _, body = call(served[1], "/api/v1/health")
    assert code == 200
    assert json.loads(body) == {"ok": True, "host": socket.gethostname()}


def test_the_device_route_lists_paired_phones():
    phones = [{"key": "a" * 64, "label": "Pixel 9", "fingerprint": "abc", "source": "paired"}]

    class Fake:
        def devices(self):
            return []

        def paired_devices(self):
            return phones

    stub = _connect_stub(Fake())
    stub._connect_devices()
    assert json.loads(stub.sent[0][0])["phones"] == phones
    stub = _connect_stub(None)
    stub._connect_devices()
    assert json.loads(stub.sent[0][0])["phones"] == []


def test_removing_a_phone_is_a_local_operator_action():
    connect = Mock()
    connect.paired_devices.return_value = []
    handler = http_server.make_handler(cast(Any, None), cast(Any, None), connect=connect)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            route = "/connect/devices/remove"
            json_type = {"Content-Type": "application/json"}
            body = json.dumps({"key": "a" * 64}).encode()
            code, _, answer = call(server, route, body, **json_type)
            assert code == 200 and json.loads(answer) == {"phones": []}
            connect.remove_device.assert_called_once_with("a" * 64)
            for bad in (b"[]", b"{}", b'{"key": 3}'):
                assert call(server, route, bad, **json_type)[0] == 400
            for headers in ({"X-Forwarded-For": "10.0.0.1"}, {"Sec-Fetch-Site": "cross-site"}):
                assert call(server, route, body, **json_type, **headers)[0] == 403
            connect.remove_device.side_effect = StudioError("This phone is not paired.")
            code, _, answer = call(server, route, body, **json_type)
            assert code == 409 and "not paired" in answer
            assert call(server, route, body, **json_type, **{"X-Studio-Private-Key": "k" * 32})[0] == 400
        finally:
            server.shutdown()
    disabled = http_server.make_handler(cast(Any, None), cast(Any, None))
    with ThreadingHTTPServer(("127.0.0.1", 0), disabled) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            assert call(server, "/connect/devices/remove", b"{}", **{"Content-Type": "application/json"})[0] == 404
        finally:
            server.shutdown()
