"""The plan becomes the right jobs, the right words and the right cut. No model, no network, no Blender."""

import argparse
import io
import json
import math
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager, nullcontext, redirect_stdout
from operator import mul
from pathlib import Path
from unittest.mock import patch

import film
from PIL import Image

MAN = {
    "name": "Ahe",
    "is": "a man of 68",
    "them": "him",
    "hair": "grey hair",
    "top": "a white T-shirt",
    "shoes": "old shoes",
}
CAT = {"is": "an orange cat", "them": "it", "looks": "a white muzzle", "likeness": "the fur"}


def person(x=0.5, **facts):
    plain = {"x": x, "from": "the top of the head", "to": "the hips", "faces": "faces the camera"}
    return plain | {"head_in_frame": True, "hidden_by": None, "tall": 1.8, "head": 0.3} | facts


def seen(**people):
    return {"people": people, "things": [{"name": "steel counter", "x": 0.2, "share": 0.1}]}


PLAN = {
    "format": "16:9",
    "look": "35 mm film",
    "cast": {"AHE": MAN, "CAT": CAT},
    "places": {
        "shop": {"is": "a noodle shop", "light": "Warm light from above"},
        "street": {"is": "a wet street", "light": "Blue light"},
    },
    "scenes": {"night": {"place": "shop", "sound": "Rain"}},
    "shots": {
        "S02": {
            "scene": "night",
            "seconds": 1.2,
            "stage": False,
            "why": "The notice, torn.",
            "photo": "A torn notice.",
            "photo_from": ["S03"],
        }
        | {"camera": "A close shot, the camera holds still.", "action": "A hand tears it."},
        "S01": {
            "scene": "night",
            "seconds": 2,
            "why": "He sees the cat.",
            "photo": "He smiles.",
            "action": "{AHE} looks at {CAT}.",
        },
        "S03": {
            "scene": "night",
            "seconds": 1.5,
            "stage": False,
            "photo": "A notice.",
            "camera": "A close shot.",
            "action": "Rain runs down.",
        },
    },
}


STUDIO = film.live.Server("http://studio.test")


class FilmCase(unittest.TestCase):
    def setUp(self):
        no_editor = patch.object(
            film.review, "SETTLE_SECONDS", 0
        )  # nobody else saves these files, so no wait after a write
        no_editor.start()
        self.addCleanup(no_editor.stop)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        no_queue = patch.object(film, "TURNS", self.root)
        no_queue.start()
        self.addCleanup(no_queue.stop)
        self.plan = json.loads(json.dumps(PLAN))
        self.staged = {"shot": "S01", "frames": 90, "camera": "at eye level. The camera holds still."}
        self.staged |= {
            "first": seen(AHE=person()),
            "middle": seen(AHE=person()),
            "last": seen(AHE=person(), CAT=person(0.8, to="the body")),
        }
        assets = [
            {"id": name, "kind": "character", "versions": [self.portrait(name)], "selected": "v001"}
            for name in ("AHE", "CAT")
        ]
        data = {"schema_version": 1, "id": "f", "revision": 1, "title": "The Last Bowl", "brief": "", "settings": {}}
        self.save(
            "project.json", data | {"status": "new", "blockers": [], "assets": assets, "shots": [], "history": []}
        )
        self.open()

    @staticmethod
    def portrait(name):
        """The record of a portrait. No test needs the picture itself unless it says so."""
        return {
            "id": "v001",
            "image": f"02-cast/{name}/v001/portrait.png",
            "review_status": "unreviewed",
            "inputs": [],
            "notes": "",
        }

    def folder(self, path):
        (self.root / path).mkdir(parents=True, exist_ok=True)
        return self.root / path

    def save(self, path, content):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(json.dumps(content))

    def open(self):
        self.save(film.PLAN, self.plan)
        self.save(f"{film.STAGE}/S01/sees.json", self.staged)
        (self.root / film.STAGE / "S01/guide.mp4").touch()
        self.film = film.Film(self.root / "project.json")
        film.register(self.film)
        return self.film

    def node(self, shot, project=None):
        return next(one for one in (project or self.film).data["shots"] if one["id"] == shot)

    def record(self, name, version):
        """What the runner writes into the project after a job."""
        data = self.film.data
        node = next(one for one in data["assets"] if one["id"] == name)
        node["versions"].append(version | {"review_status": "unreviewed", "inputs": [], "notes": ""})
        self.save("project.json", data)

    def add_take(self, shot, version, **facts):
        data = self.film.data
        node = next(one for one in data["shots"] if one["id"] == shot)
        clip = {"id": version, "video": f"06-shots/{shot}/{version}/clip.mp4", "render_status": "complete"}
        node["versions"].append(clip | {"review_status": "unreviewed", "inputs": [], "notes": ""} | facts)
        self.save("project.json", data)

    def run_step(self, step, *shots, **options):
        plain = {"shots": list(shots), "again": False, "takes": 1, "draft": False, "close": False}
        plain |= {"seed": 5, "server": None, "mend": None, "own": None, "pick": None}
        jobs = []

        def made(_, project, job):
            path = self.root / job["out"]
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".png":
                Image.new("RGB", (32, 18), "#404040").save(path)
            else:
                path.write_bytes(b"made")
            if path.name == "portrait.png":
                self.record(job["asset"], {"id": path.parent.name, "image": job["out"]})
            jobs.append(job)

        with (
            patch.object(film.runner, "run_job", made),
            patch.object(film.live, "server_of", lambda *_: STUDIO),
            patch.object(film, "board", lambda *_, **__: ""),
            patch.object(film, "sheet_of", lambda *_: None),
        ):
            step(self.film, argparse.Namespace(**plain | options))
        return jobs


class Plan(FilmCase):
    def test_shots_stand_back_to_back_in_the_order_of_the_plan(self):
        places = [(shot["id"], shot["start"], shot["duration"]) for shot in self.film.data["shots"]]
        self.assertEqual(places, [("S02", 0.0, 1.2), ("S01", 1.2, 2), ("S03", 3.2, 1.5)])

    def test_a_spoken_line_reaches_the_editor_once(self):
        self.plan["shots"]["S01"]["say"] = {
            "who": "AHE",
            "line": "給你吧。",
            "how": "softly",
            "voice": "04-sound/L1/v001/line.wav",
        }
        (line,) = self.node("S01", self.open())["dialogue"]
        self.assertEqual((line["speaker"], line["line"], line["in_clip"]), ("Ahe", "給你吧。", False))
        self.add_take("S01", "v001")
        film.register(self.film)
        self.assertTrue(self.node("S01")["dialogue"][0]["in_clip"], "the take speaks it, so the recording stays quiet")

    def test_a_line_from_outside_the_picture_is_always_the_recording(self):
        self.plan["cast"]["BOSS"] = {"name": "Boss", "is": "a voice on the phone"}
        self.plan["shots"]["S01"]["say"] = {"who": "BOSS", "line": "Come home.", "voice": "04-sound/L1/v001/line.wav"}
        self.open()
        self.add_take("S01", "v001")
        film.register(self.film)
        self.assertFalse(self.node("S01")["dialogue"][0]["in_clip"])
        with patch("builtins.print"):
            (job,) = self.run_step(film.shoot, "S01", again=True)
        self.assertNotIn("audio", job, "a voice from outside must not move the mouth in the picture")
        self.assertIn("Nobody in the picture speaks", job["request"]["prompt"])

    def test_a_voice_that_is_not_recorded_yet_is_no_file_of_the_line(self):
        self.plan["sounds"] = {"L1": {"say": "給你吧。", "how": "softly"}}
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "給你吧。", "voice": "L1"}
        self.assertNotIn("audio", self.node("S01", self.open())["dialogue"][0])

    def test_what_the_producer_wrote_stays_until_the_plan_says_the_same(self):
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "plan line"}
        self.open()
        data = self.film.data
        mine = next(one for one in data["shots"] if one["id"] == "S01")
        mine |= {
            "purpose": "The producer's words",
            "duration": 3,
            "dialogue": [{**mine["dialogue"][0], "line": "their line"}],
        }
        self.save("project.json", data)
        self.plan["shots"]["S01"] |= {"why": "Another plan", "seconds": 2.2}
        self.plan["shots"]["S02"]["why"] = "A new reason."
        with patch("builtins.print") as told:
            self.open()
        kept = self.node("S01")
        self.assertEqual((kept["purpose"], kept["duration"]), ("The producer's words", 3))
        self.assertEqual(kept["dialogue"][0]["line"], "their line")
        self.assertEqual(self.node("S02")["purpose"], "A new reason.", "a shot nobody touched follows the plan")
        self.assertEqual(self.node("S03")["start"], 1.2 + 3, "the shots stay back to back")
        said = " ".join(str(call.args[0]) for call in told.call_args_list)
        self.assertRegex(said, "S01: .*their line")

    def test_a_line_that_left_the_plan_leaves_the_editor(self):
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "plan line"}
        self.open()
        del self.plan["shots"]["S01"]["say"]
        self.assertEqual(self.node("S01", self.open())["dialogue"], [])

    def test_the_words_of_a_shot_made_in_the_editor_stay(self):
        (self.root / film.PLANNED).unlink()
        data = self.film.data
        data["shots"][0]["purpose"] = "Written by hand"
        self.save("project.json", data)
        with patch("builtins.print"):
            film.register(self.film)
        self.assertEqual(self.film.data["shots"][0]["purpose"], "Written by hand")

    def test_an_insert_is_filmed_a_little_longer_than_its_place_in_the_film(self):
        for seconds, frames in ((1.2, 73), (2.5, 73), (5, 141), (20, film.MOST)):
            self.plan["shots"]["S03"]["seconds"] = seconds
            self.assertEqual(self.open().frames("S03"), frames, seconds)

    def test_an_insert_gets_a_length_the_model_makes(self):
        self.plan["shots"]["S03"]["clip_seconds"] = 4
        frames = self.open().frames("S03")
        self.assertGreaterEqual(frames, 96)
        self.assertEqual((frames - film.FEWEST) % film.STEP, 0)

    def test_an_unknown_shot_is_named(self):
        with self.assertRaisesRegex(SystemExit, "S99"):
            self.film.shots(["S99"])

    def test_the_project_knows_the_shape_of_the_film(self):
        """The review page and the editor read the project, and only the plan says that a film is upright."""
        self.assertEqual(self.film.data["settings"]["aspect_ratio"], "16:9")
        self.plan["format"] = "9:16"
        self.assertEqual(self.open().data["settings"]["aspect_ratio"], "9:16")

    def test_a_shot_staged_in_another_shape_is_staged_again(self):
        self.staged["size"] = [1280, 704]
        self.assertEqual(self.open().sees("S01")["frames"], 90)
        self.plan["format"] = "9:16"
        with self.assertRaisesRegex(SystemExit, "S01 .*9:16.*stage"):
            self.open().sees("S01")


