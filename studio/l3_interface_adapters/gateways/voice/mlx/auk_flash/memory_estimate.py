"""The AuK memory bound, re-exported at the Flash path. AuK Base imports it from auk_runtime."""

from studio.l3_interface_adapters.gateways.voice.auk_runtime.memory_estimate import (
    CLONE_BASE_GIB,
    CLONE_GIB_PER_CALL_SECOND,
    CLONE_GIB_PER_REFERENCE_SECOND,
    DESIGN_BASE_GIB,
    DESIGN_GIB_PER_CALL_SECOND,
    LONGEST_REFERENCE_SECONDS,
    MARGIN_GIB,
    SHORTEST_CALL_SECONDS,
    SHORTEST_REFERENCE_SECONDS,
    estimate_peak_gib,
)

__all__ = [
    "CLONE_BASE_GIB",
    "CLONE_GIB_PER_CALL_SECOND",
    "CLONE_GIB_PER_REFERENCE_SECOND",
    "DESIGN_BASE_GIB",
    "DESIGN_GIB_PER_CALL_SECOND",
    "LONGEST_REFERENCE_SECONDS",
    "MARGIN_GIB",
    "SHORTEST_CALL_SECONDS",
    "SHORTEST_REFERENCE_SECONDS",
    "estimate_peak_gib",
]
