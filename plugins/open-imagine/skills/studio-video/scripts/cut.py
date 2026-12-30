#!/usr/bin/env python3
"""Play 07-edit/edit.json into one MP4, the way the film editor plays it: joins, framing, colour, titles and sound.

    cut.py film PROJECT OUT.mp4 [--size 1920x1080] [--grain 5] [--loudness -14]
    cut.py card OUT.png "Large line" ["Small line"] [--size 1920x1080] [--place middle]

A shot without a clip shows its start_picture, so a film can be watched as stills before anything is filmed.
`film` adds two finishing steps the editor does not show: a fine grain, and the loudness that platforms play at.
`card` draws a title in a serif face on a clear picture. Give its path to a title as `image`.
Needs Pillow, ffmpeg and ffprobe.
"""

import argparse
import json
import math
import subprocess
import tempfile
from array import array
from functools import cache
from operator import mul
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FPS, RATE = 24, 48000
WARM, COOL, MOST_WARMTH = (255, 138, 20), (20, 120, 255), 0.5
CLICK, DIP, INTO, AFTER = (
    0.008,
    0.3,
    0.25,
    0.4,
)  # a cut without a click; how far music goes down under speech, and how fast
SIZES = {"small": 0.045, "medium": 0.075, "large": 0.12}
PLACES = {"top": 0.16, "middle": 0.5, "bottom": 0.9}
ABOVE_THE_BUTTONS = 0.76  # in a tall frame: a phone app writes its own words over the lowest fifth
PEAK = 0.82  # -1.7 dB, because the encoder adds a little
# Where the loud moments of each kind of sound sit in a film (dB), its highest peak, and how much of it counts as loud:
# an effect is judged by its one tap, a song by its body. The film editor sets a volume by the same numbers.
USUAL = {
    "effect": (-20, 0.35, 0.02),
    "dialogue": (-15, 0.7, 0.2),
    "music": (-21, 0.7, 0.2),
    "ambience": (-34, 0.35, 0.2),
}
MOST_LIFT, SILENT, WINDOW = 30, -75, 0.1
SANS = (
    "/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/*/NotoSansCJK*",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
SERIF = (
    str(Path.home() / "Library/Fonts/NotoSerifCJK*"),
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    *SANS,
)
FACES = {
    ("PingFang TC", "Semibold"),
    ("Songti TC", "Bold"),
    ("Noto Sans CJK TC", "Bold"),
    ("Noto Serif CJK TC", "Regular"),
}


def nearest(number):
    """Round a half up, as the editor does. Python's own round goes to the even number."""
    return math.floor(number + 0.5)


# ---- the rules of the timeline


def end(shot):
    return shot["start"] + shot["duration"]


def join_of(shots, index):
    """How a shot comes in: its length, and the shot a dissolve comes out of. None is a plain cut."""
    shot = shots[index]
    join, before = shot.get("join") or {}, shots[index - 1] if index else None
    if join.get("kind", "cut") == "cut":
        return None
    seconds = min(join.get("seconds", 0.5), shot["duration"])
    if join["kind"] == "black":
        return seconds, None
    touches = before and before.get("clip") and abs(end(before) - shot["start"]) < 1.5 / FPS
    return (seconds, before) if touches else None


def overlap(shots, index):
    """How long a shot goes on under the dissolve of the next one."""
    join = join_of(shots, index + 1) if index + 1 < len(shots) else None
    return join[0] if join and join[1] else 0


def strength(shots, index, time):
    """How much of a shot shows at a time, between 0 and 1."""
    shot, join = shots[index], join_of(shots, index)
    rise = (time - shot["start"] + 1 / FPS) / join[0] if join else 1
    fall = (end(shot) - time) / shot["fade_out"] if shot.get("fade_out") else 1
    return max(0.0, min(1.0, rise, fall))


def length_of(edit):
    ends = [end(shot) for shot in edit["shots"]] + [title["end"] for title in titles_of(edit)]
    return max(ends, default=0)


def titles_of(edit):
    return [
        *edit.get("titles", []),
        *({**one, "size": "small", "place": "bottom"} for one in edit.get("subtitles", [])),
    ]


# ---- the pictures


def frames(path, wanted):
    """The frames of a clip by number, at the speed of the film: a phone that made 30 in a second gives 24 of them. After
    its last frame a clip holds still."""
    width, height = size_of(path)
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(path),
        "-fps_mode",
        "passthrough",
        "-vf",
        f"fps={FPS},scale=in_color_matrix=bt709:out_range=pc",
    ]
    command += ["-frames:v", str(max(wanted) + 1), "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    reader = subprocess.Popen(command, stdout=subprocess.PIPE)
    try:
        number, picture = -1, None
        for want in wanted:
            while number < want:
                data = reader.stdout.read(width * height * 3)
                if len(data) < width * height * 3:
                    break
                number, picture = number + 1, Image.frombytes("RGB", (width, height), data)
            if picture is None:
                raise ValueError(f"{path} holds no pictures")
            yield picture
    finally:
        reader.stdout.close()
        reader.terminate()
        reader.wait()


@cache
def size_of(path):
    facts = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "csv=p=0",
        str(path),
    ]
    return tuple(int(side) for side in subprocess.check_output(facts, text=True).strip().split(",")[:2])


