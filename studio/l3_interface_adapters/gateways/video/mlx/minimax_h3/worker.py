#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11,<3.12"
# dependencies = [
#   "aiohappyeyeballs==2.7.1",
#   "aiohttp==3.14.5",
#   "aiosignal==1.4.0",
#   "annotated-doc==0.0.5",
#   "annotated-types==0.8.0",
#   "anyio==4.15.1",
#   "av==18.0.0",
#   "attrs==26.1.0",
#   "certifi==2026.10.18",
#   "cffi==2.1.1",
#   "charset-normalizer==3.5.2",
#   "click==8.5.0",
#   "cryptography==50.0.2",
#   "datasets==5.1.0",
#   "dill==0.4.1",
#   "fastapi==0.143.1",
#   "filelock==4.3.0",
#   "frozenlist==1.8.0",
#   "fsspec==2026.7.0",
#   "h11==0.16.0",
#   "hf-xet==1.7.0",
#   "httpcore2==2.13.1",
#   "httpx2==2.13.1",
#   "huggingface-hub==2.5.0",
#   "idna==3.20",
#   "jinja2==3.1.6",
#   "kernels==0.19.1",
#   "llguidance==1.9.1",
#   "markdown-it-py==4.2.0",
#   "markupsafe==3.0.4",
#   "mdurl==0.1.2",
#   "miniaudio==1.71",
#   "mlx==0.32.4",
#   "mlx-audio==0.5.9",
#   "mlx-metal==0.32.4",
#   "mlx-vlm==0.7.8",
#   "multidict==7.1.0",
#   "multiprocess==0.70.19",
#   "numpy==2.4.6",
#   "opencv-python==5.0.0.93",
#   "opentelemetry-api==1.45.2",
#   "packaging==26.3",
#   "pandas==3.0.6",
#   "pillow==13.0.0",
#   "propcache==0.5.4",
#   "pyarrow==26.0.1",
#   "pycparser==3.11",
#   "pydantic==2.14.1",
#   "pydantic-core==2.50.1",
#   "pygments==2.21.0",
#   "python-dateutil==2.9.0.post0",
#   "python-multipart==0.0.32",
#   "pyyaml==6.0.3",
#   "regex==2026.9.29",
#   "requests==2.34.2",
#   "rich==15.0.0",
#   "safetensors==0.8.0",
#   "scipy==1.17.1",
#   "sentencepiece==0.2.2",
#   "shellingham==1.5.4",
#   "six==1.17.0",
#   "sounddevice==0.5.6",
#   "starlette==1.8.0",
#   "tokenizers==0.23.3",
#   "tomlkit==0.15.3",
#   "tqdm==4.70.1",
#   "transformers==5.25.0",
#   "truststore==0.10.5",
#   "typer==0.27.3",
#   "typing-extensions==4.16.0",
#   "typing-inspection==0.4.4",
#   "urllib3==2.8.0",
#   "uvicorn==0.54.0",
#   "websockets==17.2",
#   "xxhash==4.0.1",
#   "yarl==1.25.1",
# ]
# [tool.uv]
# exclude-newer = "2026-12-02T00:00:00Z"
# ///
"""Adapt the pinned staged runner to private, cancellable in-memory transport.

The engine keeps its own loading, sampling and decoding. This adapter replaces its
metrics writer and media writer, and forwards only numerical progress and memory metrics.
It also hands the engine its keyframes and its audio track from memory. The engine reads
them in three places: a file check, `Image.open` and `read_audio`. Each one sees a path
under MEMORY, which does not exist on disk, so a read that bypasses them fails.

A LoRA is a file on disk, which the engine reads itself. The engine only prints a warning
when it cannot apply all of one, and that text goes nowhere, so this adapter reads the
engine's own count instead and stops the run before the denoise.

A request with `flash` runs a Flash pack: `flash.py` changes the loaded engine for it. A Flash
request with pictures runs the picture pack.

A request with `include_audio` false writes a clip with no sound. The joint denoise is unchanged,
so the picture is the same, and the last window skips its audio decode. A Generate run is one
window. An earlier window would still decode, because the next window continues from its sound.
"""

import base64
import contextlib
import importlib.util
import io
import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path, PosixPath
from types import SimpleNamespace

