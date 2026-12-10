"""At Run, the memory figure rests on what the bytes say, never on what the request says about
them. Each test sends a lying fact and checks that the Run figure is the one the bytes give.

The figures for clips, sounds and edits read lines that no run has measured yet, so each test
puts a line in place first. Without one every figure is None, and a lie could not show."""

import base64
import io
from dataclasses import replace

import pytest
from PIL import Image

from studio.l1_entities.reference import DRIVE, REFERENCE
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import memory_estimate as cuda
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import memory_estimate as mlx
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import ClipFacts, with_decoded_facts


class EveryRowMeasured(PeakLine):
    """A line that reads every row it covers as measured, so a lie that moves the rows moves the
    figure."""

    def at(self, rows):
        figure = super().at(rows)
        return None if figure is None else float(figure)


LINE = EveryRowMeasured(((1, 80.0), (400_000, 180.0)))
CUDA_FIT = replace(cuda.BASE_FIT, media=LINE, edit=LINE)


@pytest.fixture(autouse=True)
def measured_mlx_lines(monkeypatch):
    monkeypatch.setattr(mlx, "MEDIA_LINE", LINE)
    monkeypatch.setattr(mlx, "EDIT_LINE", LINE)
    monkeypatch.setattr(mlx, "EDIT_PICTURES_LINE", LINE)


def cuda_figure(payload):
    return cuda.estimate_with(CUDA_FIT, payload, cuda.REFERENCE_EDGE)


# Each platform with the role a track takes there when it names none.
PLATFORMS = {"cuda": (cuda_figure, REFERENCE), "mlx": (mlx.estimate_peak_gib, DRIVE)}
GENERATE = {"mode": "generate", "width": 512, "height": 288, "num_frames": 124}


def probe(clip=None, sound=None):
    """A runtime that reads every clip and the source as `clip`, and every sound as `sound`
    seconds; None reads nothing."""

    def read(clips, sounds, longest):
        return [clip] * len(clips), [sound] * len(sounds)

    return read


def at_run(platform, payload, reader):
    estimate, role = PLATFORMS[platform]
    return estimate(with_decoded_facts(payload, reader, role))


def png(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height)).save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_short_seconds_on_a_long_sound_reads_as_if_no_seconds_were_sent(platform):
    """The defect: `seconds: 0.1` on a 20 s track lowered the Run figure."""
    lying = {**GENERATE, "references": [{"kind": "audio", "data": "c291bmQ=", "seconds": 0.1}]}
    silent = {**GENERATE, "references": [{"kind": "audio", "data": "c291bmQ="}]}
    long_track = probe(sound=20.0)

    figure = at_run(platform, lying, long_track)

    assert figure is not None and figure == at_run(platform, silent, long_track)
    # The lie would have moved it: a sound truly 0.1 s long reads lower.
    assert at_run(platform, lying, probe(sound=0.1)) < figure


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_sound_that_cannot_be_read_takes_the_most_it_can_be_not_its_seconds(platform):
    lying = {**GENERATE, "references": [{"kind": "audio", "data": "c291bmQ=", "seconds": 0.1}]}

    figure = at_run(platform, lying, probe(sound=None))

    assert figure is not None and figure == at_run(platform, lying, probe(sound=60.0))


def test_a_reference_tracks_seconds_is_read_from_the_track_on_cuda():
    lying = {**GENERATE, "references": [{"kind": "picture"}], "audio": {"data": "dA==", "seconds": 0.1}}
    honest = {**GENERATE, "references": [{"kind": "picture"}], "audio": {"data": "dA=="}}

    assert at_run("cuda", lying, probe(sound=20.0)) == at_run("cuda", honest, probe(sound=20.0))


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_pictures_sent_size_changes_nothing_at_run(platform):
    """A clip beside the picture puts the run on a line over its rows, where a picture's size
    counts; a picture alone keeps the measured per-picture term."""
    clip = {"kind": "video", "data": "Y2xpcA=="}
    image = png(1024, 576)
    lying = {**GENERATE, "references": [{"kind": "picture", "image": image, "width": 32, "height": 32}, clip]}
    honest = {**GENERATE, "references": [{"kind": "picture", "image": image}, clip]}
    read = probe(clip=ClipFacts(512, 288, 2.0, False))

    figure = at_run(platform, lying, read)

    assert figure is not None and figure == at_run(platform, honest, read)
    # 32 x 32 would have read lower than the header's 1024 x 576.
    small = {**GENERATE, "references": [{"kind": "picture", "image": png(32, 32)}, clip]}
    assert at_run(platform, small, read) < figure


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("read", (ClipFacts(1920, 1080, 5.0, True), None), ids=("read", "unreadable"))
def test_a_clips_sent_size_length_and_sound_change_nothing_at_run(platform, read):
    facts = {"width": 32, "height": 32, "seconds": 0.1, "has_audio": False}
    lying = {**GENERATE, "references": [{"kind": "video", "data": "Y2xpcA==", "with_sound": True, **facts}]}
    honest = {**GENERATE, "references": [{"kind": "video", "data": "Y2xpcA==", "with_sound": True}]}

    figure = at_run(platform, lying, probe(clip=read))

    assert figure is not None and figure == at_run(platform, honest, probe(clip=read))
    tiny = ClipFacts(32, 32, 0.1, False)
    assert at_run(platform, honest, probe(clip=tiny)) < figure