class Words(FilmCase):
    def test_a_photo_names_only_what_the_frame_shows(self):
        words = film.photo_words(self.film, "S01")
        self.assertIn("grey hair, a white T-shirt", words)
        self.assertNotIn("old shoes", words)
        self.assertIn("cuts him at the thighs", words)
        self.assertIn("steel counter at the left", words)

    def test_a_piece_of_somebody_at_the_edge_is_said_too_and_gets_no_portrait(self):
        self.staged["first"] = seen(AHE=person(), CAT=person(0.97, edge=True, head_in_frame=False))
        self.open()
        words = film.photo_words(self.film, "S01")
        self.assertIn("At the right edge the frame cuts off the stand-in of an orange cat", words)
        self.assertEqual(film.photo_steps(self.film, "S01")[0][2][:-1], ["02-cast/AHE/v001/portrait.png"])

    def test_letters_are_always_named_and_things_of_one_name_count_together(self):
        big = [{"name": f"wall {number}", "x": 0.5, "share": 0.09} for number in range(7)]
        strips = [{"name": "menu strips", "x": x, "share": 0.05} for x in (0.1, 0.2, 0.3)]
        sign = {"name": 'a sign with the letters "麵"', "x": 0.9, "share": 0.001}
        words = film.things_words({"things": [*big, {"name": "cup", "x": 0.5, "share": 0.06}, *strips, sign]})
        self.assertTrue(
            words.startswith(
                'a sign with the letters "麵" at the right, menu strips at the left, wall 0 in the middle'
            ),
            words,
        )
        self.assertNotIn("cup", words)

    def test_a_counter_in_front_is_not_the_edge_of_the_frame(self):
        self.staged["first"] = self.staged["middle"] = seen(AHE=person(covered_below_by="steel counter", tall=0.2))
        words = film.photo_words(self.open(), "S01")
        self.assertIn("The steel counter stands in front and hides all of him below the thighs.", words)
        self.assertNotIn("lower edge", words)
        self.assertIn("A wide shot at eye level.", film.shot_words(self.film, "S01", ["AHE"]))

    def test_a_prop_whose_words_begin_with_an_article_reads_like_any_other(self):
        """A photo was asked for with "The a cup of tea stands in front"."""
        self.staged["first"] = seen(AHE=person(0.4, covered_below_by="a cup of tea", holds=["an old radio"]))
        words = film.photo_words(self.open(), "S01", ["AHE"])
        self.assertIn("The cup of tea stands in front", words)
        self.assertIn("and holds the old radio", words)

    def test_an_actor_or_a_nameless_prop_can_cover_somebody(self):
        for cover, words in (("CAT", "The orange cat stands"), ("something", "Something stands")):
            self.staged["first"] = seen(AHE=person(covered_below_by=cover))
            self.assertIn(f"{words} in front and hides all of him", film.photo_words(self.open(), "S01"))

    def test_a_full_stop_in_the_plan_does_not_come_twice(self):
        self.plan["look"], self.plan["places"]["shop"]["light"] = "35 mm film.", "Warm light from above. "
        for words in (film.photo_words(self.open(), "S01"), film.shot_words(self.film, "S01", [])):
            self.assertNotIn("..", words)
            self.assertNotIn(". .", words)

    def test_a_place_without_a_word_about_its_past_is_named_once(self):
        """The close photos of a noodle shop stayed a clean 3D set because only the wide camera had `wear` in its place."""
        for wear, times in ((None, 1), ("", 0), ("Cables hang down.", 0)):
            self.plan["places"]["shop"] |= {} if wear is None else {"wear": wear}
            with self.subTest(wear=wear), patch("builtins.print") as told:
                film.words(self.open(), argparse.Namespace(shots=["S01", "S03", "S01"]))
                said = [str(call.args[0]) for call in told.call_args_list if call.args]
                self.assertEqual(sum(line.startswith('shop: no "wear"') for line in said), times)

    def test_the_prompts_of_every_named_shot_are_printed(self):
        with patch("builtins.print") as told:
            film.words(self.film, argparse.Namespace(shots=["S01", "S03"]))
        text = "\n".join(str(call.args[0]) for call in told.call_args_list if call.args)
        self.assertIn("SHOT S01", text)
        self.assertIn("SHOT S03", text)

    def test_a_camera_that_looks_elsewhere_gets_that_place_and_its_light(self):
        self.assertIn("The place is a noodle shop.", film.photo_words(self.film, "S01"))
        self.plan["shots"]["S01"]["place"] = "street"
        self.open()
        for words in (film.photo_words(self.film, "S01"), film.shot_words(self.film, "S01", [])):
            self.assertIn("a wet street", words)
            self.assertIn("Blue light", words)

    def test_a_place_can_be_plain_words_with_the_light_of_its_scene(self):
        self.plan["scenes"]["night"] = {"place": "a small boat", "light": "Fog", "sound": "Waves"}
        self.assertEqual(self.open().place("S01"), {"is": "a small boat", "light": "Fog"})

    def test_words_that_name_what_the_camera_does_not_see_are_found(self):
        self.save(
            f"{film.STAGE}/S02/sees.json",
            {
                **self.staged,
                "first": {"people": {}, "things": [{"name": "hanging lamp with a bulb", "x": 0.5, "share": 0.1}]},
            },
        )
        self.plan["shots"]["S02"].pop("stage")
        self.assertEqual(film.too_wide(self.open(), "S01"), [])
        self.plan["shots"]["S01"]["photo"] = "He smiles under two lamps at the counter."
        self.assertEqual(film.too_wide(self.open(), "S01"), ["lamp"])

    def test_the_thing_itself_counts_not_the_end_of_its_words_and_not_another_one_of_its_kind(self):
        far = [
            {"name": name, "x": 0.5, "share": 0.1} for name in ("blue hills along the coast", "grey sky above roofs")
        ]
        self.save(f"{film.STAGE}/S02/sees.json", self.staged | {"first": {"people": {}, "things": far}})
        self.plan["shots"]["S02"].pop("stage")
        self.plan["shots"]["S01"]["photo"] = "He looks at the sky over the coast and the roofs."
        self.staged["first"]["things"].append({"name": "orange sky", "x": 0.5, "share": 0.3})
        self.assertEqual(film.too_wide(self.open(), "S01"), [])
        self.plan["shots"]["S01"]["photo"] = "He looks at the hills."
        self.assertEqual(film.too_wide(self.open(), "S01"), ["hills"])

    def test_one_shot_can_go_on_while_the_others_of_its_scene_are_not_staged_yet(self):
        self.plan["shots"]["S04"] = self.plan["shots"]["S01"] | {"photo": "He waits."}
        self.assertEqual(film.too_wide(self.open(), "S01"), [])
        self.assertEqual(len(film.photo_steps(self.film, "S01")), 1)

    def test_an_object_in_the_cast_brings_no_hands_and_no_face_into_the_picture(self):
        self.plan["cast"]["AHE"] = {
            "is": "a small round robot",
            "looks": "white, one blue light",
            "likeness": "the scratches",
        }
        opened = self.open()
        words = film.photo_words(opened, "S01")
        self.assertIn("in exactly the same place, size and direction. The stand-in", words)
        self.assertNotIn("fingers", words)
        self.assertIn("a small round robot, white, one blue light", words)
        ((_, given, _),) = film.photo_steps(opened, "S01")
        self.assertIn("exactly the one of Image 1: take the scratches from there", given)
        self.assertIn("the whole of it in the frame", film.portrait_words(opened, "AHE"))

    def test_from_behind_a_robot_is_told_by_its_back(self):
        """`looks` names the lamp at the front, and the picture model painted a second front on the back."""
        robot = {"is": "a small round robot", "looks": "white, one blue light", "back": "plain white with a flap"}
        self.plan["cast"]["AHE"], behind = robot, seen(AHE=person(faces="seen from behind, turned to frame left"))
        self.staged["first"] = behind
        words = film.photo_words(self.open(), "S01")
        self.assertIn("a small round robot, plain white with a flap, seen from behind", words)
        self.assertNotIn("blue light", words)
        turns = film.shot_words(self.film, "S01", [])
        self.assertIn("a small round robot, white, one blue light, from behind: plain white with a flap.", turns)
        self.staged |= {"middle": behind, "last": behind}
        self.assertNotIn("blue light", film.shot_words(self.open(), "S01", []))

    def test_what_somebody_wears_on_the_head_leaves_the_clothes_in_the_words(self):
        self.plan["cast"]["AHE"]["wears"] = "round glasses"
        words = film.photo_words(self.open(), "S01")
        self.assertIn("grey hair, round glasses, a white T-shirt", words)

    def test_a_head_that_looks_away_is_named_apart_from_the_body(self):
        self.staged["first"] = seen(AHE=person(faces="in profile, faces frame left", body="faces the camera"))
        words = film.photo_words(self.open(), "S01")
        self.assertIn("the body faces the camera, the head in profile, faces frame left.", words)

    def test_a_bent_head_and_the_direction_of_the_eyes_are_in_the_words(self):
        self.staged["first"] = seen(AHE=person(nod="bent down", looks="down and to frame left"))
        words = film.photo_words(self.open(), "S01")
        self.assertIn("faces the camera, the head bent down, looking down and to frame left.", words)
        self.staged["first"] = seen(AHE=person(nod=None, looks=None))
        self.assertIn("a white T-shirt, faces the camera.", film.photo_words(self.open(), "S01"))

    def test_what_somebody_holds_is_in_the_words(self):
        self.staged["first"] = seen(AHE=person(holds=["brown box"]), CAT=person(0.8, holds=[]))
        words = film.photo_words(self.open(), "S01")
        self.assertIn("faces the camera, and holds the brown box.", words)
        self.assertEqual(words.count("and holds"), 1)
        self.staged["first"] = seen(AHE=person(holds=["bowl", "spoon"]))
        self.assertIn("and holds the bowl and the spoon.", film.photo_words(self.open(), "S01"))

    def test_a_portrait_goes_along_with_every_face_the_camera_sees(self):
        still = f"{film.STAGE}/S01/first.png"
        for facts in (
            {"faces": "seen from behind"},
            {"hidden_by": "wall"},
            {"head_in_frame": False, "from": "the neck"},
        ):
            with self.subTest(facts=facts):
                self.staged["first"] = seen(AHE=person(**facts))
                ((_, words, given),) = film.photo_steps(self.open(), "S01")
                self.assertEqual(given, [still])
                self.assertTrue(words.startswith(film.PHOTOGRAPH))
        self.staged["first"] = seen(AHE=person(head=0.06))
        self.assertEqual(film.photo_steps(self.open(), "S01")[0][2], ["02-cast/AHE/v001/portrait.png", still])

    def test_the_3d_frame_comes_last_because_the_last_picture_gives_the_shape(self):
        self.staged["first"] = seen(AHE=person(0.3), CAT=person(0.8))
        ((step, words, given),) = film.photo_steps(self.open(), "S01")
        portraits = ["02-cast/AHE/v001/portrait.png", "02-cast/CAT/v001/portrait.png"]
        self.assertEqual((step, given), ("photo", [*portraits, f"{film.STAGE}/S01/first.png"]))
        self.assertIn(
            "Image 1 is a portrait of a man of 68. Image 2 is a portrait of an orange cat. Image 3 is the 3D", words
        )
        self.assertIn("exactly the one of Image 1: take the face, the hair and the age from there", words)
        self.assertIn("exactly the one of Image 2: take the fur from there", words)

    def test_nobody_stares_into_the_camera_unless_the_stage_says_so(self):
        self.staged["first"] = seen(AHE=person(looks="down"))
        self.assertIn("Nobody looks into the camera.", film.photo_steps(self.open(), "S01")[0][1])
        self.staged["first"] = seen(AHE=person(looks="into the camera"))
        self.assertNotIn("Nobody looks into the camera.", film.photo_steps(self.open(), "S01")[0][1])

    def test_a_head_in_profile_gets_the_portrait_from_its_own_side(self):
        self.staged["first"] = seen(AHE=person(faces="in profile, faces frame left"))
        (self.root / "02-cast/AHE/v001").mkdir(parents=True)
        self.assertEqual(film.photo_steps(self.open(), "S01")[0][2][0], "02-cast/AHE/v001/portrait.png")
        (self.root / "02-cast/AHE/v001/side-left.png").touch()
        self.assertEqual(film.photo_steps(self.open(), "S01")[0][2][0], "02-cast/AHE/v001/side-left.png")

    def insert(self, **facts):
        """The one picture of an insert, made with real portraits, which are not as wide as the film."""
        for name in ("AHE", "CAT"):
            Image.new("RGB", (64, 64)).save(self.folder(f"02-cast/{name}/v001") / "portrait.png")
        self.plan["shots"]["S03"] |= facts
        ((step, words, given),) = film.photo_steps(self.open(), "S03")
        self.assertEqual(step, "photo")
        return words, given

    def test_an_insert_that_shows_somebody_gets_the_portraits_and_an_empty_canvas_for_the_shape(self):
        self.assertEqual(self.insert()[1], [])
        words, given = self.insert(who=["AHE", "CAT"])
        self.assertEqual(given[:2], ["02-cast/AHE/v001/portrait.png", "02-cast/CAT/v001/portrait.png"])
        self.assertIn("The man of 68 is exactly the one of Image 1", words)
        self.assertIn("The orange cat is exactly the one of Image 2", words)
        self.assertIn("Image 3 is an empty canvas", words)
        with Image.open(self.root / given[2]) as canvas:
            self.assertEqual(canvas.size, self.film.size())

    def test_a_portrait_the_plan_already_gives_is_not_given_twice(self):
        words, given = self.insert(who=["AHE"], photo_from=["AHE", "S02"])
        self.assertEqual(given, ["02-cast/AHE/v001/portrait.png", None], "the photo of S02 is still to come")
        self.assertNotIn("is exactly the one of", words)
        self.assertNotIn("canvas", words)

    def test_pictures_of_the_plan_keep_their_numbers(self):
        words, given = self.insert(who=["CAT"], photo_from=["AHE"])
        self.assertEqual(given[:2], ["02-cast/AHE/v001/portrait.png", "02-cast/CAT/v001/portrait.png"])
        self.assertIn("The orange cat is exactly the one of Image 2", words)

    def test_a_large_head_that_is_bent_is_bent_in_a_second_step(self):
        """A portrait holds the head straight, and the first picture copies that whatever the words say."""
        self.staged["first"] = seen(AHE=person(0.2, nod="bent down", faces="three-quarter view, turned to frame left"))
        photo, head = film.photo_steps(self.open(), "S01")
        self.assertEqual((photo[0], head[0], head[2]), ("photo", "AHE-head", [None]))
        self.assertIn(
            "At the left, the man of 68 now holds the head bent down, three-quarter view, turned to frame left.",
            head[1],
        )
        self.assertIn("lowered eyelids", head[1])
        self.staged["first"] = seen(AHE=person(0.2, nod="raised"))
        self.assertIn("The chin is up", film.photo_steps(self.open(), "S01")[1][1])
        for facts in (
            {"nod": None},
            {"nod": "bent down", "head": 0.05},
            {"nod": "bent down", "faces": "seen from behind"},
        ):
            with self.subTest(facts=facts):
                self.staged["first"] = seen(AHE=person(**facts))
                self.assertEqual(len(film.photo_steps(self.open(), "S01")), 1)

    def test_a_place_with_a_past_gets_old_in_a_last_step(self):
        self.plan["places"]["shop"]["wear"] = "Cables hang down, the tiles are chipped."
        self.staged["first"] = seen(AHE=person(head=0.06))
        photo, wear = film.photo_steps(self.open(), "S01")
        self.assertEqual((photo[0], wear[0], wear[2]), ("photo", "wear", [None]))
        self.assertIn("used for years: Cables hang down, the tiles are chipped. Keep", wear[1])
        self.assertIn(
            "Warm light from above. 35 mm film.", wear[1], "without its light the night turns into a grey day"
        )
        for facts, steps in (
            ({"head": 0.5}, ["photo", "wear"]),
            ({"head": 0.3, "nod": "bent down"}, ["photo", "AHE-head", "wear"]),
        ):
            with self.subTest(facts=facts):
                self.staged["first"] = seen(AHE=person(**facts))
                self.assertEqual([step for step, _, _ in film.photo_steps(self.open(), "S01")], steps)

    def test_a_shot_can_have_its_own_words_about_its_past_or_none(self):
        self.plan["places"]["shop"]["wear"] = "Cables hang down."
        self.plan["shots"]["S01"]["wear"] = "The bowl has a chip."
        *_, wear = film.photo_steps(self.open(), "S01")
        self.assertIn("used for years: The bowl has a chip. Keep", wear[1])
        self.assertNotIn("Cables", wear[1])
        self.plan["shots"]["S01"]["wear"] = ""
        self.assertEqual([step for step, _, _ in film.photo_steps(self.open(), "S01")], ["photo"])

    def test_the_video_prompt_knows_everybody_who_comes_into_the_shot(self):
        words = film.shot_words(self.film, "S01", ["AHE", "CAT"])
        self.assertIn("<Subject 1> looks at <Subject 2>.", words)
        self.assertIn("<Subject 2> is an orange cat, a white muzzle, from <Picture 2>.", words)
        self.assertIn("<Video 1> is a silent 3D rehearsal", words)
        self.assertIn("A medium shot at eye level. The camera holds still.", words)

    def test_a_shot_without_its_guide_does_not_name_it(self):
        self.plan["shots"]["S01"]["guide"] = False
        self.assertNotIn("<Video 1>", film.shot_words(self.open(), "S01", ["AHE"]))

    def test_an_insert_has_no_subjects_and_no_guide(self):
        words = film.shot_words(self.film, "S03", [])
        self.assertNotIn("subject_definitions", words)
        self.assertNotIn("<Video 1>", words)
        self.assertIn("overall_soundscape: Rain", words)

    def test_a_line_names_its_speaker(self):
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "給你吧。", "how": "softly"}
        words = film.shot_words(self.open(), "S01", ["AHE"])
        self.assertIn("<Subject 1> (S1) says softly: <d>[Chinese] 給你吧。</d>", words)
        self.assertNotIn("Nobody speaks", words)

    def test_the_letters_of_a_line_tell_its_language(self):
        lines = {"給你吧。": "Chinese", "Take it.": "English", "どうぞ、食べて": "Japanese", "드세요": "Korean"}
        for line, language in lines.items():
            self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": line}
            self.assertIn(f"<d>[{language}] {line}</d>", film.shot_words(self.open(), "S01", []))
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "Tiens.", "language": "French"}
        self.assertIn("<d>[French] Tiens.</d>", film.shot_words(self.open(), "S01", []))

    def test_somebody_the_camera_does_not_see_is_said_in_plain_words(self):
        self.plan["shots"]["S03"]["action"] = "The hand of {AHE} presses the button."
        self.assertIn("The hand of a man of 68 presses", film.shot_words(self.open(), "S03", []))
        self.plan["shots"]["S03"]["action"] = "Rain falls. {AHE} waits."
        self.assertIn("Rain falls. A man of 68 waits.", film.shot_words(self.open(), "S03", []))

    def test_a_name_that_nobody_in_the_cast_has_is_refused(self):
        self.plan["shots"]["S03"]["action"] = "{BOB} waits."
        with self.assertRaisesRegex(SystemExit, "{BOB}"):
            film.shot_words(self.open(), "S03", [])

    def test_a_voice_from_outside_needs_a_recording(self):
        self.plan["cast"]["BOSS"] = {"is": "a voice on the phone"}
        self.plan["shots"]["S01"]["say"] = {"who": "BOSS", "line": "Come home."}
        with patch("builtins.print") as told:
            film.warn(self.open(), "S01")
        self.assertIn("BOSS", str(told.call_args_list))


