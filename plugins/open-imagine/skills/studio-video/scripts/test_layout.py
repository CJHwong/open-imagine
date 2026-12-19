#!/usr/bin/env python3
"""Tests for the blockout renderer in layout.py."""

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import layout

SCENE = {
    "room": {
        "floor": [[0, 0], [4, 0], [4, 3], [0, 3]],
        "walls": [
            {
                "id": "W1",
                "from": [0, 0],
                "to": [4, 0],
                "height": 2.6,
                "openings": [{"from": 1.6, "to": 2.4, "bottom": 0, "top": 2.1}],
            },
            {"id": "W2", "from": [4, 0], "to": [4, 3], "height": 2.6},
            {"id": "W3", "from": [4, 3], "to": [0, 3], "height": 2.6},
            {"id": "W4", "from": [0, 3], "to": [0, 0], "height": 2.6},
        ],
        "props": [
            {"id": "COUNTER", "box": [0.8, 1.6, 1.6, 0.6], "height": 0.9, "color": "#b8b2a6"},
        ],
    },
    "characters": {
        "MAYA": {"color": "#c8443c", "height": 1.68, "proxy": "figure"},
        "SAM": {"color": "#3d6fbf", "height": 1.75, "proxy": "capsule"},
    },
    "timeline": {
        "T1": {
            "state": "The shop before the parcel arrives",
            "actors": [
                {"id": "MAYA", "x": 2.2, "z": 1.1, "facing": 0, "pose": "stand"},
                {"id": "SAM", "x": 3.2, "z": 0.8, "facing": 270},
            ],
        },
        "T2": {
            "state": "MAYA has stepped back",
            "actors": [
                {
                    "id": "MAYA",
                    "x": 2.8,
                    "z": 1.6,
                    "facing": 20,
                    "pose": "stand",
                    "path": [
                        {"t": 0, "x": 2.2, "z": 1.1, "facing": 0},
                        {"t": 5, "x": 2.8, "z": 1.6, "facing": 20},
                    ],
                },
                {"id": "SAM", "x": 3.2, "z": 0.8, "facing": 270},
            ],
        },
    },
    "cameras": {
        "C1": {"position": [3.6, 1.55, 0.4], "aim": [1.2, 1.2, 1.8], "fov": 50, "label": "wide from the door"},
        "C2": {
            "position": [0.4, 1.4, 2.6],
            "aim": [2.6, 1.0, 1.0],
            "fov": 35,
            "label": "push in",
            "path": [
                {"t": 0, "position": [0.4, 1.4, 2.6], "aim": [2.6, 1.0, 1.0]},
                {"t": 5, "position": [1.2, 1.35, 2.2], "aim": [2.8, 1.1, 1.1]},
            ],
        },
    },
}

PROJECT = {
    "schema_version": 1,
    "id": "test-film",
    "title": "Test film",
    "brief": "A courier waits.",
    "settings": {"aspect_ratio": "16:9", "fps": 24},
    "staging": {"scene": "storyboard/staging/v001/scene.json"},
    "shots": [
        {
            "id": "SH01",
            "start": 0,
            "duration": 5,
            "purpose": "Establish the shop",
            "staging": {"camera": "C1", "world_time": "T1"},
        },
        {
            "id": "SH02",
            "start": 5,
            "duration": 5,
            "purpose": "She steps back",
            "staging": {"camera": "C2", "world_time": "T2"},
        },
    ],
}


def write_fixture(root: pathlib.Path, scene=None, project=None) -> pathlib.Path:
    staging = root / "storyboard/staging/v001"
    staging.mkdir(parents=True)
    (staging / "scene.json").write_text(json.dumps(scene or SCENE))
    path = root / "project.json"
    path.write_text(json.dumps(project or PROJECT))
    return path


