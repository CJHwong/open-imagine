"""Encode, inspect and decode media bytes without a media file on disk."""

import functools
import io
import itertools
import json
import shutil
import struct
import subprocess
import threading
from contextlib import suppress
from fractions import Fraction
from typing import IO, cast

import numpy as np

# The boxes on the path from `moov` to the chunk offset tables.
INDEX_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
# The clock of an encoded picture, in ticks per second: 24, 25, 30 and their 1000/1001 rates
# each land on whole ticks, so a variable-rate clip keeps every frame's time exactly.
TICKS = 120000
# The samples in one AAC frame.
AAC_FRAME = 1024


def check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError("Install ffmpeg and ffprobe before H3 generation.")


def encode_mp4(video, fps, audio, sample_rate, *, crf=18):
    """The clip as a conventional MP4 in memory: every frame at `fps`, and the sound cut or padded
    to the same length. The index sits in front, so a browser starts to play before the end.
    With `audio` None, the clip has no sound stream and the same picture."""
    video = np.ascontiguousarray(video, dtype=np.uint8)
    frames, height, width, _ = video.shape
    rate = Fraction(fps).limit_denominator(1001)
    pictures = ((frame, round(index * TICKS / rate)) for index, frame in enumerate(video))
    sound = None if audio is None else functools.partial(_fit, audio, round(frames / fps * sample_rate))
    return _encode(pictures, rate, sound, sample_rate, width, height, crf)


def extend_clip(source, video, audio, sample_rate, width, height, *, crf=18, overlap=0):
    """A source clip with new frames after it, as one variable-rate MP4 in memory.

    Every source frame keeps its own time, cover-scaled onto the canvas as `decode_video` does,
    and the new frames follow at 24 fps from the end of the source's last frame. The sound is
    the source's own sound on the picture's clock, then `audio`, from the first new frame.
    The first `overlap` samples of `audio` come before that frame: they replace the end of the
    source's sound, so the engine's fade from the source into the new window stays at the seam."""
    av = _av()
    found = {"end": 0, "count": 0}

    def source_pictures():
        # One source frame at a time, straight to the encoder. A list would hold a second copy of
        # the whole source beside the engine's own array: about 5 GB for a 10 s 60 fps phone clip.
        # PyAV seeks in memory, so it reads an index at the end of the clip as it is.
        with av.open(io.BytesIO(source)) as container:
            stream = container.streams.video[0]
            origin = None
            for frame in container.decode(stream):
                time = Fraction(frame.pts) * frame.time_base
                origin = time if origin is None else origin
                ticks = round((time - origin) * TICKS)
                yield _cover(frame, width, height), ticks
                length = frame.duration * frame.time_base if frame.duration else 1 / stream.average_rate
                found["end"], found["count"] = max(found["end"], ticks + round(length * TICKS)), found["count"] + 1
        if not found["count"]:
            raise RuntimeError("H3 could not decode the source clip.")

    def new_pictures():
        # Read lazily: the source's end is known once its last frame has gone to the encoder.
        for index, frame in enumerate(video):
            yield frame, found["end"] + round(index * TICKS / 24)

    def sound():
        head = _fit(decode_source_audio(source, sample_rate), round(found["end"] / TICKS * sample_rate) - overlap)
        tail = _fit(audio, overlap + round(len(video) / 24 * sample_rate))
        return np.concatenate([head, tail], axis=1)

    return _encode(itertools.chain(source_pictures(), new_pictures()), 24, sound, sample_rate, width, height, crf)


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
    """Give a source clip held in memory a new soundtrack, and copy its picture packets untouched,
    each at its own time, so a variable-rate source stays variable-rate.

    The engine's `mux_audio_onto_video` does the same with files on disk. The sound starts at the
    picture's first frame and is padded or cut to the picture's length."""
    av = _av()
    output = io.BytesIO()
    with av.open(io.BytesIO(source)) as container, av.open(output, "w", format="mp4") as target:
        picture = container.streams.video[0]
        copy = target.add_stream_from_template(picture)
        sound = _sound_stream(target, sample_rate)
        # The packets go out as they come in, with their own timestamps; the sound waits for them.
        packets = [packet for packet in container.demux(picture) if packet.dts is not None]
        if not packets:
            raise RuntimeError("H3 could not read the source clip.")
        start = min(packet.pts * packet.time_base for packet in packets)
        end = max((packet.pts + packet.duration) * packet.time_base for packet in packets)
        for packet in packets:
            packet.stream = copy
            target.mux(packet)
        _send_sound(target, sound, _fit(audio, round((end - start) * sample_rate)), round(start * sample_rate))
    return faststart(output.getvalue())


