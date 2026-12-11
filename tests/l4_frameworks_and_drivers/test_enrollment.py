import hashlib
import http.client
import json
import ssl
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest

from studio.l4_frameworks_and_drivers import enrollment


def test_pinned_pairing_listener_limits_requests_and_releases_only_after_approval(monkeypatch):
    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    invite = enrollment.Enrollment.start("openimagine")
    try:
        query = parse_qs(urlsplit(invite.uri).query)
        key = "12" * 32
        request = {"token": query["token"][0], "publicKey": key, "label": "My phone"}

        def post(path, data, *, content_type="application/json", headers=None):
            conn = http.client.HTTPSConnection(
                query["host"][0], int(query["port"][0]), context=ssl._create_unverified_context(), timeout=3
            )
            try:
                conn.connect()
                certificate = conn.sock.getpeercert(binary_form=True)
                assert certificate and hashlib.sha256(certificate).hexdigest() == query["pin"][0]
                body = data if isinstance(data, bytes) else json.dumps(data)
                conn.request("POST", path, body, {"Content-Type": content_type, **(headers or {})})
                result = conn.getresponse()
                return result.status, json.loads(result.read())
            finally:
                conn.close()

        assert invite.dashboard()["state"] == "waiting"
        assert post("/api/v1/state", {})[0] == 404
        assert post("/pair/request", dict(request, token="wrong"))[0] == 403
        assert post("/pair/request", request, headers={"Origin": "https://example.org"})[0] == 403
        assert post("/pair/request", request, content_type="text/plain")[0] == 400
        assert post("/pair/request", b"")[0] == 400
        assert post("/pair/request", b"x")[0] == 400
        assert post("/pair/request", [1])[0] == 400
        assert post("/pair/request", dict(request, publicKey="wrong"))[0] == 400
        assert post("/pair/request", dict(request, label=""))[0] == 400
        code, first = post("/pair/request", request)
        assert code == 200
        assert first["state"] == "pending"
        assert first["fingerprint"] == hashlib.sha256(bytes.fromhex(key)).hexdigest()[:12]
        assert post("/pair/request", dict(request, publicKey="ab" * 32))[0] == 409
        assert post("/pair/request", request)[0] == 409
        status_request = {k: first[k] for k in ("requestId", "receipt")}
        assert post("/pair/status", dict(status_request, receipt="wrong"))[0] == 403
        assert post("/pair/status", status_request) == (200, {"state": "pending"})
        assert invite.dashboard()["label"] == "My phone"
        with pytest.raises(enrollment.EnrollmentError):
            invite.approve("not-this-request", lambda _: "invalid")
        grants = []

        def grant(public_key):
            grants.append(public_key)
            return "openimagine://pair?v=1&ticket=test"

        invite.approve(first["requestId"], grant)
        invite.approve(first["requestId"], grant)
        with pytest.raises(enrollment.EnrollmentError):
            _ = invite.uri
        assert grants == [key]
        assert post("/pair/status", status_request) == (
            200,
            {"state": "approved", "pairUri": "openimagine://pair?v=1&ticket=test"},
        )
        assert invite.dashboard()["state"] == "approved"
        assert post("/pair/request", request)[0] == 409
    finally:
        invite.close()
    assert invite.dashboard()["state"] == "expired"


def test_pairing_uses_a_reachable_private_interface(monkeypatch):
    probe = MagicMock()
    probe.__enter__.return_value = probe
    monkeypatch.setattr(enrollment.socket, "socket", lambda *args: probe)
    probe.getsockname.return_value = ("192.168.1.8", 1234)
    assert enrollment._lan_ipv4() == "192.168.1.8"
    probe.getsockname.return_value = ("127.0.0.1", 1234)
    with pytest.raises(enrollment.EnrollmentError, match="same local network"):
        enrollment._lan_ipv4()


def test_tls_setup_failure_closes_the_new_listener(monkeypatch):
    context = MagicMock()
    context.wrap_socket.side_effect = OSError("socket closed")
    instance = MagicMock()
    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    monkeypatch.setattr(enrollment, "_tls", lambda: (context, "pin"))
    monkeypatch.setattr(enrollment, "_PairServer", lambda *args: instance)
    with pytest.raises(enrollment.EnrollmentError, match="Could not open pairing"):
        enrollment.Enrollment.start("openimagine")
    instance.server_close.assert_called_once_with()


def test_listener_drops_new_requests_when_its_workers_are_busy():
    server = MagicMock()
    server._slots.acquire.return_value = False
    enrollment._PairServer.process_request(server, "request", "client")
    server.shutdown_request.assert_called_once_with("request")
    enrollment._PairServer.handle_error(server, "request", "client")


def test_closed_invite_cannot_be_scanned_or_approved():
    invite = enrollment.Enrollment("openimagine")
    invite.close()
    with pytest.raises(enrollment.EnrollmentError, match="expired"):
        _ = invite.uri