class SceneTests(unittest.TestCase):
    def test_parse_point_rejects_a_short_triple(self):
        with self.assertRaises(layout.SceneError):
            layout.parse_point([1, 2], "scene.cameras.C1.position")

    def test_parse_color_rejects_a_name(self):
        with self.assertRaises(layout.SceneError):
            layout.parse_color("red", "scene.characters.MAYA.color")

    def test_rotate_y_turns_the_forward_axis_onto_x(self):
        x, y, z = layout.rotate_y((0.0, 0.0, 1.0), 90)
        self.assertAlmostEqual(x, 1.0)
        self.assertAlmostEqual(y, 0.0)
        self.assertAlmostEqual(z, 0.0)

    def test_box_has_six_faces_with_outward_normals(self):
        faces = layout.box_faces((0, 1, 0), (1, 1, 1), 0, (200, 100, 50), "BOX")
        self.assertEqual(len(faces), 6)
        for points, _, label in faces:
            self.assertEqual(label, "BOX")
            normal = layout.face_normal(points)
            center = (0, 1, 0)
            outward = layout.dot(normal, layout.vec(center, points[0]))
            self.assertGreater(outward, 0)

    def test_a_wall_opening_leaves_a_gap_in_the_footprint(self):
        wall = {
            "from": [0, 0],
            "to": [4, 0],
            "height": 2.6,
            "openings": [{"from": 1.0, "to": 2.0, "bottom": 0, "top": 2.1}],
        }
        faces = layout.wall_faces(wall, "W1")
        ground = [points for points, _, _ in faces if all(abs(point[1]) < 1e-6 for point in points)]
        for points in ground:
            low = min(point[0] for point in points)
            high = max(point[0] for point in points)
            self.assertFalse(low < 1.5 and high > 1.5, "a face covers the middle of the door opening")

    def test_load_scene_names_an_unknown_actor(self):
        scene = json.loads(json.dumps(SCENE))
        scene["timeline"]["T1"]["actors"][0]["id"] = "NOBODY"
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "scene.json"
            path.write_text(json.dumps(scene))
            with self.assertRaises(layout.SceneError):
                layout.load_scene(path)


