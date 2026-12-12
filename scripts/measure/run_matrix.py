"""Run the parity manifest on one engine, one case at a time, and record what happened.

Each run appends one JSON line to `results-<machine>.jsonl`. A rerun skips a case only
when the same campaign already succeeded on it, so a broken link costs only the cases not
yet done, and a changed commit costs every case.

A campaign is pinned by `<work>/campaign-<machine>.json`: the commit, the platform, the
interpreter and the asset digests. A case carries the fingerprint of that manifest and its
own payload, so a result from another revision cannot pass for a result of this one, and
`report.py` can show which two figures were never comparable.

The `$file` and `$field` markers in a payload are resolved here, from the asset directory,
and each byte is checked against `assets.sha256`, so both engines send the same bytes.

The `$file` check is the reason `build_assets.py` runs once. Building it again makes
different bytes, and a case that cites them is not the same case.
"""

import argparse
import base64
import contextlib
import hashlib
import http.client
import json
import math
import os
import platform
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

# How often the memory sampler reads the host, in seconds.
SAMPLE_SECONDS = 0.2
# How long to wait between two reads of a running operation's status.
POLL_SECONDS = 1.0
# The longest a status read or a result download may take. Neither may outlive the
# case's own deadline, and a result that lands on the deadline still gets a minute.
FETCH_SECONDS = 600.0
FETCH_FLOOR_SECONDS = 60.0
POLL_LONGEST_SECONDS = 180.0
# The only manifest fields a reuse may waive: they cannot change a measured figure.
REUSABLE_FIELDS = {"dirty", "changes", "python"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def media_bytes(body: bytes, kind: str) -> bytes:
    """The artifact itself. An image crosses as JSON with the PNG inside it; every other
    kind crosses as the file."""
    if kind != "image" or body[:1] != b"{":
        return body
    return base64.b64decode(json.loads(body)["images"][0]["png_base64"])


def png_facts(media: bytes) -> dict:
    """Width and height from a whole PNG, not from four bytes that might be one.

    A truncated download still succeeds at the API. The end marker is what tells a whole
    file from the first chunk of one.
    """
    if media[:8] != b"\x89PNG\r\n\x1a\n" or media[12:16] != b"IHDR" or media[-8:-4] != b"IEND":
        return {}
    return {"width": int.from_bytes(media[16:20], "big"), "height": int.from_bytes(media[20:24], "big")}


def wav_facts(media: bytes) -> dict:
    """Rate, channels and audio_seconds from the RIFF chunks themselves.

    A search for `data` finds the word in any metadata block before it, and a float file
    has a wider format block. Walking the chunks reads the header the file means.
    """
    if media[:4] != b"RIFF" or media[8:12] != b"WAVE":
        return {}
    facts = {}
    frames = None
    position = 12
    while position + 8 <= len(media):
        name = media[position : position + 4]
        size = int.from_bytes(media[position + 4 : position + 8], "little")
        start = position + 8
        if name == b"fmt " and size >= 16 and start + 16 <= len(media):
            facts["channels"] = int.from_bytes(media[start + 2 : start + 4], "little")
            facts["sample_rate"] = int.from_bytes(media[start + 4 : start + 8], "little")
            facts["_width"] = int.from_bytes(media[start + 14 : start + 16], "little")
        elif name == b"data":
            # A declared size the file does not hold is a truncated download, and the
            # seconds it claims are not seconds the machine produced.
            frames = size if start + size <= len(media) else 0
            break
        position = start + size + (size & 1)
    if frames is None or "_width" not in facts:
        return {}
    width = facts.pop("_width")
    stride = facts["sample_rate"] * facts["channels"] * width // 8
    # Not `seconds`: the row's `seconds` is the wall time of the case, and it is written
    # after these facts, so a shared key would lose the length of the audio.
    facts["audio_seconds"] = round(frames / stride, 2) if stride else 0
    return facts


def mp4_boxes(media: bytes, start: int, end: int):
    """The boxes in one range, as (kind, first byte of the body, end of the box).

    A size below the header, or one past the range, ends the walk: a truncated file says
    nothing about the tracks it meant to hold.
    """
    position = start
    while position + 8 <= end:
        size = int.from_bytes(media[position : position + 4], "big")
        kind = media[position + 4 : position + 8]
        header = 8
        if size == 1:
            if position + 16 > end:
                return
            size = int.from_bytes(media[position + 8 : position + 16], "big")
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            return
        yield kind, position + header, position + size
        position += size


MP4_CONTAINERS = (b"moov", b"trak", b"mdia")


def mp4_audio_track(media: bytes, start: int = 0, end: int | None = None, depth: int = 0) -> bool:
    """Whether a track names an audio handler, read from the box structure.

    A search for `soun` anywhere in the file finds it in metadata, in a thumbnail or in a
    payload, and says yes to a video with no sound at all.
    """
    if end is None:
        end = len(media)
    if depth > 3:
        return False
    for kind, body_start, body_end in mp4_boxes(media, start, end):
        if kind == b"hdlr" and media[body_start + 8 : body_start + 12] == b"soun":
            return True
        if kind in MP4_CONTAINERS and mp4_audio_track(media, body_start, body_end, depth + 1):
            return True
    return False


def output_facts(body: bytes, kind: str) -> dict:
    """What the bytes say about themselves.

    A status of succeeded proves that the API answered, and nothing about the answer. A
    video that lost its audio track still succeeds. These facts are cheap, they need no
    dependency, and they make the two machines comparable before the times are.
    """
    media = media_bytes(body, kind)
    facts = {"sha256": sha256(media), "bytes": len(media)}
    if kind == "image":
        facts.update(png_facts(media))
    elif kind in ("voice", "music"):
        facts.update(wav_facts(media))
    elif kind == "video":
        facts["audio_track"] = mp4_audio_track(media)
    return facts


def slug(name: str) -> str:
    """A name a file system accepts, keeping the readable part of a case id."""
    return "".join(character if character.isalnum() or character in "._-" else "_" for character in name)


def load_assets(work: Path) -> dict[str, str]:
    """The digests `build_assets.py` wrote, when the campaign has assets.

    A case that cites a file is checked where it is resolved, so a campaign of generated
    cases needs no asset directory and a case that names one cannot skip the check.
    """
    path = work / "assets.sha256"
    if not path.is_file():
        return {}
    digests = {}
    for line in path.read_text().splitlines():
        if line.strip():
            digest, _, name = line.partition("  ")
            digests[name] = digest
    return digests


def resolve(value, assets: Path, digests: dict[str, str]):
    if isinstance(value, list):
        return [resolve(item, assets, digests) for item in value]
    if isinstance(value, dict):
        if "$file" in value:
            name = value["$file"]
            data = (assets / name).read_bytes()
            expected = digests.get(name)
            if expected is None:
                raise SystemExit(
                    f"{name} has no digest in assets.sha256. Build the assets on one machine and copy "
                    "the directory here. A second build makes different bytes, and a case that cites "
                    "them is not the same case."
                )
            if sha256(data) != expected:
                raise SystemExit(f"{name} does not match assets.sha256. Both machines must read the same bytes.")
            encoded = base64.b64encode(data).decode("ascii")
            field = value.get("$field")
            return encoded if field is None else {field: encoded}
        return {key: resolve(item, assets, digests) for key, item in value.items()}
    return value


def call(base: str, path: str, body: dict | None = None, method: str = "GET", timeout: float = 120):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        base + path, data=data, headers={"Content-Type": "application/json"}, method=method
    )
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        return json.loads(answer.read() or b"null")


