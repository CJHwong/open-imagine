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


def track(seconds=3, rate=8000, **facts):
    """A sound-only track as the stand-in PyAV reads it."""
    return b"\0\0\0\x18ftypfake" + json.dumps({"channels": 2, "rate": rate, "seconds": seconds, **facts}).encode()


def test_memory_decode_returns_the_engine_shape_and_honours_its_window(fake_av, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    whole = media.decode_audio(track(), 8000)
    window = media.decode_audio(track(), 8000, start_seconds=0.5, duration_seconds=1.0)

    assert whole.shape == (2, 24000) and whole.dtype == np.float32 and whole.flags.c_contiguous
    assert window.shape == (2, 8000) and window.flags.c_contiguous
    np.testing.assert_array_equal(window[0], (4000 + np.arange(8000, dtype=np.float32)) / 8000)
    np.testing.assert_array_equal(window[1], -window[0])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("start", [0.0, 0.01, 0.5, 1.0, 1.37, 2.0, 2.9])
def test_a_window_is_the_whole_decode_from_its_exact_sample_and_never_a_seek(fake_av, start):
    """A seek lands on a whole AAC frame, so the window would start up to 1024 samples late."""
    whole = media.decode_audio(track(rate=44100), 44100)
    fake_av.log.clear()

    window = media.decode_audio(track(rate=44100), 44100, start, 0.25)

    first = round(start * 44100)
    np.testing.assert_array_equal(window, whole[:, first : first + round(0.25 * 44100)])
    assert window.shape[1] == min(round(0.25 * 44100), 3 * 44100 - first)
    assert not [entry for entry in fake_av.log if entry[0] == "seek"]


def test_a_window_stops_decoding_soon_after_its_end(fake_av):
    media.decode_audio(track(seconds=60), 8000, 0.0, 1.0)

    # One second is 8 frames of 1024 samples; two more keep the resampler's edge.
    assert len([entry for entry in fake_av.log if entry[0] == "decode"]) == 10


@pytest.mark.parametrize("sound_first", [False, True])
def test_a_window_on_a_clip_waits_for_the_picture_that_sets_its_origin(fake_av, sound_first):
    # The picture starts at 1.4 s and the sound at 1.5 s, so the sound has 0.1 s of silence first,
    # also when the file stores all of its sound before its picture.
    times = [[1400 + 250 * index, 250] for index in range(6)]
    clip = track(seconds=2, frames=6, fps=4, width=8, height=8, sound_start=1.5, times=times, sound_first=sound_first)

    window = media.decode_audio(clip, 8000, 0.0, 0.2)

    assert window.shape == (2, 1600) and not window[:, :800].any()
    np.testing.assert_array_equal(window[0, 800:], np.arange(800, dtype=np.float32) / 8000)


@pytest.mark.parametrize(
    ("facts", "silence"),
    [
        pytest.param({"sound_start": 0.25}, 2000, id="late-sound"),
        pytest.param({"sound_start": 0.25, "padding": 0}, 2000, id="late-sound-with-its-priming"),
        pytest.param({"sound_start": -0.1}, 0, id="early-sound"),
        pytest.param(
            {"times": [[0, 250, True], [1400, 250], [1650, 250]], "sound_start": 1.5}, 800, id="discarded-first-packet"
        ),
    ],
)
def test_a_sound_sits_on_the_clip_clock_from_its_first_presented_moment(fake_av, facts, silence):
    clip = track(seconds=1, frames=3, fps=4, width=8, height=8, **facts)

    sound = media.decode_audio(clip, 8000)

    assert sound.shape == (2, silence + 8000) and not sound[:, :silence].any()
    np.testing.assert_array_equal(sound[0, silence:], np.arange(8000, dtype=np.float32) / 8000)


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param({"padding": 0}, id="aac-priming-kept-by-the-decoder"),
        pytest.param({"padding": 1024}, id="aac-edit-list-applied"),
        pytest.param({"padding": 0, "codec": "pcm_s16le"}, id="no-priming"),
    ],
)
def test_a_track_loses_its_aac_priming_and_nothing_else(fake_av, facts):
    sound = media.decode_audio(track(**facts), 8000)

    np.testing.assert_array_equal(sound[0], np.arange(24000, dtype=np.float32) / 8000)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(track(seconds=0), id="no-samples"),
        pytest.param(track(channels=0), id="no-sound-stream"),
        pytest.param(b"invalid", id="unreadable"),
    ],
)
def test_memory_decode_refuses_a_track_without_sound(fake_av, data):
    with pytest.raises(RuntimeError, match="could not read the audio"):
        media.decode_audio(data)
    with pytest.raises(RuntimeError, match="could not read the audio"):
        media.decode_audio(data, 32000, 0.0, 1.0)


