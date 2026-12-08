"""The H3 media path against the real ffmpeg and PyAV: every sound sample and picture frame at its own time.

The other media tests use stand-ins. These need ffmpeg and ffprobe, and skip without them; the
ones that write a clip need PyAV, which only the worker's environment holds, and skip without it:
`uv run --with av==19.0.2 pytest --no-cov tests/l3_interface_adapters/gateways/video/mlx/minimax_h3/`.
Each clip carries short bursts at known samples, so a decode shows where each one landed, and
each source frame carries its own number in eight blocks, so a decode shows which frame is where.
"""

import io
import shutil
import subprocess
import wave
from fractions import Fraction

import numpy as np
import pytest

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import media

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="needs ffmpeg and ffprobe"
)

RATE = 32000
FPS = 24
FRAMES = 72  # 3 s
SAMPLES = FRAMES * RATE // FPS
# The first burst sits inside the first 32 ms, where the AAC encoder's priming goes.
BURSTS = (500, 8000, 32000, 64123, 90000)
WIDTH, HEIGHT = 96, 64


@pytest.fixture
def av():
    return pytest.importorskip("av")


def bursts(samples=SAMPLES, at=BURSTS):
    sound = np.zeros((2, samples), dtype=np.float32)
    for start in at:
        sound[:, start : start + 64] = 0.8
    return sound


def onsets(sound):
    loud = np.flatnonzero(np.abs(sound[0]) > 0.3)
    return [int(start) for start in loud[np.diff(loud, prepend=-1000) > 200]]


def near(found, wanted, tolerance=48):
    """AAC is lossy, so an onset may move by a few samples and never by a frame of sound."""
    return len(found) == len(wanted) and all(abs(a - b) <= tolerance for a, b in zip(found, wanted, strict=True))


def picture(frames=FRAMES):
    return np.zeros((frames, HEIGHT, WIDTH, 3), dtype=np.uint8)


def numbered(ids, scale=1):
    """Frames that show their number as eight white blocks, one per bit, across the middle."""
    video = np.zeros((len(ids), HEIGHT * scale, WIDTH * scale, 3), dtype=np.uint8)
    for row, number in enumerate(ids):
        for bit in range(8):
            if number >> bit & 1:
                video[row, 18 * scale : 46 * scale, bit * 12 * scale : (bit + 1) * 12 * scale] = 255
    return video


def frames_of(av, data):
    """Each picture of a clip as (time in seconds, number, mean colour)."""
    found = []
    with av.open(io.BytesIO(data)) as container:
        for frame in container.decode(video=0):
            image = frame.to_ndarray(format="rgb24")
            number = sum(1 << bit for bit in range(8) if image[32, bit * 12 + 6, 0] > 128)
            found.append((float(frame.pts * frame.time_base), number, tuple(image.mean(axis=(0, 1)).round())))
    return found


def wave_file(path, sound):
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes((sound.T * 32767).astype("<i2").tobytes())


def camera_clip(tmp_path, rate, count, sound):
    """A source as a camera or an editor writes one: `count` numbered frames at `rate`, twice the
    canvas in each direction, with `sound`, made by the ffmpeg command line and not by H3."""
    wave_file(tmp_path / "source.wav", sound)
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH * 2}x{HEIGHT * 2}"]
    command += ["-r", str(rate), "-i", "pipe:0", "-i", str(tmp_path / "source.wav"), "-c:v", "libx264", "-crf", "12"]
    command += ["-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp_path / "source.mp4")]
    subprocess.run(command, input=numbered(range(count), 2).tobytes(), check=True)
    return (tmp_path / "source.mp4").read_bytes()


def test_a_clip_keeps_every_sample_at_its_own_time(av):
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)

    sound = media.decode_audio(clip, RATE)

    assert near(onsets(sound), list(BURSTS)), onsets(sound)
    # The muxer's edit list trims the encoder's tail padding too, so the sound ends with the picture.
    assert sound.shape[1] == SAMPLES, sound.shape


def test_a_clip_is_a_conventional_mp4_with_its_index_first(av):
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)

    kinds = [kind for kind, *_ in media._boxes(clip, 0, len(clip), tail=True)]
    assert b"moof" not in kinds and kinds.index(b"moov") < kinds.index(b"mdat")


def test_a_clip_reads_as_long_as_its_frames(av):
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)

    assert media.probe_media(clip)["duration"] == pytest.approx(FRAMES / FPS)
    assert [time for time, *_ in frames_of(av, clip)] == pytest.approx([index / FPS for index in range(FRAMES)])