def memory_free_gib() -> float:
    """Free memory on a Linux host. A macOS host reports 0, and the row carries no figure."""
    try:
        with open("/proc/meminfo") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1048576
    except FileNotFoundError:
        return 0.0
    return 0.0


_VM_STAT_LINE = re.compile(
    r"^(Pages [A-Za-z ]+|Pageins|Pageouts|Swapins|Swapouts|Compressions|Decompressions):\s+(\d+)\.",
    re.MULTILINE,
)
_VM_STAT_PAGE = re.compile(r"page size of (\d+) bytes")
_SWAP_USED = re.compile(r"used = ([\d.]+)M")
_LINUX_COUNTERS = ("pswpin", "pswpout", "pgscan_direct", "pgsteal_direct")


def _command(arguments: list[str], timeout: float = 10.0) -> str:
    try:
        return subprocess.run(arguments, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def host_memory() -> dict | None:
    """The host's memory now: available, free, compressed, swap, and page counters.

    Linux reads MemAvailable, MemFree, swap and the reclaim counters. macOS reads
    `vm_stat`'s pages and counters; available is free plus inactive, the admission
    headroom. None when the host cannot be read.
    """
    if platform.system() == "Darwin":
        return _darwin_memory()
    if platform.system() == "Linux":
        return _linux_memory()
    return None


def _linux_memory() -> dict | None:
    try:
        with open("/proc/meminfo") as handle:
            info = {line.split(":")[0]: int(line.split()[1]) for line in handle if len(line.split()) >= 2}
    except (OSError, ValueError):
        return None
    if "MemAvailable" not in info:
        return None
    counters = {}
    with contextlib.suppress(OSError), open("/proc/vmstat") as handle:
        for line in handle:
            name, _, value = line.partition(" ")
            if name in _LINUX_COUNTERS:
                with contextlib.suppress(ValueError):
                    counters[name] = int(value)
    return {
        "available_gib": info["MemAvailable"] / 1048576,
        "free_gib": info.get("MemFree", 0) / 1048576,
        "compressed_gib": None,
        "swap_used_gib": (info.get("SwapTotal", 0) - info.get("SwapFree", 0)) / 1048576,
        "counters": counters,
    }


def _darwin_memory() -> dict | None:
    stats = _command(["vm_stat"])
    page = _VM_STAT_PAGE.search(stats)
    if page is None:
        return None
    values = {name: int(value) for name, value in _VM_STAT_LINE.findall(stats)}
    size = int(page.group(1))
    swap = _SWAP_USED.search(_command(["sysctl", "-n", "vm.swapusage"]))
    return {
        "available_gib": (values.get("Pages free", 0) + values.get("Pages inactive", 0)) * size / 1024**3,
        "free_gib": values.get("Pages free", 0) * size / 1024**3,
        "compressed_gib": values.get("Pages occupied by compressor", 0) * size / 1024**3,
        "swap_used_gib": float(swap.group(1)) / 1024 if swap else None,
        "counters": {
            name: values[name]
            for name in ("Pageins", "Pageouts", "Swapins", "Swapouts", "Compressions", "Decompressions")
            if name in values
        },
    }


def listening_pid(port: int | None) -> int | None:
    if port is None:
        return None
    for value in _command(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], timeout=5).split():
        with contextlib.suppress(ValueError):
            return int(value)
    return None


def _process_rows() -> dict[int, int]:
    rows: dict[int, int] = {}
    for line in _command(["ps", "-axo", "pid,ppid,rss"]).splitlines()[1:]:
        parts = line.split()
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            rows[int(parts[0])] = int(parts[2])
    return rows


def process_tree(root: int) -> list[int]:
    rows = _process_rows()
    parent: dict[int, int] = {}
    for line in _command(["ps", "-axo", "pid,ppid,rss"]).splitlines()[1:]:
        parts = line.split()
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            parent[int(parts[0])] = int(parts[1])
    children: dict[int, list[int]] = {}
    for pid, ppid in parent.items():
        children.setdefault(ppid, []).append(pid)
    seen, stack = [], [root]
    while stack:
        pid = stack.pop()
        if pid in seen or pid not in rows:
            continue
        seen.append(pid)
        stack.extend(children.get(pid, []))
    return seen


