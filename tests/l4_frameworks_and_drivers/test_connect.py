import stat
from typing import Any, cast

import pytest

from studio.l4_frameworks_and_drivers import connect
from studio.l4_frameworks_and_drivers.connect import (
    ConnectStatus,
    DumbpipeTransport,
    bundled_binary,
    pair_url,
)

TICKET = "endpoint" + "a" * 60
DEVICE_KEY = "a" * 64
# macOS checks a new script the first time it runs, and on a busy Mac that can take over a second.
HELPER_WAIT = 20.0


def fake_binary(tmp_path, body: str, *, allowlist_support=True):
    path = tmp_path / "dumbpipe"
    capability = 'if [ "$1" = device-allowlist-version ]; then printf "1\\n"; exit; fi\n'
    path.write_text("#!/bin/sh\n" + (capability if allowlist_support else "") + body)
    path.chmod(0o755)
    return path


def test_the_bundled_binary_is_the_build_for_this_machine(tmp_path, monkeypatch):
    """A build from another platform starts nothing and reports "Exec format error",
    which reads as a broken transport rather than as a build that is not here."""
    (tmp_path / "openimagine-pipe").write_text("a local cargo build")
    (tmp_path / "openimagine-pipe-linux-aarch64").write_text("the Linux build")
    monkeypatch.setattr(connect, "BUNDLED_DIRECTORY", tmp_path)
    monkeypatch.setattr(connect.platform, "system", lambda: "Linux")
    monkeypatch.setattr(connect.platform, "machine", lambda: "aarch64")

    assert bundled_binary() == tmp_path / "openimagine-pipe-linux-aarch64"


def test_a_machine_with_no_build_falls_back_to_the_plain_name(tmp_path, monkeypatch):
    """The plain name is where a developer's own cargo build lands, and preflight then
    names that path when it is missing."""
    monkeypatch.setattr(connect, "BUNDLED_DIRECTORY", tmp_path)
    monkeypatch.setattr(connect.platform, "system", lambda: "Windows")
    monkeypatch.setattr(connect.platform, "machine", lambda: "AMD64")

    assert bundled_binary() == tmp_path / "openimagine-pipe"


def scripted(tmp_path, listener_exit: int = 0) -> DumbpipeTransport:
    listener = "exec sleep 30" if listener_exit == 0 else f"exit {listener_exit}"
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "using secret key $IROH_SECRET"; echo "{TICKET}";;\n'
        f"  listen) {listener};;\n"
        f"esac\n",
    )
    return DumbpipeTransport(
        str(binary),
        tmp_path / "identity",
        8765,
        allow=(DEVICE_KEY,),
        settle=0.05,
        wait=HELPER_WAIT,
    )


def test_a_transport_creates_an_owner_only_identity_and_reports_a_running_ticket(tmp_path):
    transport = scripted(tmp_path)

    status = transport.start()

    assert status.running and status.ticket == TICKET and status.port == 8765
    identity = tmp_path / "identity"
    assert stat.S_IMODE(identity.stat().st_mode) == 0o600
    assert len(identity.read_text().strip()) == 64
    assert identity.read_text().strip() != TICKET
    transport.stop()
    assert not transport.status().running


def test_a_second_start_keeps_the_first_listener(tmp_path):
    transport = scripted(tmp_path)
    first = transport.start()

    second = transport.start()

    assert first == second
    transport.stop()


def test_the_listener_watches_the_identity_file_it_was_given(tmp_path):
    recorded = tmp_path / "arguments"
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        f'  listen) printf "%s\\n" "$@" > "{recorded}"; exec sleep 30;;\n'
        f"esac\n",
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=HELPER_WAIT
    )

    transport.start()

    assert recorded.read_text().splitlines() == [
        "listen",
        "--port",
        "8765",
        "--identity",
        str(tmp_path / "identity"),
        "--allow",
        DEVICE_KEY,
    ]
    transport.stop()


