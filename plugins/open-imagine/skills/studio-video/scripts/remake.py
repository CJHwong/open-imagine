#!/usr/bin/env python3
"""Remake a finished film in parts: let the producer mark them, lay the new shots over the old film, and check the result.

    remake.py mark  FILM FOLDER [--lines LINES.json] [--ideas IDEAS.json]   a local page to mark parts. It gives back one text to paste
    remake.py lay   FILM PARTS.json OUT.mp4 [--only 18 25]       the old film with the new shots at their times. The sound is copied
    remake.py check FILM NEW.mp4 PARTS.json JOINS.jpg            frames, sound, untouched pictures, and both sides of every cut

LINES.json is what the narrator says, [[start, end, "words"], ...], and IDEAS.json has the same shape with your own suggestions.
PARTS.json is a list. Paths start at its folder, and times are seconds of the film:
    [{"clip": "../06-shots/desk/v002/clip.mp4", "from": 18.2, "to": 23.2, "in": 1.5, "speed": 0.87}]
`in` is where the clip starts, and `speed` 0.5 plays it at half speed. Everything outside the parts stays as it was.
`--only` builds those seconds of the film without sound, to look at one join. The whole film takes about half of its length.
Every time moves to the nearest frame. `check` ends with status 1 when a frame, the sound or an untouched picture differs.
Needs ffmpeg and Pillow.
"""

import argparse
import contextlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "assets" / "mark-film.html"
THUMB_EVERY = 2  # seconds between two small pictures on the timeline
SMALL = (480, 270)
SAME = 6.0  # mean difference of 255. Two passes through H.264 stayed below 2.5 in a film of eight minutes
SAMPLES = 80
MATRIX = {
    "bt470bg": "bt601",
    "smpte170m": "smpte170m",
    "bt709": "bt709",
}  # what ffprobe says, and how the scale filter names it
ACROSS = 3  # pairs in one row of the sheet of cuts


def output(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def facts(film):
    """Size, frame rate, number of frames and colour tags of the picture."""
    fields = "width,height,r_frame_rate,nb_read_packets,color_space,color_primaries,color_transfer,color_range"
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-count_packets",
        "-show_entries",
        f"stream={fields}",
        "-of",
        "json",
        str(film),
    ]
    stream = json.loads(output(*command))["streams"][0]
    # A film in full range has to stay there: a detour through the short range makes every picture paler.
    pixels = "yuvj420p" if stream.get("color_range") == "pc" else "yuv420p"
    return stream | {
        "rate": Fraction(stream["r_frame_rate"]),
        "frames": int(stream["nb_read_packets"]),
        "pixels": pixels,
    }


def read_parts(path, film):
    """The parts in frames of the film, in order. A gap in the plan is fine, an overlap is not."""
    parts = []
    for part in json.loads(path.read_text()):
        first, last = (round(part[key] * film["rate"]) for key in ("from", "to"))
        parts.append(part | {"clip": path.parent / part["clip"], "first": first, "last": last})
    parts.sort(key=lambda part: part["first"])
    end = 0
    for part in parts:
        if not end <= part["first"] < part["last"] <= film["frames"]:
            raise SystemExit(f"{part['from']} to {part['to']} overlaps another part or leaves the film")
        end = part["last"]
    return parts


def frames_of(film, filters, size, pixels, start=0.0):
    """Decoded frames, one after the other, in this colour format."""
    command = ["ffmpeg", "-v", "error", "-ss", f"{start:.5f}", "-i", str(film), "-map", "0:v:0", *filters]
    command += ["-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", pixels, "-"]
    count = size[0] * size[1] * 3 // (1 if pixels == "rgb24" else 2)
    finished = False
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        try:
            while len(frame := process.stdout.read(count)) == count:
                yield frame
            finished = True
        finally:
            process.stdout.close() if finished else process.kill()
    if process.returncode:
        raise SystemExit(f"ffmpeg could not read {film}")


def clip_frames(part, film):
    """The frames of one new shot, scaled to cover the picture of the film."""
    width, height = film["width"], film["height"]
    fill = f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos"
    fill += f":out_color_matrix={MATRIX[film['color_space']]}" if film.get("color_space") in MATRIX else ""
    fill += f",crop={width}:{height}"
    filters = ["-vf", f"setpts=(PTS-STARTPTS)/{part.get('speed', 1)},fps={film['rate']},{fill}"]
    filters += ["-frames:v", str(part["last"] - part["first"])]
    return frames_of(part["clip"], filters, (width, height), film["pixels"], part.get("in", 0))