MEMORY = Path("/open-imagine-memory")
TRACK = str(MEMORY / "track")
SOURCE = str(MEMORY / "source.mp4")
# The base schedule: nine sigma points, so eight transformer evaluations.
BASE_FORWARDS = 8
# Viggle Remake's swap schedule, as Phosphene's overlay runs it: seven knots on the 1000 grid,
# so six Euler forwards, under a video shift of 12 and an audio shift of 3.
REMAKE_KNOTS = "1000,896.549851,698.273997,500,250,125,0"
REMAKE_FLAGS = [
    "--sigma-knots",
    REMAKE_KNOTS,
    "--sampler",
    "euler",
    "--video-shift",
    "12",
    "--audio-shift",
    "3",
    "--keyframe-alignment",
    "off",
]
REMAKE_PAINTED = range(1, 5)

# The audio VAE's rate, which the engine's clip carries.
AUDIO_RATE = 32000


# The engine refuses a drive with less sound than this after its start (generate_staged.py:2351).
DRIVE_FLOOR = AUDIO_RATE // 4


class DriveRefused(Exception):
    """The drive cannot make a clip. The worker says why, by reason alone, before the model loads."""


def drive_refusal(media, track, start):
    """Why the engine would refuse this drive, or None. It decodes the samples the engine reads,
    from the same first sample, so the two agree to the sample."""
    first = round(start * AUDIO_RATE)
    try:
        heard = media.decode_audio(track, AUDIO_RATE, 0.0, (first + DRIVE_FLOOR) / AUDIO_RATE).shape[1]
    except media.SilentTrack:
        return "drive_silent"
    except RuntimeError:
        # media.decode_audio refuses a track with no sound at all, so `heard` is never 0 below.
        return "drive_unreadable"
    if heard <= first:
        return "drive_past_end"
    if heard - first < DRIVE_FLOOR:
        return "drive_short"
    return None


class SkippedAudioVae:
    """The audio decoder of a window whose sound nobody hears. It loads nothing."""

    config = SimpleNamespace(sampling_rate=AUDIO_RATE)


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot import the H3 runtime module.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ProgressSink(io.TextIOBase):
    """Report the engine's step lines as progress. An extension or a soundtrack for a long clip
    renders in windows, and each window counts its steps from 1, so the sink counts on across them."""

    def __init__(self, emit, total=BASE_FORWARDS):
        self.emit = emit
        self.total = total
        self.window = 0
        self.windows = 1

    def write(self, text):
        window = re.fullmatch(r"\n?### window ([0-9]+)/([0-9]+) ###", text)
        if window and 1 <= int(window[1]) <= int(window[2]) <= 64:
            self.window, self.windows = int(window[1]) - 1, int(window[2])
        match = re.match(r"^step ([0-9]+)/([0-9]+): [0-9.]+s(?: |$)", text)
        if match and int(match[2]) == self.total and 1 <= int(match[1]) <= self.total:
            step = self.window * self.total + int(match[1])
            self.emit({"event": "step", "step": step, "total": self.windows * self.total})
        return len(text)

    def flush(self):
        pass


