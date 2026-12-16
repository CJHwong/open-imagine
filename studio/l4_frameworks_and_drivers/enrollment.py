"""A temporary, certificate-pinned HTTPS listener for one device enrollment."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode


class EnrollmentError(ValueError):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _lan_ipv4() -> str:
    # UDP connect asks the routing table for its source address without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        address = ipaddress.IPv4Address(probe.getsockname()[0])
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")
    if not any(address in ipaddress.ip_network(net) for net in networks):
        raise EnrollmentError("Connect the host and phone to the same local network.")
    return str(address)


def _tls() -> tuple[ssl.SSLContext, str]:
    with tempfile.TemporaryDirectory() as directory:
        key, cert = (Path(directory) / name for name in ("key.pem", "cert.pem"))
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-sha256",
                "-days",
                "1",
                "-subj",
                "/CN=Phone pairing",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        der = ssl.PEM_cert_to_DER_cert(cert.read_text("ascii"))
        return context, hashlib.sha256(der).hexdigest()


class _PairServer(ThreadingHTTPServer):
    """Bound concurrent TLS handshakes and request workers for this small listener."""

    def __init__(self, address, handler):
        self._slots = threading.BoundedSemaphore(8)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request, client_address):
        # A TLS client can disconnect mid-handshake. Never log its request or receipt.
        pass


class Enrollment:
    """The desktop owns approve/close. The phone can only submit a key and collect its receipt."""

    def __init__(self) -> None:
        self._invitation_id = secrets.token_urlsafe(16)
        self._token = secrets.token_urlsafe(32)
        self._lock = threading.RLock()
        self._deadline = time.monotonic() + 120
        self._request_id = ""
        self._receipt = ""
        self._key = ""
        self._label = ""
        self._fingerprint = ""
        self._result = ""
        self._uri = ""
        self._thread: threading.Thread | None = None
        self._on_request: Callable[[str, str], None] | None = None

    @classmethod
    def start(cls, scheme: str, on_request: Callable[[str, str], None] | None = None) -> Enrollment:
        """`on_request` hears the label and fingerprint of the phone that claims the invitation."""
        invite = cls()
        invite._on_request = on_request
        try:
            host = _lan_ipv4()
            tls, pin = _tls()
            server = _PairServer((host, 0), invite._handler())
            try:
                server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            except OSError:
                server.server_close()
                raise
        except (OSError, subprocess.SubprocessError) as error:
            raise EnrollmentError("Could not open pairing. Check the local network and OpenSSL.") from error
        params = urlencode({"v": 2, "host": host, "port": server.server_port, "token": invite._token, "pin": pin})
        invite._uri = f"{scheme}://pair?{params}"
        server.timeout = 0.25
        invite._thread = threading.Thread(target=invite._serve, args=(server,), daemon=True)
        invite._thread.start()
        return invite

    def _serve(self, server: _PairServer) -> None:
        with server:
            while self.dashboard()["state"] != "expired":
                server.handle_request()

    def _check_time(self) -> None:
        if self._deadline <= time.monotonic():
            raise EnrollmentError("The pairing invitation has expired.", 410)

    @property
    def uri(self) -> str:
        with self._lock:
            self._check_time()
            if self._result:
                raise EnrollmentError("This invitation has already been used.")
            return self._uri

    def dashboard(self) -> dict:
        with self._lock:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                return {"state": "expired", "expiresIn": 0}
            state = "approved" if self._result else "pending" if self._request_id else "waiting"
            result = {"state": state, "expiresIn": int(remaining) + 1, "invitationId": self._invitation_id}
            if self._request_id:
                result.update(requestId=self._request_id, label=self._label, fingerprint=self._fingerprint)
            return result

    def _request(self, data: dict) -> dict:
        with self._lock:
            self._check_time()
            if not _match(data.get("token"), self._token):
                raise EnrollmentError("Invalid invitation.", 403)
            key, label = data.get("publicKey"), data.get("label")
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
                raise EnrollmentError("Invalid public key.", 400)
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80 or not label.isprintable():
                raise EnrollmentError("Invalid device name.", 400)
            if self._request_id:
                raise EnrollmentError("This invitation has already been claimed.")
            self._key = key
            self._label = label.strip()
            self._fingerprint = hashlib.sha256(bytes.fromhex(key)).hexdigest()[:12]
            self._request_id = secrets.token_urlsafe(16)
            self._receipt = secrets.token_urlsafe(32)
            if self._on_request is not None:
                self._on_request(self._label, self._fingerprint)
            return {
                "state": "pending",
                "requestId": self._request_id,
                "receipt": self._receipt,
                "fingerprint": self._fingerprint,
            }

    def _status(self, data: dict) -> dict:
        with self._lock:
            self._check_time()
            if (
                not self._receipt
                or not _match(data.get("receipt"), self._receipt)
                or not _match(data.get("requestId"), self._request_id)
            ):
                raise EnrollmentError("Invalid receipt.", 403)
            return {"state": "approved", "pairUri": self._result} if self._result else {"state": "pending"}

    def approve(self, request_id: str, grant: Callable[[str], str]) -> None:
        with self._lock:
            self._check_time()
            if not self._request_id or not _match(request_id, self._request_id):
                raise EnrollmentError("This pairing request is no longer pending.")
            if not self._result:
                self._result = grant(self._key)
                self._deadline = time.monotonic() + 30

    def close(self) -> None:
        with self._lock:
            self._deadline = 0
            self._receipt = self._result = self._token = self._uri = ""
        if self._thread is not None:
            self._thread.join()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        invite = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 3

            def log_message(self, format, *args):
                pass

            def do_POST(self):
                try:
                    if self.path not in ("/pair/request", "/pair/status"):
                        raise EnrollmentError("Unknown pairing operation.", 404)
                    if self.headers.get("Origin") is not None or self.headers.get("X-Studio-Private-Key") is not None:
                        raise EnrollmentError("Pairing requires the phone app.", 403)
                    if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                        raise EnrollmentError("Send a JSON object.", 400)
                    lengths = self.headers.get_all("Content-Length", [])
                    if (
                        len(lengths) != 1
                        or not re.fullmatch(r"[0-9]{1,4}", lengths[0])
                        or not 0 < int(lengths[0]) <= 2048
                    ):
                        raise EnrollmentError("Invalid pairing request size.", 400)
                    data = json.loads(self.rfile.read(int(lengths[0])))
                    if not isinstance(data, dict):
                        raise EnrollmentError("Send a JSON object.", 400)
                    result = invite._request(data) if self.path == "/pair/request" else invite._status(data)
                    status = 200
                except EnrollmentError as error:
                    status, result = error.status, {"error": str(error)}
                except (ValueError, UnicodeError, RecursionError):
                    status, result = 400, {"error": "Invalid JSON."}
                encoded = json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(encoded)

        return Handler


def _match(candidate: object, expected: str) -> bool:
    return isinstance(candidate, str) and candidate.isascii() and hmac.compare_digest(candidate, expected)
