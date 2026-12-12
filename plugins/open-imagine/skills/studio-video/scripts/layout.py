#!/usr/bin/env python3
"""Draw a blockout for a project: one top-down map and one projected layout per shot.

The scene file holds the geometry. `project.json` holds which camera and world
time each shot uses. The renderer writes the plan, a clean first-frame layout
per shot, a review card with a legend, a people mask, and a sidecar of projected
boxes. With a camera path or an actor path it also writes start, middle and end
previews, a GIF, and optionally an MP4 to drive Layout to Render.

Read references/blockout.md before you use it. Pillow only. No GPU, no network.

    python3 layout.py build /abs/project.json --out-dir storyboard/staging/v001 --update-manifest
    python3 layout.py shot  /abs/project.json --shot SH01 --out /abs/SH01/layout.png
    python3 layout.py map   /abs/project.json --out /abs/map.png
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import shutil
import subprocess
import sys
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

Vec3 = tuple[float, float, float]
Polygon = list[Vec3]

NEAR = 0.05
LIGHT = (-0.35, 0.85, 0.40)
FONT = ImageFont.load_default()


class SceneError(ValueError):
    """The scene file or the project cannot produce a blockout."""


# --- vectors -----------------------------------------------------------------


def vec(a: Vec3, b: Vec3) -> Vec3:
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2])


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a: Vec3) -> Vec3:
    length = math.sqrt(dot(a, a))
    if length < 1e-9:
        raise SceneError("a zero-length direction cannot define a camera, wall or limb")
    return scale(a, 1.0 / length)


def lerp(a: Vec3, b: Vec3, t: float) -> Vec3:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def parse_point(value, where: str) -> Vec3:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SceneError(f"{where} must be [x, y, z]")
    try:
        return (float(value[0]), float(value[1]), float(value[2]))
    except (TypeError, ValueError) as error:
        raise SceneError(f"{where} must hold three numbers") from error


def parse_color(value, where: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not value.startswith("#") or len(value) != 7:
        raise SceneError(f"{where} must be a #rrggbb colour")
    try:
        return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))
    except ValueError as error:
        raise SceneError(f"{where} must be a #rrggbb colour") from error


def shade(color: tuple[int, int, int], normal: Vec3) -> tuple[int, int, int]:
    light = unit(LIGHT)
    amount = 0.55 + 0.45 * max(0.0, dot(unit(normal), light))
    return tuple(min(255, max(0, int(channel * amount))) for channel in color)


def face_normal(points: Polygon) -> Vec3:
    for index in range(1, len(points) - 1):
        normal = cross(vec(points[0], points[index]), vec(points[0], points[index + 1]))
        if dot(normal, normal) > 1e-12:
            return unit(normal)
    return (0.0, 1.0, 0.0)


# --- scene -------------------------------------------------------------------


@dataclass
class Camera:
    position: Vec3
    aim: Vec3
    fov: float
    label: str
    path: list[dict]


@dataclass
class Character:
    color: tuple[int, int, int]
    height: float
    proxy: str


@dataclass
class Scene:
    room_floor: list[tuple[float, float]]
    walls: list[dict]
    props: list[dict]
    characters: dict[str, Character]
    cameras: dict[str, Camera]
    timeline: dict[str, dict]
    poses: dict[str, dict[str, Vec3]]

    @property
    def timeline_states(self) -> dict[str, str]:
        return {key: str(entry.get("state", "")) for key, entry in self.timeline.items()}


def load_scene(path: pathlib.Path) -> Scene:
    try:
        raw = json.loads(path.read_text())
    except OSError as error:
        raise SceneError(f"cannot read the scene file {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SceneError(f"the scene file {path} is not valid JSON: {error}") from error
    if not isinstance(raw, dict):
        raise SceneError("the scene file must hold an object")

    room = raw.get("room") or {}
    floor = room.get("floor")
    if not isinstance(floor, list) or len(floor) < 3:
        raise SceneError("scene.room.floor must hold at least three [x, z] points")
    room_floor = []
    for index, point in enumerate(floor):
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise SceneError(f"scene.room.floor[{index}] must be [x, z]")
        room_floor.append((float(point[0]), float(point[1])))

    walls = list(room.get("walls") or [])
    for index, wall in enumerate(walls):
        for field in ("from", "to"):
            if field not in wall:
                raise SceneError(f"scene.room.walls[{index}] needs {field}")
        if float(wall.get("height", 2.6)) <= 0:
            raise SceneError(f"scene.room.walls[{index}].height must be positive")

    props = list(room.get("props") or [])
    for index, prop in enumerate(props):
        if "box" not in prop or len(prop["box"]) != 4:
            raise SceneError(f"scene.room.props[{index}].box must be [x, z, width, depth]")
        if float(prop.get("height", 0)) <= 0:
            raise SceneError(f"scene.room.props[{index}].height must be positive")

    characters = {}
    for key, value in (raw.get("characters") or {}).items():
        characters[key] = Character(
            color=parse_color(value.get("color"), f"scene.characters.{key}.color"),
            height=float(value.get("height", 1.7)),
            proxy=str(value.get("proxy", "figure")),
        )
    if not characters:
        raise SceneError("scene.characters needs at least one character")

    cameras = {}
    for key, value in (raw.get("cameras") or {}).items():
        cameras[key] = Camera(
            position=parse_point(value.get("position"), f"scene.cameras.{key}.position"),
            aim=parse_point(value.get("aim"), f"scene.cameras.{key}.aim"),
            fov=float(value.get("fov", 47)),
            label=str(value.get("label", key)),
            path=list(value.get("path") or []),
        )
    if not cameras:
        raise SceneError("scene.cameras needs at least one camera")
    for key, camera in cameras.items():
        if not 5 <= camera.fov <= 150:
            raise SceneError(f"scene.cameras.{key}.fov must be between 5 and 150 degrees")
        for index, step in enumerate(camera.path):
            for field in ("position", "aim"):
                if field not in step:
                    raise SceneError(f"scene.cameras.{key}.path[{index}] needs {field}")

    timeline = {}
    for key, value in (raw.get("timeline") or {}).items():
        actors = value.get("actors") or []
        for index, actor in enumerate(actors):
            if actor.get("id") not in characters:
                raise SceneError(f"scene.timeline.{key}.actors[{index}].id names no character")
            for step, move in enumerate(actor.get("path") or []):
                if "x" not in move or "z" not in move:
                    raise SceneError(f"scene.timeline.{key}.actors[{index}].path[{step}] needs x and z")
        visible = value.get("props")
        if visible is not None:
            known = {str(prop.get("id", f"P{index + 1}")) for index, prop in enumerate(props)}
            unknown = [item for item in visible if item not in known]
            if unknown:
                raise SceneError(f"scene.timeline.{key}.props names no prop: {', '.join(unknown)}")
            visible = list(visible)
        timeline[key] = {"state": str(value.get("state", "")), "actors": actors, "props": visible}
    if not timeline:
        raise SceneError("scene.timeline needs at least one world-time state")

    poses = {}
    for name, joints in (raw.get("poses") or {}).items():
        poses[name] = {key: parse_point(value, f"scene.poses.{name}.{key}") for key, value in joints.items()}
    return Scene(room_floor, walls, props, characters, cameras, timeline, poses)


# --- geometry ----------------------------------------------------------------


def rotate_y(point: Vec3, degrees: float) -> Vec3:
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    return (point[0] * cosine + point[2] * sine, point[1], -point[0] * sine + point[2] * cosine)


def box_faces(
    center: Vec3, size: Vec3, yaw: float, color: tuple[int, int, int], label: str
) -> list[tuple[Polygon, tuple[int, int, int], str]]:
    half = scale(size, 0.5)
    corners = []
    for x in (-1, 1):
        for y in (-1, 1):
            for z in (-1, 1):
                local = (x * half[0], y * half[1], z * half[2])
                corners.append(add(center, rotate_y(local, yaw)))
    # Index order matches the (-1/+1) loop: bit 0 = x, bit 1 = y, bit 2 = z.
    faces = [
        (0, 1, 3, 2),
        (4, 6, 7, 5),
        (0, 4, 5, 1),
        (2, 3, 7, 6),
        (0, 2, 6, 4),
        (1, 5, 7, 3),
    ]
    result = []
    for face in faces:
        points = [corners[index] for index in face]
        result.append((points, shade(color, face_normal(points)), label))
    return result


def segment_faces(
    start: Vec3, end: Vec3, radius: float, color: tuple[int, int, int], label: str, sides: int = 8
) -> list[tuple[Polygon, tuple[int, int, int], str]]:
    axis = unit(vec(start, end))
    reference = (0.0, 1.0, 0.0) if abs(axis[1]) < 0.9 else (1.0, 0.0, 0.0)
    across = unit(cross(axis, reference))
    other = unit(cross(axis, across))
    ring_start, ring_end = [], []
    for step in range(sides):
        angle = 2 * math.pi * step / sides
        offset = add(scale(across, radius * math.cos(angle)), scale(other, radius * math.sin(angle)))
        ring_start.append(add(start, offset))
        ring_end.append(add(end, offset))
    faces: list[tuple[Polygon, tuple[int, int, int], str]] = []
    for step in range(sides):
        index = (step + 1) % sides
        points = [ring_start[step], ring_start[index], ring_end[index], ring_end[step]]
        faces.append((points, shade(color, face_normal(points)), label))
    faces.append((list(reversed(ring_start)), shade(color, scale(axis, -1)), label))
    faces.append((ring_end, shade(color, axis), label))
    return faces


def wall_faces(wall: dict, label: str) -> list[tuple[Polygon, tuple[int, int, int], str]]:
    start = (float(wall["from"][0]), 0.0, float(wall["from"][1]))
    end = (float(wall["to"][0]), 0.0, float(wall["to"][1]))
    length = math.hypot(end[0] - start[0], end[2] - start[2])
    if length < 1e-6:
        raise SceneError(f"wall {label} starts and ends at the same point")
    direction = ((end[0] - start[0]) / length, 0.0, (end[2] - start[2]) / length)
    yaw = math.degrees(math.atan2(direction[2], direction[0]))
    thickness = float(wall.get("thickness", 0.12))
    height = float(wall.get("height", 2.6))
    color = parse_color(wall.get("color", "#d8d4cc"), f"scene.room.walls[{label}].color")

    spans = [(0.0, length, 0.0, height)]
    for opening in wall.get("openings") or []:
        low = float(opening.get("from", 0.0))
        high = float(opening.get("to", 0.0))
        bottom = float(opening.get("bottom", 0.0))
        top = float(opening.get("top", height))
        if not 0 <= low < high <= length:
            raise SceneError(f"wall {label} has an opening outside the wall: {low} to {high}")
        next_spans = []
        for span_low, span_high, span_bottom, span_top in spans:
            if high <= span_low or low >= span_high:
                next_spans.append((span_low, span_high, span_bottom, span_top))
                continue
            if low > span_low:
                next_spans.append((span_low, low, span_bottom, span_top))
            if high < span_high:
                next_spans.append((high, span_high, span_bottom, span_top))
            if bottom > span_bottom:
                next_spans.append((max(low, span_low), min(high, span_high), span_bottom, bottom))
            if top < span_top:
                next_spans.append((max(low, span_low), min(high, span_high), top, span_top))
        spans = next_spans

    faces = []
    for low, high, bottom, top in spans:
        middle = (low + high) / 2.0
        center = (
            start[0] + direction[0] * middle,
            (bottom + top) / 2.0,
            start[2] + direction[2] * middle,
        )
        size = (high - low, top - bottom, thickness)
        faces.extend(box_faces(center, size, yaw, color, label))
    return faces


POSES = {
    "stand": {
        "head": (0.0, 0.93, 0.0),
        "neck": (0.0, 0.84, 0.0),
        "shoulder_left": (-0.10, 0.82, 0.0),
        "shoulder_right": (0.10, 0.82, 0.0),
        "elbow_left": (-0.13, 0.66, 0.0),
        "elbow_right": (0.13, 0.66, 0.0),
        "wrist_left": (-0.14, 0.50, 0.0),
        "wrist_right": (0.14, 0.50, 0.0),
        "hip": (0.0, 0.50, 0.0),
        "hip_left": (-0.07, 0.50, 0.0),
        "hip_right": (0.07, 0.50, 0.0),
        "knee_left": (-0.08, 0.28, 0.0),
        "knee_right": (0.08, 0.28, 0.0),
        "ankle_left": (-0.08, 0.04, 0.0),
        "ankle_right": (0.08, 0.04, 0.0),
    },
    "walk": {
        "head": (0.0, 0.93, 0.0),
        "neck": (0.0, 0.84, 0.0),
        "shoulder_left": (-0.10, 0.82, 0.0),
        "shoulder_right": (0.10, 0.82, 0.0),
        "elbow_left": (-0.13, 0.66, -0.08),
        "elbow_right": (0.13, 0.66, 0.08),
        "wrist_left": (-0.14, 0.51, -0.14),
        "wrist_right": (0.14, 0.51, 0.14),
        "hip": (0.0, 0.50, 0.0),
        "hip_left": (-0.07, 0.50, 0.0),
        "hip_right": (0.07, 0.50, 0.0),
        "knee_left": (-0.08, 0.28, 0.10),
        "knee_right": (0.08, 0.28, -0.10),
        "ankle_left": (-0.08, 0.04, 0.20),
        "ankle_right": (0.08, 0.04, -0.18),
    },
    "sit": {
        "head": (0.0, 0.93, 0.0),
        "neck": (0.0, 0.84, 0.0),
        "shoulder_left": (-0.10, 0.82, 0.0),
        "shoulder_right": (0.10, 0.82, 0.0),
        "elbow_left": (-0.13, 0.66, 0.05),
        "elbow_right": (0.13, 0.66, 0.05),
        "wrist_left": (-0.14, 0.56, 0.16),
        "wrist_right": (0.14, 0.56, 0.16),
        "hip": (0.0, 0.46, 0.0),
        "hip_left": (-0.07, 0.46, 0.0),
        "hip_right": (0.07, 0.46, 0.0),
        "knee_left": (-0.08, 0.44, 0.28),
        "knee_right": (0.08, 0.44, 0.28),
        "ankle_left": (-0.08, 0.05, 0.30),
        "ankle_right": (0.08, 0.05, 0.30),
    },
    "kneel": {
        "head": (0.0, 0.72, 0.06),
        "neck": (0.0, 0.63, 0.05),
        "shoulder_left": (-0.10, 0.61, 0.05),
        "shoulder_right": (0.10, 0.61, 0.05),
        "elbow_left": (-0.13, 0.46, 0.10),
        "elbow_right": (0.13, 0.46, 0.10),
        "wrist_left": (-0.14, 0.32, 0.16),
        "wrist_right": (0.14, 0.32, 0.16),
        "hip": (0.0, 0.34, 0.0),
        "hip_left": (-0.07, 0.34, 0.0),
        "hip_right": (0.07, 0.34, 0.0),
        "knee_left": (-0.08, 0.08, 0.22),
        "knee_right": (0.08, 0.30, 0.20),
        "ankle_left": (-0.08, 0.05, -0.10),
        "ankle_right": (0.08, 0.05, 0.26),
    },
    "reach": {
        "head": (0.0, 0.93, 0.02),
        "neck": (0.0, 0.84, 0.0),
        "shoulder_left": (-0.10, 0.82, 0.0),
        "shoulder_right": (0.10, 0.82, 0.0),
        "elbow_left": (-0.13, 0.66, 0.0),
        "elbow_right": (0.13, 0.76, 0.16),
        "wrist_left": (-0.14, 0.50, 0.0),
        "wrist_right": (0.14, 0.86, 0.34),
        "hip": (0.0, 0.50, 0.0),
        "hip_left": (-0.07, 0.50, 0.0),
        "hip_right": (0.07, 0.50, 0.0),
        "knee_left": (-0.08, 0.28, 0.0),
        "knee_right": (0.08, 0.28, 0.0),
        "ankle_left": (-0.08, 0.04, 0.0),
        "ankle_right": (0.08, 0.04, 0.0),
    },
    "point": {
        "head": (0.0, 0.93, 0.0),
        "neck": (0.0, 0.84, 0.0),
        "shoulder_left": (-0.10, 0.82, 0.0),
        "shoulder_right": (0.10, 0.82, 0.0),
        "elbow_left": (-0.13, 0.66, 0.0),
        "elbow_right": (0.16, 0.75, 0.18),
        "wrist_left": (-0.14, 0.50, 0.0),
        "wrist_right": (0.14, 0.74, 0.45),
        "hip": (0.0, 0.50, 0.0),
        "hip_left": (-0.07, 0.50, 0.0),
        "hip_right": (0.07, 0.50, 0.0),
        "knee_left": (-0.08, 0.28, 0.0),
        "knee_right": (0.08, 0.28, 0.0),
        "ankle_left": (-0.08, 0.04, 0.0),
        "ankle_right": (0.08, 0.04, 0.0),
    },
}


def resolve_pose(actor: dict, scene: Scene) -> dict[str, Vec3]:
    name = actor.get("pose", "stand")
    joints = scene.poses.get(name, POSES.get(name))
    if joints is None:
        raise SceneError(f"actor {actor.get('id')} names an unknown pose {name!r}")
    merged = dict(joints)
    for key, value in (actor.get("joints") or {}).items():
        merged[key] = parse_point(value, f"actor {actor.get('id')}.joints.{key}")
    return merged


def actor_at(actor: dict, seconds: float) -> dict:
    """A move path holds timed keys. Between keys the blockout walks the figure in a straight line."""
    path = actor.get("path") or []
    if not path:
        return actor
    keys = sorted(path, key=lambda key: float(key.get("t", 0.0)))

    def copy(key):
        return {
            **actor,
            "x": float(key["x"]),
            "z": float(key["z"]),
            "facing": float(key.get("facing", actor.get("facing", 0.0))),
            "pose": key.get("pose", actor.get("pose", "stand")),
            "path": [],
        }

    if seconds <= float(keys[0].get("t", 0.0)):
        return copy(keys[0])
    if seconds >= float(keys[-1].get("t", 0.0)):
        return copy(keys[-1])
    for index in range(1, len(keys)):
        low, high = keys[index - 1], keys[index]
        low_t, high_t = float(low.get("t", 0.0)), float(high.get("t", 0.0))
        if low_t <= seconds <= high_t:
            blend = 0.0 if high_t == low_t else (seconds - low_t) / (high_t - low_t)
            low_facing = float(low.get("facing", actor.get("facing", 0.0)))
            high_facing = float(high.get("facing", low_facing))
            return {
                **actor,
                "x": float(low["x"]) + (float(high["x"]) - float(low["x"])) * blend,
                "z": float(low["z"]) + (float(high["z"]) - float(low["z"])) * blend,
                "facing": low_facing + (high_facing - low_facing) * blend,
                "pose": low.get("pose", actor.get("pose", "stand"))
                if blend < 0.5
                else high.get("pose", actor.get("pose", "stand")),
                "path": [],
            }
    return actor


def actor_faces(
    actor: dict, scene: Scene
) -> tuple[list[tuple[Polygon, tuple[int, int, int], str]], list[tuple[Polygon, tuple[int, int, int], str]]]:
    """Return the body faces and the head marker faces. The marker shows the gaze direction."""
    character = scene.characters[actor["id"]]
    label = actor["id"]
    height = character.height
    facing = float(actor.get("facing", 0.0))
    origin = (float(actor["x"]), 0.0, float(actor["z"]))
    color = character.color
    faces: list[tuple[Polygon, tuple[int, int, int], str]] = []

    if character.proxy == "capsule":
        body_start = add(origin, rotate_y((0.0, 0.10 * height, 0.0), facing))
        body_end = add(origin, rotate_y((0.0, 0.88 * height, 0.0), facing))
        faces.extend(segment_faces(body_start, body_end, 0.16 * height, color, label))
        head_start = add(origin, rotate_y((0.0, 0.88 * height, 0.0), facing))
        head_end = add(origin, rotate_y((0.0, 1.02 * height, 0.0), facing))
        faces.extend(segment_faces(head_start, head_end, 0.11 * height, color, label))
        forward = rotate_y((0.0, 0.0, 1.0), facing)
        marker_center = add(head_start, scale(forward, 0.11 * height))
        marker = parse_color("#1a1a1a", "head marker")
        return faces, box_faces(marker_center, (0.04, 0.04, 0.04), facing, marker, label)

    joints = {
        name: add(origin, rotate_y(scale(point, height), facing)) for name, point in resolve_pose(actor, scene).items()
    }
    required = ("head", "neck", "hip", "shoulder_left", "shoulder_right", "elbow_left", "elbow_right")
    missing = [name for name in required if name not in joints]
    if missing:
        raise SceneError(f"actor {label} pose is missing {', '.join(missing)}")

    torso = 0.075 * height
    limb = 0.045 * height
    head_radius = 0.095 * height
    faces.extend(segment_faces(joints["hip"], joints["neck"], torso, color, label))
    faces.extend(segment_faces(joints["shoulder_left"], joints["shoulder_right"], limb * 1.4, color, label))
    for side in ("left", "right"):
        faces.extend(segment_faces(joints[f"shoulder_{side}"], joints[f"elbow_{side}"], limb, color, label))
        faces.extend(segment_faces(joints[f"elbow_{side}"], joints[f"wrist_{side}"], limb, color, label))
        faces.extend(segment_faces(joints[f"hip_{side}"], joints[f"knee_{side}"], limb * 1.1, color, label))
        faces.extend(segment_faces(joints[f"knee_{side}"], joints[f"ankle_{side}"], limb, color, label))
    faces.extend(segment_faces(joints["neck"], joints["head"], head_radius, color, label))

    # A small box in front of the head marks where the character looks.
    local_head = resolve_pose(actor, scene)["head"]
    forward = rotate_y((0.0, 0.0, 1.0), facing)
    marker_center = add(add(origin, rotate_y(scale(local_head, height), facing)), scale(forward, head_radius * 0.95))
    marker = parse_color("#1a1a1a", "head marker")
    marker_faces = box_faces(marker_center, (0.03, 0.03, 0.03), facing, marker, label)
    return faces, marker_faces


# --- camera ------------------------------------------------------------------


def camera_basis(camera: Camera) -> tuple[Vec3, Vec3, Vec3]:
    forward = unit(vec(camera.position, camera.aim))
    reference = (0.0, 1.0, 0.0) if abs(forward[1]) < 0.999 else (0.0, 0.0, 1.0)
    right = unit(cross(reference, forward))
    up = unit(cross(forward, right))
    return right, up, forward


def to_view(point: Vec3, camera: Camera) -> Vec3:
    right, up, forward = camera_basis(camera)
    offset = vec(camera.position, point)
    return (dot(offset, right), dot(offset, up), dot(offset, forward))


def clip_near(polygon: list[Vec3]) -> list[Vec3]:
    if not polygon:
        return []
    result: list[Vec3] = []
    for index, point in enumerate(polygon):
        previous = polygon[index - 1]
        point_in = point[2] >= NEAR
        previous_in = previous[2] >= NEAR
        if point_in != previous_in:
            t = (NEAR - previous[2]) / (point[2] - previous[2])
            result.append(lerp(previous, point, t))
        if point_in:
            result.append(point)
    return result


def project(point: Vec3, camera: Camera, width: int, height: int) -> tuple[float, float]:
    focal = (height / 2.0) / math.tan(math.radians(camera.fov) / 2.0)
    return (width / 2.0 + focal * point[0] / point[2], height / 2.0 - focal * point[1] / point[2])


def render_frame(
    scene: Scene,
    camera: Camera,
    world_time: str,
    width: int,
    height: int,
    people_only: bool = False,
    seconds: float = 0.0,
    include_actors: bool = True,
) -> tuple[Image.Image, dict]:
    if world_time not in scene.timeline:
        raise SceneError(f"world time {world_time!r} is not in scene.timeline")
    faces: list[tuple[float, Polygon, tuple[int, int, int], str]] = []
    if not people_only:
        floor_color = (232, 230, 225)
        floor_points = [(x, 0.0, z) for x, z in scene.room_floor]
        faces.append((0.0, floor_points, floor_color, "FLOOR"))
        for index, wall in enumerate(scene.walls):
            label = str(wall.get("id", f"W{index + 1}"))
            for polygon, color, name in wall_faces(wall, label):
                faces.append((0.0, polygon, color, name))
        for index, prop in enumerate(scene.props):
            label = str(prop.get("id", f"P{index + 1}"))
            visible = scene.timeline[world_time].get("props")
            if visible is not None and label not in visible:
                continue
            x, z, size_x, size_z = (float(value) for value in prop["box"])
            color = parse_color(prop.get("color", "#b8b2a6"), f"scene.room.props[{index}].color")
            prop_height = float(prop.get("height", 1.0))
            base = float(prop.get("base", 0.0))
            center = (x, base + prop_height / 2.0, z)
            for polygon, shaded, name in box_faces(
                center,
                (size_x, prop_height, size_z),
                float(prop.get("yaw", 0.0)),
                color,
                label,
            ):
                faces.append((0.0, polygon, shaded, name))

    for actor in scene.timeline[world_time].get("actors", []) if include_actors else []:
        body, marker = actor_faces(actor_at(actor, seconds), scene)
        for polygon, color, name in body + marker:
            faces.append((0.0, polygon, color, name))

    prepared = []
    for _, polygon, color, label in faces:
        view = [to_view(point, camera) for point in polygon]
        clipped = clip_near(view)
        if len(clipped) < 3:
            continue
        depth = sum(point[2] for point in clipped) / len(clipped)
        prepared.append((depth, clipped, color, label))
    prepared.sort(key=lambda item: item[0], reverse=True)

    if people_only:
        image = Image.new("RGB", (width, height), (0, 0, 0))
    else:
        image = Image.new("RGB", (width, height), (250, 250, 248))
    draw = ImageDraw.Draw(image)
    boxes: dict[str, list[float]] = {}
    for _, polygon, color, label in prepared:
        points = [project(point, camera, width, height) for point in polygon]
        low_x = min(point[0] for point in points)
        low_y = min(point[1] for point in points)
        high_x = max(point[0] for point in points)
        high_y = max(point[1] for point in points)
        if high_x < 0 or low_x > width or high_y < 0 or low_y > height:
            continue
        draw.polygon(points, fill=color)
        box = boxes.setdefault(label, [float("inf"), float("inf"), float("-inf"), float("-inf")])
        box[0] = min(box[0], max(0.0, low_x))
        box[1] = min(box[1], max(0.0, low_y))
        box[2] = max(box[2], min(float(width), high_x))
        box[3] = max(box[3], min(float(height), high_y))
    return image, boxes


# --- plan view ---------------------------------------------------------------


def plan_bounds(scene: Scene) -> tuple[float, float, float, float]:
    xs = [x for x, _ in scene.room_floor]
    zs = [z for _, z in scene.room_floor]
    for wall in scene.walls:
        xs.extend([float(wall["from"][0]), float(wall["to"][0])])
        zs.extend([float(wall["from"][1]), float(wall["to"][1])])
    for prop in scene.props:
        x, z, size_x, size_z = (float(value) for value in prop["box"])
        xs.extend([x - size_x / 2, x + size_x / 2])
        zs.extend([z - size_z / 2, z + size_z / 2])
    for camera in scene.cameras.values():
        xs.append(camera.position[0])
        zs.append(camera.position[2])
    for camera in scene.cameras.values():
        for key in camera.path:
            xs.append(float(key["position"][0]))
            zs.append(float(key["position"][2]))
    for state in scene.timeline.values():
        for actor in state.get("actors", []):
            xs.append(float(actor["x"]))
            zs.append(float(actor["z"]))
            for key in actor.get("path") or []:
                xs.append(float(key["x"]))
                zs.append(float(key["z"]))
    return min(xs), min(zs), max(xs), max(zs)


def layout_plan_corner(
    center_x: float, center_z: float, size_x: float, size_z: float, yaw: float, sign_x: int, sign_z: int
) -> tuple[float, float]:
    """One corner of a prop footprint in plan coordinates, after its yaw."""
    local_x = sign_x * size_x / 2.0
    local_z = sign_z * size_z / 2.0
    angle = math.radians(yaw)
    return (
        center_x + local_x * math.cos(angle) + local_z * math.sin(angle),
        center_z - local_x * math.sin(angle) + local_z * math.cos(angle),
    )


def render_plan(scene: Scene, width: int = 1400, height: int = 1000, legend_rows: int = 4) -> Image.Image:
    margin = 70
    legend_height = 34 + 22 * legend_rows
    drawing_width = width - 2 * margin
    drawing_height = height - 2 * margin - legend_height
    x_min, z_min, x_max, z_max = plan_bounds(scene)
    span_x = max(x_max - x_min, 1.0)
    span_z = max(z_max - z_min, 1.0)
    factor = min(drawing_width / span_x, drawing_height / span_z)
    origin_x = margin + (drawing_width - span_x * factor) / 2
    origin_y = margin + (drawing_height - span_z * factor) / 2

    def place(x: float, z: float) -> tuple[float, float]:
        return (origin_x + (x - x_min) * factor, origin_y + (z_max - z) * factor)

    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.text(
        (margin, margin - 40),
        "Top-down staging map. X runs right, Z runs up. Grid is 1 m.",
        fill=(20, 20, 20),
        font=FONT,
    )

    grid_color = (232, 232, 232)
    grid_x = math.floor(x_min)
    while grid_x <= math.ceil(x_max):
        start = place(grid_x, z_min)
        end = place(grid_x, z_max)
        draw.line([start, end], fill=grid_color)
        draw.text((start[0] + 2, margin - 22), f"{grid_x:g} m", fill=(150, 150, 150), font=FONT)
        grid_x += 1
    grid_z = math.floor(z_min)
    while grid_z <= math.ceil(z_max):
        start = place(x_min, grid_z)
        end = place(x_max, grid_z)
        draw.line([start, end], fill=grid_color)
        draw.text((margin - 60, start[1] - 5), f"{grid_z:g}", fill=(150, 150, 150), font=FONT)
        grid_z += 1

    floor = [place(x, z) for x, z in scene.room_floor]
    draw.polygon(floor, fill=(246, 244, 240), outline=(60, 60, 60))

    for index, wall in enumerate(scene.walls):
        label = str(wall.get("id", f"W{index + 1}"))
        for polygon, _, _ in wall_faces(wall, label):
            # The plan reads the wall's footprint: project the bottom face.
            if all(abs(point[1]) < 1e-6 for point in polygon):
                draw.polygon([place(point[0], point[2]) for point in polygon], fill=(55, 55, 55))
        start = place(float(wall["from"][0]), float(wall["from"][1]))
        end = place(float(wall["to"][0]), float(wall["to"][1]))
        draw.text(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 - 14), label, fill=(60, 60, 60), font=FONT)
        wall_start = (float(wall["from"][0]), float(wall["from"][1]))
        wall_end = (float(wall["to"][0]), float(wall["to"][1]))
        wall_length = math.hypot(wall_end[0] - wall_start[0], wall_end[1] - wall_start[1]) or 1.0
        for opening in wall.get("openings") or []:
            across = (float(opening.get("from", 0.0)) + float(opening.get("to", 0.0))) / 2.0
            blend = across / wall_length
            door_x = wall_start[0] + (wall_end[0] - wall_start[0]) * blend
            door_z = wall_start[1] + (wall_end[1] - wall_start[1]) * blend
            draw.text(
                (place(door_x, door_z)[0] - 14, place(door_x, door_z)[1] - 7), "door", fill=(190, 90, 60), font=FONT
            )

    for index, prop in enumerate(scene.props):
        label = str(prop.get("id", f"P{index + 1}"))
        x, z, size_x, size_z = (float(value) for value in prop["box"])
        yaw = float(prop.get("yaw", 0.0))
        corners = [
            layout_plan_corner(x, z, size_x, size_z, yaw, sign_x, sign_z)
            for sign_x, sign_z in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        footprint = [place(corner_x, corner_z) for corner_x, corner_z in corners]
        draw.polygon(footprint, fill=(226, 222, 214), outline=(120, 120, 120))
        draw.text((footprint[0][0] + 3, footprint[0][1] + 2), label, fill=(80, 80, 80), font=FONT)

    for state_id, state in scene.timeline.items():
        for actor in state.get("actors", []):
            character = scene.characters[actor["id"]]
            path = actor.get("path") or []
            if len(path) > 1:
                points = [place(float(key["x"]), float(key["z"])) for key in path]
                draw.line(points, fill=character.color, width=2)
            center = place(float(actor["x"]), float(actor["z"]))
            radius = max(6, 0.24 * factor)
            draw.ellipse(
                [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
                fill=character.color,
                outline=(30, 30, 30),
            )
            facing = math.radians(float(actor.get("facing", 0.0)))
            tip = (center[0] + math.sin(facing) * radius * 1.8, center[1] - math.cos(facing) * radius * 1.8)
            draw.line([center, tip], fill=(30, 30, 30), width=2)
            draw.text(
                (center[0] + radius + 3, center[1] - radius), f"{actor['id']} {state_id}", fill=(40, 40, 40), font=FONT
            )

    for camera_id, camera in scene.cameras.items():
        position = place(camera.position[0], camera.position[2])
        target = place(camera.aim[0], camera.aim[2])
        direction = (target[0] - position[0], target[1] - position[1])
        length = math.hypot(*direction) or 1.0
        heading = (direction[0] / length, direction[1] / length)
        half_angle = math.radians(18)
        edges = []
        for angle in (half_angle, -half_angle):
            cosine, sine = math.cos(angle), math.sin(angle)
            edges.append(
                (
                    position[0] + (heading[0] * cosine - heading[1] * sine) * 90,
                    position[1] + (heading[0] * sine + heading[1] * cosine) * 90,
                )
            )
        draw.polygon([position, edges[0], edges[1]], outline=(40, 90, 160))
        draw.ellipse([position[0] - 5, position[1] - 5, position[0] + 5, position[1] + 5], fill=(40, 90, 160))
        draw.text((position[0] + 7, position[1] + 3), f"{camera_id} {camera.label}", fill=(40, 90, 160), font=FONT)

    legend_y = height - margin - legend_height + 12
    draw.text((margin, legend_y), "Legend", fill=(20, 20, 20), font=FONT)
    for index, (key, character) in enumerate(sorted(scene.characters.items())):
        row = legend_y + 22 + (index % legend_rows) * 20
        column = margin + (index // legend_rows) * 260
        draw.rectangle([column, row + 2, column + 14, row + 14], fill=character.color, outline=(30, 30, 30))
        draw.text(
            (column + 20, row + 1), f"{key} ({character.height:.2f} m, {character.proxy})", fill=(40, 40, 40), font=FONT
        )
    note = "Cameras are the blue marks. Actors are coloured circles with a facing tick. Time labels show each world-time state."
    draw.text((margin, height - margin - 18), note, fill=(90, 90, 90), font=FONT)
    return image


# --- files -------------------------------------------------------------------


def frame_size(project: dict, width: int | None, height: int | None) -> tuple[int, int]:
    settings = project.get("settings") or {}
    aspect = str(settings.get("aspect_ratio", "16:9"))
    try:
        across, down = (int(part) for part in aspect.split(":"))
    except ValueError as error:
        raise SceneError(f"settings.aspect_ratio must look like 16:9, not {aspect!r}") from error
    preview = settings.get("preview_render") or {}
    if width is None and height is None:
        width = preview.get("width")
        height = preview.get("height")
    if width is None and height is None:
        width = 768
    if width is None and height is not None:
        width = max(64, round(height * across / down))
    if height is None and width is not None:
        height = max(64, round(width * down / across))
    assert width is not None and height is not None
    return (int(width) // 2 * 2, int(height) // 2 * 2)


def relative(root: pathlib.Path, path: pathlib.Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError as error:
        raise SceneError(f"{path} is outside the project root {root}") from error


def camera_at(camera: Camera, seconds: float) -> Camera:
    """A camera path holds timed keys. Between keys the position and aim move linearly."""
    if not camera.path:
        return camera
    keys = sorted(camera.path, key=lambda key: float(key.get("t", 0.0)))
    if seconds <= float(keys[0].get("t", 0.0)):
        first = keys[0]
        return Camera(
            parse_point(first["position"], "path position"),
            parse_point(first["aim"], "path aim"),
            camera.fov,
            camera.label,
            [],
        )
    if seconds >= float(keys[-1].get("t", 0.0)):
        last = keys[-1]
        return Camera(
            parse_point(last["position"], "path position"),
            parse_point(last["aim"], "path aim"),
            camera.fov,
            camera.label,
            [],
        )
    for index in range(1, len(keys)):
        low, high = keys[index - 1], keys[index]
        low_t, high_t = float(low.get("t", 0.0)), float(high.get("t", 0.0))
        if low_t <= seconds <= high_t:
            blend = 0.0 if high_t == low_t else (seconds - low_t) / (high_t - low_t)
            return Camera(
                lerp(
                    parse_point(low["position"], "path position"), parse_point(high["position"], "path position"), blend
                ),
                lerp(parse_point(low["aim"], "path aim"), parse_point(high["aim"], "path aim"), blend),
                camera.fov,
                camera.label,
                [],
            )
    return camera


def write_card(
    frame: Image.Image, title: str, subtitle: str, legend: list[tuple[str, tuple[int, int, int]]]
) -> Image.Image:
    header = 34
    footer = 30 + 18 * max(1, math.ceil(len(legend) / 3))
    card = Image.new("RGB", (frame.width, frame.height + header + footer), (255, 255, 255))
    card.paste(frame, (0, header))
    draw = ImageDraw.Draw(card)
    draw.text((10, 9), title, fill=(20, 20, 20), font=FONT)
    draw.text((10, header + frame.height + 8), subtitle, fill=(80, 80, 80), font=FONT)
    for index, (name, color) in enumerate(legend):
        row = index // 3
        column = index % 3
        x = 10 + column * (frame.width // 3)
        y = header + frame.height + 26 + row * 18
        draw.rectangle([x, y + 2, x + 12, y + 14], fill=color, outline=(30, 30, 30))
        draw.text((x + 18, y + 1), name, fill=(40, 40, 40), font=FONT)
    return card


def sidecar_for(
    project: dict, shot: dict, camera: Camera, world_time: str, boxes: dict, size: tuple[int, int], scene_path: str
) -> dict:
    return {
        "shot": shot["id"],
        "camera": camera.label or (shot.get("staging") or {}).get("camera"),
        "world_time": world_time,
        "size": list(size),
        "fov": camera.fov,
        "camera_position": list(camera.position),
        "camera_aim": list(camera.aim),
        "objects": {name: [round(value, 1) for value in box] for name, box in sorted(boxes.items())},
        "scene": scene_path,
        "scene_sha256": hashlib.sha256(pathlib.Path(scene_path).read_bytes()).hexdigest(),
    }


def render_shot(
    project: dict,
    scene: Scene,
    shot: dict,
    scene_path: pathlib.Path,
    out: pathlib.Path,
    width: int,
    height: int,
    gif: bool,
    video: bool,
    frames_override: int | None,
) -> dict:
    card = shot.get("staging") or {}
    camera_id = card.get("camera")
    world_time = card.get("world_time")
    if camera_id not in scene.cameras:
        raise SceneError(f"{shot['id']}: staging.camera {camera_id!r} is not in scene.cameras")
    if world_time not in scene.timeline:
        raise SceneError(f"{shot['id']}: staging.world_time {world_time!r} is not in scene.timeline")
    camera = scene.cameras[camera_id]
    start = camera_at(camera, 0.0)
    image, boxes = render_frame(scene, start, world_time, width, height)
    mask, _ = render_frame(scene, start, world_time, width, height, people_only=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    mask.save(out.with_name(out.stem + "-people.png"))
    legend = [(key, character.color) for key, character in sorted(scene.characters.items())]
    subtitle = f"{shot['id']} · camera {camera_id} · world time {world_time}. Blockout proxy: replace figures with people; do not keep these flat materials."
    write_card(
        image, f"{project.get('title', project.get('id', 'film'))} · {camera.label or camera_id}", subtitle, legend
    ).save(out.with_name(out.stem + "-card.png"))
    records = sidecar_for(project, shot, camera, world_time, boxes, (width, height), str(scene_path))
    records["layout"] = relative(out.parent, out)
    records["mask"] = relative(out.parent, out.with_name(out.stem + "-people.png"))

    if camera.path or any(actor.get("path") for actor in scene.timeline[world_time].get("actors", [])):
        preview_dir = out.parent / "previews"
        preview_dir.mkdir(exist_ok=True)
        duration = float(shot.get("duration", 5.0))
        times = [0.0, duration / 2.0, duration]
        names = ["start", "mid", "end"]
        previews = []
        for name, seconds in zip(names, times, strict=True):
            frame, _ = render_frame(scene, camera_at(camera, seconds), world_time, width, height, seconds=seconds)
            path = preview_dir / f"{shot['id']}-{name}.png"
            frame.save(path)
            previews.append(relative(out.parent, path))
        records["previews"] = previews
        if gif:
            fps = int((project.get("settings") or {}).get("fps", 24) or 24)
            count = max(2, round(duration * fps))
            gif_frames = []
            for index in range(count):
                seconds = duration * index / max(1, count - 1)
                frame, _ = render_frame(scene, camera_at(camera, seconds), world_time, width, height, seconds=seconds)
                gif_frames.append(frame.resize((max(2, width // 2), max(2, height // 2)), Image.Resampling.LANCZOS))
            path = preview_dir / f"{shot['id']}-blockout.gif"
            gif_frames[0].save(path, save_all=True, append_images=gif_frames[1:], duration=round(1000 / fps), loop=0)
            records["gif"] = relative(out.parent, path)
        if video:
            fps = int((project.get("settings") or {}).get("fps", 24) or 24)
            count = frames_override or max(2, round(duration * fps))
            frames_dir = preview_dir / f"{shot['id']}-frames"
            frames_dir.mkdir(exist_ok=True)
            for index in range(count):
                seconds = duration * index / max(1, count - 1)
                frame, _ = render_frame(scene, camera_at(camera, seconds), world_time, width, height, seconds=seconds)
                frame.save(frames_dir / f"{index:04d}.png")
            path = preview_dir / f"{shot['id']}-blockout.mp4"
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise SceneError("--video needs ffmpeg on PATH")
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-loglevel",
                    "error",
                    "-framerate",
                    str(fps),
                    "-i",
                    str(frames_dir / "%04d.png"),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ],
                check=True,
            )
            records["video"] = relative(out.parent, path)
    return records


def update_manifest(
    project: dict, root: pathlib.Path, scene: Scene, scene_path: pathlib.Path, map_path: pathlib.Path, layouts: dict
) -> None:
    staging = project.setdefault("staging", {})
    staging["scene"] = relative(root, scene_path)
    staging["map"] = relative(root, map_path)
    staging["cameras"] = sorted(scene.cameras)
    staging["timeline"] = [{"id": key, "state": entry.get("state", "")} for key, entry in scene.timeline.items()]
    for shot in project.get("shots", []):
        if shot.get("id") in layouts:
            shot.setdefault("staging", {})["layout"] = layouts[shot["id"]]


def load_project(path: pathlib.Path) -> tuple[dict, pathlib.Path]:
    try:
        project = json.loads(path.read_text())
    except OSError as error:
        raise SceneError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise SceneError(f"{path} is not valid JSON: {error}") from error
    return project, path.resolve().parent


def staging_scene(project: dict, root: pathlib.Path) -> pathlib.Path:
    relative_path = (project.get("staging") or {}).get("scene")
    if not relative_path:
        raise SceneError(
            "project.staging.scene names no scene file; add it under storyboard/staging/<version>/scene.json"
        )
    path = root / relative_path
    if not path.exists():
        raise SceneError(f"the scene file does not exist: {path}")
    return path


def build(args) -> int:
    project, root = load_project(pathlib.Path(args.project))
    scene_path = staging_scene(project, root)
    scene = load_scene(scene_path)
    out_dir = pathlib.Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = root / out_dir
    width, height = frame_size(project, args.width, args.height)
    map_path = out_dir / "map.png"
    out_dir.mkdir(parents=True, exist_ok=True)
    render_plan(scene).save(map_path)
    layouts = {}
    for shot in project.get("shots", []):
        if not (shot.get("staging") or {}).get("camera"):
            continue
        out = out_dir / shot["id"] / "layout.png"
        records = render_shot(project, scene, shot, scene_path, out, width, height, args.gif, args.video, args.frames)
        (out.parent / "layout.json").write_text(json.dumps(records, indent=2) + "\n")
        layouts[shot["id"]] = relative(root, out)
    if args.update_manifest:
        update_manifest(project, root, scene, scene_path, map_path, layouts)
        pathlib.Path(args.project).write_text(json.dumps(project, indent=2) + "\n")
    print(f"wrote {map_path} and {len(layouts)} shot layouts")
    for shot_id, path in layouts.items():
        print(f"  {shot_id}: {path}")
    return 0


def shot_command(args) -> int:
    project, root = load_project(pathlib.Path(args.project))
    scene = load_scene(staging_scene(project, root))
    shot = next((item for item in project.get("shots", []) if item.get("id") == args.shot), None)
    if shot is None:
        raise SceneError(f"no shot {args.shot} in the project")
    width, height = frame_size(project, args.width, args.height)
    records = render_shot(
        project, scene, shot, staging_scene(project, root), pathlib.Path(args.out), width, height, False, False, None
    )
    print(f"wrote {args.out}")
    for name, box in records["objects"].items():
        print(f"  {name}: {box}")
    return 0


def plate_command(args) -> int:
    project, root = load_project(pathlib.Path(args.project))
    scene = load_scene(staging_scene(project, root))
    shot = next((item for item in project.get("shots", []) if item.get("id") == args.shot), None)
    if shot is None:
        raise SceneError(f"no shot {args.shot} in the project")
    card = shot.get("staging") or {}
    camera_id = card.get("camera")
    world_time = card.get("world_time")
    if camera_id not in scene.cameras:
        raise SceneError(f"{shot['id']}: staging.camera {camera_id!r} is not in scene.cameras")
    if world_time not in scene.timeline:
        raise SceneError(f"{shot['id']}: staging.world_time {world_time!r} is not in scene.timeline")
    width, height = frame_size(project, args.width, args.height)
    image, _ = render_frame(
        scene, camera_at(scene.cameras[camera_id], 0.0), world_time, width, height, include_actors=False
    )
    path = pathlib.Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    print(f"wrote the empty plate {path} from {camera_id} at {world_time}")
    return 0


def map_command(args) -> int:
    project, root = load_project(pathlib.Path(args.project))
    scene = load_scene(staging_scene(project, root))
    pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    render_plan(scene).save(args.out)
    print(f"wrote {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Draw a blockout map and per-shot layouts from a project staging scene."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build", help="write the map and every shot layout")
    build_parser.add_argument("project")
    build_parser.add_argument("--out-dir", default="storyboard/staging")
    build_parser.add_argument("--width", type=int)
    build_parser.add_argument("--height", type=int)
    build_parser.add_argument("--frames", type=int, help="frame count for the GIF and MP4")
    build_parser.add_argument("--gif", action="store_true")
    build_parser.add_argument("--video", action="store_true")
    build_parser.add_argument("--update-manifest", action="store_true")
    build_parser.set_defaults(handler=build)
    shot_parser = commands.add_parser("shot", help="write one shot layout")
    shot_parser.add_argument("project")
    shot_parser.add_argument("--shot", required=True)
    shot_parser.add_argument("--out", required=True)
    shot_parser.add_argument("--width", type=int)
    shot_parser.add_argument("--height", type=int)
    shot_parser.set_defaults(handler=shot_command)
    map_parser = commands.add_parser("map", help="write the top-down map")
    map_parser.add_argument("project")
    map_parser.add_argument("--out", required=True)
    map_parser.set_defaults(handler=map_command)
    plate_parser = commands.add_parser("plate", help="write the empty set plate from one shot's camera")
    plate_parser.add_argument("project")
    plate_parser.add_argument("--shot", required=True)
    plate_parser.add_argument("--out", required=True)
    plate_parser.add_argument("--width", type=int)
    plate_parser.add_argument("--height", type=int)
    plate_parser.set_defaults(handler=plate_command)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except SceneError as error:
        print(f"layout: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
