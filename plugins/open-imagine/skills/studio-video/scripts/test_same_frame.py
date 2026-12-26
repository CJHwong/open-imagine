"""An edit that kept the camera, and four that did not."""

import random
import tempfile
import unittest
from pathlib import Path

import same_frame
from PIL import Image, ImageDraw, ImageFilter


def room(seed=4):
    """A picture with many outlines: a stand-in for a photo of a room."""
    picture, dice = Image.new("RGB", (1280, 704), "#40503f"), random.Random(seed)
    brush = ImageDraw.Draw(picture)
    for _ in range(26):
        left, top = dice.randint(0, 1100), dice.randint(0, 560)
        size = (dice.randint(40, 260), dice.randint(40, 240))
        color = tuple(dice.randint(20, 235) for _ in range(3))
        brush.rectangle((left, top, left + size[0], top + size[1]), fill=color)
    return picture


def aged(picture):
    """Darker, softer and with new small things: what the last step does to a place."""
    picture = picture.point(lambda light: round(light * 0.8)).filter(ImageFilter.GaussianBlur(1))
    brush, dice = ImageDraw.Draw(picture), random.Random(1)
    for _ in range(12):
        left, top = dice.randint(0, 1200), dice.randint(0, 640)
        brush.rectangle((left, top, left + 30, top + 24), fill="#6a6350")
    return picture


class SameFrameTest(unittest.TestCase):
    def told(self, after):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / "before.png", Path(folder) / "after.png"]
            room().save(paths[0])
            after.save(paths[1])
            return same_frame.moved(*paths)

    def test_new_dirt_and_less_light_are_no_move(self):
        self.assertIsNone(self.told(aged(room())))
        self.assertIsNone(self.told(aged(room()).resize((1344, 739))), "another size of the same picture")

    def test_a_step_back_a_step_near_and_a_shift_are_named(self):
        wide = Image.new("RGB", (1280, 704), "#40503f")
        wide.paste(aged(room()).resize((1088, 598)), (96, 53))
        self.assertRegex(self.told(wide), "everything is 1[25]% smaller")
        self.assertRegex(
            self.told(aged(room()).crop((70, 38, 1210, 666)).resize((1280, 704))), "everything is (9|12)% larger"
        )
        aside = Image.new("RGB", (1280, 704), "#40503f")
        aside.paste(aged(room()), (64, 0))
        self.assertIn("5% of the width", self.told(aside))

    def test_a_photo_that_shows_more_than_its_3d_frame_is_measured(self):
        wide = Image.new("RGB", (1280, 704), "#40503f")
        wide.paste(aged(room()).resize((1050, 577)), (115, 63))
        near = aged(room()).crop((100, 55, 1180, 649)).resize((1280, 704))
        with tempfile.TemporaryDirectory() as folder:
            still = Path(folder) / "still.png"
            room().save(still)
            told = []
            for name, photo in (("wide", wide), ("same", aged(room())), ("near", near), ("other", room(seed=77))):
                photo.save(Path(folder) / f"{name}.png")
                told.append(round(same_frame.stepped_back(still, Path(folder) / f"{name}.png"), 2))
        self.assertIn(told[0], (0.15, 0.18))
        self.assertEqual(told[1:], [0, 0, 0], "a picture without the same outlines cannot be measured")

    def test_an_empty_picture_says_nothing(self):
        self.assertIsNone(self.told(Image.new("RGB", (1280, 704), "#101010")))

    def test_another_place_is_named(self):
        self.assertEqual(self.told(room(seed=77)), "it shows another part of the place")


if __name__ == "__main__":
    unittest.main()
