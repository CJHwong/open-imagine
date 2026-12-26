"""Two or three small tones: the voice of somebody without words, a lift that arrives, a doorbell, a station chime.

usage: signals.py "D5 A5" out.wav

A robot asks with a step up that stays open (D5 A5) and is tired with a step down (G4 D4). Take the tones from the key of
the music, so that they belong to the film. A - is a pause of one note.
"""

import argparse
import array
import math
import re
import subprocess
import tempfile
import wave
from pathlib import Path

RATE = 48000
FROM_A = {"C": -9, "D": -7, "E": -5, "F": -4, "G": -2, "A": 0, "B": 2}  # half tones to the A of the same octave
APART = 0.14  # seconds from one note to the next
RINGS = 0.12  # seconds until a note has lost two thirds of its strength; the last one rings twice as long
BELL = ((1, 1.0, 1.0), (2, 0.18, 0.6), (3, 0.06, 0.4))  # overtones: how high, how loud, how long
SMALL_ROOM = "aecho=0.9:0.6:17|29|43:0.3|0.2|0.12"


def pitch(note):
    """A note such as D5, F#4 or Bb3 in hertz."""
    found = re.fullmatch(r"([A-G])([#b]?)(\d)", note)
    if not found:
        raise SystemExit(f"{note} is no note. Write D5, F#4 or Bb3 with a space between two notes, and - for a pause.")
    half_tones = FROM_A[found[1]] + {"#": 1, "b": -1, "": 0}[found[2]] + 12 * (int(found[3]) - 4)
    return 440 * 2 ** (half_tones / 12)


def rung(hertz, rings):
    """One soft bell from a small loudspeaker."""
    times = [number / RATE for number in range(round(RATE * rings * 6))]
    parts = [(2 * math.pi * hertz * high, loud, rings * long) for high, loud, long in BELL]
    return [
        min(1, at / 0.006) * sum(loud * math.sin(turn * at) * math.exp(-at / long) for turn, loud, long in parts)
        for at in times
    ]


def melody(notes):
    """All notes on one row of samples, the loudest at half the possible height."""
    listed = notes.split()
    sounding = [(number, pitch(note)) for number, note in enumerate(listed) if note != "-"]
    row = [0.0] * round(RATE * (APART * len(listed) + RINGS * 12 + 0.3))
    for number, hertz in sounding:
        first = round(number * APART * RATE)
        for place, sample in enumerate(rung(hertz, RINGS * (2 if number == sounding[-1][0] else 1)), first):
            row[place] += sample
    loudest = max(map(abs, row)) or 1
    return array.array("h", (round(sample / loudest * 16383) for sample in row))


def play(notes, out):
    samples = melody(notes)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        dry = Path(folder) / "dry.wav"
        with wave.open(str(dry), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(samples.tobytes())
        room = ["-af", SMALL_ROOM, "-ac", "2", "-t", f"{len(samples) / RATE:.3f}"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(dry), *room, str(out)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("notes")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    play(args.notes, args.out)


if __name__ == "__main__":
    main()
