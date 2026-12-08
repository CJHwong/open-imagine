import json
import os
import struct
import subprocess
import tracemalloc

import numpy as np
import pytest

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import media


def test_memory_mux_does_not_allocate_another_complete_raw_clip(media_tools):
    video = np.zeros((48, 256, 384, 3), dtype=np.uint8)
    audio = np.zeros((2, 64000), dtype=np.float32)
    tracemalloc.start()
    try:
        encoded = media.encode_mp4(video, 24, audio, 32000)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert encoded
    assert peak < video.nbytes // 2


def test_memory_mux_pipes_every_frame_and_stereo_sound_without_creating_files(tmp_path, monkeypatch, media_tools):
    monkeypatch.chdir(tmp_path)
    rng = np.random.default_rng(7)
    video = rng.integers(0, 256, (17, 64, 96, 3), dtype=np.uint8)
    audio = np.zeros((2, round(17 / 24 * 32000)), dtype=np.float32)

    data = media.encode_mp4(video, 24, audio, 32000)
    streams = media.inspect_mp4(data)

    picture = next(stream for stream in streams if stream["codec_type"] == "video")
    sound = next(stream for stream in streams if stream["codec_type"] == "audio")
    assert picture["width"] == 96 and picture["height"] == 64 and int(picture["nb_read_packets"]) == 17
    assert sound["channels"] == 2 and int(sound["sample_rate"]) == 32000
    assert not list(tmp_path.iterdir())


def test_memory_mux_requires_media_tools(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)

    with pytest.raises(RuntimeError, match="ffmpeg"):
        media.encode_mp4(None, 24, None, 32000)
    with pytest.raises(RuntimeError, match="ffprobe"):
        media.inspect_mp4(b"invalid")
    with pytest.raises(RuntimeError, match="before H3"):
        media.check_tools()
    with pytest.raises(RuntimeError, match="audio decoding"):
        media.decode_audio(b"track")


def test_memory_probe_rejects_an_unreadable_clip(media_tools):
    with pytest.raises(RuntimeError, match="unreadable"):
        media.inspect_mp4(b"invalid")


def test_memory_mux_rejects_an_encoder_failure_and_closes_its_pipes(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: "/usr/bin/false")

    with pytest.raises(RuntimeError, match="encoding failed"):
        media.encode_mp4(np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 100)), 32000)


def test_memory_mux_closes_pipe_descriptors_when_spawn_fails(monkeypatch, media_tools):
    def fail(*_, **__):
        raise OSError("cannot start encoder")

    monkeypatch.setattr(media.subprocess, "Popen", fail)

    with pytest.raises(OSError, match="cannot start"):
        media.encode_mp4(np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 100)), 32000)


def test_memory_mux_reaps_a_timed_out_encoder(monkeypatch, media_tools):
    from unittest.mock import Mock

    process = Mock()
    process.communicate.side_effect = [subprocess.TimeoutExpired("encoder", 180), (b"", b"")]
    monkeypatch.setattr(media.subprocess, "Popen", lambda *_, **__: process)

    with pytest.raises(subprocess.TimeoutExpired):
        media.encode_mp4(np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 100)), 32000)

    process.kill.assert_called_once_with()


def box(kind, payload=b"", large=False):
    if large:
        return struct.pack(">I4sQ", 1, kind, len(payload) + 16) + payload
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


def offsets(kind, values):
    code = ">I" if kind == b"stco" else ">Q"
    return box(kind, struct.pack(">II", 0, len(values)) + b"".join(struct.pack(code, value) for value in values))


def moov(*tables):
    return box(b"moov", box(b"trak", box(b"edts", b"list") + box(b"mdia", box(b"minf", box(b"stbl", *tables)))))


FTYP = box(b"ftyp", b"M4A \0\0\0\0")
MDAT = box(b"mdat", b"sound" * 40)


