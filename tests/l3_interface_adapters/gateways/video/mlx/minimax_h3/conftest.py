"""The H3 tests run without ffmpeg, ffprobe or PyAV. The live test is the one that runs the real tools."""

import io
import json
import math
import shutil
import sys
import types
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

FAKE_TOOLS = Path(__file__).parents[5] / "support" / "fake_media_tools.py"
HEADER = b"\0\0\0\x18ftypfake"


@pytest.fixture
def media_tools(tmp_path_factory, monkeypatch):
    """Let `shutil.which` find only the stand-in tools. They live outside the test's tmp_path,
    so a test can still assert that its own directory stays empty."""
    folder = tmp_path_factory.mktemp("media-tools")
    tools = {}
    for name in ("ffmpeg", "ffprobe"):
        shim = folder / name
        shim.write_text(
            f"#!{sys.executable}\nimport runpy, sys\nsys.argv[1:1] = [{name!r}]\n"
            f"runpy.run_path({str(FAKE_TOOLS)!r}, run_name='__main__')\n"
        )
        shim.chmod(0o755)
        tools[name] = str(shim)
    # The gateway starts the worker with the uv that runs the studio. A mocked run never
    # executes it, so any file stands in for the binary.
    (folder / "uv").write_bytes(b"stand-in for the uv binary")
    tools["uv"] = str(folder / "uv")
    monkeypatch.setattr(shutil, "which", tools.get)
    return tools


class FakeAV(types.ModuleType):
    """A stand-in PyAV. It reads the stand-in clip header that the fake tools read, and writes one
    back that names what was muxed, so the stand-in ffprobe inspects the result. `log` keeps every
    frame encoded and every packet muxed, in order.

    A source clip may name `times`, its frames' `[pts, duration]` on a `time_base` of `[1, n]`,
    for a variable-rate clip, with a third item `true` for a packet the demuxer marks to discard.
    Without them its frames sit at `1 / fps` steps. A clip with no `frames` has no picture.

    A clip with `channels` has sound: `seconds` of it (the picture's length by default) at `rate`,
    from `sound_start` seconds, as frames of 1024 samples. Each sample is its index over the rate
    on the left and its negative on the right. A `codec` other than "aac", or a `padding` of 1024,
    decodes as the samples alone. An AAC track with no padding decodes as FFmpeg decodes one
    without an edit list: 1024 priming samples of -1, stamped one frame before the sound. One with
    its padding decodes 256 samples of -1 after the sound, as PyAV 18 does.
    Packets come in time order, or every sound packet first with `sound_first`."""

    FFmpegError = type("FFmpegError", (ValueError,), {})

    def __init__(self):
        super().__init__("av")
        self.log = []
        self.VideoFrame = SimpleNamespace(from_ndarray=self._frame)
        self.AudioFrame = SimpleNamespace(from_ndarray=self._frame)
        self.AudioResampler = _Resampler

    @staticmethod
    def _frame(array, format, layout=None):
        return SimpleNamespace(array=np.array(array), format=format, layout=layout, pts=None, time_base=None)

    def open(self, file, mode="r", format=None, options=None):
        if mode == "w":
            assert options == {"movie_timescale": "480000"}
            return _Output(self, file, format)
        return _Input(self, file)


class _Resampler:
    """Converts to stereo float32 at `rate` by picking the nearest earlier sample."""

    def __init__(self, format, layout, rate):
        assert (format, layout) == ("fltp", "stereo")
        self.rate = rate

    def resample(self, frame):
        if frame is None:
            return []
        array = frame.to_ndarray()
        picks = np.arange(round(array.shape[1] * self.rate / frame.sample_rate)) * frame.sample_rate // self.rate
        return [SimpleNamespace(to_ndarray=lambda: array[:, picks])]


