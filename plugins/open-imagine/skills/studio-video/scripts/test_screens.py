#!/usr/bin/env python3
"""Tests for screens.py, with drawn rooms that have white monitors."""

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import screens

SIZE = (320, 180)
LEFT, RIGHT = [(60, 50), (140, 54), (138, 110), (58, 112)], [(160, 54), (240, 50), (242, 112), (162, 110)]


def write_clip(path, pictures):
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "320x180",
        "-r",
        "24",
        "-i",
        "-",
        "-crf",
        "4",
        str(path),
    ]
    subprocess.run(command, input=b"".join(np.asarray(picture).tobytes() for picture in pictures), check=True)


def room(number=0, head=False, grow=0.0):
    """Two white screens in a dark room. The camera moves towards the left one, and a head can stand in front of it."""
    picture = Image.new("RGB", SIZE, (40, 44, 50))
    draw = ImageDraw.Draw(picture)
    scale = 1 + grow * number
    for quad in (LEFT, RIGHT):
        draw.polygon([(100 + (x - 100) * scale, 82 + (y - 82) * scale) for x, y in quad], fill=(225, 232, 236))
    if head:
        draw.ellipse((90, 70, 120, 130), fill=(60, 40, 30))
    return picture


def quiet(work, *arguments):
    with contextlib.redirect_stdout(io.StringIO()):
        return work(*arguments)


