"""Encode, inspect and decode media bytes without a media file on disk."""

import io
import json
import os
import shutil
import struct
import subprocess
import threading
import wave
from contextlib import suppress
from typing import IO, cast

import numpy as np

# The boxes on the path from `moov` to the chunk offset tables.
INDEX_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
# A fragmented MP4 on a pipe, with edit lists. `empty_moov` alone writes none, so a player plays
# the AAC encoder's 1024 priming samples and the sound starts 32 ms late. `delay_moov` holds the
# index until the first fragment, so it carries the edit list that skips them, and every sample
# plays at its own time with none of the sound cut.
FRAGMENTED_MP4 = "frag_keyframe+empty_moov+delay_moov"


def check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError("Install ffmpeg and ffprobe before H3 generation.")


def encode_mp4(video, fps, audio, sample_rate, *, crf=18):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Install ffmpeg for H3 video encoding.")
    video = np.ascontiguousarray(video, dtype=np.uint8)
    frames, height, width, _ = video.shape
    wave_bytes = _wave(audio, sample_rate)
    read_fd, write_fd = os.pipe()
    command = [
        ffmpeg,
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-f",
        "wav",
        "-i",
        f"pipe:{read_fd}",
        "-filter:a",
        f"apad,atrim=duration={frames / fps:.6f}",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-frames:v",
        str(frames),
        "-c:v",
        "libx264",
        # No B-frames, so the picture's first frame is shown at time 0, with the sound's first sample.
        "-bf",
        "0",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        FRAGMENTED_MP4,
        "-use_editlist",
        "1",
        "-f",
        "mp4",
        "pipe:1",
    ]

    def send_audio():
        with suppress(BrokenPipeError), os.fdopen(write_fd, "wb") as stream:
            stream.write(wave_bytes.getbuffer())

    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(read_fd,)
        )
    except BaseException:
        os.close(write_fd)
        raise
    finally:
        os.close(read_fd)
    sender = threading.Thread(target=send_audio, daemon=True)
    sender.start()
    try:
        # Python 3.12 writes buffer views in chunks; its type stub accepts only bytes.
        output, _ = process.communicate(memoryview(video).cast("B"), timeout=180)  # ty: ignore[invalid-argument-type]
    except BaseException:
        process.kill()
        process.communicate()
        raise
    finally:
        sender.join(timeout=3)
    if process.returncode:
        raise RuntimeError("H3 MP4 encoding failed.")
    return output


def inspect_mp4(data):
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError("Install ffprobe for H3 output validation.")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-count_packets",
            "-show_entries",
            "stream=codec_type,width,height,nb_read_packets,sample_rate,channels",
            "-of",
            "json",
            "pipe:0",
        ],
        input=data,
        capture_output=True,
        timeout=60,
    )
    if result.returncode:
        raise RuntimeError("H3 returned an unreadable MP4 clip.")
    return json.loads(result.stdout)["streams"]


