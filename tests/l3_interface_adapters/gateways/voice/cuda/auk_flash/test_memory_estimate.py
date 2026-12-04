"""The AuK Flash CUDA peak keeps the whole footprint and a measured transient."""

from studio.l3_interface_adapters.gateways.voice.cuda.auk_flash.memory_estimate import estimate_peak_gib


def test_each_mode_keeps_the_measured_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 4}) == 28.1
    assert estimate_peak_gib({"mode": "design", "seconds": 12}) == 28.2
    assert estimate_peak_gib({"mode": "clone", "seconds": 4}) == 28.1
    assert estimate_peak_gib({"mode": "edit", "seconds": 4}) == 28.1


def test_a_zero_seconds_keeps_the_base_peak():
    assert estimate_peak_gib({"mode": "design", "seconds": 0}) == 28.0


def test_the_mode_defaults_to_design():
    assert estimate_peak_gib({}) == 28.0


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "generate", "seconds": 4}) is None


def test_an_invalid_seconds_fails_closed():
    assert estimate_peak_gib({"mode": "design", "seconds": -1}) is None
    assert estimate_peak_gib({"mode": "design", "seconds": "4"}) is None
    assert estimate_peak_gib({"mode": "design", "seconds": True}) is None
