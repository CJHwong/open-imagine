#!/usr/bin/env python3
"""Cut stills, clips and page recordings to the beats of one song.

usage: uv run --with librosa python beat_cut.py beats song.wav beats.json
       python beat_cut.py plan   edit.json
       python beat_cut.py render edit.json film.mp4

edit.json (paths are relative to it):
  {"size": [1920, 1080], "fps": 24, "music": "song.wav", "beats": "beats.json", "fade": 3,
   "shots": [{"page": "recording", "start": 0, "stop": "typed", "until": 2.6},
             {"still": "bird.png", "from": [0.5, 0.5, 1], "to": [0.5, 0.45, 0.8], "until": 7.7},
             {"clip": "flight.mp4", "start": 0.2, "until": 12.4}],
   "voices": [{"file": "line.wav", "at": 5, "duck": 0.3}]}

"until" is the wanted end of a shot in seconds. It moves to the nearest beat, and `plan` prints
how far. "from" and "to" are a centre (x, y) and a width, as shares of the picture. A page shot
plays its span faster or slower to fill the shot; "start" and "stop" take seconds or a mark.
Any shot can carry "overlay": a PNG of the frame size with clear parts, for words set in a layout tool.
"""

import argparse
import json
import subprocess
import tempfile
from bisect import bisect_right
from pathlib import Path

from PIL import Image

KINDS = ("still", "clip", "page")
RAMP = 0.3  # seconds the music takes to go down and come back
LIMIT = 0.7  # -3 dB, because the encoder adds up to 1.5 dB


def timed(edit, beats):
    """Give each shot a begin and an end that lie on beats."""
    begin, shots = 0.0, []
    for number, shot in enumerate(edit["shots"], 1):
        if sum(kind in shot for kind in KINDS) != 1:
            raise ValueError(f"shot {number} needs exactly one of {', '.join(KINDS)}")
        end = min(beats, key=lambda beat: abs(beat - shot["until"]))
        if end <= begin:
            raise ValueError(f"shot {number} ends on the beat where it begins ({end} s): make it longer")
        shots.append({**shot, "begin": begin, "end": end})
        begin = end
    return shots


def window(size, view):
    """The crop box of a view in pixels. It keeps the shape and stays inside the picture."""
    width, height = size
    x, y, share = view
    wide, high = width * share, height * share
    left = min(max(0, x * width - wide / 2), width - wide)
    top = min(max(0, y * height - high / 2), height - high)
    return left, top, left + wide, top + high


def fitted(picture, size):
    """Fill the frame from the middle of the picture, without a stretch."""
    share = min(picture.width / size[0], picture.height / size[1])
    wide, high = size[0] * share, size[1] * share
    left, top = (picture.width - wide) / 2, (picture.height - high) / 2
    return picture.convert("RGB").resize(size, Image.Resampling.LANCZOS, box=(left, top, left + wide, top + high))


def moved(picture, shot, share):
    """The camera move of a shot at one moment. Sub-pixel, so a slow move does not shake."""
    if "from" not in shot and "to" not in shot:
        return picture
    start, stop = shot.get("from", [0.5, 0.5, 1]), shot.get("to", [0.5, 0.5, 1])
    share = share * share * (3 - 2 * share)
    view = [a + (b - a) * share for a, b in zip(start, stop, strict=True)]
    return picture.resize(picture.size, Image.Resampling.BICUBIC, box=window(picture.size, view))


def frames_of_clip(path, shot, fps, size, folder):
    """Decode only the part that the shot shows."""
    width, height = size
    scale = f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}"
    span = ["-ss", str(shot.get("start", 0)), "-t", str(shot["end"] - shot["begin"] + 1 / fps)]
    command = ["ffmpeg", "-v", "error", *span, "-i", str(path), "-vf", scale, "-q:v", "2", str(folder / "%05d.jpg")]
    subprocess.run(command, check=True)
    files = sorted(folder.glob("*.jpg"))
    needed = round((shot["end"] - shot["begin"]) * fps)
    if len(files) < needed:
        raise ValueError(f"{path.name} is too short: the shot needs {needed} frames and the clip gives {len(files)}")
    return files


def source(shot, number, edit, root, scratch):
    """Return a function that gives the picture of a shot at a share (0 to 1) of its length."""
    size = tuple(edit["size"])
    if "still" in shot:
        with Image.open(root / shot["still"]) as picture:
            still = fitted(picture, size)
        return lambda share: still
    if "clip" in shot:
        folder = scratch / f"clip-{number}"
        folder.mkdir()
        files = frames_of_clip(root / shot["clip"], shot, edit["fps"], size, folder)
        count = round((shot["end"] - shot["begin"]) * edit["fps"])
        return lambda share: Image.open(files[min(count - 1, round(share * count))]).convert("RGB")
    folder = root / shot["page"]
    recording = json.loads((folder / "times.json").read_text(encoding="utf-8"))
    start, stop = (
        recording["marks"][value] if isinstance(value, str) else value
        for value in (shot.get("start", 0), shot.get("stop", recording["times"][-1]))
    )

    def page(share):
        index = max(0, bisect_right(recording["times"], start + (stop - start) * share) - 1)
        with Image.open(folder / f"{index:05}.jpg") as picture:
            return fitted(picture, size)

    return page