def test_preflight_accepts_a_working_transport(tmp_path):
    transport = scripted(tmp_path)

    transport.preflight()

    assert (tmp_path / "identity").exists()


def test_preflight_accepts_a_transport_with_no_phone_paired_yet(tmp_path):
    """Preflight checks the machine, not the allowlist: the first phone pairs from the page."""
    transport = scripted(tmp_path)
    transport._allow = ()

    transport.preflight()

    assert not transport.has_devices()
    assert (tmp_path / "identity").exists()


def test_preflight_refuses_a_transport_without_device_authorization(tmp_path):
    from studio.l1_entities.errors import StudioError

    binary = fake_binary(tmp_path, "exit 2\n", allowlist_support=False)
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, settle=0.01)

    with pytest.raises(StudioError, match="device authorization"):
        transport.preflight()


def test_preflight_refuses_a_missing_binary(tmp_path):
    from studio.l1_entities.errors import StudioError

    transport = DumbpipeTransport(
        str(tmp_path / "missing"), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.01
    )

    with pytest.raises(StudioError, match="missing"):
        transport.preflight()


def test_refresh_reports_an_identity_it_cannot_rotate(tmp_path):
    transport = scripted(tmp_path)
    transport.start()
    transport._identity_path = tmp_path  # a directory, so unlink fails

    status = transport.refresh()

    assert not status.running and "could not rotate" in status.error


def test_refresh_while_stopped_keeps_the_identity_and_listener_off(tmp_path):
    from studio.l1_entities.errors import StudioError

    transport = scripted(tmp_path)
    transport.start()
    identity = (tmp_path / "identity").read_bytes()
    transport.stop()
    with pytest.raises(StudioError, match="Start phone access"):
        transport.refresh()
    assert not transport.status().running
    assert (tmp_path / "identity").read_bytes() == identity
    assert transport.start().running
    assert (tmp_path / "identity").read_bytes() == identity
    transport.stop()


def test_refresh_rotates_the_identity_and_the_ticket(tmp_path):
    transport = scripted(tmp_path)
    transport.start()
    secret = (tmp_path / "identity").read_text()

    second = transport.refresh()

    assert second.running
    assert (tmp_path / "identity").read_text() != secret
    transport.stop()


def test_a_missing_binary_is_reported_without_stopping_the_studio(tmp_path):
    transport = DumbpipeTransport(
        str(tmp_path / "missing"), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.01
    )

    status = transport.start()

    assert not status.running and status.error


def test_a_failed_ticket_is_reported(tmp_path):
    binary = fake_binary(tmp_path, 'case "$1" in generate-ticket) echo "no ticket" >&2; exit 4;; esac\n')
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.01)

    status = transport.start()

    assert not status.running and "no ticket" in status.error


def test_a_listener_that_exits_at_once_is_reported(tmp_path):
    transport = scripted(tmp_path, listener_exit=3)

    status = transport.start()

    assert not status.running and "code 3" in status.error


def test_a_bad_identity_file_is_refused(tmp_path):
    (tmp_path / "identity").write_text("not hex\n")
    transport = scripted(tmp_path)

    status = transport.start()

    assert not status.running and "32 bytes of hex" in status.error


def test_stopping_a_transport_that_never_started_is_safe(tmp_path):
    DumbpipeTransport("dumbpipe", tmp_path / "identity", 8765).stop()


def test_the_pair_url_carries_the_ticket_and_the_port():
    status = ConnectStatus(True, True, "dumbpipe", TICKET, 8765)

    assert pair_url(status) == f"openimagine://pair?v=1&ticket={TICKET}&port=8765"


def test_an_existing_identity_is_reused_across_restarts(tmp_path):
    transport = scripted(tmp_path)
    first = transport.start()
    secret = (tmp_path / "identity").read_text()
    transport.stop()

    second = transport.start()

    assert second.ticket == first.ticket
    assert (tmp_path / "identity").read_text() == secret
    transport.stop()


