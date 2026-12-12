"""The CUDA device check reads the driver's integrated attribute, and fails closed."""

import pytest

from studio.l3_interface_adapters.gateways.cuda_device import read_integrated


class Driver:
    def __init__(self, *, init=0, get=0, attribute=0, value=1):
        self.init, self.get, self.attribute, self.value = init, get, attribute, value

    def cuInit(self, flags):
        return self.init

    def cuDeviceGet(self, device, ordinal):
        device._obj.value = 0
        return self.get

    def cuDeviceGetAttribute(self, value, attribute, device):
        value._obj.value = self.value
        return self.attribute


def test_a_shared_device_answers_true():
    assert read_integrated(lambda name: Driver(value=1)) is True


def test_a_device_with_its_own_memory_answers_false():
    assert read_integrated(lambda name: Driver(value=0)) is False


@pytest.mark.parametrize("driver", [Driver(init=1), Driver(get=1), Driver(attribute=1)])
def test_a_refused_query_answers_false(driver):
    assert read_integrated(lambda name: driver) is False


def test_a_missing_driver_answers_false():
    def missing(name):
        raise OSError(name)

    assert read_integrated(missing) is False


def test_a_driver_without_the_call_answers_false():
    def incomplete(name):
        raise AttributeError("cuDeviceGetAttribute")

    assert read_integrated(incomplete) is False
