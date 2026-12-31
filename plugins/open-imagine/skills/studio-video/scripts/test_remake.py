#!/usr/bin/env python3
"""Tests for remake.py, on a small film whose frames each have a grey of their own."""

import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import remake

RATE, FRAMES = 24, 48


def ffmpeg(*arguments):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments)], check=True)


def quiet(work, *arguments):
    """The result of a step and what it printed."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        result = work(*arguments)
    return result, said.getvalue()


class Remake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = pathlib.Path(folder.name)
        cls.film, cls.clip, cls.parts = cls.root / "film.mp4", cls.root / "clip.mp4", cls.root / "parts.json"
        # Each frame of the film is a little lighter than the one before. The full range is what a screen recorder writes.
        grey = f"color=black:s=320x180:r={RATE}:d={FRAMES / RATE},geq=lum='20+4*N':cb=128:cr=128,format=yuvj420p"
        ffmpeg(
            "-f",
            "lavfi",
            "-i",
            grey,
            "-f",
            "lavfi",
            "-i",
            "sine=f=300",
            "-shortest",
            "-color_range",
            "pc",
            "-crf",
            5,
            cls.film,
        )
        ffmpeg("-f", "lavfi", "-i", f"color=red:s=160x90:r={RATE}:d=1", "-pix_fmt", "yuv420p", cls.clip)
        cls.parts.write_text(json.dumps([{"clip": "clip.mp4", "from": 0.5, "to": 1.0}]))
        cls.new = cls.root / "new.mp4"
        quiet(remake.lay, cls.film, cls.parts, cls.new)

    def colours(self, film, *numbers):
        return [tuple(picture.getpixel((200, 100))) for _, picture in sorted(remake.pictures(film, numbers).items())]

    def test_the_new_shot_stands_on_exactly_its_frames(self):
        before, first, last, after = self.colours(self.new, 11, 12, 23, 24)
        self.assertGreater(first[0] - first[1], 150)
        self.assertGreater(last[0] - last[1], 150)
        self.assertLess(max(before) - min(before), 12)
        self.assertLess(max(after) - min(after), 12)

    def test_untouched_frames_keep_their_brightness_also_in_a_full_range_film(self):
        for old, new in zip(self.colours(self.film, 2, 30, 47), self.colours(self.new, 2, 30, 47), strict=True):
            self.assertAlmostEqual(old[0], new[0], delta=2)

    def test_the_check_accepts_the_new_film(self):
        good, said = quiet(remake.check, self.film, self.new, self.parts, self.root / "joins.jpg")
        self.assertTrue(good, said)
        self.assertIn("48 before, 48 after", said)
        self.assertTrue((self.root / "joins.jpg").exists())

    def test_the_check_finds_other_sound_a_lost_frame_and_a_changed_picture(self):
        wrong = self.root / "wrong.mp4"
        ffmpeg(
            "-i",
            self.new,
            "-f",
            "lavfi",
            "-i",
            "sine=f=500",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-vf",
            "negate",
            "-frames:v",
            FRAMES - 1,
            "-shortest",
            wrong,
        )
        good, said = quiet(remake.check, self.film, wrong, self.parts, self.root / "wrong.jpg")
        self.assertFalse(good)
        self.assertEqual(said.count("BAD"), 3, said)

    def test_one_part_alone_shows_the_same_frames(self):
        small = self.root / "only.mp4"
        quiet(remake.lay, self.film, self.parts, small, (0.75, 1.25))
        self.assertEqual(remake.facts(small)["frames"], 12)
        inside, outside = self.colours(small, 5, 6)
        self.assertGreater(inside[0] - inside[1], 150)
        self.assertAlmostEqual(outside[0], self.colours(self.film, 24)[0][0], delta=3)

    def test_one_part_that_begins_inside_a_shot_shows_the_middle_of_it(self):
        parts, small = self.root / "inside.json", self.root / "inside.mp4"
        parts.write_text(json.dumps([{"clip": "film.mp4", "from": 0, "to": 2}]))
        quiet(remake.lay, self.film, parts, small, (1, 1.5))
        self.assertAlmostEqual(self.colours(small, 0)[0][0], self.colours(self.film, 24)[0][0], delta=4)

    def test_half_speed_makes_a_short_clip_long_enough(self):
        slow = self.root / "slow.json"
        slow.write_text(json.dumps([{"clip": "clip.mp4", "from": 0, "to": 1.5, "speed": 0.5}]))
        quiet(remake.lay, self.film, slow, self.root / "slow.mp4")
        self.assertGreater(self.colours(self.root / "slow.mp4", 35)[0][0], 150)

    def test_a_short_clip_stops_with_the_missing_time_and_leaves_no_half_film(self):
        short, out = self.root / "short.json", self.root / "short.mp4"
        short.write_text(json.dumps([{"clip": "clip.mp4", "from": 0.25, "to": 1.75}]))
        with self.assertRaisesRegex(SystemExit, "ends 0.50 s before 1.75"):
            quiet(remake.lay, self.film, short, out)
        self.assertFalse(out.exists())

    def test_parts_that_overlap_are_refused(self):
        both = self.root / "both.json"
        both.write_text(
            json.dumps([{"clip": "clip.mp4", "from": 0, "to": 1}, {"clip": "clip.mp4", "from": 0.9, "to": 1.2}])
        )
        with self.assertRaisesRegex(SystemExit, "overlaps"):
            remake.read_parts(both, remake.facts(self.film))

    def test_the_page_carries_the_film_and_text_that_cannot_break_it(self):
        folder = self.root / "mark"
        quiet(remake.mark, self.film, folder, [[0, 1, "</script> hello"]], [[0.2, 0.9, "the desk"]])
        page = (folder / "index.html").read_text()
        self.assertNotIn("/*DATA*/", page)
        self.assertNotIn("</script> hello", page)
        self.assertIn("the desk", page)
        self.assertTrue((folder / "film.mp4").exists())
        self.assertTrue(list((folder / "thumbs").glob("*.jpg")))

    def test_the_film_is_never_its_own_result(self):
        copy = self.root / "copy.mp4"
        shutil.copy(self.film, copy)
        with self.assertRaisesRegex(SystemExit, "is also an input"):
            quiet(remake.lay, copy, self.parts, copy)
        self.assertEqual(copy.read_bytes(), self.film.read_bytes())

    def test_a_failed_run_keeps_the_film_that_was_there(self):
        short, out = self.root / "short2.json", self.root / "kept.mp4"
        short.write_text(json.dumps([{"clip": "clip.mp4", "from": 0.25, "to": 1.75}]))
        out.write_bytes(b"an earlier film")
        with self.assertRaises(SystemExit):
            quiet(remake.lay, self.film, short, out)
        self.assertEqual(out.read_bytes(), b"an earlier film")
        self.assertEqual(list(self.root.glob("*.part.*")), [])

    def test_a_writer_that_stops_ends_with_an_error(self):
        with self.assertRaisesRegex(SystemExit, "could not write"):
            quiet(remake.lay, self.film, self.parts, self.root / "film.unknown")

    def test_a_missing_folder_is_made(self):
        out = self.root / "fresh" / "deep" / "part.mp4"
        quiet(remake.lay, self.film, self.parts, out, (0, 0.25))
        self.assertTrue(out.exists())

    def test_seconds_in_the_wrong_order_are_refused(self):
        with self.assertRaisesRegex(SystemExit, "--only"):
            quiet(remake.lay, self.film, self.parts, self.root / "wrong-order.mp4", (1, 0.5))

    def test_the_page_never_takes_the_folder_of_the_film(self):
        folder = self.root / "own"
        folder.mkdir()
        shutil.copy(self.film, folder / "film.mp4")
        with self.assertRaisesRegex(SystemExit, "folder of its own"):
            quiet(remake.mark, folder / "film.mp4", folder, [], [])
        self.assertEqual((folder / "film.mp4").read_bytes(), self.film.read_bytes())

    def test_a_second_page_has_no_pictures_of_the_first(self):
        folder = self.root / "again"
        quiet(remake.mark, self.film, folder, [], [])
        (folder / "thumbs" / "0099.jpg").write_bytes(b"old")
        quiet(remake.mark, self.film, folder, [], [])
        self.assertFalse((folder / "thumbs" / "0099.jpg").exists())

    def test_a_film_that_is_stored_lying_down_stays_upright(self):
        tall, out = self.root / "tall.mp4", self.root / "tall-new.mp4"
        ffmpeg("-display_rotation:v:0", 90, "-i", self.film, "-c", "copy", tall)
        quiet(remake.lay, tall, self.parts, out)
        self.assertEqual([remake.facts(out)[side] for side in ("width", "height")], [180, 320])
        good, said = quiet(remake.check, tall, out, self.parts, self.root / "tall.jpg")
        self.assertTrue(good, said)

    def test_a_missing_film_is_named(self):
        with self.assertRaisesRegex(SystemExit, "nothing.mp4.*No such file"):
            remake.facts(self.root / "nothing.mp4")


if __name__ == "__main__":
    unittest.main()