def test_faststart_moves_a_trailing_index_in_front_of_the_data_and_shifts_its_chunk_offsets():
    index = moov(offsets(b"stco", [16, 116]) + offsets(b"co64", [2**40]))
    data = FTYP + box(b"free") + MDAT + index

    moved = media.faststart(data)

    assert moved[: len(FTYP) + 8] == FTYP + box(b"free")
    assert moved.endswith(MDAT) and len(moved) == len(data)
    shifted = moov(offsets(b"stco", [16 + len(index), 116 + len(index)]) + offsets(b"co64", [2**40 + len(index)]))
    assert moved[len(FTYP) + 8 : -len(MDAT)] == shifted


def test_faststart_keeps_a_short_tail_after_the_last_box():
    index = moov(offsets(b"stco", [16]))

    moved = media.faststart(FTYP + MDAT + index + b"\0\0\0")

    assert moved == FTYP + moov(offsets(b"stco", [16 + len(index)])) + MDAT + b"\0\0\0"


def test_faststart_reads_a_64_bit_box_size():
    index = moov(offsets(b"stco", [16]))
    data = FTYP + box(b"mdat", b"sound", large=True) + index

    assert media.faststart(data).startswith(FTYP + moov(offsets(b"stco", [16 + len(index)])))


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"RIFF\0\0\0\0WAVEfmt ", id="not-mp4"),
        pytest.param(FTYP + moov(offsets(b"stco", [16])) + MDAT, id="index-first"),
        pytest.param(FTYP + MDAT, id="no-index"),
        pytest.param(FTYP + box(b"free") + moov(), id="no-data"),
        pytest.param(FTYP + MDAT + struct.pack(">I4s", 0, b"moov") + b"rest", id="index-to-end-of-file"),
        pytest.param(FTYP + MDAT + b"moov", id="truncated-header"),
        pytest.param(FTYP + MDAT + struct.pack(">I4s", 1, b"moov"), id="truncated-64-bit-header"),
        pytest.param(FTYP + MDAT + struct.pack(">I4s", 99, b"moov"), id="past-the-end"),
        pytest.param(FTYP + MDAT + struct.pack(">I4s", 4, b"moov"), id="smaller-than-its-header"),
        pytest.param(FTYP + MDAT + moov(box(b"stco", b"\0\0")), id="short-table"),
        pytest.param(FTYP + MDAT + moov(box(b"stco", struct.pack(">II", 0, 9))), id="truncated-table"),
        pytest.param(FTYP + MDAT + moov(offsets(b"stco", [2**32 - 8])), id="stco-overflow"),
        pytest.param(FTYP + MDAT + moov(offsets(b"co64", [2**64 - 8])), id="co64-overflow"),
        pytest.param(FTYP + MDAT + moov(offsets(b"stco", [16])) + MDAT, id="data-after-the-index"),
        pytest.param(FTYP + MDAT + box(b"moov", b"half"), id="truncated-header-inside-the-index"),
    ],
)
def test_faststart_returns_other_bytes_unchanged(data):
    assert media.faststart(data) is data


