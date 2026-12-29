#!/usr/bin/env python3
"""Turn raw takes into sounds a film or a game can play. The model acts; this sets the pauses, the levels and the cuts.

    sound_edit.py say LINE.json OUT.wav                    join one take per sentence, each at its own level
    sound_edit.py hits TAKE.mp4 FOLDER [--level -16]       cut every separate hit of a take into its own file
    sound_edit.py loop TAKE.mp4 OUT.wav --start 1 --seconds 8 [--blend 0.5] [--level -30] [--tail 0.4]
    sound_edit.py hear FILE ...                            what the sound classifier of macOS hears in each file
    sound_edit.py tongue FILE ...                          Mandarin: is sh said with a curled tongue or, as in Taiwan, flat

LINE.json is a list, one entry per sentence. Paths start at its folder:
    [{"take": "1.wav", "level": -20, "pause": 0.9}, {"take": "2.wav", "level": -16, "pause": 0.3}]
`level` is LUFS and follows the acting: a shout near -16, a whisper near -21. `pause` is the silence after it, in seconds.

The level of a hit or a loop is its loudest eighth of a second, weighted like an ear (curve A),
in decibels below full scale. A deep hum so gets more gain than a click of the same power.
Needs ffmpeg. `hear` needs a Mac with the Swift command line tools.
"""

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import tempfile
from array import array
from operator import mul
from pathlib import Path

RATE = 44100
SILENCE = "silenceremove=start_periods=1:start_threshold=-48dB"
BOTH_ENDS = f"{SILENCE},areverse,{SILENCE},areverse"
# No pause inside a sentence lasts longer than 2.4 s: ffmpeg adds stop_duration and stop_silence.
HELD_PAUSE = "silenceremove=stop_periods=-1:stop_duration=1.3:stop_threshold=-50dB:stop_silence=1.1"
LIMIT = "alimiter=limit=0.89:level=false:latency=true"
# The poles of the A curve. It passes 1 kHz unchanged.
LIKE_AN_EAR = (
    "highpass=f=20.6:p=1,highpass=f=20.6:p=1,highpass=f=107.7:p=1,highpass=f=737.9:p=1,"
    "lowpass=f=12194:p=1,lowpass=f=12194:p=1,volume=2dB"
)
STEP = 0.005  # seconds between two looks at the level
QUIET_BEFORE = 0.12  # seconds of quiet that make the next sound a new hit
LEAD = 0.0015  # seconds kept in front of a blow, so that a hand is not faster than its sound
SILENT = 0.0005  # a peak below this (-66 dB) is the noise of an empty take
SHORTEST = 0.03  # seconds of the shortest sound that is a hit and not the torn end of a take
SEARCH = 0.02  # seconds by which a loop may be shorter, so that a hum meets its own wave
# From six takes of one sentence with every sh, zh and ch forced one way or the other.
CURLED, FLAT, ENOUGH = 0.4, 0.5, 15
HEAR = """
import AVFoundation
import SoundAnalysis
class Seen: NSObject, SNResultsObserving {
  var best: [String: Double] = [:]
  func request(_ request: SNRequest, didProduce result: SNResult) {
    guard let found = result as? SNClassificationResult else { return }
    for name in found.classifications { best[name.identifier] = max(best[name.identifier] ?? 0, name.confidence) }
  }
}
for path in CommandLine.arguments.dropFirst() {
  let analyzer = try SNAudioFileAnalyzer(url: URL(fileURLWithPath: path))
  let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
  let seen = Seen()
  request.windowDuration = CMTime(seconds: 1, preferredTimescale: 48000)
  request.overlapFactor = 0.75
  try analyzer.add(request, withObserver: seen)
  analyzer.analyze()
  let top = seen.best.sorted { $0.value > $1.value }.prefix(6)
  print((path as NSString).lastPathComponent, top.map { "\\($0.key) \\(String(format: "%.2f", $0.value))" }.joined(separator: ", "))
}
"""


def ffmpeg(*words, sound=None):
    """Raise with the words of ffmpeg, because its exit code alone says nothing."""
    ran = subprocess.run(["ffmpeg", "-hide_banner", "-y", *map(str, words)], input=sound, capture_output=True)
    if ran.returncode:
        raise SystemExit(f"ffmpeg failed: {ran.stderr.decode(errors='replace')[-600:]}")
    return ran


