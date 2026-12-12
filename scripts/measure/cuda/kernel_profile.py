"""CUDA stage and kernel timing for a studio path.

These helpers are measurement tools, not runtime code. Import them from a script that runs
with the interpreter of the environment under test. Nothing here loads a model or changes a
backend.

`StageProfiler` records one CUDA event pair and one wall-clock pair per named stage. It
records NVTX ranges too, so the same run can be read on an Nsight Systems timeline. It
synchronises once, when the results are read, so stages that overlap on the GPU keep their
own intervals.

`kernel_totals` aggregates the CUDA time of each kernel name around one callable. Use it on
a representative call after the stage profile names the expensive stage, not on every call.
A profiler changes timing; keep profiler runs separate from the uninstrumented benchmark.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter
from typing import Any


@dataclass(frozen=True)
class Stage:
    """One named stage: wall time and GPU event time, in seconds."""

    name: str
    wall_seconds: float
    gpu_seconds: float


class StageProfiler:
    """Record named stages, nested or not, over one or more calls."""

    def __init__(self) -> None:
        import torch

        self._torch = torch
        self._pending: list[tuple[str, float, float, Any, Any]] = []

    @contextmanager
    def stage(self, name: str):
        """Record one stage. A parent's GPU interval contains its children's."""
        torch = self._torch
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        wall_start = perf_counter()
        torch.cuda.nvtx.range_push(name)
        start.record()
        try:
            yield
        finally:
            end.record()
            torch.cuda.nvtx.range_pop()
            self._pending.append((name, wall_start, perf_counter(), start, end))

    def results(self) -> list[Stage]:
        """Synchronise once and return every recorded stage in completion order."""
        self._torch.cuda.synchronize()
        return [
            Stage(name, wall_end - wall_start, start.elapsed_time(end) / 1000)
            for name, wall_start, wall_end, start, end in self._pending
        ]

    def print(self) -> None:
        for stage in self.results():
            print(f"{stage.name:34} wall {stage.wall_seconds:9.3f}s  gpu {stage.gpu_seconds:9.3f}s")


def kernel_totals(fn, *, warmup: int = 1, repeats: int = 1, record_shapes: bool = False) -> list[dict]:
    """The CUDA time of each kernel name around `fn`, largest first.

    The times come from the profiler, so they include its own overhead. Use them to rank
    kernels, and take the end-to-end figure from an uninstrumented run.
    """
    import torch
    from torch.profiler import ProfilerActivity, profile

    for _ in range(warmup):
        fn()
    torch.cuda.synchronize()
    with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], record_shapes=record_shapes) as prof:
        for _ in range(repeats):
            fn()
        torch.cuda.synchronize()
    rows = []
    for row in prof.key_averages():
        # Operator rows carry the device time of the kernels they launched. Only a row
        # whose own device type is CUDA is a kernel: adding an operator and its children
        # would count the same time twice.
        if row.device_type != torch.autograd.DeviceType.CUDA:
            continue
        if row.device_time_total <= 0:
            continue
        rows.append(
            {
                "kernel": row.key,
                "calls": row.count,
                "cuda_ms": row.device_time_total / 1000,
                "self_cuda_ms": row.self_device_time_total / 1000,
            }
        )
    return sorted(rows, key=lambda row: -row["cuda_ms"])


def print_kernel_totals(rows: list[dict], limit: int = 20) -> None:
    for row in rows[:limit]:
        print(f"{row['cuda_ms']:10.2f} ms  {row['calls']:5d} calls  {row['kernel'][:96]}")
