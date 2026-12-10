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
        wait=1.0,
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
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=1.0)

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
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=1.0)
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
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=1.0)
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
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=1.0)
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
    transport = DumbpipeTransport(str(binary), tmp_path / "identity", 8765, allow=(DEVICE_KEY,), settle=0.05, wait=1.0)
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
