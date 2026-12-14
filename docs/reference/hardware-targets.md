# Hardware targets

Open Imagine has two primary hardware platforms. Defaults, limits and performance claims come
from them.

| Role | Platform | Runtime |
|---|---|---|
| Primary | MacBook Pro M5 Pro, 64 GB unified memory | MLX |
| Primary | NVIDIA DGX Spark (GB10), 128 GB unified memory | CUDA |
| Optional compatibility | M1 Pro, 32 GB unified memory | MLX |

The M1 Pro is a compatibility target. Its measurements stay in their own section, marked
historical. They do not set product defaults, model selection, memory budgets, cache policies
or capability limits for the primary platforms.

## NVFP4 on the Spark

The GB10 reports compute capability 12.1 (`sm_121`). The transformers NVFP4 hub kernel at
`kernels-community/nvfp4-gemm` ships builds for 10.0a and 12.0a only, so a load with
`NVFP4Config` fails at quantization with `no kernel image is available for execution on the
device`. torchao 0.18 has no inference NVFP4 path. The CUDA language providers load bf16.
An NVFP4 language model needs a vLLM or TensorRT-LLM runtime with an NVFP4 checkpoint, and
that changes the models it serves.

## Free pages on the Spark

The GB10 shares its memory between CPU and GPU, but the CUDA driver allocates from free
pages. It does not take the clean model files that `MemAvailable` counts. Measured on
2026-12-14 with 76 GiB of model files cached: `MemAvailable` read 118 GiB while the driver
reported 42 GiB, and a new CUDA context failed when three models held 86 GiB. After
`posix_fadvise(DONTNEED)` on the cache, `MemFree` rose from 43 to 117 GiB and the driver
reported 116 GiB free. Swap does not count either: with 9.3 GiB of swap free and 3.6 GiB of
`MemFree`, the driver still had 2.8 GiB.

Admission on a GB10 therefore reads `MemFree`, and it frees an eligible warm model before
dropping the model files, because the load that follows reads those files again. The
language writer is kept warm when a larger model can make the room. The Flash video
estimates come from free-page runs, 68.5 GiB small and 76.5 GiB large, not from the older
`MemAvailable` figures. The `boundary` policy still decides which models may stay resident.

## M1 Pro auxiliary envelope

The M1 Pro 32 GB runs lightweight auxiliary work; it does not set defaults. Measured on
2026-12-14 with the current packs through the studio API:

| Model | Case | Wall s | Peak GiB |
|---|---|---:|---:|
| Gemma 4 E4B, 4-bit | text Enhance, warm | 5.5 | 6.01 |
| Gemma 4 E4B, 4-bit | 9 pictures | 27.7 | 7.70 |
| Gemma 4 26B-A4B, 4-bit | text Enhance, warm | 20.9 | 16.37 |
| Gemma 4 26B-A4B, 4-bit | 9 pictures | 69.5 | 19.97 |

Swap stayed flat for E4B. The 26B run raised swap use to 6.6 GiB, so it is an exclusive
workload on 32 GB. Details are in `measured-memory-and-time.md` and the model's evaluation
notes. YuE2 and AuK Flash have no M1 row yet.

## Rules

1. Measure on a primary platform before you choose a default: model variant, quantization,
   inference runtime, memory budget, cache policy and capability limit. A figure from the M1
   is context, not a basis for a default.
2. Both primary platforms support the feature. A hardware-specific engine sits behind the same
   model ID and the same API and page contract. Where a real capability differs, publish the
   difference in the model's capabilities; do not hide it behind a compromise.
3. Reuse an existing runtime or provider on each platform. Do not add an inference stack when
   an existing child script or provider can run the model. On CUDA, a model that needs
   packages outside the studio's environment runs in a PEP 723 child, as the video and image
   engines do.
4. Record measurements with the platform, chip, memory, runtime versions, weights, precision
   and the commit. Keep M1 rows separate from M5 Pro and Spark rows.
5. A feature verified on one primary platform says which one. The other platform is unverified
   until a run on it says otherwise.
6. Prefer the warm path. A model that was resident stays resident; measure cold and warm
   separately, and state the policy a figure was taken under.
7. A platform-specific optimization may not change the request or result contract. Optimize
   inside the gateway.

## Where the figures live

- `docs/reference/measured-memory-and-time.md`: measured memory and time per platform.
  M1 Pro rows are historical and labeled.
- The model's `capabilities.py`: the limits the page and the API publish.