def _av():
    # PyAV lives in the worker's environment only; the studio's own environment has none.
    import av  # ty: ignore[unresolved-import]

    return av


def _fit(audio, samples):
    """The sound as float32 stereo, exactly `samples` long: cut, or padded with silence."""
    audio = np.asarray(audio, dtype=np.float32)[:, :samples]
    return np.pad(audio, ((0, 0), (0, samples - audio.shape[1])))


def _cover(frame, width, height):
    """A decoded frame cover-scaled onto the canvas and centre-cropped, as `decode_video`'s
    `scale=...:force_original_aspect_ratio=increase:flags=lanczos,crop=...` does it."""
    scaled_width = max(width, round(height * frame.width / frame.height))
    scaled_height = max(height, round(width * frame.height / frame.width))
    image = frame.to_ndarray(width=scaled_width, height=scaled_height, format="rgb24", interpolation="LANCZOS")
    left, top = (scaled_width - width) // 2, (scaled_height - height) // 2
    # A copy, so the crop does not keep the whole scaled frame alive.
    return image[top : top + height, left : left + width].copy()


def _encode(pictures, rate, sound, sample_rate, width, height, crf):
    """Encode `(rgb frame, time in TICKS)` pairs, the last one lasting `1 / rate`, then the sound
    that `sound()` gives from time 0, into a conventional MP4. The sound is asked for after the
    last picture, so its length can depend on where the pictures ended. No `sound`, no sound stream."""
    av = _av()
    output = io.BytesIO()
    with av.open(output, "w", format="mp4") as target:
        stream = target.add_stream("libx264", rate=rate, options={"crf": str(crf)})
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        stream.time_base = stream.codec_context.time_base = Fraction(1, TICKS)
        # No B-frames, so the picture's first frame is shown at time 0, with the sound's first sample.
        stream.codec_context.max_b_frames = 0
        audio_stream = None if sound is None else _sound_stream(target, sample_rate)
        for image, ticks in pictures:
            frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(image, dtype=np.uint8), format="rgb24")
            frame.pts, frame.time_base = ticks, stream.time_base
            target.mux(stream.encode(frame))
        target.mux(stream.encode(None))
        if audio_stream is not None:
            _send_sound(target, audio_stream, sound(), 0)
    return faststart(output.getvalue())


def _sound_stream(target, sample_rate):
    sound = target.add_stream("aac", rate=int(sample_rate), layout="stereo")
    sound.bit_rate = 192000
    return sound


def _send_sound(target, stream, audio, start):
    """Encode every sample, from sample `start` on the clip's clock. The encoder's priming is not
    cut here: the muxer writes the edit list that skips it."""
    av = _av()
    for offset in range(0, audio.shape[1], AAC_FRAME):
        frame = av.AudioFrame.from_ndarray(
            np.ascontiguousarray(audio[:, offset : offset + AAC_FRAME]), format="fltp", layout="stereo"
        )
        frame.sample_rate, frame.pts, frame.time_base = stream.rate, start + offset, Fraction(1, stream.rate)
        target.mux(stream.encode(frame))
    target.mux(stream.encode(None))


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