def framed(picture, framing, share, size):
    """The part of the picture on show at `share` of the shot. The crop is sub-pixel, so a slow push does not shake."""
    zoom = framing.get("zoom", 1)
    now = zoom + (framing.get("end_zoom", zoom) - zoom) * share
    scale = max(size[0] / picture.width, size[1] / picture.height) * now
    wide, high = min(picture.width, size[0] / scale), min(picture.height, size[1] / scale)
    left = (picture.width - wide) / 2 + framing.get("x", 0) * (now - 1) / 2 * wide
    top = (picture.height - high) / 2 + framing.get("y", 0) * (now - 1) / 2 * high
    left, top = max(0, min(picture.width - wide, left)), max(0, min(picture.height - high, top))
    if (wide, high) == picture.size == size:
        return picture
    return picture.resize(size, Image.Resampling.LANCZOS, box=(left, top, left + wide, top + high))


def clamp(value):
    return max(0.0, min(1.0, value))


def tinted(under, over, strong):
    """The soft light of the web: `over` colours `under` and leaves black and white alone."""
    if over <= 0.5:
        mixed = under - (1 - 2 * over) * under * (1 - under)
    else:
        lit = ((16 * under - 12) * under + 4) * under if under <= 0.25 else math.sqrt(under)
        mixed = under + (2 * over - 1) * (lit - under)
    return under + (mixed - under) * strong


@cache
def colours(light, contrast, colour, warmth):
    """One table for the whole look of a shot, or None for a plain one."""
    if not (light or contrast or colour or warmth):
        return None
    tone = [part / 255 for part in (WARM if warmth > 0 else COOL)]

    def changed(*pixel):
        pixel = [clamp((clamp(part * (1 + light / 2)) - 0.5) * (1 + contrast / 2) + 0.5) for part in pixel]
        grey = 0.213 * pixel[0] + 0.715 * pixel[1] + 0.072 * pixel[2]
        pixel = [clamp(grey + (part - grey) * (1 + colour)) for part in pixel]
        return tuple(tinted(part, over, abs(warmth) * MOST_WARMTH) for part, over in zip(pixel, tone, strict=True))

    return ImageFilter.Color3DLUT.generate(33, changed)


def source_of(shot, starts):
    return shot.get("clip") or starts.get(shot["id"])