def on_white(data):
    """Put a cutout on white, the plain ground of a product shot. A bare conversion to RGB shows
    the colours that the file keeps under its transparent pixels."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGBA")
        ground = Image.new("RGB", image.size, "white")
        ground.paste(image, mask=image.getchannel("A"))
        return ground


def read_references(media, references, request, stills, canvas=None):
    """Decode the ordered references in memory. A picture goes into `stills`, where the engine
    reads it, and holds its slot as `None`; a clip and a sound become entries of their own. A clip
    is read on `canvas` when one is given, and on its own canvas otherwise.

    Returns the entries and, in the same order, the path the engine is given for each one."""
    if request.get("pictures"):
        raise RuntimeError("H3 takes its pictures in the ordered references, not beside them.")
    # Pictures alone keep today's path and weights; the ordered references exist for a clip or a sound.
    if all(item["kind"] == "picture" for item in request["references"]):
        raise RuntimeError("H3 takes pictures alone in `pictures`, not in the ordered references.")
    frames, entries, paths = request["frames"], [], {}
    seconds = frames / references.FPS
    for index, item in enumerate(request["references"]):
        path = str(MEMORY / f"reference-{index}")
        paths[path] = index
        data = base64.b64decode(item["data"])
        if item["kind"] == "picture":
            stills[path] = on_white(data)
            entries.append(None)
        elif item["kind"] == "clip":
            found = media.probe_media(data)
            # An edit reads its source at the clip's own short edge; a reference clip at the fixed one.
            # A clip that names its own edge, such as an edit's further clip, is read at that one.
            edge = item.get("edge") or request.get("reference_edge", references.REFERENCE_EDGE)
            width, height = canvas or references.clip_canvas(found["width"], found["height"], edge)
            picture = media.decode_video(data, width, height, references.FPS, frames)
            if canvas and len(picture) < frames:
                # Remake's makers hold the last frame of a short source; the studio refuses one first.
                raise RuntimeError("H3 needs a source clip as long as the clip it makes, for this LoRA.")
            sound = None
            if item["with_sound"]:
                if not found["has_audio"]:
                    raise RuntimeError("H3 was asked for the sound of a clip that has none.")
                # On the clip's own clock, from its first picture, as a source clip's sound is read.
                sound = media.decode_source_audio(data, references.AUDIO_RATE)
            entries.append(references.prepare_clip(picture, sound, frames))
        elif item["kind"] == "audio":
            entries.append(
                references.prepare_sound(media.decode_audio(data, references.AUDIO_RATE, 0.0, seconds), frames)
            )
        else:
            raise RuntimeError("H3 takes a picture, a clip or a sound as a reference.")
    return entries, paths


def remake_request(media, request):
    """The request a Remake run reads, and the source's own sound, or `None`.

    The source clip comes first. Each painted frame is a keyframe, and it also goes in as a picture
    right after the clip, in keyframe order, so the prompt's `<Picture 1>` is the first painted
    frame. The source's sound is held in the target's audio rows rather than shown as a reference."""
    references = request.get("references", ())
    if not references or references[0]["kind"] != "clip" or any(item["kind"] == "clip" for item in references[1:]):
        raise RuntimeError("H3 needs one source clip, first, for this LoRA.")
    if len(request.get("keyframes", ())) not in REMAKE_PAINTED:
        raise RuntimeError("H3 takes 1 to 4 painted frames for this LoRA.")
    if request.get("audio"):
        raise RuntimeError("H3 drives this LoRA with the source's own sound, not a track.")
    # The knots fix the forwards: the engine runs one per knot after the first, whatever count it
    # is told. The studio sends its own count, so a count that differs would misreport progress.
    if request.get("forwards") != len(REMAKE_KNOTS.split(",")) - 1:
        raise RuntimeError("H3 runs this LoRA in the forwards of its schedule, not the ones asked for.")
    source = references[0]
    sound = None
    if source["with_sound"]:
        sound = base64.b64decode(source["data"])
        if not media.probe_media(sound)["has_audio"]:
            raise RuntimeError("H3 was asked for the sound of a clip that has none.")
    painted = [{"kind": "picture", "data": keyframe["png"]} for keyframe in request["keyframes"]]
    changed = {
        **request,
        "references": [{**source, "with_sound": False}, *painted, *references[1:]],
        "picture_size": min(request["width"], request["height"]),
    }
    return changed, sound


def render(engine, models, request, emit):
    media = load_module(Path(__file__).with_name("media.py"), "_open_imagine_h3_media")
    media.check_tools()
    from PIL import Image, ImageOps

    read_image = Image.open
    stills = {}
    flags = []
    for index, keyframe in enumerate(request.get("keyframes", ())):
        path = str(MEMORY / f"{index}.png")
        with Image.open(io.BytesIO(base64.b64decode(keyframe["png"]))) as image:
            # Cover-crop every still to the canvas here. The engine then uses each one as it is,
            # and the first frame is not stretched, which the engine does to a first frame.
            size = (request["width"], request["height"])
            stills[path] = ImageOps.fit(image.convert("RGB"), size, Image.Resampling.LANCZOS)
        if keyframe["frame"] == 0:
            flags += ["--first-frame", path]
        elif keyframe["frame"] == -1:
            # The ending frame of an extension, on the last frame of what the engine adds.
            flags += ["--last-frame", path]
        else:
            flags += ["--keyframe", f"{path}@{keyframe['frame']}"]
    # Pictures keep their own shape: the engine sizes each one to `picture_size` on its short edge.
    for index, encoded in enumerate(request.get("pictures", ())):
        path = str(MEMORY / f"picture-{index}.png")
        stills[path] = on_white(base64.b64decode(encoded))
        flags += ["--reference", path]
    if request.get("pictures"):
        flags += ["--reference-size", str(request["picture_size"])]
    # A LoRA trained on FL2VA, such as Remake, runs on that pack in the ref2va layout. Its makers
    # never ran it on the Ref2VA pack or on Flash, which drops blocks it writes.
    fl2va = request.get("transformer") == "fl2va"
    if fl2va and request.get("flash"):
        raise RuntimeError("H3 runs this LoRA on the base model, not on Flash.")
    source_sound = None
    if fl2va:
        request, source_sound = remake_request(media, request)
        flags += REMAKE_FLAGS
    # One load of the module serves the reading and the install: a second load makes new classes,
    # and the install would not know the clips and sounds of the first.
    references = (
        load_module(Path(__file__).with_name("references.py"), "_open_imagine_h3_references")
        if request.get("references")
        else None
    )
    canvas = (request["width"], request["height"]) if fl2va else None
    entries, paths = read_references(media, references, request, stills, canvas) if references else ([], {})
    for path in paths:
        flags += ["--reference", path]
    if entries:
        flags += ["--reference-size", str(request["picture_size"])]
    track = source_sound or (base64.b64decode(request["audio"]) if request.get("audio") else None)
    if track is not None:
        reason = drive_refusal(media, track, float(request.get("audio_start") or 0.0))
        if reason:
            emit({"event": "rejected", "reason": reason})
            raise DriveRefused(reason)
        flags += ["--audio-drive", TRACK]
        # The engine reads the track from this point, for the picture and for the delivered sound.
        if request.get("audio_start"):
            flags += ["--audio-drive-offset", repr(float(request["audio_start"]))]
    # A Remake keeps its source's sound as the drive. A source with no sound has none to keep, and
    # the clip stays silent rather than take a sound the model invents, as on CUDA.
    silent = request.get("include_audio") is False or (fl2va and source_sound is None)
    # A source clip: the engine extends it, or keeps its picture and makes its sound.
    clip = base64.b64decode(request["source"]) if request.get("source") else None
    if clip is not None and request.get("extend_frames"):
        flags += ["--extend-from", SOURCE, "--extend-frames", str(int(request["extend_frames"]))]
    elif clip is not None:
        flags += ["--video-to-audio", SOURCE]
    decoded = {}
    # Runtime adapters on the Q8 layers, in the order picked. The engine stacks them.
    for lora in request.get("loras", ()):
        flags += ["--lora", f"{lora['path']}:{lora['scale']}"]
    forwards = request.get("forwards", BASE_FORWARDS)
    pack = "h3-dit-q8" if fl2va or not entries else "h3-ref-dit-q8"
    if request.get("flash"):
        # Flash has one transformer for pictures and one for every other clip.
        pack = "h3-flash-ref-dit-q8" if request.get("pictures") or entries else "h3-flash-dit-q8"
        flags += load_module(Path(__file__).with_name("flash.py"), "_open_imagine_h3_flash").install(engine)
    if references:
        references.install(engine, entries, paths, fl2va)

    held = (
        set(stills) | set(paths) | ({TRACK} if track is not None else set()) | ({SOURCE} if clip is not None else set())
    )

    class MemoryPath(PosixPath):
        def is_file(self, *args, **kwargs):
            return str(self) in held or super().is_file(*args, **kwargs)

    def open_image(source, *args, **kwargs):
        if str(source) in stills:
            return stills[str(source)].copy()
        return read_image(source, *args, **kwargs)

    def read_audio(path, sample_rate=32000, start_seconds=0.0, duration_seconds=None):
        if clip is not None and str(path) == SOURCE:
            return media.decode_source_audio(clip, sample_rate)
        if track is None or str(path) != TRACK:
            raise RuntimeError("H3 reads only the audio track it was given.")
        # The engine reads the track from its start to its end. A clip uses its first seconds,
        # so a long track is not decoded whole.
        seconds = request["frames"] / 24 + 1
        if duration_seconds is not None:
            seconds = min(seconds, duration_seconds)
        if source_sound is not None:
            # A Remake drive is the source's own sound, so it starts at the source's first picture,
            # as the source's frames do. A sound that starts earlier would lead the lips.
            first = round(max(0.0, start_seconds) * sample_rate)
            return media.decode_source_audio(track, sample_rate)[:, first : first + round(seconds * sample_rate)]
        return media.decode_audio(track, sample_rate, start_seconds, seconds)

    original = engine.Recorder
    encoded = None
    streams = []
    sink = ProgressSink(emit, forwards)
    decoding_sound = False
    load_audio_vae = engine.load_compact_audio_vae
    decode_sound = engine.decode_audio

    def skips_sound():
        # Only the last window: the next window reads an earlier window's sound as its history.
        return silent and decoding_sound and sink.window == sink.windows - 1

    def load_compact_audio_vae(path, *args, **kwargs):
        return SkippedAudioVae() if skips_sound() else load_audio_vae(path, *args, **kwargs)

    def decode_audio(model, rows, audio_latents, frames):
        if isinstance(model, SkippedAudioVae):
            import numpy as np

            return np.zeros((2, round(frames / 24 * AUDIO_RATE)), dtype=np.float32)
        return decode_sound(model, rows, audio_latents, frames)

    class MemoryRecorder(original):
        unfit = False

        def flush(self):
            # The engine counts each LoRA's layers once it has applied them, before the denoise.
            # A LoRA that it applied in part, or not at all, still renders a plausible clip.
            # The phase that raised flushes once more on its way out, so report only once.
            accounting = self.data.get("lora_accounting")
            for index, adapter in enumerate(accounting["adapters"] if accounting and not self.unfit else ()):
                applied, unaccounted = int(adapter["applied"] or 0), int(adapter["unaccounted"])
                if not applied or unaccounted:
                    self.unfit = True
                    emit({"event": "lora_unfit", "index": index, "applied": applied, "unaccounted": unaccounted})
                    raise RuntimeError("H3 cannot apply all of a LoRA.")

        @contextlib.contextmanager
        def phase(self, name):
            nonlocal decoding_sound
            # The check above needs the engine's count. Without it, a LoRA goes unchecked, so stop.
            if name == "joint_denoise" and request.get("loras") and "lora_accounting" not in self.data:
                raise RuntimeError("H3 did not count the layers of the LoRAs.")
            decoding_sound = name.endswith("audio_vae_decode")
            try:
                with super().phase(name):
                    yield
            finally:
                decoding_sound = False
            item = self.data["phases"][-1]
            emit({"event": "phase", "phase": name, "seconds": item["seconds"], "peak_gib": item["peak_gib"]})

    def probe_media(path):
        if clip is None or str(path) != SOURCE:
            raise RuntimeError("H3 reads only the source clip it was given.")
        return media.probe_media(clip)

    def read_video_frames(path, width, height, fps=24.0, max_frames=None):
        if clip is None or str(path) != SOURCE:
            raise RuntimeError("H3 reads only the source clip it was given.")
        frames = media.decode_video(clip, width, height, fps, max_frames)
        decoded["frames"] = len(frames)
        return frames

    def save(_path, video, fps, audio, sample_rate, *, crf, **_options):
        nonlocal encoded, streams
        if "frames" in decoded:
            # An extension delivers the source, on the canvas at 24 fps, and then the new frames.
            # A 24 fps copy of a 29.97 fps source drops a fifth of its frames, so only the new
            # frames and their sound come from here; the source keeps its own frames and times.
            # The engine fades the source's sound into the new window over the last source
            # frame, at most one frame long, so the sound starts that frame earlier.
            skip, overlap = decoded["frames"], round(sample_rate / fps)
            width, height = request["width"], request["height"]
            fresh, tail = video[skip:], audio[:, round(skip / fps * sample_rate) - overlap :]
            encoded = media.extend_clip(clip, fresh, tail, sample_rate, width, height, crf=crf, overlap=overlap)
            frames = media.probe_media(clip)["frames"] + int(request["extend_frames"])
        else:
            encoded = media.encode_mp4(video, fps, None if silent else audio, sample_rate, crf=crf)
            frames = request["frames"]
        streams = media.inspect_mp4(encoded)
        picture = next(stream for stream in streams if stream["codec_type"] == "video")
        sound = next((stream for stream in streams if stream["codec_type"] == "audio"), None)
        expected_sound = None if silent else (AUDIO_RATE, 2)
        heard = None if sound is None else (int(sound["sample_rate"]), sound["channels"])
        if (
            picture["width"] != request["width"]
            or picture["height"] != request["height"]
            or int(picture["nb_read_packets"]) != frames
            or heard != expected_sound
        ):
            raise RuntimeError("H3 output does not match its requested geometry or soundtrack.")

    def mux(_source, audio, sample_rate, _output):
        # Video-to-audio: the source's own picture stream, untouched, with the sound H3 made.
        nonlocal encoded, streams
        encoded = media.mux_audio(clip, audio, sample_rate)
        streams = media.inspect_mp4(encoded)
        picture = next(stream for stream in streams if stream["codec_type"] == "video")
        sound = next((stream for stream in streams if stream["codec_type"] == "audio"), None)
        if int(picture["nb_read_packets"]) != media.probe_media(clip)["frames"] or sound is None:
            raise RuntimeError("H3 output does not keep the source picture or carry its new sound.")

    def count(_path):
        return next(int(stream["nb_read_packets"]) for stream in streams if stream["codec_type"] == "video")

    engine.Recorder = MemoryRecorder
    engine.save_mp4 = save
    engine.probe_video_frames = count
    engine.Path = MemoryPath
    engine.read_audio = read_audio
    engine.probe_media = probe_media
    engine.read_video_frames = read_video_frames
    engine.mux_audio_onto_video = mux
    engine.load_compact_audio_vae = load_compact_audio_vae
    engine.decode_audio = decode_audio
    previous_argv = sys.argv
    sys.argv = [
        "h3-studio-worker",
        "--dit",
        str(models / pack),
        "--compact-root",
        str(models / "ddalcu-q8"),
        "--text-config",
        str(models / "upstream-meta" / "FL2VA" / "text_encoder" / "config.json"),
        "--width",
        str(request["width"]),
        "--height",
        str(request["height"]),
        "--frames",
        str(request["frames"]),
        "--seed",
        str(request["seed"]),
        "--steps",
        # The engine counts sigma points, one more than the forwards.
        str(forwards + 1),
        "--wired-gb",
        "40",
        "--memory-gb",
        "48",
        "--metrics",
        os.devnull,
        "--output",
        os.devnull,
        *flags,
        "--",
        request["prompt"],
    ]
    Image.open = open_image  # ty: ignore[invalid-assignment]
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(io.StringIO()):
            code = engine.main()
        if code != 0 or encoded is None:
            raise RuntimeError("H3 did not finish a clip.")
        return encoded
    finally:
        sys.argv = previous_argv
        Image.open = read_image


def main():
    # Keep private data out of diagnostics, including native libraries that write to file descriptors.
    output = os.fdopen(os.dup(1), "wb", buffering=0)
    events = os.fdopen(os.dup(2), "w", buffering=1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)

    def emit(event):
        events.write(json.dumps(event) + "\n")

    try:
        engine_dir, models = map(Path, sys.argv[1:])
        # The engine is a checkout, not an installed package. Its script imports the package
        # beside it, and this is the directory that holds that package.
        sys.path.insert(0, str(engine_dir))
        pin = runpy.run_path(str(Path(__file__).with_name("runtime.py")))["ENGINE_COMMIT"]
        head = subprocess.run(
            ["git", "-C", str(engine_dir), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
        clean = subprocess.run(["git", "-C", str(engine_dir), "diff", "--quiet", "HEAD"], capture_output=True)
        if head.stdout.strip() != pin or clean.returncode:
            raise RuntimeError("The H3 engine must match its pinned source.")
        request = json.load(sys.stdin)
        engine = load_module(engine_dir / "scripts" / "generate_staged.py", "_open_imagine_h3_engine")
        output.write(render(engine, models, request, emit))
        return 0
    except BaseException as error:
        emit({"event": "error", "type": type(error).__name__})
        return 1
    finally:
        output.close()
        events.close()


if __name__ == "__main__":
    raise SystemExit(main())
