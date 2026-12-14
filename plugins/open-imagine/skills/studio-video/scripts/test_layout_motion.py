#!/usr/bin/env python3
"""Tests for reusable motion-guide authoring in layout.py. No GPU, no network."""

import json
import math
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import layout

FLOOR = [[0, 0], [4, 0], [4, 3], [0, 3]]


def make_camera(moves, position=(0.0, 0.0, 0.0), aim=(0.0, 0.0, 1.0), fov=60.0):
    return layout.Camera(position, aim, fov, "C1", [], moves)


def make_scene(characters=None, props=None, actors=None, cameras=None, sequence=None, walls=None, poses=None):
    return layout.Scene(
        FLOOR,
        walls or [],
        props or [],
        characters
        or {
            "MAYA": layout.Character((200, 68, 60), 1.68, "figure"),
            "SAM": layout.Character((61, 111, 191), 1.75, "capsule"),
            "RIG": layout.Character((80, 160, 90), 1.70, "rigged"),
            "CAR": layout.Character((60, 120, 140), 1.50, "vehicle"),
        },
        cameras or {"C1": make_camera([])},
        {"T1": {"actors": actors or []}},
        poses or {},
        sequence,
    )


class TimeArithmeticTests(unittest.TestCase):
    def test_frame_count_rounds_to_the_grid_and_never_reaches_zero(self):
        self.assertEqual(layout.frame_count(5, 24), 120)
        self.assertEqual(layout.frame_count(0.5, 24), 12)
        self.assertEqual(layout.frame_count(2.5 / 24, 24), 3)
        self.assertEqual(layout.frame_count(0.001, 24), 1)

    def test_sample_seconds_stops_before_the_exclusive_end(self):
        times = layout.sample_seconds(0.5, 24)
        self.assertEqual(len(times), 12)
        self.assertEqual(times[0], 0.0)
        self.assertAlmostEqual(times[-1], 11 / 24)
        self.assertLess(times[-1], 0.5)

    def test_duration_for_frames_is_the_exact_grid_duration(self):
        self.assertEqual(layout.duration_for_frames(12, 24), 0.5)
        self.assertAlmostEqual(layout.duration_for_frames(121, 24), 121 / 24)

    def test_guide_frame_count_refuses_more_frames_than_the_duration(self):
        self.assertEqual(layout.guide_frame_count(0.5, 24, None), 12)
        self.assertEqual(layout.guide_frame_count(0.5, 24, 6), 6)
        with self.assertRaises(layout.SceneError):
            layout.guide_frame_count(0.5, 24, 13)
        with self.assertRaises(layout.SceneError):
            layout.guide_frame_count(0.5, 24, 0)

    def test_clip_windows_and_overlap_arithmetic(self):
        self.assertEqual(layout.clip_window(2.0, 3.0), (2.0, 5.0))
        self.assertEqual(layout.clip_window(2.0, 3.0, 1.0), (3.0, 6.0))
        self.assertEqual(layout.clip_overlap(0, 5, 5, 5), 0.0)
        self.assertEqual(layout.clip_overlap(0, 5, 4, 5), 1.0)
        self.assertEqual(layout.clip_overlap(2, 3, 0, 5), 3.0)
        self.assertEqual(layout.clip_overlap(10, 1, 0, 1), 0.0)
        self.assertEqual(layout.clip_overlap(0, 5, 0, 5, offset_b=4), 1.0)

    def test_timeline_duration_keeps_the_furthest_end(self):
        clips = [{"start": 0, "duration": 5}, {"start": 4, "duration": 5}, {"start": 1, "duration": 2}]
        self.assertEqual(layout.timeline_duration(clips), 9.0)
        self.assertEqual(layout.timeline_duration([{"start": 1, "duration": 2, "offset": 3}]), 6.0)

    def test_keyframe_indices_clip_the_end_to_the_last_valid_frame(self):
        self.assertEqual(layout.keyframe_indices([0, 2.5, 5], 24, 5), [0, 60, 119])
        self.assertEqual(layout.keyframe_indices([{"t": 0.25}, {"t": 0.5}], 24, 0.5), [6, 11])

    def test_frame_for_time_is_off_by_one_safe(self):
        self.assertEqual(layout.seconds_to_frame(0.5, 24), 12)
        self.assertEqual(layout.frame_for_time(0.5, 24, 12), 11)
        self.assertEqual(layout.frame_for_time(-1.0, 24, 12), 0)

    def test_audio_offset_can_be_negative_and_rounds_half_up(self):
        self.assertEqual(layout.audio_offset(2.0, 1.5, 24), (0.5, 12))
        self.assertEqual(layout.audio_offset(2.0, 2.5, 24), (-0.5, -12))
        self.assertEqual(layout.audio_offset(2.5 / 24, 0.0, 24)[1], 3)

    def test_a_backend_frame_count_sets_the_guide_length(self):
        duration = layout.duration_for_frames(121, 24)
        self.assertEqual(layout.guide_frame_count(duration, 24, 121), 121)
        times = layout.sample_seconds(duration, 24, 121)
        self.assertEqual(len(times), 121)
        self.assertEqual(times[-1], 5.0)
        with self.assertRaises(layout.SceneError):
            layout.guide_frame_count(5.0, 24, 121)

    def test_easing_endpoints_and_midpoints(self):
        self.assertEqual(layout.ease("linear", 0.0), 0.0)
        self.assertEqual(layout.ease("linear", 1.0), 1.0)
        self.assertEqual(layout.ease("ease_in", 0.5), 0.25)
        self.assertEqual(layout.ease("ease_out", 0.5), 0.75)
        self.assertEqual(layout.ease("ease_in_out", 0.5), 0.5)
        self.assertEqual(layout.ease("hold", 0.99), 0.0)
        self.assertEqual(layout.ease("hold", 1.0), 1.0)

    def test_an_unknown_easing_names_the_choice(self):
        with self.assertRaises(layout.SceneError):
            layout.ease("wobble", 0.5)


