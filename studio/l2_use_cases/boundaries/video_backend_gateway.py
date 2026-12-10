from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.video_capabilities import VideoCapabilities
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.boundaries.model_lifecycle_gateway import ModelLifecycleGateway


class VideoBackendGateway(ModelLifecycleGateway, ABC):
    """The port used to create one video."""

    @abstractmethod
    def capabilities(self) -> VideoCapabilities:
        """Return the settings this model accepts."""

    @abstractmethod
    def run(
        self,
        job: VideoJob,
        progress: Callable[[int, int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> VideoResult:
        """Return the encoded video and its output settings."""

    def media_facts(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Return `payload` with what the model decodes of its media, in memory, for the memory
        check at Run: each reference's `width`, `height`, `seconds` and `has_audio`, and the
        source's `source_width`, `source_height`, `source_frames` and `source_has_audio`. A model
        whose estimate reads none of these returns the payload as it is."""
        return payload

    def forget_media_facts(self) -> None:
        """Drop anything `media_facts` kept for the run that follows. The studio calls this when
        the operation ends, whether its run came or not."""

    def run_batch(
        self,
        jobs: list[VideoJob],
        completed: Callable[[int, VideoResult], None],
        started: Callable[[int, int], None],
        progress: Callable[[int, int, int], None],
        cancelled: Callable[[], bool],
    ) -> list[VideoResult]:
        """Keep ordering and cancellation when a backend has no faster batch path."""
        results = []
        for index, job in enumerate(jobs, start=1):
            if cancelled():
                raise Cancelled("The video batch was cancelled before its next item.")
            started(index, len(jobs))
            result = self.run(job, progress, cancelled)
            completed(index, result)
            results.append(result)
        return results
