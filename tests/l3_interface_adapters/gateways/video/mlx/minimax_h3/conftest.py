"""The H3 tests run without ffmpeg, ffprobe or PyAV. The live test is the one that runs the real tools."""

import io
import json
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
    for a variable-rate clip. Without them its frames sit at `1 / fps` steps."""

    def __init__(self):
        super().__init__("av")
        self.log = []
        self.VideoFrame = SimpleNamespace(from_ndarray=self._frame)
        self.AudioFrame = SimpleNamespace(from_ndarray=self._frame)

    @staticmethod
    def _frame(array, format, layout=None):
        return SimpleNamespace(array=np.array(array), format=format, layout=layout, pts=None, time_base=None)

    def open(self, file, mode="r", format=None):
        return _Output(self, file, format) if mode == "w" else _Input(file)


class _Input:
    def __init__(self, file):
        data = file.getvalue()
        if not data.startswith(HEADER):
            raise ValueError("fake av: invalid clip")
        self.facts = json.loads(data[len(HEADER) :])
        fps = Fraction(self.facts.get("fps", 24)).limit_denominator(1001)
        base = Fraction(*self.facts.get("time_base", [1, 1000]))
        steps = [[round(index / fps / base), round(1 / fps / base)] for index in range(self.facts["frames"])]
        self.times, self.base = self.facts.get("times", steps), base
        picture = SimpleNamespace(average_rate=fps, width=self.facts["width"], height=self.facts["height"])
        self.streams = SimpleNamespace(video=[picture])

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

    def demux(self, _stream):
        for pts, duration in self.times:
            yield SimpleNamespace(pts=pts, dts=pts, duration=duration, time_base=self.base, stream=None)
        # PyAV ends a demux with an empty packet that has no timestamps.
        yield SimpleNamespace(pts=None, dts=None, duration=0, time_base=self.base, stream=None)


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
def fake_av(monkeypatch):
    av = FakeAV()
    monkeypatch.setitem(sys.modules, "av", av)
    return av