def rss_gib(pids: list[int]) -> float:
    rows = _process_rows()
    return sum(rows[pid] for pid in pids if pid in rows) / 1048576


def footprint_reading(pids: list[int]) -> dict | None:
    """One `footprint -j` reading of the given processes, on macOS.

    `sum` adds each process's own figure, so memory two processes share counts twice.
    `dedup` is the tool's own total, which counts it once. `swapped` is the part of the
    dirty memory that sits compressed or in swap, from each process and from the shared
    objects the tool lists apart, once per process that maps them: it is inside `sum`,
    charged at its original size, and is never to be added to it. With shared memory it can
    exceed what `dedup` holds. A document of another shape reads as nothing, because
    the sampler runs outside a case's error handling.
    """
    if platform.system() != "Darwin" or not pids:
        return None
    with tempfile.NamedTemporaryFile(suffix=".json") as file:
        _command(["footprint", "-j", file.name, *(str(pid) for pid in pids)], timeout=20)
        try:
            document = json.loads(Path(file.name).read_text())
        except (OSError, ValueError):
            return None
    try:
        processes = document["processes"]
        owners = [*processes, *document.get("shared", [])]
        swapped = sum(int(category["swapped"]) for owner in owners for category in owner["categories"].values())
        dedup = document.get("total footprint")
        return {
            "sum": sum(int(process["footprint"]) for process in processes) / 1024**3,
            "dedup": int(dedup) / 1024**3 if dedup is not None else None,
            "swapped": swapped / 1024**3,
        }
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


# `struct rusage_info_v4` from <sys/resource.h>: 16 bytes of UUID, then 64-bit fields.
# phys_footprint is the 8th field, proc_start_abstime the 9th, lifetime_max_phys_footprint the 29th.
_RUSAGE_INFO_V4 = 4
_RUSAGE_WORDS = 40
_PHYS_FOOTPRINT = 2 + 7
_PROC_START_ABSTIME = 2 + 8
_LIFETIME_MAX_PHYS_FOOTPRINT = 2 + 28


def _libsystem():
    import ctypes

    try:
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    except OSError:
        return None
    library.mach_absolute_time.restype = ctypes.c_uint64
    return library


def mach_now() -> int | None:
    """The clock a process's start time is kept in, or None off macOS."""
    library = _libsystem() if platform.system() == "Darwin" else None
    return library.mach_absolute_time() if library is not None else None


def ledger_footprints(pids: list[int]) -> dict[tuple[int, int], tuple[int, int]]:
    """Each live process's kernel footprint ledger, in bytes: the value now and its lifetime peak.

    The key is the pid and the process's start time, so a reused pid is a new process. This is
    the figure `top` and Activity Monitor show. The peak is the kernel's own, so a spike between
    two samples still lands in it. A process that is gone is left out. Only macOS keeps the ledger.
    """
    library = _libsystem() if platform.system() == "Darwin" and pids else None
    if library is None:
        return {}
    import ctypes

    readings = {}
    for pid in pids:
        buffer = (ctypes.c_uint64 * _RUSAGE_WORDS)()
        if library.proc_pid_rusage(pid, _RUSAGE_INFO_V4, ctypes.byref(buffer)) == 0:
            readings[(pid, buffer[_PROC_START_ABSTIME])] = (
                buffer[_PHYS_FOOTPRINT],
                buffer[_LIFETIME_MAX_PHYS_FOOTPRINT],
            )
    return readings


def studio_state(base: str) -> dict | None:
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/api/v1/state", timeout=3) as answer:
            return json.loads(answer.read())
    except (OSError, ValueError, urllib.error.URLError):
        return None


def studio_memory(state: object) -> dict | None:
    """The `memory` block of a state answer, which nests under `studio` in a full state."""
    if not isinstance(state, dict):
        return None
    nested = state.get("studio")
    studio = nested if isinstance(nested, dict) else state
    memory = studio.get("memory")
    return memory if isinstance(memory, dict) else {}


def mlx_counters(memory: dict | None) -> dict:
    """The MLX block of a memory block, or nothing when the studio sent something else."""
    mlx = (memory or {}).get("mlx")
    return mlx if isinstance(mlx, dict) else {}


def result_metadata(body: bytes) -> dict | None:
    """The engine metadata in a JSON result, when the result carries one."""
    if body[:1] != b"{":
        return None
    try:
        document = json.loads(body)
    except ValueError:
        return None
    metadata = document.get("metadata")
    return metadata if isinstance(metadata, dict) else None


def _larger(current: float | None, value: float) -> float:
    return value if current is None else max(current, value)


class StageRecorder:
    """The operation's own stage and step transitions, with their time from the start."""

    def __init__(self) -> None:
        self._started = time.monotonic()
        self._last = None
        self._stages: list[dict] = []

    def observe(self, progress: object) -> None:
        if not isinstance(progress, dict):
            return
        key = (progress.get("stage"), progress.get("phase"), progress.get("step"))
        if key == self._last:
            return
        self._last = key
        self._stages.append(
            {
                "at": round(time.monotonic() - self._started, 2),
                "stage": progress.get("stage"),
                "phase": progress.get("phase"),
                "step": progress.get("step"),
                "total": progress.get("total"),
            }
        )

    def finish(self) -> list[dict]:
        return list(self._stages)


