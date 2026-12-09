import struct
from dataclasses import replace

import pytest

from studio.l1_entities.reference import SOURCE, ReferenceKind
from studio.l1_entities.video_capabilities import VideoMode
from studio.l1_entities.video_job import VideoJob, VideoSource
from studio.l3_interface_adapters.gateways.stub.video_backend_gateway import StubVideoBackendGateway, mp4_facts
from tests.support.fakes import fake_video_capabilities


def test_stub_video_gateway_returns_metadata_without_fake_video_bytes():
    job = VideoJob("moving clouds", 960, 544, 145, 24, 7)

    gateway = StubVideoBackendGateway(fake_video_capabilities())
    assert gateway.capabilities().backend_id == "video-fake"
    result = gateway.run(job)
    gateway.release()

    assert result.mp4 is None
    assert result.stub is True
    assert (result.width, result.height, result.num_frames, result.seed) == (960, 544, 145, 7)


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def track(width: int, height: int) -> bytes:
    return box(b"trak", box(b"tkhd", bytes(76) + struct.pack(">II", width << 16, height << 16)))


def movie(scale: int, duration: int, *tracks: bytes, wide: bool = False) -> bytes:
    if wide:
        header = bytes([1]) + bytes(19) + struct.pack(">IQ", scale, duration) + bytes(80)
    else:
        header = bytes(12) + struct.pack(">II", scale, duration) + bytes(80)
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", header) + b"".join(tracks))


def test_a_stub_source_run_delivers_the_source_and_the_frames_it_adds():
    clip = movie(1000, 3000, track(0, 0), track(512, 288), track(64, 64))
    job = replace(VideoJob("next", 0, 0, 48, 0, 7), source=VideoSource("clip.mp4", clip))

    result = StubVideoBackendGateway(fake_video_capabilities()).run(job)

    assert (result.width, result.height, result.num_frames, result.frame_rate) == (512, 288, 72 + 48, 24)


def test_a_stub_edit_delivers_the_clip_it_was_asked_for_and_not_its_source():
    clip = movie(1000, 3000, track(512, 288))
    edit = VideoMode("edit", "Edit", references=(ReferenceKind(SOURCE, 1, 1),), sized_source=True)
    capabilities = replace(fake_video_capabilities(), modes=(edit,))
    job = replace(VideoJob("remade", 960, 544, 145, 24, 7), source=VideoSource("clip.mp4", clip), mode="edit")

    result = StubVideoBackendGateway(capabilities).run(job)

    assert (result.width, result.height, result.num_frames, result.frame_rate) == (960, 544, 145, 24)


@pytest.mark.parametrize(
    ("data", "facts"),
    [
        (movie(600, 1800, track(640, 360), wide=True), (640, 360, 3.0)),
        # A box that states its length in 64 bits.
        (struct.pack(">I4sQ", 1, b"free", 16) + movie(24, 48, track(32, 32)), (32, 32, 2.0)),
        (movie(0, 10, track(32, 32)), None),
        (movie(24, 48), None),
        (box(b"moov", b"") + struct.pack(">I4s", 4, b"bad!"), None),
        (struct.pack(">I4s", 99, b"moov"), None),
        (b"short", None),
    ],
)
def test_the_stub_reads_a_clip_size_and_length_from_its_header_only(data, facts):
    assert mp4_facts(data) == facts


def test_the_stub_gives_a_model_that_reads_a_source_an_edit_that_takes_its_own_size():
    extend = VideoMode("extend", "Extend", references=(ReferenceKind(SOURCE, 1, 1, max_seconds=6.0),), adds_frames=True)
    capabilities = replace(fake_video_capabilities(), modes=(VideoMode("generate", "Generate"), extend))

    edit = StubVideoBackendGateway(capabilities).capabilities().mode("edit")

    assert edit.sized_source and edit.source_label
    assert edit.kind(SOURCE) == ReferenceKind(SOURCE, 1, 1, max_seconds=6.0)


def test_the_stub_keeps_a_record_with_no_source_mode_or_with_a_sized_one():
    plain = replace(fake_video_capabilities(), modes=(VideoMode("generate", "Generate"),))
    sized = VideoMode("remake", "Remake", references=(ReferenceKind(SOURCE, 1, 1),), sized_source=True)
    declared = replace(fake_video_capabilities(), modes=(sized,))

    assert StubVideoBackendGateway(plain).capabilities() == plain
    assert StubVideoBackendGateway(declared).capabilities() == declared