def test_memory_decode_returns_the_engine_shape_and_honours_its_window(media_tools, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    whole = media.decode_audio(b"\0" * 3000, 8000)
    window = media.decode_audio(b"\0" * 3000, 8000, start_seconds=0.5, duration_seconds=1.0)

    assert whole.shape == (2, 24000) and whole.dtype == np.float32 and whole.flags.c_contiguous
    assert window.shape == (2, 8000)
    np.testing.assert_allclose(window[0], np.arange(8000) / 8000)
    np.testing.assert_array_equal(window[1], -window[0])
    assert not list(tmp_path.iterdir())


def test_memory_decode_reads_an_m4a_whose_index_follows_its_data(media_tools):
    data = FTYP + MDAT + moov(offsets(b"stco", [16]))

    assert media.decode_audio(data, 8000).shape == (2, round(len(data) / 1000 * 8000))


def test_memory_decode_refuses_a_track_that_gives_no_samples(media_tools):
    # ffmpeg exits 0 here: it reports the partial file and writes nothing.
    with pytest.raises(RuntimeError, match="could not read the audio"):
        media.decode_audio(FTYP + MDAT + struct.pack(">I4s", 0, b"moov") + b"rest")


def test_memory_decode_refuses_a_decoder_failure(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: "/usr/bin/false")

    with pytest.raises(RuntimeError, match="could not read the audio"):
        media.decode_audio(b"\0" * 3000)


def test_memory_mux_encodes_without_b_frames_so_the_picture_starts_with_the_sound(monkeypatch, media_tools):
    commands = []
    popen = media.subprocess.Popen

    def record(command, *args, **kwargs):
        commands.append(command)
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(media.subprocess, "Popen", record)

    media.encode_mp4(np.zeros((17, 64, 96, 3), dtype=np.uint8), 24, np.zeros((2, 22667), dtype=np.float32), 32000)

    command = commands[0]
    assert command[command.index("-bf") + 1] == "0"
    # With the flag the picture's duration reads true, so a decode of the clip gains no frame.
    assert command[command.index("-use_editlist") + 1] == "1"


def test_memory_mux_sends_every_sample_and_writes_the_edit_list_that_skips_the_priming(monkeypatch, media_tools):
    """The edit list keeps the encoder's priming out of the sound, so no sample is cut for it.
    test_media_timeline.py shows each sample at its own time with the real ffmpeg."""
    written, commands = [], []
    monkeypatch.setattr(media.wave.Wave_write, "writeframes", lambda _writer, data: written.append(bytes(data)))
    popen = media.subprocess.Popen
    monkeypatch.setattr(
        media.subprocess, "Popen", lambda command, *a, **k: commands.append(command) or popen(command, *a, **k)
    )
    audio = np.zeros((2, 4000), dtype=np.float32)
    audio[:, 0] = 0.5

    media.encode_mp4(np.zeros((3, 64, 96, 3), dtype=np.uint8), 24, audio, 32000)
    media.mux_audio(clip(), audio, 32000)

    for data in written:
        samples = np.frombuffer(data, dtype="<i2").reshape(-1, 2)
        assert len(samples) == 4000 and samples[0, 0] == int(0.5 * 32767) and not samples[1:].any()
    muxes = [command for command in commands if "-movflags" in command]
    assert len(written) == len(muxes) == 2
    for command in muxes:
        assert "delay_moov" in command[command.index("-movflags") + 1].split("+")


def clip(frames=30, fps=30, width=64, height=48, channels=2, rate=44100):
    """A source clip as the stand-in tools read it."""
    facts = {"frames": frames, "fps": fps, "width": width, "height": height, "channels": channels, "rate": rate}
    return b"\0\0\0\x18ftypfake" + json.dumps(facts).encode()


def test_source_probe_reports_what_the_engine_probe_reports(media_tools):
    assert media.probe_media(clip()) == {
        "width": 64,
        "height": 48,
        "frames": 30,
        "fps": 30.0,
        "duration": 1.0,
        "has_audio": True,
    }
    assert media.probe_media(clip(channels=0))["has_audio"] is False


def test_source_probe_refuses_an_unreadable_clip_or_one_without_a_picture(media_tools, monkeypatch):
    with pytest.raises(RuntimeError, match="could not read the source"):
        media.probe_media(b"invalid")
    monkeypatch.setattr(
        media.subprocess, "run", lambda *_a, **_k: subprocess.CompletedProcess([], 0, b'{"streams": []}')
    )
    with pytest.raises(RuntimeError, match="no picture"):
        media.probe_media(clip())


def test_source_decode_puts_every_frame_on_the_canvas_at_24_fps(media_tools, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    frames = media.decode_video(clip(frames=60, fps=30), 32, 16)

    assert frames.shape == (48, 16, 32, 3) and frames.dtype == np.uint8
    assert media.decode_video(clip(frames=60, fps=30), 32, 16, max_frames=5).shape == (5, 16, 32, 3)
    assert not list(tmp_path.iterdir())


def test_source_decode_grows_its_array_when_the_probe_counts_short(media_tools, monkeypatch):
    real = media.probe_media
    monkeypatch.setattr(media, "probe_media", lambda data: dict(real(data), duration=0.0))

    assert media.decode_video(clip(frames=96, fps=24), 8, 8).shape == (96, 8, 8, 3)


def test_source_decode_refuses_a_clip_it_cannot_decode(media_tools, monkeypatch):
    real = media.probe_media
    monkeypatch.setattr(media, "probe_media", lambda data: real(clip()))

    with pytest.raises(RuntimeError, match="could not decode the source"):
        media.decode_video(b"invalid", 8, 8)


def test_source_sound_is_silence_for_a_clip_without_sound(media_tools):
    assert media.decode_source_audio(clip(channels=0)).shape == (2, 0)
    assert media.decode_source_audio(clip()).shape[0] == 2


def test_source_mux_copies_the_picture_and_adds_the_new_sound(media_tools, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    data = media.mux_audio(clip(frames=45, fps=30, channels=0), np.zeros((2, 48000), np.float32), 32000)
    streams = media.inspect_mp4(data)

    assert streams[0]["width"] == 64 and int(streams[0]["nb_read_packets"]) == 45
    assert streams[1]["channels"] == 2 and int(streams[1]["sample_rate"]) == 32000
    assert not list(tmp_path.iterdir())


def test_source_tools_are_required(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)

    for call in (
        lambda: media.probe_media(clip()),
        lambda: media._picture_start(clip()),
        lambda: media.decode_video(clip(), 8, 8),
        lambda: media.mux_audio(clip(), np.zeros((2, 1)), 32000),
    ):
        with pytest.raises(RuntimeError, match="source clips"):
            call()


def test_source_picture_start_refuses_an_unreadable_clip(media_tools):
    with pytest.raises(RuntimeError, match="could not read the source"):
        media._picture_start(b"invalid")


def test_source_mux_refuses_an_encoder_failure_and_closes_its_pipes(monkeypatch, media_tools):
    monkeypatch.setattr(media, "probe_media", lambda _data: {"duration": 0.0})
    tools = dict(media_tools, ffmpeg="/usr/bin/false")
    monkeypatch.setattr(media.shutil, "which", tools.get)
    before = len(os.listdir("/dev/fd"))

    with pytest.raises(RuntimeError, match="new sound"):
        media.mux_audio(clip(), np.zeros((2, 10), np.float32), 32000)

    assert len(os.listdir("/dev/fd")) == before


def test_source_mux_closes_its_pipes_when_spawn_fails(monkeypatch, media_tools):
    def refuse(*_args, **_kwargs):
        raise OSError("spawn failed")

    monkeypatch.setattr(media, "probe_media", lambda _data: {"duration": 1.0})
    monkeypatch.setattr(media.subprocess, "Popen", refuse)
    before = len(os.listdir("/dev/fd"))

    with pytest.raises(OSError, match="spawn failed"):
        media.mux_audio(clip(), np.zeros((2, 10), np.float32), 32000)

    assert len(os.listdir("/dev/fd")) == before


def test_source_mux_reaps_a_timed_out_encoder(monkeypatch, media_tools):
    started = []

    class Slow:
        returncode = None

        def __init__(self, *_args, **_kwargs):
            self.killed = False
            self.calls = 0
            started.append(self)

        def communicate(self, *_args, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("ffmpeg", 180)
            return b"", b""

        def kill(self):
            self.killed = True

    monkeypatch.setattr(media, "probe_media", lambda _data: {"duration": 1.0})
    monkeypatch.setattr(media.subprocess, "Popen", Slow)

    with pytest.raises(subprocess.TimeoutExpired):
        media.mux_audio(clip(), np.zeros((2, 10), np.float32), 32000)

    # The encoder is killed and reaped, so it leaves no process holding the clip.
    (encoder,) = started
    assert encoder.killed and encoder.calls == 2
