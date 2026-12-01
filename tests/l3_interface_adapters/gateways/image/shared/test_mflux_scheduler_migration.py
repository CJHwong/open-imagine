"""The upstream edit API now passes its default scheduler explicitly."""

from studio.l3_interface_adapters.gateways.image.shared.qwen_schedules import LINEAR_QUADRATIC, edit_schedule
from tests.support.heavy import heavy_modules


class FakeConfig:
    def __init__(self, scheduler="linear", **_rest):
        self.scheduler = scheduler


def test_custom_edit_replaces_the_upstream_default():
    modules = {"mflux.models.common.config.config": {"Config": FakeConfig}}
    with heavy_modules(modules), edit_schedule(LINEAR_QUADRATIC):
        assert FakeConfig(scheduler="linear").scheduler == LINEAR_QUADRATIC


def test_official_edit_replaces_the_upstream_default():
    from studio.l3_interface_adapters.gateways.image.shared.qwen21_turbo_schedule import (
        SCHEDULER_NAME,
        official_turbo_schedule,
    )
    from tests.l3_interface_adapters.gateways.image.shared.test_qwen21_turbo_schedule import Config, stubs

    with heavy_modules(stubs()), official_turbo_schedule():
        assert Config(scheduler="linear").scheduler == SCHEDULER_NAME
        assert Config(scheduler="qwen21_turbo").scheduler == SCHEDULER_NAME
        assert Config(scheduler="other").scheduler == "other"