class PhotoNames(FilmCase):
    def test_a_name_in_an_insert_brings_the_look_and_the_clothes_above_the_waist(self):
        self.plan["shots"]["S02"]["photo"] = "{AHE} tears it. {CAT} looks on."
        words = film.photo_steps(self.open(), "S02")[0][1]
        self.assertIn(
            "A man of 68, grey hair, a white T-shirt tears it. An orange cat, a white muzzle looks on.", words
        )
        self.assertNotIn("shoes", words)

    def test_a_name_in_a_staged_photo_leaves_the_clothes_to_the_stage(self):
        self.plan["shots"]["S01"]["photo"] = "{AHE} smiles."
        self.assertIn("A man of 68 smiles.", film.photo_steps(self.open(), "S01")[0][1])


class Jobs(FilmCase):
    """What reaches the runner, which holds the record, the limit and the producer's gate."""

    def test_one_failed_take_does_not_stop_the_others(self):
        with patch.object(film, "take_of", side_effect=[RuntimeError("no memory"), "one", "two"]) as take:
            self.shoot_all()
        self.assertEqual(take.call_count, 3)

    def test_two_failures_in_a_row_stop_the_run(self):
        with (
            patch.object(film, "take_of", side_effect=RuntimeError("no memory")) as take,
            self.assertRaises(SystemExit),
        ):
            self.shoot_all()
        self.assertEqual(take.call_count, 2)

    def shoot_all(self):
        options = argparse.Namespace(
            shots=[], again=False, takes=1, draft=False, seed=5, server=None, close=False, own=None
        )
        with patch.object(film.live, "server_of", lambda *_: STUDIO), patch.object(film, "sheet_of", lambda *_: None):
            film.shoot(self.film, options)

    def test_only_the_last_picture_of_a_photo_belongs_to_the_shot(self):
        self.plan["places"]["shop"]["wear"] = "Cables hang down."
        self.staged["first"] = seen(AHE=person(head=0.06))
        self.open()
        first, last = self.run_step(film.photo, "S01")
        self.assertNotIn("shot", first)
        self.assertEqual((last["shot"], last["out"]), ("S01", "05-board/S01/v001/frame.png"))
        self.assertEqual(last["references"][-1], {"path": first["out"]})
        self.assertEqual(self.film.photo("S01"), last["out"])

    def test_the_cast_gets_a_portrait_and_a_picture_from_both_sides(self):
        def picture(server, project, job):
            path = self.root / job["out"]
            path.parent.mkdir(parents=True, exist_ok=True)
            half = Image.new("RGB", (8, 8), "white")
            half.paste("black", (4, 0, 8, 8))
            half.save(path)

        home = self.root / "02-cast/AHE/v001"
        home.mkdir(parents=True)
        Image.new("RGB", (8, 8)).save(home / "portrait.png")
        options = argparse.Namespace(shots=["AHE"], again=True, takes=1, pick=None, seed=5, server=None)
        with (
            patch.object(film.runner, "run_job", picture),
            patch.object(film.live, "server_of", lambda *_: STUDIO),
            patch.object(film, "use", lambda *_: None),
            patch.object(film, "board", lambda *_: ""),
        ):
            film.cast(self.film, options)
        sides = [Image.open(home / f"side-{side}.png").getpixel((0, 0)) for side in ("right", "left")]
        self.assertEqual(sides, [(255, 255, 255), (0, 0, 0)])

    def test_a_robot_gets_its_side_from_the_3d_and_an_animal_from_its_portrait(self):
        """The front of a robot does not show its side, so the model would paint one that differs from the 3D."""
        self.plan["cast"]["ROBO"] = {"is": "a small round robot", "looks": "white, one blue light"}
        opened, asked = self.open(), []
        data = opened.data
        data["assets"].append(
            {"id": "ROBO", "kind": "character", "versions": [self.portrait("ROBO")], "selected": "v001"}
        )
        self.save("project.json", data)
        for name in ("CAT", "ROBO"):
            Image.new("RGB", (8, 8)).save(self.folder(f"02-cast/{name}/v001") / "portrait.png")

        def picture(server, project, job):
            asked.append(job)
            Image.new("RGB", (8, 8)).save(self.folder(Path(job["out"]).parent) / Path(job["out"]).name)

        def cast():
            with (
                patch.object(film.runner, "run_job", picture),
                patch.object(film.live, "server_of", lambda *_: STUDIO),
                patch.object(film, "board", lambda *_: ""),
            ):
                film.cast(
                    opened,
                    argparse.Namespace(shots=["CAT", "ROBO"], again=False, takes=1, pick=None, seed=5, server=None),
                )

        facts = self.root / film.STAGE / "S01/sees.json"
        facts.rename(facts.with_suffix(".later"))
        cast()
        self.assertEqual(asked, [], "before the stage nobody knows which of them was built in 3D")
        facts.with_suffix(".later").rename(facts)
        Image.new("RGB", (8, 8)).save(self.root / film.STAGE / "side-ROBO.png")
        cast()
        given = {Path(job["out"]).parent.name: [one["path"] for one in job["references"]] for job in asked}
        front = "02-cast/{}/v001/portrait.png".format
        self.assertEqual(given, {"CAT": [front("CAT")], "ROBO": [front("ROBO"), "work/stage/side-ROBO.png"]})
        words = {Path(job["out"]).parent.name: job["request"]["prompt"] for job in asked}
        self.assertIn("exactly from the side", words["CAT"])
        self.assertIn("Image 2 is its 3D model", words["ROBO"])
        self.assertTrue((self.root / "02-cast/ROBO/v001/side-left.png").is_file())

    def test_the_producers_own_picture_becomes_the_portrait_upright_and_not_too_large(self):
        """A real product has a label that no picture model knows."""
        turned = Image.new("RGB", (4000, 3000), "white").getexif()
        turned[0x0112] = 6  # the phone was held upright
        Image.new("RGB", (4000, 3000), "white").save(self.folder("00-brief") / "bottle.jpg", exif=turned)
        self.plan["cast"]["BOTTLE"] = {
            "is": "a green bottle",
            "looks": "dark glass",
            "own_photo": "00-brief/bottle.jpg",
        }
        with patch.object(film, "send") as send:
            film.portrait_of(self.open(), STUDIO, "BOTTLE", 5)
        send.assert_not_called()
        self.assertEqual(self.film.portrait("BOTTLE"), "02-cast/BOTTLE/v001/portrait.png")
        self.assertEqual(Image.open(self.root / "02-cast/BOTTLE/v001/portrait.png").size, (1152, 1536))
        version = self.film.versions("BOTTLE")[0]
        self.assertEqual((version["render_status"], version["notes"]), ("complete", "From 00-brief/bottle.jpg"))

    def test_an_own_picture_that_is_not_there_is_named(self):
        self.plan["cast"]["BOTTLE"] = {"is": "a green bottle", "looks": "dark glass", "own_photo": "bottle.jpg"}
        with self.assertRaisesRegex(SystemExit, "BOTTLE.*bottle.jpg"):
            self.open()

    def test_only_somebody_whose_face_shows_gets_a_portrait_without_being_named(self):
        self.plan["cast"]["GUARD"] = {"is": "a guard", "top": "a blue shirt"}
        legs = person(0.8, head_in_frame=False, **{"from": "the hips", "to": "the feet"})
        self.staged["middle"]["people"]["GUARD"] = legs
        self.assertEqual(film.portraits_for(self.open()), ["AHE", "CAT"])
        self.staged["middle"]["people"]["GUARD"] = person(0.8)
        self.assertEqual(film.portraits_for(self.open()), ["AHE", "CAT", "GUARD"])

    def test_before_the_stage_exists_everybody_gets_a_portrait(self):
        self.plan["cast"]["GUARD"] = {"is": "a guard", "top": "a blue shirt"}
        self.open()
        (self.root / film.STAGE / "S01/sees.json").unlink()
        self.assertEqual(film.portraits_for(self.film), ["AHE", "CAT", "GUARD"])

    def test_somebody_in_other_clothes_keeps_the_face_of_the_first_portrait(self):
        self.plan["cast"] = {"GROOM": {"same_as": "AHE", "top": "a black suit"}} | self.plan["cast"]
        self.staged["last"]["people"] = {"GROOM": person()}
        self.staged["first"] = self.staged["middle"] = seen(CAT=person())
        self.assertEqual(film.portraits_for(self.open()), ["AHE", "CAT", "GROOM"], "the first portrait comes first")
        with patch.object(film, "send") as send, patch.object(film, "use"):
            film.portrait_of(self.film, STUDIO, "GROOM", 5)
        request, references = send.call_args.args[3:5]
        self.assertEqual((request["mode"], references), ("edit", [{"path": "02-cast/AHE/v001/portrait.png"}]))
        self.assertIn("a man of 68, grey hair, a black suit", request["prompt"])
        self.assertIn("in other clothes. Keep the face, the age", request["prompt"])

    def test_somebody_at_another_age_keeps_the_bones_of_the_face_and_not_the_age(self):
        """With "the same person at another age" and the old marks a woman of 72 stayed 72. A named skin made her 25."""
        self.plan["cast"]["AHE"] |= {"marks": "Deep laugh lines.", "likeness": "the face and the wrinkles"}
        for own, *told in (
            ({"is": "a boy of 9"}, "Make the man of 68 in Image 1 younger: now a boy of 9.", "child's round soft face"),
            ({"is": "a man of 90"}, "Make the man of 68 in Image 1 older: now a man of 90.", "Deep wrinkles"),
            (
                {"is": "a young man"},
                "Show the man of 68 in Image 1 at another age: now a young man.",
                "Keep the same eyes",
            ),
            ({"is": "a man of 20", "marks": "A scar."}, "younger: now a man of 20.", "Smooth firm skin", "A scar."),
        ):
            self.plan["cast"]["OTHER"] = {"same_as": "AHE", "hair": "black hair"} | own
            self.open()
            with patch.object(film, "send") as send, patch.object(film, "use"):
                film.portrait_of(self.film, STUDIO, "OTHER", 5)
            words = send.call_args.args[3]["prompt"]
            for part in told:
                with self.subTest(own=own):
                    self.assertIn(part, words)
            self.assertNotIn("laugh lines", words)
            self.assertNotIn("likeness", self.film.cast["OTHER"])

    def test_several_faces_for_one_part_wait_for_a_choice_before_anybody_is_turned(self):
        with redirect_stdout(io.StringIO()) as said:
            jobs = self.run_step(film.cast, "AHE", takes=3)
        self.assertEqual(
            [job["out"] for job in jobs], [f"02-cast/AHE/v00{number}/portrait.png" for number in (2, 3, 4)]
        )
        self.assertEqual(len({job["request"]["seed"] for job in jobs}), 3)
        self.assertIn("--pick", said.getvalue())
        jobs = self.run_step(film.cast, "AHE", pick="v003")
        self.assertEqual(self.film.portrait("AHE"), "02-cast/AHE/v003/portrait.png")
        self.assertEqual(jobs[0]["references"], [{"path": "02-cast/AHE/v003/portrait.png"}], "now the chosen one turns")
        self.assertEqual(len(jobs), 1)

    def test_an_earlier_photo_can_come_back(self):
        self.run_step(film.photo, "S01")
        self.run_step(film.photo, "S01", again=True)
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v002/frame.png")
        self.assertEqual(self.run_step(film.photo, "S01", pick="v001"), [])
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v001/frame.png")

    def test_a_picture_that_does_not_exist_cannot_be_chosen(self):
        self.run_step(film.photo, "S01")
        for step, name in ((film.cast, "AHE"), (film.photo, "S01")):
            with self.subTest(name=name), self.assertRaisesRegex(SystemExit, f"{name} has no v009. It has v001"):
                self.run_step(step, name, pick="v009")

    def test_a_photo_made_from_another_shot_waits_for_it(self):
        jobs = self.run_step(film.photo, "S02", "S03")
        self.assertEqual([job["shot"] for job in jobs], ["S03", "S02"])
        self.assertEqual(jobs[1]["references"], [{"path": "05-board/S03/v001/frame.png"}])
        self.assertEqual((jobs[0]["request"]["mode"], jobs[1]["request"]["mode"]), ("generate", "edit"))

    def test_one_small_change_works_on_the_present_photo(self):
        self.run_step(film.photo, "S01")
        (job,) = self.run_step(film.photo, "S01", mend="The sign is lit")
        self.assertEqual(job["references"], [{"path": "05-board/S01/v001/frame.png"}])
        self.assertIn("Change only this: The sign is lit. Everything else of Image 1 stays", job["request"]["prompt"])
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v002/frame.png")

    def test_a_step_that_moves_the_camera_is_not_used(self):
        """Its words named a pipe above the frame, so the picture stepped back until the pipe was in it."""
        self.plan["places"]["shop"]["wear"] = "Cables hang down."
        self.open()
        smaller = patch.object(film.same_frame, "moved", lambda *_: "everything is 12% smaller")
        with smaller, redirect_stdout(io.StringIO()) as said:
            self.run_step(film.photo, "S01")
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v002/frame.png")
        self.assertEqual(self.film.versions("S01")[-1]["notes"], "From work/photo/S01/v001-photo.png")
        self.assertIn("S01: the wear step moved the camera (everything is 12% smaller)", said.getvalue())
        self.assertIn('its own "wear"', said.getvalue())
        with smaller, redirect_stdout(io.StringIO()) as said:
            self.run_step(film.photo, "S01", mend="The sign is lit")
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v002/frame.png")
        self.assertIn("S01: the change moved the camera", said.getvalue())

    def test_a_photo_that_shows_more_than_its_3d_frame_is_named(self):
        """The light "on the wet street" put a street where the wall of the shop was, and everybody was smaller."""
        Image.new("RGB", (64, 36)).save(self.folder("work/stage/S01") / "first.png")
        with patch.object(film.same_frame, "stepped_back", lambda *_: 0.18), redirect_stdout(io.StringIO()) as said:
            self.run_step(film.photo, "S01")
        self.assertIn("S01: the photo shows everything 18% smaller than its 3D frame", said.getvalue())
        self.plan["shots"]["S01"] |= {"stage": False, "photo": "A pot."}
        self.open()
        with patch.object(film.same_frame, "stepped_back", side_effect=AssertionError("an insert has no 3D frame")):
            self.run_step(film.photo, "S01", again=True)

    def test_a_picture_repaired_by_hand_becomes_the_photo_of_a_shot(self):
        Image.new("RGB", (64, 36), "#ff0000").save(self.folder("work/mend") / "S01.jpg")
        self.assertEqual(self.run_step(film.photo, "S01", own="work/mend/S01.jpg"), [])
        self.assertEqual(self.film.photo("S01"), "05-board/S01/v001/frame.png")
        self.assertEqual(Image.open(self.root / self.film.photo("S01")).size, (64, 36))
        self.assertEqual(self.film.versions("S01")[0]["notes"], "From work/mend/S01.jpg")

    def test_a_clip_finished_by_hand_becomes_a_take_beside_the_first(self):
        self.add_take("S01", "v001")
        (self.folder("work/pages") / "S01.mp4").write_bytes(b"with a page")
        self.assertEqual(self.run_step(film.shoot, "S01", own="work/pages/S01.mp4"), [])
        self.assertEqual(self.film.clips("S01"), ["06-shots/S01/v001/clip.mp4", "06-shots/S01/v002/clip.mp4"])
        self.assertEqual((self.root / self.film.clips("S01")[1]).read_bytes(), b"with a page")
        with self.assertRaisesRegex(SystemExit, "no work/none.mp4"):
            self.run_step(film.shoot, "S01", own="work/none.mp4")

    def test_a_photo_for_a_take_without_a_guide_is_not_measured_against_the_3d_frame(self):
        for guide, times in ((True, 1), (False, 0)):
            self.plan["shots"]["S01"]["guide"] = guide
            opened = self.open()
            with (
                self.subTest(guide=guide),
                patch.object(film.Film, "still", lambda *_: "still.png"),
                patch.object(film.same_frame, "stepped_back", return_value=0.2),
                redirect_stdout(io.StringIO()) as said,
            ):
                film.fits(opened, "S01", "photo.png")
                self.assertEqual(said.getvalue().count("smaller than its 3D frame"), times)

    def test_a_change_names_one_shot_and_what_exists(self):
        for shots, change, said in (
            ((), {"mend": "It rains."}, "one shot"),
            (("S01", "S03"), {"own": "a.png"}, "one shot"),
            (("S01",), {"mend": "It rains."}, "S01 has no photo"),
            (("S01",), {"own": "a.png"}, "no a.png"),
        ):
            with self.subTest(said=said, change=change), self.assertRaisesRegex(SystemExit, said):
                self.run_step(film.photo, *shots, **change)

    def test_a_take_sends_the_photo_the_portraits_and_the_guide(self):
        self.run_step(film.photo, "S01")
        (job,) = self.run_step(film.shoot, "S01")
        self.assertEqual([one["kind"] for one in job["references"]], ["keyframe", "picture", "picture", "video"])
        self.assertEqual((job["request"]["num_frames"], job["request"]["width"]), (90, 1280))
        self.assertEqual(
            job["out"], "06-shots/S01/v002/clip.mp4", "one number for a photo and its take, never the same twice"
        )

    def test_a_take_of_an_older_photo_is_named(self):
        """A step skips what exists. Eight shots with new photos were skipped, and nothing said why."""
        self.run_step(film.photo, "S01")
        (job,) = self.run_step(film.shoot, "S01")
        self.save(f"{job['out']}.run/request.json", {"job": job})
        self.add_take("S01", "v002")
        with redirect_stdout(io.StringIO()) as same:
            self.assertEqual(self.run_step(film.shoot, "S01"), [])
        self.assertNotIn("older photo", same.getvalue())
        self.run_step(film.photo, "S01", mend="It rains.")
        with redirect_stdout(io.StringIO()) as said:
            self.assertEqual(self.run_step(film.shoot, "S01"), [])
        self.assertIn("S01 has a take of an older photo. --again films the new one.", said.getvalue())

    def test_an_object_that_only_shows_its_side_brings_its_side_picture(self):
        """The front portrait turned the white back of a robot into its black front in the middle of a take."""
        self.plan["cast"]["CAT"] = {"is": "a small robot", "looks": "a white disc", "them": "it"}
        for name in ("CAT", "AHE"):
            (self.folder(f"02-cast/{name}/v001") / "side-right.png").touch()
        side = person(faces="in profile, faces frame right")
        self.staged |= {when: seen(AHE=side, CAT=side) for when in ("first", "middle", "last")}
        self.open()
        (job,) = self.run_step(film.shoot, "S01")
        pictures = [one["path"] for one in job["references"] if one["kind"] == "picture"]
        self.assertEqual(pictures, ["02-cast/AHE/v001/portrait.png", "02-cast/CAT/v001/side-right.png"])
        self.staged["last"] = seen(CAT=person())
        self.open()
        (job,) = self.run_step(film.shoot, "S01", again=True)
        self.assertEqual(
            job["references"][-2]["path"], "02-cast/CAT/v001/portrait.png", "it turns, so its front counts"
        )

    def test_a_thing_that_only_shows_its_back_goes_without_its_front_picture(self):
        """The front of a robot came along with its photo from behind, and in 4 frames its white back became its front."""
        self.plan["cast"]["CAT"] = {"is": "a small robot", "looks": "a white disc", "them": "it"}
        away = person(faces="seen from behind, turned to frame left")
        self.staged |= {when: seen(AHE=away, CAT=away) for when in ("first", "middle", "last")}
        self.open()
        (job,) = self.run_step(film.shoot, "S01")
        pictures = [one["path"] for one in job["references"] if one["kind"] == "picture"]
        self.assertEqual(pictures, ["02-cast/AHE/v001/portrait.png"], "a person keeps the face")
        self.assertIn("<Subject 2> is a small robot", job["request"]["prompt"])
        self.staged["last"] = seen(AHE=away, CAT=person())
        self.open()
        (job,) = self.run_step(film.shoot, "S01", again=True)
        pictures = [one["path"] for one in job["references"] if one["kind"] == "picture"]
        self.assertEqual(pictures[-1], "02-cast/CAT/v001/portrait.png", "it turns round, so its front counts")

    def test_the_printed_words_are_the_words_that_are_sent(self):
        """The print named portraits that the take did not get."""
        for more in ({}, {"portraits": False}):
            self.plan["shots"]["S01"] |= more
            self.open()
            with redirect_stdout(io.StringIO()) as said:
                self.run_step(film.words, "S01")
            (job,) = self.run_step(film.shoot, "S01", again=True)
            self.assertIn("VIDEO\n" + job["request"]["prompt"] + "\n", said.getvalue())

    def test_a_run_says_when_its_turn_has_come(self):
        """After "This one is next." nothing came for half an hour, also while the take was already in work."""
        with redirect_stdout(io.StringIO()) as said:
            self.run_step(film.shoot, "S01")
        self.assertRegex(said.getvalue(), r"filming S01\n(.*\n)*take ")

    def test_a_take_can_go_on_from_the_photo_alone(self):
        self.run_step(film.photo, "S01")
        self.plan["shots"]["S01"] |= {"guide": False, "portraits": False}
        self.open()
        (job,) = self.run_step(film.shoot, "S01")
        self.assertEqual([one["kind"] for one in job["references"]], ["keyframe"])
        self.assertNotIn("<Picture", job["request"]["prompt"])
        self.assertIn("<Subject 1> is a man of 68", job["request"]["prompt"])

    def test_a_disk_without_room_ends_one_take_and_not_the_run(self):
        options = argparse.Namespace(again=False, takes=1)
        with (
            patch.object(film, "take_of", side_effect=OSError(28, "No space left on device")),
            redirect_stdout(io.StringIO()) as said,
        ):
            self.assertFalse(film.tried(self.film, STUDIO, "S01", options))
        self.assertIn("S01 failed", said.getvalue())

    def test_words_changed_during_a_run_count_for_the_shots_that_still_wait(self):
        """Somebody repaired the words of a later shot while the first one was filmed, and the old words were sent."""
        words = []

        def take(now, server, shot, args):
            words.append(now.shot(shot)["action"])
            self.plan["shots"]["S01"]["action"] = "{AHE} opens the door."
            self.save(film.PLAN, self.plan)
            if shot == "S01":
                (self.root / film.PLAN).write_text("{")
            return "clip.mp4"

        with patch.object(film, "take_of", take), redirect_stdout(io.StringIO()) as said:
            self.shoot_all()
        self.assertEqual(words[1], "{AHE} opens the door.")
        self.assertEqual(len(words), 3, "a plan that is half written does not stop the run")
        self.assertIn("cannot be read", said.getvalue())

    def test_a_shot_without_its_guide_sends_none(self):
        self.plan["shots"]["S01"]["guide"] = False
        self.open()
        (job,) = self.run_step(film.shoot, "S01")
        self.assertNotIn("video", [one["kind"] for one in job["references"]])

    def test_silence_stands_before_a_line_that_comes_later(self):
        for path in ("04-sound/L1/v001", "work/voice"):
            (self.root / path).mkdir(parents=True)
        voice = self.root / "04-sound/L1/v001/take.wav"
        tone = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1:sample_rate=8000", str(voice)]
        film.subprocess.run(tone, check=True)
        self.plan["shots"]["S01"]["say"] = {
            "who": "AHE",
            "line": "給你",
            "voice": "04-sound/L1/v001/take.wav",
            "at": 0.5,
        }
        self.open()
        (job,) = self.run_step(film.shoot, "S01")
        self.assertEqual(job["audio"], {"path": "work/voice/S01.wav", "role": "drive"})
        measure = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"]
        seconds = film.subprocess.check_output([*measure, str(self.root / job["audio"]["path"])], text=True)
        self.assertAlmostEqual(float(seconds), 1.5, places=2)

    def test_a_side_portrait_that_failed_can_be_made_again(self):
        tries = []

        def picture(server, project, job):
            path = self.root / job["out"]
            path.with_name(path.name + ".run").mkdir(parents=True)  # the runner refuses a folder that exists
            tries.append(job["out"])
            if len(tries) == 1:
                raise RuntimeError("no memory")
            Image.new("RGB", (8, 8)).save(path)

        Image.new("RGB", (8, 8)).save(self.folder("02-cast/AHE/v001") / "portrait.png")
        options = argparse.Namespace(shots=["AHE"], again=False, takes=1, pick=None, seed=5, server=None)
        with (
            patch.object(film.runner, "run_job", picture),
            patch.object(film.live, "server_of", lambda *_: STUDIO),
            patch.object(film, "board", lambda *_: ""),
        ):
            with self.assertRaises(RuntimeError):
                film.cast(self.film, options)
            film.cast(self.film, options)
        self.assertEqual(len(set(tries)), 2, "an attempt never writes over the record of another one")
        self.assertTrue((self.root / "02-cast/AHE/v001/side-left.png").is_file())

    def test_a_run_that_waited_makes_only_what_is_still_missing(self):
        @contextmanager
        def made_meanwhile(server, work=True):
            for shot in ("S01", "S03"):
                self.add_take(shot, "v001")
                film.open_on(self.film, shot, f"05-board/{shot}/v001/frame.png")
            yield

        with patch.object(film, "turn", made_meanwhile), patch.object(film, "photo_of", self.fail):
            self.run_step(film.photo, "S01", "S03")
            self.assertEqual(self.run_step(film.shoot, "S01"), [])

    def test_a_shot_with_quick_stills_only_says_what_is_missing(self):
        (self.root / film.STAGE / "S01/guide.mp4").unlink()
        with self.assertRaisesRegex(SystemExit, "S01.*--quick"):
            self.run_step(film.shoot, "S01")

    def test_a_server_that_is_off_ends_the_run_with_one_sentence(self):
        away = film.live.Away("The server at http://studio.test does not answer.")
        with patch.object(film, "take_of", side_effect=away), self.assertRaises(film.live.Away):
            self.shoot_all()
        asked = ["film.py", "shoot", str(self.root / "project.json"), "S01"]
        with (
            patch.object(sys, "argv", asked),
            patch.object(film.live, "server_of", side_effect=away),
            self.assertRaisesRegex(SystemExit, "does not answer"),
        ):
            film.main()

    def test_shoot_makes_only_the_takes_that_are_missing(self):
        self.add_take("S01", "v001")
        self.assertEqual(self.run_step(film.shoot, "S01"), [])
        self.assertEqual(len(self.run_step(film.shoot, "S01", takes=3)), 2)
        self.assertEqual(len(self.run_step(film.shoot, "S01", again=True)), 1)


