#!/usr/bin/env python3
"""Tests for beat_cut.py, with a small film made from flat colors and a tone."""

import array
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import beat_cut

SIZE = (64, 36)


def run(*words):
    return subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, words)], check=True, capture_output=True).stdout


def color_at(film, second):
    raw = run("-ss", second, "-i", film, "-frames:v", 1, "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    return max(range(3), key=lambda channel: raw[channel])


def level(film, start, stop):
    raw = run("-ss", start, "-to", stop, "-i", film, "-ac", 1, "-f", "s16le", "-")
    samples = array.array("h", raw)
    return (sum(sample * sample for sample in samples) / len(samples)) ** 0.5


class Timing(unittest.TestCase):
    def test_a_cut_moves_to_the_nearest_beat(self):
        shots = beat_cut.timed(
            {"shots": [{"still": "a", "until": 1.1}, {"still": "b", "until": 1.8}]}, [0.5, 1.0, 1.5, 2.0]
        )
        self.assertEqual([(shot["begin"], shot["end"]) for shot in shots], [(0.0, 1.0), (1.0, 2.0)])

    def test_a_shot_that_loses_its_length_is_refused(self):
        with self.assertRaisesRegex(ValueError, "shot 2 ends on the beat"):
            beat_cut.timed({"shots": [{"still": "a", "until": 1}, {"still": "b", "until": 1.1}]}, [1.0, 2.0])

    def test_a_shot_has_one_source(self):
        with self.assertRaisesRegex(ValueError, "shot 1 needs exactly one"):
            beat_cut.timed({"shots": [{"still": "a", "clip": "b", "until": 1}]}, [1.0])


class Picture(unittest.TestCase):
    def test_a_view_stays_inside_the_picture(self):
        self.assertEqual(beat_cut.window((100, 50), (0, 0, 0.5)), (0, 0, 50, 25))
        self.assertEqual(beat_cut.window((100, 50), (1, 1, 0.5)), (50, 25, 100, 50))

    def test_a_tall_picture_fills_the_frame_from_its_middle(self):
        picture = Image.new("RGB", (64, 108), "red")
        picture.paste("blue", (0, 36, 64, 72))
        self.assertEqual(beat_cut.fitted(picture, SIZE).getcolors(), [(64 * 36, (0, 0, 255))])


class Film(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        root = cls.root = pathlib.Path(cls.folder.name)
        Image.new("RGB", SIZE, "red").save(root / "red.png")
        run("-f", "lavfi", "-i", "color=c=0x00ff00:s=64x36:r=12:d=2", root / "green.mp4")
        page = root / "page"
        page.mkdir()
        for number, color in enumerate(("red", "blue", "blue")):
            Image.new("RGB", SIZE, color).save(page / f"{number:05}.jpg")
        (page / "times.json").write_text(json.dumps({"times": [0, 1, 9], "marks": {"made": 1}}))
        run("-f", "lavfi", "-i", "sine=frequency=300:duration=8", "-af", "volume=2", root / "song.wav")
        run("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", 1, root / "line.wav")
        (root / "beats.json").write_text(json.dumps({"beats": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]}))
        cls.edit = {
            "size": list(SIZE),
            "fps": 12,
            "music": "song.wav",
            "beats": "beats.json",
            "fade": 1,
            "shots": [
                {"still": "red.png", "to": [0.5, 0.5, 0.8], "until": 1.9},
                {"clip": "green.mp4", "start": 0.2, "until": 3.1},
                {"page": "page", "start": "made", "until": 6},
            ],
            "voices": [{"file": "line.wav", "at": 4, "duck": 0.2}],
        }
        cls.film = root / "film.mp4"
        beat_cut.render(cls.edit, root, cls.film)

    def test_each_shot_shows_between_its_beats(self):
        seen = [color_at(self.film, second) for second in (0.2, 1.8, 2.2, 2.8, 3.3, 5.5)]
        self.assertEqual(seen, [0, 0, 1, 1, 2, 2])

    def test_the_film_is_as_long_as_its_last_beat(self):
        words = ["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", str(self.film)]
        for seconds in subprocess.check_output(words, text=True).split():
            self.assertAlmostEqual(float(seconds), 6, delta=0.1)

    def test_the_song_goes_down_under_the_voice_and_fades_at_the_end(self):
        loud = level(self.film, 1, 3)
        self.assertAlmostEqual(level(self.film, 4.2, 4.8) / loud, 0.2, delta=0.05)
        self.assertLess(level(self.film, 5.9, 6) / loud, 0.15)

    def test_a_loud_song_keeps_its_peak_below_one_decibel(self):
        """The peak of this tone lies between the samples, where a limiter at 48 kHz does not see it."""
        run(
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='2*sin(2*PI*12000*t+PI/4)':d=8:s=48000",
            "-c:a",
            "pcm_f32le",
            self.root / "loud.wav",
        )
        edit = {**self.edit, "music": "loud.wav", "voices": []}
        beat_cut.render(edit, self.root, self.root / "loud.mp4")
        command = ["ffmpeg", "-hide_banner", "-i", str(self.root / "loud.mp4"), "-af", "ebur128=peak=true"]
        report = subprocess.run([*command, "-vn", "-f", "null", "-"], check=True, capture_output=True, text=True).stderr
        self.assertLess(float(report.rsplit("Peak:", 1)[1].split()[0]), -1)

    def test_a_clip_that_is_too_short_is_refused(self):
        edit = {**self.edit, "shots": [{"clip": "green.mp4", "until": 6}]}
        with self.assertRaisesRegex(ValueError, "too short"):
            beat_cut.render(edit, self.root, self.root / "short.mp4")

    def test_the_sound_ends_with_the_film(self):
        """A pad without a length went on in 5 of 24 runs, although a trim followed it, and wrote until the disk was full."""
        edit = {**self.edit, "voices": [], "shots": [{"still": "red.png", "until": 1}]}
        with patch.object(beat_cut.subprocess, "Popen", wraps=subprocess.Popen) as started:
            beat_cut.render(edit, self.root, self.root / "ends.mp4")
        command = started.call_args.args[0]
        self.assertIn("apad=whole_dur=1.0[mix]", command[command.index("-filter_complex") + 1])
        self.assertEqual(command[-3:], ["-t", "1.0", str(self.root / "ends.mp4")])

    def test_words_lie_over_the_shot(self):
        Image.new("RGBA", SIZE, (0, 0, 255, 255)).save(self.root / "words.png")
        edit = {**self.edit, "voices": [], "shots": [{"still": "red.png", "overlay": "words.png", "until": 1}]}
        beat_cut.render(edit, self.root, self.root / "words.mp4")
        self.assertEqual(color_at(self.root / "words.mp4", 0.5), 2)


if __name__ == "__main__":
    unittest.main()