def test_an_identity_that_cannot_be_created_is_reported(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    binary = fake_binary(tmp_path, "")
    transport = DumbpipeTransport(str(binary), blocker / "identity", 8765, allow=(DEVICE_KEY,), settle=0.01)

    status = transport.start()

    assert not status.running and "could not read or create" in status.error


def test_dumbpipe_that_prints_no_ticket_is_reported(tmp_path):
    binary = fake_binary(tmp_path, 'case "$1" in generate-ticket) echo "nothing useful";; esac\n')
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.01)

    status = transport.start()

    assert not status.running and "printed no ticket" in status.error


def test_stop_kills_a_listener_that_ignores_termination(tmp_path):
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n  generate-ticket) echo "{TICKET}";;\n  listen) trap \'\' TERM; exec sleep 30;;\nesac\n',
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=HELPER_WAIT
    )
    assert transport.start().running

    transport.stop()

    assert not transport.status().running


def test_devices_report_a_connection_from_the_listener(tmp_path):
    import time as clock

    at = int(clock.time())
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        f'  listen) echo \'{{"kind":"device","id":"nodeabc","state":"active","at":{at}}}\';'
        f" sleep 30;;\n"
        f"esac\n",
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=HELPER_WAIT
    )
    transport.start()
    try:
        found = []
        for _ in range(20):
            found = transport.devices()
            if found:
                break
            clock.sleep(0.05)
        assert found[0]["id"] == "nodeabc" and found[0]["active"] is True
    finally:
        transport.stop()


def test_a_device_seen_long_ago_is_not_active(tmp_path):
    import time as clock

    at = int(clock.time()) - 120
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        f'  listen) echo \'{{"kind":"device","id":"oldnode","state":"idle","at":{at}}}\';'
        f" sleep 30;;\n"
        f"esac\n",
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=HELPER_WAIT
    )
    transport.start()
    try:
        found = []
        for _ in range(20):
            found = transport.devices()
            if found:
                break
            clock.sleep(0.05)
        assert found[0]["id"] == "oldnode" and found[0]["active"] is False
        assert cast(int, found[0]["seen"]) >= 100
    finally:
        transport.stop()


def test_device_status_ignores_lines_it_cannot_read(tmp_path):
    import time as clock

    binary = fake_binary(
        tmp_path,
        'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        "  listen) echo 'not json'; echo '[]'; echo '{\"kind\":\"other\"}';"
        ' echo \'{"kind":"device","id":7}\';'
        ' echo \'{"kind":"device","id":"nodeok","state":"active","at":\'$(date +%s)\'}\';'
        " sleep 30;;\n"
        "esac\n",
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=HELPER_WAIT
    )
    transport.start()
    try:
        found = []
        for _ in range(20):
            found = transport.devices()
            if found:
                break
            clock.sleep(0.05)
        assert [one["id"] for one in found] == ["nodeok"]
    finally:
        transport.stop()


def test_reading_device_status_without_a_pipe_is_safe(tmp_path):
    class NoPipe:
        stdout = None

    transport = DumbpipeTransport("dumbpipe", tmp_path / "identity", 8765)

    transport._read_status(cast(Any, NoPipe()))


def test_stopping_a_listener_without_a_pipe_is_safe(tmp_path):
    from unittest.mock import Mock

    transport = DumbpipeTransport("dumbpipe", tmp_path / "identity", 8765)
    listener = Mock()
    listener.stdin = None
    listener.poll.return_value = 0
    transport._listener = listener

    transport.stop()

    listener.wait.assert_called_once_with()


def logging_listener(tmp_path) -> DumbpipeTransport:
    seen = tmp_path / "seen"
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        f'  listen) echo "$OPENIMAGINE_PIPE_LOG" > "{seen}"; exec sleep 30;;\n'
        f"esac\n",
    )
    # The log moves aside only once a ticket exists, so a one second ticket deadline made these
    # checks fail whenever a loaded runner was slow to run a freshly written script. The deadline
    # only bounds a hang; a passing run never waits on it.
    return DumbpipeTransport(
        str(binary), tmp_path / "state" / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=30.0
    )