class CameraPrimitiveTests(unittest.TestCase):
    def state(self, moves, seconds, position=(0.0, 0.0, 0.0), aim=(0.0, 0.0, 1.0), lookup=None):
        return layout.camera_at(make_camera(moves, position, aim), seconds, lookup)

    def test_fixed_leaves_the_camera_alone(self):
        camera = self.state([{"type": "fixed", "start": 0, "end": 2}], 1)
        self.assertEqual(camera.position, (0.0, 0.0, 0.0))
        self.assertEqual(camera.aim, (0.0, 0.0, 1.0))

    def test_pan_rotates_the_aim(self):
        camera = self.state([{"type": "pan", "start": 0, "end": 1, "degrees": 90}], 1)
        self.assertAlmostEqual(camera.aim[0], 1.0)
        self.assertAlmostEqual(camera.aim[2], 0.0)

    def test_tilt_lifts_the_aim(self):
        camera = self.state([{"type": "tilt", "start": 0, "end": 1, "degrees": 30}], 1)
        self.assertNotAlmostEqual(camera.aim[1], 0.0)

    def test_dolly_truck_and_pedestal_move_on_three_axes(self):
        dolly = self.state([{"type": "dolly", "start": 0, "end": 1, "distance": 2}], 1)
        truck = self.state([{"type": "truck", "start": 0, "end": 1, "distance": 2}], 1)
        pedestal = self.state([{"type": "pedestal", "start": 0, "end": 1, "height": 2}], 1)
        self.assertAlmostEqual(dolly.position[2], 1.0 - layout.MIN_CAMERA_DISTANCE)
        self.assertAlmostEqual(truck.position[0], 2.0)
        self.assertAlmostEqual(pedestal.position[1], 2.0)

    def test_crane_raises_and_keeps_the_aim_center(self):
        camera = self.state([{"type": "crane", "start": 0, "end": 1, "height": 1.0}], 1, aim=(1, 0, 0))
        self.assertAlmostEqual(camera.position[1], 1.0)
        self.assertEqual(camera.aim, (1.0, 0.0, 0.0))

    def test_orbit_keeps_the_distance_to_the_subject(self):
        camera = self.state(
            [{"type": "orbit", "start": 0, "end": 1, "degrees": 90}], 1, position=(0, 0, 0), aim=(1, 0, 0)
        )
        distance = math.dist(camera.position, (1.0, 0.0, 0.0))
        self.assertAlmostEqual(distance, 1.0)

    def test_tracking_follows_the_actor(self):
        lookup = lambda actor_id, seconds: (seconds, 0.0)  # noqa: E731
        camera = self.state([{"type": "tracking", "start": 0, "end": 2, "target": "MAYA"}], 1, lookup=lookup)
        self.assertAlmostEqual(camera.position[0], 1.0)
        self.assertAlmostEqual(camera.aim[0], 1.0)

    def test_tracking_without_a_timeline_is_refused(self):
        with self.assertRaises(layout.SceneError):
            self.state([{"type": "tracking", "start": 0, "end": 2, "target": "MAYA"}], 1)

    def test_push_in_and_pull_back_move_along_the_aim(self):
        push = self.state([{"type": "push_in", "start": 0, "end": 1, "distance": 1.0}], 1)
        pull = self.state([{"type": "pull_back", "start": 0, "end": 1, "distance": 1.0}], 1)
        self.assertAlmostEqual(push.position[2], 1.0 - layout.MIN_CAMERA_DISTANCE)
        self.assertAlmostEqual(pull.position[2], -1.0)

    def test_push_in_to_the_aim_point_keeps_a_valid_camera(self):
        camera = make_camera([{"type": "push_in", "start": 0, "end": 0.4, "distance": 1.0}])
        state = layout.camera_at(camera, 0.4)
        self.assertGreaterEqual(math.dist(state.position, state.aim), layout.MIN_CAMERA_DISTANCE - 1e-9)
        scene = make_scene(cameras={"C1": state})
        image, _ = layout.render_frame(scene, state, "T1", 160, 90)
        self.assertEqual(image.size, (160, 90))

    def test_tracking_holds_its_window(self):
        lookup = lambda actor_id, seconds: (seconds, 0.0)  # noqa: E731
        camera = make_camera([{"type": "tracking", "start": 1, "end": 2, "target": "MAYA"}])
        self.assertAlmostEqual(layout.camera_at(camera, 0.5, lookup).position[0], 0.0)
        self.assertAlmostEqual(layout.camera_at(camera, 1.5, lookup).position[0], 0.5)
        self.assertAlmostEqual(layout.camera_at(camera, 3.0, lookup).position[0], 1.0)

    def test_handheld_is_silent_outside_its_window(self):
        camera = make_camera([{"type": "handheld", "start": 1, "end": 2, "seed": "A", "amplitude": 0.1}])
        self.assertEqual(layout.camera_at(camera, 0.5).position, camera.position)
        self.assertEqual(layout.camera_at(camera, 2.5).position, camera.position)
        self.assertNotEqual(layout.camera_at(camera, 1.5).position, camera.position)

    def test_handheld_is_deterministic_and_seed_sensitive(self):
        first = self.state([{"type": "handheld", "start": 0, "end": 2, "seed": "A"}], 1.0)
        second = self.state([{"type": "handheld", "start": 0, "end": 2, "seed": "A"}], 1.0)
        other = self.state([{"type": "handheld", "start": 0, "end": 2, "seed": "B"}], 1.0)
        self.assertEqual(first.position, second.position)
        self.assertNotEqual(first.position, other.position)

    def test_combined_paths_add_their_moves(self):
        camera = self.state(
            [
                {
                    "type": "combined",
                    "start": 0,
                    "end": 1,
                    "moves": [
                        {"type": "dolly", "start": 0, "end": 1, "distance": 1.0},
                        {"type": "truck", "start": 0, "end": 1, "distance": 1.0},
                    ],
                }
            ],
            1,
        )
        self.assertAlmostEqual(camera.position[0], 1.0)
        self.assertAlmostEqual(camera.position[2], 1.0 - layout.MIN_CAMERA_DISTANCE)

    def test_easing_changes_the_midpoint(self):
        linear = self.state([{"type": "dolly", "start": 0, "end": 1, "distance": 1.0}], 0.5)
        eased = self.state([{"type": "dolly", "start": 0, "end": 1, "distance": 1.0, "ease": "ease_in"}], 0.5)
        self.assertAlmostEqual(linear.position[2], 0.5)
        self.assertAlmostEqual(eased.position[2], 0.25)

    def test_primitives_take_precedence_over_a_path(self):
        camera = make_camera([{"type": "dolly", "start": 0, "end": 1, "distance": 1.0}])
        camera.path = [{"t": 0, "position": [9, 0, 0], "aim": [9, 0, 1]}]
        self.assertAlmostEqual(layout.camera_at(camera, 1).position[2], 1.0 - layout.MIN_CAMERA_DISTANCE)
        self.assertAlmostEqual(layout.camera_at(camera, 1).position[0], 0.0)

    def test_a_path_that_passes_through_its_aim_keeps_a_valid_lens(self):
        camera = make_camera([])
        camera.path = [
            {"t": 0, "position": [0, 0, -1], "aim": [0, 0, 0]},
            {"t": 2, "position": [0, 0, 1], "aim": [0, 0, 0]},
        ]
        for seconds in (0.0, 1.0, 2.0):
            state = layout.camera_at(camera, seconds)
            self.assertGreaterEqual(math.dist(state.position, state.aim), layout.MIN_CAMERA_DISTANCE - 1e-9)
        scene = make_scene(cameras={"C1": camera})
        image, _ = layout.render_frame(scene, layout.camera_at(camera, 1.0), "T1", 160, 90)
        self.assertEqual(image.size, (160, 90))


