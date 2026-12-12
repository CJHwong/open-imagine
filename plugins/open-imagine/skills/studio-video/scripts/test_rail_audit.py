"""Check the one-rail measurement on small synthetic window frames."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import rail_audit


def window(*positions):
    frame = Image.new("L", (80, 120), 245)
    for pos in positions:
        frame.paste(20, (0, pos, 80, pos + 12))
    frame.paste(20, (34, 0, 46, 120))
    return frame


class RailTest(unittest.TestCase):
    def test_visibility_and_frame_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.mkv"
            images = (window(24), window(48), window(24, 64), Image.new("L", (80, 120), 40))
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "rawvideo",
                    "-s",
                    "80x120",
                    "-pix_fmt",
                    "gray",
                    "-i",
                    "-",
                    "-an",
                    "-c:v",
                    "ffv1",
                    str(path),
                ],
                input=b"".join(image.tobytes() for image in images),
                check=True,
            )
            result = rail_audit.audit(path, (0, 0, 80, 120), 1, 3)
            self.assertEqual(result["possible_extra_rail"], [2])
            self.assertEqual(result["insufficient_visibility"], [3])
            self.assertGreater(result["peak_columns"], 60)
            with self.assertRaises(ValueError):
                rail_audit.audit(path, (0, 0, 80, 120), 1, 4)
            with self.assertRaises(ValueError):
                rail_audit.audit(path, (10, 0, 80, 120), 0, 4)

    def test_thin_lines_do_not_create_a_second_bar(self):
        image = window(42)
        image.paste(0, (0, 72, 80, 75))
        visible, doubled = rail_audit.bands(image)
        self.assertGreater(visible, 60)
        self.assertEqual(doubled, 0)

    def test_invalid_regions(self):
        for region in ((-1, 0, 80, 120), (0, 0, 10, 120), (0, 0, 80, 20)):
            with self.assertRaises(ValueError):
                rail_audit.audit("unused", region, 0, 3)
        with self.assertRaises(ValueError):
            rail_audit.bands(window(), threshold=0)
