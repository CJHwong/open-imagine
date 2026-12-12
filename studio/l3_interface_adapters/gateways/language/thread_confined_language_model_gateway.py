"""ThreadConfinedLanguageModelGateway: every MLX call of a language model on the GPU thread."""

from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l3_interface_adapters.gateways.gpu_thread import GpuThread


class ThreadConfinedLanguageModelGateway(LanguageModelGateway):
    """MLX binds its streams to the thread that made them, and the HTTP server answers each
    request on a fresh thread. The load, the inference and the release therefore all run on
    the one GPU thread that every other model uses."""

    def __init__(self, model: LanguageModelGateway, thread: GpuThread):
        self._model = model
        self._thread = thread

    def capabilities(self):
        return self._model.capabilities()

    def is_loaded(self) -> bool:
        return self._model.is_loaded()

    def load(self) -> None:
        self._thread.call(self._model.load)

    def prepare(self) -> None:
        self._thread.call(self._model.prepare)

    def release(self) -> None:
        self._thread.call(self._model.release)

    def generate(self, system, user, images, max_tokens, should_stop):
        return self._thread.call(self._model.generate, system, user, images, max_tokens, should_stop)