def dressed(root, source, shot, size, count):
    """`count` pictures of one shot, framed and coloured."""
    look = shot.get("look") or {}
    table = colours(*(look.get(name, 0) for name in ("light", "contrast", "colour", "warmth")))
    if shot.get("clip"):
        first, speed = (shot.get("clip_in") or 0) * FPS, shot.get("speed") or 1
        plain = frames(root / source, [nearest(first + step * speed) for step in range(count)])
    else:
        still = Image.open(root / source).convert("RGB")
        plain = (still for _ in range(count))
    for step, picture in enumerate(plain):
        picture = framed(picture, shot.get("framing") or {}, min(1, step / FPS / shot["duration"]), size)
        yield picture.filter(table) if table else picture


def played(root, edit, starts, size):
    """Every frame of the film without its titles."""
    shots, black, at, tail = edit["shots"], Image.new("RGB", size), 0, iter(())
    for index, shot in enumerate(shots):
        first, last = nearest(shot["start"] * FPS), nearest(end(shot) * FPS)
        yield from (black for _ in range(at, first))
        source = source_of(shot, starts)
        count = last - first + nearest(overlap(shots, index) * FPS)
        now = dressed(root, source, shot, size, count) if source else (black for _ in range(count))
        for frame in range(first, last):
            picture, share = next(now), strength(shots, index, frame / FPS)
            under = next(tail, black)
            yield picture if share >= 1 else Image.blend(under, picture, share)
        tail, at = now, last
    yield from (black for _ in range(at, nearest(length_of(edit) * FPS)))


# ---- titles


@cache
def face(faces, high):
    """The first of these fonts that this machine has, in its Traditional Chinese cut."""
    for pattern in faces:
        for path in sorted(Path("/").glob(pattern.lstrip("/"))):
            return cut_of(path, high)
    return ImageFont.load_default(high)


def cut_of(path, high):
    for index in range(40 if path.suffix == ".ttc" else 1):
        try:
            font = ImageFont.truetype(str(path), high, index=index)
        except OSError:
            break
        if font.getname() in FACES:
            return font
    return ImageFont.truetype(str(path), high)


def level_of(place, frame):
    """How far down the frame a title or a subtitle stands."""
    wide, tall = frame
    return tall * (ABOVE_THE_BUTTONS if place == "bottom" and tall > wide else PLACES[place])


@cache
def lettering(text, size, place, frame):
    """White words with a soft shadow, on a clear picture of the frame's size."""
    wide = frame[0]
    high = SIZES[size] * min(frame) * 1.2
    font, words = face(SANS, nearest(high)), text.split("\n")
    longest = max(font.getlength(line) for line in words)
    if longest > wide * 0.92:
        high *= wide * 0.92 / longest
        font = face(SANS, nearest(high))
    shape = Image.new("L", frame)
    pen = ImageDraw.Draw(shape)
    for number, line in enumerate(words):
        pen.text(
            (wide / 2, level_of(place, frame) + (number - (len(words) - 1) / 2) * high * 1.2),
            line,
            font=font,
            fill=255,
            anchor="mm",
        )
    shadow = shape.filter(ImageFilter.GaussianBlur(high * 0.15)).point(lambda level: level * 0.63)
    whole = Image.merge("RGBA", (*(Image.new("L", frame),) * 3, shadow))
    whole.paste((255, 255, 255, 255), mask=shape)
    return whole


@cache
def drawn(path, frame):
    with Image.open(path) as picture:
        return picture.convert("RGBA").resize(frame, Image.Resampling.LANCZOS)


def with_titles(root, edit, picture, time):
    for title in titles_of(edit):
        if not title["start"] <= time < title["end"]:
            continue
        rise = title.get("fade", 0.25)
        fade = clamp(min((time - title["start"]) / rise + 0.04, (title["end"] - time) / rise))
        if title.get("image"):
            words = drawn(root / title["image"], picture.size)
        else:
            words = lettering(
                title.get("text", ""), title.get("size", "medium"), title.get("place", "middle"), picture.size
            )
        picture = picture.copy()
        picture.paste(words, mask=words.getchannel("A").point(lambda level, fade=fade: level * fade))
    return picture