def decode(path, channels=1, filters="anull"):
    """Floating point, and from the film itself: a WAV copy of a loud take has lost every peak above full level."""
    raw = ffmpeg("-i", path, "-vn", "-af", filters, "-ac", channels, "-ar", RATE, "-f", "f32le", "-").stdout
    return array("f", raw)


def save(sound, channels, gain, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    source = ("-f", "f32le", "-ar", RATE, "-ac", channels, "-i", "-")
    ffmpeg(*source, "-af", f"volume={gain}dB,{LIMIT}", "-c:a", "pcm_s16le", out, sound=sound.tobytes())


def decibels(power):
    return 10 * math.log10(max(power, 1e-12))


def loudest(sound, channels=1, seconds=0.125):
    """The loudest eighth of a second. The mean of a short blow and the silence after it says nothing."""
    source = ("-f", "f32le", "-ar", RATE, "-ac", channels, "-i", "-")
    sound = array("f", ffmpeg(*source, "-af", LIKE_AN_EAR, "-f", "f32le", "-", sound=sound.tobytes()).stdout)
    size = max(1, round(seconds * RATE)) * channels
    parts = [sound[at : at + size] for at in range(0, max(1, len(sound) - size // 2), size // 2)]
    return decibels(max(sum(map(mul, part, part)) / size for part in parts))


# ---- one take per sentence ----
def speech_level(take):
    # A word shorter than 0.4 s has no level for ebur128. Said four times, it has one, and it is the same one.
    again = "aloop=loop=3:size=2147483647"
    report = ffmpeg("-i", take, "-af", f"{BOTH_ENDS},{again},ebur128", "-f", "null", "-").stderr.decode()
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", report)[-1])


def say(line, out):
    parts, joined = json.loads(line.read_text()), array("f")
    for part in parts:
        take = line.parent / part["take"]
        gain = part["level"] - speech_level(take)
        joined += decode(take, filters=f"{BOTH_ENDS},{HELD_PAUSE},volume={gain}dB,{LIMIT}")
        joined += array("f", bytes(4 * round(part["pause"] * RATE)))
    save(joined, 1, 0, out)
    print(f"{out}: {len(parts)} sentences, {len(joined) / RATE:.1f} s")


# ---- hits ----
def find_hits(sound):
    """The first sample of every blow that stands behind a moment of quiet."""
    size = round(STEP * RATE)
    levels = [max(map(abs, sound[at : at + size])) for at in range(0, len(sound), size)]
    loud, starts = max(max(levels, default=0) * 0.25, SILENT), []
    quiet = needed = round(QUIET_BEFORE / STEP)
    for number, level in enumerate(levels):
        if level >= loud and quiet >= needed:
            starts.append(number * size)
        quiet = 0 if level >= loud else quiet + 1
    return starts


def onset(sound, start):
    """The take breathes before the blow. The blow itself begins at a quarter of its own peak."""
    peak = max(map(abs, sound[start : start + round(0.05 * RATE)]))
    first = next(at for at in range(start, len(sound)) if abs(sound[at]) >= peak * 0.25)
    return max(0, first - round(LEAD * RATE))


def faded(sound, seconds):
    size = min(len(sound), round(seconds * RATE))
    for number in range(size):
        sound[len(sound) - size + number] *= 0.5 + 0.5 * math.cos(math.pi * (number + 1) / size)
    return sound


def hits(take, folder, level, longest):
    sound = decode(take, filters="highpass=f=60")
    starts = [onset(sound, start) for start in find_hits(sound)]
    if not starts:
        raise SystemExit(f"{take}: nothing but silence")
    for number, (start, following) in enumerate(zip(starts, [*starts[1:], len(sound)], strict=True), 1):
        length = min(following - start - round(0.02 * RATE), round(longest * RATE))
        if length < SHORTEST * RATE:
            continue  # the take ends inside this one
        one = faded(sound[start : start + length], longest * 0.3)
        was, out = loudest(one), folder / f"{take.stem}-{number:02}.wav"
        save(one, 1, level - was, out)
        print(f"{out}: at {start / RATE:.2f} s, {len(one) / RATE:.2f} s, was {was:.0f} dB")


# ---- loops ----
def likeness(one, other):
    size = math.sqrt(sum(map(mul, one, one)) * sum(map(mul, other, other)))
    return sum(map(mul, one, other)) / size if size else 0


def closed(sound, channels, seconds, blend):
    """What follows the end fades into the start, so the end runs on into the beginning."""
    size, fade = round(seconds * RATE), round(blend * RATE)
    if (size + fade) * channels > len(sound):
        raise SystemExit(
            f"The take ends {(size + fade - len(sound) // channels) / RATE:.1f} s too early for this loop and its blend"
        )
    head = sound[: fade * channels]
    after = lambda length: sound[length * channels : (length + fade) * channels]  # noqa: E731
    size = max(range(size - round(SEARCH * RATE), size + 1, 4), key=lambda length: likeness(head, after(length)))
    tail, same, body = after(size), max(0, likeness(head, after(size))), sound[: size * channels]
    for place in range(fade * channels):
        up = place // channels / fade
        power = math.sqrt(up * up + (1 - up) ** 2 + 2 * same * up * (1 - up))
        body[place] = (head[place] * up + tail[place] * (1 - up)) / power
    return body, size


def loop(take, out, args):
    channels = 2 if args.stereo else 1
    sound = decode(take, channels)[round(args.start * RATE) * channels :]
    body, size = closed(sound, channels, args.seconds, args.blend)
    gain = 0 if args.level is None else args.level - loudest(body, channels)
    save(body + body[: round(args.tail * RATE) * channels], channels, gain, out)
    print(f"{out}: loop from 0 to {size / RATE:.4f} s")


# ---- the accent of Mandarin ----
def powers(path, low, high):
    """The power of one band, 50 times a second."""
    size = RATE // 50
    # Twice each, so that the voice does not leak into the band of the hiss.
    sound = decode(path, filters=f"highpass=f={low},highpass=f={low},lowpass=f={high},lowpass=f={high}")
    return [sum(map(mul, part, part)) / size for part in (sound[at : at + size] for at in range(0, len(sound), size))]


def hiss(path):
    """The share of the s and sh sounds that lies above 5.5 kHz. A curled tongue makes a larger hole in front of
    itself, and a larger hole hisses lower. Returns the share and the number of moments it comes from."""
    voice, dull, sharp = powers(path, 80, 1200), powers(path, 2000, 5500), powers(path, 5500, 12000)
    total = [a + b for a, b in zip(dull, sharp, strict=True)]
    loud = max(total, default=0) * 0.03
    shares = [
        high / both for low, high, both in zip(voice, sharp, total, strict=True) if both > max(loud, 4 * low, 1e-10)
    ]
    return (statistics.median(shares) if shares else 0), len(shares)


def tongue(files):
    for file in files:
        share, count = hiss(file)
        verdict = (
            "too few s sounds to tell"
            if count < ENOUGH
            else "curled"
            if share < CURLED
            else "flat"
            if share > FLAT
            else "between"
        )
        print(f"{file.name}: {verdict} ({share:.0%} of the hiss is high, {count} moments)")


def hear(files):
    if sys.platform != "darwin":
        raise SystemExit("hear needs the sound classifier of macOS. Without it, let the producer listen.")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "hear.swift"
        source.write_text(HEAR)
        sounds = []
        for number, file in enumerate(files):
            # The classifier looks at one whole second, and it needs silence around a short hit.
            sounds.append(Path(folder) / f"{number:02}-{file.stem}.wav")
            short = len(decode(file)) < 1.5 * RATE
            ffmpeg("-i", file, "-vn", "-af", "adelay=250:all=1,apad=whole_dur=2.5" if short else "anull", sounds[-1])
        subprocess.run(["swift", source, *sounds], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    jobs = parser.add_subparsers(dest="job", required=True)
    for name in ("say", "hits", "loop"):
        job = jobs.add_parser(name)
        job.add_argument("take", type=Path)
        job.add_argument("out", type=Path)
        if name == "hits":
            job.add_argument("--level", type=float, default=-16)
            job.add_argument("--longest", type=float, default=0.5, help="seconds; a crash rings for longer than a step")
        if name == "loop":
            job.add_argument("--start", type=float, default=0)
            job.add_argument("--seconds", type=float, required=True)
            job.add_argument("--blend", type=float, default=0.5)
            job.add_argument("--level", type=float)
            job.add_argument("--tail", type=float, default=0, help="seconds of the start again after the end, for MP3")
            job.add_argument("--stereo", action="store_true")
    for name in ("hear", "tongue"):
        jobs.add_parser(name).add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    if args.job == "say":
        say(args.take, args.out)
    elif args.job == "hits":
        hits(args.take, args.out, args.level, args.longest)
    elif args.job == "loop":
        loop(args.take, args.out, args)
    elif args.job == "tongue":
        tongue(args.files)
    else:
        hear(args.files)


if __name__ == "__main__":
    main()
