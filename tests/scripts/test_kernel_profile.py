"""CPU-only checks for the CUDA kernel totals: only kernel rows, never their operators."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

KERNEL_PROFILE = Path(__file__).parents[2] / "scripts" / "measure" / "cuda" / "kernel_profile.py"


def load():
    spec = importlib.util.spec_from_file_location("kernel_profile", KERNEL_PROFILE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["kernel_profile"] = module
    spec.loader.exec_module(module)
    return module


def test_kernel_totals_counts_cuda_kernel_rows_and_skips_their_operators(monkeypatch):
    torch = pytest.importorskip("torch")
    kernel_profile = load()
    cuda, cpu = torch.autograd.DeviceType.CUDA, torch.autograd.DeviceType.CPU
    rows = [
        SimpleNamespace(
            key="aten::mm", count=1, device_type=cpu, device_time_total=9_000_000, self_device_time_total=0
        ),
        SimpleNamespace(
            key="cutlass_gemm",
            count=2,
            device_type=cuda,
            device_time_total=3_000_000,
            self_device_time_total=3_000_000,
        ),
        SimpleNamespace(key="empty", count=1, device_type=cuda, device_time_total=0, self_device_time_total=0),
        SimpleNamespace(
            key="softmax", count=1, device_type=cuda, device_time_total=1_000_000, self_device_time_total=800_000
        ),
    ]

    class FakeProfile:
        def __enter__(self):
            return self

        def __exit__(self, *arguments):
            return False

        def key_averages(self):
            return rows

    monkeypatch.setattr(torch.cuda, "synchronize", lambda: None)
    monkeypatch.setattr(torch.profiler, "profile", lambda **options: FakeProfile())

    assert kernel_profile.kernel_totals(lambda: None, warmup=0, repeats=1) == [
        {"kernel": "cutlass_gemm", "calls": 2, "cuda_ms": 3000.0, "self_cuda_ms": 3000.0},
        {"kernel": "softmax", "calls": 1, "cuda_ms": 1000.0, "self_cuda_ms": 800.0},
    ]
