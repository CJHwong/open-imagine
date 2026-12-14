import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import StudioError
from studio.l4_frameworks_and_drivers import system_memory

TOTAL = 64 * 1024**3


def discrete_linux(monkeypatch):
    monkeypatch.setattr(system_memory.sys, "platform", "linux")
    monkeypatch.setattr(system_memory, "shared_device_memory", lambda: False)


def test_linux_uses_available_memory_instead_of_free_pages(monkeypatch):
    discrete_linux(monkeypatch)
    monkeypatch.setattr(
        Path, "read_text", lambda self: "MemTotal: 128000 kB\nMemFree: 1000 kB\nMemAvailable: 96000 kB\n"
    )

    assert system_memory.memory_headroom() == (128000 * 1024, 96000 * 1024)


def test_linux_shared_memory_uses_free_pages_and_not_swap(monkeypatch):
    """GB10, 2026-12-14: MemAvailable read 118 GiB while the driver had 42 GiB free.
    With 9.3 GiB of swap free and 3.6 GiB of MemFree, the driver still had 2.8 GiB."""
    monkeypatch.setattr(system_memory.sys, "platform", "linux")
    monkeypatch.setattr(system_memory, "shared_device_memory", lambda: True)
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self: "MemTotal: 128000 kB\nMemFree: 10000 kB\nMemAvailable: 96000 kB\nSwapFree: 2000 kB\n",
    )

    assert system_memory.memory_headroom() == (128000 * 1024, 10000 * 1024)


@pytest.mark.parametrize(
    "report",
    ["", "MemTotal: 10 kB\n", "MemTotal: bad kB\nMemAvailable: 2 kB\n", "MemTotal: 1 kB\nMemAvailable: 2 kB\n"],
)
def test_linux_rejects_invalid_memory_reports(monkeypatch, report):
    discrete_linux(monkeypatch)
    monkeypatch.setattr(Path, "read_text", lambda self: report)

    with pytest.raises(StudioError, match="could not read Linux memory headroom"):
        system_memory.memory_headroom()


def test_linux_reports_an_unreadable_memory_probe(monkeypatch):
    discrete_linux(monkeypatch)

    def unreadable(self):
        raise OSError("missing procfs")

    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(StudioError, match="could not read Linux memory headroom"):
        system_memory.memory_headroom()


def test_shared_device_memory_detects_a_gb10(monkeypatch):
    information = SimpleNamespace(read_text=lambda: "Model: NVIDIA GB10\n")
    monkeypatch.setattr(system_memory.Path, "glob", lambda self, pattern: [information])

    assert system_memory.shared_device_memory() is True


def test_shared_device_memory_keeps_the_general_path_without_a_gb10(monkeypatch):
    information = SimpleNamespace(read_text=lambda: "Model: NVIDIA H100\n")
    monkeypatch.setattr(system_memory.Path, "glob", lambda self, pattern: [information])

    assert system_memory.shared_device_memory() is False


def test_shared_device_memory_keeps_the_general_path_without_a_driver(monkeypatch):
    monkeypatch.setattr(system_memory.Path, "glob", lambda self, pattern: [])

    assert system_memory.shared_device_memory() is False


def test_shared_device_memory_skips_an_unreadable_information_file(monkeypatch):
    information = SimpleNamespace(read_text=lambda: (_ for _ in ()).throw(OSError("gone")))
    monkeypatch.setattr(system_memory.Path, "glob", lambda self, pattern: [information])

    assert system_memory.shared_device_memory() is False


def test_reclaim_model_cache_returns_without_fadvise_support(monkeypatch):
    monkeypatch.delattr(system_memory.os, "posix_fadvise", raising=False)

    system_memory.reclaim_model_cache()


def test_reclaim_model_cache_advises_each_file_once(monkeypatch, tmp_path):
    first = tmp_path / "weights.bin"
    second = tmp_path / "config.json"
    first.write_bytes(b"weights")
    second.write_bytes(b"{}")
    (tmp_path / "weights-link.bin").symlink_to(first)
    advised = Mock()
    monkeypatch.setattr(system_memory, "MODEL_CACHE_ROOTS", (tmp_path,))
    monkeypatch.setattr(system_memory.os, "posix_fadvise", advised, raising=False)
    monkeypatch.setattr(system_memory.os, "POSIX_FADV_DONTNEED", 4, raising=False)

    system_memory.reclaim_model_cache()

    assert advised.call_count == 2


def test_reclaim_model_cache_ignores_an_absent_cache(monkeypatch, tmp_path):
    advised = Mock()
    monkeypatch.setattr(system_memory, "MODEL_CACHE_ROOTS", (tmp_path / "missing",))
    monkeypatch.setattr(system_memory.os, "posix_fadvise", advised, raising=False)
    monkeypatch.setattr(system_memory.os, "POSIX_FADV_DONTNEED", 4, raising=False)

    system_memory.reclaim_model_cache()

    advised.assert_not_called()