def test_a_silent_clip_has_the_same_picture_as_the_clip_with_sound(av):
    video = np.random.default_rng(7).integers(0, 255, (FRAMES, HEIGHT, WIDTH, 3), dtype=np.uint8)
    loud = media.encode_mp4(video, FPS, bursts(), RATE)
    silent = media.encode_mp4(video, FPS, None, RATE)

    with av.open(io.BytesIO(silent)) as container:
        assert [stream.type for stream in container.streams] == ["video"]
    assert [time for time, *_ in frames_of(av, silent)] == pytest.approx([index / FPS for index in range(FRAMES)])
    packets = []
    for clip in (loud, silent):
        with av.open(io.BytesIO(clip)) as container:
            stream = container.streams.video[0]
            packets.append(
                [(packet.pts, bytes(packet)) for packet in container.demux(stream) if packet.pts is not None]
            )
    assert packets[0] == packets[1]


@pytest.mark.parametrize("fps", [Fraction(30000, 1001), 25])
def test_a_clip_at_another_rate_ends_with_its_last_frame(av, fps):
    clip = media.encode_mp4(picture(90), fps, np.zeros((2, round(90 / fps * RATE)), np.float32), RATE)

    with av.open(io.BytesIO(clip)) as container:
        stream = container.streams.video[0]
        assert float(stream.duration * stream.time_base) == pytest.approx(float(90 / fps), abs=1e-6)


def test_new_sound_on_a_source_picture_keeps_every_sample_to_the_end(av):
    source = media.encode_mp4(picture(), FPS, np.zeros((2, SAMPLES), np.float32), RATE)

    sound = media.decode_audio(media.mux_audio(source, bursts(at=(500, 32000, 95000)), RATE), RATE)

    assert near(onsets(sound), [500, 32000, 95000]), onsets(sound)
    assert sound.shape[1] == SAMPLES, sound.shape


def test_sound_put_on_a_clip_again_and_again_neither_grows_nor_moves(av):
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)
    for _ in range(5):
        clip = media.mux_audio(clip, media.decode_source_audio(clip, RATE), RATE)

    sound = media.decode_audio(clip, RATE)

    assert near(onsets(sound), list(BURSTS)), onsets(sound)
    assert sound.shape[1] == SAMPLES, sound.shape