class ActorPrimitiveTests(unittest.TestCase):
    def actor(self, primitives, **values):
        return {"id": "MAYA", "x": 0.0, "z": 0.0, "facing": 0.0, "pose": "stand", "primitives": primitives, **values}

    def test_walk_run_crossing_and_passing_move_and_set_the_pose(self):
        walk = layout.actor_at(self.actor([{"type": "walk", "start": 0, "end": 2, "to": [2, 0]}]), 1)
        run = layout.actor_at(self.actor([{"type": "run", "start": 0, "end": 2, "to": [2, 0]}]), 1)
        crossing = layout.actor_at(self.actor([{"type": "crossing", "start": 0, "end": 2, "to": [2, 0]}]), 1)
        passing = layout.actor_at(self.actor([{"type": "passing", "start": 0, "end": 2, "to": [2, 0]}]), 1)
        self.assertAlmostEqual(walk["x"], 1.0)
        self.assertEqual(walk["pose"], "walk")
        self.assertEqual(run["pose"], "run")
        self.assertEqual(crossing["pose"], "walk")
        self.assertEqual(passing["pose"], "walk")

    def test_turn_adds_to_facing(self):
        state = layout.actor_at(self.actor([{"type": "turn", "start": 0, "end": 2, "degrees": 90}]), 1)
        self.assertAlmostEqual(state["facing"], 45.0)

    def test_named_pose_primitives_set_the_pose(self):
        for kind in ("stop", "sit", "stand", "kneel", "reach", "point"):
            state = layout.actor_at(self.actor([{"type": kind, "start": 0, "end": 1}]), 0.5)
            self.assertEqual(state["pose"], "stand" if kind == "stop" else kind)

    def test_stop_renders_as_a_settled_stand(self):
        scene = make_scene()
        state = layout.actor_at(self.actor([{"type": "stop", "start": 0, "end": 1}]), 0.5)
        stopped = layout.actor_faces(state, scene)
        stood = layout.actor_faces({"id": "MAYA", "x": 0, "z": 0, "facing": 0, "pose": "stand"}, scene)
        self.assertEqual(stopped, stood)

    def test_jump_and_land_use_a_vertical_arc(self):
        state = layout.actor_at(self.actor([{"type": "jump", "start": 0, "end": 2, "height": 1.0}]), 1)
        landed = layout.actor_at(self.actor([{"type": "land", "start": 0, "end": 1}]), 1)
        self.assertAlmostEqual(state["y"], 1.0)
        self.assertAlmostEqual(landed["y"], 0.0)
        self.assertEqual(landed["pose"], "kneel")

    def test_grasp_release_throw_and_catch_move_the_held_object(self):
        grasp = layout.actor_at(self.actor([{"type": "grasp", "start": 1, "end": 1, "object": "PARCEL"}]), 1)
        release = layout.actor_at(
            self.actor([{"type": "release", "start": 1, "end": 1, "object": "PARCEL"}], held="PARCEL"), 1
        )
        throw = layout.actor_at(
            self.actor([{"type": "throw", "start": 1, "end": 1, "object": "PARCEL"}], held="PARCEL"), 1
        )
        catch = layout.actor_at(self.actor([{"type": "catch", "start": 0, "end": 1, "object": "PARCEL"}]), 1)
        self.assertEqual(grasp["held"], "PARCEL")
        self.assertIsNone(release["held"])
        self.assertIsNone(throw["held"])
        self.assertEqual(catch["held"], "PARCEL")

    def test_an_event_move_can_use_only_an_at_time(self):
        state = layout.actor_at(self.actor([{"type": "grasp", "at": 1.0, "object": "PARCEL"}]), 1.0)
        self.assertEqual(state["held"], "PARCEL")

    def test_push_and_pull_carry_the_object(self):
        push = layout.actor_at(
            self.actor([{"type": "push", "start": 0, "end": 2, "to": [1, 0], "object": "PARCEL"}]), 1
        )
        pull = layout.actor_at(
            self.actor([{"type": "pull", "start": 0, "end": 2, "to": [-1, 0], "object": "PARCEL"}]), 1
        )
        self.assertAlmostEqual(push["x"], 0.5)
        self.assertAlmostEqual(pull["x"], -0.5)
        self.assertEqual(push["held"], "PARCEL")
        self.assertEqual(push["pose"], "reach")

    def test_rig_blends_two_poses(self):
        state = layout.actor_at(self.actor([{"type": "rig", "start": 0, "end": 2, "from": "stand", "to": "reach"}]), 1)
        joints = layout.resolve_pose(state, make_scene())
        stand = layout.POSES["stand"]["wrist_right"]
        reach = layout.POSES["reach"]["wrist_right"]
        self.assertAlmostEqual(joints["wrist_right"][1], (stand[1] + reach[1]) / 2)
        self.assertAlmostEqual(joints["wrist_right"][2], (stand[2] + reach[2]) / 2)

    def test_occlude_and_reveal_change_visibility(self):
        primitives = [
            {"type": "occlude", "start": 1, "end": 2},
            {"type": "reveal", "start": 2, "end": 2},
        ]
        hidden = layout.actor_at(self.actor(primitives), 1.5)
        shown = layout.actor_at(self.actor(primitives), 2.0)
        self.assertFalse(hidden["visible"])
        self.assertTrue(shown["visible"])

    def test_sequenced_moves_compose_their_end_state(self):
        primitives = [
            {"type": "walk", "start": 0, "end": 2, "to": [2, 0]},
            {"type": "turn", "start": 2, "end": 3, "degrees": 90},
        ]
        state = layout.actor_at(self.actor(primitives), 3)
        self.assertAlmostEqual(state["x"], 2.0)
        self.assertAlmostEqual(state["facing"], 90.0)

    def test_walk_from_is_used_at_the_start_instant(self):
        actor = self.actor([{"type": "walk", "start": 1, "end": 2, "from": [1, 0], "to": [3, 0]}], x=5.0, z=5.0)
        state = layout.actor_at(actor, 1.0)
        self.assertAlmostEqual(state["x"], 1.0)
        self.assertAlmostEqual(state["z"], 0.0)

    def test_a_later_walk_does_not_change_the_opening_pose(self):
        actor = self.actor([{"type": "walk", "start": 1, "end": 2, "to": [2, 0]}])
        self.assertEqual(layout.actor_at(actor, 0.0)["pose"], "stand")
        self.assertEqual(layout.actor_at(actor, 1.0)["pose"], "walk")

    def test_a_later_walk_does_not_override_an_earlier_pose(self):
        actor = self.actor(
            [
                {"type": "reach", "start": 0, "end": 1},
                {"type": "walk", "start": 2, "end": 3, "to": [2, 0]},
            ]
        )
        self.assertEqual(layout.actor_at(actor, 0.5)["pose"], "reach")
        self.assertEqual(layout.actor_at(actor, 2.5)["pose"], "walk")

    def test_push_does_not_attach_its_object_before_its_window(self):
        actor = self.actor([{"type": "push", "start": 1, "end": 2, "to": [2, 0], "object": "PARCEL"}])
        self.assertIsNone(layout.actor_at(actor, 0.5)["held"])
        self.assertEqual(layout.actor_at(actor, 1.5)["held"], "PARCEL")

    def test_a_future_reveal_does_not_hide_an_actor(self):
        actor = self.actor(
            [
                {"type": "occlude", "start": 1, "end": 2},
                {"type": "reveal", "start": 2, "end": 3},
            ]
        )
        self.assertTrue(layout.actor_at(actor, 0.5)["visible"])
        self.assertFalse(layout.actor_at(actor, 1.5)["visible"])
        self.assertTrue(layout.actor_at(actor, 2.5)["visible"])

    def test_a_hidden_actor_stays_hidden_until_its_reveal(self):
        actor = self.actor([{"type": "reveal", "start": 2, "end": 3}], visible=False)
        self.assertFalse(layout.actor_at(actor, 1.5)["visible"])
        self.assertTrue(layout.actor_at(actor, 2.5)["visible"])

    def test_a_later_jump_does_not_cancel_an_earlier_jump(self):
        actor = self.actor(
            [
                {"type": "jump", "start": 0, "end": 1, "height": 1.0},
                {"type": "jump", "start": 1, "end": 2, "height": 1.0},
            ]
        )
        self.assertAlmostEqual(layout.actor_at(actor, 0.5)["y"], 1.0)
        self.assertAlmostEqual(layout.actor_at(actor, 1.5)["y"], 1.0)

    def test_a_later_rig_does_not_reset_an_earlier_rig(self):
        actor = self.actor(
            [
                {"type": "rig", "start": 0, "end": 1, "from": "stand", "to": "reach"},
                {"type": "rig", "start": 2, "end": 3, "from": "stand", "to": "point"},
            ]
        )
        scene = make_scene()
        joints = layout.resolve_pose(layout.actor_at(actor, 1.5), scene)
        self.assertEqual(joints["wrist_right"], layout.POSES["reach"]["wrist_right"])

    def test_an_incomplete_custom_pose_names_the_missing_joints(self):
        joints = {
            name: (0.0, 0.5, 0.0)
            for name in ("head", "neck", "hip", "shoulder_left", "shoulder_right", "elbow_left", "elbow_right")
        }
        scene = make_scene(poses={"partial": joints})
        with self.assertRaises(layout.SceneError) as caught:
            layout.actor_faces({"id": "MAYA", "x": 0, "z": 0, "facing": 0, "pose": "partial"}, scene)
        self.assertIn("wrist_left", str(caught.exception))