class _Input:
    def __init__(self, av, file):
        data = file.getvalue()
        if not data.startswith(HEADER):
            raise av.FFmpegError("fake av: invalid clip")
        self.av, self.facts = av, json.loads(data[len(HEADER) :])
        fps = Fraction(self.facts.get("fps", 24)).limit_denominator(1001)
        base = Fraction(*self.facts.get("time_base", [1, 1000]))
        steps = [[round(index / fps / base), round(1 / fps / base)] for index in range(self.facts.get("frames", 0))]
        self.times, self.base = self.facts.get("times", steps), base
        video = []
        if "frames" in self.facts:
            video = [SimpleNamespace(average_rate=fps, width=self.facts["width"], height=self.facts["height"])]
        audio = []
        if self.facts.get("channels"):
            # As in PyAV 18, the context does not report the padding: ffprobe reads it.
            context = SimpleNamespace(
                name=self.facts.get("codec", "aac"), frame_size=1024, sample_rate=self.facts["rate"]
            )
            # With the edit list applied, the stream's length excludes the priming and the tail.
            seconds = self.facts.get("seconds", self.facts.get("frames", 0) / self.facts.get("fps", 24))
            length = round(seconds * self.facts["rate"]) if self.facts.get("padding", 1024) else None
            audio = [SimpleNamespace(codec_context=context, duration=length, time_base=Fraction(1, self.facts["rate"]))]
        self.streams = SimpleNamespace(video=tuple(video), audio=tuple(audio))

    def seek(self, *arguments, **options):
        self.av.log.append(("seek", arguments))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def decode(self, _stream):
        width, height = self.facts["width"], self.facts["height"]
        for index, (pts, duration) in enumerate(self.times):

            def to_ndarray(width, height, format, interpolation, index=index):
                # Each pixel names its own column and row on the scaled frame, and its frame.
                assert (format, interpolation) == ("rgb24", "LANCZOS")
                image = np.zeros((height, width, 3), np.uint8)
                image[..., 0] = np.arange(width)[None, :]
                image[..., 1] = np.arange(height)[:, None]
                image[..., 2] = index
                return image

            yield SimpleNamespace(
                pts=pts, duration=duration, time_base=self.base, width=width, height=height, to_ndarray=to_ndarray
            )

    def demux(self, *streams):
        packets = []
        if self.streams.video and self.streams.video[0] in streams:
            picture = self.streams.video[0]
            for pts, duration, *discard in self.times:
                packet = SimpleNamespace(
                    pts=pts, dts=pts, duration=duration, time_base=self.base, stream=picture, is_discard=bool(discard)
                )
                packets.append((pts * self.base, packet))
            # PyAV ends a demux with an empty packet that has no timestamps.
            packets.append((math.inf, SimpleNamespace(pts=None, dts=None, is_discard=False, stream=picture)))
        if self.streams.audio and self.streams.audio[0] in streams:
            packets += self._sound_packets(self.streams.audio[0])
        # A writer may store the sound ahead of the picture; `sound_first` lays the clip out so.
        first = (lambda packet: packet.stream is not self.streams.audio[0]) if self.facts.get("sound_first") else None
        for _time, packet in sorted(packets, key=lambda pair: (first(pair[1]) if first else 0, pair[0])):
            yield packet

    def _sound_packets(self, stream):
        """Each frame of the sound as a packet that decodes to it, at its own time."""
        rate, context = self.facts["rate"], stream.codec_context
        count = round(self.facts.get("seconds", self.facts.get("frames", 0) / self.facts.get("fps", 24)) * rate)
        samples = np.arange(count, dtype=np.float32) / rate
        start = Fraction(self.facts.get("sound_start", 0)).limit_denominator(rate)
        if context.name == "aac" and not self.facts.get("padding", 1024):
            samples, start = np.concatenate([np.full(1024, -1, np.float32), samples]), start - Fraction(1024, rate)
        elif context.name == "aac" and count:
            # FFmpeg 8 decodes the encoder's tail padding even where the edit list ends the sound.
            samples = np.concatenate([samples, np.full(256, -1, np.float32)])
        packets = []
        for offset in range(0, len(samples), 1024):
            block = np.stack([samples[offset : offset + 1024], -samples[offset : offset + 1024]])
            time = start + Fraction(offset, rate)
            frame = SimpleNamespace(
                time=float(time), samples=block.shape[1], sample_rate=rate, to_ndarray=lambda block=block: block
            )
            packets.append((time, SimpleNamespace(stream=stream, pts=offset, decode=self._decoder(frame))))
        packets.append((math.inf, SimpleNamespace(stream=stream, pts=None, decode=list)))
        return packets

    def _decoder(self, frame):
        def decode():
            self.av.log.append(("decode", frame.time))
            return [frame]

        return decode


class _Output:
    def __init__(self, av, file, format):
        assert format == "mp4" and isinstance(file, io.BytesIO)
        self.av, self.file, self.facts = av, file, {"frames": 0}

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind is None:
            self.file.write(HEADER + json.dumps(self.facts).encode())
        return False

    def add_stream(self, codec, rate=0, options=None, layout=None):
        stream = SimpleNamespace(kind=codec, rate=rate, options=options, layout=layout, codec_context=SimpleNamespace())
        stream.encode = lambda frame: self._encode(stream, frame)
        if codec == "aac":
            self.facts.update(channels=2, rate=rate)
        return stream

    def add_stream_from_template(self, template):
        self.facts.update(width=template.width, height=template.height)
        return SimpleNamespace(kind="copy", template=template)

    def _encode(self, stream, frame):
        self.av.log.append((stream.kind, frame))
        return [SimpleNamespace(stream=stream, frame=frame)] if frame is not None else []

    def mux(self, packets):
        for packet in packets if isinstance(packets, list) else [packets]:
            self.av.log.append(("mux", packet))
            if packet.stream.kind == "libx264":
                self.facts.update(width=packet.stream.width, height=packet.stream.height)
            if packet.stream.kind in ("libx264", "copy"):
                self.facts["frames"] += 1


@pytest.fixture
def fake_av(monkeypatch, media_tools):
    av = FakeAV()
    monkeypatch.setitem(sys.modules, "av", av)
    return av
