#!/usr/bin/env python3
"""Tests for sound_edit.py, on tones and blows with known places and levels."""

import json
import math
import pathlib
import random
import sys
import tempfile
import unittest
from array import array
from itertools import pairwise
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sound_edit
from sound_edit import RATE


def silence(seconds):
    return array("f", bytes(4 * round(seconds * RATE)))


def tone(seconds, hertz=220, level=0.2):
    return array("f", (level * math.sin(2 * math.pi * hertz * n / RATE) for n in range(round(seconds * RATE))))


def blow(level=0.5):
    """A short burst of noise that dies away, always the same one."""
    dice = random.Random(4)
    return array("f", (level * dice.uniform(-1, 1) * math.exp(-n / (0.03 * RATE)) for n in range(round(0.2 * RATE))))


class SoundEditTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)

    def write(self, name, sound, channels=1):
        """32-bit, so that the test reads back what it wrote."""
        path = self.root / name
        source = ("-f", "f32le", "-ar", RATE, "-ac", channels, "-i", "-")
        sound_edit.ffmpeg(*source, "-c:a", "pcm_f32le", path, sound=sound.tobytes())
        return path

    def say(self, parts):
        line, out = self.root / "line.json", self.root / "line.wav"
        line.write_text(json.dumps(parts))
        sound_edit.say(line, out)
        return sound_edit.decode(out)

    def test_every_sentence_keeps_its_own_level_and_pause(self):
        for name in ("shout.wav", "whisper.wav"):
            self.write(name, silence(0.6) + tone(1) + silence(0.6))
        line = self.say(
            [{"take": "shout.wav", "level": -16, "pause": 0.9}, {"take": "whisper.wav", "level": -24, "pause": 0.3}]
        )
        self.assertAlmostEqual(len(line) / RATE, 1 + 0.9 + 1 + 0.3, delta=0.03)
        first, second = line[: round(0.9 * RATE)], line[round(2.0 * RATE) : round(2.8 * RATE)]
        self.assertAlmostEqual(sound_edit.loudest(first) - sound_edit.loudest(second), 8, delta=0.5)
        self.assertLess(sound_edit.loudest(line[round(1.2 * RATE) : round(1.7 * RATE)]), -80)

    def test_a_held_pause_inside_a_sentence_gets_shorter(self):
        self.write("held.wav", tone(0.5) + silence(5) + tone(0.5))
        line = self.say([{"take": "held.wav", "level": -20, "pause": 0}])
        self.assertAlmostEqual(len(line) / RATE, 0.5 + 2.4 + 0.5, delta=0.1)

    def test_a_very_short_sentence_still_gets_its_level(self):
        self.write("no.wav", tone(0.25, level=0.02))
        line = self.say([{"take": "no.wav", "level": -20, "pause": 0}])
        self.write("long.wav", tone(2, level=0.02))
        long = self.say([{"take": "long.wav", "level": -20, "pause": 0}])
        self.assertAlmostEqual(sound_edit.loudest(line), sound_edit.loudest(long), delta=1)

    def test_a_level_is_weighted_like_an_ear(self):
        for hertz, change in ((1000, 0), (100, -19.1), (50, -30.2)):
            plain = 20 * math.log10(0.2 / math.sqrt(2))
            self.assertAlmostEqual(sound_edit.loudest(tone(1, hertz)), plain + change, delta=0.7, msg=hertz)

    def test_every_hit_becomes_one_file_that_starts_on_its_blow(self):
        take = silence(0.5) + blow() + silence(0.8) + blow(0.3) + silence(0.8) + blow(0.4) + silence(0.5)
        sound_edit.hits(self.write("knock.wav", take), self.root / "cuts", -16, 0.2)
        cuts = sorted((self.root / "cuts").iterdir())
        self.assertEqual([cut.name for cut in cuts], ["knock-01.wav", "knock-02.wav", "knock-03.wav"])
        for cut in cuts:
            sound = sound_edit.decode(cut)
            peak = max(map(abs, sound))
            first = next(at for at, value in enumerate(sound) if abs(value) > peak * 0.2)
            self.assertLess(first / RATE, 0.004)
            self.assertLessEqual(peak, 0.9)

    def test_the_level_of_a_hit_does_not_depend_on_its_take(self):
        for name, level in (("near", 0.5), ("far", 0.05)):
            sound_edit.hits(self.write(f"{name}.wav", silence(0.3) + blow(level) + silence(0.5)), self.root, -26, 0.2)
        near, far = (sound_edit.loudest(sound_edit.decode(self.root / f"{name}-01.wav")) for name in ("near", "far"))
        self.assertAlmostEqual(near, far, delta=0.5)
        self.assertAlmostEqual(near, -26, delta=1)

    def test_a_blow_that_the_end_of_the_take_tears_off_is_left_out(self):
        take = silence(0.3) + blow() + silence(0.5) + blow()[: round(0.02 * RATE)]
        sound_edit.hits(self.write("torn.wav", take), self.root / "cuts", -16, 0.2)
        self.assertEqual(len(list((self.root / "cuts").iterdir())), 1)

    def test_silence_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "nothing but silence"):
            sound_edit.hits(self.write("still.wav", silence(1)), self.root / "cuts", -16, 0.2)

    def loop(self, take, **changes):
        out = self.root / "loop.wav"
        options = {"start": 0.1, "seconds": 1, "blend": 0.2, "level": None, "tail": 0, "stereo": False} | changes
        sound_edit.loop(take, out, SimpleNamespace(**options))
        return sound_edit.decode(out, 2 if options["stereo"] else 1)

    def test_a_hum_goes_round_without_a_step(self):
        # 97.3 Hz does not fit into one second, so a plain cut would jump.
        body = self.loop(self.write("hum.wav", tone(2, 97.3)))
        steps = [abs(b - a) for a, b in pairwise(body)]
        self.assertLess(abs(body[0] - body[-1]), 2 * max(steps))
        self.assertAlmostEqual(len(body) / RATE, 1, delta=sound_edit.SEARCH + 0.001)

    def test_the_tail_repeats_the_start_for_a_player_with_a_gap(self):
        body = self.loop(self.write("hum.wav", tone(2, 97.3)), tail=0.25)
        size = len(body) - round(0.25 * RATE)
        for at in range(0, round(0.2 * RATE), 501):
            self.assertAlmostEqual(body[at], body[size + at], delta=0.001)

    def test_a_loop_can_keep_two_channels(self):
        mono = tone(2, 97.3)
        both = array("f", (value for pair in zip(mono, (value / 2 for value in mono), strict=True) for value in pair))
        body = self.loop(self.write("wide.wav", both, 2), stereo=True)
        self.assertAlmostEqual(max(body[0::2]) / max(body[1::2]), 2, delta=0.05)

    def test_a_take_that_is_too_short_for_the_blend_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "too early"):
            self.loop(self.write("short.wav", tone(1)))

    def spoken(self, name, low, high, voiced=False):
        """Six hisses in one band, like the s sounds of a sentence, with or without a voice over them."""
        dice = random.Random(7)
        noise = array("f", (dice.uniform(-0.3, 0.3) for _ in range(round(0.1 * RATE))))
        path = self.write(name, (noise + tone(0.1, 200, 0.4)) * 6)
        band = f"highpass=f={low},highpass=f={low},lowpass=f={high},lowpass=f={high}"
        sound = sound_edit.decode(path, filters=band)
        if voiced:
            sound = array("f", (a + b for a, b in zip(sound, tone(1.2, 200, 0.4), strict=True)))
        return self.write(name, sound)

    def test_a_high_hiss_is_a_flat_tongue_and_a_low_one_is_curled(self):
        flat, curled = self.spoken("flat.wav", 6000, 10000), self.spoken("curled.wav", 2500, 4000)
        self.assertGreater(sound_edit.hiss(flat)[0], sound_edit.FLAT)
        self.assertLess(sound_edit.hiss(curled)[0], sound_edit.CURLED)
        self.assertGreaterEqual(sound_edit.hiss(flat)[1], sound_edit.ENOUGH)

    def test_a_sound_with_a_voice_in_it_is_no_hiss(self):
        self.assertEqual(sound_edit.hiss(self.spoken("vowels.wav", 6000, 10000, voiced=True))[1], 0)

    def test_silence_has_no_tongue(self):
        self.assertEqual(sound_edit.hiss(self.write("still.wav", silence(1))), (0, 0))

    def test_ffmpeg_speaks_when_it_fails(self):
        with self.assertRaisesRegex(SystemExit, "No such file"):
            sound_edit.decode(self.root / "missing.wav")


if __name__ == "__main__":
    unittest.main()