def decode_audio(data, sample_rate=32000, start_seconds=0.0, duration_seconds=None, *, from_zero=False):
    """Decode a track held in memory into what the engine's `read_audio` returns for a file:
    float32 stereo at `sample_rate`, shaped (2, samples). With `from_zero`, the samples start at
    the clip's time 0, with silence before a sound that starts later."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Install ffmpeg for H3 audio decoding.")
    command = [ffmpeg, "-v", "error"]
    if start_seconds > 0:
        command += ["-ss", f"{start_seconds:.6f}"]
    command += ["-i", "pipe:0"]
    if duration_seconds is not None:
        command += ["-t", f"{max(0.0, duration_seconds):.6f}"]
    command += ["-vn", "-ac", "2", "-ar", str(int(sample_rate))]
    if from_zero:
        # The decoder's own timestamps, after the encoder's priming is skipped. A start time
        # read from the stream would count the priming and put the sound 32 ms early.
        command += ["-af", "aresample=async=1:first_pts=0"]
    command += ["-f", "f32le", "pipe:1"]
    result = subprocess.run(command, input=faststart(data), capture_output=True, timeout=180)
    # ffmpeg exits 0 with no samples when a pipe ends before it finds the audio.
    if result.returncode or not result.stdout:
        raise RuntimeError("H3 could not read the audio track.")
    samples = np.frombuffer(result.stdout, dtype="<f4")
    samples = samples[: samples.size - samples.size % 2]
    return np.ascontiguousarray(samples.reshape(-1, 2).T, dtype=np.float32)


def probe_media(data):
    """What the engine's `probe_media` reports for a file, for a clip held in memory:
    `width`, `height`, `frames`, `fps`, `duration` and `has_audio`."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError("Install ffprobe for H3 source clips.")
    command = [ffprobe, "-v", "error", "-show_streams", "-show_format", "-count_packets", "-of", "json", "pipe:0"]
    result = subprocess.run(command, input=faststart(data), capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError("H3 could not read the source clip.")
    found = json.loads(result.stdout or b"{}")
    streams = found.get("streams") or []
    picture = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if picture is None:
        raise RuntimeError("The source clip has no picture.")
    numerator, _, denominator = str(picture.get("avg_frame_rate") or "0/1").partition("/")
    frames = int(picture.get("nb_read_packets") or 0)
    fps = float(numerator) / float(denominator or 1) if float(denominator or 1) else 0.0
    # A fragmented MP4 read from a pipe has no duration in its index, and the container's guess
    # reads short (2.72 s for a 3 s clip). The picture's own frames give the true length.
    duration = frames / fps if frames and fps else float((found.get("format") or {}).get("duration") or 0.0)
    return {
        "width": int(picture.get("width") or 0),
        "height": int(picture.get("height") or 0),
        "frames": frames,
        "fps": fps,
        "duration": duration,
        "has_audio": any(stream.get("codec_type") == "audio" for stream in streams),
    }


def decode_video(data, width, height, fps=24.0, max_frames=None):
    """Decode a clip held in memory as the engine's `read_video_frames` decodes a file:
    `(frames, height, width, 3)` uint8 at `fps`, cover-scaled onto the canvas. The `fps` filter
    drops or repeats whole frames, so every frame is a frame of the source."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Install ffmpeg for H3 source clips.")
    scale = (
        f"fps={fps:g},scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}"
    )
    command = [ffmpeg, "-v", "error", "-i", "pipe:0", "-vf", scale, "-an"]
    if max_frames is not None:
        command += ["-frames:v", str(int(max_frames))]
    command += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    source = faststart(data)
    # One array for the frames, sized from the probe and grown only if it under-counted, so a long
    # clip costs its frames once and not a pipe buffer plus a copy.
    guess = round(probe_media(source)["duration"] * fps) + 2
    if max_frames is not None:
        guess = min(guess, int(max_frames))
    frames = np.empty((max(1, guess), height, width, 3), dtype=np.uint8)
    count = 0
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # Both pipes exist, because Popen was asked for them, and default buffering reads through a
    # BufferedReader.
    stdin, stdout = cast("IO[bytes]", process.stdin), cast("io.BufferedReader", process.stdout)

    def send():
        with suppress(BrokenPipeError), stdin:
            stdin.write(source)

    sender = threading.Thread(target=send, daemon=True)
    sender.start()
    try:
        while True:
            if count == len(frames):
                frames = np.concatenate([frames, np.empty_like(frames[: max(24, count // 4)])])
            view = memoryview(frames[count]).cast("B")
            got = 0
            while got < len(view):
                read = stdout.readinto(view[got:])
                if not read:
                    break
                got += read
            if got < len(view):
                break
            count += 1
    finally:
        stdout.close()
        code = process.wait()
        sender.join(timeout=3)
    if code or not count:
        raise RuntimeError("H3 could not decode the source clip.")
    return frames[:count]


def decode_source_audio(data, sample_rate=32000):
    """The sound of a source clip as the engine's `read_audio` gives it, `(2, samples)` float32.
    A clip with no sound gives `(2, 0)`, which the engine pads with silence, as it does for a file."""
    if not probe_media(data)["has_audio"]:
        return np.zeros((2, 0), dtype=np.float32)
    # A camera or an editor can start the sound after the picture, or the picture after the
    # sound. The engine reads the sound from the picture's first frame, so it gets the sound on
    # the clip's clock and loses what plays before that frame.
    sound = decode_audio(data, sample_rate, from_zero=True)
    return np.ascontiguousarray(sound[:, round(_picture_start(data) * sample_rate) :])


def _picture_start(data):
    """The time of the clip's first picture, in seconds, on the clock a decode uses: ffmpeg moves
    the whole clip back by its own start, so a clip that starts at 1.4 s decodes from 0."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError("Install ffprobe for H3 source clips.")
    command = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=start_time:format=start_time"]
    result = subprocess.run(
        [*command, "-of", "json", "pipe:0"], input=faststart(data), capture_output=True, timeout=120
    )
    if result.returncode:
        raise RuntimeError("H3 could not read the source clip.")
    found = json.loads(result.stdout or b"{}")
    picture = float(((found.get("streams") or [{}])[0]).get("start_time") or 0.0)
    clip = float((found.get("format") or {}).get("start_time") or 0.0)
    return max(0.0, picture - clip)


def mux_audio(source, audio, sample_rate):
    """Give a source clip held in memory a new soundtrack, and copy its picture stream untouched.

    The engine's `mux_audio_onto_video` does the same with files on disk. Here the clip arrives on
    stdin and the WAV on a pipe, and a fragmented MP4 leaves on stdout. The sound is padded or cut
    to the picture's duration."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Install ffmpeg for H3 source clips.")
    source = faststart(source)
    duration = probe_media(source)["duration"]
    trim = ["-filter:a", f"apad,atrim=duration={duration:.6f}"] if duration > 0 else ["-shortest"]
    wave_bytes = _wave(audio, sample_rate)
    read_fd, write_fd = os.pipe()
    command = [
        ffmpeg, "-v", "error", "-i", "pipe:0", "-f", "wav", "-i", f"pipe:{read_fd}",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *trim, "-c:a", "aac", "-b:a", "192k",
        "-movflags", FRAGMENTED_MP4, "-use_editlist", "1", "-f", "mp4", "pipe:1",
    ]  # fmt: skip

    def send_audio():
        with suppress(BrokenPipeError), os.fdopen(write_fd, "wb") as stream:
            stream.write(wave_bytes.getbuffer())

    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(read_fd,)
        )
    except BaseException:
        os.close(write_fd)
        raise
    finally:
        os.close(read_fd)
    sender = threading.Thread(target=send_audio, daemon=True)
    sender.start()
    try:
        output, _ = process.communicate(source, timeout=180)
    except BaseException:
        process.kill()
        process.communicate()
        raise
    finally:
        sender.join(timeout=3)
    if process.returncode:
        raise RuntimeError("H3 could not put the new sound on the source clip.")
    return output


def _wave(audio, sample_rate):
    """The sound as a 16-bit WAV in memory, every sample of it."""
    audio = np.asarray(audio, dtype=np.float32)
    wave_bytes = io.BytesIO()
    with wave.open(wave_bytes, "wb") as writer:
        writer.setnchannels(audio.shape[0])
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes((np.clip(audio.T, -1, 1) * 32767).astype("<i2").tobytes())
    return wave_bytes


def faststart(data):
    """Move an MP4 index that follows the media data to the front, the way qt-faststart does.

    ffmpeg reads a pipe forward only. It cannot go back to the data after it reads an index at
    the end, and a phone recording in M4A often has its index there. Other bytes, and an MP4
    that this cannot change, return unchanged, and ffmpeg reports what it cannot read.
    """
    try:
        top = list(_boxes(data, 0, len(data), tail=True))
        kinds = [kind for kind, _start, _header, _end in top]
        if kinds[:1] != [b"ftyp"] or b"moov" not in kinds or b"mdat" not in kinds:
            return data
        index, media = kinds.index(b"moov"), kinds.index(b"mdat")
        # Only the data between the first `mdat` and `moov` moves. Data after `moov` stays put,
        # so its offsets would need no shift, and one shift for every offset would be wrong.
        if index < media or b"mdat" in kinds[index + 1 :]:
            return data
        _kind, start, _header, end = top[index]
        if not struct.unpack_from(">I", data, start)[0]:
            return data  # a size of 0 means "to the end of the file", which stops being true
        moov = bytearray(data[start:end])
        _shift_chunk_offsets(moov, 0, len(moov), len(moov))
    except (ValueError, OverflowError):
        return data
    before = b"".join(data[start:end] for _kind, start, _header, end in top[:media])
    after = b"".join(data[start:end] for kind, start, _header, end in top[media:] if kind != b"moov")
    return before + bytes(moov) + after + data[top[-1][3] :]


def _boxes(data, start, end, tail=False):
    """The (kind, start, header size, end) of each box in data[start:end].

    With `tail`, fewer than 8 bytes after the last box end the list instead of an error. Some
    writers leave such padding at the end of a file, and ffmpeg ignores it.
    """
    position = start
    while position < end:
        if end - position < 8:
            if tail:
                return
            raise ValueError("truncated box header")
        size, kind = struct.unpack_from(">I4s", data, position)
        header = 8
        if size == 1:
            if end - position < 16:
                raise ValueError("truncated box header")
            size = struct.unpack_from(">Q", data, position + 8)[0]
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            raise ValueError("box size outside its parent")
        yield kind, position, header, position + size
        position += size


def _shift_chunk_offsets(moov, start, end, shift):
    """Add `shift` to every chunk offset under `moov`, because the media data moves by it."""
    for kind, box, header, box_end in list(_boxes(moov, start, end)):
        if kind in INDEX_CONTAINERS:
            _shift_chunk_offsets(moov, box + header, box_end, shift)
        elif kind in (b"stco", b"co64"):
            width, code, limit = (4, ">I", 2**32) if kind == b"stco" else (8, ">Q", 2**64)
            table = box + header + 8
            if box_end - box - header < 8:
                raise ValueError("truncated chunk offset table")
            count = struct.unpack_from(">I", moov, box + header + 4)[0]
            if table + count * width > box_end:
                raise ValueError("truncated chunk offset table")
            for entry in range(table, table + count * width, width):
                value = struct.unpack_from(code, moov, entry)[0] + shift
                if value >= limit:
                    raise OverflowError("chunk offset past the table's width")
                struct.pack_into(code, moov, entry, value)
