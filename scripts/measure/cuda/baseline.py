"""Practical GB10 ceilings and GEMM dispatch, with the kernel that ran.

Run it with the interpreter of the environment under test, on a free GPU:

    python scripts/measure/cuda/baseline.py

The figures are medians over repeated CUDA-event timings. Each GEMM row also names the
kernel that ran, because a dtype or a library name does not prove the instruction path.
The bias rows test the H3 decoder finding: a bias can move a GEMM off cuBLAS's native
SM121 kernel, and a separate multiply and add can be faster.

This is a microbenchmark. Its shapes are representative, not a product request. Use the
stage profile to decide which shapes matter, then time those here.
"""

import os
import statistics
from functools import partial

os.environ.setdefault("TRITON_PTXAS_PATH", "/usr/local/cuda/bin/ptxas")

import torch
import torch.nn.functional as functional


def timed(fn, repeats: int = 20, warmup: int = 5) -> float:
    for _ in range(warmup):
        fn()
    torch.cuda.synchronize()
    samples = []
    for _ in range(repeats):
        start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        start.record()
        fn()
        end.record()
        end.synchronize()
        samples.append(start.elapsed_time(end) / 1000)
    return statistics.median(samples)


def kernels(fn) -> str:
    from torch.profiler import ProfilerActivity, profile

    with profile(activities=[ProfilerActivity.CUDA]) as prof:
        fn()
        torch.cuda.synchronize()
    rows = sorted(prof.key_averages(), key=lambda row: -row.device_time_total)[:3]
    return "; ".join(f"{row.key[:76]} {row.device_time_total / 1000:.2f}ms" for row in rows)


def split_linear(x, weight, bias):
    return functional.linear(x, weight) + bias


def run_layer(layer, x):
    return layer(x)


def bandwidth() -> None:
    size = 4 * 2**30
    source = torch.empty(size, dtype=torch.uint8, device="cuda")
    target = torch.empty_like(source)
    seconds = timed(partial(target.copy_, source))
    print(f"copy 4 GiB: {2 * size / seconds / 1e9:.0f} GB/s")
    floats = torch.ones(size // 4, device="cuda", dtype=torch.float32)
    seconds = timed(floats.sum)
    print(f"read 4 GiB fp32 sum: {size / seconds / 1e9:.0f} GB/s")
    del floats, source, target
    torch.cuda.empty_cache()


def gemm(m: int, n: int, k: int, label: str) -> None:
    a = torch.randn(m, k, device="cuda", dtype=torch.bfloat16)
    b = torch.randn(n, k, device="cuda", dtype=torch.bfloat16)
    flops = 2 * m * n * k
    multiply = partial(torch.matmul, a, b.t())
    seconds = timed(multiply)
    print(f"{label:12} bf16 {m}x{n}x{k}: {flops / seconds / 1e12:6.1f} TFLOP/s | {kernels(multiply)}")
    a8, b8 = a.to(torch.float8_e4m3fn), b.to(torch.float8_e4m3fn)
    one = torch.tensor(1.0, device="cuda")
    multiply_fp8 = partial(torch._scaled_mm, a8, b8.t(), scale_a=one, scale_b=one, out_dtype=torch.bfloat16)
    try:
        seconds = timed(multiply_fp8)
        print(f"{label:12} fp8  {m}x{n}x{k}: {flops / seconds / 1e12:6.1f} TFLOP/s")
    except Exception as error:  # an unsupported format is a result to record
        print(f"{label:12} fp8  {m}x{n}x{k}: unsupported ({type(error).__name__}: {str(error)[:100]})")
    del a, b, a8, b8
    torch.cuda.empty_cache()


def bias_gemm(m: int, n: int, k: int, label: str) -> None:
    """The same GEMM with a bias, and as a separate multiply and add."""
    x = torch.randn(m, k, device="cuda", dtype=torch.bfloat16)
    weight = torch.randn(n, k, device="cuda", dtype=torch.bfloat16)
    bias = torch.randn(n, device="cuda", dtype=torch.bfloat16)
    flops = 2 * m * n * k
    fused = partial(functional.linear, x, weight, bias)
    seconds = timed(fused)
    print(f"{label:22} fused  {m}x{n}x{k}: {flops / seconds / 1e12:6.1f} TFLOP/s | {kernels(fused)}")
    split = partial(split_linear, x, weight, bias)
    seconds = timed(split)
    print(f"{label:22} split  {m}x{n}x{k}: {flops / seconds / 1e12:6.1f} TFLOP/s | {kernels(split)}")
    del x, weight, bias
    torch.cuda.empty_cache()


def quantized_linears() -> None:
    try:
        from torchao.prototype.mx_formats import (  # ty: ignore[unresolved-import]
            NVFP4DynamicActivationNVFP4WeightConfig,
        )
        from torchao.quantization import (  # ty: ignore[unresolved-import]
            Float8DynamicActivationFloat8WeightConfig,
            PerRow,
            quantize_,
        )
    except ImportError as error:
        print(f"torchao not available: {error}")
        return
    for m, n, k, label in [(8192, 8192, 8192, "square"), (4096, 12288, 3072, "dit-like"), (16, 4096, 4096, "decode")]:
        x = torch.randn(m, k, device="cuda", dtype=torch.bfloat16)
        flops = 2 * m * n * k
        for name, config in [
            ("fp8 rowwise", Float8DynamicActivationFloat8WeightConfig(granularity=PerRow())),
            ("nvfp4 w4a4", NVFP4DynamicActivationNVFP4WeightConfig()),
        ]:
            layer = torch.nn.Linear(k, n, bias=False, device="cuda", dtype=torch.bfloat16)
            run = partial(run_layer, layer, x)
            try:
                quantize_(layer, config)
                with torch.inference_mode():
                    seconds = timed(run)
                print(f"{label:12} {name:12} {m}x{n}x{k}: {flops / seconds / 1e12:6.1f} TFLOP/s | {kernels(run)}")
            except Exception as error:  # an unsupported kernel is a result to record
                print(f"{label:12} {name:12} {m}x{n}x{k}: failed ({type(error).__name__}: {str(error)[:100]})")
            del layer
        del x
        torch.cuda.empty_cache()


def main() -> None:
    from device_profile import profile

    print(profile())
    bandwidth()
    for m, n, k, label in [(8192, 8192, 8192, "square"), (4096, 12288, 3072, "dit-like"), (16, 4096, 4096, "decode")]:
        gemm(m, n, k, label)
    quantized_linears()
    bias_gemm(1797, 2048, 8192, "h3-down-proj")
    # The same test on a wide shape: the fused bias wins there, so the H3 split is not a rule.
    bias_gemm(8192, 4096, 4096, "ltx-attn")
    bias_gemm(4096, 12288, 3072, "dit-like")
    bias_gemm(16, 4096, 4096, "decode")


if __name__ == "__main__":
    main()