class Stage(FilmCase):
    """The pages that show what the 3D stage made."""

    def setUp(self):
        super().setUp()
        for shot in ("S01", "S02"):
            self.plan["shots"][shot].pop("stage", None)
            home = self.root / film.STAGE / shot
            home.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (128, 72), "grey").save(home / "first.png")
            make = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=128x72:r=24:d=1"]
            subprocess.run([*make, "-pix_fmt", "yuv420p", str(home / "guide.mp4")], check=True)
        self.open()

    def play(self, *shots, quick=False):
        options = argparse.Namespace(shots=list(shots), quick=quick)
        with (
            patch.object(film, "play_scene", lambda *_: []),
            patch.object(film.shutil, "which", lambda _: "blender"),
            patch("builtins.print") as told,
        ):
            film.stage(self.film, options)
        return [str(call.args[0]) for call in told.call_args_list]

    def test_the_board_shows_every_staged_shot_also_after_a_run_for_one(self):
        with patch.object(film, "board", lambda made, out, **_: [name for name, _ in made]):
            self.assertIn("['S02', 'S01']", self.play("S01", quick=True))

    def test_blender_films_in_the_shape_of_the_plan(self):
        self.plan["format"] = "9:16"
        self.open()
        done = argparse.Namespace(stdout="stage: S01\n", stderr="")
        with patch.object(film.subprocess, "run", return_value=done) as run:
            film.play_scene(self.film, "night", ["S01"], False)
        self.assertIn("--9:16", run.call_args.args[0])

    def blender(self, *files, told="stage: S01"):
        """A Blender that writes these files into the folder it is given."""

        def run(command, **_):
            out = Path(command[command.index("--") + 2])
            for name in files:
                (out / name).parent.mkdir(parents=True, exist_ok=True)
                (out / name).write_text("new")
            return argparse.Namespace(stdout=told + "\n", stderr="")

        with patch.object(film.subprocess, "run", run):
            return film.play_scene(self.film, "night", ["S01"], False)

    def test_new_frames_come_all_at_once_after_the_scene_has_played(self):
        self.assertEqual(self.blender("S01/sees.json", "S01/first.png", "map-night.png"), ["stage: S01"])
        home = self.root / film.STAGE
        self.assertEqual([(home / name).read_text() for name in ("S01/sees.json", "map-night.png")], ["new", "new"])
        self.assertTrue((home / "S01/guide.mp4").is_file(), "what this run does not make stays")
        self.assertEqual([one.name for one in home.iterdir() if one.name.startswith(".")], [])

    def test_a_scene_that_stops_leaves_the_old_frames(self):
        before = (self.root / film.STAGE / "S01/sees.json").read_text()
        with self.assertRaises(SystemExit):
            self.blender("S01/sees.json", told="Traceback")
        self.assertEqual((self.root / film.STAGE / "S01/sees.json").read_text(), before)

    def test_a_photo_comes_with_a_page_that_shows_where_it_left_its_3d_frame(self):
        """A photo had the actor twice as large as the 3D frame. With the outlines on the photo that shows at once."""
        still, photo = Image.new("RGB", (1280, 720), "#202020"), self.folder("05-board/S01/v001") / "frame.png"
        still.paste("#e0e0e0", (320, 180, 640, 540))
        still.save(self.folder(f"{film.STAGE}/S01") / "first.png")
        Image.new("RGB", (128, 72), "#203040").save(photo)
        with Image.open(film.beside(self.film, "S01", "05-board/S01/v001/frame.png")) as page:
            self.assertEqual(page.width, 1286)
            self.assertGreater(page.height, 360 + 720)
            frame, drawn, alone = (
                page.crop(place) for place in ((0, 0, 640, 360), (646, 0, 1286, 360), (0, 390, 1280, 1000))
            )
        self.assertGreater(frame.getpixel((240, 180))[0], 200, "the 3D frame is on the left")
        row = [drawn.getpixel((x, 180)) for x in range(640)]
        lines = [x for x, (red, green, blue) in enumerate(row) if red > 150 and green > 130 and blue < 90]
        self.assertTrue(lines)
        self.assertTrue(all(min(abs(x - 160), abs(x - 320)) < 8 for x in lines), lines)
        self.assertLess(max(alone.getpixel((600, 300))[:2]), 60, "the photo alone has no lines")
        self.assertIsNone(film.beside(self.film, "S03", "05-board/S01/v001/frame.png"), "an insert has no 3D frame")

    def test_a_changed_stage_draws_its_new_outlines_on_the_photo_that_is_there(self):
        """Who moves the camera until the 3D frame fits a photo has to see both after every try."""
        self.assertFalse([line for line in self.play("S01", quick=True) if "beside" in line], "no photo, no page")
        self.run_step(film.photo, "S01")
        self.assertTrue([line for line in self.play("S01", quick=True) if "S01-beside.jpg" in line])

    def test_a_shot_that_is_staged_too_short_is_named(self):
        self.save(f"{film.STAGE}/S02/sees.json", self.staged | {"frames": 73})
        self.plan["shots"]["S02"]["seconds"] = 4
        self.open()
        self.assertTrue([line for line in self.play("S02", quick=True) if "S02" in line and "4" in line])
        self.assertFalse([line for line in self.play("S01", quick=True) if line.startswith("S01")])

    def test_somebody_who_stares_into_the_camera_is_named(self):
        self.save(
            f"{film.STAGE}/S02/sees.json",
            self.staged | {"frames": 73, "last": seen(AHE=person(looks="into the camera"))},
        )
        self.open()
        self.assertTrue(
            [line for line in self.play("S02", quick=True) if "S02" in line and "AHE looks into the camera" in line]
        )
        self.assertFalse([line for line in self.play("S01", quick=True) if "into the camera" in line])

    def test_the_guides_come_as_rows_of_moments(self):
        pages = [line for line in self.play("S01") if "guides" in line]
        self.assertEqual([Path(page).name for page in pages], ["guides-1.jpg"])
        with Image.open(pages[0]) as page:
            self.assertEqual(page.width, 6 * 306)