class Screens(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.clip, self.corners, self.show, self.out = (
            self.root / name for name in ("clip.mp4", "corners.json", "show.json", "out.mp4")
        )
        for name, colour in (("blue", (0, 60, 255)), ("green", (0, 200, 60))):
            Image.new("RGB", (160, 100), colour).save(self.root / f"{name}.png")

    def pages(self, **more):
        self.show.write_text(json.dumps({"screens": [[[0, "blue.png"]], [[0, "green.png"]]], **more}))

    def result(self):
        quiet(screens.put, self.clip, self.corners, self.show, self.out, None)
        return list(screens.frames_of(self.out, SIZE))

    def assert_corners(self, found, wanted, delta):
        self.assertLess(np.abs(np.array(found) - np.array(wanted)).max(), delta, found)

    def test_a_locked_camera_gets_one_set_of_corners(self):
        write_clip(self.clip, [room() for _ in range(8)])
        quiet(screens.find, self.clip, self.corners, [(100, 80), (200, 80)], True)
        found = json.loads(self.corners.read_text())["screens"]
        self.assertEqual([len(track) for track in found], [1, 1])
        self.assert_corners(found[0][0], LEFT, 3)
        self.assert_corners(found[1][0], RIGHT, 3)
        self.assertTrue(self.corners.with_suffix(".jpg").exists())

    def test_a_screen_that_leaves_the_picture_moves_on_with_the_other_one(self):
        write_clip(self.clip, [room(number, grow=0.03) for number in range(24)])
        quiet(screens.find, self.clip, self.corners, [(100, 80), (200, 80)], False)
        found = json.loads(self.corners.read_text())["screens"]
        scale = 1 + 0.03 * 23
        wanted = [(100 + (x - 100) * scale, 82 + (y - 82) * scale) for x, y in RIGHT]
        self.assertGreater(wanted[1][0], SIZE[0])
        self.assert_corners(found[1][-1], wanted, 9)

    def test_the_page_lies_on_the_screen_and_the_head_stays_in_front(self):
        write_clip(self.clip, [room(head=True) for _ in range(4)])
        quiet(screens.keep, self.clip, self.corners, SIZE, [np.array([LEFT], float), np.array([RIGHT], float)])
        self.pages()
        frame = self.result()[2]
        self.assertGreater(int(frame[60, 70, 2]) - int(frame[60, 70, 0]), 150)  # the page
        self.assertGreater(int(frame[80, 200, 1]) - int(frame[80, 200, 0]), 120)  # the other page
        self.assertLess(int(frame[100, 105].max()), 90)  # the head
        self.assertLess(int(frame[20, 20].max()), 70)  # the room

    def test_the_page_takes_the_light_of_the_screen(self):
        write_clip(self.clip, [room() for _ in range(4)])
        quiet(screens.keep, self.clip, self.corners, SIZE, [np.array([LEFT], float), np.array([RIGHT], float)])
        Image.new("RGB", (160, 100), "white").save(self.root / "blue.png")
        self.pages()
        for value, wanted in zip(self.result()[1][80, 100], (225, 232, 236), strict=True):
            self.assertAlmostEqual(int(value), wanted, delta=4)

    def test_small_letters_on_a_far_screen_become_grey_and_not_dots(self):
        lines = np.zeros((800, 1280, 3), np.uint8)
        lines[:, ::2] = 255  # one white and one black line in turn, far too fine for the screen
        frame = np.full((180, 320, 3), 230, np.float32)
        shown = screens.lay_page(frame, Image.fromarray(lines), np.array(LEFT, float))[70:95, 75:125]
        self.assertLess(float(shown.max() - shown.min()), 40)

    def test_the_page_covers_the_edge_of_the_screen_until_it_fills_the_picture(self):
        page = Image.new("RGB", (64, 40), "black")
        frame = np.full((600, 1000, 3), 255, np.float32)
        near = np.array([[50, 50], [950, 50], [950, 550], [50, 550]], float)
        shown = screens.lay_page(frame, page, near, 0.7)
        self.assertLess(float(shown[300, 45].max()), 100)  # 5 pixels outside the measured corners

    def test_the_dark_frame_of_a_monitor_does_not_shine_through_the_rim_of_the_page(self):
        frame = np.zeros((600, 1000, 3), np.float32)
        frame[100:500, 200:800] = 250
        quad = np.array([[200, 100], [800, 100], [800, 500], [200, 500]], float)
        page = Image.new("RGB", (640, 400), "white")
        for pull in (0.0, 0.5):
            shown = screens.lay_page(frame.copy(), page, quad, pull)
            self.assertGreater(float(shown[300, 196:210].min()), 240)

    def test_a_dark_screen_stays_dark(self):
        frame = np.full((180, 320, 3), 20, np.float32)
        page = Image.new("RGB", (160, 100), "black")
        self.assertEqual(float(screens.lay_page(frame, page, np.array(LEFT, float)).min()), 20)

    def test_the_camera_ends_on_the_full_page(self):
        write_clip(self.clip, [room() for _ in range(12)])
        quiet(screens.keep, self.clip, self.corners, SIZE, [np.array([LEFT], float), np.array([RIGHT], float)])
        self.pages(into=0)
        frames = self.result()
        self.assertLess(int(frames[0][5, 5].max()), 70)
        for row, column in ((3, 3), (3, 316), (176, 3), (176, 316)):
            self.assertGreater(int(frames[-1][row, column, 2]) - int(frames[-1][row, column, 0]), 200)

    def test_a_later_page_waits_for_its_second(self):
        pages = [(0, self.root / "blue.png"), (2.0, self.root / "green.png")]
        self.assertEqual(screens.page_at(pages, 1.9).getpixel((5, 5)), (0, 60, 255))
        self.assertEqual(screens.page_at(pages, 2.0).getpixel((5, 5)), (0, 200, 60))
        self.assertIsNone(screens.page_at([(1.0, self.root / "blue.png")], 0.5))

    def test_a_point_beside_the_screen_is_refused(self):
        write_clip(self.clip, [room() for _ in range(3)])
        with self.assertRaisesRegex(SystemExit, "is dark"):
            quiet(screens.find, self.clip, self.corners, [(10, 10)], True)

    def test_the_number_of_screens_has_to_match(self):
        self.pages()
        with self.assertRaisesRegex(SystemExit, "pages for 2 screens"):
            screens.read_show(self.show, 1)

    def test_pages_in_any_order_show_by_their_second(self):
        self.show.write_text(json.dumps({"screens": [[[1.0, "green.png"], [0, "blue.png"]]]}))
        pages = screens.read_show(self.show, 1)["screens"][0]
        self.assertEqual(screens.page_at(pages, 1.5).getpixel((5, 5)), (0, 200, 60))

    def test_a_clip_that_is_stored_lying_down_has_its_shown_size(self):
        write_clip(self.clip, [room() for _ in range(3)])
        turned = self.root / "turned.mp4"
        command = [
            "ffmpeg",
            "-v",
            "error",
            "-display_rotation:v:0",
            "90",
            "-i",
            str(self.clip),
            "-c",
            "copy",
            str(turned),
        ]
        subprocess.run(command, check=True)
        self.assertEqual(screens.facts(turned)[:2], (180, 320))

    def test_the_take_is_never_overwritten(self):
        write_clip(self.clip, [room() for _ in range(3)])
        before = self.clip.read_bytes()
        self.pages()
        with self.assertRaisesRegex(SystemExit, "is also an input"):
            screens.main(["put", str(self.clip), str(self.corners), str(self.show), str(self.clip)])
        self.assertEqual(self.clip.read_bytes(), before)

    def test_corners_by_hand_and_pages_through_the_command_line(self):
        write_clip(self.clip, [room() for _ in range(3)])
        self.pages()
        found = self.root / "fresh" / "corners.json"
        by_hand = [
            text
            for quad in (LEFT, RIGHT)
            for text in ("--corners", ",".join(str(value) for corner in quad for value in corner))
        ]
        quiet(screens.main, ["find", str(self.clip), str(found), *by_hand])
        quiet(screens.main, ["put", str(self.clip), str(found), str(self.show), str(self.out), "--size", "640x360"])
        self.assertEqual(screens.facts(self.out)[:2], (640, 360))
        with self.assertRaisesRegex(SystemExit, "even"):
            screens.main(["put", str(self.clip), str(found), str(self.show), str(self.out), "--size", "641x361"])

    def test_a_point_outside_the_picture_is_named(self):
        with self.assertRaisesRegex(SystemExit, "outside the picture"):
            screens.follow([np.zeros((180, 320), np.uint8)], (900, 20))


if __name__ == "__main__":
    unittest.main()