def test_new_sound_on_a_variable_rate_source_keeps_every_packet_and_its_time(av, tmp_path):
    # 30 fps for a second, then 10 fps for a second, written by PyAV with each frame's own time.
    times = [Fraction(index, 30) for index in range(30)] + [1 + Fraction(index, 10) for index in range(10)]
    target = io.BytesIO()
    with av.open(target, "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=30)
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        stream.time_base = stream.codec_context.time_base = Fraction(1, 90000)
        for time, image in zip(times, numbered(range(len(times))), strict=True):
            frame = av.VideoFrame.from_ndarray(image, format="rgb24")
            frame.pts, frame.time_base = round(time * 90000), stream.time_base
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
    source = target.getvalue()

    clip = media.mux_audio(source, bursts(64000, at=(500, 32000, 63000)), RATE)

    def packets(data):
        with av.open(io.BytesIO(data)) as container:
            found = [packet for packet in container.demux(video=0) if packet.dts is not None]
            return [(float(packet.pts * packet.time_base), bytes(packet)) for packet in found]

    assert packets(clip) == packets(source)
    assert [number for _time, number, _colour in frames_of(av, clip)] == list(range(40))
    sound = media.decode_audio(clip, RATE, from_zero=True)
    assert near(onsets(sound), [500, 32000, 63000]), onsets(sound)
    assert sound.shape[1] == 2 * RATE, sound.shape


@pytest.mark.parametrize("rate", ["30000/1001", "25", "24000/1001", "24"])
def test_an_extension_keeps_every_source_frame_at_its_own_time_and_its_sound(av, tmp_path, rate):
    rate, count, new = Fraction(rate), 90, 48
    end = count / rate
    # A burst on source frames 10 and 80, and one on the new part's frame 24.
    source_bursts = [round(10 / rate * RATE), round(80 / rate * RATE)]
    source = camera_clip(tmp_path, rate, count, bursts(round(end * RATE), at=source_bursts))
    generated = numbered(range(count, count + new))

    clip = media.extend_clip(source, generated, bursts(new * RATE // FPS, at=(RATE,)), RATE, WIDTH, HEIGHT)

    found = frames_of(av, clip)
    assert [number for _time, number, _colour in found] == list(range(count + new))
    wanted = [index / rate for index in range(count)] + [end + Fraction(index, FPS) for index in range(new)]
    assert [time for time, *_ in found] == pytest.approx([float(time) for time in wanted], abs=1e-5)
    sound = media.decode_audio(clip, RATE, from_zero=True)
    assert near(onsets(sound), [*source_bursts, round((end + 1) * RATE)]), onsets(sound)
    assert sound.shape[1] == round(end * RATE) + new * RATE // FPS, sound.shape


def test_a_24_fps_source_extends_exactly_as_the_24_fps_copy_did(av, tmp_path):
    source = camera_clip(tmp_path, 24, 72, np.zeros((2, 3 * RATE), np.float32))

    clip = media.extend_clip(source, numbered(range(72, 120)), np.zeros((2, 2 * RATE)), RATE, WIDTH, HEIGHT)

    # The engine's own 24 fps copy of the source, then the new frames: one frame every 1/24 s.
    assert len(media.decode_video(source, WIDTH, HEIGHT)) == 72
    found = frames_of(av, clip)
    assert [number for _time, number, _colour in found] == list(range(120))
    assert [time for time, *_ in found] == pytest.approx([index / FPS for index in range(120)], abs=1e-5)
    assert media.probe_media(clip)["duration"] == pytest.approx(5.0)


def test_five_extensions_in_a_row_neither_drift_nor_repeat_a_frame(av, tmp_path):
    rate, count = Fraction(30000, 1001), 30
    clip = camera_clip(tmp_path, rate, count, np.zeros((2, round(count / rate * RATE)), np.float32))
    junctions = []
    for round_number in range(5):
        junctions.append(count / rate + Fraction(24 * round_number, FPS))
        colour = np.zeros((24, HEIGHT, WIDTH, 3), np.uint8)
        colour[..., round_number % 3] = 60 + 40 * round_number
        clip = media.extend_clip(clip, colour, bursts(RATE, at=(0,)), RATE, WIDTH, HEIGHT)

    found = frames_of(av, clip)
    assert len(found) == count + 5 * 24
    assert [number for _time, number, _colour in found[:count]] == list(range(count))
    wanted = [index / rate for index in range(count)] + [
        junction + Fraction(index, FPS) for junction in junctions for index in range(24)
    ]
    assert [time for time, *_ in found] == pytest.approx([float(time) for time in wanted], abs=1e-5)
    # Each round's frames are its own colour, 24 of them, in order: none lost and none repeated.
    colours = [colour for _time, _number, colour in found[count:]]
    assert [colours[index * 24 : index * 24 + 24].count(colours[index * 24]) for index in range(5)] == [24] * 5
    assert len({colours[index * 24] for index in range(5)}) == 5
    sound = media.decode_audio(clip, RATE, from_zero=True)
    assert near(onsets(sound), [round(junction * RATE) for junction in junctions]), onsets(sound)
    assert sound.shape[1] == round(junctions[-1] * RATE) + RATE, sound.shape


@pytest.mark.parametrize(("lead", "clip_start"), [(0.218, 0.0), (-0.1, 0.0), (0.0, 1.4), (0.218, 1.4)])
def test_a_source_sound_that_starts_off_the_picture_keeps_its_place(tmp_path, lead, clip_start):
    """A camera or an editor can start the sound after the picture, and a remux from a transport
    stream starts the whole clip at about 1.4 s. The engine reads the sound from the picture's first
    frame, so the sound keeps its offset from the picture and loses nothing to the clip's start."""
    colour = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={WIDTH}x{HEIGHT}:r={FPS}:d=3"]
    subprocess.run([*colour, "-c:v", "libx264", "-bf", "0", "picture.mp4"], cwd=tmp_path, check=True)
    wave_file(tmp_path / "sound.wav", bursts(at=(8000, 40000)))
    # The later stream gets the offset: the sound when it starts late, the picture otherwise.
    picture_input = ["-itsoffset", f"{clip_start + max(-lead, 0):.3f}", "-i", "picture.mp4"]
    sound_input = ["-itsoffset", f"{clip_start + max(lead, 0):.3f}", "-i", "sound.wav"]
    command = ["ffmpeg", "-v", "error", *picture_input, *sound_input, "-map", "0:v", "-map", "1:a"]
    subprocess.run([*command, "-c:v", "copy", "-c:a", "aac", "source.mp4"], cwd=tmp_path, check=True)

    sound = media.decode_source_audio((tmp_path / "source.mp4").read_bytes(), RATE)

    shift = round(lead * RATE)
    assert near(onsets(sound), [8000 + shift, 40000 + shift]), onsets(sound)