class CameraTests(unittest.TestCase):
    def camera(self, position=(0, 0, 0), aim=(0, 0, 1), fov=60):
        return layout.Camera(position, aim, fov, "C1", [])

    def test_the_basis_is_orthonormal_and_faces_the_aim(self):
        right, up, forward = layout.camera_basis(self.camera((1, 2, 3), (2, 2, 3)))
        self.assertAlmostEqual(layout.dot(right, right), 1)
        self.assertAlmostEqual(layout.dot(up, up), 1)
        self.assertAlmostEqual(layout.dot(right, up), 0)
        self.assertAlmostEqual(forward[0], 1)

    def test_the_aim_projects_to_the_frame_center(self):
        camera = self.camera((0, 0, 0), (0, 0, 1))
        point = layout.to_view((0, 0, 5), camera)
        x, y = layout.project(point, camera, 640, 360)
        self.assertAlmostEqual(x, 320)
        self.assertAlmostEqual(y, 180)

    def test_a_near_box_is_wider_than_the_same_box_farther(self):
        camera = self.camera((0, 0, 0), (0, 0, 1), 60)
        floor = [(0, 0), (10, 0), (10, 10), (0, 10)]

        def width_at(z):
            scene = layout.Scene(
                floor,
                [],
                [{"id": "BOX", "box": [0, z, 1, 1], "height": 1, "color": "#ff0000"}],
                {},
                {"C1": camera},
                {"T1": {"actors": []}},
                {},
            )
            _, boxes = layout.render_frame(scene, camera, "T1", 640, 360)
            low, high = boxes["BOX"][0], boxes["BOX"][2]
            return high - low

        self.assertGreater(width_at(2), width_at(8))

    def test_a_near_box_hides_the_far_box(self):
        camera = self.camera((0, 0, 0), (0, 0, 1), 60)
        scene = layout.Scene(
            [(0, 0), (10, 0), (10, 10), (0, 10)],
            [],
            [
                {"id": "NEAR", "box": [0, 2, 1, 1], "height": 1, "color": "#ff0000"},
                {"id": "FAR", "box": [0, 5, 1, 1], "height": 1, "color": "#0000ff"},
            ],
            {},
            {"C1": camera},
            {"T1": {"actors": []}},
            {},
        )
        image, _ = layout.render_frame(scene, camera, "T1", 640, 360)
        red, _green, blue = image.getpixel((320, 180))
        self.assertGreater(red, blue)

    def test_a_raised_prop_sits_above_the_floor(self):
        camera = self.camera((0, 0, 0), (0, 0, 1), 60)
        floor = [(0, 0), (10, 0), (10, 10), (0, 10)]

        def bottom_at(base):
            scene = layout.Scene(
                floor,
                [],
                [{"id": "BOX", "box": [0, 4, 1, 1], "height": 0.2, "base": base, "color": "#ff0000"}],
                {},
                {"C1": camera},
                {"T1": {"actors": []}},
                {},
            )
            _, boxes = layout.render_frame(scene, camera, "T1", 640, 360)
            return boxes["BOX"][1]

        self.assertLess(bottom_at(1.5), bottom_at(0.0))

    def test_clip_near_keeps_the_front_and_drops_the_back(self):
        polygon = [(0.0, 0.0, -1.0), (0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, 0.0, -1.0)]
        clipped = layout.clip_near(polygon)
        self.assertTrue(clipped)
        self.assertTrue(all(point[2] >= layout.NEAR - 1e-9 for point in clipped))
        self.assertLess(len(clipped), len(polygon) + 2)

    def test_camera_at_interpolates_the_path(self):
        camera = self.camera((0, 0, 0), (0, 0, 1))
        camera.path = [
            {"t": 0, "position": [0, 1, 0], "aim": [0, 1, 1]},
            {"t": 4, "position": [4, 1, 0], "aim": [4, 1, 1]},
        ]
        middle = layout.camera_at(camera, 2)
        self.assertAlmostEqual(middle.position[0], 2)
        self.assertAlmostEqual(layout.camera_at(camera, 99).position[0], 4)
        self.assertAlmostEqual(layout.camera_at(camera, -1).position[0], 0)


