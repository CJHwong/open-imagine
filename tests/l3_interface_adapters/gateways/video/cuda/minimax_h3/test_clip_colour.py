"""The colour label of a Spark clip, against the real PyAV, which only the child's environment holds:
`uv run --with av==19.0.2 pytest --no-cov tests/l3_interface_adapters/gateways/video/cuda/minimax_h3/test_clip_colour.py`.
It skips without PyAV."""

import io

import numpy as np
import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child

RATE = 32000


@pytest.fixture
def av():
    return pytest.importorskip("av")


def exported(av):
    """A clip as diffusers' `encode_video` writes it: B-frames, sound, and no word on its colours."""
    target = io.BytesIO()
    with av.open(target, "w", format="mp4") as output:
        picture = output.add_stream("libx264", rate=24)
        picture.width, picture.height, picture.pix_fmt = 96, 64, "yuv420p"
        sound = output.add_stream("aac", rate=RATE, layout="stereo")
        for index in range(24):
            image = np.full((64, 96, 3), (90, 130, 134), dtype=np.uint8)
            image[:, index * 4 : index * 4 + 4] = (200, 40, 40)
            output.mux(picture.encode(av.VideoFrame.from_ndarray(image, format="rgb24")))
        output.mux(picture.encode(None))
        tone = np.sin(np.arange(RATE, dtype=np.float32) / 12) * 0.5
        wave = av.AudioFrame.from_ndarray(np.stack([tone, tone]), format="fltp", layout="stereo")
        wave.sample_rate = RATE
        output.mux(sound.encode(wave))
        output.mux(sound.encode(None))
    return target.getvalue()


def colours(av, data):
    with av.open(io.BytesIO(data)) as clip:
        read = clip.streams.video[0].codec_context
        return read.color_primaries, read.color_trc, read.colorspace, read.color_range


def decoded(av, data, kind):
    with av.open(io.BytesIO(data)) as clip:
        frames = list(clip.decode(**{kind: 0}))
        return [frame.time for frame in frames], np.concatenate([frame.to_ndarray() for frame in frames], axis=1)


def test_labelled_names_the_colours_and_changes_no_picture_time_or_sound(av):
    plain = exported(av)
    clip = child.labelled(plain)

    assert colours(av, plain) != child.COLOURS and colours(av, clip) == child.COLOURS
    for kind in ("video", "audio"):
        (times, content), (kept_times, kept) = decoded(av, plain, kind), decoded(av, clip, kind)
        assert kept_times == times and np.array_equal(kept, content)


def test_an_extended_clip_names_its_colours(av):
    clip, _ = child.extend_pictures(exported(av), [Image.new("RGB", (96, 64), (90, 130, 134))] * 3, 96, 64)

    assert colours(av, clip) == child.COLOURS
