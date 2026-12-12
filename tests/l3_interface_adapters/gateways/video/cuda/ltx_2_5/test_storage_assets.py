from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.storage_assets import storage_assets


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section


def test_the_checkpoint_is_declared_at_the_pinned_revision():
    assert storage_assets(Config({}))[0].revision == "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"
    assert storage_assets(Config({"revision": "abc"}))[0].revision == "abc"


def test_another_checkpoint_carries_no_pin():
    assert storage_assets(Config({"model": "me/ltx"}))[0].revision == ""
