"""The ready places of assets/sets, each played once in Blender with the people and the cameras of its own note.

Nothing is drawn, so all of them take about half a minute. Skipped where Blender is missing."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLACES = sorted((HERE.parent / "assets" / "sets").glob("*.py"))
TRIAL = re.compile(
    r"^(?:[A-Z]+ = |[A-Z]+\.|camera\().*$", re.MULTILINE
)  # the lines of a note that a scene file can copy


def played(place):
    """What each camera of the note sees, and what went wrong."""
    note = place.read_text(encoding="utf-8").split('"""')[1]
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(place, folder)
        scene = Path(folder) / "scene.py"
        lines = ["from stage import *", f"from {place.stem} import *", *TRIAL.findall(note)]
        scene.write_text("\n".join(lines), encoding="utf-8")
        words = [
            "blender",
            "-b",
            "--python-exit-code",
            "1",
            "--python",
            HERE / "stage.py",
            "--",
            scene,
            folder,
            "--facts",
        ]
        ran = subprocess.run(words, capture_output=True, text=True, timeout=120)
        views = {
            one.parent.name: json.loads(one.read_text(encoding="utf-8")) for one in Path(folder).glob("*/sees.json")
        }
        return views, ran.stdout[-1500:] + ran.stderr[-1500:] if ran.returncode else ""


class Notes(unittest.TestCase):
    def test_every_note_has_the_words_for_the_plan(self):
        for place in PLACES:
            with self.subTest(place.stem):
                words = json.loads(
                    place.read_text(encoding="utf-8").split('"""')[1].split("In the plan:")[1].replace("\n", " ")
                )
                self.assertEqual(list(words), ["is", "light", "wear"])
                self.assertTrue(all(words.values()))


@unittest.skipUnless(shutil.which("blender"), "needs Blender")
class Places(unittest.TestCase):
    def test_every_place_works_with_the_people_and_cameras_of_its_note(self):
        self.assertTrue(PLACES)
        for place in PLACES:
            with self.subTest(place.stem):
                views, wrong = played(place)
                self.assertFalse(wrong)
                self.assertGreaterEqual(len(views), 2)
                for name, view in views.items():
                    seen = view["first"]
                    self.assertTrue(seen["people"], f"{name} sees nobody")
                    self.assertTrue(any(one["head_in_frame"] for one in seen["people"].values()), name)
                    self.assertGreaterEqual(len(seen["things"]), 3, f"{name} sees an empty place")


if __name__ == "__main__":
    unittest.main()
