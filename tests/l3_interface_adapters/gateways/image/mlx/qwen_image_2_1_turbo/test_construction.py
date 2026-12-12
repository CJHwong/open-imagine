from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1_turbo.construction import PROVIDER
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1_turbo.memory_estimate import (
    QWEN_TURBO_WEIGHTS_GIB,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return self._section[key]


def test_the_8_bit_build_is_budgeted_at_the_most_it_held_between_runs():
    assert PROVIDER.resident_gib_for_config is not None
    assert PROVIDER.resident_gib_for_config(Config({"quantize": 8})) == 8.5


def test_every_other_build_keeps_the_weight_file_budget():
    assert PROVIDER.resident_gib_for_config is not None
    for section in ({}, {"quantize": 0}, {"quantize": None}, {"quantize": 4}):
        assert PROVIDER.resident_gib_for_config(Config(section)) == QWEN_TURBO_WEIGHTS_GIB
