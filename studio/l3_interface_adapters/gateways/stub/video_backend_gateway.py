import struct
from collections.abc import Callable
from dataclasses import replace

from studio.l1_entities.reference import PICTURE, SOURCE, ReferenceKind
from studio.l1_entities.video_capabilities import VideoCapabilities, VideoMode
from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l2_use_cases.boundaries.video_backend_gateway import VideoBackendGateway


class StubVideoBackendGateway(VideoBackendGateway):
    """Return output metadata without an encoded file or a model call."""

    def __init__(self, capabilities: VideoCapabilities):
        self._capabilities = with_sized_edit(capabilities)

    def capabilities(self) -> VideoCapabilities:
        return self._capabilities

    def run(
        self,
        job: VideoJob,
        progress: Callable[[int, int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> VideoResult:
        width, height, num_frames = job.width, job.height, job.num_frames
        # An edit makes the clip it names. Any other source run delivers the source's picture
        # and the frames it adds after it, as the engine does, at the model's own rate.
        keeps_source = job.source is not None and not self._capabilities.mode(job.mode).sized_source
        facts = mp4_facts(job.source.data) if keeps_source else None
        if facts is not None:
            width, height, seconds = facts
            num_frames += round(seconds * self._capabilities.frame_rate)
        return VideoResult(
            mp4=None,
            width=width,
            height=height,
            num_frames=num_frames,
            frame_rate=job.frame_rate or self._capabilities.frame_rate,
            seed=job.seed,
            stub=True,
        )

    def load(self) -> None:
        """Nothing to load: the stub holds no model."""

    def release(self) -> None:
        pass


def with_sized_edit(capabilities: VideoCapabilities) -> VideoCapabilities:
    """The record with an edit that takes its own size, added where the model reads a source
    clip and offers no such edit yet. No engine declares one before its gateway can run it, so
    the stub adds it to let the page's sized source form be pressed with no model loaded.
    It reads only the record: a model with no source mode, or with a sized one, is unchanged."""
    sources = [kind for mode in capabilities.modes for kind in mode.references if kind.kind == SOURCE]
    if not sources or any(mode.sized_source for mode in capabilities.modes):
        return capabilities
    edit = VideoMode(
        "edit",
        "Edit",
        references=(ReferenceKind(SOURCE, 1, 1, max_seconds=sources[0].max_seconds), ReferenceKind(PICTURE, 0, 2)),
        max_pictures=2,
        prompt_label="What to change",
        placeholder="Describe the edited video: what changes, and what stays as it is.",
        run_label="Edit video",
        takes_loras=False,
        source_label=True,
        sized_source=True,
    )
    return replace(capabilities, modes=(*capabilities.modes, edit))


def mp4_facts(data: bytes) -> tuple[int, int, float] | None:
    """The picture size and the length of an MP4, read from its header boxes, or None when
    the header does not hold them. The stub runs no decoder, so it reads only what the file
    states: the movie's duration in `mvhd` and the first track size in `tkhd`."""
    seconds = None
    size = None
    for box, body in _boxes(data):
        if box == b"mvhd" and len(body) >= 32:
            wide = body[0] == 1
            scale, duration = struct.unpack(">IQ" if wide else ">II", body[20:32] if wide else body[12:20])
            seconds = duration / scale if scale else None
        if box == b"tkhd" and size is None and len(body) >= 8:
            width, height = struct.unpack(">II", body[-8:])
            if width and height:
                size = (width >> 16, height >> 16)
    if seconds is None or size is None:
        return None
    return size[0], size[1], seconds


def _boxes(data: bytes, start: int = 0, end: int | None = None):
    """Each box in a range of an MP4, and the boxes inside `moov` and `trak`, in file order."""
    end = len(data) if end is None else end
    while start + 8 <= end:
        length, box = struct.unpack(">I4s", data[start : start + 8])
        header = 8
        if length == 1 and start + 16 <= end:
            length = struct.unpack(">Q", data[start + 8 : start + 16])[0]
            header = 16
        if length < header or start + length > end:
            return
        if box in (b"moov", b"trak"):
            yield from _boxes(data, start + header, start + length)
        else:
            yield box, data[start + header : start + length]
        start += length
