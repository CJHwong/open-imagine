"""HTTP/API coverage for ACE streaming, retake, FLAC, plan JSON, examples and score tools."""

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.capabilities import ace_music_capabilities
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l3_interface_adapters.gateways.stub.music_backend_gateway import StubMusicBackendGateway
from studio.l4_frameworks_and_drivers.main import assemble_studio
from tests.support.fakes import FakeBackendGateway

BACKEND = "ace_music_v1_flash"
SCORE = (
    "X:1\nT:Test\nM:4/4\nL:1/4\nQ:1/4=120\n"
    'V:Vocal name="Vocal"\nV:Ins name="Ins"\nK:C\n'
    'V:Vocal\n"C"CDEF|GABc|\n'
    "V:Ins\nC,2E,2|G,2B,2|\n"
)
BASE = {"kind": "music", "backend": BACKEND, "style": "piano", "lyrics": "[Verse]\nhello", "seed": 7}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr("studio.l3_interface_adapters.gateways.stub.music_backend_gateway.time.sleep", lambda _: None)
    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": NoPromptRewriterGateway()},
        "fake",
        ("fake",),
        music_backends={BACKEND: StubMusicBackendGateway(ace_music_capabilities(), seconds_per_step=0)},
        default_music_id=BACKEND,
        visible_music_ids=(BACKEND,),
    )
    http = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{http.server_port}"

    def request(path, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else None
        header = {"Content-Type": "application/json", **(headers or {})}
        try:
            answer = urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=header))
        except urllib.error.HTTPError as error:
            answer = error
        raw = answer.read()
        content = answer.headers.get("Content-Type", "")
        if "ndjson" in content:
            body_value = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
        elif "json" in content:
            body_value = json.loads(raw)
        else:
            body_value = raw
        return answer.status, answer.headers, body_value

    yield request
    http.shutdown()
    thread.join()
    http.server_close()
    studio.shutdown()


def wait(server, operation_id, headers=None):
    for _ in range(200):
        _, _, record = server(f"/api/v1/operations/{operation_id}", headers=headers)
        if record.get("status") in ("succeeded", "failed", "cancelled"):
            return record
        time.sleep(0.01)
    raise AssertionError("operation did not finish")


def test_generate_streams_audio_chunks_and_reports_plan_and_loop_depth(server):
    status, _, operation = server("/api/v1/operations", {**BASE, "loop_depth": 3})
    assert status == 202
    record = wait(server, operation["id"])
    assert record["status"] == "succeeded"
    status, headers, lines = server(f"/api/v1/operations/{operation['id']}/stream")
    assert status == 200 and "ndjson" in headers["Content-Type"]
    audio = [line for line in lines if line.get("type") == "audio"]
    assert len(audio) == 2 and audio[0]["start"] == 0 and audio[0]["end"] == 2400
    assert audio[0]["sample_rate"] == 48000 and audio[0]["format"] == "s16le"
    assert lines[-1] == {"type": "end", "status": "succeeded", "error": ""}
    assert server(f"/api/v1/operations/{operation['id']}/stream?after=1")[2][0]["start"] == 2400
    assert server(f"/api/v1/operations/{operation['id']}/stream?after=bad")[0] == 400
    assert server(f"/api/v1/operations/{operation['id']}/stream?after=-1")[0] == 400
    metadata = server(f"/api/v1/operations/{operation['id']}/metadata")[2]
    assert metadata["metadata"]["loop_depth"] == 3
    assert metadata["metadata"]["session_id"] == "stub-session-7"
    assert metadata["metadata"]["plan"]["seed"] == 7 and metadata["metadata"]["plan"]["style"] == "piano"


def test_private_stream_is_hidden_from_other_callers(server):
    key = "k" * 40
    status, _, operation = server("/api/v1/operations", {**BASE, "mode": "plan"}, headers={"X-Studio-Private-Key": key})
    assert status == 202
    wait(server, operation["id"], headers={"X-Studio-Private-Key": key})
    assert server(f"/api/v1/operations/{operation['id']}/stream")[0] == 404
    status, _, lines = server(
        f"/api/v1/operations/{operation['id']}/stream", headers={"X-Studio-Private-Key": "wrong" * 8}
    )
    assert status == 404
    status, _, lines = server(f"/api/v1/operations/{operation['id']}/stream", headers={"X-Studio-Private-Key": key})
    assert status == 200 and lines[-1]["status"] == "succeeded"
    assert server(f"/api/v1/operations/{operation['id']}/plan")[0] == 404
    assert server(f"/api/v1/operations/{operation['id']}/plan", headers={"X-Studio-Private-Key": key})[0] == 200