class NewProject(unittest.TestCase):
    def test_a_new_project_has_no_cut_list_of_another_film(self):
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            film.start(argparse.Namespace(folder=Path(folder) / "new", title="New", server=None))
            made = {path.name for path in (Path(folder) / "new").rglob("*") if path.is_file()}
            self.assertTrue((Path(folder) / "new" / film.LIST).parent.is_dir())
        self.assertEqual(made, {"plan.json", "umbrella.py", "project.json"})


class Sounds(FilmCase):
    def setUp(self):
        super().setUp()
        self.plan["sounds"] = {
            "VOICE": {"say": "你吃飽了沒", "how": "六十八歲的台灣阿伯"},
            "L1": {"say": "給你吧。", "how": "輕聲", "like": "VOICE"},
            "SONG": {"music": "Slow piano", "seconds": 40, "bpm": 70},
            "RAIN": {"ambience": "Rain on a tin awning"},
        }
        self.open()

    def made(self, *names, **options):
        # The runner marks a finished take; here it is stood in for, so the steps after it see the recording.
        real = film.send

        def send(one, server, out, request, references=(), asset=None, **rest):
            real(one, server, out, request, references, asset=asset, **rest)
            if asset:
                live_facts = {"render_status": "complete", "audio": out}
                film.live.mark(one.project, ("assets", asset, Path(out).parts[2]), live_facts)
            return out

        with patch.object(film, "send", send), patch.object(film.subprocess, "run"), patch.object(film, "map_of"):
            return self.run_step(film.sound, *names, **options)

    def test_a_line_copies_the_voice_that_was_designed_before_it(self):
        voice, line = self.made("VOICE", "L1")
        self.assertEqual((voice["request"]["mode"], voice["references"]), ("generate", []))
        self.assertEqual(voice["request"]["text"], "[六十八歲的台灣阿伯] 你吃飽了沒")
        self.assertEqual((line["request"]["mode"], line["request"]["ref_text"]), ("clone", "你吃飽了沒"))
        self.assertEqual(line["references"], [{"path": "04-sound/VOICE/v001/take.wav"}])

    def test_music_without_words_is_instrumental(self):
        (song,) = self.made("SONG")
        self.assertEqual(
            (song["request"]["instrumental"], song["request"]["duration"], song["request"]["bpm"]), (True, 40, 70)
        )
        self.assertEqual(self.film.sound("SONG"), "04-sound/SONG/v001/take.wav")

    def scored(self, **spec):
        """A project with a short recorded score: a low note on every beat at 71 beats per minute."""
        self.plan["sounds"]["SONG"] = {"music": "Slow piano", "seconds": 8, "bpm": 70, "timesignature": "3"} | spec
        self.open()
        self.made("SONG")
        tone = f"aevalsrc='if(lt(mod(t-0.2+{60 / 71},{60 / 71}),0.1)*gt(t,0.2),0.6,0)*sin(2*PI*80*t)':d=12:s=16000"
        out = self.folder("04-sound/SONG/v001") / "take.wav"
        film.subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", tone, str(out)], check=True)

    def test_a_score_is_measured_and_drawn_for_somebody_who_cannot_hear_it(self):
        self.scored()
        with patch("builtins.print") as said:
            self.run_step(film.sound, "SONG")
        facts = json.loads((self.root / "04-sound/SONG/v001/beats.json").read_text())
        self.assertAlmostEqual(facts["bpm"], 71, delta=0.3)
        self.assertEqual(facts["meter"], 3)
        self.assertTrue((self.root / "review/sounds/SONG.jpg").is_file())
        self.assertIn("review/sounds/SONG.jpg", " ".join(str(call.args) for call in said.call_args_list))

    def test_a_song_without_a_tempo_in_the_plan_is_not_measured(self):
        self.scored()
        del self.plan["sounds"]["SONG"]["bpm"]
        self.open()
        self.run_step(film.sound, "SONG")
        self.assertFalse((self.root / "04-sound/SONG/v001/beats.json").exists())

    def test_the_cut_counts_beats_of_the_measured_score_and_tells_which_cuts_miss_it(self):
        self.scored()
        self.run_step(film.sound, "SONG")
        beat = 60 / json.loads((self.root / "04-sound/SONG/v001/beats.json").read_text())["bpm"]
        parts = [
            {"shot": "S01", "seconds": 1},
            {"shot": "S02", "beats": 3},
            {"shot": "S03", "seconds": 1.2},
            {"shot": "S01", "seconds": 1},
        ]
        edit = film.edit_of(self.film, {"shots": parts, "sounds": [{"sound": "SONG", "at": "S02", "from": 0.2}]})
        self.assertAlmostEqual(edit["shots"][1]["duration"], 3 * beat, delta=1 / film.FPS)
        (line,) = film.off_the_beat(self.film, edit)
        self.assertIn("SONG", line)
        self.assertIn("2 of 3", line)
        self.assertRegex(line, r"S01 at 4\.7 s \(0\.3\d s late\)")

    def test_ambience_is_the_sound_of_a_small_clip(self):
        (clip,) = self.made("RAIN")
        self.assertEqual((clip["out"], clip["request"]["width"]), ("work/sound/RAIN/v001/clip.mp4", 512))
        self.assertEqual(self.film.sound("RAIN"), "04-sound/RAIN/v001/take.wav")

    def test_ambience_is_a_job_for_a_sound_and_not_a_take_of_a_shot(self):
        (clip,) = self.made("RAIN")
        self.assertEqual((clip["asset"], clip.get("shot")), ("RAIN", None))

    def test_a_bed_is_as_long_as_its_scene(self):
        clip, out = self.root / "clip.wav", self.root / "beds/bed.wav"
        tone = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=duration={film.MOST / film.FPS}:sample_rate=8000"]
        film.subprocess.run([*tone, str(clip)], check=True)
        film.bed(clip, 40, out)
        measure = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)]
        self.assertAlmostEqual(float(film.subprocess.check_output(measure, text=True)), 40, places=1)

    def test_a_bed_that_comes_in_waves_says_when_they_come(self):
        """The last wave of a sea was over before the title came, and the end of a film was silent."""
        sea, rain = self.root / "sea.wav", self.root / "rain.wav"
        waves = "volume='if(between(mod(t,6),2,3.5),1,0.05)':eval=frame"
        for path, shape in ((sea, waves), (rain, "volume=0.5")):
            tone = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=20:sample_rate=8000", "-af", shape]
            film.subprocess.run([*tone, str(path)], check=True)
        self.assertEqual(film.waves_of(rain), "")
        said = film.waves_of(sea)
        self.assertIn("26 dB", said)
        self.assertRegex(said, r"loud at 2\.\d, 8\.\d, 14\.\d s")
        self.plan["sounds"]["SEA"] = {"ambience": "Waves"}
        film_now = self.open()
        with (
            patch.object(film.Film, "sound", lambda *_: "sea.wav"),
            redirect_stdout(io.StringIO()) as printed,
        ):
            film.map_of(film_now, "SEA")
            film.map_of(film_now, "L1")
        self.assertRegex(printed.getvalue(), r"^SEA: it comes in waves.*\n$", "a voice has no waves")

    def test_one_clink_in_a_full_shop_is_no_wave(self):
        shop = self.root / "shop.wav"
        clink = "volume='if(between(t,4,4.4),1,0.1)':eval=frame"
        tone = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=20:sample_rate=8000", "-af", clink]
        film.subprocess.run([*tone, str(shop)], check=True)
        self.assertEqual(film.waves_of(shop), "")

    def test_a_hero_without_words_gets_a_small_voice_and_waits_for_no_server(self):
        self.plan["sounds"]["ASKS"] = {"signal": "D5 - A5"}
        self.open()
        waits_for = []
        with patch.object(film, "turn", lambda _, work=True: waits_for.append(work) or nullcontext()):
            self.assertEqual(self.run_step(film.sound, "ASKS"), [])
        self.assertEqual(waits_for, [[]], "nothing is left for the server")
        self.assertEqual(self.film.sound("ASKS"), "04-sound/ASKS/v001/take.wav")
        samples = film.music_map.heard(self.root / "04-sound/ASKS/v001/take.wav")

        def strong(pitch, start, seconds=0.12):
            rate = film.music_map.HEARD
            part = samples[int(start * rate) : int((start + seconds) * rate)]
            turns = [2 * math.pi * pitch * number / rate for number in range(len(part))]
            return math.hypot(*(sum(map(mul, part, map(wave, turns))) for wave in (math.sin, math.cos)))

        self.assertGreater(strong(587.3, 0), 5 * strong(880, 0), "first the D")
        self.assertGreater(strong(880, 0.3), 2 * strong(587.3, 0.3), "after the pause the A")
        self.assertLess(len(samples) / film.music_map.HEARD, 3)

    def test_a_note_that_does_not_exist_is_refused_by_name(self):
        self.plan["sounds"]["ASKS"] = {"signal": "D5 H7"}
        self.open()
        with self.assertRaisesRegex(SystemExit, "H7"):
            self.run_step(film.sound, "ASKS")

    def test_only_what_is_missing_is_made_and_again_uses_the_new_one(self):
        self.made()
        self.assertEqual(self.made(), [])
        self.made("SONG", again=True)
        self.assertEqual(self.film.sound("SONG"), "04-sound/SONG/v002/take.wav")

    def failing(self, broken, *names):
        """Which sounds were asked for while one of them fails, and what the run said."""
        asked = []

        def sound_of(one, server, name, seed):
            asked.append(name)
            if name == broken:
                raise RuntimeError("no memory")
            film.add_asset(one, name, "dialogue")
            data = one.data
            node = next(asset for asset in data["assets"] if asset["id"] == name)
            node["versions"], node["selected"] = (
                [self.portrait(name) | {"audio": f"04-sound/{name}/v001/take.wav"}],
                "v001",
            )
            self.save("project.json", data)
            return f"04-sound/{name}/v001/take.wav"

        with (
            patch.object(film, "sound_of", sound_of),
            patch("builtins.print") as said,
            self.assertRaises(SystemExit) as end,
        ):
            self.run_step(film.sound, *names)
        return asked, " ".join(str(call.args) for call in said.call_args_list), str(end.exception)

    def test_one_sound_that_fails_does_not_stop_the_others_and_the_run_names_it(self):
        asked, said, end = self.failing("SONG")
        self.assertEqual(asked, ["VOICE", "L1", "SONG", "RAIN"])
        self.assertIn("SONG failed: no memory", said)
        self.assertIn("SONG", end)
        self.assertNotIn("RAIN", end)

    def test_a_line_waits_for_the_voice_it_copies(self):
        with self.assertRaisesRegex(RuntimeError, "VOICE"):
            film.voice_request(self.film, self.plan["sounds"]["L1"])

    def test_a_shot_and_the_cut_name_a_sound_instead_of_a_path(self):
        self.made("VOICE", "L1", "RAIN")
        self.plan["shots"]["S01"]["say"] = {"who": "AHE", "line": "給你吧。", "voice": "L1"}
        self.open()
        (take,) = self.run_step(film.shoot, "S01")
        self.assertEqual(take["audio"], {"path": "04-sound/L1/v001/take.wav", "role": "drive"})
        cut = {
            "shots": [{"shot": "S01", "seconds": 1}],
            "sounds": [{"sound": "RAIN", "at": 0, "until": "S01", "gain": 0.3}],
        }
        self.assertEqual(
            film.edit_of(self.film, cut)["sounds"],
            [{"path": "04-sound/RAIN/v001/take.wav", "gain": 0.3, "at": 0, "duration": 1.0}],
        )

    def test_a_voice_that_is_placed_like_a_sound_lets_the_music_step_back(self):
        self.made("VOICE", "RAIN")
        cut = {
            "shots": [{"shot": "S01", "seconds": 1}],
            "sounds": [{"sound": name, "at": 0} for name in ("VOICE", "RAIN")],
        }
        voice, rain = film.edit_of(self.film, cut)["sounds"]
        self.assertEqual((voice["speech"], "speech" in rain), (True, False))