class MemorySampler(threading.Thread):
    """Sample the host, the studio tree, its MLX allocator, and one case's peak.

    The lowest sample is the figure the reference page prints. A model that allocates and
    frees inside one job shows nothing at the two ends of it, so the ends are not a peak.
    The host counters are cumulative, so their delta from the start is the run's page and
    swap activity. The process tree and the studio's MLX counters say what held the memory.

    The MLX counters are the studio process's own. A child engine has its own allocator,
    which these never see. The studio's peak is a high-water mark over its whole life, so
    it belongs to this case only when it rose during the case.
    """

    def __init__(self, base: str | None = None, interval: float = SAMPLE_SECONDS):
        super().__init__(daemon=True)
        self._interval = interval
        self._stopped = threading.Event()
        self._base = base
        self.start_gib = memory_free_gib()
        self.min_gib = self.start_gib
        self.samples = 0
        self._host_start = host_memory() or {}
        self._host = dict(self._host_start)
        self._min_available = self._host_start.get("available_gib")
        self._max_compressed = self._host_start.get("compressed_gib")
        self._max_swap = self._host_start.get("swap_used_gib")
        self._counters_start = dict(self._host_start.get("counters") or {})
        port = urlsplit(base).port if base else None
        self._root = listening_pid(port)
        self._tree = process_tree(self._root) if self._root is not None else []
        self._rss_start = rss_gib(self._tree) if self._tree else None
        self._rss_peak = self._rss_start
        self._footprint_peak = None
        self._footprint_dedup_peak = None
        self._footprint_swapped_max = None
        self._ledger_peak = None
        # A process that started before the sampler may carry a kernel peak from an earlier
        # case, so its peak counts only if it rose above the one read here.
        self._ledger_since = mach_now()
        self._ledger_before = {key: lifetime for key, (_, lifetime) in ledger_footprints(self._tree).items()}
        # Per process: the reads it was alive at, its latest kernel peak and its largest sampled value.
        self._ledger_reads = 0
        self._ledger_seen: dict[tuple[int, int], list[int]] = {}
        self._ledger_lifetime: dict[tuple[int, int], int] = {}
        self._ledger_sampled: dict[tuple[int, int], int] = {}
        self._mlx = {"active_bytes": None, "cache_bytes": None, "peak_bytes": None}
        self._resident = None
        memory = studio_memory(studio_state(base)) if base else None
        resident = (memory or {}).get("resident")
        self._resident_start = resident if isinstance(resident, list) else None
        mlx_start = mlx_counters(memory)
        self._mlx_peak_start = mlx_start.get("peak_bytes") if isinstance(mlx_start.get("peak_bytes"), int) else None

    def _sample(self) -> None:
        host = host_memory()
        if host is not None:
            self._host = host
            available = host.get("available_gib")
            if available is not None:
                self._min_available = available if self._min_available is None else min(self._min_available, available)
            compressed = host.get("compressed_gib")
            if compressed is not None:
                self._max_compressed = (
                    compressed if self._max_compressed is None else max(self._max_compressed, compressed)
                )
            swap = host.get("swap_used_gib")
            if swap is not None:
                self._max_swap = swap if self._max_swap is None else max(self._max_swap, swap)
        if self._root is not None:
            tree = process_tree(self._root)
            if tree:
                self._tree = tree
                rss = rss_gib(tree)
                self._rss_peak = rss if self._rss_peak is None else max(self._rss_peak, rss)
                self._read_ledger(tree)
                if self.samples and self.samples % 5 == 0:
                    self._read_footprint(tree)
        if self._base:
            memory = studio_memory(studio_state(self._base))
            if memory is not None:
                mlx = mlx_counters(memory)
                for key in ("active_bytes", "cache_bytes", "peak_bytes"):
                    value = mlx.get(key)
                    if isinstance(value, int):
                        current = self._mlx[key]
                        self._mlx[key] = value if current is None else max(current, value)
                resident = memory.get("resident")
                if isinstance(resident, list):
                    self._resident = resident

    def _read_ledger(self, tree: list[int]) -> None:
        readings = ledger_footprints(tree)
        if not readings:
            return
        self._ledger_reads += 1
        now = sum(current for current, _ in readings.values()) / 1024**3
        self._ledger_peak = now if self._ledger_peak is None else max(self._ledger_peak, now)
        for key, (current, lifetime) in readings.items():
            seen = self._ledger_seen.setdefault(key, [self._ledger_reads, self._ledger_reads])
            seen[1] = self._ledger_reads
            self._ledger_lifetime[key] = lifetime
            self._ledger_sampled[key] = max(self._ledger_sampled.get(key, 0), current)

    def _read_footprint(self, tree: list[int]) -> None:
        reading = footprint_reading(tree)
        if reading is None:
            return
        self._footprint_peak = _larger(self._footprint_peak, reading["sum"])
        if reading["dedup"] is not None:
            self._footprint_dedup_peak = _larger(self._footprint_dedup_peak, reading["dedup"])
        self._footprint_swapped_max = _larger(self._footprint_swapped_max, reading["swapped"])

    def _own_peak(self, key: tuple[int, int]) -> int:
        """A process's peak during the case. One that started during the case, or whose kernel peak
        rose above the one read at the start, counts its kernel peak. Any other counts its largest
        sample, so a spike between two samples in a process that peaked higher before is lost."""
        lifetime = self._ledger_lifetime[key]
        started = self._ledger_since is not None and key[1] >= self._ledger_since
        before = self._ledger_before.get(key)
        rose = started or (before is not None and lifetime > before)
        return lifetime if rose else self._ledger_sampled[key]

    def _lifetime_peak_gib(self) -> float | None:
        """The largest sum of own peaks over processes seen alive at the same read. Processes that
        ran one after another are not added. Processes alive together need not peak together, so
        this bounds the tree's peak from above, and the sampled sum bounds it from below. Three
        cases are lost: a rise in the last sample period of a process's life, a process that lived
        less than one sample period, and two processes alive together only between two reads."""
        if not self._ledger_seen:
            return None
        peaks = {key: self._own_peak(key) for key in self._ledger_seen}
        best = 0
        for first, _ in self._ledger_seen.values():
            alive = (key for key, (start, end) in self._ledger_seen.items() if start <= first <= end)
            best = max(best, sum(peaks[key] for key in alive))
        return best / 1024**3

    def run(self) -> None:
        while not self._stopped.wait(self._interval):
            free = memory_free_gib()
            if free:
                self.min_gib = min(self.min_gib, free)
            self._sample()
            self.samples += 1

    def finish(self) -> dict:
        self._stopped.set()
        self.join()
        self._sample()
        result: dict[str, object] = {}
        if self.start_gib:
            result.update(
                {
                    "free_start_gib": round(self.start_gib, 2),
                    "free_min_gib": round(self.min_gib, 2),
                    "free_end_gib": round(memory_free_gib(), 2),
                    "peak_drop_gib": round(self.start_gib - self.min_gib, 2),
                }
            )
        start = self._host_start
        if start:
            start_available = start.get("available_gib")
            end_available = self._host.get("available_gib")
            result.update(
                {
                    "available_start_gib": round(start_available, 2) if start_available is not None else None,
                    "available_min_gib": round(self._min_available, 2) if self._min_available is not None else None,
                    "available_end_gib": round(end_available, 2) if end_available is not None else None,
                    "available_drop_gib": round(start_available - self._min_available, 2)
                    if start_available is not None and self._min_available is not None
                    else None,
                    "compressed_start_gib": start.get("compressed_gib"),
                    "compressed_max_gib": self._max_compressed,
                    "swap_used_start_gib": start.get("swap_used_gib"),
                    "swap_used_max_gib": self._max_swap,
                }
            )
            end_counters = self._host.get("counters") or {}
            deltas = {
                name: end_counters[name] - value for name, value in self._counters_start.items() if name in end_counters
            }
            if deltas:
                result["counters"] = deltas
        if self._rss_start is not None:
            result.update(
                {
                    "rss_start_gib": round(self._rss_start, 3),
                    "rss_peak_gib": round(self._rss_peak, 3) if self._rss_peak is not None else None,
                    "rss_end_gib": round(rss_gib(self._tree), 3) if self._tree else None,
                }
            )
        lifetime = self._lifetime_peak_gib()
        for name, value in (
            ("footprint_peak_gib", self._footprint_peak),
            ("footprint_dedup_peak_gib", self._footprint_dedup_peak),
            ("footprint_swapped_max_gib", self._footprint_swapped_max),
            ("footprint_ledger_peak_gib", self._ledger_peak),
            ("footprint_lifetime_peak_gib", lifetime),
        ):
            if value is not None:
                result[name] = round(value, 3)
        if any(value is not None for value in self._mlx.values()):
            peak = self._mlx["peak_bytes"]
            rose = peak is not None and self._mlx_peak_start is not None and peak > self._mlx_peak_start
            result.update(
                {
                    "mlx_active_max_bytes": self._mlx["active_bytes"],
                    "mlx_cache_max_bytes": self._mlx["cache_bytes"],
                    "mlx_peak_max_bytes": peak if rose else None,
                }
            )
        if self._resident_start is not None:
            result["resident_start"] = self._resident_start
        if self._resident is not None:
            result["resident"] = self._resident
        result["samples"] = self.samples
        return result


