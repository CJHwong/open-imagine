"""The AuK CUDA memory bound on a device that shares the host's memory. No engine is loaded.

Flash and Base share its shape; each backend's module holds its own measured rows and rates.
A run moves memory by the resident model plus a term that grows with the square of the work:
the reference the clone reads and the longest call it writes. On the DGX Spark a 4.4 s clone
took 15.92 GiB at a 4.5 s reference and 41.27 at 120 s, so a fixed charge for every length
left a long clone 20 GiB uncharged. The first run also loads the model, which peaks near
20 GiB for a short call and is gone before the call starts, so the bound is the higher of the
cold load and the warm work, plus the margin.

An edit is one call with the same two terms, so it takes the clone bound. On 2026-12-07 cold
Flash edits at a 120 s call peaked at 31.62, 46.10 and 78.46 GiB from 24.5, 64.5 and 120 s
references, each under the clone bound at the same lengths.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

from studio.l3_interface_adapters.gateways.memory.inputs import _reference_seconds
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import (
    CUDA_CHUNK_SECONDS,
    chunk_text,
    estimate_seconds,
)

RESIDENT_GIB = 16.2
"""The loaded child through the studio; it sits above every warm short run measured."""
MARGIN_GIB = 0.6
MODES = ("clone", "design", "edit")


@dataclass(frozen=True)
class SharedMemoryBound:
    cold_gib: float
    """The highest cold peak a short call measured: the load, before the work."""
    reference_rate: float
    call_rate: float
    """The warm work is RESIDENT_GIB + (reference_rate x reference + call_rate x call) squared."""
    longest_reference: float
    longest_call: float
    longest_clone_call: float
    """The longest measured reference, call and clone or edit call. Past any, the bound is not known."""


def shared_memory_peak_gib(payload: Mapping[str, object], bound: SharedMemoryBound) -> float | None:
    lengths = _lengths(payload, bound)
    if lengths is None:
        return None
    reference, call = lengths
    longest = bound.longest_call if _mode(payload) == "design" else bound.longest_clone_call
    if reference > bound.longest_reference or call > longest:
        return None
    work = RESIDENT_GIB + (bound.reference_rate * reference + bound.call_rate * call) ** 2
    return round(max(bound.cold_gib, work) + MARGIN_GIB, 1)


def _lengths(payload: Mapping[str, object], bound: SharedMemoryBound) -> tuple[float, float] | None:
    """The reference seconds and the longest call's seconds, or None when they cannot be read."""
    mode = _mode(payload)
    seconds = _length(payload.get("seconds", 0))
    if mode not in MODES or seconds is None:
        return None
    # Design clones each call from a voice sample of about 7 s that it writes first. Its rows
    # were measured on that path, so the fit holds the sample and design reads no reference.
    reference = 0.0 if mode == "design" else _reference_seconds(payload.get("reference"))
    if reference is None:
        return None
    if mode == "edit":
        if not seconds and payload.get("template"):
            # A template such as Speed sets the call from the reference after admission reads
            # this payload. It cannot pass the longest edit call the backend allows, so charge that.
            return reference, bound.longest_clone_call
        return reference, seconds or reference  # one call: the requested seconds, or the reference length
    call = seconds or _longest_chunk(payload.get("text"))
    return None if call is None else (reference, call)


def _mode(payload: Mapping[str, object]) -> str:
    return str(payload.get("mode") or "design")


def _longest_chunk(text: object) -> float | None:
    """With no requested length, each call is one chunk of the text."""
    if not isinstance(text, str) or not text.strip():
        return None
    return max(estimate_seconds(chunk) for chunk in chunk_text(text, CUDA_CHUNK_SECONDS))


def _length(raw: object) -> float | None:
    """A requested length in seconds; 0 lets the adapter choose. None for anything else."""
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or not math.isfinite(raw) or raw < 0:
        return None
    return float(raw)