SOURCE_LIES = {"source_width": 256, "source_height": 256, "source_frames": 73, "source_has_audio": False}


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("read", (ClipFacts(1280, 704, 124 / 24, True), None), ids=("read", "unreadable"))
@pytest.mark.parametrize(
    "request_",
    (
        {"mode": "extend", "num_frames": 73},
        {"mode": "video_to_audio"},
        {"mode": "edit", "width": 512, "height": 288, "num_frames": 73},
    ),
    ids=("extend", "v2a", "edit"),
)
def test_a_sources_sent_size_length_and_sound_change_nothing_at_run(platform, read, request_):
    source = {"source": {"name": "s.mp4", "data": "c291cmNl"}}
    lying = {**request_, **source, **SOURCE_LIES}

    figure = at_run(platform, lying, probe(clip=read))

    if (platform, read, request_["mode"]) == ("cuda", None, "video_to_audio"):
        # No measured CUDA score row reaches the largest source; see CUDA_SCORE_UNMEASURED.
        assert figure is None and at_run(platform, {**request_, **source}, probe(clip=read)) is None
        return

    assert figure is not None and figure == at_run(platform, {**request_, **source}, probe(clip=read))
    if read is not None:
        # The lie names a smaller, shorter, silent source; the bytes give 1280 x 704 x 124.
        assert figure != (PLATFORMS[platform][0])({**request_, **source, **SOURCE_LIES})


# Clips of every size and length a caller might send, the largest past what any mode accepts.
SWEEP = [
    ClipFacts(width, height, seconds, True)
    for width, height in ((256, 256), (1280, 704), (1920, 1080), (3840, 2160))
    for seconds in (0.5, 3.0, 124 / 24, 10.0, 600.0)
]
# CUDA's video to audio line has no measured row past 33,854 rows, and the largest canvas at the
# longest source is past it, so an unreadable source has no figure there. That None admits nothing:
# the CUDA gateway refuses an unreadable source before the run's child loads its weights
# (test_a_source_the_child_cannot_read_is_refused_before_the_run_loads_weights).
CUDA_SCORE_UNMEASURED = pytest.mark.xfail(strict=True, reason="no measured CUDA score row that far")


def the_most(platform, payload):
    """The highest figure any readable clip in the sweep gives `payload`."""
    figures = [at_run(platform, payload, probe(clip=clip)) for clip in SWEEP]
    return max(figure for figure in figures if figure is not None)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_clip_that_cannot_be_read_takes_the_most_a_clip_can_be(platform):
    lying = {**GENERATE, "references": [{"kind": "video", "data": "Y2xpcA==", "with_sound": True, "seconds": 0.1}]}

    figure = at_run(platform, lying, probe(clip=None))

    assert figure is not None and figure >= the_most(platform, lying)


@pytest.mark.parametrize(
    ("platform", "request_"),
    (
        ("mlx", {"mode": "extend", "num_frames": 73}),
        ("cuda", {"mode": "extend", "num_frames": 73}),
        ("mlx", {"mode": "video_to_audio"}),
        pytest.param("cuda", {"mode": "video_to_audio"}, marks=CUDA_SCORE_UNMEASURED),
    ),
    ids=("mlx-extend", "cuda-extend", "mlx-v2a", "cuda-v2a"),
)
def test_a_source_that_cannot_be_read_takes_the_most_a_source_can_be(platform, request_):
    lying = {**request_, "source": {"name": "s.mp4", "data": "c291cmNl"}, **SOURCE_LIES}

    figure = at_run(platform, lying, probe(clip=None))

    assert figure is not None and figure >= the_most(platform, lying)
