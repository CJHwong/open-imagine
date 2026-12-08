import json
import struct
import subprocess
from fractions import Fraction

import numpy as np
import pytest

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import media


def test_memory_mux_requires_media_tools(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)

    with pytest.raises(RuntimeError, match="ffprobe"):
        media.inspect_mp4(b"invalid")
    with pytest.raises(RuntimeError, match="before H3"):
        media.check_tools()
    with pytest.raises(RuntimeError, match="audio decoding"):
        media.decode_audio(b"track")


def test_memory_probe_rejects_an_unreadable_clip(media_tools):
    with pytest.raises(RuntimeError, match="unreadable"):
        media.inspect_mp4(b"invalid")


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


def test_source_tools_are_required(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)

    for call in (
        lambda: media.probe_media(clip()),
        lambda: media._picture_start(clip()),
        lambda: media.decode_video(clip(), 8, 8),
    ):
        with pytest.raises(RuntimeError, match="source clips"):
            call()


def test_source_picture_start_refuses_an_unreadable_clip(media_tools):
    with pytest.raises(RuntimeError, match="could not read the source"):
        media._picture_start(b"invalid")


def encoded(av, kind):
    """The frames sent to the encoder of one stream, in order, without the final flush."""
    return [frame for stream, frame in av.log if stream == kind and frame is not None]


def sound_of(av):
    """The samples sent to the AAC encoder, and the time each frame of them carries."""
    frames = encoded(av, "aac")
    for frame in frames:
        assert frame.format == "fltp" and frame.layout == "stereo" and frame.time_base == Fraction(1, 32000)
        assert frame.array.shape[1] <= media.AAC_FRAME
    return np.concatenate([frame.array for frame in frames], axis=1), [frame.pts for frame in frames]


