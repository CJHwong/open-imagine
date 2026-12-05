"""The GPU, driver and library versions under test, as one JSON document.

Run it with the interpreter of the environment under test:

    python scripts/measure/cuda/device_profile.py

It records what the machine reports, not what a specification claims. Read the device and
the `arch_list` before trusting a precompiled kernel: a wheel can run on a compute
capability it was not built for.
"""

import ctypes
import importlib.metadata
import json
import platform
import subprocess

PACKAGES = ("torch", "triton", "torchao", "mslk", "transformers", "diffusers", "accelerate", "peft")


def versions() -> dict[str, str]:
    found = {}
    for name in PACKAGES:
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            found[name] = "absent"
    return found


def driver_state() -> dict:
    """The driver version, clocks, power and temperature that nvidia-smi reports."""
    fields = "driver_version,clocks.max.sm,clocks.current.sm,power.draw,temperature.gpu,utilization.gpu"
    try:
        output = subprocess.run(
            ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return {"available": False}
    keys = [field.split(".")[-1] for field in fields.split(",")]
    return {"available": True, **dict(zip(keys, (value.strip() for value in output.split(",")), strict=True))}


def cublas_version(library: str) -> str:
    """The cuBLAS version the process loads, or "unavailable"."""
    try:
        handle = ctypes.CDLL(library)
        version = ctypes.c_int()
        handle.cublasGetVersion(ctypes.byref(version))
    except (OSError, AttributeError):
        return "unavailable"
    return f"{version.value // 1000}.{version.value % 1000}"


def profile() -> dict:
    import torch

    props = torch.cuda.get_device_properties(0)
    return {
        "host": {
            "machine": platform.machine(),
            "platform": platform.platform(),
            "kernel": platform.release(),
            "python": platform.python_version(),
        },
        "device": {
            "name": props.name,
            "compute_capability": torch.cuda.get_device_capability(0),
            "multi_processor_count": props.multi_processor_count,
            "total_memory_gib": round(props.total_memory / 2**30, 1),
            "is_integrated": getattr(props, "is_integrated", None),
            "l2_cache_bytes": props.L2_cache_size,
            "regs_per_multiprocessor": props.regs_per_multiprocessor,
            "max_threads_per_multi_processor": props.max_threads_per_multi_processor,
            "shared_memory_per_block_optin": props.shared_memory_per_block_optin,
        },
        "build": {
            "torch": torch.__version__,
            "torch_cuda": torch.version.cuda,
            "cudnn": torch.backends.cudnn.version(),
            "arch_list": torch.cuda.get_arch_list(),
            "cublas": cublas_version("libcublas.so.13")
            if torch.version.cuda and torch.version.cuda >= "13"
            else cublas_version("libcublas.so.12"),
        },
        "packages": versions(),
        "driver": driver_state(),
    }


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2))