def test_the_listener_logs_its_connections_next_to_its_identity(tmp_path):
    """The pipe's connection log is how a dropped phone gets explained, and a listener the
    studio starts used to write it nowhere."""
    transport = logging_listener(tmp_path)

    transport.start()
    transport.stop()

    assert (tmp_path / "seen").read_text().strip() == str(tmp_path / "state" / "pipe.log")


def test_a_full_log_is_moved_aside_before_the_listener_starts(tmp_path):
    (tmp_path / "state").mkdir()
    log = tmp_path / "state" / "pipe.log"
    log.write_text("x" * (connect.PIPE_LOG_LIMIT + 1))
    transport = logging_listener(tmp_path)

    status = transport.start()
    transport.stop()

    assert status.running, status.error
    assert not log.exists()
    assert (tmp_path / "state" / "pipe.log.1").stat().st_size == connect.PIPE_LOG_LIMIT + 1


def test_a_log_under_the_limit_keeps_growing_in_place(tmp_path):
    (tmp_path / "state").mkdir()
    log = tmp_path / "state" / "pipe.log"
    log.write_text("one line\n")
    transport = logging_listener(tmp_path)

    transport.start()
    transport.stop()

    assert log.read_text() == "one line\n"
    assert not (tmp_path / "state" / "pipe.log.1").exists()


def test_the_transport_checks_for_enrollment_before_creating_an_identity(tmp_path):
    binary = fake_binary(tmp_path, "")
    identity = tmp_path / "identity"
    transport = DumbpipeTransport(str(binary), identity, 8765)

    status = transport.start()

    assert not status.running
    assert "connect.allow" in status.error
    assert not identity.exists()


def test_the_transport_checks_binary_authorization_support(tmp_path):
    binary = fake_binary(tmp_path, "exit 2\n", allowlist_support=False)
    identity = tmp_path / "identity"
    transport = DumbpipeTransport(str(binary), identity, 8765, allow=(DEVICE_KEY,))

    status = transport.start()

    assert not status.running
    assert "device authorization" in status.error
    assert not identity.exists()


def test_the_transport_reports_that_the_authorization_check_cannot_run(tmp_path):
    binary = fake_binary(tmp_path, "")
    binary.chmod(0o600)
    identity = tmp_path / "identity"
    transport = DumbpipeTransport(str(binary), identity, 8765, allow=(DEVICE_KEY,))

    status = transport.start()

    assert not status.running
    assert "could not check phone transport device authorization" in status.error
    assert not identity.exists()