class PickUp(FilmCase):
    """A run that was cut off."""

    def setUp(self):
        super().setUp()
        self.add_take("S01", "v001", render_status="rendering", video=None, provenance={"made_in": "agent"})
        self.record = self.root / "06-shots/S01/v001/clip.mp4.run"
        self.save("06-shots/S01/v001/clip.mp4.run/accepted.json", {"id": "op-7"})

    def pick_up(self, collect):
        with patch.object(film.runner, "collect", collect):
            film.pick_up(self.film, "server", ["S01"])
        return self.film.versions("S01")[0]

    def test_the_take_is_fetched_from_the_server(self):
        fetched = []
        self.pick_up(lambda server, operation, out, making: fetched.append((operation, str(making.out))))
        self.assertEqual(fetched, [("op-7", "06-shots/S01/v001/clip.mp4")])

    def test_a_take_the_server_forgot_counts_as_failed(self):
        def gone(*_):
            raise RuntimeError("GET /api/v1/operations/op-7: 404")

        self.assertEqual(self.pick_up(gone)["render_status"], "failed")

    def test_a_take_stays_when_the_server_is_only_away(self):
        def away(*_):
            raise film.live.Away("The server does not answer")

        with self.assertRaises(film.live.Away):
            self.pick_up(away)
        self.assertEqual(self.film.versions("S01")[0]["render_status"], "rendering")

    def test_the_take_the_producer_is_making_is_left_alone(self):
        (self.record / "accepted.json").unlink()
        data = self.film.data
        next(one for one in data["shots"] if one["id"] == "S01")["versions"][0]["provenance"] = {"made_in": "editor"}
        self.save("project.json", data)
        self.assertEqual(self.pick_up(self.fail)["render_status"], "rendering")

    def test_a_job_that_is_still_watched_is_left_alone(self):
        self.save("06-shots/S01/v001/clip.mp4.run/progress.json", {"state": "running"})
        self.assertEqual(self.pick_up(self.fail)["render_status"], "rendering")

    def test_an_interrupted_photo_gets_a_new_number(self):
        self.save(f"{film.STEPS}/S01/v004-1-photo.png.run/request.json", {})
        self.assertEqual(self.film.next_version("S01", "05-board/S01", f"{film.STEPS}/S01"), "v005")


