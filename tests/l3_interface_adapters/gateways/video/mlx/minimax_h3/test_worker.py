import argparse
import base64
import contextlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import worker
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import REMAKE_FORWARDS
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import ENGINE_COMMIT


@pytest.fixture
def fake_engine(media_tools, fake_av):
    class Recorder:
        def __init__(self, path, settings):
            self.path = path
            self.data = {"settings": settings, "phases": []}
            self.flush()

        def flush(self):
            raise AssertionError("private metrics reached a disk writer")

        @contextlib.contextmanager
        def phase(self, name):
            # As the engine's own: a phase records itself and flushes, also when it raised.
            try:
                yield
            finally:
                self.data["phases"].append({"seconds": 1, "peak_gib": 2})
                self.flush()

    # The audio decoder as the engine loads it, and what it decodes: a loud, recognisable sound.
    engine = SimpleNamespace(
        Recorder=Recorder,
        load_compact_audio_vae=lambda path: SimpleNamespace(config=SimpleNamespace(sampling_rate=32000), path=path),
        decode_audio=lambda model, rows, latents, frames: np.ones((2, round(frames / 24 * 32000)), np.float32),
    )

    def main():
        assert sys.argv[-2:] == ["--", "private test words"]
        assert "--prompt-cache" not in sys.argv and "--draft-cache-dir" not in sys.argv
        assert not {"--first-frame", "--keyframe", "--audio-drive", "--lora"} & set(sys.argv)
        record = engine.Recorder(Path("must-not-write.json"), {"prompt": sys.argv[-1]})
        with record.phase("joint_denoise"):
            print("private test words")
            print("step 1/8: 0.1s (active 2.0 GiB)", flush=True)
        engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        assert engine.probe_video_frames(None) == 5
        return 0

    engine.main = main
    return engine


def request(**changes):
    return {"prompt": "private test words", "width": 32, "height": 32, "frames": 5, "seed": 7, **changes}