# ---- the sound


@cache
def heard(path):
    """How long the sound of a file is, or 0 when it has none."""
    facts = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=duration:format=duration",
        "-of",
        "json",
        str(path),
    ]
    told = json.loads(subprocess.check_output(facts, text=True))
    if not told.get("streams"):
        return 0.0
    return float(told["streams"][0].get("duration") or told["format"]["duration"])


def from_decibels(level):
    return 10 ** (level / 20)


def usual_gain(path, kind, start=0.0, seconds=None):
    """The gain that brings a sound to where its kind usually sits. A video model makes one tap at -12 dB, the next at -50."""
    if not heard(path):
        return 1
    part = ["-ss", f"{start:.4f}", *(["-t", f"{seconds:.4f}"] if seconds else [])]
    plain = ["-map", "0:a:0", "-af", "pan=mono|c0=c0", "-ar", str(RATE), "-f", "f32le", "-"]
    data = array("f", subprocess.check_output(["ffmpeg", "-v", "error", *part, "-i", str(path), *plain]))
    hop, (place, highest, share) = nearest(RATE * WINDOW), USUAL[kind]
    parts = (data[at : at + hop] for at in range(0, len(data) - hop + 1, hop))
    loud = sorted((math.sqrt(sum(map(mul, one, one)) / hop) for one in parts), reverse=True)
    top = loud[int(len(loud) * share)] if loud else 0
    if top < from_decibels(SILENT):
        return 1
    peak = max(max(data), -min(data))
    return round(min(from_decibels(place) / top, from_decibels(MOST_LIFT), highest / peak), 3)


def lines_of(root, edit, data):
    """Every recorded line and the moment it is spoken."""
    spoken = {shot["id"]: [line for line in shot.get("dialogue") or [] if line.get("audio")] for shot in data["shots"]}
    for segment in edit["shots"]:
        low, speed = segment.get("clip_in") or 0, segment.get("speed") or 1
        for line in spoken.get(segment["id"], []):
            if low <= line.get("at", 0) + 1e-3 and line.get("at", 0) < low + segment["duration"] * speed:
                yield line, segment["start"] + (line.get("at", 0) - low) / speed, heard(root / line["audio"])


def speech(root, edit, data):
    """When somebody speaks: the lines of the shots, and every voice that is placed like a sound."""
    talk = [(start, start + seconds) for _, start, seconds in lines_of(root, edit, data)]
    for one in (one for one in edit.get("sounds", []) if one.get("speech")):
        left = heard(root / one["path"]) - (one.get("from") or 0)
        talk.append((one["at"], one["at"] + min(one.get("duration") or math.inf, left)))
    return talk


def voices(root, edit, data):
    """Every sound of the film: where it starts, which part of the file plays, and how loud."""
    shots = edit["shots"]
    for index, shot in enumerate(shots):
        if shot.get("clip"):
            join, over = join_of(shots, index), overlap(shots, index)
            facts = {
                "path": shot["clip"],
                "at": shot["start"],
                "from": shot.get("clip_in") or 0,
                "duration": shot["duration"] + over,
            }
            fades = {"fade_in": join[0] if join else 0, "fade_out": over or shot.get("fade_out")}
            yield {**facts, **fades, "speed": shot.get("speed") or 1, "gain": shot.get("gain", 1)}
    for line, start, seconds in lines_of(root, edit, data):
        if not line.get("in_clip"):
            yield {"path": line["audio"], "at": start, "duration": seconds, "gain": line.get("gain", 1)}
    yield from edit.get("sounds", [])