def git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "unknown"


def git_changes() -> str | None:
    """A digest of what the working tree changes, so two dirty trees are told apart.

    A boolean says a result came from an uncommitted tree; it does not say which. The
    digest covers the diff and every untracked file's name and bytes.
    """
    try:
        diff = subprocess.run(["git", "diff", "HEAD"], capture_output=True, check=True, timeout=20).stdout
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    digest = hashlib.sha256(diff.encode() if isinstance(diff, str) else diff)
    for name in sorted(untracked):
        digest.update(name.encode())
        with contextlib.suppress(OSError):
            digest.update(Path(name).read_bytes())
    return digest.hexdigest()[:16]


def git_dirty() -> bool | str:
    """Whether the tree under test carries changes its commit does not name.

    A result from a modified tree belongs to a revision nobody can check out.
    """
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "unknown"
    return bool(status.stdout.strip())


WORKSPACE_ROUTES = {"image": "images", "video": "videos", "voice": "voice", "music": "music"}


def live_configuration(state: dict, capabilities) -> dict:
    """What the running studio can prove about itself, with the parts that move dropped.

    The active selection is left out: it moves as a campaign runs, and every case names its
    own backend. A fingerprint that held it would refuse a campaign its own resume. Each
    offered backend's capabilities take its place, because they carry the sizes a model
    accepts and the precision its weights were built at, which a model id does not. The
    resident list is left out too, since it changes with every job.
    """
    nested = state.get("studio")
    studio = json.loads(json.dumps(nested)) if isinstance(nested, dict) else {}
    memory = studio.pop("memory", None)
    memory = memory if isinstance(memory, dict) else {}
    offered = {}
    for workspace, section in studio.items():
        if not isinstance(section, dict) or "backends" not in section:
            continue
        section.pop("active", None)
        section.pop("capabilities", None)
        for backend in section["backends"]:
            backend_id = backend["id"] if isinstance(backend, dict) else backend
            offered[f"{workspace}/{backend_id}"] = capabilities(workspace, backend_id)
    return {
        "studio": studio,
        "offered": offered,
        "memory_policy": memory.get("policy"),
        "memory_boundary_gib": memory.get("boundary_gib"),
    }


def engine_pins() -> dict[str, str]:
    """Every pinned engine script, and the studio's own dependency lock.

    A child script's PEP 723 header pins the packages that engine runs with, so the
    script's digest is that engine's lock. `uv.lock` holds the studio's own. A trial that
    ran under different pins is a different trial, and the campaign identity refuses to
    compare across the change.
    """
    root = Path(__file__).resolve().parents[2]
    pins = {
        str(path.relative_to(root)): sha256(path.read_bytes())
        for path in sorted(root.glob("studio/l3_interface_adapters/gateways/**/*_child.py"))
    }
    lock = root / "uv.lock"
    if lock.is_file():
        pins["uv.lock"] = sha256(lock.read_bytes())
    return pins


