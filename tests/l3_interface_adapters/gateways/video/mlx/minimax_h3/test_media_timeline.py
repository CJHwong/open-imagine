"""The H3 media path against the real ffmpeg: every sound sample and picture frame at its own time.

The other media tests use stand-in tools. These need ffmpeg and ffprobe, and skip without them.
Each clip carries short bursts at known samples, so a decode shows where each one landed.
"""

import shutil
import subprocess
import wave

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
    return np.zeros((frames, 64, 96, 3), dtype=np.uint8)


def test_a_clip_keeps_every_sample_at_its_own_time():
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)

    sound = media.decode_audio(clip, RATE)

    assert near(onsets(sound), list(BURSTS)), onsets(sound)
    assert abs(sound.shape[1] - SAMPLES) <= 256, sound.shape


def test_a_clip_reads_as_long_as_its_frames():
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)

    assert media.probe_media(clip)["duration"] == pytest.approx(FRAMES / FPS)


def test_new_sound_on_a_source_picture_keeps_every_sample_to_the_end():
    source = media.encode_mp4(picture(), FPS, np.zeros((2, SAMPLES), np.float32), RATE)

    sound = media.decode_audio(media.mux_audio(source, bursts(at=(500, 32000, 95000)), RATE), RATE)

    assert near(onsets(sound), [500, 32000, 95000]), onsets(sound)
    assert abs(sound.shape[1] - SAMPLES) <= 256, sound.shape


def test_sound_put_on_a_clip_again_and_again_neither_grows_nor_moves():
    clip = media.encode_mp4(picture(), FPS, bursts(), RATE)
    for _ in range(5):
        clip = media.mux_audio(clip, media.decode_source_audio(clip, RATE), RATE)

    sound = media.decode_audio(clip, RATE)

    assert near(onsets(sound), list(BURSTS)), onsets(sound)
    assert abs(sound.shape[1] - SAMPLES) <= 256, sound.shape


@pytest.mark.parametrize(("lead", "clip_start"), [(0.218, 0.0), (-0.1, 0.0), (0.0, 1.4), (0.218, 1.4)])
def test_a_source_sound_that_starts_off_the_picture_keeps_its_place(tmp_path, lead, clip_start):
    """A camera or an editor can start the sound after the picture, and a remux from a transport
    stream starts the whole clip at about 1.4 s. The engine reads the sound from the picture's first
    frame, so the sound keeps its offset from the picture and loses nothing to the clip's start."""
    clip = media.encode_mp4(picture(), FPS, np.zeros((2, SAMPLES), np.float32), RATE)
    (tmp_path / "picture.mp4").write_bytes(clip)
    with wave.open(str(tmp_path / "sound.wav"), "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes((bursts(at=(8000, 40000)).T * 32767).astype("<i2").tobytes())
    # The later stream gets the offset: the sound when it starts late, the picture otherwise.
    picture_input = ["-itsoffset", f"{clip_start + max(-lead, 0):.3f}", "-i", "picture.mp4"]
    sound_input = ["-itsoffset", f"{clip_start + max(lead, 0):.3f}", "-i", "sound.wav"]
    command = ["ffmpeg", "-v", "error", *picture_input, *sound_input, "-map", "0:v", "-map", "1:a"]
    subprocess.run([*command, "-c:v", "copy", "-c:a", "aac", "source.mp4"], cwd=tmp_path, check=True)

    sound = media.decode_source_audio((tmp_path / "source.mp4").read_bytes(), RATE)

    shift = round(lead * RATE)
    assert near(onsets(sound), [8000 + shift, 40000 + shift]), onsets(sound)