class PropPrimitiveTests(unittest.TestCase):
    def prop(self, primitives=None, path=None):
        return {"id": "PARCEL", "box": [0.0, 0.0, 0.4, 0.4], "height": 0.4, "primitives": primitives, "path": path}

    def test_move_and_scroll_trajectories(self):
        moving = layout.prop_at(self.prop([{"type": "move", "start": 0, "end": 2, "to": [2, 0]}]), 1)
        scrolling = layout.prop_at(self.prop([{"type": "scroll", "start": 0, "end": 2, "to": [0, -4]}]), 1)
        self.assertAlmostEqual(moving["x"], 1.0)
        self.assertAlmostEqual(scrolling["z"], -2.0)

    def test_throw_follows_a_parabolic_arc(self):
        state = layout.prop_at(self.prop([{"type": "throw", "start": 0, "end": 2, "to": [2, 0], "height": 1.0}]), 1)
        self.assertAlmostEqual(state["x"], 1.0)
        self.assertAlmostEqual(state["base"], 1.0)

    def test_prop_turn_changes_yaw(self):
        state = layout.prop_at(self.prop([{"type": "turn", "start": 0, "end": 2, "degrees": 90}]), 1)
        self.assertAlmostEqual(state["yaw"], 45.0)

    def test_a_prop_path_still_interpolates(self):
        state = layout.prop_at(self.prop(path=[{"t": 0, "x": 0, "z": 0}, {"t": 2, "x": 2, "z": 1}]), 1)
        self.assertAlmostEqual(state["x"], 1.0)
        self.assertAlmostEqual(state["z"], 0.5)

    def test_prop_move_from_is_used_at_the_start_instant(self):
        prop = {
            "id": "P",
            "box": [5.0, 5.0, 0.4, 0.4],
            "height": 0.4,
            "primitives": [{"type": "move", "start": 1, "end": 2, "from": [1, 0], "to": [3, 0]}],
        }
        state = layout.prop_at(prop, 1.0)
        self.assertAlmostEqual(state["x"], 1.0)
        self.assertAlmostEqual(state["z"], 0.0)

    def test_held_object_follows_the_hand(self):
        prop = {"id": "PARCEL", "box": [-20.0, -20.0, 0.3, 0.3], "height": 0.3, "color": "#aa8866"}
        actor = {"id": "MAYA", "x": 1.0, "z": 1.0, "facing": 0, "pose": "reach", "held": "PARCEL"}
        camera = make_camera([], (0.2, 1.5, 0.2), (1.0, 1.0, 1.0), 60)
        held_scene = make_scene(props=[prop], actors=[actor])
        free_scene = make_scene(props=[prop], actors=[{**actor, "held": None}])
        _, held_boxes = layout.render_frame(held_scene, camera, "T1", 320, 180)
        _, free_boxes = layout.render_frame(free_scene, camera, "T1", 320, 180)
        self.assertIn("PARCEL", held_boxes)
        self.assertNotIn("PARCEL", free_boxes)

    def test_a_future_reveal_does_not_hide_a_visible_prop(self):
        self.assertTrue(layout.prop_at(self.prop([{"type": "reveal", "start": 2, "end": 3}]), 1.0)["visible"])
        self.assertTrue(layout.prop_at(self.prop([{"type": "reveal", "start": 2, "end": 3}]), 2.5)["visible"])

    def test_a_hidden_prop_stays_hidden_until_its_reveal(self):
        prop = self.prop([{"type": "reveal", "start": 2, "end": 3}])
        prop["visible"] = False
        self.assertFalse(layout.prop_at(prop, 1.5)["visible"])
        self.assertTrue(layout.prop_at(prop, 2.5)["visible"])

    def prop_center(self, prop, actor, seconds):
        scene = make_scene(props=[prop], actors=[actor])
        faces = [face for face in layout.scene_faces(scene, "T1", seconds) if face[2] == "PARCEL"]
        self.assertTrue(faces)
        xs = [point[0] for face in faces for point in face[0]]
        zs = [point[2] for face in faces for point in face[0]]
        return ((min(xs) + max(xs)) / 2.0, (min(zs) + max(zs)) / 2.0)

    def test_a_released_prop_stays_where_the_hand_let_it_go(self):
        prop = {"id": "PARCEL", "box": [9.0, 9.0, 0.4, 0.4], "height": 0.4, "color": "#aa8866"}
        actor = {
            "id": "MAYA",
            "x": 1.0,
            "z": 1.0,
            "facing": 0,
            "pose": "reach",
            "held": "PARCEL",
            "primitives": [{"type": "release", "at": 1.0, "object": "PARCEL"}],
        }
        scene = make_scene(props=[prop], actors=[actor])
        hand = layout.hand_position(layout.actor_at(actor, 1.0), scene)
        x, z = self.prop_center(prop, actor, 1.5)
        self.assertAlmostEqual(x, hand[0])
        self.assertAlmostEqual(z, hand[2])

    def test_a_released_prop_with_its_own_move_uses_the_move(self):
        prop = {
            "id": "PARCEL",
            "box": [9.0, 9.0, 0.4, 0.4],
            "height": 0.4,
            "color": "#aa8866",
            "primitives": [{"type": "move", "start": 1.0, "end": 2.0, "from": [1.0, 1.0], "to": [2.0, 1.0]}],
        }
        actor = {
            "id": "MAYA",
            "x": 1.0,
            "z": 1.0,
            "facing": 0,
            "pose": "reach",
            "held": "PARCEL",
            "primitives": [{"type": "release", "at": 1.0, "object": "PARCEL"}],
        }
        x, _z = self.prop_center(prop, actor, 1.5)
        self.assertAlmostEqual(x, 1.5)


