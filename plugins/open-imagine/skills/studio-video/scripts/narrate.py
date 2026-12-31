#!/usr/bin/env python3
"""Put a new narrator and a score under a finished film: take the old voice out, fit every line, and change the music with the scene.

    narrate.py bed  FILM.wav NO_VOCALS.wav HEARD.json OUT.wav [--music-until 18.6]   the film's sound without its old voice
    narrate.py part TAKE.wav SECONDS                                                 the parts of a piece without a rest at the edges
    narrate.py mix  LINES.json OUT.wav [--bed BED.wav] [--score SCORE.json] [--pause 0.4] [--fastest 1.15]

HEARD.json is what the old narrator says and when: [[9.56, 11.14, "words"], ...]. NO_VOCALS.wav comes from a separation tool, such as Demucs.
`bed` lays room sound from a pause of the film over the old voice, because a separation leaves a faint one behind.
`--music-until` also takes the film's own opening music out, up to that second.

LINES.json, one entry per sentence. A line may start late when the one before it runs long, and `mix` prints by how much:
    [{"take": "L001/v001/take.wav", "at": 10.0, "latest": 11.8, "words": "..."}]
SCORE.json, one entry per scene. `in` is where the piece starts, `level` its mean level in dB, `fade` the crossfade into it in seconds:
    [{"take": "dawn.wav", "in": 12.5, "from": 8.5, "to": 20, "level": -29, "fade": 3}, {..., "stop": true}]
Scenes that touch run into each other. `stop` ends the music hard at the end of the scene. Paths start at the folder of the file.
The voice is set near -17.5 dB, and the music goes 6 dB lower while somebody speaks. Needs ffmpeg and numpy.
"""

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from safe_media import ready, run

RATE = 48000
STEP = RATE // 50  # 20 ms
SILENT = -42  # dB. A step below this carries no voice
VOICE, EVEN = (
    -17.5,
    0.55,
)  # the level of the lines, and how much of the distance to it each one goes. The rest is acting
AFTER = 0.12  # seconds between two lines at least
DIP = 0.5  # the music under a voice, as a share: 6 dB
PRESS = (
    "acompressor=threshold=-26dB:ratio=3:attack=15:release=400"  # loud single notes of a slow piece stand out otherwise
)
CEILING = 0.89  # -1 dB
FADE = 3  # seconds of crossfade when a scene does not say
FADE_OUT = 4  # seconds, where no piece follows
OLD_VOICE, ROOM = 0.2, 0.9  # what stays of the separated sound under an old line, and the room sound over it
SPAN = 1.2  # seconds of room sound that are repeated
HOLE = 8  # dB. A second of music that falls this much below the piece sounds like a mistake at a scene change


def read(path, *filters):
    command = ["ffmpeg", "-v", "error", "-i", str(path), *filters, "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"]
    return np.frombuffer(run(command, path), np.float32).reshape(-1, 2).copy()


def write(sound, path, *filters):
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "f32le",
        "-ar",
        str(RATE),
        "-ac",
        "2",
        "-i",
        "-",
        *filters,
        "-c:a",
        "pcm_s16le",
        str(path),
    ]
    subprocess.run(command, input=sound.astype(np.float32).tobytes(), check=True)


def level(sound):
    return float(20 * np.log10(np.sqrt(np.square(sound, dtype=np.float64).mean()) + 1e-9)) if len(sound) else -180.0


