from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.storage_assets import storage_assets


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section


def test_the_checkpoint_is_declared_at_the_pinned_revision():
    assert storage_assets(Config({}))[0].revision == "78e5ab79e49aa9a25abe8799eff2c4d73a1c3216"
    assert storage_assets(Config({"revision": "abc"}))[0].revision == "abc"


def test_another_checkpoint_carries_no_pin():
    assert storage_assets(Config({"checkpoint": "me/drama"}))[0].revision == ""