class ProxyTierTests(unittest.TestCase):
    def test_the_three_proxy_tiers_render_and_differ_in_detail(self):
        scene = make_scene()
        capsule = layout.actor_faces({"id": "SAM", "x": 1, "z": 1, "facing": 0}, scene)
        figure = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0}, scene)
        rigged = layout.actor_faces({"id": "RIG", "x": 1, "z": 1, "facing": 0}, scene)
        self.assertGreater(len(figure), len(capsule))
        self.assertEqual(len(rigged), len(figure))

    def test_geometry_and_vehicle_proxies_render_boxes(self):
        scene = make_scene(characters={"BOX": layout.Character((10, 20, 30), 1.7, "geometry")})
        faces = layout.actor_faces({"id": "BOX", "x": 0, "z": 0, "facing": 0}, scene)
        self.assertTrue(faces)
        vehicle_scene = make_scene(characters={"CAR": layout.Character((10, 20, 30), 1.5, "vehicle")})
        vehicle = layout.actor_faces({"id": "CAR", "x": 0, "z": 0, "facing": 0}, vehicle_scene)
        self.assertGreater(len(vehicle), 6)

    def test_rigged_and_figure_share_geometry_but_rigged_blends(self):
        scene = make_scene()
        stand = layout.actor_faces({"id": "RIG", "x": 1, "z": 1, "facing": 0, "pose": "stand"}, scene)
        figure = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0, "pose": "stand"}, scene)
        blended = layout.actor_faces(
            {
                "id": "RIG",
                "x": 1,
                "z": 1,
                "facing": 0,
                "pose": "stand",
                "rig": {"from": "stand", "to": "reach", "blend": 1.0},
            },
            scene,
        )
        self.assertEqual(len(stand), len(figure))
        self.assertNotEqual(stand, blended)
        rigged_pose = layout.resolve_pose(
            {"id": "RIG", "pose": "stand", "rig": {"from": "stand", "to": "reach", "blend": 1.0}}, scene
        )
        figure_pose = layout.resolve_pose({"id": "MAYA", "pose": "stand"}, scene)
        self.assertEqual(rigged_pose["wrist_right"], layout.POSES["reach"]["wrist_right"])
        self.assertNotEqual(rigged_pose["wrist_right"], figure_pose["wrist_right"])

    def test_a_jump_lifts_the_rendered_figure(self):
        scene = make_scene()
        ground = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0, "y": 0.0}, scene)
        raised = layout.actor_faces({"id": "MAYA", "x": 1, "z": 1, "facing": 0, "y": 1.0}, scene)
        self.assertNotEqual(ground, raised)