def test_flac_and_plan_exports(server):
    status, headers, _ = server("/api/v1/music/generate", BASE)
    assert status == 200
    owner = headers["X-Studio-Operation"]
    status, response_headers, flac = server(f"/api/v1/operations/{owner}/flac")
    assert status == 200 and response_headers["Content-Type"] == "audio/flac"
    assert flac[:4] == b"fLaC" and len(flac) > 100
    plan = server(f"/api/v1/operations/{owner}/plan")[2]
    assert plan["plan_version"] == 1 and plan["style"] == "piano" and plan["seed"] == 7
    assert plan["seconds"] == 0.1 and "score" in plan
    status, _, operation = server("/api/v1/operations", {**BASE, "mode": "plan"})
    assert status == 202
    wait(server, operation["id"])
    plan = server(f"/api/v1/operations/{operation['id']}/plan")[2]
    assert plan["score"] and plan["mode"] == "plan"


def test_retake_runs_from_a_session_and_refuses_bad_source_fields(server):
    status, _, operation = server(
        "/api/v1/operations",
        {**BASE, "mode": "retake", "retake_of": "stub-session-7", "retake_seconds": 0.05, "seed": 8},
    )
    assert status == 202
    record = wait(server, operation["id"])
    assert record["status"] == "succeeded"
    metadata = server(f"/api/v1/operations/{operation['id']}/metadata")[2]
    assert metadata["metadata"]["mode"] == "retake" and metadata["metadata"]["retake"] == {"kind": "time"}
    for patch in (
        {"retake_of": ""},
        {"retake_of": "bad token"},
        {"retake_seconds": None, "retake_abc_prefix": ""},
        {"retake_seconds": 1, "retake_abc_prefix": SCORE},
        {"retake_seconds": float("nan")},
        {"retake_seconds": -1},
    ):
        assert server("/api/v1/operations", {**BASE, "mode": "retake", **patch})[0] == 400
    assert server("/api/v1/operations", {**BASE, "retake_of": "token"})[0] == 400
    assert (
        server("/api/v1/operations", {**BASE, "mode": "retake", "retake_of": "x", "retake_abc_prefix": SCORE})[0] == 202
    )


def test_loop_depth_and_score_shift_validation(server):
    assert server("/api/v1/operations", {**BASE, "loop_depth": 4})[0] == 400
    assert server("/api/v1/operations", {**BASE, "score_semitones": 1})[0] == 400
    assert server("/api/v1/operations", {**BASE, "abc": SCORE, "score_semitones": 1})[0] == 202


def test_music_examples_endpoint_and_bad_filters(server):
    status, _, data = server("/api/v1/music/examples")
    assert status == 200 and data["total"] == 200 and data["count"] == 200
    status, _, data = server("/api/v1/music/examples?language=ja&source=builtin")
    assert status == 200 and data["count"] <= 200 and all(row["language"] == "ja" for row in data["examples"])
    assert server("/api/v1/music/examples?bad=1")[0] == 400
    assert server("/api/v1/music/examples?language=" + "x" * 201)[0] == 400


def test_score_transform_and_mashup_endpoints(server):
    status, _, body = server("/api/v1/music/score/transform", {"abc": SCORE, "score_semitones": 2, "score_octaves": 1})
    assert status == 200 and "K:D" in body["abc"] and "defg" in body["abc"]
    status, _, body = server(
        "/api/v1/music/score/mashup",
        {"melody_abc": SCORE, "accompaniment_abc": "X:1\nM:4/4\nL:1/4\nQ:1/4=120\nK:C\nGABc|\n"},
    )
    assert status == 200 and "T:Mashup" in body["abc"]
    assert server("/api/v1/music/score/transform", {"abc": ""})[0] == 400
    assert server("/api/v1/music/score/transform", {"abc": SCORE, "score_semitones": 13})[0] == 400
    assert server("/api/v1/music/score/transform", {"abc": SCORE, "extra": 1})[0] == 400
    assert server("/api/v1/music/score/mashup", {"melody_abc": SCORE})[0] == 400
    assert server("/api/v1/music/score/mashup", {"melody_abc": 1, "accompaniment_abc": 2})[0] == 400
    assert server("/api/v1/music/score/mashup", {"melody_abc": "K:G\nG|", "accompaniment_abc": "K:C\nC|"})[0] == 400


