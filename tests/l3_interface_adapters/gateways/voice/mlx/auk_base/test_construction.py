"""The Base provider shares AuK Flash's measured memory bound."""

from studio.l3_interface_adapters.gateways.voice.auk_runtime.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.voice.mlx.auk_base.construction import PROVIDER, memory_estimator


def test_the_base_provider_shares_the_measured_flash_bound():
    assert PROVIDER.estimator is not None
    assert memory_estimator(None) is estimate_peak_gib
    design = memory_estimator(None)(
        {"mode": "design", "text": "The next train leaves from platform three.", "seconds": 4.4}
    )
    assert design is not None and design >= 24.0
