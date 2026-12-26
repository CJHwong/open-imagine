#!/usr/bin/env python3
"""Tests for music_map.py, with a waltz made of clicks and tones."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import music_map

BPM, METER = 98.3, 3
BEAT, START = 60 / BPM, 0.27  # the first beat of the song. The first bar begins on its second beat.


def waltz(out, seconds=24):
    """A low note on every beat, the strongest at the start of a bar, a hiss halfway between, and silence in the last bars."""
    place = f"mod(t-{START}+{BEAT},{BEAT})"
    number = f"mod(floor((t-{START})/{BEAT})+3000,{METER})"
    low = f"if(lt({place},0.09),(0.25+0.45*eq({number},1))*sin(2*PI*70*t),0)"
    hiss = f"if(lt(mod({place}+{BEAT / 2},{BEAT}),0.05),0.18*(random(0)-0.5),0)"
    sound = f"if(lt(t,{seconds - 5})*gt(t,{START}),{low}+{hiss},0)"
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{sound}':d={seconds}:s=44100", str(out)]
    subprocess.run(command, check=True)


class Song(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = pathlib.Path(cls.folder.name)
        cls.song = cls.root / "song.wav"
        waltz(cls.song)
        cls.facts = music_map.beats_of(cls.song, 97, METER)

    def test_the_tempo_is_the_real_one_and_not_the_ordered_one(self):
        """Ordered at 97, played at 98.3. After half a minute that is two thirds of a beat."""
        self.assertAlmostEqual(self.facts["bpm"], BPM, delta=0.15)

    def test_the_beats_stand_on_the_low_notes_and_not_between_them(self):
        late = [(beat - START) / BEAT % 1 for beat in self.facts["beats"][:25]]
        self.assertTrue(all(min(one, 1 - one) < 0.06 for one in late), late)

    def test_a_bar_starts_on_the_strongest_low_note(self):
        self.assertAlmostEqual(self.facts["bars"][0], START + BEAT, delta=0.03)
        self.assertAlmostEqual(self.facts["bars"][1] - self.facts["bars"][0], METER * BEAT, delta=0.01)

    def test_the_bars_can_start_on_another_beat(self):
        moved = music_map.beats_of(self.song, 97, METER, first=2)
        self.assertAlmostEqual(moved["bars"][0], START + 2 * BEAT, delta=0.03)
        self.assertEqual(moved["beats"], self.facts["beats"])

    def test_every_bar_tells_how_loud_it_is(self):
        bars = music_map.shape_of(self.song, self.facts["bars"])
        self.assertEqual((bars[0]["bar"], bars[0]["at"], bars[1]["bar"]), (0, 0.0, 1))
        self.assertEqual(max(bar["db"] for bar in bars), 0)
        self.assertGreater(bars[3]["db"], -2)
        self.assertLess(bars[-1]["db"], -60)
        self.assertGreater(len(music_map.told(bars[3])), len(music_map.told(bars[-1])))

    def test_the_picture_has_a_line_on_every_beat_and_the_low_notes_at_the_bottom(self):
        page = self.root / "maps/song.png"
        facts = music_map.read(self.song, page, 97, METER)
        self.assertEqual(json.loads((self.root / "beats.json").read_text()), facts)
        with Image.open(page) as picture:
            wide, high = picture.size
            rows = high // (music_map.ROW[1] + 6)
            self.assertEqual((wide, rows), (music_map.ROW[0], 2))
            lines = sum(picture.getpixel((x, 60)) == (255, 210, 63) for x in range(wide))
            bright = [sum(sum(picture.getpixel((x, y))) for x in range(0, wide, 7)) for y in (90, 225)]
        self.assertGreaterEqual(lines, 2 * 8)
        self.assertGreater(bright[1], 2 * bright[0])


if __name__ == "__main__":
    unittest.main()