def chain(number, voice, long, total, talk):
    """The ffmpeg words for one sound: its part of the file, its fades, its level, its place."""
    speed, start = voice.get("speed", 1), voice.get("from") or 0
    seconds = min(voice.get("duration") or math.inf, (long - start) / speed, total - voice["at"])
    if seconds <= 0 or not voice.get("gain", 1):
        return None
    rise, fall = max(CLICK, voice.get("fade_in") or 0), max(CLICK, voice.get("fade_out") or 0)
    steps = [
        f"[{number}:a]atrim=start={start:.4f}:duration={seconds * speed:.4f}",
        "asetpts=PTS-STARTPTS",
        f"aresample={RATE}",
    ]
    steps += ["aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if speed != 1:
        steps += [f"asetrate={RATE * speed:.0f}", f"aresample={RATE}"]
    steps += [
        f"afade=t=in:d={rise:.4f}",
        f"afade=t=out:st={max(0, seconds - fall):.4f}:d={fall:.4f}",
        f"volume={voice.get('gain', 1):.4f}",
    ]
    steps += [f"adelay={nearest(voice['at'] * RATE)}S:all=1"]
    if voice.get("dips") and talk:
        steps += ["asetnsamples=240", f"volume='{dipped(talk)}':eval=frame"]
    return ",".join(steps) + f"[s{number}]"


def dipped(talk):
    """The level of a sound that goes down while somebody speaks, as a formula of the time."""
    level = "1"
    for start, stop in talk:
        level = f"min({level},1-{1 - DIP}*clip(min((t-{start - INTO:.3f})/{INTO},({stop + AFTER:.3f}-t)/{AFTER}),0,1))"
    return level


def mix(root, edit, data, loudness, out):
    """All sounds in one file, brought to the loudness of the platforms by one gain, so quiet stays quieter than loud."""
    total, talk = length_of(edit), speech(root, edit, data)
    inputs, chains = [], []
    for voice in voices(root, edit, data):
        long = heard(root / voice["path"])
        words = chain(len(chains), voice, long, total, talk) if long else None
        if words:
            inputs += ["-i", str(root / voice["path"])]
            chains.append(words)
    names = "".join(f"[s{number}]" for number in range(len(chains)))
    joined = (
        f"{names}amix=inputs={len(chains)}:normalize=0:dropout_transition=0,apad=whole_dur={total:.4f}"
        if chains
        else f"anullsrc=r={RATE}:cl=stereo:d={total:.4f}"
    )
    rough = out.with_name("rough.wav")
    graph = ";".join([*chains, joined])
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            *inputs,
            "-filter_complex",
            graph,
            "-c:a",
            "pcm_f32le",
            "-ar",
            str(RATE),
            "-t",  # a filter that pads without an end once filled a disk
            f"{total:.4f}",
            str(rough),
        ],
        check=True,
    )
    level = loudness_of(rough)
    lift = loudness - level if loudness is not None and level > -60 else 0
    limit = (
        f"volume={lift:.2f}dB,aresample=192000,alimiter=limit={PEAK}:attack=4:release=90:level=false,aresample={RATE}"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(rough), "-af", limit, "-c:a", "pcm_s24le", str(out)], check=True
    )
    return level


def loudness_of(path):
    """Integrated loudness in LUFS. Silence reads as -70."""
    command = ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "loudnorm=print_format=json", "-f", "null", "-"]
    told = subprocess.run(command, capture_output=True, text=True, check=True).stderr
    level = float(json.loads(told[told.rindex("{") : told.rindex("}") + 1])["input_i"])
    return max(-70.0, level)


# ---- the film


def encoder(out, size, sound, grain):
    noise = f"noise=c0s={grain}:c0f=t+u," if grain else ""
    # ffmpeg 9 takes these two from the pictures and not from the options in `label`.
    named = "setparams=color_primaries=bt709:color_trc=bt709"
    raw = [
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{size[0]}x{size[1]}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(sound),
    ]
    film = [
        "-vf",
        f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{noise}format=yuv420p,{named}",
        "-c:v",
        "libx264",
        "-crf",
        "17",
    ]
    label = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    sounds = ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(out)]
    return subprocess.Popen(["ffmpeg", "-y", "-v", "error", *raw, *film, *label, *sounds], stdin=subprocess.PIPE)