def test_stream_plan_and_flac_refuse_non_music_or_missing_audio(server):
    status, _, operation = server("/api/v1/operations", {"kind": "image", "prompt": "a tree"})
    assert status == 202
    wait(server, operation["id"])
    status, _, lines = server(f"/api/v1/operations/{operation['id']}/stream")
    assert status == 200 and lines == [{"type": "end", "status": "succeeded", "error": ""}]
    assert server(f"/api/v1/operations/{operation['id']}/plan")[0] == 400
    assert server(f"/api/v1/operations/{operation['id']}/flac")[0] == 400
    status, _, plan = server("/api/v1/operations", {**BASE, "mode": "plan"})
    assert status == 202
    wait(server, plan["id"])
    assert server(f"/api/v1/operations/{plan['id']}/flac")[0] == 400


def test_cancel_during_a_streamed_run_finishes_the_stream_as_cancelled(monkeypatch):
    import time
    from http.server import ThreadingHTTPServer

    from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
    from studio.l3_interface_adapters.gateways.stub.music_backend_gateway import StubMusicBackendGateway
    from studio.l4_frameworks_and_drivers.main import assemble_studio
    from tests.support.fakes import FakeBackendGateway

    studio = assemble_studio(
        {"fake": FakeBackendGateway()},
        {"fake": NoPromptRewriterGateway()},
        "fake",
        ("fake",),
        music_backends={BACKEND: StubMusicBackendGateway(ace_music_capabilities(), seconds_per_step=0.02)},
        default_music_id=BACKEND,
        visible_music_ids=(BACKEND,),
    )
    http = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{http.server_port}"

    def call(path, body=None, method=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            base + path,
            data=data,
            method=method or ("POST" if body is not None else "GET"),
            headers={"Content-Type": "application/json"},
        )
        try:
            answer = urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as error:
            answer = error
        raw = answer.read()
        content = answer.headers.get("Content-Type", "")
        if "ndjson" in content:
            return answer.status, [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
        return answer.status, json.loads(raw) if "json" in content else raw

    try:
        status, operation = call("/api/v1/operations", BASE)
        assert status == 202
        call(f"/api/v1/operations/{operation['id']}/cancel", {}, "POST")
        for _ in range(300):
            status, record = call(f"/api/v1/operations/{operation['id']}")
            if record["status"] in ("cancelled", "failed", "succeeded"):
                break
            time.sleep(0.01)
        assert record["status"] == "cancelled"
        status, lines = call(f"/api/v1/operations/{operation['id']}/stream")
        assert status == 200 and lines[-1]["status"] == "cancelled"
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
        studio.shutdown()


def test_music_examples_needs_an_api_and_stream_write_errors_end_quietly():
    from types import SimpleNamespace
    from typing import Any, cast
    from unittest.mock import Mock

    from studio.l4_frameworks_and_drivers import http_server

    handler_type: Any = cast(Any, http_server.make_handler(cast(Any, None), cast(Any, None)))
    handler: Any = handler_type.__new__(handler_type)
    sent = []
    handler._send_json = lambda body, status=200: sent.append((body, status))
    handler._music_examples({})
    assert sent[-1][1] == 503

    def make_handler(writes):
        instance: Any = handler_type.__new__(handler_type)
        instance.connection = Mock()
        instance.send_response = Mock()
        instance.send_header = Mock()
        instance.end_headers = Mock()
        instance.wfile = SimpleNamespace(write=writes, flush=Mock())
        return instance

    def broken_write(data):
        raise BrokenPipeError

    broken = make_handler(broken_write)
    broken._send_music_stream([{"type": "audio"}])

    calls = []

    def end_write(data):
        calls.append(data)
        if data == b"0\r\n\r\n":
            raise OSError("closed")

    ending = make_handler(end_write)
    ending._send_music_stream([])
    assert calls == [b"0\r\n\r\n"]
