"""Share the studio with a phone over a dumbpipe ticket.

A transport publishes a ticket that locates the studio. The listener accepts only
enrolled device keys. The host identity file is owner-only and its key is never logged.
"""

import contextlib
import hashlib
import io
import json
import os
import platform
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import qrcode
import qrcode.image.svg

from studio.l1_entities.errors import StudioError
from studio.l4_frameworks_and_drivers.enrollment import Enrollment, EnrollmentError

TICKET = re.compile(r"\b(?:endpoint|node)[A-Za-z0-9]+")
TICKET_MIN_LENGTH = 40
PAIR_SCHEME = "openimagine"
BUNDLED_DIRECTORY = Path(__file__).with_name("bin")
PLAIN_BINARY_NAME = "openimagine-pipe"
BUNDLED_BINARY = BUNDLED_DIRECTORY / PLAIN_BINARY_NAME
# The listener appends a line per connection event, a few hundred a day. Past this size the log
# moves to `pipe.log.1` when the listener starts, so the two files stay under 2 MB together.
PIPE_LOG_LIMIT = 1_000_000


def bundled_binary() -> Path:
    """The build for this machine, else the plain name a local cargo build leaves.

    The tree carries one build per platform that runs the studio. A binary from another
    platform fails with "Exec format error", which reads as a broken transport rather
    than as a build that is not here.
    """
    here = f"{PLAIN_BINARY_NAME}-{platform.system().lower()}-{platform.machine().lower()}"
    for name in (here, PLAIN_BINARY_NAME):
        candidate = BUNDLED_DIRECTORY / name
        if candidate.is_file():
            return candidate
    return BUNDLED_DIRECTORY / PLAIN_BINARY_NAME


@dataclass(frozen=True)
class ConnectStatus:
    enabled: bool
    running: bool
    transport: str
    ticket: str
    port: int
    error: str = ""


class ConnectTransport(Protocol):
    def has_devices(self) -> bool: ...
    def pairing_start(self) -> None: ...
    def pairing_status(self) -> dict: ...
    def pairing_uri(self) -> str: ...
    def pairing_approve(self, request_id: str) -> None: ...
    def pairing_cancel(self) -> None: ...
    def devices(self) -> list[dict[str, object]]: ...
    def paired_devices(self) -> list[dict[str, object]]: ...
    def remove_device(self, key: str) -> None: ...
    def preflight(self) -> None: ...
    def start(self) -> ConnectStatus: ...
    def refresh(self) -> ConnectStatus: ...
    def stop(self) -> None: ...
    def status(self) -> ConnectStatus: ...