def test_a_track_that_opens_but_holds_no_samples_is_told_apart_from_an_unreadable_one(fake_av):
    """The worker reports a silent drive apart from an unreadable one, as Spark does; a user
    reads the same sentence for both."""
    with pytest.raises(media.SilentTrack, match="could not read the audio"):
        media.decode_audio(track(seconds=0))
    for data in (track(channels=0), b"invalid"):
        with pytest.raises(RuntimeError) as raised:
            media.decode_audio(data)
        assert not isinstance(raised.value, media.SilentTrack)
    assert media.decode_source_audio(track(seconds=0)).shape == (2, 0)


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


def test_source_sound_is_silence_for_a_clip_without_sound(fake_av):
    assert media.decode_source_audio(clip(channels=0)).shape == (2, 0)
    assert media.decode_source_audio(clip()).shape[0] == 2


@pytest.mark.parametrize(("sound_start", "cut"), [(1.3, 3200), (1.5, 0)])
def test_source_sound_starts_at_the_picture_first_frame(fake_av, sound_start, cut):
    times = [[1400, 250], [1650, 250], [1900, 250]]
    source = track(seconds=1, rate=32000, frames=3, fps=4, width=8, height=8, sound_start=sound_start, times=times)

    sound = media.decode_source_audio(source, 32000)

    # The sound before the first frame goes, and a sound after it keeps its silence in front.
    lead = round((sound_start - 1.4) * 32000)
    assert sound.shape == (2, 32000 - cut + max(lead, 0))
    assert sound[0, max(lead, 0)] == cut / 32000


def test_source_tools_are_required(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)

    for call in (
        lambda: media.probe_media(clip()),
        lambda: media.decode_video(clip(), 8, 8),
    ):
        with pytest.raises(RuntimeError, match="source clips"):
            call()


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
    # A variable-rate source that starts 1.4 s in: 30 fps, then two frames at 10 fps. The demuxer
    # marks its first packet to discard, so the first frame shown is the one at 1.4 s.
    source = vfr_clip([[1300, 100, True], [1400, 33], [1433, 34], [1467, 100], [1567, 100]])

    data = media.mux_audio(source, np.ones((2, 32000), np.float32), 32000)

    packets = [packet for kind, packet in fake_av.log if kind == "mux" and packet.stream.kind == "copy"]
    # Every packet moves back by 1.4 s, so the picture starts at 0 and keeps its own times.
    assert [(packet.pts, packet.dts, packet.duration) for packet in packets] == [
        (-100, -100, 100), (0, 0, 33), (33, 33, 34), (67, 67, 100), (167, 167, 100),
    ]  # fmt: skip
    assert int(media.inspect_mp4(data)[0]["nb_read_packets"]) == 5
    # The sound starts at 0 too, and is exactly as long as the picture: 0.267 s.
    samples, times = sound_of(fake_av)
    assert times[0] == 0 and samples.shape == (2, round(0.267 * 32000)) and samples.all()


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


def test_an_aac_track_needs_ffprobe_to_read_its_priming(fake_av, monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="Install ffprobe"):
        media.decode_audio(track())

    monkeypatch.setattr(media.shutil, "which", lambda _: "/usr/bin/false")
    with pytest.raises(RuntimeError, match="could not read the audio"):
        media.decode_audio(track())


def ffprobe_answer(monkeypatch, answer, code=0):
    """ffprobe as a pipe that answers `answer`; the commands it was given are returned."""
    commands = []

    def run(command, input, capture_output, timeout):
        commands.append((command, input))
        return subprocess.CompletedProcess(command, code, json.dumps(answer).encode())

    monkeypatch.setattr(media.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(media.subprocess, "run", run)
    return commands


def test_a_sound_is_as_long_as_its_decoded_frames_from_a_pipe(monkeypatch):
    answer = {"streams": [{"sample_rate": "48000"}], "frames": [{"nb_samples": 24000}] * 3}
    commands = ffprobe_answer(monkeypatch, answer)

    assert media.probe_sound(b"track") == 1.5
    assert media.probe_sound(b"track", 5.04) == 1.5
    whole, window = (command for command, _ in commands)
    assert whole[-1] == "pipe:0" and "-read_intervals" not in whole
    assert window[window.index("-read_intervals") + 1] == "%+6.04"
    assert all(given == b"track" for _, given in commands)


@pytest.mark.parametrize(
    ("answer", "code"),
    (
        ({}, 1),
        ({"streams": [{"sample_rate": "48000"}], "frames": []}, 0),
        ({"streams": [{}], "frames": [{"nb_samples": 10}]}, 0),
        ({}, 0),
    ),
    ids=("ffprobe-fails", "no-frames", "no-rate", "no-sound"),
)
def test_a_sound_ffprobe_cannot_count_is_unreadable(monkeypatch, answer, code):
    ffprobe_answer(monkeypatch, answer, code)
    with pytest.raises(RuntimeError, match="could not read the audio track"):
        media.probe_sound(b"track")


def test_a_sound_needs_ffprobe(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="Install ffprobe"):
        media.probe_sound(b"track")


def test_has_sound_needs_ffprobe(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _name: None)

    with pytest.raises(RuntimeError, match="Install ffprobe"):
        media.has_sound(b"track")