def campaign_manifest(machine: str, digests: dict[str, str], live: dict | None = None) -> dict:
    """Everything a result depends on that is not the payload itself."""
    return {
        "machine": machine,
        "git": git_sha(),
        "dirty": git_dirty(),
        "changes": git_changes(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "assets": digests,
        "pins": engine_pins(),
        "studio": live or {},
    }


def fingerprint(case: dict, manifest: dict) -> str:
    return sha256(json.dumps({"manifest": manifest, "case": case}, sort_keys=True).encode())[:16]


def repair_tail(path: Path) -> None:
    """Drop an interrupted last line before anything is appended after it.

    `rows()` skips a damaged last line, but appending a record after it joins the two and
    the result is unreadable. The repair runs once, before the first append of a run.
    """
    if not path.is_file():
        return
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        return
    cut = data.rfind(b"\n") + 1
    path.write_bytes(data[:cut])
    print(f"  {path.name}: dropped {len(data) - cut} bytes of an interrupted line", flush=True)


def rows(path: Path) -> list[dict]:
    """Every record in a JSONL file, or every record but an interrupted last line.

    The runner appends one line per trial, so a process that dies mid-append leaves half
    a line. Refusing the whole file would throw away every completed row with it, which is
    what the resume is for. Only the final line is forgiven: a bad line anywhere else is
    corruption, and it has to be seen.
    """
    if not path.is_file():
        return []
    lines = path.read_text().splitlines()
    records = []
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            if index == len(lines) - 1:
                print(f"  {path.name}: the last line is incomplete, so it is ignored", flush=True)
                break
            raise SystemExit(f"{path.name} line {index + 1} is not a record: {line[:80]}") from None
    return records


def records(path: Path) -> dict[str, dict]:
    """Every record in the file, with the last line for a case winning."""
    picked = {}
    for record in rows(path):
        picked[record["id"]] = record
    return picked


def saved(work: Path, record: dict) -> bool:
    """Whether the artifact this row names is still the bytes it hashed.

    An image crosses as JSON with the PNG inside it, so the hash in the row is the hash
    of the decoded picture. Both forms are accepted for a row written before the kind
    was recorded.
    """
    relative = record.get("file")
    expected = record.get("sha256")
    if not relative or expected is None:
        return False
    path = work / relative
    if not path.is_file():
        return False
    body = path.read_bytes()
    return expected in (sha256(body), sha256(media_bytes(body, record.get("kind", "image"))))


def done(path: Path, fingerprints: dict[str, str], work: Path) -> set[str]:
    """The cases this campaign already finished, and only those.

    A row is a claim. The file it names is the evidence, and a campaign copied between
    machines can carry one without the other: a lost or truncated artifact would
    otherwise count as a finished case that nobody can look at.
    """
    return {
        case_id
        for case_id, record in records(path).items()
        if record.get("status") == "succeeded"
        and record.get("fingerprint") == fingerprints.get(case_id)
        and saved(work, record)
    }


def checkpoint_path(work: Path, machine: str, case_id: str, out: Path | None = None) -> Path:
    """One file per case and per results file, and two ids that read alike after slugging
    are still two files.

    A warm pass repeats cold cases into its own results file, with the same ids and the
    same fingerprints. Sharing one checkpoint made it resume the cold pass's operation: a
    0 s timeout when that operation was older than the deadline, and the cold run's figures
    under the warm row when it was not. The default results file keeps its old folder, so a
    campaign that is already running still resumes.
    """
    folder = f"phases-{machine}"
    if out is not None and out.name != f"results-{machine}.jsonl":
        folder = f"{folder}-{out.stem}"
    directory = work / folder
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{slug(case_id)}-{sha256(case_id.encode())[:12]}.json"


def read_checkpoint(path: Path, expected: str) -> dict:
    if not path.is_file():
        return {}
    try:
        record = json.loads(path.read_text())
    except json.JSONDecodeError:
        # A damaged file costs the case a second run, not the campaign.
        print(f"  {path.name} is not a checkpoint, so the case runs again", flush=True)
        return {}
    return record if record.get("fingerprint") == expected else {}


def write_checkpoint(path: Path, record: dict) -> None:
    """Write whole, then move into place, so a crash leaves no half file."""
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(record))
    scratch.replace(path)


class OperationGone(Exception):
    """The studio no longer holds this operation, so its record cannot be trusted."""


def remaining(deadline: float, since: float) -> float | None:
    """The seconds left of one case's budget, or None when the caller set no limit."""
    return None if not deadline else deadline - (time.time() - since)


def poll_timeout(deadline: float, accepted_at: float) -> float:
    """A status read may not outlive the deadline it is checking against."""
    left = remaining(deadline, accepted_at)
    return POLL_LONGEST_SECONDS if left is None else max(1.0, min(POLL_LONGEST_SECONDS, left))


def fetch_timeout(deadline: float, accepted_at: float) -> float:
    """A download gets the rest of the budget, but never less than a minute.

    A render that lands on the deadline still has a result to collect, and a stalled
    download has to end soon after the budget does.
    """
    left = remaining(deadline, accepted_at)
    return FETCH_SECONDS if left is None else min(FETCH_SECONDS, max(FETCH_FLOOR_SECONDS, left))


def durations(terminal: dict, accepted_at: float, observed_at: float) -> dict:
    """The job's own span, and its wait for the slot.

    `accepted_at` is when the POST returned, which for a queued job is when it started
    waiting. The studio's own timestamps say when the job actually began, so a figure
    taken beside another run does not quietly include a queue.
    """
    started_at = terminal.get("started_at")
    finished_at = terminal.get("finished_at")
    if not isinstance(started_at, (int, float)):
        return {"active": round(observed_at - accepted_at, 1)}
    end = finished_at if isinstance(finished_at, (int, float)) else observed_at
    return {
        "queue_wait": round(max(0.0, started_at - accepted_at), 1),
        "active": round(max(0.0, end - started_at), 1),
    }