def test_worker_uses_memory_metrics_and_media_and_emits_only_safe_events(fake_engine, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    events = []

    data = worker.render(fake_engine, tmp_path, request(), events.append)

    assert data[4:8] == b"ftyp"
    assert events == [
        {"event": "step", "step": 1, "total": 8},
        {"event": "phase", "phase": "joint_denoise", "seconds": 1, "peak_gib": 2},
    ]
    assert "private" not in json.dumps(events) + capsys.readouterr().out
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("code", [0, 1])
def test_worker_refuses_success_without_a_clip(fake_engine, tmp_path, code):
    fake_engine.main = lambda: code
    opener = Image.open

    with pytest.raises(RuntimeError, match="did not finish"):
        worker.render(fake_engine, tmp_path, request(), lambda _: None)

    assert Image.open is opener


def png(width, height, colours):
    """A still of equal vertical bands, one per colour."""
    image = Image.new("RGB", (width, height))
    band = width // len(colours)
    for index, colour in enumerate(colours):
        image.paste(colour, (index * band, 0, (index + 1) * band, height))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def test_worker_hands_keyframes_and_the_track_to_the_engine_from_memory(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    red, green, blue = (255, 0, 0), (0, 255, 0), (0, 0, 255)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--first-frame")
        parser.add_argument("--keyframe", action="append")
        parser.add_argument("--audio-drive")
        args, _ = parser.parse_known_args(sys.argv[1:])
        held = [args.first_frame, *(spec.rpartition("@")[0] for spec in args.keyframe), args.audio_drive]
        assert all(fake_engine.Path(path).is_file() for path in held)
        assert not fake_engine.Path(str(worker.MEMORY / "other.png")).is_file()
        assert fake_engine.Path(__file__).is_file()
        with pytest.raises(FileNotFoundError):
            Path(args.first_frame).read_bytes()
        seen["first"] = Image.open(args.first_frame).convert("RGB")
        seen["keyframes"] = [
            (Image.open(spec.rpartition("@")[0]).size, spec.rpartition("@")[2]) for spec in args.keyframe
        ]
        seen["other"] = Image.open(io.BytesIO(png(4, 4, [blue]))).size
        seen["audio"] = fake_engine.read_audio(fake_engine.Path(args.audio_drive), start_seconds=0.0)
        seen["window"] = fake_engine.read_audio(args.audio_drive, 32000, 0.0, 0.5)
        with pytest.raises(RuntimeError, match="only the audio track"):
            fake_engine.read_audio("/elsewhere/track.wav")
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    opener = Image.open
    fake_engine.main = main
    payload = request(
        keyframes=[
            {"frame": 0, "png": base64.b64encode(png(96, 32, [red, green, blue])).decode()},
            {"frame": 2, "png": base64.b64encode(png(32, 32, [red])).decode()},
            {"frame": 4, "png": base64.b64encode(png(64, 64, [blue])).decode()},
        ],
        # A 3 s sound-only track as the stand-in PyAV reads it.
        audio=base64.b64encode(
            b"\0\0\0\x18ftypfake" + json.dumps({"channels": 2, "rate": 32000, "seconds": 3}).encode()
        ).decode(),
    )

    worker.render(fake_engine, tmp_path, payload, lambda _: None)

    first = np.asarray(seen["first"])
    assert seen["first"].size == (32, 32) and (first[:, :, 1] > 200).all() and (first[:, :, [0, 2]] < 60).all()
    assert seen["keyframes"] == [((32, 32), "2"), ((32, 32), "4")]
    assert seen["other"] == (4, 4)
    assert seen["audio"].shape == (2, round((5 / 24 + 1) * 32000))
    assert seen["window"].shape == (2, 16000)
    assert Image.open is opener
    assert not list(tmp_path.iterdir())


def test_worker_refuses_a_clip_that_does_not_match_the_request(fake_engine, tmp_path):
    payload = request()
    payload["width"] = 64

    with pytest.raises(RuntimeError, match="does not match"):
        worker.render(fake_engine, tmp_path, payload, lambda _: None)


def test_worker_rejects_unimportable_runtime_modules(tmp_path):
    with pytest.raises(RuntimeError, match="Cannot import"):
        worker.load_module(tmp_path / "unknown.extension", "_h3_bad_fixture")


@pytest.mark.parametrize(
    "dirty,head,malformed",
    [
        (True, ENGINE_COMMIT, False),
        (False, "wrong", False),
        (False, ENGINE_COMMIT, True),
        (False, ENGINE_COMMIT, False),
    ],
)
def test_worker_main_checks_the_pin_and_sanitizes_failures(fake_engine, tmp_path, monkeypatch, dirty, head, malformed):
    class Bytes(io.BytesIO):
        def close(self):
            pass

    class Text(io.StringIO):
        def close(self):
            pass

    output, events = Bytes(), Text()
    monkeypatch.setattr(worker.os, "dup", lambda fd: fd)
    monkeypatch.setattr(worker.os, "dup2", lambda *_: None)
    monkeypatch.setattr(worker.os, "fdopen", lambda fd, *_args, **_kw: output if fd == 1 else events)
    monkeypatch.setattr(worker.sys, "argv", ["worker", str(tmp_path / "engine"), str(tmp_path / "models")])
    monkeypatch.setattr(worker.sys, "path", list(sys.path))
    monkeypatch.setattr(
        worker.sys, "stdin", io.StringIO("invalid private words" if malformed else json.dumps(request()))
    )
    monkeypatch.setattr(
        worker.subprocess, "run", lambda command, **_: SimpleNamespace(stdout=head, returncode=int(dirty))
    )
    load = worker.load_module
    monkeypatch.setattr(
        worker, "load_module", lambda path, name: fake_engine if name.endswith("engine") else load(path, name)
    )
    monkeypatch.setattr(worker, "render", lambda *_: b"\0\0\0\x18ftypisom")

    code = worker.main()

    # The engine is a checkout, not a package, so its directory comes first on the path.
    assert sys.path[0] == str(tmp_path / "engine")
    assert "private" not in events.getvalue()
    if dirty or head != ENGINE_COMMIT or malformed:
        assert code == 1 and not output.getvalue()
        assert json.loads(events.getvalue())["event"] == "error"
    else:
        assert code == 0 and output.getvalue()[4:8] == b"ftyp"


def test_progress_sink_discards_arbitrary_engine_text():
    events = []
    sink = worker.ProgressSink(events.append)
    text = "private words\nstep 1/8: 0.1s"
    assert sink.write(text) == len(text)
    sink.write("step 8/8: 2.3s")
    sink.flush()
    assert events == [{"event": "step", "step": 8, "total": 8}]


@pytest.mark.parametrize("line", ["step 4/8: 0.1s", "step 0/4: 0.1s", "step 5/4: 0.1s", "step 12/12: 0.1s"])
def test_progress_sink_reports_only_the_steps_of_its_own_schedule(line):
    events = []
    sink = worker.ProgressSink(events.append, 4)
    sink.write(line)
    sink.write("step 4/4: 2.3s")
    assert events == [{"event": "step", "step": 4, "total": 4}]


@pytest.mark.parametrize("changes,points", [({}, "9"), ({"forwards": 8}, "9"), ({"forwards": 4}, "5")])
def test_worker_runs_the_number_of_forwards_that_the_request_names(fake_engine, tmp_path, changes, points):
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--steps")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["steps"] = args.steps
        print(f"step 1/{int(args.steps) - 1}: 0.1s", flush=True)
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    events = []

    worker.render(fake_engine, tmp_path, request(**changes), events.append)

    # The engine counts sigma points, one more than the forwards that progress reports.
    assert seen == {"steps": points}
    assert events == [{"event": "step", "step": 1, "total": int(points) - 1}]


def test_worker_passes_option_like_text_as_a_literal_prompt(fake_engine, tmp_path):
    import argparse
    import sys

    class Parsed(Exception):
        pass

    def parse():
        parser = argparse.ArgumentParser()
        parser.add_argument("prompt")
        for flag in (
            "dit",
            "compact-root",
            "text-config",
            "width",
            "height",
            "frames",
            "seed",
            "steps",
            "wired-gb",
            "memory-gb",
            "metrics",
            "output",
        ):
            parser.add_argument("--" + flag)
        assert parser.parse_args(sys.argv[1:]).prompt == "--chain-prompts=literal_text"
        raise Parsed

    fake_engine.main = parse
    payload = request()
    payload["prompt"] = "--chain-prompts=literal_text"

    with pytest.raises(Parsed):
        worker.render(fake_engine, tmp_path, payload, lambda _: None)


def test_worker_script_entrypoint_refuses_bad_arguments_without_exposing_input(monkeypatch):
    import runpy

    events = []
    monkeypatch.setattr(worker.os, "dup", lambda fd: fd)
    monkeypatch.setattr(worker.os, "dup2", lambda *_: None)
    monkeypatch.setattr(
        worker.os, "fdopen", lambda *_args, **_kw: SimpleNamespace(write=events.append, close=lambda: None)
    )
    monkeypatch.setattr(worker.sys, "argv", ["worker"])

    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(worker.__file__, run_name="__main__")

    assert stopped.value.code == 1
    assert json.loads(events[0]) == {"event": "error", "type": "ValueError"}


def test_worker_hands_each_lora_to_the_engine_in_the_order_picked(fake_engine, tmp_path):
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--lora", action="append")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["loras"] = args.lora
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    loras = [{"path": "/loras/one.safetensors", "scale": 0.4}, {"path": "/lo:ras/two.safetensors", "scale": 1.0}]

    worker.render(fake_engine, tmp_path, request(loras=loras), lambda _: None)

    assert seen["loras"] == ["/loras/one.safetensors:0.4", "/lo:ras/two.safetensors:1.0"]
    # The engine's parse_spec splits PATH:SCALE at the last colon, so a colon in the path is safe.
    assert [spec.rpartition(":")[::2] for spec in seen["loras"]] == [
        ("/loras/one.safetensors", "0.4"),
        ("/lo:ras/two.safetensors", "1.0"),
    ]


def accounting(*adapters):
    return {"adapters": [{"path": "private", "applied": applied, "unaccounted": lost} for applied, lost in adapters]}


@pytest.mark.parametrize(
    "adapters,index,applied,unaccounted",
    [
        (((0, 0),), 0, 0, 0),
        (((None, 0),), 0, 0, 0),
        (((100, 0), (208, 51)), 1, 208, 51),
    ],
)
def test_worker_stops_before_the_denoise_when_the_engine_cannot_apply_a_lora(
    fake_engine, tmp_path, adapters, index, applied, unaccounted
):
    def main():
        record = fake_engine.Recorder(Path("must-not-write.json"), {})
        with record.phase("adaln_cache_and_noise"):
            record.data["lora_accounting"] = accounting(*adapters)
            record.flush()
        raise AssertionError("the denoise started")

    fake_engine.main = main
    events = []

    with pytest.raises(RuntimeError, match="cannot apply all of a LoRA"):
        worker.render(fake_engine, tmp_path, request(), events.append)

    # The phase flushes again on its way out, and the gateway hears about the LoRA once.
    unfit = {"event": "lora_unfit", "index": index, "applied": applied, "unaccounted": unaccounted}
    assert events == [unfit]
    assert "private" not in json.dumps(events)


LORAS = [{"path": "/loras/one.safetensors", "scale": 0.4}, {"path": "/loras/two.safetensors", "scale": 1.0}]


def test_worker_runs_on_when_the_engine_applied_every_lora(fake_engine, tmp_path):
    def main():
        record = fake_engine.Recorder(Path("must-not-write.json"), {})
        record.data["lora_accounting"] = accounting((100, 0), (208, 0))
        record.flush()
        with record.phase("joint_denoise"):
            pass
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    events = []

    assert worker.render(fake_engine, tmp_path, request(loras=LORAS), events.append)[4:8] == b"ftyp"
    assert events == [{"event": "phase", "phase": "joint_denoise", "seconds": 1, "peak_gib": 2}]


def test_worker_stops_before_the_denoise_when_the_engine_counted_no_lora(fake_engine, tmp_path):
    # A later engine pin can rename or move the count. The check above then has nothing to read.
    def main():
        record = fake_engine.Recorder(Path("must-not-write.json"), {})
        with record.phase("adaln_cache_and_noise"):
            pass
        with record.phase("joint_denoise"):
            raise AssertionError("the denoise started")

    fake_engine.main = main
    events = []

    with pytest.raises(RuntimeError, match="did not count the layers"):
        worker.render(fake_engine, tmp_path, request(loras=LORAS), events.append)

    assert events == [{"event": "phase", "phase": "adaln_cache_and_noise", "seconds": 1, "peak_gib": 2}]


def test_worker_runs_the_flash_pack_on_the_changed_engine(fake_engine, tmp_path, monkeypatch):
    seen = {}

    def load_module(path, name):
        assert path.name == "flash.py" and path.is_file()
        return SimpleNamespace(install=lambda engine: seen.setdefault("engine", engine) and ["--sampler", "euler"])

    def main():
        parser = argparse.ArgumentParser()
        for flag in ("--dit", "--steps", "--sampler"):
            parser.add_argument(flag)
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["args"] = (Path(args.dit).name, args.steps, args.sampler)
        assert sys.argv[-2:] == ["--", "private test words"]
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    media = worker.load_module
    monkeypatch.setattr(
        worker, "load_module", lambda path, name: load_module(path, name) if "flash" in name else media(path, name)
    )

    worker.render(fake_engine, tmp_path, request(forwards=6, flash=True), lambda _: None)

    assert seen == {"engine": fake_engine, "args": ("h3-flash-dit-q8", "7", "euler")}


def test_worker_runs_a_flash_clip_with_pictures_on_the_picture_pack(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = []

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--dit")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen.append(Path(args.dit).name)
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    media = worker.load_module
    monkeypatch.setattr(
        worker,
        "load_module",
        lambda path, name: SimpleNamespace(install=lambda engine: []) if "flash" in name else media(path, name),
    )
    pictures = [base64.b64encode(png(96, 32, [(255, 0, 0)])).decode()]

    worker.render(fake_engine, tmp_path, request(forwards=6, flash=True, pictures=pictures, picture_size=512), print)
    # Base H3 reads its pictures with the weights of every other clip.
    worker.render(fake_engine, tmp_path, request(pictures=pictures, picture_size=512), print)

    assert seen == ["h3-flash-ref-dit-q8", "h3-dit-q8"]


def test_worker_runs_the_base_pack_without_the_flash_changes(fake_engine, tmp_path):
    seen = {}

    def main():
        seen["argv"] = list(sys.argv)
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main

    worker.render(fake_engine, tmp_path, request(flash=False), lambda _: None)

    assert str(tmp_path / "h3-dit-q8") in seen["argv"] and "--sampler" not in seen["argv"]


def test_worker_hands_each_picture_to_the_engine_from_memory_at_its_own_shape(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--reference", action="append")
        parser.add_argument("--reference-size")
        args, _ = parser.parse_known_args(sys.argv[1:])
        assert all(fake_engine.Path(path).is_file() for path in args.reference)
        with pytest.raises(FileNotFoundError):
            Path(args.reference[0]).read_bytes()
        seen["sizes"] = [Image.open(path).size for path in args.reference]
        seen["size"] = args.reference_size
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    pictures = [
        base64.b64encode(png(96, 32, [(255, 0, 0)])).decode(),
        base64.b64encode(png(16, 48, [(0, 0, 255)])).decode(),
    ]

    worker.render(fake_engine, tmp_path, request(pictures=pictures, picture_size=512), lambda _: None)

    assert seen == {"sizes": [(96, 32), (16, 48)], "size": "512"}
    assert not list(tmp_path.iterdir())


def test_worker_puts_a_transparent_picture_on_white(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    blue = (0, 0, 255)
    seen = []

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--reference", action="append")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen.extend(Image.open(path) for path in args.reference)
        fake_engine.save_mp4(None, np.zeros((5, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    # A cutout: blue at the bottom, and blue under full transparency at the top.
    cutout = Image.new("RGBA", (40, 160), (*blue, 255))
    cutout.paste((*blue, 0), (0, 0, 40, 80))
    data = io.BytesIO()
    cutout.save(data, "PNG")
    pictures = [base64.b64encode(data.getvalue()).decode()]

    worker.render(fake_engine, tmp_path, request(pictures=pictures, picture_size=512), lambda _: None)

    (picture,) = seen
    assert (picture.size, picture.mode) == ((40, 160), "RGB")
    assert (picture.getpixel((0, 0)), picture.getpixel((0, 159))) == ((255, 255, 255), blue)


def test_progress_sink_counts_on_across_the_windows_of_a_long_clip():
    events = []
    sink = worker.ProgressSink(events.append, 4)
    sink.write("step 4/4: 2.3s")
    sink.write("\n### window 2/3 ###")
    sink.write("step 1/4: 2.3s")
    sink.write("### window 3/3 ###")
    sink.write("step 4/4: 2.3s")
    sink.write("### window 9/3 ###")
    sink.write("step 2/4: 2.3s")
    assert events == [
        {"event": "step", "step": 4, "total": 4},
        {"event": "step", "step": 5, "total": 12},
        {"event": "step", "step": 12, "total": 12},
        {"event": "step", "step": 10, "total": 12},
    ]


def source_clip(frames=30, fps=30, channels=2):
    facts = {"frames": frames, "fps": fps, "width": 64, "height": 48, "channels": channels, "rate": 44100}
    return base64.b64encode(b"\0\0\0\x18ftypfake" + json.dumps(facts).encode()).decode()


@pytest.mark.parametrize("channels", [2, 0])
def test_worker_extends_a_source_clip_held_in_memory(fake_engine, tmp_path, monkeypatch, channels):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--extend-from")
        parser.add_argument("--extend-frames")
        args, _ = parser.parse_known_args(sys.argv[1:])
        assert fake_engine.Path(args.extend_from).is_file() and args.extend_frames == "4"
        with pytest.raises(FileNotFoundError):
            Path(args.extend_from).read_bytes()
        seen["probe"] = fake_engine.probe_media(args.extend_from)
        video = fake_engine.read_video_frames(args.extend_from, 32, 32)
        seen["sound"] = fake_engine.read_audio(args.extend_from).shape
        for read in (fake_engine.probe_media, lambda path: fake_engine.read_video_frames(path, 32, 32)):
            with pytest.raises(RuntimeError, match="only the source clip"):
                read("/elsewhere/clip.mp4")
        frames = np.zeros((len(video) + 4, 32, 32, 3), dtype=np.uint8)
        fake_engine.save_mp4(None, frames, 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main

    data = worker.render(
        fake_engine, tmp_path, request(source=source_clip(channels=channels), extend_frames=4), lambda _: None
    )

    assert data[4:8] == b"ftyp"
    assert seen["probe"]["frames"] == 30 and seen["probe"]["has_audio"] is bool(channels)
    assert seen["sound"][0] == 2 and (seen["sound"][1] > 0) is bool(channels)
    assert not list(tmp_path.iterdir())


def test_worker_keeps_the_source_frames_and_takes_only_the_new_frames_and_their_sound(
    fake_engine, tmp_path, monkeypatch
):
    seen = {}

    def main():
        video = fake_engine.read_video_frames(worker.SOURCE, 32, 32)
        frames = np.zeros((len(video) + 4, 32, 32, 3), dtype=np.uint8)
        frames[len(video) :] = 9
        audio = np.tile(np.arange(40000, dtype=np.float32), (2, 1))
        fake_engine.save_mp4(None, frames, 24, audio, 32000, crf=21)
        return 0

    fake_engine.main = main
    media = worker.load_module(Path(worker.__file__).with_name("media.py"), "_open_imagine_h3_media")
    real = media.extend_clip
    monkeypatch.setattr(worker, "load_module", lambda path, name: media)

    def extend(source, video, audio, sample_rate, width, height, *, crf, overlap):
        seen.update(
            source=source, video=video, audio=audio, geometry=(sample_rate, width, height, crf), overlap=overlap
        )
        return real(source, video, audio, sample_rate, width, height, crf=crf, overlap=overlap)

    monkeypatch.setattr(media, "extend_clip", extend)
    source = source_clip()

    data = worker.render(fake_engine, tmp_path, request(source=source, extend_frames=4), lambda _: None)

    # 30 frames at 30 fps decode to 24 at 24 fps: the new frames start after one second. Their
    # sound starts one frame earlier, where the engine fades the source into the new window.
    assert seen["source"] == base64.b64decode(source) and seen["geometry"] == (32000, 32, 32, 21)
    assert seen["video"].shape == (4, 32, 32, 3) and (seen["video"] == 9).all()
    assert seen["overlap"] == 1333 and seen["audio"].shape == (2, 9333) and seen["audio"][0, 0] == 32000 - 1333
    # Every one of the source's 30 frames, then the 4 new ones.
    assert media.inspect_mp4(data)[0]["nb_read_packets"] == "34"


def test_worker_refuses_an_extension_that_lost_frames(fake_engine, tmp_path):
    def main():
        video = fake_engine.read_video_frames(worker.SOURCE, 32, 32)
        frames = np.zeros((len(video) + 3, 32, 32, 3), dtype=np.uint8)
        fake_engine.save_mp4(None, frames, 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main

    with pytest.raises(RuntimeError, match="does not match"):
        worker.render(fake_engine, tmp_path, request(source=source_clip(), extend_frames=4), lambda _: None)


def test_worker_gives_a_source_clip_new_sound_and_keeps_its_picture(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--video-to-audio")
        args, _ = parser.parse_known_args(sys.argv[1:])
        assert "--extend-from" not in sys.argv
        assert fake_engine.Path(args.video_to_audio).is_file()
        seen["frames"] = len(fake_engine.read_video_frames(args.video_to_audio, 32, 32))
        fake_engine.mux_audio_onto_video(args.video_to_audio, np.zeros((2, 32000)), 32000, Path("/dev/null"))
        seen["count"] = fake_engine.probe_video_frames(None)
        return 0

    fake_engine.main = main

    data = worker.render(fake_engine, tmp_path, request(source=source_clip(frames=45)), lambda _: None)

    assert data[4:8] == b"ftyp" and seen == {"frames": 36, "count": 45}
    assert not list(tmp_path.iterdir())


def test_worker_refuses_new_sound_that_does_not_keep_the_source_picture(fake_engine, tmp_path, monkeypatch):
    def main():
        fake_engine.mux_audio_onto_video(worker.SOURCE, np.zeros((2, 32000)), 32000, Path("/dev/null"))
        return 0

    fake_engine.main = main
    media = worker.load_module(Path(worker.__file__).with_name("media.py"), "_open_imagine_h3_media")
    real = media.inspect_mp4
    monkeypatch.setattr(worker, "load_module", lambda path, name: media)
    monkeypatch.setattr(media, "inspect_mp4", lambda data: real(data)[:1])

    with pytest.raises(RuntimeError, match="does not keep the source picture"):
        worker.render(fake_engine, tmp_path, request(source=source_clip()), lambda _: None)


def test_worker_hands_an_extension_its_ending_frame(fake_engine, tmp_path):
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--last-frame")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["last"] = Image.open(args.last_frame).size
        video = fake_engine.read_video_frames(worker.SOURCE, 32, 32)
        frames = np.zeros((len(video) + 4, 32, 32, 3), dtype=np.uint8)
        fake_engine.save_mp4(None, frames, 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    payload = request(
        source=source_clip(),
        extend_frames=4,
        keyframes=[{"frame": -1, "png": base64.b64encode(png(64, 64, [(0, 0, 255)])).decode()}],
    )

    worker.render(fake_engine, tmp_path, payload, lambda _: None)

    assert seen == {"last": (32, 32)} and "--first-frame" not in sys.argv


def offset_main(fake_engine, seen):
    """The engine's own reading of a drive: from `--audio-drive-offset`, for the picture and the sound."""

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--audio-drive")
        parser.add_argument("--audio-drive-offset", type=float, default=0.0)
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["offset"] = args.audio_drive_offset
        seen["flags"] = sys.argv.count("--audio-drive-offset")
        seen["wave"] = fake_engine.read_audio(args.audio_drive, start_seconds=args.audio_drive_offset)
        return 1

    return main


def sound_track(seconds):
    """A stand-in track of `seconds` of sound at 32 kHz, which the stand-in PyAV decodes whole."""
    header = {"channels": 2, "rate": 32000, "seconds": seconds, "codec": "pcm_s16le"}
    return base64.b64encode(b"\0\0\0\x18ftypfake" + json.dumps(header).encode()).decode()


@pytest.mark.parametrize("start", [0, 0.5, 1.37])
def test_worker_has_the_engine_read_the_drive_from_its_start_once(fake_engine, tmp_path, start):
    seen = {}
    fake_engine.main = offset_main(fake_engine, seen)
    payload = request(audio=sound_track(2), audio_start=start)

    with pytest.raises(RuntimeError, match="did not finish"):
        worker.render(fake_engine, tmp_path, payload, lambda _: None)

    assert seen["offset"] == start and seen["flags"] == (1 if start else 0)
    # The worker passes the engine's start to the decoder and adds none of its own. It reads at
    # most the clip and one second more.
    heard = min(2 - start, 5 / 24 + 1)
    assert seen["wave"].shape == (2, round(heard * 32000))


@pytest.mark.parametrize(
    ("start", "reason"),
    [(3.0, "drive_past_end"), (7.5, "drive_past_end"), (2.76, "drive_short"), (2.9, "drive_short")],
)
def test_worker_refuses_a_drive_without_enough_sound_after_its_start_before_the_model_loads(
    fake_engine, tmp_path, start, reason
):
    events = []
    fake_engine.main = Mock(side_effect=AssertionError("the model loaded"))

    with pytest.raises(worker.DriveRefused):
        worker.render(fake_engine, tmp_path, request(audio=sound_track(3), audio_start=start), events.append)

    # The reason alone crosses the pipe: no start, no length and no word of the track.
    assert events == [{"event": "rejected", "reason": reason}]


@pytest.mark.parametrize(
    ("track", "reason"),
    [
        (base64.b64encode(b"\0\0\0\x18ftypfake{}").decode(), "drive_unreadable"),
        (base64.b64encode(b"invalid").decode(), "drive_unreadable"),
        (sound_track(0), "drive_silent"),
    ],
    ids=["no sound stream", "not a clip", "a sound stream with no samples"],
)
def test_worker_refuses_a_drive_it_cannot_decode_before_the_model_loads(fake_engine, tmp_path, track, reason):
    events = []
    fake_engine.main = Mock(side_effect=AssertionError("the model loaded"))

    with pytest.raises(worker.DriveRefused):
        worker.render(fake_engine, tmp_path, request(audio=track, audio_start=0), events.append)

    assert events == [{"event": "rejected", "reason": reason}]


@pytest.mark.parametrize("start", [0, 2.75])
def test_worker_runs_a_drive_with_a_quarter_second_after_its_start(fake_engine, tmp_path, start):
    """2.75 s into a 3 s track leaves 8000 samples, the engine's own floor, so the edge runs."""
    seen = {}
    fake_engine.main = offset_main(fake_engine, seen)

    with pytest.raises(RuntimeError, match="did not finish"):
        worker.render(fake_engine, tmp_path, request(audio=sound_track(3), audio_start=start), lambda _: None)

    assert seen["offset"] == start


def decode_main(fake_engine, seen, windows):
    """The engine's audio decode, once in each window, which it heads with its window line when a
    run has more than one."""

    def main():
        record = fake_engine.Recorder(Path("unused.json"), {})
        record.flush = lambda: None
        seen["sound"] = []
        for index in range(windows):
            if windows > 1:
                print(f"\n### window {index + 1}/{windows} ###")
            with record.phase(f"w{index}_audio_vae_decode" if index else "audio_vae_decode"):
                model = fake_engine.load_compact_audio_vae("audio_vae.safetensors")
                seen["sound"].append(fake_engine.decode_audio(model, None, 3, 5).max())
                seen["rate"] = model.config.sampling_rate
        model = fake_engine.load_compact_audio_vae("audio_vae.safetensors")
        seen["encode"] = getattr(model, "path", None)
        return 1

    return main


@pytest.mark.parametrize("windows", [1, 2, 3])
def test_a_silent_clip_skips_only_the_last_window_s_sound(fake_engine, tmp_path, windows):
    seen = {}
    fake_engine.main = decode_main(fake_engine, seen, windows)

    with pytest.raises(RuntimeError, match="did not finish"):
        worker.render(fake_engine, tmp_path, request(include_audio=False), lambda _: None)

    # An earlier window decodes its sound, which the next window continues. The last one makes silence.
    assert seen["sound"] == [1.0] * (windows - 1) + [0.0]
    assert seen["rate"] == 32000
    # Outside the decode the engine loads the decoder as ever, for an encode.
    assert seen["encode"] == "audio_vae.safetensors"


@pytest.mark.parametrize("include_audio", [True, None])
def test_a_clip_with_sound_decodes_every_window(fake_engine, tmp_path, include_audio):
    seen = {}
    fake_engine.main = decode_main(fake_engine, seen, 2)
    payload = request() if include_audio is None else request(include_audio=include_audio)

    with pytest.raises(RuntimeError, match="did not finish"):
        worker.render(fake_engine, tmp_path, payload, lambda _: None)

    assert seen["sound"] == [1.0, 1.0]


def ordered_references(monkeypatch):
    """Record what the worker hands `references.install`, and run the rest of the module as it is."""
    seen = {}
    load = worker.load_module

    def load_module(path, name):
        module = load(path, name)
        if "media" in name:
            read = module.decode_source_audio
            module.decode_source_audio = lambda data, rate: (
                seen.setdefault("soundtracks", []).append(rate) or read(data, rate)
            )
        if "references" not in name:
            return module
        recorder = SimpleNamespace(**vars(module))
        recorder.install = lambda engine, entries, paths, remake: seen.update(
            entries=entries,
            paths=paths,
            remake=remake,
            # The install reads each entry by its class, so the entries must be of its own module.
            own=all(entry is None or isinstance(entry, (module.Clip, module.Sound)) for entry in entries),
        )
        return recorder

    monkeypatch.setattr(worker, "load_module", load_module)
    return seen


def test_worker_hands_the_ordered_references_to_the_engine_from_memory(fake_engine, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = ordered_references(monkeypatch)

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--reference", action="append")
        for flag in ("--reference-size", "--dit"):
            parser.add_argument(flag)
        args, _ = parser.parse_known_args(sys.argv[1:])
        assert all(fake_engine.Path(path).is_file() for path in args.reference)
        seen["argv"] = (args.reference, args.reference_size, Path(args.dit).name)
        seen["picture"] = Image.open(args.reference[0]).size
        fake_engine.save_mp4(None, np.zeros((73, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    clip = source_clip(frames=60, fps=30)
    references = [
        {"kind": "picture", "data": base64.b64encode(png(96, 32, [(255, 0, 0)])).decode()},
        {"kind": "clip", "data": clip, "with_sound": True},
        # A 5 s sound-only track as the stand-in PyAV reads it.
        {
            "kind": "audio",
            "data": base64.b64encode(
                b"\0\0\0\x18ftypfake" + json.dumps({"channels": 2, "rate": 32000, "seconds": 5}).encode()
            ).decode(),
        },
        {"kind": "clip", "data": clip, "with_sound": False},
    ]

    worker.render(
        fake_engine,
        tmp_path,
        request(frames=73, references=references, picture_size=512),
        lambda _: None,
    )

    paths = [str(worker.MEMORY / f"reference-{index}") for index in range(4)]
    assert seen["argv"] == (paths, "512", "h3-ref-dit-q8")
    assert seen["paths"] == {path: index for index, path in enumerate(paths)}
    assert seen["own"] is True
    assert seen["picture"] == (96, 32)
    picture, voiced, sound, silent = seen["entries"]
    assert picture is None
    # 60 frames at 30 fps are 48 at 24 fps, cut to 39, on a 4:3 canvas 288 high.
    assert voiced.frames.shape == (39, 288, 384, 3)
    assert silent.frames.shape == voiced.frames.shape and silent.sound is None
    # The clip's own 2 s of sound, on its clock, shorter than the 73 frames of the target.
    assert voiced.sound.shape == (2, 64000)
    # Only the voiced clip's sound is read, and on the clip's own clock.
    assert seen["soundtracks"] == [32000]
    # Five seconds of sound, cut to the 73 frames of the target.
    assert sound.wave.shape == (2, 97333)
    assert not list(tmp_path.iterdir())


def test_flash_hands_a_listed_sound_to_the_engine_as_base_does(fake_engine, tmp_path, monkeypatch):
    # Row 4 of the MLX GPU requests: a picture, then a listed sound, at 512 x 288 x 124. Flash only
    # changes the pack and adds its schedule; the sound reaches the engine's install the same way.
    monkeypatch.chdir(tmp_path)
    seen = ordered_references(monkeypatch)
    flash = worker.load_module(Path(worker.__file__).with_name("flash.py"), "flash_flags")
    load = worker.load_module
    monkeypatch.setattr(
        worker,
        "load_module",
        lambda path, name: (
            SimpleNamespace(install=lambda engine: flash.schedule_flags()) if "flash" in name else load(path, name)
        ),
    )
    runs = {}

    def main():
        runs[len(runs)] = {"argv": list(sys.argv), "entries": seen["entries"], "paths": seen["paths"]}
        fake_engine.save_mp4(None, np.zeros((124, 288, 512, 3), np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    sound = b"\0\0\0\x18ftypfake" + json.dumps({"channels": 2, "rate": 32000, "seconds": 8}).encode()
    references = [
        {"kind": "picture", "data": base64.b64encode(png(910, 512, [(255, 0, 0)])).decode()},
        {"kind": "audio", "data": base64.b64encode(sound).decode()},
    ]
    row = request(width=512, height=288, frames=124, references=references, picture_size=512)

    worker.render(fake_engine, tmp_path, row, lambda _: None)
    worker.render(fake_engine, tmp_path, {**row, "flash": True, "forwards": 6}, lambda _: None)

    base, flashed = runs[0], runs[1]
    paths = [str(worker.MEMORY / f"reference-{index}") for index in range(2)]
    expected = [*(argument for path in paths for argument in ("--reference", path)), "--reference-size", "512"]
    tail = ["--", "private test words"]
    assert base["argv"][-len(expected) - 2 :] == [*expected, *tail]
    # The same references, in the same order, before the Flash schedule.
    assert flashed["argv"][-len(expected) - 6 :] == [*expected, *flash.schedule_flags(), *tail]
    assert Path(base["argv"][base["argv"].index("--dit") + 1]).name == "h3-ref-dit-q8"
    assert Path(flashed["argv"][flashed["argv"].index("--dit") + 1]).name == "h3-flash-ref-dit-q8"
    assert "--audio-drive" not in base["argv"] + flashed["argv"]

    # Every other flag is the same, but the step count: Flash runs six forwards, base eight.
    def rest(argv):
        steps = argv.index("--steps")
        assert argv[steps + 1] in ("9", "7")
        dit = argv.index("--dit")
        return [
            value for index, value in enumerate(argv[: argv.index("--reference")]) if index not in (dit + 1, steps + 1)
        ]

    assert rest(base["argv"]) == rest(flashed["argv"])
    assert (base["argv"][base["argv"].index("--steps") + 1], flashed["argv"][flashed["argv"].index("--steps") + 1]) == (
        "9",
        "7",
    )
    assert base["paths"] == flashed["paths"] == {path: index for index, path in enumerate(paths)}
    (none, heard), (none_again, heard_again) = base["entries"], flashed["entries"]
    assert none is None and none_again is None
    # Eight seconds cut to the 124 frames of the target, the same samples on both.
    assert heard.wave.shape == (2, round(124 / 24 * 32000))
    assert np.array_equal(heard.wave, heard_again.wave)


def test_worker_reads_a_clip_at_the_edge_the_request_names(fake_engine, tmp_path, monkeypatch):
    seen = ordered_references(monkeypatch)

    def main():
        fake_engine.save_mp4(None, np.zeros((73, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    references = [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}]

    worker.render(
        fake_engine,
        tmp_path,
        request(frames=73, references=references, picture_size=512, reference_edge=576),
        lambda _: None,
    )

    # A 4:3 clip at 576 on its short edge: 768 x 576, within the 1.75 budget.
    assert seen["entries"][0].frames.shape[1:] == (576, 768, 3)


def test_worker_reads_a_clip_that_names_its_own_edge_at_that_edge(fake_engine, tmp_path, monkeypatch):
    # An edit's source goes at the output's short edge, and a further clip at the one it names.
    seen = ordered_references(monkeypatch)

    def main():
        fake_engine.save_mp4(None, np.zeros((73, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    clip = source_clip(frames=30, fps=24)
    references = [
        {"kind": "clip", "data": clip, "with_sound": False},
        {"kind": "clip", "data": clip, "with_sound": False, "edge": 288},
    ]

    worker.render(
        fake_engine,
        tmp_path,
        request(frames=73, references=references, picture_size=512, reference_edge=576),
        lambda _: None,
    )

    assert [entry.frames.shape[1:] for entry in seen["entries"]] == [(576, 768, 3), (288, 384, 3)]


def test_worker_runs_flash_references_on_the_picture_pack(fake_engine, tmp_path, monkeypatch):
    ordered_references(monkeypatch)
    seen = []
    load = worker.load_module
    monkeypatch.setattr(
        worker,
        "load_module",
        lambda path, name: SimpleNamespace(install=lambda engine: []) if "flash" in name else load(path, name),
    )

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--dit")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen.append(Path(args.dit).name)
        fake_engine.save_mp4(None, np.zeros((73, 32, 32, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    references = [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}]

    worker.render(
        fake_engine,
        tmp_path,
        request(frames=73, forwards=6, flash=True, references=references, picture_size=512),
        lambda _: None,
    )

    assert seen == ["h3-flash-ref-dit-q8"]


def test_worker_runs_a_remake_on_the_fl2va_pack_with_its_painted_frames(fake_engine, tmp_path, monkeypatch):
    seen = ordered_references(monkeypatch)
    red, blue = (255, 0, 0), (0, 0, 255)

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--dit")
        parser.add_argument("--steps")
        parser.add_argument("--keyframe", action="append")
        parser.add_argument("--reference", action="append")
        parser.add_argument("--reference-size")
        parser.add_argument("--audio-drive")
        args, rest = parser.parse_known_args(sys.argv[1:])
        seen["argv"] = (Path(args.dit).name, args.steps, args.reference_size, args.audio_drive)
        seen["flags"] = rest
        seen["keyframes"] = [spec.rpartition("@")[2] for spec in args.keyframe]
        seen["pictures"] = [Image.open(path).size for path in args.reference[1:]]
        seen["sound"] = fake_engine.read_audio(args.audio_drive, 32000, 0.0, 0.5)
        fake_engine.save_mp4(None, np.zeros((73, 48, 64, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    painted = [base64.b64encode(png(64, 48, [red])).decode(), base64.b64encode(png(48, 64, [blue])).decode()]
    payload = request(
        width=64,
        height=48,
        frames=73,
        transformer="fl2va",
        forwards=6,
        references=[
            {"kind": "clip", "data": source_clip(frames=73, fps=24), "with_sound": True},
            {"kind": "picture", "data": base64.b64encode(png(32, 32, [red])).decode()},
        ],
        keyframes=[{"frame": 12, "png": painted[0]}, {"frame": 40, "png": painted[1]}],
    )

    worker.render(fake_engine, tmp_path, payload, lambda _: None)

    # The adapter was trained on FL2VA, so its clip goes in the ref2va layout on that pack, at the
    # six forwards the studio sends, which are the knots' six, with each painted frame read at the
    # canvas' short edge.
    assert seen["argv"] == ("h3-dit-q8", "7", "48", worker.TRACK)
    flags = seen["flags"]
    start = flags.index("--sigma-knots")
    assert flags[start : start + len(worker.REMAKE_FLAGS)] == worker.REMAKE_FLAGS
    assert seen["keyframes"] == ["12", "40"]
    # The painted frames come right after the clip, in keyframe order, then the plain picture.
    assert seen["pictures"] == [(64, 48), (48, 64), (32, 32)]
    assert seen["remake"] is True
    clip = seen["entries"][0]
    # On the target canvas, 73 frames (17n + 5), and its sound held in the target, not shown.
    assert clip.frames.shape == (73, 48, 64, 3) and clip.sound is None
    # One decode of the source's sound: the drive, on the source's clock. None for a reference.
    assert seen["sound"].shape == (2, 16000)
    assert seen["soundtracks"] == [32000]


def test_a_remake_drives_with_the_source_sound_from_its_first_picture(fake_engine, tmp_path, monkeypatch):
    ordered_references(monkeypatch)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--audio-drive")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["sound"] = fake_engine.read_audio(args.audio_drive, 32000, 0.0, 0.5)
        fake_engine.save_mp4(None, np.zeros((73, 48, 64, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    # The picture starts 0.1 s after the sound, as a camera can write it.
    facts = {
        **{"frames": 73, "fps": 24, "width": 64, "height": 48, "channels": 2, "rate": 32000, "seconds": 4},
        "times": [[24 + 10 * index, 10] for index in range(73)],
        "time_base": [1, 240],
    }
    source = base64.b64encode(b"\0\0\0\x18ftypfake" + json.dumps(facts).encode()).decode()
    payload = request(
        width=64,
        height=48,
        frames=73,
        transformer="fl2va",
        forwards=6,
        references=[{"kind": "clip", "data": source, "with_sound": True}],
        keyframes=[{"frame": 12, "png": base64.b64encode(png(64, 48, [(255, 0, 0)])).decode()}],
    )

    worker.render(fake_engine, tmp_path, payload, lambda _: None)

    # Each sample holds its own time: the drive opens on the first picture, not 0.1 s before it.
    assert seen["sound"].shape == (2, 16000)
    assert seen["sound"][0, 0] == pytest.approx(0.1, abs=1e-3)


def test_a_remake_of_a_silent_source_has_no_drive_and_delivers_no_sound(fake_engine, tmp_path, monkeypatch):
    ordered_references(monkeypatch)
    seen = {}

    def main():
        parser = argparse.ArgumentParser()
        parser.add_argument("--audio-drive")
        args, _ = parser.parse_known_args(sys.argv[1:])
        seen["drive"] = args.audio_drive
        fake_engine.save_mp4(None, np.zeros((73, 48, 64, 3), dtype=np.uint8), 24, np.zeros((2, 7000)), 32000, crf=18)
        return 0

    fake_engine.main = main
    payload = request(
        width=64,
        height=48,
        frames=73,
        transformer="fl2va",
        forwards=6,
        references=[{"kind": "clip", "data": source_clip(frames=73, fps=24), "with_sound": False}],
        keyframes=[{"frame": 12, "png": base64.b64encode(png(64, 48, [(255, 0, 0)])).decode()}],
    )

    delivered = worker.render(fake_engine, tmp_path, payload, lambda _: None)

    # No drive, and no sound the model made up in its place: the clip has no audio stream, as CUDA's.
    assert seen == {"drive": None}
    assert not json.loads(delivered[len(b"\0\0\0\x18ftypfake") :]).get("channels")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"references": [{"kind": "clip", "data": source_clip(channels=0), "with_sound": True}]}, "has none"),
        ({"references": [{"kind": "text", "data": ""}]}, "picture, a clip or a sound"),
        ({"references": [{"kind": "picture", "data": ""}]}, "pictures alone"),
        (
            {
                "references": [{"kind": "picture", "data": ""}],
                "pictures": [base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()],
            },
            "not beside them",
        ),
        (
            {
                "transformer": "fl2va",
                "flash": True,
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
            },
            "not on Flash",
        ),
        ({"transformer": "fl2va"}, "needs one source clip"),
        (
            {"transformer": "fl2va", "references": [{"kind": "audio", "data": base64.b64encode(b"x").decode()}]},
            "needs one source clip",
        ),
        (
            {
                "transformer": "fl2va",
                "references": [
                    {"kind": "picture", "data": ""},
                    {"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False},
                ],
            },
            "needs one source clip",
        ),
        (
            {
                "transformer": "fl2va",
                "references": [
                    {"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False},
                    {"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False},
                ],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}],
            },
            "needs one source clip",
        ),
        (
            {
                "transformer": "fl2va",
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
            },
            "1 to 4 painted frames",
        ),
        (
            {
                "transformer": "fl2va",
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}] * 5,
            },
            "1 to 4 painted frames",
        ),
        (
            {
                "transformer": "fl2va",
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}],
                "audio": base64.b64encode(b"x").decode(),
            },
            "not a track",
        ),
        (
            {
                "transformer": "fl2va",
                "forwards": 6,
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}],
            },
            "as long as the clip it makes",
        ),
        (
            {
                "transformer": "fl2va",
                "forwards": 8,
                "references": [{"kind": "clip", "data": source_clip(frames=30, fps=24), "with_sound": False}],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}],
            },
            "forwards of its schedule",
        ),
        (
            {
                "transformer": "fl2va",
                "forwards": 6,
                "references": [{"kind": "clip", "data": source_clip(channels=0), "with_sound": True}],
                "keyframes": [{"frame": 3, "png": base64.b64encode(png(8, 8, [(0, 0, 0)])).decode()}],
            },
            "has none",
        ),
    ],
)
def test_worker_refuses_references_it_cannot_read_before_the_engine_runs(fake_engine, tmp_path, changes, message):
    def main():
        raise AssertionError("the engine ran")

    fake_engine.main = main

    with pytest.raises(RuntimeError, match=message):
        worker.render(fake_engine, tmp_path, request(frames=73, picture_size=512, **changes), lambda _: None)


def test_the_studio_sends_remake_the_forwards_its_knots_make():
    # The worker runs as its own script and cannot read the studio's record, so it refuses any
    # other count. This holds the record to the knots before a run would find the difference.
    assert len(worker.REMAKE_KNOTS.split(",")) - 1 == REMAKE_FORWARDS
