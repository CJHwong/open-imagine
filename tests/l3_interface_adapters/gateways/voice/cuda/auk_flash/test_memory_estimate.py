"""The AuK Flash CUDA peak follows the device's weight strategy."""

from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.memory_estimate import estimate_peak_gib


def test_each_mode_keeps_the_measured_peak_on_shared_memory():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=True) == 20.6
    assert estimate_peak_gib({"mode": "design", "seconds": 12}, integrated=True) == 20.7
    assert estimate_peak_gib({"mode": "clone", "seconds": 4}, integrated=True) == 20.6
    assert estimate_peak_gib({"mode": "edit", "seconds": 4}, integrated=True) == 20.6


def test_a_card_with_its_own_memory_keeps_the_f32_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}, integrated=False) == 31.1
    assert estimate_peak_gib({"mode": "design", "seconds": 12}, integrated=False) == 31.2


def test_a_zero_seconds_keeps_the_base_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 0}, integrated=True) == 20.5


def test_the_mode_defaults_to_design():
    assert estimate_peak_gib({}, integrated=True) == 20.5


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "generate", "seconds": 4}, integrated=True) is None


def test_an_invalid_seconds_fails_closed():
    assert estimate_peak_gib({"mode": "design", "seconds": -1}, integrated=True) is None
    assert estimate_peak_gib({"mode": "design", "seconds": "4"}, integrated=True) is None
    assert estimate_peak_gib({"mode": "design", "seconds": True}, integrated=True) is None