def await_terminal(
    base: str, operation: str, deadline: float, accepted_at: float, stages: StageRecorder | None = None
) -> dict | None:
    """Poll until the operation ends, then return its state. None means the deadline.

    A 404 is an answer, not a flaky link: a studio that restarted between two runs has
    forgotten the operation the checkpoint names, and waiting longer cannot bring it back.
    """
    stalls = 0
    asked = False
    while True:
        # Ask once before judging the deadline: a resumed operation can be older than the
        # deadline and long finished, and its answer is the record, not a timeout.
        if asked and deadline and time.time() - accepted_at > deadline:
            return None
        asked = True
        try:
            state = call(base, f"/api/v1/operations/{operation}", timeout=poll_timeout(deadline, accepted_at))
        except urllib.error.HTTPError as failure:
            if failure.code == 404:
                raise OperationGone(operation) from None
            stalls += 1
            print(f"  poll failed ({failure}); retry {stalls}", flush=True)
            if stalls >= 10:
                raise
            time.sleep(2.0)
            continue
        except (TimeoutError, urllib.error.URLError) as failure:
            stalls += 1
            print(f"  poll failed ({failure}); retry {stalls}", flush=True)
            if stalls >= 10:
                raise
            time.sleep(2.0)
            continue
        stalls = 0
        if stages is not None:
            stages.observe(state.get("progress"))
        if state["status"] in ("succeeded", "failed", "cancelled"):
            return state
        time.sleep(POLL_SECONDS)


def request_cancel(base: str, operation: str) -> bool:
    with contextlib.suppress(Exception):
        call(base, f"/api/v1/operations/{operation}/cancel", {}, method="POST", timeout=30)
        return True
    return False


def _drive(
    base: str,
    case: dict,
    machine: str,
    payload: dict,
    fingerprint_value: str,
    phase_path: Path,
    out: Path,
    started: float,
    deadline: float,
    force: bool = False,
    stages: StageRecorder | None = None,
) -> dict:
    """Submit unless this campaign already has an operation, then wait for it to end.

    An operation that finished but whose result never arrived is fetched here rather than
    generated again, so a dropped download costs a download and not a GPU run. A studio
    that restarted has forgotten the operation, and then this submits the case again.
    """
    resumed = {} if force else read_checkpoint(phase_path, fingerprint_value)
    operation = resumed.get("operation")
    accepted_at = resumed.get("accepted_at")
    submitted_now = False
    terminal = None
    if operation is not None:
        try:
            terminal = await_terminal(base, operation, deadline, accepted_at or started, stages)
        except OperationGone:
            operation, terminal = None, None

    if operation is None:
        try:
            accepted = call(base, "/api/v1/operations", {"kind": case["kind"], **payload}, method="POST")
        except urllib.error.HTTPError as failure:
            return {"status": "rejected", "error": failure.read().decode()[:300]}
        operation = accepted["id"]
        accepted_at = time.time()
        submitted_now = True
        write_checkpoint(
            phase_path,
            {
                "operation": operation,
                "accepted_at": accepted_at,
                "fingerprint": fingerprint_value,
                "phase": "submitted",
            },
        )
        terminal = await_terminal(base, operation, deadline, accepted_at, stages)

    if terminal is None:
        cancelled = request_cancel(base, operation)
        return {
            "status": "timeout",
            "operation": operation,
            "error": f"no terminal status within {deadline:g} s; cancel requested={cancelled}",
        }

    terminal_at = time.time()
    record = {"status": terminal["status"], "kind": case["kind"], "operation": operation}
    record["error"] = (terminal.get("error") or "")[:300]
    if accepted_at:
        record.update(durations(terminal, accepted_at, terminal_at))
    if submitted_now and accepted_at is not None:
        record["submit_to_accept"] = round(accepted_at - started, 1)
    write_checkpoint(phase_path, {**record, "accepted_at": accepted_at, "fingerprint": fingerprint_value})

    if terminal["status"] == "succeeded":
        fetched_at = time.time()
        try:
            with urllib.request.urlopen(
                f"{base}/api/v1/operations/{operation}/result",
                timeout=fetch_timeout(deadline, accepted_at or started),
            ) as answer:
                body = answer.read()
        except (urllib.error.URLError, OSError, http.client.HTTPException) as failure:
            # The row keeps the operation, so the next run fetches this result instead of
            # generating it again. A lost download must not read as a lost result.
            record.update(status="fetch_failed", error=f"the result did not arrive: {failure}"[:300])
            write_checkpoint(phase_path, {**record, "accepted_at": accepted_at, "fingerprint": fingerprint_value})
            return record
        record["fetch"] = round(time.time() - fetched_at, 1)
        facts = output_facts(body, case["kind"])
        record.update(facts)
        metadata = result_metadata(body)
        if metadata is not None:
            record["engine_metadata"] = metadata
        results = out.parent / "results" / machine
        results.mkdir(parents=True, exist_ok=True)
        # Two parts of the name, for two different collisions. The case-id digest keeps two
        # ids that read alike after slugging apart, and the media digest keeps a repeat
        # trial with different bytes a second file, so the earlier row keeps its own.
        name = f"{slug(case['id'])}-{sha256(case['id'].encode())[:8]}-{facts['sha256'][:16]}.bin"
        (results / name).write_bytes(body)
        record["file"] = f"results/{machine}/{name}"
        write_checkpoint(
            phase_path,
            {**record, "accepted_at": accepted_at, "fingerprint": fingerprint_value, "phase": "downloaded"},
        )
    return record


