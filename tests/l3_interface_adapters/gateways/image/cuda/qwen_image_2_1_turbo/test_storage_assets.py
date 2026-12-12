from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.storage_assets import (
    DEFAULT_REVISION,
    storage_assets,
)
from studio.l3_interface_adapters.gateways.image.qwen_cuda_runtime import qwen21_cuda_child as child


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section


def test_the_checkpoint_is_declared_at_the_pinned_revision():
    assert storage_assets(Config({}))[0].revision == "fc13ba1986fcb905854dc8de2f52eee395f49b5b"
    assert storage_assets(Config({"revision": "abc"}))[0].revision == "abc"


def test_another_checkpoint_carries_no_pin():
    assert storage_assets(Config({"model": "me/my-pack"}))[0].revision == ""


def test_the_child_pins_the_same_revision_it_cannot_import():
    assert child.DEFAULT_REVISION == DEFAULT_REVISION