class OcclusionTests(unittest.TestCase):
    def scene_and_camera(self):
        props = [
            {
                "id": "BLOCK",
                "box": [0.0, 0.9, 2.0, 1.0],
                "height": 2.0,
                "color": "#333333",
                "primitives": [{"type": "occlude", "start": 0, "end": 1}],
            }
        ]
        scene = make_scene(
            props=props,
            actors=[{"id": "MAYA", "x": 0, "z": 2, "facing": 180, "pose": "stand"}],
            cameras={"C1": make_camera([], (0, 1, 0), (0, 1, 1))},
        )
        return scene, scene.cameras["C1"]

    def test_a_nearer_prop_hides_an_actor_and_a_hidden_prop_does_not(self):
        scene, camera = self.scene_and_camera()
        hidden = layout.occlusion_report(scene, camera, "T1", 0.5, 320, 180)
        shown = layout.occlusion_report(scene, camera, "T1", 1.5, 320, 180)
        self.assertEqual(hidden["MAYA"], 0.0)
        self.assertGreater(shown["MAYA"], 0.5)
        best = layout.max_occlusion(scene, camera, "T1", [0.5, 1.5], 320, 180, [0, 1])
        self.assertEqual(best["time"], 1.5)
        self.assertEqual(best["actor"], "MAYA")

    def test_max_occlusion_returns_the_real_guide_frame(self):
        scene, camera = self.scene_and_camera()
        best = layout.max_occlusion(scene, camera, "T1", [0.5, 1.5], 320, 180, indices=[5, 15])
        self.assertEqual(best["time"], 1.5)
        self.assertEqual(best["frame"], 15)

    def test_occlusion_samples_use_ceil_and_include_the_last_frame(self):
        times = [index / 24 for index in range(95)]
        sampled, indices = layout.occlusion_samples(times, 48)
        self.assertLess(len(sampled), 95)
        self.assertEqual(len(sampled), len(indices))
        self.assertEqual(indices[-1], 94)
        self.assertEqual(sampled[-1], times[-1])
        sampled, indices = layout.occlusion_samples([index / 24 for index in range(96)], 48)
        self.assertEqual(indices[-1], 95)
        self.assertLessEqual(len(indices), 49)

    def test_a_long_wall_does_not_hide_an_actor_in_front_of_it(self):
        wall = {"id": "W", "from": [6, 0], "to": [6, 4], "height": 2.6}
        camera = make_camera([], (0.2, 1.8, -1.0), (0.5, 1.0, 1.1), 60)
        scene = make_scene(
            actors=[{"id": "MAYA", "x": 5.5, "z": 3.4, "facing": 180, "pose": "stand"}],
            cameras={"C1": camera},
            walls=[wall],
        )
        self.assertEqual(layout.occlusion_report(scene, camera, "T1", 0.0, 384, 216)["MAYA"], 0.0)

    def test_a_vehicle_behind_a_narrow_post_reports_a_fraction(self):
        post = {"id": "POST", "box": [0.0, 1.5, 0.2, 0.2], "height": 2.6, "color": "#333333"}
        camera = make_camera([], (0.0, 1.0, 0.0), (0.0, 1.0, 1.0), 60)
        scene = make_scene(
            characters={"CAR": layout.Character((60, 120, 140), 1.5, "vehicle")},
            props=[post],
            actors=[{"id": "CAR", "x": 0.0, "z": 3.0, "facing": 0, "pose": "stand"}],
            cameras={"C1": camera},
        )
        score = layout.occlusion_report(scene, camera, "T1", 0.0, 384, 216)["CAR"]
        self.assertGreater(score, 0.0)
        self.assertLess(score, 1.0)


class SceneFormatTests(unittest.TestCase):
    def write(self, scene):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = pathlib.Path(directory.name) / "scene.json"
        path.write_text(json.dumps(scene))
        return path

    def base(self):
        return {
            "room": {"floor": FLOOR, "props": [{"id": "P", "box": [1, 1, 1, 1], "height": 1}]},
            "characters": {"MAYA": {"color": "#c8443c", "proxy": "figure"}},
            "timeline": {"T1": {"actors": [{"id": "MAYA", "x": 1, "z": 1}]}},
            "cameras": {"C1": {"position": [0, 1, 0], "aim": [1, 1, 1]}},
        }

    def test_ids_are_stable_across_two_loads_and_sorted(self):
        path = self.write(self.base())
        first = layout.load_scene(path)
        second = layout.load_scene(path)
        self.assertEqual(layout.scene_ids(first), layout.scene_ids(second))
        self.assertEqual(layout.scene_ids(first)["actors"], ["MAYA"])
        self.assertEqual(layout.scene_ids(first)["props"], ["P"])

    def test_a_sequence_is_validated_and_kept(self):
        scene = self.base()
        scene["sequence"] = {
            "fps": 24,
            "clips": [{"id": "SH01", "start": 0, "duration": 5, "camera": "C1", "world_time": "T1"}],
        }
        loaded = layout.load_scene(self.write(scene))
        self.assertEqual(loaded.sequence["fps"], 24.0)
        self.assertEqual(loaded.sequence["duration"], 5.0)

    def test_a_sequence_refuses_an_unknown_camera(self):
        scene = self.base()
        scene["sequence"] = {
            "fps": 24,
            "clips": [{"id": "SH01", "start": 0, "duration": 5, "camera": "C9", "world_time": "T1"}],
        }
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))

    def test_duplicate_prop_ids_are_refused(self):
        scene = self.base()
        scene["room"]["props"] = [
            {"id": "P", "box": [1, 1, 1, 1], "height": 1},
            {"id": "P", "box": [2, 1, 1, 1], "height": 1},
        ]
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))

    def test_a_timeline_refuses_two_actors_with_one_id(self):
        scene = self.base()
        scene["timeline"]["T1"]["actors"].append({"id": "MAYA", "x": 2, "z": 1})
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))

    def test_a_legacy_proxy_loads_as_a_figure(self):
        scene = self.base()
        scene["characters"]["MAYA"]["proxy"] = "snowman"
        loaded = layout.load_scene(self.write(scene))
        self.assertEqual(loaded.characters["MAYA"].proxy, "figure")
        faces = layout.actor_faces({"id": "MAYA", "x": 0, "z": 0, "facing": 0}, loaded)
        self.assertTrue(faces)

    def test_a_prop_path_needs_x_and_z_at_load(self):
        scene = self.base()
        scene["room"]["props"][0]["path"] = [{"t": 0}]
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))

    def test_an_unknown_camera_primitive_is_refused(self):
        scene = self.base()
        scene["cameras"]["C1"]["primitives"] = [{"type": "teleport", "start": 0, "end": 1}]
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))

    def test_an_unknown_actor_primitive_is_refused(self):
        scene = self.base()
        scene["timeline"]["T1"]["actors"][0]["primitives"] = [{"type": "fly", "start": 0, "end": 1}]
        with self.assertRaises(layout.SceneError):
            layout.load_scene(self.write(scene))