class ActorTests(unittest.TestCase):
    def scene(self):
        return layout.Scene(
            [(0, 0), (4, 0), (4, 3), (0, 3)],
            [],
            [],
            {
                "MAYA": layout.Character((200, 60, 50), 1.68, "figure"),
                "SAM": layout.Character((60, 100, 200), 1.75, "capsule"),
            },
            {"C1": layout.Camera((0, 1.5, 3), (1, 1, 1), 50, "C1", [])},
            {"T1": {"actors": [{"id": "MAYA", "x": 1, "z": 1, "facing": 0, "pose": "stand"}]}},
            {},
        )

    def test_a_figure_has_more_parts_than_a_capsule(self):
        scene = self.scene()
        figure = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0}, scene)
        capsule = layout.actor_faces({"id": "SAM", "x": 1, "z": 1, "facing": 0}, scene)
        self.assertGreater(len(figure), len(capsule))

    def test_a_pose_moves_a_limb(self):
        scene = self.scene()
        stand = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0, "pose": "stand"}, scene)
        reach = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0, "pose": "reach"}, scene)
        self.assertNotEqual(stand, reach)

    def test_an_unknown_pose_names_the_actor(self):
        scene = self.scene()
        with self.assertRaises(layout.SceneError):
            layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "pose": "float"}, scene)

    def test_actor_at_walks_the_path_and_keeps_the_pose(self):
        actor = {
            "id": "MAYA",
            "x": 0,
            "z": 0,
            "facing": 0,
            "pose": "walk",
            "path": [{"t": 0, "x": 0, "z": 0, "facing": 0}, {"t": 2, "x": 2, "z": 1, "facing": 90}],
        }
        middle = layout.actor_at(actor, 1)
        self.assertAlmostEqual(middle["x"], 1)
        self.assertAlmostEqual(middle["z"], 0.5)
        self.assertAlmostEqual(middle["facing"], 45)
        self.assertEqual(middle["pose"], "walk")


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.project_path = write_fixture(self.root)
        self.project = json.loads(self.project_path.read_text())
        self.scene = layout.load_scene(self.root / "storyboard/staging/v001/scene.json")

    def tearDown(self):
        self.temp.cleanup()

    def test_frame_size_follows_the_project_aspect(self):
        self.assertEqual(layout.frame_size({"settings": {"aspect_ratio": "16:9"}}, 768, None), (768, 432))
        self.assertEqual(layout.frame_size({"settings": {"aspect_ratio": "9:16"}}, None, 768), (432, 768))

    def test_frame_size_prefers_the_declared_preview(self):
        project = {"settings": {"aspect_ratio": "16:9", "preview_render": {"width": 1024, "height": 576}}}
        self.assertEqual(layout.frame_size(project, None, None), (1024, 576))
        self.assertEqual(layout.frame_size(project, 640, None), (640, 360))

    def test_the_people_mask_holds_the_actor_and_not_the_counter(self):
        camera = self.scene.cameras["C1"]
        mask, boxes = layout.render_frame(self.scene, camera, "T1", 640, 360, people_only=True)
        self.assertIn("MAYA", boxes)
        colors = mask.getcolors(maxcolors=1000) or []
        self.assertTrue(any(color != (0, 0, 0) for _, color in colors))

    def test_the_plate_command_leaves_every_actor_out(self):
        out = self.root / "plate.png"
        self.assertEqual(layout.main(["plate", str(self.project_path), "--shot", "SH01", "--out", str(out)]), 0)
        with layout.Image.open(out) as image:
            colors = {color for _, color in image.getcolors(maxcolors=1_000_000)}
        self.assertNotIn((200, 68, 60), colors)
        self.assertNotIn((61, 111, 191), colors)
        _, boxes = layout.render_frame(self.scene, self.scene.cameras["C1"], "T1", 640, 360, include_actors=False)
        self.assertNotIn("MAYA", boxes)

    def test_a_timeline_prop_list_hides_a_prop_until_its_time(self):
        scene = json.loads(json.dumps(SCENE))
        scene["room"]["props"] = [{"id": "PARCEL", "box": [2.0, 2.0, 1, 1], "height": 0.5, "color": "#ff0000"}]
        scene["timeline"] = {
            "T1": {"state": "before", "actors": [], "props": []},
            "T2": {"state": "after", "actors": [], "props": ["PARCEL"]},
        }
        scene["cameras"] = {"C1": {"position": [2.0, 1.0, 0.0], "aim": [2.0, 0.4, 2.0], "fov": 50}}
        path = self.root / "props-scene.json"
        path.write_text(json.dumps(scene))
        loaded = layout.load_scene(path)
        camera = loaded.cameras["C1"]
        _, early = layout.render_frame(loaded, camera, "T1", 640, 360)
        _, late = layout.render_frame(loaded, camera, "T2", 640, 360)
        self.assertNotIn("PARCEL", early)
        self.assertIn("PARCEL", late)

    def test_the_plan_marks_every_character_and_camera(self):
        image = layout.render_plan(self.scene, 1000, 700)
        self.assertEqual(image.size, (1000, 700))
        colors = {color for _, color in image.getcolors(maxcolors=1_000_000)}
        self.assertIn((200, 68, 60), colors)
        self.assertIn((61, 111, 191), colors)

    def test_build_default_output_keeps_the_folder_contract(self):
        import review

        self.assertEqual(layout.main(["build", str(self.project_path)]), 0)
        self.assertTrue((self.root / "05-board/staging/v001/map.png").is_file())
        board = [problem for problem in review.tree_problems(self.root) if problem.startswith("05-board")]
        self.assertEqual(board, [])

    def test_build_writes_the_map_layouts_cards_masks_and_sidecars(self):
        out = self.root / "storyboard/staging/v001"
        status = layout.main(["build", str(self.project_path), "--out-dir", str(out), "--update-manifest"])
        self.assertEqual(status, 0)
        for path in (
            out / "map.png",
            out / "SH01/layout.png",
            out / "SH01/layout-card.png",
            out / "SH01/layout-people.png",
            out / "SH01/layout.json",
            out / "SH02/layout.png",
        ):
            self.assertTrue(path.exists(), path)
        sidecar = json.loads((out / "SH01/layout.json").read_text())
        self.assertEqual(sidecar["shot"], "SH01")
        self.assertIn("MAYA", sidecar["objects"])
        updated = json.loads(self.project_path.read_text())
        self.assertEqual(updated["staging"]["map"], "storyboard/staging/v001/map.png")
        self.assertEqual(updated["staging"]["cameras"], ["C1", "C2"])
        self.assertEqual([item["id"] for item in updated["staging"]["timeline"]], ["T1", "T2"])
        self.assertEqual(updated["shots"][0]["staging"]["layout"], "storyboard/staging/v001/SH01/layout.png")
        self.assertEqual(updated["shots"][0]["purpose"], "Establish the shop")

    def test_a_camera_path_writes_previews_and_a_gif(self):
        out = self.root / "storyboard/staging/v001"
        layout.main(["build", str(self.project_path), "--out-dir", str(out), "--gif", "--frames", "6"])
        for name in ("start", "mid", "end"):
            self.assertTrue((out / f"SH02/previews/SH02-{name}.png").exists())
        gif = out / "SH02/previews/SH02-blockout.gif"
        self.assertTrue(gif.exists())
        with layout.Image.open(gif) as image:
            self.assertGreater(getattr(image, "n_frames", 1), 1)
        self.assertFalse((out / "SH01/previews").exists())

    def test_build_is_deterministic(self):
        out = self.root / "storyboard/staging/v001"
        layout.main(["build", str(self.project_path), "--out-dir", str(out)])
        first = {path: path.read_bytes() for path in out.rglob("*.png")}
        layout.main(["build", str(self.project_path), "--out-dir", str(out)])
        second = {path: path.read_bytes() for path in out.rglob("*.png")}
        self.assertEqual(first, second)

    def test_the_video_uses_the_guide_grid_and_clears_stale_frames(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg and ffprobe are not on PATH")
        project = json.loads(json.dumps(PROJECT))
        shot = project["shots"][1]
        shot["duration"] = 0.25
        scene_path = self.root / "storyboard/staging/v001/scene.json"
        out = self.root / "video/SH02/layout.png"
        layout.render_shot(project, self.scene, shot, scene_path, out, 160, 90, False, True, None)
        frames = sorted((out.parent / "previews/SH02-frames").glob("*.png"))
        self.assertEqual(len(frames), 6)
        expected, _ = layout.render_frame(
            self.scene,
            layout.camera_at(self.scene.cameras["C2"], 1 / 24, layout.actor_lookup(self.scene, "T2")),
            "T2",
            160,
            90,
            seconds=1 / 24,
        )
        with layout.Image.open(frames[1]) as image:
            self.assertEqual(image.convert("RGB").tobytes(), expected.convert("RGB").tobytes())

        layout.render_shot(project, self.scene, shot, scene_path, out, 160, 90, False, True, 3)
        frames = sorted((out.parent / "previews/SH02-frames").glob("*.png"))
        self.assertEqual(len(frames), 3)
        result = subprocess.run(
            [
                shutil.which("ffprobe"),
                "-v",
                "error",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames",
                "-of",
                "json",
                str(out.parent / "previews/SH02-blockout.mp4"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout)["streams"][0]["nb_read_frames"], "3")

    def test_build_refuses_a_camera_that_the_scene_does_not_hold(self):
        project = json.loads(json.dumps(PROJECT))
        project["shots"][0]["staging"]["camera"] = "C9"
        path = write_fixture(self.root / "bad", scene=SCENE, project=project)
        self.assertEqual(layout.main(["build", str(path), "--out-dir", str(self.root / "bad/out")]), 2)

    def test_build_refuses_a_world_time_that_is_not_on_the_timeline(self):
        project = json.loads(json.dumps(PROJECT))
        project["shots"][0]["staging"]["world_time"] = "T9"
        path = write_fixture(self.root / "bad", scene=SCENE, project=project)
        self.assertEqual(layout.main(["build", str(path), "--out-dir", str(self.root / "bad/out")]), 2)

    def test_build_refuses_a_missing_scene(self):
        project = json.loads(json.dumps(PROJECT))
        project["staging"] = {}
        path = self.root / "project.json"
        path.write_text(json.dumps(project))
        self.assertEqual(layout.main(["build", str(path), "--out-dir", str(self.root / "out")]), 2)

    def test_the_shot_and_map_commands_write_one_file_each(self):
        target = self.root / "one/layout.png"
        self.assertEqual(layout.main(["shot", str(self.project_path), "--shot", "SH01", "--out", str(target)]), 0)
        self.assertTrue(target.exists())
        plan = self.root / "one/map.png"
        self.assertEqual(layout.main(["map", str(self.project_path), "--out", str(plan)]), 0)
        self.assertTrue(plan.exists())

    def test_a_doorway_shows_the_background_not_the_wall(self):
        scene = json.loads(json.dumps(SCENE))
        for wall in scene["room"]["walls"]:
            wall["color"] = "#ff0000" if wall["id"] == "W1" else "#00ff00"
        scene["room"]["floor"] = [[0, 0], [4, 0], [4, 3], [0, 3]]
        scene["cameras"] = {"C1": {"position": [2.0, 1.4, -1.0], "aim": [2.0, 1.2, 0.0], "fov": 50}}
        scene["timeline"] = {"T1": {"actors": []}}
        path = write_fixture(self.root / "door", scene=scene)
        project = json.loads(json.dumps(PROJECT))
        project["staging"]["scene"] = "storyboard/staging/v001/scene.json"
        project["shots"] = [{"id": "SH01", "duration": 5, "staging": {"camera": "C1", "world_time": "T1"}}]
        path.write_text(json.dumps(project))
        self.assertEqual(
            layout.main(
                ["build", str(path), "--out-dir", str(self.root / "door/out"), "--width", "320", "--height", "180"]
            ),
            0,
        )
        with layout.Image.open(self.root / "door/out/SH01/layout.png") as image:
            wall_pixel = image.getpixel((20, 60))
            door_pixel = image.getpixel((160, 70))
        self.assertGreater(wall_pixel[0], 100)
        self.assertGreater(wall_pixel[0], wall_pixel[1] + 60)
        self.assertGreater(door_pixel[1], door_pixel[0] + 60)
        self.assertNotEqual(door_pixel, wall_pixel)


class ManifestTests(unittest.TestCase):
    def test_update_manifest_keeps_unrelated_fields(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = pathlib.Path(temp.name)
        path = write_fixture(root)
        project = json.loads(path.read_text())
        scene = layout.load_scene(root / "storyboard/staging/v001/scene.json")
        layout.update_manifest(
            project, root, scene, root / "storyboard/staging/v001/scene.json", root / "map.png", {"SH01": "a/b.png"}
        )
        self.assertEqual(project["brief"], "A courier waits.")
        self.assertEqual(project["shots"][1]["purpose"], "She steps back")
        self.assertEqual(project["shots"][0]["staging"]["layout"], "a/b.png")
        self.assertNotIn("layout", project["shots"][1]["staging"])

    def test_update_manifest_refuses_a_path_outside_the_project(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = pathlib.Path(temp.name)
        path = write_fixture(root)
        project = json.loads(path.read_text())
        scene = layout.load_scene(root / "storyboard/staging/v001/scene.json")
        with self.assertRaises(layout.SceneError):
            layout.update_manifest(
                project,
                root,
                scene,
                root / "storyboard/staging/v001/scene.json",
                pathlib.Path("/tmp/elsewhere/map.png"),
                {},
            )


if __name__ == "__main__":
    unittest.main()