class Cut(FilmCase):
    def setUp(self):
        super().setUp()
        self.add_take("S01", "v001")
        self.add_take("S01", "v002")
        self.list = {
            "clip_gain": 0.5,
            "look": {"contrast": 0.1},
            "shots": [
                {"shot": "S01", "take": "v001", "from": 0.4, "seconds": 1.02, "look": {"light": 0.2}},
                {"black": 2, "title": {"text": "One night earlier", "size": "large", "at": 0.5}},
                {"shot": "S03", "seconds": 1, "gain": 0, "subtitle": "Rain."},
            ],
            "sounds": [{"path": "04-sound/rain/v001/rain.wav", "at": "S03-0.5", "until": "S03+0.25", "gain": 0.4}],
        }

    def test_every_cut_lies_on_a_frame_and_a_black_part_is_a_gap(self):
        first, last = film.edit_of(self.film, self.list)["shots"]
        self.assertEqual((first["start"], first["duration"]), (0, 1.0))
        self.assertEqual((last["start"], last["duration"]), (3.0, 1.0))

    def test_a_shot_keeps_its_own_facts_and_takes_the_rest_from_the_list(self):
        first, last = film.edit_of(self.film, self.list)["shots"]
        self.assertEqual((first["clip"], first["clip_in"], first["gain"]), ("06-shots/S01/v001/clip.mp4", 0.4, 0.5))
        self.assertEqual((first["look"], last["look"]), ({"contrast": 0.1, "light": 0.2}, {"contrast": 0.1}))
        self.assertEqual((last["gain"], "clip" in last), (0, False))

    def levels(self, measured, **more):
        """The gains of the cut when every sound measures the same, and what was measured."""
        if not self.film.clips("S02"):
            self.add_take("S02", "v001")
        self.plan["shots"]["S01"]["sound"] = "One clear click"
        self.open()
        asked = []
        with (
            patch.object(film.cutter, "usual_gain", lambda path, kind, *part: asked.append((kind, *part)) or measured),
            patch.object(film.Film, "sound", lambda one, name: f"04-sound/{name}/v001/take.wav"),
        ):
            parts = [
                {"shot": "S01", "from": 0.5, "seconds": 1},
                {"shot": "S02", "seconds": 1},
                {"shot": "S03", "seconds": 1},
            ]
            edit = film.edit_of(self.film, {"clip_gain": "auto", "shots": parts, **more})
        return edit, asked

    def test_a_wanted_sound_comes_up_and_an_unasked_one_goes_down_to_the_ambience(self):
        """The hiss of a silent take must not fill the room, and a take once said a word that nobody had asked for."""
        edit, asked = self.levels(8.0)
        self.assertEqual([one["gain"] for one in edit["shots"]], [8.0, 1, 1])
        self.assertEqual(asked[0], ("effect", 0.5, 1.0), "only the part that plays is measured")
        self.assertEqual(asked[1][0], "ambience")
        self.assertEqual([one["gain"] for one in self.levels(0.25)[0]["shots"]], [0.25, 0.25, 1])

    def test_a_gain_of_its_own_makes_a_measured_sound_louder_or_silent(self):
        self.list["shots"] = [{"shot": "S01", "seconds": 1, "gain": 2}, {"shot": "S02", "seconds": 1, "gain": 0}]
        edit, _ = self.levels(3.0, shots=self.list["shots"])
        self.assertEqual([one["gain"] for one in edit["shots"]], [6.0, 0])

    def test_every_kind_of_sound_is_measured_as_what_it_is(self):
        self.plan["sounds"] = {"L": {"say": "Hi."}, "M": {"music": "A waltz"}, "R": {"ambience": "Rain"}}
        placed = [{"sound": name, "at": 0, "gain": "auto"} for name in ("L", "M", "R")] + [{"path": "x.wav", "at": 0}]
        edit, asked = self.levels(0.5, sounds=placed)
        self.assertEqual([kind for kind, *_ in asked[-3:]], ["dialogue", "music", "ambience"])
        self.assertEqual([one.get("gain") for one in edit["sounds"]], [0.5, 0.5, 0.5, None])

    def test_a_line_in_the_mouth_of_the_take_is_measured_as_a_voice(self):
        self.plan["shots"]["S02"] |= {"who": ["AHE"], "say": {"who": "AHE", "line": "Hi.", "voice": "L"}}
        _, asked = self.levels(2.0)
        self.assertEqual([kind for kind, *_ in asked], ["effect", "dialogue"])

    def test_two_parts_of_one_take_after_each_other_count_as_one_shot(self):
        """The light goes out in the middle of a take. The second half gets a look of its own, and the names stay clear."""
        parts = [
            {"shot": "S01", "from": 0, "seconds": 1},
            {"shot": "S01", "from": 1, "seconds": 0.5, "look": {"light": 1}},
            {"shot": "S02", "seconds": 1},
            {"shot": "S01", "seconds": 2},
        ]
        sounds = [{"path": "x.wav", "at": "S01+0.25", "until": "S01"}, {"path": "y.wav", "at": "S02"}]
        edit = film.edit_of(self.film, {"shots": parts, "sounds": sounds})
        self.assertEqual([one["at"] for one in edit["sounds"]], [0.25, 1.5])
        self.assertEqual(edit["sounds"][0]["duration"], 1.25, "until the end of both parts, not of the later one")

    def test_words_and_sounds_follow_their_shots(self):
        edit = film.edit_of(self.film, self.list)
        self.assertEqual((edit["titles"][0]["start"], edit["titles"][0]["end"]), (1.5, 3.0))
        self.assertEqual((edit["subtitles"][0]["start"], edit["subtitles"][0]["end"]), (3.0, 4.0))
        self.assertEqual((edit["sounds"][0]["at"], edit["sounds"][0]["duration"]), (2.5, 1.75))
        self.assertNotIn("until", edit["sounds"][0])

    def test_lengths_in_beats_keep_every_cut_on_the_beat(self):
        parts = [{"shot": "S02", "seconds": 1}, {"shot": "S01", "beats": 3, "bpm": 112}] + [
            {"shot": "S03", "beats": 1}
        ] * 9
        starts = [shot["start"] for shot in film.edit_of(self.film, {"shots": parts})["shots"]]
        self.assertAlmostEqual(starts[-1], 1 + 11 * 60 / 112, delta=0.5 / film.FPS)
        self.assertTrue(all(abs(start * film.FPS - round(start * film.FPS)) < 0.01 for start in starts))

    def test_a_take_that_does_not_exist_is_named(self):
        self.list["shots"][0]["take"] = "v009"
        with self.assertRaisesRegex(SystemExit, "S01 has no finished take v009"):
            film.edit_of(self.film, self.list)

    def test_beats_need_a_tempo(self):
        with self.assertRaisesRegex(SystemExit, "S01.*bpm"):
            film.edit_of(self.film, {"shots": [{"shot": "S01", "beats": 3}]})

    def test_a_sound_without_a_recording_is_named_and_the_rough_film_goes_on(self):
        self.list["sounds"] = [{"sound": "RAIN", "at": 0}, {"path": "04-sound/x.wav", "at": 1}]
        with patch("builtins.print") as said:
            sounds = film.edit_of(self.film, self.list)["sounds"]
        self.assertEqual([one["path"] for one in sounds], ["04-sound/x.wav"])
        self.assertIn("RAIN", said.call_args.args[0])

    def test_a_take_that_ends_before_its_place_in_the_film_is_named(self):
        clip = self.folder("06-shots/S01/v002") / "clip.mp4"
        make = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=128x72:r=24:d=1", "-pix_fmt", "yuv420p"]
        subprocess.run([*make, str(clip)], check=True)
        edit = film.edit_of(self.film, {"shots": [{"shot": "S01", "from": 0.5, "seconds": 1}]})
        self.assertEqual(len(film.too_short(self.film, edit)), 1)
        self.assertIn("S01", film.too_short(self.film, edit)[0])
        self.assertEqual(
            film.too_short(self.film, film.edit_of(self.film, {"shots": [{"shot": "S01", "seconds": 1}]})), []
        )

    def test_two_cuts_at_once_become_two_films(self):
        made = []
        for text in (b"one", b"two"):
            rough = self.root / f"{text.decode()}.mp4"
            rough.write_bytes(text)
            made.append(film.publish(self.film, rough))
        self.assertEqual([path.name for path in made], ["the-last-bowl-v001.mp4", "the-last-bowl-v002.mp4"])
        self.assertEqual([path.read_bytes() for path in made], [b"one", b"two"])

    def cut(self):
        with (
            patch.object(film.cutter, "render", lambda project, out, *_: out.write_bytes(b"film") and {}),
            patch.object(film.cutter, "usual_gain", lambda *_: 1),
            patch.object(film, "too_short", lambda *_: []),
            patch.object(film, "film_sheets", lambda *_: []),
            patch.object(film.runner, "register_export"),
        ):
            film.cut(self.film, argparse.Namespace(size=None, grain=0, loudness=-14))
        return json.loads((self.root / film.EDIT).read_text())

    def test_the_finished_film_comes_as_pages_with_three_frames_of_every_shot(self):
        movie = self.root / "bowl-v001.mp4"
        make = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=128x72:r=24:d=7"]
        subprocess.run([*make, "-pix_fmt", "yuv420p", str(movie)], check=True)
        shots = [{"id": f"S{number:02}", "start": number / 2, "duration": 0.5} for number in range(13)]
        pages = film.film_sheets(movie, {"shots": shots}, self.root / "review/film")
        self.assertEqual([Path(page).name for page in pages], ["bowl-v001-1.jpg", "bowl-v001-2.jpg"])
        self.assertEqual(film.moments_of({"start": 2.0, "duration": 0.2}), [2.05, 2.1, 2.15])

    def test_a_close_look_shows_the_newest_take_alone(self):
        for version in ("v002", "v003"):
            self.add_take("S01", version)
        clip = self.root / "06-shots/S01/v003/clip.mp4"
        clip.parent.mkdir(parents=True)
        make = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=128x72:r=24:d=1", "-pix_fmt", "yuv420p"]
        subprocess.run([*make, str(clip)], check=True)
        page = Image.open(film.close_look(self.film, "S01"))
        self.assertEqual(page.size, (4 * 486, 3 * (270 + 22)))
        self.assertIsNone(film.close_look(self.film, "S02"))

    def test_the_first_cut_comes_from_the_plan(self):
        edit = self.cut()
        self.assertEqual([shot["id"] for shot in edit["shots"]], ["S02", "S01", "S03"])
        self.assertEqual(edit["shots"][1]["clip"], "06-shots/S01/v002/clip.mp4")
        self.assertEqual(self.film.data["shots"][1]["selected"], "v002")

    def test_the_list_can_change_until_the_producer_changes_the_cut(self):
        self.cut()
        self.save(film.LIST, self.list)
        edit = self.cut()
        self.assertEqual(len(edit["shots"]), 2)
        same = {**edit, "shots": [{**shot, "_key": 1, "start": int(shot["start"])} for shot in edit["shots"]]}
        self.save(film.EDIT, same)
        self.assertFalse(film.producers_cut(self.film), "a save without a change is nobody's cut")
        edit["shots"][0]["duration"] = 0.8
        self.save(film.EDIT, edit)
        self.assertEqual(self.cut()["shots"][0]["duration"], 0.8)