def test_a_clip_is_one_mp4_of_every_frame_and_its_sound_without_a_file(fake_av, media_tools, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = np.random.default_rng(7).integers(0, 256, (17, 64, 96, 3), dtype=np.uint8)
    audio = np.zeros((2, 30000), np.float32)
    audio[:, 0] = 0.5

    data = media.encode_mp4(video, 24, audio, 32000)

    picture, sound = media.inspect_mp4(data)
    assert picture["width"] == 96 and picture["height"] == 64 and int(picture["nb_read_packets"]) == 17
    assert sound["channels"] == 2 and int(sound["sample_rate"]) == 32000
    frames = encoded(fake_av, "libx264")
    assert [frame.pts for frame in frames] == [index * 5000 for index in range(17)]
    assert all(frame.time_base == Fraction(1, media.TICKS) for frame in frames)
    np.testing.assert_array_equal(np.stack([frame.array for frame in frames]), video)
    # Every sample from the first is sent, priming and all, and the sound ends with the picture.
    samples, times = sound_of(fake_av)
    assert samples.shape == (2, round(17 / 24 * 32000)) and samples[0, 0] == 0.5 and not samples[:, 1:].any()
    assert times == list(range(0, samples.shape[1], media.AAC_FRAME))
    assert [kind for kind, frame in fake_av.log if frame is None] == ["libx264", "aac"]
    assert not list(tmp_path.iterdir())


def test_a_clip_encodes_without_b_frames_at_its_quality(fake_av, media_tools):
    media.encode_mp4(np.zeros((3, 32, 32, 3), np.uint8), 24, np.zeros((2, 10)), 32000, crf=21)

    stream = next(packet.stream for kind, packet in fake_av.log if kind == "mux")
    assert stream.options == {"crf": "21"} and stream.pix_fmt == "yuv420p"
    assert stream.codec_context.max_b_frames == 0


def test_a_silent_clip_has_no_sound_stream(fake_av, media_tools):
    data = media.encode_mp4(np.zeros((3, 16, 16, 3)), 24, None, 32000)

    assert not [kind for kind, _ in fake_av.log if kind == "aac"]
    assert [stream["codec_type"] for stream in media.inspect_mp4(data)] == ["video"]
    assert len(encoded(fake_av, "libx264")) == 3


def test_a_clip_pads_a_short_sound_with_silence(fake_av, media_tools):
    media.encode_mp4(np.zeros((48, 16, 16, 3), np.uint8), 24, np.ones((2, 100)), 32000)

    samples, _times = sound_of(fake_av)
    assert samples.shape == (2, 64000) and samples[:, :100].all() and not samples[:, 100:].any()


def test_every_clip_puts_its_index_in_front_of_its_data(fake_av, media_tools, monkeypatch):
    monkeypatch.setattr(media, "decode_source_audio", lambda data, rate: np.zeros((2, 0)))
    real = media.faststart
    # Mark only what was written: a source clip reads at 44.1 kHz, a written one at 32 kHz.
    monkeypatch.setattr(media, "faststart", lambda data: real(data) + (b"|moved" if b"32000" in data else b""))

    assert media.encode_mp4(np.zeros((1, 16, 16, 3), np.uint8), 24, np.zeros((2, 1)), 32000).endswith(b"|moved")
    assert media.mux_audio(clip(), np.zeros((2, 1)), 32000).endswith(b"|moved")
    assert media.extend_clip(clip(), np.zeros((1, 16, 16, 3)), np.zeros((2, 1)), 32000, 16, 16).endswith(b"|moved")


def vfr_clip(times, base=1000, width=64, height=48):
    facts = {"frames": len(times), "fps": 30, "width": width, "height": height, "channels": 2, "rate": 44100}
    return b"\0\0\0\x18ftypfake" + json.dumps(dict(facts, times=times, time_base=[1, base])).encode()


def test_new_sound_on_a_source_copies_every_picture_packet_at_its_own_time(fake_av, media_tools):
    # A variable-rate source that starts 1.4 s in: 30 fps, then two frames at 10 fps.
    source = vfr_clip([[1400, 33], [1433, 34], [1467, 100], [1567, 100]])

    data = media.mux_audio(source, np.ones((2, 32000), np.float32), 32000)

    packets = [packet for kind, packet in fake_av.log if kind == "mux" and packet.stream.kind == "copy"]
    assert [(packet.pts, packet.dts, packet.duration) for packet in packets] == [
        (1400, 1400, 33), (1433, 1433, 34), (1467, 1467, 100), (1567, 1567, 100),
    ]  # fmt: skip
    assert int(media.inspect_mp4(data)[0]["nb_read_packets"]) == 4
    # The sound starts with the first picture and is exactly as long as the picture: 1.4 to 1.667 s.
    samples, times = sound_of(fake_av)
    assert times[0] == round(1.4 * 32000) and samples.shape == (2, round(0.267 * 32000)) and samples.all()


def test_new_sound_on_a_source_refuses_a_clip_with_no_picture_packets(fake_av, media_tools):
    with pytest.raises(RuntimeError, match="could not read the source"):
        media.mux_audio(vfr_clip([]), np.zeros((2, 1)), 32000)


def test_an_extension_keeps_every_source_frame_at_its_own_time_then_adds_frames_at_24_fps(
    fake_av, media_tools, monkeypatch
):
    # 29.97 fps on a 1/30000 clock, from 0.5 s, and a last frame whose duration is not recorded:
    # it lasts one frame at the stream's average rate, 1/30 s here.
    times = [[15000 + 1001 * index, 1001] for index in range(4)]
    times[-1][1] = 0
    monkeypatch.setattr(media, "decode_source_audio", lambda data, rate: np.full((2, 40000), 0.25, np.float32))
    new = np.full((2, 16, 32, 3), 7, np.uint8)

    data = media.extend_clip(vfr_clip(times, base=30000), new, np.ones((2, 2000)), 32000, 32, 16)

    frames = encoded(fake_av, "libx264")
    # 1001/30000 s is 4004 ticks; the source ends at 12012 + 4000, and 1/24 s is 5000 ticks.
    assert [frame.pts for frame in frames] == [0, 4004, 8008, 12012, 16012, 21012]
    assert int(media.inspect_mp4(data)[0]["nb_read_packets"]) == 6
    # Each source frame is cover-scaled to 32 x 24 and its centre 32 x 16 is kept.
    for index, frame in enumerate(frames[:4]):
        assert frame.array.shape == (16, 32, 3)
        assert frame.array[0, 0].tolist() == [0, 4, index] and frame.array[-1, -1].tolist() == [31, 19, index]
    np.testing.assert_array_equal(np.stack([frame.array for frame in frames[4:]]), new)
    # The source's sound up to the end of its picture, then the new sound from the first new frame.
    samples, times = sound_of(fake_av)
    head = round(16012 / media.TICKS * 32000)
    assert samples.shape == (2, head + round(2 / 24 * 32000)) and times[0] == 0
    assert (samples[:, :head] == 0.25).all() and samples[:, head : head + 2000].all()
    assert not samples[:, head + 2000 :].any()


def test_an_extension_lays_the_sound_before_its_first_new_frame_over_the_end_of_the_source(
    fake_av, media_tools, monkeypatch
):
    """The engine fades the source's sound into the new window over the frame before the seam.
    That fade comes first in `audio`, and it replaces the end of the source's own sound, so the
    seam keeps its fade and every later sample stays where the picture puts it."""
    monkeypatch.setattr(media, "decode_source_audio", lambda data, rate: np.full((2, 40000), 0.25, np.float32))
    sound = np.concatenate([np.full((2, 100), 0.5), np.ones((2, 2000))], axis=1)

    media.extend_clip(clip(frames=24, fps=24), np.zeros((2, 16, 16, 3)), sound, 32000, 16, 16, overlap=100)

    samples, _ = sound_of(fake_av)
    assert samples.shape == (2, 32000 + round(2 / 24 * 32000))
    assert (samples[:, : 32000 - 100] == 0.25).all() and (samples[:, 32000 - 100 : 32000] == 0.5).all()
    assert samples[:, 32000 : 32000 + 2000].all() and (samples[:, 32000:34000] == 1).all()


def test_an_extension_hands_each_source_frame_to_the_encoder_before_it_decodes_the_next(
    fake_av, media_tools, monkeypatch
):
    """A list of the source's frames would hold a second copy of the whole source beside the
    engine's own array. Each crop is a copy, so it does not keep the whole scaled frame alive."""
    cover, owners = media._cover, []

    def covered(*args):
        fake_av.log.append(("cover", None))
        image = cover(*args)
        owners.append(image.base is None)
        return image

    monkeypatch.setattr(media, "_cover", covered)
    monkeypatch.setattr(media, "decode_source_audio", lambda data, rate: np.zeros((2, 0)))

    media.extend_clip(clip(frames=3), np.zeros((1, 16, 16, 3)), np.zeros((2, 1)), 32000, 16, 16)

    steps = [kind for kind, _ in fake_av.log if kind in ("cover", "libx264")]
    assert steps[:6] == ["cover", "libx264"] * 3
    assert owners == [True, True, True]


def test_an_extension_crops_a_wide_source_at_its_centre(fake_av, media_tools, monkeypatch):
    monkeypatch.setattr(media, "decode_source_audio", lambda data, rate: np.zeros((2, 0)))

    media.extend_clip(clip(frames=1), np.zeros((0, 16, 16, 3)), np.zeros((2, 0)), 32000, 16, 16)

    # 64 x 48 covers 16 x 16 at 21 x 16; the crop starts two columns in.
    (frame,) = encoded(fake_av, "libx264")
    assert frame.array[0, 0].tolist() == [2, 0, 0] and frame.array.shape == (16, 16, 3)


def test_an_extension_refuses_a_source_with_no_frames(fake_av, media_tools):
    with pytest.raises(RuntimeError, match="could not decode the source"):
        media.extend_clip(vfr_clip([]), np.zeros((1, 16, 16, 3)), np.zeros((2, 1)), 32000, 16, 16)
