"""The Flash path re-exports the shared AuK bound without a second copy."""

from studio.l3_interface_adapters.gateways.voice.auk_runtime.memory_estimate import estimate_peak_gib as shared
from studio.l3_interface_adapters.gateways.voice.mlx.auk_flash.memory_estimate import estimate_peak_gib as flash


def test_the_flash_path_re_exports_the_shared_bound():
    assert flash is shared
