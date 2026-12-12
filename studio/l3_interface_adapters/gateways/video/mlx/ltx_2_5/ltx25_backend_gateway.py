"""The video backend that drives the MLX q8 packs."""

from collections.abc import Callable

from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.boundaries.video_backend_gateway import VideoBackendGateway
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities


class Ltx25BackendGateway(VideoBackendGateway):
    def __init__(self, runner, loras: LoraFiles | None = None):
        self._capabilities = (loras or LoraFiles()).offer_video(ltx25_mlx_capabilities())
        self._runner = runner

    def capabilities(self) -> VideoCapabilities:
        return self._capabilities

    def run(
        self,
        job: VideoJob,
        progress: Callable[[int, int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> VideoResult:
        return self._runner.run(job, progress, cancelled)

    def run_batch(self, jobs, completed, started, progress, cancelled) -> list[VideoResult]:
        return self._runner.run_batch(jobs, completed, started, progress, cancelled)

    def prepare(self) -> None:
        """Build the engine environment a clip runs in, which a plain load leaves to the clip."""
        self._runner.prepare()

    def load(self) -> None:
        """Nothing to prepare: the runner spawns a pipeline per clip."""

    def release(self) -> None:
        # The pipeline process owns the weights and exits after each clip.
        pass