def sound(edit, root, length):
    """ffmpeg inputs and a filter: the song, lower under each voice, faded at the end."""
    inputs, chain, mixed = ["-i", str(root / edit["music"])], [], ["[song]"]
    level = "1"
    for number, voice in enumerate(edit.get("voices", []), 1):
        path = root / voice["file"]
        seconds = float(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
            )
        )
        start, stop = voice["at"] - RAMP, voice["at"] + seconds + RAMP
        depth = 1 - voice.get("duck", 0.3)
        level += f"*(1-{depth:.3f}*clip(min(t-{start:.3f},{stop:.3f}-t)/{RAMP},0,1))"
        inputs += ["-i", str(path)]
        chain.append(f"[{number + 1}:a]aresample=48000,adelay={round(voice['at'] * 1000)}:all=1[voice{number}]")
        mixed.append(f"[voice{number}]")
    fade = edit.get("fade", 3)
    chain.insert(
        0,
        f"[1:a]aresample=48000,atrim=0:{length},volume='{level}':eval=frame,afade=t=out:st={length - fade}:d={fade}[song]",
    )
    # The limiter raises the level by itself unless level=disabled. The high rate shows it the peaks between samples.
    chain.append(
        f"{''.join(mixed)}amix=inputs={len(mixed)}:normalize=0,aresample=192000,alimiter=limit={LIMIT}:level=disabled,aresample=48000,apad=whole_dur={length}[mix]"
    )
    return inputs, ";".join(chain)


def render(edit, root, out):
    beats = json.loads((root / edit["beats"]).read_text(encoding="utf-8"))["beats"]
    shots = timed(edit, beats)
    width, height = edit["size"]
    fps, length = edit["fps"], shots[-1]["end"]
    inputs, chain = sound(edit, root, length)
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}"]
    command += ["-r", str(fps), "-i", "-", *inputs, "-filter_complex", chain, "-map", "0:v", "-map", "[mix]"]
    command += ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    command += ["-b:a", "256k", "-movflags", "+faststart", "-t", str(length), str(out)]
    with tempfile.TemporaryDirectory() as scratch:
        pictures = [source(shot, number, edit, root, Path(scratch)) for number, shot in enumerate(shots, 1)]
        overlays = [Image.open(root / shot["overlay"]).convert("RGBA") if "overlay" in shot else None for shot in shots]
        writer = subprocess.Popen(command, stdin=subprocess.PIPE)
        assert writer.stdin
        for frame in range(round(length * fps)):
            index = min(len(shots) - 1, bisect_right([shot["end"] for shot in shots], frame / fps))
            shot = shots[index]
            share = (frame / fps - shot["begin"]) / (shot["end"] - shot["begin"])
            picture = moved(pictures[index](share), shot, share)
            if words := overlays[index]:
                picture = picture.copy()
                picture.paste(words, (0, 0), words)
            writer.stdin.write(picture.tobytes())
        writer.stdin.close()
        if writer.wait():
            raise RuntimeError("ffmpeg could not write the film")
    return shots


def measure(song):
    """Beats and bars of a song. The bar starts on the beat of four that hits hardest."""
    import librosa  # ty: ignore[unresolved-import]

    samples, rate = librosa.load(song, sr=22050)
    _, beats = librosa.beat.beat_track(y=samples, sr=rate, units="time")
    hits = librosa.onset.onset_strength(y=samples, sr=rate)
    strength = [float(hits[min(len(hits) - 1, librosa.time_to_frames(beat, sr=rate))]) for beat in beats]
    first = max(range(4), key=lambda offset: sum(strength[offset::4]))
    beats = [round(float(beat), 3) for beat in beats]
    return {"beats": beats, "bars": beats[first::4]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, second in (("beats", "out"), ("plan", None), ("render", "out")):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        if second:
            command.add_argument(second, type=Path)
    options = parser.parse_args()
    if options.command == "beats":
        found = measure(options.source)
        options.out.write_text(json.dumps(found), encoding="utf-8")
        print(f"{len(found['beats'])} beats, {len(found['bars'])} bars")
        return
    root = options.source.resolve().parent
    edit = json.loads(options.source.read_text(encoding="utf-8"))
    if options.command == "render":
        shots = render(edit, root, options.out)
    else:
        shots = timed(edit, json.loads((root / edit["beats"]).read_text(encoding="utf-8"))["beats"])
    for number, shot in enumerate(shots, 1):
        name = next(shot[kind] for kind in KINDS if kind in shot)
        print(
            f"{number:>2}  {shot['begin']:7.3f} to {shot['end']:7.3f}  moved {shot['end'] - shot['until']:+.3f}  {name}"
        )


if __name__ == "__main__":
    main()