class Turns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        own_place = patch.object(film, "TURNS", Path(folder.name))
        own_place.start()
        self.addCleanup(own_place.stop)
        self.order = []

    def film_three(self, begun):
        for number in range(3):
            with film.turn(film.live.Server(STUDIO.base)):
                self.order.append(f"take {number}")
                begun.set()
                time.sleep(0.15)

    def test_photos_get_in_after_the_take_that_runs_and_stay_together(self):
        begun = threading.Event()
        takes = threading.Thread(target=self.film_three, args=(begun,))
        takes.start()
        begun.wait()
        with patch("builtins.print"), film.turn(film.live.Server(STUDIO.base)):
            for name in ("photo A", "photo B"):
                self.order.append(name)
                time.sleep(0.1)
        takes.join()
        self.assertEqual(self.order, ["take 0", "photo A", "photo B", "take 1", "take 2"])

    def test_a_run_that_breaks_off_frees_the_server(self):
        with self.assertRaises(RuntimeError), film.turn(film.live.Server(STUDIO.base)):
            raise RuntimeError("The server went away")
        with film.turn(film.live.Server(STUDIO.base)):
            self.order.append("next")
        self.assertEqual(self.order, ["next"])

    def test_a_step_with_nothing_to_make_does_not_wait(self):
        with film.turn(film.live.Server(STUDIO.base)), film.turn(STUDIO, work=[]):
            self.order.append("done")
        self.assertEqual(self.order, ["done"])


if __name__ == "__main__":
    unittest.main()
