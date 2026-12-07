"""The video backend that drives the MLX q8 packs."""

from collections.abc import Callable

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.boundaries.video_backend_gateway import VideoBackendGateway
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.memory_estimate import REFUSAL_GIB, refused_peak_gib
from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities


def refuse_past_the_ceiling(job: VideoJob) -> None:
    """Refuse a generate whose fitted peak passes what a 64 GiB Mac holds. An edit has its own
    figures and is not checked here."""
    if job.edit is not None:
        return
    peak = refused_peak_gib(
        job.width,
        job.height,
        job.num_frames,
        track=job.audio is not None,
        fast=job.fast_mode,
        lora=bool(job.loras),
        keyframes=bool(job.references),
    )
    if peak is not None:
        raise InvalidJob(
            f"LTX-2.5 on this Mac needs about {peak:.1f} GiB for {job.width}x{job.height} at "
            f"{job.num_frames} frames, past the {REFUSAL_GIB:.0f} GiB a 64 GiB Mac can give it. "
            "Choose a smaller size or fewer frames."
        )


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
        refuse_past_the_ceiling(job)
        return self._runner.run(job, progress, cancelled)

    def run_batch(self, jobs, completed, started, progress, cancelled) -> list[VideoResult]:
        for job in jobs:
            refuse_past_the_ceiling(job)
        return self._runner.run_batch(jobs, completed, started, progress, cancelled)

    def prepare(self) -> None:
        """Build the engine environment a clip runs in, which a plain load leaves to the clip."""
        self._runner.prepare()

    def load(self) -> None:
        """Nothing to prepare: the runner spawns a pipeline per clip."""

    def release(self) -> None:
        # The pipeline process owns the weights and exits after each clip.
        pass
