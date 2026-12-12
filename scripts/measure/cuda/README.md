# Measuring CUDA compute

The shared runner in `scripts/measure/run_matrix.py` owns the product timing and the result
schema. This directory holds the CUDA-only instruments: the device profile, the practical
ceilings, and the stage and kernel probes. It does not change a backend.

## Files

| File | What it does |
|---|---|
| `device_profile.py` | Prints one JSON document: host, driver, device properties, the wheel's `arch_list`, and the library versions. Run it with the interpreter under test. |
| `baseline.py` | Measures streaming bandwidth, bf16 and fp8 GEMM, torchao FP8 and NVFP4 linears, and the bias-versus-split GEMM. Each row names the kernel that ran. |
| `attention.py` | Compares the PyTorch SDPA backends at the model attention shapes and names the kernel that ran. |
| `kernel_profile.py` | `StageProfiler` records NVTX ranges plus CUDA event and wall time per stage. `kernel_totals` aggregates CUDA time by kernel name around one callable. |

## Rules

1. One GPU job at a time. List the users before a run:
   `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`.
2. Record the machine with the measurement: driver, torch, CUDA, clock, power and
   temperature. `device_profile.py` does the static half.
3. A profiler changes timing. Use `kernel_profile.py` to rank kernels, then take the
   end-to-end figure from an uninstrumented run.
4. Measure the path the product takes. A GEMM from a scratch script is a ceiling, not a
   request. Say which one a number came from.
5. Storage format is not compute format. A quantized checkpoint can dequantize at load, and
   a weight-only build can compute in bf16. Read the kernel name, not the dtype.
6. A small-M GEMM is usually bandwidth-bound. Compare it with its weight traffic divided by
   the measured bandwidth before calling the kernel inefficient.