class DumbpipeTransport:
    """Run `dumbpipe` for this studio. One listener owns the GPU's front door."""

    name = "dumbpipe"

    def __init__(
        self,
        binary: str | None,
        identity_path: Path,
        studio_port: int,
        *,
        phone_port: int | None = None,
        allow: tuple[str, ...] = (),
        settle: float = 0.3,
        wait: float = 5.0,
    ):
        self._binary = str(binary or bundled_binary())
        self._identity_path = identity_path
        self._studio_port = studio_port
        # The listener forwards here. The phone still binds `studio_port` on its own side,
        # because the pairing link names it, so a saved pairing keeps working.
        self._phone_port = phone_port or studio_port
        self._allow = allow
        self._device_dir = identity_path.with_name(identity_path.name + ".phones")
        # Names and pairing times, beside the key files. The key files alone decide who
        # may connect, so a lost or broken record only loses the names.
        self._record_path = identity_path.with_name(identity_path.name + ".phones.json")
        self._log_path = identity_path.parent / "pairing.log"
        self._enrollment: Enrollment | None = None
        self._settle = settle
        self._wait = wait
        self._lock = threading.RLock()
        self._listener: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._devices: dict[str, dict] = {}
        self._ticket = ""
        self._error = ""

    @contextlib.contextmanager
    def _device_directory(self, *, create: bool = False) -> Generator[int | None]:
        if create:
            self._device_dir.mkdir(mode=0o700, exist_ok=True)
        try:
            fd = os.open(self._device_dir, os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            yield None
            return
        try:
            attrs = os.fstat(fd)
            if attrs.st_uid != os.getuid() or attrs.st_mode & 0o077:
                raise StudioError("The paired phone directory must be owner-only.")
            yield fd
        finally:
            os.close(fd)

    def _known_keys(self) -> tuple[str, ...]:
        try:
            with self._device_directory() as fd:
                saved = os.listdir(fd) if fd is not None else []
        except OSError as error:
            raise StudioError("Studio could not read or create its paired phone key store.") from error
        if any(not re.fullmatch(r"[0-9a-f]{64}", key) for key in saved):
            raise StudioError("The paired phone directory contains an invalid public key.")
        return (*self._allow, *sorted(saved))

    def has_devices(self) -> bool:
        return bool(self._known_keys())

    def pairing_status(self) -> dict:
        with self._lock:
            return self._enrollment.dashboard() if self._enrollment else {"state": "idle", "expiresIn": 0}

    def pairing_start(self) -> None:
        with self._lock:
            if self._running():
                raise StudioError("Stop phone access before pairing a phone.")
            if self.pairing_status()["state"] in {"waiting", "pending"}:
                return
            self.pairing_cancel()
            try:
                self._enrollment = Enrollment.start(
                    PAIR_SCHEME, on_request=lambda label, print_: self._log("requested", label, print_)
                )
            except EnrollmentError as error:
                raise StudioError(str(error)) from error

    def pairing_uri(self) -> str:
        with self._lock:
            if self._enrollment is None or self._running():
                raise StudioError("Open a new pairing invitation.")
            try:
                return self._enrollment.uri
            except EnrollmentError as error:
                raise StudioError(str(error)) from error

    def pairing_cancel(self) -> None:
        with self._lock:
            if self._enrollment is not None:
                waiting = self._enrollment.dashboard()
                self._enrollment.close()
                self._enrollment = None
                # Closing a request the owner did not approve is the page's denial.
                if waiting["state"] == "pending":
                    self._log("denied", waiting["label"], waiting["fingerprint"])

    def pairing_approve(self, request_id: str) -> None:
        with self._lock:
            if self._enrollment is None or self._running():
                raise StudioError("No phone is waiting for approval.")
            pending = self._enrollment.dashboard()
            label = str(pending.get("label", ""))

            def grant(key: str) -> str:
                url = self._grant_device(key)
                self._remember(key, label)
                self._log("approved", label, _fingerprint(key))
                return url

            try:
                self._enrollment.approve(request_id, grant)
            except EnrollmentError as error:
                raise StudioError(str(error)) from error

    def _grant_device(self, key: str) -> str:
        # Bring up the listener before recording the key. A failed start remains retryable.
        status = self._start_listener((key,))
        if not status.running:
            raise StudioError(status.error)
        try:
            # Each empty file names one approved public key. Exclusive creation is atomic
            # and adding one phone cannot overwrite keys saved by another studio.
            with self._device_directory(create=True) as fd:
                if fd is None:
                    raise StudioError("The paired phone directory disappeared.")
                with contextlib.suppress(FileExistsError):
                    os.close(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd))
        except (OSError, StudioError) as error:
            self._stop_listener()
            raise StudioError("Could not save the phone key. Phone access stayed off.") from error
        return pair_url(status)

    def start(self) -> ConnectStatus:
        with self._lock:
            if self.pairing_status()["state"] in {"waiting", "pending"}:
                raise StudioError("Finish or cancel phone pairing before starting access.")
            return self._start_listener(())

    def _start_listener(self, additional_keys: tuple[str, ...]) -> ConnectStatus:
        if self._running():
            return self.status()
        self._error = ""
        self._ticket = ""
        self._devices = {}
        try:
            allow = (*self._known_keys(), *additional_keys)
            self._require_device_allowlist(allow)
            secret = self._identity()
            self._ticket = self._stable_ticket(secret)
            self._listener = subprocess.Popen(
                [
                    self._binary,
                    "listen",
                    "--port",
                    str(self._phone_port),
                    "--identity",
                    str(self._identity_path),
                    "--allow",
                    ",".join(dict.fromkeys(allow)),
                ],
                env={
                    **os.environ,
                    "IROH_SECRET": secret,
                    "RUST_LOG": "error",
                    "OPENIMAGINE_PIPE_LOG": str(self._pipe_log()),
                },
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            self._reader = threading.Thread(target=self._read_status, args=(self._listener,), daemon=True)
            self._reader.start()
            time.sleep(self._settle)
            if self._listener.poll() is not None:
                raise StudioError(f"dumbpipe stopped at once with code {self._listener.returncode}.")
        except (OSError, subprocess.SubprocessError, StudioError) as error:
            self._stop_listener()
            self._error = str(error)
        return self.status()

    def devices(self) -> list[dict[str, object]]:
        """Every endpoint that reached this listener, newest activity first."""
        with self._lock:
            now = time.time()
            found = []
            for identifier, state in self._devices.items():
                seen = max(0.0, now - state["at"])
                found.append(
                    {
                        "id": identifier,
                        "active": bool(state["active"]) or seen < 30,
                        "seen": round(seen),
                    }
                )
            found.sort(key=lambda one: cast(float, one["seen"]))
            return found

    def paired_devices(self) -> list[dict[str, object]]:
        """Every phone that may connect: the paired ones and the keys in studio.toml."""
        with self._lock:
            records = self._records()
            now = time.time()
            found = []
            for key in dict.fromkeys(self._known_keys()):
                record = records.get(key, {})
                state = self._devices.get(key)
                found.append(
                    {
                        "key": key,
                        "label": record.get("label", ""),
                        "fingerprint": _fingerprint(key),
                        "pairedAt": record.get("pairedAt"),
                        "source": "config" if key in self._allow else "paired",
                        "active": bool(state and (state["active"] or now - state["at"] < 30)),
                        "seen": round(max(0.0, now - state["at"])) if state else None,
                    }
                )
            return found

    def remove_device(self, key: str) -> None:
        """Forget one paired phone. A running listener restarts without its key, so the
        phone is cut off at once instead of at the next start."""
        with self._lock:
            if key in self._allow:
                raise StudioError("This phone is listed in connect.allow in studio.toml. Remove it there.")
            if key not in self._known_keys():
                raise StudioError("This phone is not paired.")
            label = str(self._records().get(key, {}).get("label", ""))
            try:
                with self._device_directory() as fd:
                    os.unlink(key, dir_fd=fd)
            except OSError as error:
                raise StudioError("Studio could not remove the phone key.") from error
            self._forget(key)
            self._log("removed", label, _fingerprint(key))
            if not self._running():
                return
            self._stop_listener()
            if self._known_keys():
                self._start_listener(())

    def _records(self) -> dict[str, dict]:
        """The names and times of paired phones. Anything unreadable reads as no names."""
        try:
            loaded = json.loads(self._record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(loaded, dict):
            return {}
        return {
            key: value
            for key, value in loaded.items()
            if isinstance(value, dict)
            and isinstance(value.get("label"), str)
            and isinstance(value.get("pairedAt"), int)
        }

    def _write_records(self, records: dict[str, dict]) -> None:
        """Replace the record in one step. A failed write keeps the old names, never the keys' fate."""
        temporary = self._record_path.with_name(self._record_path.name + f".{secrets.token_hex(4)}.tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(records, file)
            os.replace(temporary, self._record_path)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink()

    def _remember(self, key: str, label: str) -> None:
        records = self._records()
        records[key] = {"label": label, "pairedAt": int(time.time())}
        self._write_records(records)

    def _forget(self, key: str) -> None:
        records = self._records()
        if records.pop(key, None) is not None:
            self._write_records(records)

    def _log(self, event: str, label: str | None = None, fingerprint: str | None = None) -> None:
        """One line per pairing decision. It names a phone by label and fingerprint only:
        never a key, ticket, token or pin. A log that cannot be written never stops pairing."""
        line: dict[str, object] = {"at": int(time.time()), "event": event}
        if label is not None:
            line.update(label=label, fingerprint=fingerprint)
        with contextlib.suppress(OSError):
            descriptor = os.open(self._log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "a", encoding="utf-8") as file:
                file.write(json.dumps(line) + "\n")

    def _pipe_log(self) -> Path:
        """The listener's connection log, beside its identity. It holds no ticket, key or request."""
        path = self._identity_path.parent / "pipe.log"
        # A log that cannot move is only a log that keeps growing. It never stops the pipe.
        with contextlib.suppress(OSError):
            if path.stat().st_size > PIPE_LOG_LIMIT:
                path.replace(path.with_name("pipe.log.1"))
        return path

    def _read_status(self, listener: subprocess.Popen) -> None:
        if listener.stdout is None:
            return
        for line in listener.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue  # the ticket line, or a log line
            if not isinstance(message, dict) or message.get("kind") != "device":
                continue
            identifier = message.get("id")
            if not isinstance(identifier, str):
                continue
            with self._lock:
                self._devices[identifier] = {
                    "active": message.get("state") == "active",
                    "at": float(message.get("at", time.time())),
                }

    def preflight(self) -> None:
        """Refuse to turn the feature on when this machine cannot run the pipe."""
        # No allowlist check here: the first phone pairs from the page, so an empty list is a
        # studio waiting for its first phone, not a broken one.
        self._known_keys()
        self._require_transport()
        self._stable_ticket(self._identity())

    def _require_device_allowlist(self, allow: tuple[str, ...]) -> None:
        self._require_transport()
        if not allow:
            raise StudioError("Pair a phone in Settings on the page, or add its public key to connect.allow.")

    def _require_transport(self) -> None:
        binary = Path(self._binary)
        if not binary.is_file():
            raise StudioError(f"The phone transport is missing at {binary}.")
        try:
            result = subprocess.run(
                [self._binary, "device-allowlist-version"], capture_output=True, text=True, timeout=self._wait
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise StudioError("Studio could not check phone transport device authorization.") from error
        if result.returncode != 0 or result.stdout.strip() != "1":
            raise StudioError("Build an updated openimagine-pipe that supports device authorization.")

    def refresh(self) -> ConnectStatus:
        """Rotate the identity, restart the listener and invalidate every old phone."""
        with self._lock:
            if not self._running():
                raise StudioError("Start phone access before creating a new code.")
            self.stop()
            try:
                self._identity_path.unlink(missing_ok=True)
            except OSError as error:
                self._error = f"Studio could not rotate the dumbpipe identity: {error}."
                return self.status()
            self._log("refreshed")
            return self.start()

    def stop(self) -> None:
        with self._lock:
            self.pairing_cancel()
            self._stop_listener()

    def _stop_listener(self) -> None:
        listener = self._listener
        self._listener = None
        if listener is None:
            return
        if listener.stdin is not None:
            listener.stdin.close()
        # A rotate must drop established connections at once. The listener
        # holds no state that needs a graceful exit.
        if listener.poll() is None:
            listener.kill()
        listener.wait()

    def status(self) -> ConnectStatus:
        with self._lock:
            return ConnectStatus(
                enabled=True,
                running=self._running(),
                transport=self.name,
                ticket=self._ticket,
                port=self._studio_port,
                error=self._error,
            )

    def _running(self) -> bool:
        return self._listener is not None and self._listener.poll() is None

    def _identity(self) -> str:
        try:
            if self._identity_path.exists():
                secret = self._identity_path.read_text(encoding="ascii").strip()
                if not re.fullmatch(r"[0-9a-f]{64}", secret):
                    raise StudioError(f"The dumbpipe identity at {self._identity_path.name} is not 32 bytes of hex.")
                return secret
            self._identity_path.parent.mkdir(parents=True, exist_ok=True)
            secret = secrets.token_hex(32)
            descriptor = os.open(self._identity_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as file:
                file.write(secret + "\n")
            return secret
        except OSError as error:
            raise StudioError(f"Studio could not read or create its dumbpipe identity: {error}.") from error

    def _stable_ticket(self, secret: str) -> str:
        completed = subprocess.run(
            [self._binary, "generate-ticket"],
            env={**os.environ, "IROH_SECRET": secret},
            capture_output=True,
            text=True,
            timeout=self._wait,
            check=False,
        )
        if completed.returncode != 0:
            raise StudioError(f"dumbpipe could not make a ticket: {completed.stderr.strip() or 'no reason given'}.")
        ticket = _find_ticket(completed.stdout)
        if ticket is None:
            raise StudioError("dumbpipe printed no ticket.")
        return ticket


def _fingerprint(key: str) -> str:
    """The short digest the pairing page and the phone both show for a key."""
    return hashlib.sha256(bytes.fromhex(key)).hexdigest()[:12]


def _find_ticket(output: str) -> str | None:
    tickets = [word for word in TICKET.findall(output) if len(word) > TICKET_MIN_LENGTH]
    return max(tickets, key=len) if tickets else None


def pair_url(status: ConnectStatus) -> str:
    """What the QR carries: the ticket and the loopback port the phone must bind."""
    return f"{PAIR_SCHEME}://pair?v=1&ticket={status.ticket}&port={status.port}"


def qr_svg(text: str) -> str:
    image = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    return buffer.getvalue().decode("utf-8")


def qr_terminal(text: str) -> str:
    code = qrcode.QRCode(border=1)
    code.add_data(text)
    code.make(fit=True)
    buffer = io.StringIO()
    code.print_ascii(out=buffer, invert=True)
    return buffer.getvalue()
