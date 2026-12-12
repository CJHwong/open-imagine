"""Small real encodes exercise cuts, time bases and soundtrack handling on CPU."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import join


def movie(path, shades, rate=24):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-s",
            "80x64",
            "-r",
            str(rate),
            "-pix_fmt",
            "gray",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "0",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        input=b"".join(bytes([c]) * (80 * 64) for c in shades),
        check=True,
    )


class JoinTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.a, self.b, self.track, self.out = [
            Path(folder.name) / name for name in ("A.mp4", "B.mp4", "track.wav", "out.mp4")
        ]
        movie(self.a, [20, 30, 40, 50, 60, 70, 80, 90, 100, 210])
        movie(self.b, [10, 25, 80, 90, 100, 110, 120, 130])
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.5:r=48000", str(self.track)], check=True
        )

    def test_overlap_once_with_single_track_and_no_overwrite(self):
        r = join.assemble(self.a, self.b, 6, self.out, audio=self.track)
        self.assertIn(r["cut"], [7, 8])
        self.assertEqual(r["b_start"], r["cut"] - 4)
        self.assertEqual(r["frames"], 12)
        self.assertEqual(r, json.loads(self.out.with_suffix(".json").read_text()))
        self.assertEqual(r["cut"], r["candidates"][0]["cut"])
        pixels = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(self.out), "-an", "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"]
        )
        self.assertEqual(len(pixels), 12)
        for i, c in enumerate(pixels):
            self.assertAlmostEqual(c, 20 + 10 * i, delta=3)
        with self.assertRaises(FileExistsError):
            join.assemble(self.a, self.b, 6, self.out, audio=self.track)

    def test_manual_cut_is_output_index_and_silent(self):
        r = join.assemble(self.a, self.b, 6, self.out, cut=6)
        self.assertEqual((r["cut"], r["b_start"]), (6, 2))
        self.assertIsNone(r["audio"])
        self.assertEqual(r["selection"], "manual")

    def test_invalid_ranges_and_audio_fail_without_output(self):
        for overlap, cut, audio in [(1, None, None), (8, None, None), (6, 2, None), (4, None, self.track)]:
            with self.subTest(overlap=overlap, cut=cut), self.assertRaises(ValueError):
                join.assemble(self.a, self.b, overlap, self.out, audio=audio, cut=cut)
            self.assertFalse(self.out.exists())

    def test_reject_rate_change(self):
        c = self.a.with_name("other.mp4")
        movie(c, [15] * 9, 25)
        with self.assertRaises(ValueError):
            join.assemble(self.a, c, 4, self.out)