def new_frames(part, film):
    """All frames of one new shot, or a clear stop when the clip is too short."""
    needed, given = part["last"] - part["first"], 0
    for frame in clip_frames(part, film):
        given += 1
        yield frame
    if given < needed:
        raise SystemExit(f"{part['clip']} ends {float((needed - given) / film['rate']):.2f} s before {part['to']}")


def film_frames(source, parts, film, first, last):
    """The frames of the new film from one frame to another. The old film keeps running below the new shots."""
    start = max(float((first - Fraction(1, 2)) / film["rate"]), 0)
    old = frames_of(source, ["-frames:v", str(last - first)], (film["width"], film["height"]), film["pixels"], start)
    waiting = [part for part in parts if part["last"] > first]
    number = first
    for frame in old:
        while waiting and waiting[0]["last"] <= number:
            waiting.pop(0)
        part = waiting[0] if waiting and waiting[0]["first"] <= number else None
        if part and "shot" not in part:
            part["shot"] = new_frames(part, film)
            for _ in range(number - part["first"]):  # the asked seconds begin inside this shot
                next(part["shot"])
        yield next(part["shot"]) if part else frame
        number += 1


def lay(source, parts_path, out, only=None):
    film = facts(source)
    parts = read_parts(parts_path, film)
    first, last = (
        (min(round(second * film["rate"]), film["frames"]) for second in only) if only else (0, film["frames"])
    )
    sound = [] if only else ["-i", str(source), "-map", "0:v", "-map", "1:a?", "-c:a", "copy"]
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        film["pixels"],
        "-s",
        f"{film['width']}x{film['height']}",
    ]
    command += ["-r", str(film["rate"]), "-i", "-", *sound]
    command += [
        "-c:v",
        "libx264",
        "-crf",
        "14",
        "-preset",
        "veryfast" if only else "medium",
        "-pix_fmt",
        film["pixels"],
        "-movflags",
        "+faststart",
    ]
    tags = {
        "-colorspace": "color_space",
        "-color_primaries": "color_primaries",
        "-color_trc": "color_transfer",
        "-color_range": "color_range",
    }
    for option, key in tags.items():
        command += [option, film[key]] if film.get(key, "unknown") != "unknown" else []
    writer = subprocess.Popen([*command, str(out)], stdin=subprocess.PIPE)
    try:
        for frame in film_frames(source, parts, film, first, last):
            writer.stdin.write(frame)
    except BaseException:
        writer.kill()
        writer.communicate()
        out.unlink(missing_ok=True)  # half a film looks like a finished one
        raise
    writer.stdin.close()
    if writer.wait():
        raise SystemExit("ffmpeg could not write the film")
    covered = [max(min(part["last"], last) - max(part["first"], first), 0) for part in parts]
    print(
        f"{out}: {sum(map(bool, covered))} new shots, {float(sum(covered) / film['rate']):.1f} of {float((last - first) / film['rate']):.1f} s"
    )


def pictures(film, numbers):
    """Small pictures of the frames with these numbers."""
    from PIL import Image

    wanted = set(numbers)
    if not wanted:
        return {}
    filters = ["-vf", f"scale={SMALL[0]}:{SMALL[1]}:flags=area", "-frames:v", str(max(wanted) + 1)]
    frames = enumerate(frames_of(film, filters, SMALL, "rgb24"))
    return {number: Image.frombytes("RGB", SMALL, frame) for number, frame in frames if number in wanted}


def sound_of(film):
    """The MD5 of the sound as it is stored, or nothing for a silent film."""
    streams = output(
        "ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(film)
    )
    return (
        output("ffmpeg", "-v", "error", "-i", str(film), "-map", "0:a", "-c", "copy", "-f", "md5", "-")
        if streams
        else ""
    )