def right_length(film, edit):
    """A fault in the sound once cut a film short, and nothing said so."""
    facts = ["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", str(film)]
    wanted, made = length_of(edit), [float(one) for one in subprocess.check_output(facts, text=True).split()]
    if any(abs(one - wanted) > 0.15 for one in made):
        raise SystemExit(f"Picture and sound last {made} seconds, and the list {wanted}, so no film was written")


def render(project, out, size=None, grain=5, loudness=-14):
    """The whole film as one file. It never writes over an older one."""
    root, data = project.resolve().parent, json.loads(project.read_text())
    edit = json.loads((root / "07-edit/edit.json").read_text())
    edit["shots"] = sorted(edit["shots"], key=lambda shot: shot["start"])
    starts = {shot["id"]: shot.get("start_picture") for shot in data["shots"]}
    if out.exists():
        raise SystemExit(f"{out} exists")
    if not edit["shots"]:
        raise SystemExit("The timeline is empty")
    if size is None:
        size = size_of(root / source_of(edit["shots"][0], starts))
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        sound, film = Path(folder) / "sound.wav", Path(folder) / "film.mp4"
        was = mix(root, edit, data, loudness, sound)
        writer = encoder(film, size, sound, grain)
        for number, picture in enumerate(played(root, edit, starts, size)):
            writer.stdin.write(with_titles(root, edit, picture, number / FPS).tobytes())
        writer.stdin.close()
        if writer.wait():
            raise SystemExit("ffmpeg could not write the film")
        right_length(film, edit)
        with out.open("xb") as stream:  # another cut may have finished under this name in the meantime
            stream.write(film.read_bytes())
    return {
        "film": str(out),
        "seconds": round(length_of(edit), 2),
        "size": list(size),
        "loudness_before": round(was, 1),
    }


def card(out, large, small="", size=(1920, 1080), place="middle"):
    """A title in a serif face: one large line with air between its letters, a small line under it."""
    wide, tall = size
    whole, high = Image.new("RGBA", size), tall * (0.115 if small else 0.09)
    centre = tall * (0.84 if place == "bottom" else PLACES[place])  # two lines need more room than a subtitle
    rows = [(large, high, 0.16, centre - (high * 0.42 if small else 0))]
    rows += [(small, high * 0.34, 0.32, centre + high * 0.62)] if small else []
    pen = ImageDraw.Draw(whole)
    for text, letter, air, middle in rows:
        font = face(SERIF, nearest(letter))
        gap = letter * air
        across = wide / 2 - (sum(font.getlength(one) for one in text) + gap * (len(text) - 1)) / 2
        for one in text:
            pen.text((across, middle), one, font=font, fill=(248, 243, 232, 255), anchor="lm")
            across += font.getlength(one) + gap
    out.parent.mkdir(parents=True, exist_ok=True)
    whole.save(out)
    return out


def sides(text):
    return tuple(int(side) for side in text.lower().split("x"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="step", required=True)
    film = sub.add_parser("film")
    film.add_argument("project", type=Path)
    film.add_argument("out", type=Path)
    film.add_argument("--size", type=sides, help="Defaults to the size of the first clip")
    film.add_argument("--grain", type=int, default=5, help="0 to 20. 0 is none")
    film.add_argument("--loudness", type=float, default=-14, help="LUFS")
    title = sub.add_parser("card")
    title.add_argument("out", type=Path)
    title.add_argument("large")
    title.add_argument("small", nargs="?", default="")
    title.add_argument("--size", type=sides, default=(1920, 1080))
    title.add_argument("--place", choices=PLACES, default="middle")
    args = parser.parse_args()
    if args.step == "card":
        print(card(args.out, args.large, args.small, args.size, args.place))
    else:
        print(json.dumps(render(args.project, args.out, args.size, args.grain, args.loudness)))


if __name__ == "__main__":
    main()
