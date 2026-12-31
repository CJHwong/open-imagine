#!/usr/bin/env python3
"""Tests for narrate.py. A tone stands for a voice, another one for a piece of music."""

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import narrate

RATE = narrate.RATE


def tone(seconds, loud=0.2, pitch=220):
    time = np.arange(round(seconds * RATE)) / RATE
    return np.repeat((loud * np.sin(2 * np.pi * pitch * time)).astype(np.float32)[:, None], 2, 1)


def silence(seconds):
    return np.zeros((round(seconds * RATE), 2), np.float32)


def said_by(work, *arguments):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        result = work(*arguments)
    return result, said.getvalue()


class Narrate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)

    def wav(self, name, *sounds):
        narrate.write(np.concatenate(sounds), self.root / name)
        return self.root / name

    def note(self, name, value):
        (self.root / name).write_text(json.dumps(value))
        return self.root / name

    def loudness(self, sound, start, end):
        return narrate.level(sound[round(start * RATE) : round(end * RATE)])

    def test_silence_at_the_ends_goes_and_a_long_pause_gets_short(self):
        line = np.concatenate([silence(1), tone(1), silence(1.5), tone(1), silence(1)])
        out = narrate.tightened(line, 0.4)
        self.assertEqual(out.dtype, np.float32)
        self.assertAlmostEqual(len(out) / RATE, 1 + 0.4 + 1 + 0.16, delta=0.06)

    def test_a_line_goes_faster_before_the_next_one_moves(self):
        self.wav("a.wav", tone(2.2))
        self.wav("b.wav", tone(1))
        lines = [{"take": "a.wav", "at": 0, "latest": 2}, {"take": "b.wav", "at": 2, "latest": 4}]
        placed, said = said_by(narrate.lay_lines, lines, self.root, 0.4, 1.15)
        self.assertLess(len(placed[0][1]) / RATE, 2.05)
        self.assertAlmostEqual(placed[1][0], 2, delta=0.2)
        self.assertIn("speed 1.1", said)

    def test_a_line_that_is_much_too_long_pushes_the_next_and_says_so(self):
        self.wav("a.wav", tone(4))
        self.wav("b.wav", tone(1))
        lines = [{"take": "a.wav", "at": 0, "latest": 2}, {"take": "b.wav", "at": 2, "latest": 6}]
        placed, said = said_by(narrate.lay_lines, lines, self.root, 0.4, 1.15)
        self.assertAlmostEqual(placed[1][0], 4 / 1.15 + narrate.AFTER, delta=0.1)
        self.assertRegex(said, r"ends 1\.\d+ s too late")
        self.assertRegex(said, r"starts 1\.\d+ late")

    def test_a_quiet_line_stays_quieter_than_a_loud_one(self):
        quiet, loud = narrate.evened(tone(1, 0.05)), narrate.evened(tone(1, 0.4))
        self.assertLess(narrate.level(loud) - narrate.level(quiet), 10)
        self.assertGreater(narrate.level(loud) - narrate.level(quiet), 5)

    def test_two_scenes_cross_without_a_hole(self):
        self.wav("one.wav", tone(12, 0.2, 200))
        self.wav("two.wav", tone(12, 0.05, 330))
        score = [
            {"take": "one.wav", "from": 0, "to": 6, "level": -29, "fade": 0.5},
            {"take": "two.wav", "from": 6, "to": 12, "level": -29, "fade": 3, "stop": True},
        ]
        lines = [{"take": "one.wav", "at": 13, "latest": 26}]
        said_by(
            narrate.mix,
            self.note("lines.json", lines),
            self.root / "mix.wav",
            None,
            self.note("score.json", score),
            0.4,
            1.15,
        )
        sound = narrate.read(self.root / "mix.wav")
        levels = [self.loudness(sound, 1 + step / 2, 1.5 + step / 2) for step in range(22)]
        self.assertLess(max(levels) - min(levels), 2.5, levels)
        self.assertAlmostEqual(np.mean(levels), -29, delta=1.5)
        self.assertLess(self.loudness(sound, 12.1, 12.8), -70)  # the hard stop

    def test_music_steps_back_under_the_voice(self):
        self.wav("music.wav", tone(12, 0.2, 5000))
        self.wav("line.wav", tone(3, 0.2, 200))
        lines = self.note("lines.json", [{"take": "line.wav", "at": 5, "latest": 9}])
        score = self.note(
            "score.json", [{"take": "music.wav", "from": 0, "to": 11, "level": -29, "fade": 0.5, "stop": True}]
        )
        said_by(narrate.mix, lines, self.root / "mix.wav", None, score, 0.4, 1.15)
        high = narrate.read(self.root / "mix.wav", "-af", "highpass=f=3000:poles=2,highpass=f=3000:poles=2")
        self.assertAlmostEqual(self.loudness(high, 2, 4) - self.loudness(high, 6, 7.5), 6, delta=1)

    def test_a_piece_that_is_too_short_stops_with_the_missing_time(self):
        self.wav("short.wav", tone(3))
        piece = narrate.scenes([{"take": "short.wav", "from": 0, "to": 5, "level": -29, "fade": 1}])[0]
        with self.assertRaisesRegex(SystemExit, "ends 2.0 s too early"):
            narrate.play_piece(piece, self.root)

    def test_the_old_voice_goes_and_the_room_stays(self):
        noise = np.random.default_rng(1).normal(0, 0.004, (12 * RATE, 2)).astype(np.float32)
        film = noise + np.concatenate([silence(4), tone(3, 0.3), silence(5)])
        left_over = noise + np.concatenate([silence(4), tone(3, 0.02), silence(5)])
        heard = self.note("heard.json", [[4, 7, "an old line"]])
        said_by(
            narrate.bed, self.wav("film.wav", film), self.wav("left.wav", left_over), heard, self.root / "bed.wav", 0
        )
        sound = narrate.read(self.root / "bed.wav")
        self.assertLess(
            self.loudness(sound, 4.5, 6.5), narrate.level(left_over[round(4.5 * RATE) : round(6.5 * RATE)]) - 5
        )
        self.assertAlmostEqual(self.loudness(sound, 4.5, 6.5), self.loudness(sound, 9, 11), delta=4)

    def test_the_old_opening_music_goes(self):
        noise = np.random.default_rng(2).normal(0, 0.004, (12 * RATE, 2)).astype(np.float32)
        film = self.wav("film.wav", noise + np.concatenate([tone(5, 0.1), silence(7)]))
        said_by(narrate.bed, film, film, self.note("heard.json", []), self.root / "bed.wav", 5.5)
        sound = narrate.read(self.root / "bed.wav")
        self.assertAlmostEqual(self.loudness(sound, 1, 4), self.loudness(sound, 8, 11), delta=2)

    def test_the_best_part_has_no_rest_near_its_edges(self):
        take = self.wav("piece.wav", tone(4), silence(3), tone(16))
        _, said = said_by(narrate.part, take, 12)
        first = float(said.split("in", 1)[1].split(":")[0])
        self.assertGreaterEqual(first, 6.5)
        with self.assertRaisesRegex(SystemExit, "are needed"):
            narrate.part(take, 60)

    def test_a_short_bed_loses_no_line(self):
        self.wav("line.wav", tone(2))
        lines = self.note("lines.json", [{"take": "line.wav", "at": 6, "latest": 9}])
        _, said = said_by(narrate.mix, lines, self.root / "mix.wav", self.wav("bed.wav", silence(4)), None, 0.4, 1.15)
        self.assertIn("longer than the bed", said)
        self.assertGreater(self.loudness(narrate.read(self.root / "mix.wav"), 6.2, 7.8), -30)

    def test_a_separated_track_of_another_length_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "has 5.0 s and"):
            narrate.bed(
                self.wav("a.wav", tone(5)), self.wav("b.wav", tone(3)), self.note("h.json", []), self.root / "o.wav", 0
            )

    def test_the_order_of_the_list_does_not_matter(self):
        self.wav("line.wav", tone(1))
        lines = [{"take": "line.wav", "at": at, "latest": at + 2} for at in (10, 2)]
        placed, _ = said_by(narrate.lay_lines, lines, self.root, 0.4, 1.15)
        self.assertEqual([begin for begin, _ in placed], [2, 10])

    def test_a_scene_without_a_fade_and_a_very_short_take_work(self):
        self.assertEqual(narrate.scenes([{"take": "x", "from": 0, "to": 5, "level": -29}])[0]["fade"], narrate.FADE)
        self.assertGreater(len(narrate.tightened(tone(0.03), 0.4)), 0)

    def test_a_missing_take_and_an_empty_list_are_named(self):
        with self.assertRaisesRegex(SystemExit, "nothing.wav.*No such file"):
            narrate.read(self.root / "nothing.wav")
        with self.assertRaisesRegex(SystemExit, "has no lines"):
            narrate.mix(self.note("none.json", []), self.root / "mix.wav", None, None, 0.4, 1.15)

    def test_the_bed_is_never_overwritten(self):
        self.wav("line.wav", tone(1))
        bed = self.wav("bed.wav", silence(4))
        lines = self.note("lines.json", [{"take": "line.wav", "at": 1, "latest": 3}])
        with self.assertRaisesRegex(SystemExit, "is also an input"):
            said_by(narrate.mix, lines, bed, bed, None, 0.4, 1.15)


if __name__ == "__main__":
    unittest.main()
