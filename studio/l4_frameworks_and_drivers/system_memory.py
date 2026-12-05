"""Read system memory headroom from the host operating system."""

import os
import re
import subprocess
import sys
from pathlib import Path

from studio.l1_entities.errors import StudioError

_PAGE_SIZE = re.compile(r"page size of (\d+) bytes")
_PAGE_LINE = re.compile(r"^(Pages [a-z ]+):\s+(\d+)\.", re.MULTILINE)


def memory_headroom() -> tuple[int, int]:
    """Return total bytes and currently free bytes, including reclaimable macOS memory."""
    if sys.platform == "darwin":
        return _macos_memory_headroom()
    if sys.platform == "linux":
        return _linux_memory_headroom()
    return _sysconf_memory_headroom()


def _linux_memory_headroom() -> tuple[int, int]:
    try:
        report = Path("/proc/meminfo").read_text()
        fields = dict(re.findall(r"^(MemTotal|MemAvailable):\s*(\d+) kB$", report, re.MULTILINE))
        total = int(fields["MemTotal"]) * 1024
        available = int(fields["MemAvailable"]) * 1024
        if total <= 0 or not 0 <= available <= total:
            raise ValueError("invalid memory totals")
    except (OSError, KeyError, ValueError):
        raise StudioError("The studio could not read Linux memory headroom.") from None
    return total, available


def _macos_memory_headroom() -> tuple[int, int]:
    """Total and reclaimable memory from vm_stat, not memory_pressure's free percentage.

    The free percentage counts file-backed and other reclaimable pages as free. On the
    measured M5 Pro it read 90 percent while 2.5 GiB was free and 21.0 GiB was in swap.
    Admission needs the pages a large allocation can take: free and inactive. macOS counts
    speculative pages inside `Pages free`, and purgeable pages sit on the resident lists,
    so adding either counts those pages twice. Wired and active pages stay out.
    """
    try:
        total = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=True, timeout=5)
        stats = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise StudioError("The studio could not read macOS memory headroom.") from None
    total_match = re.fullmatch(r"\s*(\d+)\s*", total.stdout)
    page_match = _PAGE_SIZE.search(stats.stdout)
    pages = {name: int(count) for name, count in _PAGE_LINE.findall(stats.stdout)}
    if total_match is None or page_match is None or "Pages free" not in pages:
        raise StudioError("macOS returned no system memory estimate.")
    total_bytes = int(total_match.group(1))
    page_size = int(page_match.group(1))
    available = sum(pages.get(name, 0) for name in ("Pages free", "Pages inactive"))
    return total_bytes, min(total_bytes, available * page_size)


def _sysconf_memory_headroom() -> tuple[int, int]:
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        free_pages = os.sysconf("SC_AVPHYS_PAGES")
    except (OSError, ValueError):
        raise StudioError("The studio could not read system memory headroom.") from None
    return total_pages * page_size, free_pages * page_size


def mlx_allocation() -> dict[str, int] | None:
    """The studio process's MLX allocator counters, when MLX is importable.

    The counters belong to the process that holds the model. An in-process MLX backend
    reports them here; a child engine reports its own in its result metadata. A CUDA
    studio has no mlx package and returns None.
    """
    try:
        import mlx.core as mx
    except ImportError:
        return None
    return {
        "active_bytes": int(mx.get_active_memory()),
        "cache_bytes": int(mx.get_cache_memory()),
        "peak_bytes": int(mx.get_peak_memory()),
    }
