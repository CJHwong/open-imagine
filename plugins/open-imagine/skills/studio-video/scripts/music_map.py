#!/usr/bin/env python3
"""What a score sounds like, for somebody who cannot hear it: its exact tempo, how loud each bar is, and a picture of its notes.

usage: python music_map.py SONG.wav OUT.jpg --bpm 98 [--meter 3] [--first 2]

--bpm is the tempo you ordered. The tool lays a steady grid of beats near it over the drums and the bass, and writes beats.json
beside the song. (A beat finder that listens freely stood half a beat too late in two songs out of three.)
The picture shows low notes at the bottom and high notes at the top, a line on every beat and a number on every bar. A dark gap
is a pause, a long line is a held note, and a phrase that comes back looks the same. When the phrases in the picture begin on
another beat than the numbers, run it again with --first: 2 starts the bars one beat later.
"""

import argparse
import array
import json
import math
import subprocess
import tempfile
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageDraw

HEARD = 8000  # samples per second, enough for the drums, the bass and the melody
STEP = 0.01  # seconds between two looks at how loud it is
STRAYS = 0.03  # the tempo of the music model lies this close to the one it was asked for
LOW, HIGH = "lowpass=f=180", "highpass=f=2500"
SILENT = -90.0  # dB of nothing at all
BARS_IN_A_ROW, ROW = 8, (1800, 240)


def heard(song, sieve="anull"):
    """The samples of a song as numbers from -1 to 1."""
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(song),
        "-af",
        f"{sieve},aresample={HEARD}",
        "-ac",
        "1",
        "-f",
        "s16le",
        "-",
    ]
    samples = array.array("h", subprocess.run(command, check=True, capture_output=True).stdout)
    return [sample / 32768 for sample in samples]


def rises(samples):
    """How much louder it gets at each moment. A note or a drum starts there."""
    size = round(HEARD * STEP)
    power = [sum(sample * sample for sample in samples[at : at + size]) / size for at in range(0, len(samples), size)]
    floor = max(power) * 1e-3 + 1e-9
    loud = [math.log10(floor + one) for one in power]
    return [0.0, *(max(0.0, after - before) for before, after in zip(loud, loud[2:], strict=False)), 0.0]


def strength(hits, times):
    """How well some moments lie on the starts of notes."""
    places = [round(time / STEP) for time in times]
    return sum(max(hits[max(0, at - 1) : at + 2], default=0.0) for at in places) / max(1, len(places))


def grid(step, start, length):
    return [start + number * step for number in range(int((length - start) / step))]


def beats_of(song, bpm, meter=4, first=1):
    """The beats and bars of a song that keeps its tempo. A bar starts on the beat with the strongest low note."""
    low, whole, high = (rises(heard(song, sieve)) for sieve in (LOW, "anull", HIGH))
    hits, length = [sum(three) for three in zip(low, whole, high, strict=True)], len(whole) * STEP
    steps = [60 / bpm * (1 + number / 4000) for number in range(round(-4000 * STRAYS), round(4000 * STRAYS) + 1)]
    places = ((step, number * STEP) for step in steps for number in range(int(step / STEP)))
    step, start = max(places, key=lambda place: strength(hits, grid(*place, length)))
    beats = grid(step, start, length)
    strong = max(range(meter), key=lambda offset: strength(low, beats[offset::meter]))
    beats = [round(beat, 3) for beat in beats]
    return {
        "bpm": round(60 / step, 2),
        "meter": meter,
        "beats": beats,
        "bars": beats[(strong + first - 1) % meter :: meter],
    }


def level(samples, start, end):
    """How loud a part is, in dB."""
    part = samples[round(start * HEARD) : round(end * HEARD)]
    power = sum(sample * sample for sample in part) / max(1, len(part))
    return max(SILENT, 10 * math.log10(power)) if power else SILENT


def shape_of(song, bars):
    """Every bar with its start and how many dB it lies below the loudest one. Bar 0 is what sounds before the first bar."""
    samples = heard(song)
    starts, ends = [(0, 0.0), *enumerate(bars, 1)], [*bars, len(samples) / HEARD]
    spans = [(number, start, end) for (number, start), end in zip(starts, ends, strict=True) if end - start > 0.3]
    loud = [level(samples, start, end) for _, start, end in spans]
    return [
        {"bar": number, "at": round(start, 2), "db": round(own - max(loud), 1)}
        for (number, start, _), own in zip(spans, loud, strict=True)
    ]


def told(bar):
    """A bar as a line to read. Its row of marks is longer when it is louder."""
    return f"bar {bar['bar']:>3}  {bar['at']:6.2f} s  {bar['db']:6.1f} dB  {'#' * max(0, round(40 + bar['db'] * 1.2))}"


def row(song, start, seconds, size, folder):
    """The notes of a part of the song, low at the bottom and high at the top."""
    out = folder / "row.png"
    look = f"aresample=16000,showspectrumpic=s={size[0]}x{size[1]}:legend=0:scale=log:fscale=log"
    part = ["-ss", str(start), "-t", str(seconds), "-i", str(song)]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *part, "-lavfi", look, str(out)], check=True)
    with Image.open(out) as picture:
        return picture.convert("RGB")


def drawn(song, facts, out):
    """The notes of the whole song in rows, with a line on every beat and a number on every bar."""
    (width, height), bars = ROW, facts["bars"]
    whole = BARS_IN_A_ROW * facts["meter"] * 60 / facts["bpm"]
    length = len(heard(song)) / HEARD
    starts = [0.0, *(bar for bar in bars[BARS_IN_A_ROW::BARS_IN_A_ROW] if length - bar > 1)]
    whole = max(whole, *(after - before for before, after in pairwise(starts)), 0)
    page = Image.new("RGB", (width, len(starts) * (height + 6)), "#14161a")
    pen = ImageDraw.Draw(page)
    with tempfile.TemporaryDirectory() as folder:
        for number, start in enumerate(starts):
            end = starts[number + 1] if number + 1 < len(starts) else min(length, start + whole)
            top, wide = number * (height + 6), max(8, round((end - start) / whole * width))
            page.paste(row(song, start, end - start, (wide, height), Path(folder)), (0, top))
            for beat in (one for one in facts["beats"] if start - 0.01 <= one < end - 0.01):
                x, bar = (beat - start) / whole * width, beat in bars
                pen.line((x, top, x, top + height - 1), fill="#ffd23f" if bar else "#8d93a0", width=2 if bar else 1)
                if bar:
                    pen.text((x + 5, top + 2), f"{bars.index(beat) + 1}", fill="#ffd23f", font_size=20)
                    pen.text((x + 5, top + 26), f"{beat:.2f}", fill="#ffffff", font_size=13)
    page.save(out, quality=88)


def read(song, out, bpm, meter=4, first=1):
    """Measure a song, draw it, and leave its beats beside it."""
    facts = beats_of(song, bpm, meter, first)
    Path(song).with_name("beats.json").write_text(json.dumps(facts), encoding="utf-8")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    drawn(song, facts, out)
    return facts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("song", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--bpm", type=float, required=True)
    parser.add_argument("--meter", type=int, default=4)
    parser.add_argument("--first", type=int, default=1)
    options = parser.parse_args()
    facts = read(options.song, options.out, options.bpm, options.meter, options.first)
    print(f"{facts['bpm']} beats per minute, {len(facts['bars'])} bars, bar 1 at {facts['bars'][0]} s")
    print(*map(told, shape_of(options.song, facts["bars"])), sep="\n")


if __name__ == "__main__":
    main()
