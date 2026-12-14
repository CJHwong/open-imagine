"""Read system memory headroom from the host operating system."""

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from studio.l1_entities.errors import StudioError

_PAGE_SIZE = re.compile(r"page size of (\d+) bytes")
_PAGE_LINE = re.compile(r"^(Pages [a-z ]+):\s+(\d+)\.", re.MULTILINE)
_LINUX_FIELDS = re.compile(r"^(MemTotal|MemFree|MemAvailable|SwapFree):\s*(\d+) kB$", re.MULTILINE)
MODEL_CACHE_ROOTS = (Path.home() / ".cache" / "huggingface", Path.home() / ".cache" / "open-imagine")
LOGGER = logging.getLogger("studio.system_memory")


def memory_headroom() -> tuple[int, int]:
    """Return total bytes and the bytes a large allocation can take now.

    macOS counts free and inactive pages. On Linux the figure is `MemAvailable`, except on
    a GPU that shares the host's memory, where the driver allocates from free pages and not
    from the file cache; there it is `MemFree` plus swap. See `_linux_shared_memory_headroom`.
    """
    if sys.platform == "darwin":
        return _macos_memory_headroom()
    if sys.platform == "linux":
        if shared_device_memory():
            return _linux_shared_memory_headroom()
        return _linux_memory_headroom()
    return _sysconf_memory_headroom()


def _linux_fields() -> dict[str, int]:
    try:
        report = Path("/proc/meminfo").read_text()
        fields = {name: int(kib) * 1024 for name, kib in _LINUX_FIELDS.findall(report)}
        total = fields["MemTotal"]
        if total <= 0 or not 0 <= fields["MemAvailable"] <= total:
            raise ValueError("invalid memory totals")
    except (OSError, KeyError, ValueError):
        raise StudioError("The studio could not read Linux memory headroom.") from None
    return fields


def _linux_memory_headroom() -> tuple[int, int]:
    fields = _linux_fields()
    return fields["MemTotal"], fields["MemAvailable"]


def _linux_shared_memory_headroom() -> tuple[int, int]:
    """The free pages a CUDA allocation can take, not `MemAvailable`.

    On the DGX Spark GB10 the GPU and the CPU share one 121.7 GiB pool. Measured on
    2026-12-14: with 76 GiB of clean model files in the page cache, `MemAvailable` read
    118 GiB while `torch.cuda.mem_get_info()` read 42 GiB, and `cuDevicePrimaryCtxRetain`
    failed with `CUDA_ERROR_OUT_OF_MEMORY`. After `posix_fadvise(DONTNEED)` on the cache,
    `MemFree` rose from 43 to 117 GiB and the driver reported 116 GiB free. The driver
    allocates from free pages; it does not reclaim the file cache for this pool.

    Swap does not count either. On the same host, with `SwapFree` at 9.3 GiB and `MemFree`
    at 3.6 GiB, the driver reported 2.8 GiB free. Admission therefore compares the estimate
    with `MemFree` alone, and `reclaim_model_cache` drops the model files' clean pages
    before a model is evicted.
    """
    fields = _linux_fields()
    total = fields["MemTotal"]
    return total, min(total, fields["MemFree"])


def shared_device_memory() -> bool:
    """Whether a GPU here shares the host's memory and allocates from free pages.

    The supported Linux target is the DGX Spark GB10. A Linux host with a discrete card
    keeps `MemAvailable`, because the card has its own memory. An absent driver, or an
    unknown model, takes the safer general path.
    """
    for information in Path("/proc/driver/nvidia/gpus").glob("*/information"):
        try:
            if "GB10" in information.read_text():
                return True
        except OSError:
            continue
    return False


def reclaim_model_cache() -> None:
    """Drop the clean pages of model files, so a shared-memory GPU can allocate them.

    `posix_fadvise` needs no privilege and changes no file. A page that a model is reading
    now is read again from disk; a page that no one reads is free memory for the next load.
    """
    if not hasattr(os, "posix_fadvise"):
        return
    seen: set[tuple[int, int]] = set()
    for root in MODEL_CACHE_ROOTS:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino)
                if identity in seen:
                    continue
                seen.add(identity)
                descriptor = os.open(path, os.O_RDONLY)
                try:
                    os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
                finally:
                    os.close(descriptor)
            except OSError:
                continue
    if seen:
        LOGGER.info("Dropped the clean pages of %d model files to make room for a run.", len(seen))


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
