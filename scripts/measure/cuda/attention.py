"""Which scaled-dot-product attention backend runs at the model shapes, and how fast.

    python scripts/measure/cuda/attention.py

The transformers in the studio use `F.scaled_dot_product_attention`, directly or through
diffusers, so the backend PyTorch selects is the kernel the model runs. This compares the
backends that this wheel offers at the video and image shapes: non-causal, head dimension
128, bf16, no mask. Each row names the kernel that ran.

A faster microbenchmark is a lead, not a change. Before selecting another backend, confirm
that it supports the mask, dtype and head dimensions the product uses, and check the
numerical difference.
"""

import os
import statistics
from functools import partial

os.environ.setdefault("TRITON_PTXAS_PATH", "/usr/local/cuda/bin/ptxas")

import torch
import torch.nn.functional as functional


def timed(fn, repeats: int = 10, warmup: int = 3) -> float:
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
    rows = sorted(prof.key_averages(), key=lambda row: -row.device_time_total)[:2]
    return "; ".join(f"{row.key[:70]} {row.device_time_total / 1000:.2f}ms" for row in rows)


def available_backends() -> dict:
    from torch.nn.attention import SDPBackend

    return {
        # The product makes no choice: it calls SDPA and lets PyTorch pick.
        "default": (True, None),
        "flash": (torch.backends.cuda.flash_sdp_enabled(), SDPBackend.FLASH_ATTENTION),
        "efficient": (torch.backends.cuda.mem_efficient_sdp_enabled(), SDPBackend.EFFICIENT_ATTENTION),
        "cudnn": (torch.backends.cuda.cudnn_sdp_enabled(), SDPBackend.CUDNN_ATTENTION),
        "math": (torch.backends.cuda.math_sdp_enabled(), SDPBackend.MATH),
    }


def compare(heads: int, seq: int, head_dim: int = 128) -> None:
    from torch.nn.attention import sdpa_kernel

    query = torch.randn(1, heads, seq, head_dim, device="cuda", dtype=torch.bfloat16)
    key = torch.randn_like(query)
    value = torch.randn_like(query)
    attention = partial(functional.scaled_dot_product_attention, query, key, value)
    flops = 4 * heads * seq * seq * head_dim
    # The math backend materialises the score matrix. Skip it when that alone is large.
    score_gib = heads * seq * seq * 4 / 2**30
    print(f"heads {heads} seq {seq} head_dim {head_dim}")
    for name, (enabled, backend) in available_backends().items():
        if not enabled:
            print(f"  {name:10} disabled")
            continue
        if name == "math" and score_gib > 8:
            print(f"  {name:10} skipped (would materialise {score_gib:.1f} GiB)")
            continue
        try:
            # Time and profile inside the same scoped choice: a kernel read outside it
            # names the default backend, not the one that was timed.
            if backend is None:
                seconds = timed(attention, repeats=5 if seq >= 8192 else 10)
                ran = kernels(attention)
            else:
                with sdpa_kernel([backend]):
                    seconds = timed(attention, repeats=5 if seq >= 8192 else 10)
                    ran = kernels(attention)
            print(f"  {name:10} {flops / seconds / 1e12:7.1f} TFLOP/s | {ran}")
        except Exception as error:  # a backend that refuses a shape is a result to record
            print(f"  {name:10} failed ({type(error).__name__}: {str(error)[:90]})")
    del query, key, value
    torch.cuda.empty_cache()


def compare_numbers(heads: int = 8, seq: int = 2048, head_dim: int = 128) -> None:
    """How far a backend's bf16 output is from the default backend's."""
    from torch.nn.attention import SDPBackend, sdpa_kernel

    query = torch.randn(1, heads, seq, head_dim, device="cuda", dtype=torch.bfloat16)
    key = torch.randn_like(query)
    value = torch.randn_like(query)
    with torch.no_grad():
        reference = functional.scaled_dot_product_attention(query, key, value)
        scale = reference.float().abs().mean().item()
        for name, backend in [
            ("flash", SDPBackend.FLASH_ATTENTION),
            ("cudnn", SDPBackend.CUDNN_ATTENTION),
            ("efficient", SDPBackend.EFFICIENT_ATTENTION),
        ]:
            with sdpa_kernel([backend]):
                out = functional.scaled_dot_product_attention(query, key, value)
            difference = (out.float() - reference.float()).abs()
            print(
                f"  {name:10} max abs diff {difference.max().item():.3e} "
                f"mean {difference.mean().item():.3e} against a mean magnitude of {scale:.3e}"
            )
    del query, key, value
    torch.cuda.empty_cache()


def main() -> None:
    from device_profile import profile

    print(profile())
    print("numerical difference from the default backend")
    compare_numbers()
    for heads, seq in [(56, 4096), (56, 8192), (32, 4096), (32, 8192), (32, 16384)]:
        compare(heads, seq)


if __name__ == "__main__":
    main()
