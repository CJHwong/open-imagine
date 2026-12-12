import pytest

from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.construction import memory_estimator
from studio.l4_frameworks_and_drivers.config import Config

GENERATE = {"kind": "image", "backend": "flux_3_klein", "mode": "generate", "size": "512x512"}


def flux3(settings):
    return Config("", (), "", (), {"flux_3_klein": settings})


@pytest.mark.parametrize(("settings", "measured"), (({}, True), ({"quantize": 8}, True), ({"quantize": 4}, False)))
def test_only_the_measured_eight_bit_weights_have_a_figure(settings, measured):
    assert (memory_estimator(flux3(settings))(GENERATE) is not None) is measured


@pytest.mark.parametrize("quantize", (0, 6, None))
def test_full_precision_or_another_width_has_no_figure(quantize):
    assert memory_estimator(flux3({"quantize": quantize}))(GENERATE) is None