GUIDE_SCENE = {
    "room": {
        "floor": FLOOR,
        "walls": [{"id": "W1", "from": [0, 0], "to": [4, 0], "height": 2.6}],
        "props": [{"id": "PARCEL", "box": [2.0, 1.0, 0.3, 0.3], "height": 0.3, "color": "#aa8866"}],
    },
    "characters": {
        "MAYA": {"color": "#c8443c", "height": 1.68, "proxy": "figure"},
        "CAR": {"color": "#3d6fbf", "height": 1.5, "proxy": "vehicle"},
    },
    "timeline": {
        "T1": {
            "state": "MAYA walks and the car passes",
            "actors": [
                {
                    "id": "MAYA",
                    "x": 0.5,
                    "z": 1.0,
                    "facing": 90,
                    "pose": "stand",
                    "primitives": [
                        {"type": "walk", "start": 0, "end": 0.4, "to": [2.0, 1.0]},
                        {"type": "grasp", "start": 0.25, "end": 0.25, "object": "PARCEL"},
                    ],
                },
                {
                    "id": "CAR",
                    "x": 3.5,
                    "z": 2.5,
                    "facing": 270,
                    "pose": "stand",
                    "primitives": [{"type": "drive", "start": 0, "end": 0.5, "to": [1.0, 2.5]}],
                },
            ],
        }
    },
    "cameras": {
        "C1": {
            "position": [0.2, 1.5, 0.2],
            "aim": [1.5, 1.0, 1.3],
            "fov": 50,
            "primitives": [
                {"type": "push_in", "start": 0, "end": 0.5, "distance": 0.5, "ease": "ease_in_out"},
                {"type": "handheld", "start": 0, "end": 0.5, "seed": "guide", "amplitude": 0.005},
            ],
        }
    },
    "sequence": {
        "fps": 24,
        "clips": [
            {"id": "SH01", "start": 0, "duration": 0.5, "camera": "C1", "world_time": "T1"},
            {
                "id": "SH02",
                "start": 0,
                "duration": 0.5,
                "camera": "C1",
                "world_time": "T1",
                "offset": 0.25,
            },
        ],
    },
}

GUIDE_PROJECT = {
    "id": "guide-film",
    "title": "Guide film",
    "settings": {"aspect_ratio": "16:9", "fps": 24},
    "staging": {"scene": "storyboard/staging/v001/scene.json"},
    "shots": [
        {
            "id": "SH01",
            "start": 0,
            "duration": 0.5,
            "staging": {"camera": "C1", "world_time": "T1"},
            "contacts": [{"time": 0.25, "label": "grasp"}],
        }
    ],
}


class GuideExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        staging = self.root / "storyboard/staging/v001"
        staging.mkdir(parents=True)
        (staging / "scene.json").write_text(json.dumps(GUIDE_SCENE))
        self.project_path = self.root / "project.json"
        self.project_path.write_text(json.dumps(GUIDE_PROJECT))
        self.project = json.loads(self.project_path.read_text())
        self.scene = layout.load_scene(staging / "scene.json")
        self.shot = self.project["shots"][0]

    def tearDown(self):
        self.temp.cleanup()

    def guide(self, out_name="guide", **kwargs):
        out = self.root / out_name
        metadata = layout.render_motion_guide(self.project, self.scene, self.shot, out, 320, 180, **kwargs)
        return out, metadata

    def test_metadata_reports_the_exact_frame_grid(self):
        out, metadata = self.guide()
        self.assertEqual(metadata["fps"], 24)
        self.assertEqual(metadata["frame_count"], 12)
        self.assertEqual((metadata["width"], metadata["height"]), (320, 180))
        self.assertEqual(metadata["duration"], 0.5)
        self.assertEqual(metadata["start"], 0.0)
        self.assertEqual(metadata["end"], 0.5)
        self.assertEqual(metadata["keyframes"]["start"], "keyframes/start.png")
        self.assertEqual(metadata["keyframes"]["contacts"][0]["frame"], 6)
        self.assertEqual(metadata["keyframes"]["contacts"][0]["world_time"], 0.25)
        self.assertTrue((out / "guide.json").exists())

    def test_the_guide_writes_every_declared_frame_and_keyframe(self):
        out, metadata = self.guide(masks=True)
        frames = sorted((out / "frames").glob("*.png"))
        masks = sorted((out / "masks").glob("*.png"))
        self.assertEqual(len(frames), 12)
        self.assertEqual(len(masks), 12)
        for name in ("start", "middle", "end", "contact-grasp", "max-occlusion"):
            self.assertTrue((out / "keyframes" / f"{name}.png").exists(), name)
        self.assertTrue((out / "camera-preview.png").exists())
        self.assertTrue((out / "staging-map.png").exists())
        self.assertTrue((out / "motion-guide.mp4").exists())
        self.assertEqual(metadata["masks"], "masks")

    def test_repeated_renders_produce_the_same_frames_and_ids(self):
        out, first = self.guide()
        before = {path.name: path.read_bytes() for path in (out / "frames").glob("*.png")}
        before_video = (out / "motion-guide.mp4").read_bytes()
        _, second = self.guide()
        after = {path.name: path.read_bytes() for path in (out / "frames").glob("*.png")}
        self.assertEqual(before, after)
        self.assertEqual(first, second)
        self.assertEqual(first["ids"], second["ids"])
        self.assertEqual(before_video, (out / "motion-guide.mp4").read_bytes())

    def test_a_contact_outside_the_guide_window_is_refused(self):
        for contact in ({"time": 7.0, "label": "late"}, {"time": -0.1, "label": "early"}):
            self.shot["contacts"] = [contact]
            with self.assertRaises(layout.SceneError):
                self.guide()

    def test_a_contact_at_the_exclusive_end_maps_to_the_last_frame(self):
        self.shot["contacts"] = [{"time": 0.5, "label": "end"}]
        _out, metadata = self.guide()
        self.assertEqual(metadata["keyframes"]["contacts"][0]["frame"], 11)

    def test_contacts_with_the_same_safe_label_get_distinct_files(self):
        self.shot["contacts"] = [
            {"time": 0.1, "label": "A B"},
            {"time": 0.2, "label": "A/B"},
        ]
        out, metadata = self.guide()
        files = [contact["file"] for contact in metadata["keyframes"]["contacts"]]
        self.assertEqual(len(set(files)), 2)
        for file in files:
            self.assertTrue((out / file).exists(), file)

    def test_an_action_that_starts_later_leaves_the_opening_frame_clean(self):
        scene = json.loads(json.dumps(GUIDE_SCENE))
        walk = scene["timeline"]["T1"]["actors"][0]["primitives"][0]
        walk["start"] = 0.25
        walk["end"] = 0.5
        staging = self.root / "storyboard/staging/v001/scene.json"
        staging.write_text(json.dumps(scene))
        self.scene = layout.load_scene(staging)

        expected = json.loads(json.dumps(scene))
        expected["timeline"]["T1"]["actors"][0]["primitives"] = []
        expected_path = self.root / "expected-scene.json"
        expected_path.write_text(json.dumps(expected))
        expected_scene = layout.load_scene(expected_path)
        expected_camera = layout.camera_at(expected_scene.cameras["C1"], 0.0, layout.actor_lookup(expected_scene, "T1"))
        expected_image, _ = layout.render_frame(expected_scene, expected_camera, "T1", 320, 180, seconds=0.0)

        out, _metadata = self.guide()
        with layout.Image.open(out / "keyframes/start.png") as image:
            self.assertEqual(image.convert("RGB").tobytes(), expected_image.convert("RGB").tobytes())

    def test_the_clean_frames_carry_no_review_overlay(self):
        out, _metadata = self.guide()
        frames = sorted((out / "frames").glob("*.png"))
        for name, index in (("start", 0), ("middle", 6), ("end", 11)):
            self.assertEqual(frames[index].read_bytes(), (out / "keyframes" / f"{name}.png").read_bytes())
        review_colors = {(20, 20, 20), (40, 40, 40), (80, 80, 80), (90, 90, 90), (150, 150, 150), (255, 255, 255)}
        with layout.Image.open(frames[0]) as image:
            colors = {color for _count, color in image.convert("RGB").getcolors(maxcolors=1_000_000)}
        self.assertFalse(colors & review_colors)
        self.assertFalse(any(max(color) <= 30 for color in colors), "a dark gaze or debug marker is in the clean frame")

    def test_a_sequence_clip_selects_its_camera_and_time_offset(self):
        out_a, _first = self.guide(out_name="clip-a", clip="SH01")
        out_b, second = self.guide(out_name="clip-b", clip="SH02")
        self.assertEqual(second["clip"], "SH02")
        self.assertEqual(second["time_offset"], 0.25)
        self.assertEqual(second["world_start"], 0.25)
        self.assertEqual(second["world_end"], 0.75)
        self.assertNotEqual(
            (out_a / "frames" / "0000.png").read_bytes(),
            (out_b / "frames" / "0000.png").read_bytes(),
        )

    def test_the_guide_cli_accepts_a_sequence_clip(self):
        out = self.root / "cli-clip"
        status = layout.main(
            [
                "guide",
                str(self.project_path),
                "--shot",
                "SH01",
                "--out-dir",
                str(out),
                "--clip",
                "SH02",
            ]
        )
        self.assertEqual(status, 0)
        metadata = json.loads((out / "guide.json").read_text())
        self.assertEqual(metadata["clip"], "SH02")
        self.assertEqual(metadata["time_offset"], 0.25)

    def test_the_video_is_silent_and_has_the_exact_grid(self):
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg and ffprobe are not on PATH")
        out, _ = self.guide(ffmpeg=ffmpeg)
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-count_frames",
                "-show_entries",
                "stream=codec_type,width,height,r_frame_rate,nb_read_frames",
                "-of",
                "json",
                str(out / "motion-guide.mp4"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        streams = json.loads(result.stdout)["streams"]
        self.assertEqual([stream["codec_type"] for stream in streams], ["video"])
        self.assertEqual(streams[0]["nb_read_frames"], "12")
        self.assertEqual(streams[0]["r_frame_rate"], "24/1")
        self.assertEqual((streams[0]["width"], streams[0]["height"]), (320, 180))

    def test_the_guide_refuses_a_frame_count_past_the_duration(self):
        with self.assertRaises(layout.SceneError):
            self.guide(frames=13)

    def test_render_frame_is_deterministic(self):
        camera = layout.camera_at(self.scene.cameras["C1"], 0.2, layout.actor_lookup(self.scene, "T1"))
        first, first_boxes = layout.render_frame(self.scene, camera, "T1", 320, 180, seconds=0.2)
        second, second_boxes = layout.render_frame(self.scene, camera, "T1", 320, 180, seconds=0.2)
        self.assertEqual(first.tobytes(), second.tobytes())
        self.assertEqual(first_boxes, second_boxes)


class DocumentationTests(unittest.TestCase):
    def test_every_documented_pose_exists(self):
        doc = pathlib.Path(__file__).resolve().parent.parent / "references/blockout.md"
        line = next(text for text in doc.read_text().splitlines() if "The tool ships these poses" in text)
        pose_sentence = line.split("Add or override")[0]
        self.assertEqual(set(re.findall(r"`([a-z_]+)`", pose_sentence)), set(layout.POSES))


if __name__ == "__main__":
    unittest.main()