def run_case(
    base: str,
    case: dict,
    machine: str,
    fingerprint_value: str,
    assets: Path,
    digests: dict[str, str],
    work: Path,
    out: Path,
    deadline: float,
    force: bool = False,
    stages: StageRecorder | None = None,
) -> dict:
    """One case, with the free memory sampled from the submit to the terminal status.

    The sampler is the point of the row: a figure taken only at the two ends of a job
    misses the peak of a job that allocates and frees inside itself.
    """
    payload = resolve(case["machines"][machine], assets, digests)
    sampler = MemorySampler(base)
    stages = StageRecorder()
    sampler.start()
    started = time.time()
    try:
        record = _drive(
            base,
            case,
            machine,
            payload,
            fingerprint_value,
            checkpoint_path(work, machine, case["id"], out),
            out,
            started,
            deadline,
            force,
            stages,
        )
    except Exception as error:
        # One case's HTTP failure is one row, not the end of the campaign. The row says
        # what happened, and a failed row is not a finished one, so the next run retries
        # this case and skips the cases that did finish.
        record = {"status": "case_failed", "error": f"{type(error).__name__}: {error}"[:300]}
    finally:
        # A download that throws must not leave this sampler running until the process
        # ends, and must not hide the exception that stopped the case.
        memory = sampler.finish()
    record.update({"id": case["id"], "fingerprint": fingerprint_value, "seconds": round(time.time() - started, 1)})
    record.update(memory)
    record["stages"] = stages.finish()
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--machine", required=True, choices=("cuda", "mlx"), help="the key in the manifest")
    parser.add_argument("--base", default="http://127.0.0.1:8899")
    parser.add_argument("--work", default="/tmp/parity")
    parser.add_argument("--matrix", default="", help="defaults to <work>/matrix.jsonl")
    parser.add_argument("--assets", default="", help="defaults to <work>/assets")
    parser.add_argument("--out", default="", help="defaults to <work>/results-<machine>.jsonl")
    parser.add_argument("--only", default="", help="run the cases whose id contains this text")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--deadline", type=float, default=1800.0, help="seconds one case may take, 0 for no limit")
    parser.add_argument("--force", action="store_true", help="run a case this campaign already finished")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit nonzero when a case did not succeed or none of the selected cases were run",
    )
    parser.add_argument("--list-cases", action="store_true", help="print the selected case ids and exit")
    parser.add_argument(
        "--reuse-compatible",
        action="store_true",
        help="reuse the campaign.json on disk even when this tree differs from it",
    )
    arguments = parser.parse_args()
    if not math.isfinite(arguments.deadline) or arguments.deadline < 0:
        raise SystemExit("--deadline must be zero or more seconds")

    work = Path(arguments.work)
    out = Path(arguments.out or work / f"results-{arguments.machine}.jsonl")
    assets = Path(arguments.assets or work / "assets")
    matrix = Path(arguments.matrix or work / "matrix.jsonl")
    cases = [json.loads(line) for line in matrix.read_text().splitlines()]
    if arguments.only:
        cases = [case for case in cases if arguments.only in case["id"]]
    if arguments.limit:
        cases = cases[: arguments.limit]
    if arguments.list_cases:
        for case in cases:
            print(case["id"])
        return 0

    digests = load_assets(work)
    manifest_path = work / f"campaign-{arguments.machine}.json"
    try:
        live = live_configuration(
            call(arguments.base, "/api/v1/state"),
            lambda workspace, backend_id: call(
                arguments.base,
                f"/api/v1/{WORKSPACE_ROUTES[workspace]}/backends/{backend_id}",
            ),
        )
    except (urllib.error.URLError, OSError) as failure:
        raise SystemExit(f"No studio at {arguments.base}: {failure}. Start one first.") from None
    recorded_build = (live["studio"].get("build") or {}).get("commit")
    runner_commit = git_sha()
    if recorded_build and "unknown" not in (recorded_build, runner_commit) and recorded_build != runner_commit:
        raise SystemExit(
            f"The studio at {arguments.base} runs {recorded_build}, and this runner is at {runner_commit}. "
            "A figure from one would be attributed to the other. Restart the studio from this checkout."
        )
    manifest = campaign_manifest(arguments.machine, digests, live)
    if manifest_path.is_file():
        recorded = json.loads(manifest_path.read_text())
        differing = sorted(key for key, value in manifest.items() if recorded.get(key) != value)
        if differing:
            # A flag that waived every difference attached new runs to a model the old
            # campaign never measured. Only what cannot change a figure may differ.
            harmless = set(differing) <= REUSABLE_FIELDS
            if not (arguments.reuse_compatible and harmless):
                note = (
                    " --reuse-compatible covers only "
                    + ", ".join(sorted(REUSABLE_FIELDS))
                    + ", and this is not one of those."
                    if arguments.reuse_compatible
                    else " Start a new --work directory, or pass --reuse-compatible to keep the old results."
                )
                raise SystemExit(f"{manifest_path.name} records a different {', '.join(differing)}.{note}")
        manifest = recorded
    else:
        manifest_path.write_text(json.dumps(manifest, indent=1) + "\n")

    fingerprints = {case["id"]: fingerprint(case, manifest) for case in cases}
    repair_tail(out)
    finished = set() if arguments.force else done(out, fingerprints, work)
    print(f"{arguments.machine}: {len(cases)} cases, {len(finished)} already done", flush=True)

    ran = skipped = failed = 0
    for case in cases:
        if case["id"] in finished:
            skipped += 1
            continue
        record = run_case(
            arguments.base,
            case,
            arguments.machine,
            fingerprints[case["id"]],
            assets,
            digests,
            work,
            out,
            arguments.deadline,
            arguments.force,
        )
        print(f"{case['id']}: {record['status']} {record['seconds']} s {record.get('error', '')}", flush=True)
        with out.open("a") as handle:
            handle.write(json.dumps(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        ran += 1
        failed += record["status"] != "succeeded"
    print(f"{arguments.machine}: ran {ran}, skipped {skipped}, did not succeed {failed}", flush=True)
    if not arguments.strict:
        return 0
    complete = done(out, fingerprints, work)
    return 0 if all(case["id"] in complete for case in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
