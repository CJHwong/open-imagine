import threading
from unittest.mock import Mock

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l3_interface_adapters.gateways.gpu_thread import GpuThread
from studio.l3_interface_adapters.gateways.language.thread_confined_language_model_gateway import (
    ThreadConfinedLanguageModelGateway,
)


def test_engine_calls_share_one_worker_thread_and_keep_their_arguments():
    model = Mock(spec=LanguageModelGateway)
    model.capabilities.return_value = LanguageCapabilities("writer", "Writer")
    model.is_loaded.return_value = False
    reply = LanguageReply("A kite.", 10, 3, 0.2, 0.4)
    seen = {}
    model.load.side_effect = lambda: seen.update(load=threading.get_ident())
    model.prepare.side_effect = lambda: seen.update(prepare=threading.get_ident())
    model.release.side_effect = lambda: seen.update(release=threading.get_ident())

    def generate(*args):
        seen["generate"] = threading.get_ident()
        return reply

    model.generate.side_effect = generate
    worker = GpuThread()
    gateway = ThreadConfinedLanguageModelGateway(model, worker)

    def should_stop():
        return False

    try:
        assert gateway.capabilities() == model.capabilities.return_value
        assert not gateway.is_loaded()
        gateway.load()
        gateway.prepare()
        assert gateway.generate("guide", "request", (), 32, should_stop) == reply
        gateway.release()
    finally:
        worker.close()

    assert set(seen) == {"load", "prepare", "generate", "release"}
    assert len(set(seen.values())) == 1
    assert threading.get_ident() not in seen.values()
    model.generate.assert_called_once_with("guide", "request", (), 32, should_stop)
