"""Whether the first CUDA device shares the host's memory, read from the driver.

The AuK child stores the weights autocast casts at bf16 only on such a device. Its
provider footprint and admission peak follow that choice, so the parent reads the same
device property. `torch.cuda.get_device_properties(...).is_integrated` is this attribute;
the studio does not import torch, so it asks the CUDA driver directly.

A driver that is missing or refuses the query answers False. A device with its own memory
then keeps the f32 weights and the conservative estimates, which is the safe answer.
"""

import ctypes
from functools import cache

CUDA_SUCCESS = 0
CU_DEVICE_ATTRIBUTE_INTEGRATED = 18


def read_integrated(load_driver=ctypes.CDLL) -> bool:
    """Read CU_DEVICE_ATTRIBUTE_INTEGRATED from device 0, without creating a context."""
    try:
        driver = load_driver("libcuda.so.1")
        if driver.cuInit(0) != CUDA_SUCCESS:
            return False
        device = ctypes.c_int()
        if driver.cuDeviceGet(ctypes.byref(device), 0) != CUDA_SUCCESS:
            return False
        integrated = ctypes.c_int()
        if (
            driver.cuDeviceGetAttribute(ctypes.byref(integrated), CU_DEVICE_ATTRIBUTE_INTEGRATED, device)
            != CUDA_SUCCESS
        ):
            return False
    except (OSError, AttributeError):
        return False
    return integrated.value == 1


@cache
def integrated_memory() -> bool:
    """The answer for this process. The device does not change while the studio runs."""
    return read_integrated()