def test_reclaim_model_cache_skips_directories_and_unopenable_files(monkeypatch, tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "good.bin").write_bytes(b"x")
    (tmp_path / "bad.bin").write_bytes(b"y")
    advised = Mock()
    open_file = system_memory.os.open

    def open_or_refuse(path, flags):
        if str(path).endswith("bad.bin"):
            raise OSError("denied")
        return open_file(path, flags)

    monkeypatch.setattr(system_memory, "MODEL_CACHE_ROOTS", (tmp_path,))
    monkeypatch.setattr(system_memory.os, "open", open_or_refuse)
    monkeypatch.setattr(system_memory.os, "posix_fadvise", advised, raising=False)
    monkeypatch.setattr(system_memory.os, "POSIX_FADV_DONTNEED", 4, raising=False)

    system_memory.reclaim_model_cache()

    assert advised.call_count == 1


VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free: 1000.
Pages active: 3000.
Pages inactive: 2000.
Pages speculative: 100.
Pages throttled: 0.
Pages wired down: 500.
Pages purgeable: 50.
"""


def macos_run(stats: str = VM_STAT, *, memsize: str | None = None):
    def run(command, **kwargs):
        if command == ["sysctl", "-n", "hw.memsize"]:
            return SimpleNamespace(stdout=f"{TOTAL}\n" if memsize is None else memsize)
        if command == ["vm_stat"]:
            return SimpleNamespace(stdout=stats)
        raise AssertionError(command)

    return run


def test_macos_memory_headroom_counts_the_pages_a_large_allocation_can_take(monkeypatch):
    monkeypatch.setattr(system_memory.sys, "platform", "darwin")
    monkeypatch.setattr(system_memory.subprocess, "run", macos_run())

    assert system_memory.memory_headroom() == (TOTAL, (1000 + 2000) * 16384)


@pytest.mark.parametrize(
    ("stats", "memsize"),
    (
        ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n", None),
        ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages active: 1.\n", None),
        (VM_STAT, "not a number\n"),
    ),
)
def test_macos_memory_headroom_rejects_incomplete_reports(monkeypatch, stats, memsize):
    monkeypatch.setattr(system_memory.sys, "platform", "darwin")
    monkeypatch.setattr(system_memory.subprocess, "run", macos_run(stats, memsize=memsize))

    with pytest.raises(StudioError, match="no system memory estimate"):
        system_memory.memory_headroom()


@pytest.mark.parametrize(
    "failure",
    (OSError("missing command"), subprocess.TimeoutExpired("vm_stat", 5)),
)
def test_macos_memory_headroom_reports_command_failures(monkeypatch, failure):
    monkeypatch.setattr(system_memory.sys, "platform", "darwin")
    monkeypatch.setattr(system_memory.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(failure))

    with pytest.raises(StudioError, match="could not read macOS memory headroom"):
        system_memory.memory_headroom()


def test_other_platforms_use_sysconf(monkeypatch):
    monkeypatch.setattr(system_memory.sys, "platform", "freebsd")
    values = {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 100, "SC_AVPHYS_PAGES": 25}
    monkeypatch.setattr(system_memory.os, "sysconf", values.__getitem__)

    assert system_memory.memory_headroom() == (409_600, 102_400)


@pytest.mark.parametrize("failure", (OSError("unsupported"), ValueError("unknown name")))
def test_other_platforms_report_sysconf_failures(monkeypatch, failure):
    monkeypatch.setattr(system_memory.sys, "platform", "freebsd")
    monkeypatch.setattr(system_memory.os, "sysconf", lambda name: (_ for _ in ()).throw(failure))

    with pytest.raises(StudioError, match="could not read system memory headroom"):
        system_memory.memory_headroom()


def test_mlx_allocation_reports_the_studio_process_counters(monkeypatch):
    """Map the counters without the stack, so the CUDA gate covers this branch too."""
    fake = SimpleNamespace(
        get_active_memory=lambda: 11,
        get_cache_memory=lambda: 22,
        get_peak_memory=lambda: 33,
    )
    monkeypatch.setitem(system_memory.sys.modules, "mlx", SimpleNamespace(core=fake))
    monkeypatch.setitem(system_memory.sys.modules, "mlx.core", fake)

    assert system_memory.mlx_allocation() == {"active_bytes": 11, "cache_bytes": 22, "peak_bytes": 33}


def test_mlx_allocation_is_absent_without_the_stack(monkeypatch):
    monkeypatch.setitem(system_memory.sys.modules, "mlx", None)
    monkeypatch.setitem(system_memory.sys.modules, "mlx.core", None)

    assert system_memory.mlx_allocation() is None