def untouched(parts, count):
    """Frames spread over everything that no part covers."""
    free = [number for number in range(count) if not any(part["first"] <= number < part["last"] for part in parts)]
    return free[:: max(1, len(free) // SAMPLES)]


def difference(before, after):
    from PIL import ImageChops, ImageStat

    return sum(ImageStat.Stat(ImageChops.difference(before, after)).mean) / 3


def draw_joins(cuts, shown, rate, out):
    """The last frame before and the first frame after every cut, side by side."""
    from PIL import Image, ImageDraw

    width, height = SMALL[0] // 2, SMALL[1] // 2
    sheet = Image.new("RGB", (ACROSS * (2 * width + 12), (len(cuts) + ACROSS - 1) // ACROSS * (height + 26)), "white")
    draw = ImageDraw.Draw(sheet)
    for place, cut in enumerate(cuts):
        left, top = place % ACROSS * (2 * width + 12), place // ACROSS * (height + 26)
        draw.text((left + 4, top + 5), f"cut at {float(cut / rate):.2f} s", fill="black")
        for side, number in enumerate((cut - 1, cut)):
            sheet.paste(shown[number].resize((width, height)), (left + side * width, top + 22))
    sheet.save(out, quality=92)


def check(source, new, parts_path, joins):
    old_facts, new_facts = facts(source), facts(new)
    parts = read_parts(parts_path, old_facts)
    count = min(old_facts["frames"], new_facts["frames"])
    pages = untouched(parts, count)
    cuts = sorted({number for part in parts for number in (part["first"], part["last"]) if 0 < number < count})
    jobs = ((source, pages), (new, pages + [number + side for number in cuts for side in (-1, 0)]))
    with ThreadPoolExecutor(2) as pool:
        before, after = pool.map(lambda job: pictures(*job), jobs)
    same_sound = sound_of(source) == sound_of(new)
    worst = max(((difference(before[number], after[number]), number) for number in pages), default=(0.0, 0))
    draw_joins(cuts, after, old_facts["rate"], joins) if cuts else None
    results = {
        f"frames: {old_facts['frames']} before, {new_facts['frames']} after": old_facts["frames"]
        == new_facts["frames"],
        "sound: the same stream" if same_sound else "sound: another stream": same_sound,
        f"untouched: {len(pages)} frames, largest difference {worst[0]:.2f} at {float(worst[1] / old_facts['rate']):.2f} s": worst[
            0
        ]
        <= SAME,
    }
    for line, good in results.items():
        print("ok  " if good else "BAD ", line)
    print(f"Look at {joins}: {len(cuts)} cuts. This check does not see the film in motion.")
    return all(results.values())


def mark(source, folder, lines, ideas):
    """A page with a small copy of the film. The producer marks parts there and copies one text back."""
    film = facts(source)
    seconds = float(film["frames"] / film["rate"])
    (folder / "thumbs").mkdir(parents=True, exist_ok=True)
    small = [
        "-vf",
        "scale=-2:720",
        "-c:v",
        "libx264",
        "-crf",
        "24",
        "-g",
        "12",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
    ]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), *small, str(folder / "film.mp4")], check=True)
    thumbs = ["-vf", f"fps=1/{THUMB_EVERY},scale=164:-2", "-q:v", "4", str(folder / "thumbs" / "%04d.jpg")]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), *thumbs], check=True)
    data = {
        "film": str(source),
        "duration": seconds,
        "rate": float(film["rate"]),
        "every": THUMB_EVERY,
        "lines": lines,
        "ideas": ideas,
    }
    data["thumbs"] = len(list((folder / "thumbs").glob("*.jpg")))
    text = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (folder / "index.html").write_text(PAGE.read_text().replace("/*DATA*/null", text))
    print(f"Open {folder / 'index.html'}. {len(ideas)} suggestions, {len(lines)} lines of narration.")


def rows(path):
    return json.loads(path.read_text()) if path else []


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    page = steps.add_parser("mark")
    page.add_argument("film", type=Path)
    page.add_argument("folder", type=Path)
    page.add_argument("--lines", type=Path)
    page.add_argument("--ideas", type=Path)
    new = steps.add_parser("lay")
    old = steps.add_parser("check")
    new.add_argument("--only", type=float, nargs=2, metavar=("FROM", "TO"))
    for step, names in ((new, ("film", "parts", "out")), (old, ("film", "new", "parts", "joins"))):
        for name in names:
            step.add_argument(name, type=Path)
    options = parser.parse_args(arguments)
    if options.step == "mark":
        mark(options.film.resolve(), options.folder, rows(options.lines), rows(options.ideas))
    elif options.step == "lay":
        lay(options.film, options.parts, options.out, options.only)
    else:
        return 0 if check(options.film, options.new, options.parts, options.joins) else 1
    return 0


if __name__ == "__main__":
    with contextlib.suppress(BrokenPipeError):
        sys.exit(main())