def averaged(values, width):
    """The mean of the neighbours of each value. A running sum, because a film has twenty million values."""
    sums = np.cumsum(np.pad(values.astype(np.float64), (width // 2 + 1, width - width // 2 - 1), "edge"))
    return ((sums[width:] - sums[:-width]) / width).astype(np.float32)


def voiced(line):
    """Which steps of 20 ms carry voice."""
    return np.array([level(line[start : start + STEP]) > SILENT for start in range(0, len(line) - STEP + 1, STEP)])


def tightened(line, pause):
    """The line without the silence at its ends and with no pause longer than this one."""
    spoken = voiced(line)
    if not spoken.any():
        raise SystemExit("A take is silent or shorter than 20 ms")
    first, last = np.flatnonzero(spoken)[[0, -1]]
    keep, quiet = [], 0
    for number in range(max(first - 2, 0), min(last + 6, len(spoken))):
        quiet = 0 if spoken[number] else quiet + 1
        if quiet <= pause * 50:
            keep.append(line[number * STEP : (number + 1) * STEP])
    out = np.concatenate(keep)
    into, away = min(RATE // 100, len(out)), min(RATE // 25, len(out))
    out[:into] *= np.linspace(0, 1, into, dtype=np.float32)[:, None]
    out[-away:] *= np.linspace(1, 0, away, dtype=np.float32)[:, None]
    return out


def faster(sound, speed):
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "f32le",
        "-ar",
        str(RATE),
        "-ac",
        "2",
        "-i",
        "-",
        "-af",
        f"atempo={speed:.4f}",
        "-f",
        "f32le",
        "-",
    ]
    raw = subprocess.run(command, input=sound.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def evened(sound):
    """Closer to the level of the voice, but not all the way: a quiet line stays quieter than a loud one."""
    spoken = np.repeat(voiced(sound), STEP)
    loud = level(sound[: len(spoken)][spoken])
    return sound * np.float32(10 ** (np.clip(VOICE - loud, -12, 12) * EVEN / 20))


def lay_lines(lines, folder, pause, fastest):
    """Every line with its start. A line that does not fit goes faster first, and then moves the next one."""
    placed, free = [], 0.0
    for line in sorted(lines, key=lambda line: line["at"]):
        sound = tightened(read(folder / line["take"]), pause)
        begin = max(line["at"], free)
        room = max(line["latest"] - begin, 0.1)
        speed = min(max(len(sound) / RATE / room, 1), fastest)
        sound = evened(faster(sound, speed) if speed > 1.005 else sound)
        free = begin + len(sound) / RATE + AFTER
        placed.append((begin, sound))
        report(line, begin, len(sound) / RATE, speed)
    return placed


def report(line, begin, seconds, speed):
    notes = [f"starts {begin - line['at']:.2f} late"] if begin - line["at"] > 0.02 else []
    over = begin + seconds - line["latest"]
    notes += [f"ends {over:.2f} s too late"] if over > 0.02 else []
    print(f"{begin:7.2f}  {seconds:4.1f} s  speed {speed:.2f}  {', '.join(notes):32}  {line.get('words', '')}")


def scenes(score):
    """The start, the end and both fades of every piece. Where two scenes touch, half of the crossfade lies on each side."""
    score = sorted(({"fade": FADE} | piece for piece in score), key=lambda piece: piece["from"])
    placed = []
    for number, piece in enumerate(score):
        before = score[number - 1] if number else None
        after = score[number + 1] if number + 1 < len(score) else None
        joined = after is not None and after["from"] - piece["to"] < 0.1
        lead = piece["fade"] / 2 if before is not None and piece["from"] - before["to"] < 0.1 else 0
        tail = after["fade"] if joined else 0.06 if piece.get("stop") else FADE_OUT
        placed.append(
            piece | {"begin": piece["from"] - lead, "end": piece["to"] + (tail / 2 if joined else 0), "fade_out": tail}
        )
    return placed


def play_piece(piece, folder):
    """One piece at its level, with fades of even power."""
    wanted = round((piece["end"] - piece["begin"]) * RATE)
    sound = read(folder / piece["take"], "-af", PRESS)[round(piece.get("in", 0) * RATE) :][:wanted]
    if len(sound) < wanted - RATE // 10:
        raise SystemExit(f"{piece['take']} ends {(wanted - len(sound)) / RATE:.1f} s too early")
    sound *= np.float32(10 ** ((piece["level"] - level(sound)) / 20))
    into, away = (min(max(round(piece[key] * RATE), 1), len(sound)) for key in ("fade", "fade_out"))
    sound[:into] *= np.sin(np.linspace(0, np.pi / 2, into, dtype=np.float32))[:, None]
    sound[-away:] *= np.cos(np.linspace(0, np.pi / 2, away, dtype=np.float32))[:, None]
    return sound


def add(whole, sound, begin):
    start = max(round(begin * RATE), 0)
    sound = sound[: max(len(whole) - start, 0)]
    whole[start : start + len(sound)] += sound


def show_changes(music, placed):
    """The music alone, second by second around every change. A hole or a jump shows here before anybody hears it."""
    print("music alone in dB, each second from 3 before a change to 7 after")
    for piece in placed:
        seconds = [level(music[max(round((piece["from"] + shift) * RATE), 0) :][:RATE]) for shift in range(-3, 8)]
        print(f"{piece['from']:7.1f}", " ".join(f"{max(value, -99):4.0f}" for value in seconds), piece["take"])


def mix(lines_path, out, bed, score_path, pause, fastest):
    lines = json.loads(lines_path.read_text())
    score = scenes(json.loads(score_path.read_text())) if score_path else []
    if not lines:
        raise SystemExit(f"{lines_path} has no lines")
    ready(out, lines_path, bed, score_path)
    voices = lay_lines(lines, lines_path.parent, pause, fastest)
    ends = [begin + len(sound) / RATE for begin, sound in voices] + [piece["end"] for piece in score]
    whole = read(bed) if bed else np.zeros((round((max(ends) + 0.5) * RATE), 2), np.float32)
    missing = round(max(ends) * RATE) - len(whole)
    if missing > 0:  # a line or a piece must not vanish because the film is shorter
        print(f"The sound is {missing / RATE:.1f} s longer than the bed. Look at the last lines")
        whole = np.concatenate([whole, np.zeros((missing, 2), np.float32)])
    voice, music = np.zeros_like(whole), np.zeros_like(whole)
    for begin, sound in voices:
        add(voice, sound, begin)
    for piece in score:
        add(music, play_piece(piece, score_path.parent), piece["begin"])
    talk = np.clip(averaged(np.abs(voice).max(axis=1) > 0.02, RATE // 2) * 2, 0, 1)
    whole += voice + music * (1 - DIP * talk)[:, None]
    peak = float(np.abs(whole).max())
    if peak > CEILING:
        whole = np.tanh(whole / CEILING) * CEILING
    write(whole, out)
    show_changes(music, score) if score else None
    print(
        f"{out}: {len(whole) / RATE:.1f} s, peak {20 * np.log10(peak + 1e-9):.1f} dB{' before the limiter' if peak > CEILING else ''}"
    )


def spoken_share(heard, count):
    """1 where the old narrator speaks, 0 elsewhere, with soft sides."""
    share = np.zeros(count, np.float32)
    for start, end, *_ in heard:
        share[round(max(start - 0.15, 0) * RATE) : round((end + 0.3) * RATE)] = 1
    return averaged(share, RATE // 10)


def room_sound(film, share):
    """The most even moment without a voice, quieter than most of the film. That is the sound of the room."""
    span, tenth, found = round(SPAN * RATE), RATE // 10, []
    for start in range(0, len(film) - span, RATE // 4):
        if share[start : start + span].max() == 0:
            parts = [level(film[place : place + tenth]) for place in range(start, start + span, tenth)]
            found.append((max(parts) - min(parts), float(np.mean(parts)), start))
    middle = np.median([mean for _, mean, _ in found]) if found else 0
    usable = [entry for entry in found if -65 < entry[1] <= middle]
    if not usable:
        raise SystemExit("The film has no moment without a voice that could serve as room sound")
    spread, mean, start = min(usable)
    print(f"room sound from {start / RATE:.1f} s, {mean:.0f} dB, spread {spread:.1f} dB")
    piece = film[start : start + span]
    return np.concatenate([piece, piece[::-1]])


def bed(film_path, separated_path, heard_path, out, music_until):
    film, separated = read(film_path), read(separated_path)
    count = min(len(film), len(separated))
    if abs(len(film) - len(separated)) > RATE // 2:
        raise SystemExit(
            f"{film_path} has {len(film) / RATE:.1f} s and {separated_path} has {len(separated) / RATE:.1f} s"
        )
    ready(out, film_path, separated_path, heard_path)
    share = spoken_share(json.loads(heard_path.read_text()), count)
    piece = room_sound(film[:count], share)
    room = np.tile(piece, (count // len(piece) + 1, 1))[:count] * ROOM
    share = share[:, None]
    sound = separated[:count] * (1 - share) + (separated[:count] * OLD_VOICE + room) * share
    if music_until:
        old = np.clip((music_until - np.arange(count, dtype=np.float32) / RATE) * 2, 0, 1)[:, None]
        sound = sound * (1 - old) + room * old
    write(sound, out)
    print(f"{out}: transcribe it once more. No sentence of the old narrator may come back.")


def part(take, seconds):
    """Where this piece can start and end without a rest at either edge."""
    sound = read(take, "-af", PRESS)
    half = RATE // 2
    levels = np.array([level(sound[start : start + RATE]) for start in range(0, len(sound) - RATE + 1, half)])
    need, rows = round(seconds * 2) - 1, []
    for start in range(len(levels) - need + 1):
        window = levels[start : start + need]
        edges = np.concatenate([window[:12], window[-12:]])
        rows.append((float(window.mean() - edges.min()), start / 2))
    if not rows:
        raise SystemExit(f"{take} has {len(sound) / RATE:.1f} s, and {seconds} are needed")
    for hole, start in sorted(rows)[:3]:
        print(
            f"in {start:5.1f}: the quietest second near an edge lies {hole:.0f} dB below the piece{', a rest' if hole > HOLE else ''}"
        )


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    clean = steps.add_parser("bed")
    for name in ("film", "separated", "heard", "out"):
        clean.add_argument(name, type=Path)
    clean.add_argument("--music-until", type=float, default=0)
    window = steps.add_parser("part")
    window.add_argument("take", type=Path)
    window.add_argument("seconds", type=float)
    whole = steps.add_parser("mix")
    whole.add_argument("lines", type=Path)
    whole.add_argument("out", type=Path)
    whole.add_argument("--bed", type=Path)
    whole.add_argument("--score", type=Path)
    whole.add_argument("--pause", type=float, default=0.4)
    whole.add_argument("--fastest", type=float, default=1.15)
    options = parser.parse_args(arguments)
    if options.step == "bed":
        bed(options.film, options.separated, options.heard, options.out, options.music_until)
    elif options.step == "part":
        part(options.take, options.seconds)
    else:
        mix(options.lines, options.out, options.bed, options.score, options.pause, options.fastest)


if __name__ == "__main__":
    main()
