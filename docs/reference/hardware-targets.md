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
