#!/usr/bin/env python3
"""Tests for record_page.py. They use a stand-in page, so no browser opens."""

import base64
import io
import pathlib
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import record_page


def png(width, height):
    stream = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(stream, "PNG")
    return stream.getvalue()


class Page:
    """Writes down what the recorder does."""

    def __init__(self):
        self.done = []
        self.mouse = self.keyboard = self.first = self

    def locator(self, name):
        self.done.append(("find", name))
        return self

    def wait_for(self, state):
        self.done.append(("wait", state))

    def bounding_box(self):
        return {"x": 100, "y": 50, "width": 40, "height": 20}

    def move(self, x, y):
        self.at = (x, y)

    def click(self, x, y):
        self.done.append(("click", x, y))

    def type(self, words, delay):
        self.done.append(("type", words))

    def press(self, key):
        self.done.append(("press", key))

    def wait_for_timeout(self, milliseconds):
        if milliseconds > 100:
            self.done.append(("pause", milliseconds))

    def wait_for_selector(self, name, state):
        self.done.append((state, name))


class RecordPage(unittest.TestCase):
    def test_a_wrong_step_is_named_before_a_browser_opens(self):
        with self.assertRaisesRegex(ValueError, "step 2"):
            record_page.check({"steps": [{"click": "#text"}, {"clik": "#make"}]})
        with self.assertRaisesRegex(ValueError, "step 1"):
            record_page.check({"steps": [{"click": "#text", "pause": 1}]})
        with self.assertRaisesRegex(ValueError, "same mark"):
            record_page.check({"steps": [{"mark": "made"}, {"mark": "made"}]})

    def test_the_pointer_ends_on_its_target(self):
        points = record_page.glide((0, 0), (100, 40))
        self.assertEqual(points[-1], (100, 40))
        self.assertLess(points[0][0], 100 / len(points))

    def test_a_finished_picture_takes_the_place_of_the_test_one(self):
        picture = png(32, 18)
        answer = {"images": [{"image": "data:image/png;base64," + "A" * 3000, "width": 8, "height": 8, "seed": 7}]}
        image = record_page.replaced(answer, picture)["images"][0]
        self.assertEqual(base64.b64decode(image["image"].split(",")[1]), picture)
        self.assertEqual((image["width"], image["height"], image["seed"]), (32, 18, 7))
        with self.assertRaisesRegex(ValueError, "PNG"):
            record_page.replaced(answer, b"not a picture")

    def test_steps_run_in_order_and_leave_times_and_boxes(self):
        page, marks = Page(), {}
        steps = [{"click": "#text"}, {"type": "a bird"}, {"mark": "typed"}, {"press": "Enter"}]
        steps += [{"wait_for": ".tile"}, {"wait_gone": ".waiting"}, {"pause": 1.5}]
        boxes = record_page.perform(page, record_page.check({"steps": steps}), marks)
        self.assertEqual(boxes, {"#text": [100, 50, 40, 20]})
        self.assertEqual(page.at, (120, 60))
        self.assertEqual(list(marks), ["typed"])
        self.assertEqual(
            page.done,
            [
                ("find", "#text"),
                ("wait", "visible"),
                ("click", 120, 60),
                ("type", "a bird"),
                ("press", "Enter"),
                ("visible", ".tile"),
                ("detached", ".waiting"),
                ("pause", 1500),
            ],
        )


if __name__ == "__main__":
    unittest.main()