def test_scanned_key_becomes_authorized_only_after_desktop_approval(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport = scripted(tmp_path)
    transport._allow = ()
    assert not transport.has_devices()
    assert transport.pairing_status()["state"] == "idle"
    with pytest.raises(StudioError):
        transport.pairing_uri()
    with pytest.raises(StudioError):
        transport.pairing_approve("stale")
    transport.pairing_start()
    try:
        assert transport.pairing_uri().startswith("openimagine://pair?")
        invite = transport._enrollment
        assert invite is not None
        transport.pairing_start()
        assert transport._enrollment is invite
        request = invite._request({"token": invite._token, "publicKey": DEVICE_KEY, "label": "Phone"})
        assert not transport.has_devices()
        assert not transport.status().running
        with pytest.raises(StudioError, match="pair"):
            transport.start()
        with pytest.raises(StudioError):
            transport.pairing_approve("wrong")
        transport.pairing_approve(request["requestId"])
        assert transport.status().running
        assert request["receipt"] not in repr(transport.pairing_status())
        assert invite._status(request)["pairUri"] == pair_url(transport.status())
        assert transport.has_devices()
        restored = DumbpipeTransport(str(tmp_path / "dumbpipe"), tmp_path / "identity", 8765)
        assert restored.has_devices()
        with pytest.raises(StudioError):
            transport.pairing_start()
    finally:
        transport.stop()
    assert transport.pairing_status()["state"] == "idle"


def test_failed_approval_preserves_the_invitation_and_listener_off(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport = scripted(tmp_path, listener_exit=3)
    transport._allow = ()
    transport.pairing_start()
    invite = transport._enrollment
    assert invite is not None
    request = invite._request({"token": invite._token, "publicKey": DEVICE_KEY, "label": "Phone"})
    with pytest.raises(StudioError):
        transport.pairing_approve(request["requestId"])
    assert invite._status(request) == {"state": "pending"}
    assert not transport.has_devices()
    transport.pairing_cancel()
    assert invite.dashboard()["state"] == "expired"


def test_the_paired_device_store_requires_a_private_real_directory(tmp_path):
    from studio.l1_entities.errors import StudioError

    transport = scripted(tmp_path)
    device_dir = transport._device_dir
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    device_dir.symlink_to(other, target_is_directory=True)
    with pytest.raises(StudioError, match="key store"):
        transport.has_devices()
    device_dir.unlink()
    device_dir.mkdir(mode=0o700)
    device_dir.chmod(0o755)
    with pytest.raises(StudioError, match="owner-only"):
        transport.has_devices()
    device_dir.chmod(0o700)
    (device_dir / "invalid").touch()
    with pytest.raises(StudioError, match="invalid public key"):
        transport.has_devices()


def test_an_invitation_that_cannot_open_or_has_expired_cannot_supply_a_qr(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    transport = scripted(tmp_path)

    def unavailable():
        raise OSError("route down")

    monkeypatch.setattr(enrollment, "_lan_ipv4", unavailable)
    with pytest.raises(StudioError, match="Could not open pairing"):
        transport.pairing_start()
    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport.pairing_start()
    assert transport._enrollment is not None
    transport._enrollment.close()
    with pytest.raises(StudioError, match="expired"):
        transport.pairing_uri()


def test_an_enrollment_that_cannot_persist_stops_its_listener(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    transport = scripted(tmp_path)
    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    real_open = connect.os.open

    def directory_removed(path, *args, **kwargs):
        if path == transport._device_dir:
            raise FileNotFoundError(path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(connect.os, "open", directory_removed)
    transport.pairing_start()
    try:
        assert transport._enrollment is not None
        request = transport._enrollment._request(
            {"token": transport._enrollment._token, "publicKey": DEVICE_KEY, "label": "Phone"}
        )
        with pytest.raises(StudioError, match="Could not save"):
            transport.pairing_approve(request["requestId"])
        assert transport.pairing_status()["state"] == "pending"
        assert not transport.status().running
    finally:
        transport.stop()


def test_an_unreadable_identity_file_stops_the_listener(tmp_path):
    transport = scripted(tmp_path)
    transport._identity_path.mkdir()
    status = transport.start()
    assert not status.running and "could not read or create its dumbpipe identity" in status.error


OTHER_KEY = "b" * 64


def recording(tmp_path, *, allow=(), phone_port=None) -> tuple[DumbpipeTransport, Any]:
    """A transport whose listener writes its arguments down, so a test reads the allowlist."""
    recorded = tmp_path / "arguments"
    binary = fake_binary(
        tmp_path,
        f'case "$1" in\n'
        f'  generate-ticket) echo "{TICKET}";;\n'
        f'  listen) printf "%s\\n" "$@" > "{recorded}"; exec sleep 30;;\n'
        f"esac\n",
    )
    transport = DumbpipeTransport(
        str(binary), tmp_path / "identity", 8765, phone_port=phone_port, allow=allow, settle=0.05, wait=HELPER_WAIT
    )
    return transport, recorded


def approve(transport: DumbpipeTransport, key: str, label: str = "Pixel 9") -> None:
    transport.pairing_start()
    invite = transport._enrollment
    assert invite is not None
    request = invite._request({"token": invite._token, "publicKey": key, "label": label})
    transport.pairing_approve(request["requestId"])
    transport.pairing_cancel()


def fingerprint(key: str) -> str:
    import hashlib

    return hashlib.sha256(bytes.fromhex(key)).hexdigest()[:12]


def log_lines(tmp_path) -> list[dict]:
    import json

    path = tmp_path / "pairing.log"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_the_listener_forwards_to_the_phone_port_and_the_link_keeps_the_studio_port(tmp_path):
    """The phone binds the link's port on its own side. The listener forwards to the
    phone listener, which serves no /connect route."""
    transport, recorded = recording(tmp_path, allow=(DEVICE_KEY,), phone_port=8775)

    status = transport.start()

    assert recorded.read_text().splitlines()[1:3] == ["--port", "8775"]
    assert status.port == 8765
    assert "port=8765" in pair_url(status)
    transport.stop()


def test_an_approved_phone_is_listed_with_its_name_fingerprint_and_time(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    monkeypatch.setattr(connect.time, "time", lambda: 1_800_000_000.0)
    transport, _ = recording(tmp_path, allow=(OTHER_KEY,))
    try:
        approve(transport, DEVICE_KEY)
        phones = {phone["key"]: phone for phone in transport.paired_devices()}
    finally:
        transport.stop()

    assert phones[DEVICE_KEY] == {
        "key": DEVICE_KEY,
        "label": "Pixel 9",
        "fingerprint": fingerprint(DEVICE_KEY),
        "pairedAt": 1_800_000_000,
        "source": "paired",
        "active": False,
        "seen": None,
    }
    assert phones[OTHER_KEY]["source"] == "config" and phones[OTHER_KEY]["label"] == ""
    record = tmp_path / "identity.phones.json"
    assert stat.S_IMODE(record.stat().st_mode) == 0o600
    restored = DumbpipeTransport(str(tmp_path / "dumbpipe"), tmp_path / "identity", 8765)
    assert [phone["label"] for phone in restored.paired_devices()] == ["Pixel 9"]


def test_a_listed_phone_reports_when_the_listener_last_saw_it(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        transport._devices[DEVICE_KEY] = {"active": False, "at": connect.time.time() - 90}
        (phone,) = transport.paired_devices()
    finally:
        transport.stop()
    assert not phone["active"] and 89 <= cast(int, phone["seen"]) <= 91


def test_bad_device_records_never_add_or_drop_a_phone(tmp_path, monkeypatch):
    """The key files decide who may connect. The record only names them."""
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        record = tmp_path / "identity.phones.json"
        broken_records = ("{not json", "[]", f'{{"{DEVICE_KEY}": "a name"}}', f'{{"{OTHER_KEY}": {{"label": 3}}}}')
        for broken in broken_records:
            record.write_text(broken)
            assert [phone["key"] for phone in transport.paired_devices()] == [DEVICE_KEY]
            assert transport.has_devices()
        record.write_text(f'{{"{OTHER_KEY}": {{"label": "Ghost", "pairedAt": 1}}}}')
        assert [phone["key"] for phone in transport.paired_devices()] == [DEVICE_KEY]
        transport.stop()
        approve(transport, OTHER_KEY, "Fold")
    finally:
        transport.stop()
    labels = {phone["key"]: phone["label"] for phone in transport.paired_devices()}
    assert labels == {DEVICE_KEY: "", OTHER_KEY: "Fold"}


def test_removing_a_phone_restarts_the_listener_without_its_key(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, recorded = recording(tmp_path, allow=(OTHER_KEY,))
    try:
        approve(transport, DEVICE_KEY)
        first = transport._listener
        assert DEVICE_KEY in recorded.read_text()

        transport.remove_device(DEVICE_KEY)

        assert transport.status().running and transport._listener is not first
        assert DEVICE_KEY not in recorded.read_text() and OTHER_KEY in recorded.read_text()
        assert not (tmp_path / "identity.phones" / DEVICE_KEY).exists()
        assert DEVICE_KEY not in (tmp_path / "identity.phones.json").read_text()
        with pytest.raises(StudioError, match=r"studio\.toml"):
            transport.remove_device(OTHER_KEY)
        with pytest.raises(StudioError, match="not paired"):
            transport.remove_device(DEVICE_KEY)
        with pytest.raises(StudioError, match="not paired"):
            transport.remove_device("../identity")
    finally:
        transport.stop()


def test_removing_the_last_phone_turns_phone_access_off_without_an_error(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        transport.remove_device(DEVICE_KEY)
        status = transport.status()
    finally:
        transport.stop()
    assert not status.running and status.error == ""
    assert not transport.has_devices()


def test_removing_a_phone_while_access_is_off_keeps_it_off(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    approve(transport, DEVICE_KEY)
    approve_other = OTHER_KEY
    transport.stop()
    transport.pairing_start()
    invite = transport._enrollment
    assert invite is not None
    request = invite._request({"token": invite._token, "publicKey": approve_other, "label": "Fold"})
    transport.pairing_approve(request["requestId"])
    transport.stop()

    transport.remove_device(DEVICE_KEY)

    assert not transport.status().running
    assert [phone["key"] for phone in transport.paired_devices()] == [OTHER_KEY]


def test_a_phone_key_that_cannot_be_deleted_is_reported(tmp_path, monkeypatch):
    from studio.l1_entities.errors import StudioError
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    approve(transport, DEVICE_KEY)
    transport.stop()

    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(connect.os, "unlink", refuse)
    with pytest.raises(StudioError, match="could not remove"):
        transport.remove_device(DEVICE_KEY)
    assert transport.has_devices()


def test_the_pairing_log_records_each_decision_without_a_key_or_ticket(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        transport.stop()
        transport.pairing_start()
        invite = transport._enrollment
        assert invite is not None
        invite._request({"token": invite._token, "publicKey": OTHER_KEY, "label": "Stranger"})
        transport.pairing_cancel()
        transport.start()
        transport.refresh()
        transport.remove_device(DEVICE_KEY)
    finally:
        transport.stop()

    events = [(line["event"], line.get("label"), line.get("fingerprint")) for line in log_lines(tmp_path)]
    assert events == [
        ("requested", "Pixel 9", fingerprint(DEVICE_KEY)),
        ("approved", "Pixel 9", fingerprint(DEVICE_KEY)),
        ("requested", "Stranger", fingerprint(OTHER_KEY)),
        ("denied", "Stranger", fingerprint(OTHER_KEY)),
        ("refreshed", None, None),
        ("removed", "Pixel 9", fingerprint(DEVICE_KEY)),
    ]
    assert all(isinstance(line["at"], int) for line in log_lines(tmp_path))
    text = (tmp_path / "pairing.log").read_text()
    for secret in (DEVICE_KEY, OTHER_KEY, TICKET, (tmp_path / "identity").read_text().strip()):
        assert secret not in text
    assert stat.S_IMODE((tmp_path / "pairing.log").stat().st_mode) == 0o600


def test_a_pairing_log_that_cannot_be_written_never_blocks_pairing(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    (tmp_path / "pairing.log").mkdir()
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        assert transport.status().running
    finally:
        transport.stop()


def test_a_device_record_that_cannot_be_written_never_blocks_pairing(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    (tmp_path / "identity.phones.json").mkdir()
    transport, _ = recording(tmp_path)
    try:
        approve(transport, DEVICE_KEY)
        assert transport.status().running
        assert [phone["label"] for phone in transport.paired_devices()] == [""]
    finally:
        transport.stop()


def test_a_phone_with_no_saved_name_can_still_be_removed(tmp_path, monkeypatch):
    from studio.l4_frameworks_and_drivers import enrollment

    monkeypatch.setattr(enrollment, "_lan_ipv4", lambda: "127.0.0.1")
    transport, _ = recording(tmp_path)
    approve(transport, DEVICE_KEY)
    transport.stop()
    record = tmp_path / "identity.phones.json"
    record.unlink()

    transport.remove_device(DEVICE_KEY)

    assert not transport.has_devices()
    assert not record.exists()
    assert log_lines(tmp_path)[-1]["event"] == "removed"
