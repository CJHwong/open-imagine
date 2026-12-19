#!/usr/bin/env python3
"""Draw a blockout for a project: one top-down map and one projected layout per shot.

The scene file holds the geometry. `project.json` holds which camera and world
time each shot uses. The renderer writes the plan, a clean first-frame layout
per shot, a review card with a legend, a people mask, and a sidecar of projected
boxes. With a camera path or an actor path it also writes start, middle and end
previews, a GIF, and optionally an MP4 to drive Layout to Render.

A camera or actor may use named `primitives` instead of a timed path. Primitives
take precedence over a path and compose in list order. Proxy levels run from the
simplest sufficient shape to the most detailed: `capsule`/`geometry`, `figure`,
then `rigged`. The `guide` command samples one frame per index / fps, renders
every frame from the scene, and writes a silent MP4, keyframes and metadata.

Read references/blockout.md before you use it. Pillow and FFmpeg only. No GPU,
no network.

    python3 layout.py build /abs/project.json --out-dir 05-board/staging/v001 --update-manifest
    python3 layout.py shot  /abs/project.json --shot SH01 --out /abs/SH01/layout.png
    python3 layout.py map   /abs/project.json --out /abs/map.png
    python3 layout.py guide /abs/project.json --shot SH01 --out-dir /abs/SH01/guide --masks
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from PIL import Image, ImageDraw, ImageFont

Vec3 = tuple[float, float, float]
Polygon = list[Vec3]

NEAR = 0.05
MIN_CAMERA_DISTANCE = 0.05
LIGHT = (-0.35, 0.85, 0.40)
FONT = ImageFont.load_default()


class SceneError(ValueError):
    """The scene file or the project cannot produce a blockout."""


# --- time arithmetic ---------------------------------------------------------
#
# These helpers are the single source of truth for a clip's frames, times and
# overlaps. A guide samples a frame grid at index / fps, so frame 0 is time 0 and
# the last valid frame is count - 1. Never sample the exclusive end.


def round_half_up(value: float) -> int:
    """A deterministic frame rounding. Python's round() uses banker's rounding."""
    return math.floor(float(value) + 0.5)


def frame_count(duration: float, fps: float) -> int:
    """The number of frames on the grid for a duration, at least one."""
    if fps <= 0:
        raise SceneError("fps must be positive")
    if duration < 0:
        raise SceneError("duration must not be negative")
    return max(1, round_half_up(float(duration) * float(fps)))


def frame_seconds(index: int, fps: float) -> float:
    """The time of a frame index. The caller owns the range check."""
    if fps <= 0:
        raise SceneError("fps must be positive")
    if index < 0:
        raise SceneError("a frame index must not be negative")
    return index / float(fps)


def sample_seconds(duration: float, fps: float, count: int | None = None) -> list[float]:
    """Frame times for a guide. The end time is exclusive."""
    frames = frame_count(duration, fps) if count is None else int(count)
    if frames < 1:
        raise SceneError("a guide needs at least one frame")
    return [frame_seconds(index, fps) for index in range(frames)]


def duration_for_frames(count: int, fps: float) -> float:
    """The exact duration of a frame grid. The inverse of frame_count."""
    if fps <= 0:
        raise SceneError("fps must be positive")
    if count < 1:
        raise SceneError("a guide needs at least one frame")
    return int(count) / float(fps)


def guide_frame_count(duration: float, fps: float, frames: int | None = None) -> int:
    """A requested frame count, refused when it runs past the declared duration."""
    natural = frame_count(duration, fps)
    if frames is None:
        return natural
    if frames < 1:
        raise SceneError("a guide needs at least one frame")
    if frames > natural:
        raise SceneError(f"{frames} frames do not fit in {duration:g} s at {fps:g} fps")
    return int(frames)


def seconds_to_frame(seconds: float, fps: float) -> int:
    """The nearest frame index for a time, clamped to zero."""
    if fps <= 0:
        raise SceneError("fps must be positive")
    return max(0, round_half_up(float(seconds) * float(fps)))


def frame_for_time(seconds: float, fps: float, count: int) -> int:
    """A safe frame index inside a guide: the end time maps to the last frame."""
    if count < 1:
        raise SceneError("a guide needs at least one frame")
    return min(int(count) - 1, seconds_to_frame(seconds, fps))


def clip_window(start: float, duration: float, offset: float = 0.0) -> tuple[float, float]:
    """The half-open time window of a clip, after an optional time offset."""
    if duration < 0:
        raise SceneError("a clip duration must not be negative")
    origin = float(start) + float(offset)
    return (origin, origin + float(duration))


def clip_overlap(
    start_a: float, duration_a: float, start_b: float, duration_b: float, offset_a: float = 0.0, offset_b: float = 0.0
) -> float:
    """The seconds two half-open clip windows share. Touching clips share none."""
    low_a, high_a = clip_window(start_a, duration_a, offset_a)
    low_b, high_b = clip_window(start_b, duration_b, offset_b)
    return max(0.0, min(high_a, high_b) - max(low_a, low_b))


def timeline_duration(clips: list[dict]) -> float:
    """The end of the last clip on the world timeline, after its offset."""
    end = 0.0
    for clip in clips:
        start = float(clip.get("start", 0.0))
        duration = float(clip.get("duration", 0.0))
        offset = float(clip.get("offset", 0.0))
        if duration < 0:
            raise SceneError(f"clip {clip.get('id', '?')} has a negative duration")
        end = max(end, start + offset + duration)
    return end


def keyframe_indices(keys: list, fps: float, duration: float | None = None) -> list[int]:
    """Sorted unique frame indices for key times, clipped to the valid grid."""
    count = frame_count(duration, fps) if duration is not None else None
    indices = set()
    for key in keys:
        seconds = float(key.get("t", 0.0)) if isinstance(key, dict) else float(key)
        index = seconds_to_frame(seconds, fps)
        if count is not None:
            index = min(count - 1, index)
        indices.add(index)
    return sorted(indices)


def audio_offset(clip_start: float, audio_start: float, fps: float) -> tuple[float, int]:
    """The audio time at a clip's first frame, as seconds and its frame index.

    A clip that starts later than its audio has already played for that long.
    """
    if fps <= 0:
        raise SceneError("fps must be positive")
    seconds = float(clip_start) - float(audio_start)
    return (seconds, round_half_up(seconds * float(fps)))


EASINGS = {
    "linear": lambda amount: amount,
    "ease_in": lambda amount: amount * amount,
    "ease_out": lambda amount: 1.0 - (1.0 - amount) * (1.0 - amount),
    "ease_in_out": lambda amount: amount * amount * (3.0 - 2.0 * amount),
    "hold": lambda amount: 0.0 if amount < 1.0 else 1.0,
}


def clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def ease(kind: str, amount: float) -> float:
    """Map 0..1 through a named easing. The endpoints are exact."""
    name = normalize_name(kind or "linear")
    if name not in EASINGS:
        raise SceneError(f"unknown easing {kind!r}; use {', '.join(sorted(EASINGS))}")
    return EASINGS[name](clamp01(float(amount)))


def normalize_name(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def primitive_window(move: dict, where: str) -> tuple[float, float]:
    """Read start and end from start/end or a two-item t. A move needs a span."""
    if not isinstance(move, dict):
        raise SceneError(f"{where} must hold an object")
    if "t" in move:
        span = move["t"]
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            raise SceneError(f"{where}.t must be [start, end]")
        start, end = float(span[0]), float(span[1])
    elif "start" in move and "end" in move:
        start, end = float(move["start"]), float(move["end"])
    elif "at" in move:
        start = end = float(move["at"])
    else:
        raise SceneError(f"{where} needs start and end, t, or at")
    if end < start:
        raise SceneError(f"{where} ends before it starts")
    return (start, end)


def move_progress(move: dict, seconds: float, where: str = "move") -> float:
    """The eased progress of a move at a time. Before it is 0; after it is 1."""
    start, end = primitive_window(move, where)
    if end == start:
        return 1.0 if seconds >= end else 0.0
    return ease(str(move.get("ease", "linear")), (float(seconds) - start) / (end - start))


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


def parse_ground_point(value, where: str) -> tuple[float, float]:
    """A floor position [x, z]. A three-item point keeps its first and last value."""
    if not isinstance(value, (list, tuple)) or len(value) not in (2, 3):
        raise SceneError(f"{where} must be [x, z]")
    try:
        return (float(value[0]), float(value[-1]))
    except (TypeError, ValueError) as error:
        raise SceneError(f"{where} must hold numbers") from error


def stable_phase(label: str) -> float:
    """A deterministic phase from a name. Never use the randomized hash()."""
    digest = hashlib.sha256(str(label).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2.0 * math.pi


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
    primitives: list[dict] = dataclass_field(default_factory=list)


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
    sequence: dict | None = None

    @property
    def timeline_states(self) -> dict[str, str]:
        return {key: str(entry.get("state", "")) for key, entry in self.timeline.items()}


PROXY_LEVELS = {"capsule", "figure", "rigged", "geometry", "box", "vehicle"}
CAMERA_PRIMITIVES = {
    "fixed",
    "pan",
    "tilt",
    "dolly",
    "truck",
    "pedestal",
    "crane",
    "orbit",
    "arc",
    "tracking",
    "push_in",
    "pull_back",
    "handheld",
    "combined",
}
ACTOR_PRIMITIVES = {
    "walk",
    "run",
    "crossing",
    "passing",
    "drive",
    "turn",
    "stop",
    "sit",
    "stand",
    "kneel",
    "reach",
    "point",
    "grasp",
    "release",
    "push",
    "pull",
    "throw",
    "catch",
    "jump",
    "land",
    "rig",
    "occlude",
    "reveal",
}
PROP_PRIMITIVES = {"move", "scroll", "throw", "jump", "turn", "occlude", "reveal"}


def scene_ids(scene: Scene) -> dict[str, list[str]]:
    """The stable ids of the scene, sorted, so two builds name the same things."""
    return {
        "actors": sorted(scene.characters),
        "cameras": sorted(scene.cameras),
        "props": sorted(str(prop.get("id", f"P{index + 1}")) for index, prop in enumerate(scene.props)),
        "timeline": sorted(scene.timeline),
    }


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
    prop_ids = []
    for index, prop in enumerate(props):
        if "box" not in prop or len(prop["box"]) != 4:
            raise SceneError(f"scene.room.props[{index}].box must be [x, z, width, depth]")
        if float(prop.get("height", 0)) <= 0:
            raise SceneError(f"scene.room.props[{index}].height must be positive")
        prop_ids.append(str(prop.get("id", f"P{index + 1}")))
        validate_primitives(prop.get("primitives"), PROP_PRIMITIVES, f"scene.room.props[{index}].primitives")
        validate_path(prop.get("path"), f"scene.room.props[{index}].path", ground=True)
    duplicates = sorted({name for name in prop_ids if prop_ids.count(name) > 1})
    if duplicates:
        raise SceneError(f"scene.room.props repeats an id: {', '.join(duplicates)}")

    characters = {}
    for key, value in (raw.get("characters") or {}).items():
        proxy = str(value.get("proxy", "figure"))
        # Older scene files used any non-capsule value for the articulated figure.
        # Keep that meaning instead of refusing a file this tool used to draw.
        if proxy not in PROXY_LEVELS:
            proxy = "figure"
        characters[key] = Character(
            color=parse_color(value.get("color"), f"scene.characters.{key}.color"),
            height=float(value.get("height", 1.7)),
            proxy=proxy,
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
            primitives=list(value.get("primitives") or []),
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
        validate_primitives(camera.primitives, CAMERA_PRIMITIVES, f"scene.cameras.{key}.primitives")
        for index, move in enumerate(camera.primitives):
            primitive_window(move, f"scene.cameras.{key}.primitives[{index}]")
            if normalize_name(move.get("type")) == "tracking" and "target" not in move:
                raise SceneError(f"scene.cameras.{key}.primitives[{index}].tracking needs target")

    timeline = {}
    for key, value in (raw.get("timeline") or {}).items():
        actors = value.get("actors") or []
        actor_ids = set()
        for index, actor in enumerate(actors):
            actor_id = actor.get("id")
            if actor_id not in characters:
                raise SceneError(f"scene.timeline.{key}.actors[{index}].id names no character")
            if actor_id in actor_ids:
                raise SceneError(f"scene.timeline.{key} repeats the actor {actor_id}")
            actor_ids.add(actor_id)
            for step, move in enumerate(actor.get("path") or []):
                if "x" not in move or "z" not in move:
                    raise SceneError(f"scene.timeline.{key}.actors[{index}].path[{step}] needs x and z")
            validate_primitives(
                actor.get("primitives"), ACTOR_PRIMITIVES, f"scene.timeline.{key}.actors[{index}].primitives"
            )
        visible = value.get("props")
        if visible is not None:
            known = set(prop_ids)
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

    sequence = None
    if raw.get("sequence") is not None:
        sequence = validate_sequence(raw["sequence"], cameras, timeline)
    return Scene(room_floor, walls, props, characters, cameras, timeline, poses, sequence)


def validate_path(path, where: str, ground: bool = False) -> None:
    if path is None:
        return
    if not isinstance(path, list):
        raise SceneError(f"{where} must be a list")
    for index, key in enumerate(path):
        if not isinstance(key, dict):
            raise SceneError(f"{where}[{index}] must hold an object")
        if "t" not in key:
            raise SceneError(f"{where}[{index}] needs t")
        if ground:
            missing = [name for name in ("x", "z") if name not in key]
            if missing:
                raise SceneError(f"{where}[{index}] needs {', '.join(missing)}")


def validate_primitives(moves, allowed: set[str], where: str) -> None:
    if moves is None:
        return
    if not isinstance(moves, list):
        raise SceneError(f"{where} must be a list")
    for index, move in enumerate(moves):
        if not isinstance(move, dict):
            raise SceneError(f"{where}[{index}] must hold an object")
        kind = normalize_name(move.get("type"))
        if kind not in allowed:
            raise SceneError(f"{where}[{index}] has an unknown type {move.get('type')!r}")
        primitive_window(move, f"{where}[{index}]")


def validate_sequence(sequence, cameras: dict, timeline: dict) -> dict:
    """One world timeline of clips with offsets and overlaps."""
    if not isinstance(sequence, dict):
        raise SceneError("scene.sequence must hold an object")
    fps = float(sequence.get("fps", 24))
    if fps <= 0:
        raise SceneError("scene.sequence.fps must be positive")
    clips = sequence.get("clips") or []
    if not isinstance(clips, list) or not clips:
        raise SceneError("scene.sequence.clips needs at least one clip")
    seen = set()
    for index, clip in enumerate(clips):
        if not isinstance(clip, dict):
            raise SceneError(f"scene.sequence.clips[{index}] must hold an object")
        clip_id = str(clip.get("id", ""))
        if not clip_id:
            raise SceneError(f"scene.sequence.clips[{index}] needs an id")
        if clip_id in seen:
            raise SceneError(f"scene.sequence.clips repeats the id {clip_id}")
        seen.add(clip_id)
        start = float(clip.get("start", 0.0))
        duration = float(clip.get("duration", 0.0))
        if start < 0 or duration <= 0:
            raise SceneError(f"scene.sequence.clips[{index}] needs start >= 0 and duration > 0")
        if clip.get("camera") not in cameras:
            raise SceneError(f"scene.sequence.clips[{index}].camera names no camera")
        if clip.get("world_time") not in timeline:
            raise SceneError(f"scene.sequence.clips[{index}].world_time names no timeline state")
        if float(clip.get("offset", 0.0)) < 0:
            raise SceneError(f"scene.sequence.clips[{index}].offset must not be negative")
    return {
        "fps": fps,
        "duration": float(sequence.get("duration", timeline_duration(clips))),
        "audio_offset": float(sequence.get("audio_offset", 0.0)),
        "clips": clips,
    }


# --- geometry ----------------------------------------------------------------


def rotate_y(point: Vec3, degrees: float) -> Vec3:
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    return (point[0] * cosine + point[2] * sine, point[1], -point[0] * sine + point[2] * cosine)


def rotate_axis(point: Vec3, axis: Vec3, degrees: float) -> Vec3:
    """Rotate a vector around an axis with Rodrigues' formula."""
    direction = unit(axis)
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    return add(
        add(scale(point, cosine), scale(cross(direction, point), sine)),
        scale(direction, dot(direction, point) * (1.0 - cosine)),
    )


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
    "run": {
        "head": (0.0, 0.91, 0.04),
        "neck": (0.0, 0.82, 0.03),
        "shoulder_left": (-0.10, 0.80, 0.02),
        "shoulder_right": (0.10, 0.80, 0.02),
        "elbow_left": (-0.15, 0.66, -0.16),
        "elbow_right": (0.15, 0.68, 0.16),
        "wrist_left": (-0.16, 0.54, -0.28),
        "wrist_right": (0.16, 0.56, 0.28),
        "hip": (0.0, 0.50, 0.0),
        "hip_left": (-0.07, 0.50, 0.0),
        "hip_right": (0.07, 0.50, 0.0),
        "knee_left": (-0.08, 0.30, 0.20),
        "knee_right": (0.08, 0.28, -0.18),
        "ankle_left": (-0.08, 0.06, 0.34),
        "ankle_right": (0.08, 0.06, -0.30),
    },
    "jump": {
        "head": (0.0, 0.95, 0.0),
        "neck": (0.0, 0.86, 0.0),
        "shoulder_left": (-0.10, 0.84, 0.0),
        "shoulder_right": (0.10, 0.84, 0.0),
        "elbow_left": (-0.14, 0.70, -0.06),
        "elbow_right": (0.14, 0.70, 0.06),
        "wrist_left": (-0.15, 0.60, -0.12),
        "wrist_right": (0.15, 0.60, 0.12),
        "hip": (0.0, 0.52, 0.0),
        "hip_left": (-0.07, 0.52, 0.0),
        "hip_right": (0.07, 0.52, 0.0),
        "knee_left": (-0.08, 0.34, 0.08),
        "knee_right": (0.08, 0.34, 0.08),
        "ankle_left": (-0.08, 0.10, 0.02),
        "ankle_right": (0.08, 0.10, 0.02),
    },
    "land": {
        "head": (0.0, 0.84, 0.04),
        "neck": (0.0, 0.75, 0.03),
        "shoulder_left": (-0.10, 0.73, 0.02),
        "shoulder_right": (0.10, 0.73, 0.02),
        "elbow_left": (-0.14, 0.58, 0.06),
        "elbow_right": (0.14, 0.58, 0.06),
        "wrist_left": (-0.15, 0.44, 0.12),
        "wrist_right": (0.15, 0.44, 0.12),
        "hip": (0.0, 0.40, 0.0),
        "hip_left": (-0.07, 0.40, 0.0),
        "hip_right": (0.07, 0.40, 0.0),
        "knee_left": (-0.08, 0.24, 0.14),
        "knee_right": (0.08, 0.24, 0.14),
        "ankle_left": (-0.08, 0.04, 0.06),
        "ankle_right": (0.08, 0.04, 0.06),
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


def named_pose(name: str, scene: Scene) -> dict[str, Vec3]:
    joints = scene.poses.get(name, POSES.get(name))
    if joints is None:
        raise SceneError(f"unknown pose {name!r}")
    return joints


def resolve_pose(actor: dict, scene: Scene) -> dict[str, Vec3]:
    rig = actor.get("rig")
    if rig:
        start = named_pose(str(rig["from"]), scene)
        end = named_pose(str(rig["to"]), scene)
        blend = clamp01(float(rig.get("blend", 0.0)))
        joints = {key: lerp(start[key], end[key], blend) for key in start if key in end}
    else:
        joints = named_pose(actor.get("pose", "stand"), scene)
    merged = dict(joints)
    for key, value in (actor.get("joints") or {}).items():
        merged[key] = parse_point(value, f"actor {actor.get('id')}.joints.{key}")
    return merged


def actor_at(actor: dict, seconds: float) -> dict:
    """Resolve an actor at a time. Primitive moves take precedence over a path."""
    if actor.get("primitives"):
        return _actor_with_moves(actor, seconds)
    return _actor_path_at(actor, seconds)


def _actor_path_at(actor: dict, seconds: float) -> dict:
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


def _actor_with_moves(actor: dict, seconds: float) -> dict:
    """Apply named actor primitives in list order. The last active move wins.

    A move reads its start from `from`, or from the actor's position after the
    previous move. A move after its end keeps its end state, so a walk then a
    turn composes without a second keyframe.
    """
    state = {
        **actor,
        "x": float(actor.get("x", 0.0)),
        "z": float(actor.get("z", 0.0)),
        "y": float(actor.get("y", 0.0)),
        "facing": float(actor.get("facing", 0.0)),
        "pose": actor.get("pose", "stand"),
        "held": actor.get("held"),
        "visible": bool(actor.get("visible", True)),
        "rig": None,
        "path": [],
        "primitives": [],
    }
    for index, move in enumerate(actor["primitives"]):
        where = f"actor {actor.get('id')}.primitives[{index}]"
        kind = normalize_name(move.get("type"))
        start, end = primitive_window(move, where)
        progress = move_progress(move, seconds, where)
        if kind in {"walk", "run", "crossing", "passing", "drive", "push", "pull"}:
            start_x, start_z = (
                parse_ground_point(move["from"], f"{where}.from") if "from" in move else (state["x"], state["z"])
            )
            if "to" in move:
                to_x, to_z = parse_ground_point(move["to"], f"{where}.to")
            elif "distance" in move:
                direction = rotate_y((0.0, 0.0, 1.0), state["facing"])
                to_x = start_x + direction[0] * float(move["distance"])
                to_z = start_z + direction[2] * float(move["distance"])
            else:
                to_x, to_z = start_x, start_z
            if seconds >= end:
                state["x"], state["z"] = to_x, to_z
            elif seconds >= start:
                state["x"] = start_x + (to_x - start_x) * progress
                state["z"] = start_z + (to_z - start_z) * progress
            # A move changes nothing before its start. Otherwise a walk later in
            # the list would put the actor into a walk pose in the opening frame,
            # and a later push would attach its object before the push begins.
            if seconds >= start:
                state["pose"] = {
                    "walk": "walk",
                    "run": "run",
                    "crossing": "walk",
                    "passing": "walk",
                    "drive": state["pose"],
                    "push": "reach",
                    "pull": "reach",
                }[kind]
                object_id = move.get("object")
                if object_id and kind in {"push", "pull"}:
                    state["held"] = str(object_id)
        elif kind == "turn":
            amount = float(move.get("degrees", move.get("amount", 0.0)))
            if seconds >= end:
                state["facing"] += amount
            elif seconds >= start:
                state["facing"] += amount * progress
        elif kind in {"stop", "sit", "stand", "kneel", "reach", "point"}:
            if seconds >= start:
                state["pose"] = "stand" if kind == "stop" else kind
        elif kind == "grasp":
            if seconds >= float(move.get("at", start)):
                state["held"] = str(move.get("object", ""))
                state["pose"] = "reach"
        elif kind == "release":
            if seconds >= float(move.get("at", start)):
                state["held"] = None
                state["pose"] = "reach"
        elif kind == "throw":
            if seconds >= float(move.get("at", start)):
                state["held"] = None
                state["pose"] = "point"
        elif kind == "catch":
            if seconds >= end:
                state["held"] = str(move.get("object", ""))
                state["pose"] = "reach"
        elif kind == "jump":
            height = float(move.get("height", 0.5))
            if start <= seconds < end:
                state["y"] = height * 4.0 * progress * (1.0 - progress)
                state["pose"] = "jump"
            # Before the jump starts it must not touch y, or a later jump would
            # cancel an earlier one that is still in the air.
            elif seconds >= end:
                state["y"] = 0.0
                state["pose"] = str(move.get("pose", actor.get("pose", "stand")))
        elif kind == "land":
            if seconds >= start:
                state["y"] = 0.0
                state["pose"] = str(move.get("pose", "kneel"))
        elif kind == "rig" and seconds >= start:
            state["rig"] = {
                "from": str(move.get("from", "stand")),
                "to": str(move.get("to", "reach")),
                "blend": progress,
            }
        elif kind == "occlude":
            if start <= seconds < end:
                state["visible"] = False
        elif kind == "reveal":
            # A reveal that has not started must not hide an actor that is
            # visible now. Set visible: false on the actor to start hidden.
            if seconds >= start:
                state["visible"] = True
    return state


def actor_key_points(actor: dict, scene: Scene) -> list[Vec3]:
    """The points that show whether an actor is visible: head, hands and feet."""
    character = scene.characters[actor["id"]]
    facing = float(actor.get("facing", 0.0))
    origin = (float(actor["x"]), float(actor.get("y", 0.0)), float(actor["z"]))
    height = character.height
    if character.proxy == "vehicle":
        # Body and wheel corners, so a partly hidden car reports a fraction
        # instead of hiding all at once from a point on its centre line.
        local = [
            (-0.24, 0.10, -0.32),
            (0.24, 0.10, 0.32),
            (-0.24, 0.60, -0.20),
            (0.24, 0.60, 0.20),
            (0.0, 0.30, 0.50),
        ]
    elif character.proxy in {"capsule", "geometry", "box"}:
        local = [(0.0, 0.55, 0.0), (0.0, 0.85, 0.0), (0.0, 0.95, 0.0), (0.0, 0.20, 0.0)]
    else:
        local = [point for point in resolve_pose(actor, scene).values()]
    return [add(origin, rotate_y(scale(point, height), facing)) for point in local]


def hand_position(actor: dict, scene: Scene) -> Vec3:
    """The world position of the actor's holding hand."""
    character = scene.characters[actor["id"]]
    facing = float(actor.get("facing", 0.0))
    origin = (float(actor["x"]), float(actor.get("y", 0.0)), float(actor["z"]))
    height = character.height
    if character.proxy in {"capsule", "geometry", "box", "vehicle"}:
        local = (0.18, 0.55, 0.24)
    else:
        joints = resolve_pose(actor, scene)
        local = joints.get("wrist_right", joints.get("wrist_left", (0.14, 0.50, 0.0)))
    return add(origin, rotate_y(scale(local, height), facing))


def released_hand_position(prop_id: str, actors: list[dict], scene: Scene, seconds: float) -> Vec3 | None:
    """Where the last release or throw of a prop left it, or None before one.

    A prop that has no move of its own stays where the hand let it go. Without
    this, a released parcel jumps back to the box it was declared at.
    """
    latest: tuple[float, dict] | None = None
    for actor in actors:
        for index, move in enumerate(actor.get("primitives") or []):
            kind = normalize_name(move.get("type"))
            if kind not in {"release", "throw"} or str(move.get("object", "")) != prop_id:
                continue
            where = f"actor {actor.get('id')}.primitives[{index}]"
            when = float(move.get("at", primitive_window(move, where)[0]))
            if when <= seconds and (latest is None or when > latest[0]):
                latest = (when, actor)
    if latest is None:
        return None
    return hand_position(actor_at(latest[1], latest[0]), scene)


def prop_at(prop: dict, seconds: float) -> dict:
    """Resolve a prop's position and visibility at a time."""
    x, z, width, depth = (float(value) for value in prop["box"])
    state = {
        **prop,
        "x": x,
        "z": z,
        "width": width,
        "depth": depth,
        "base": float(prop.get("base", 0.0)),
        "yaw": float(prop.get("yaw", 0.0)),
        "visible": bool(prop.get("visible", True)),
    }
    path = prop.get("path") or []
    if path:
        keys = sorted(path, key=lambda key: float(key.get("t", 0.0)))
        start = keys[0]
        end = keys[-1]
        state["x"], state["z"] = float(start.get("x", x)), float(start.get("z", z))
        state["base"] = float(start.get("base", state["base"]))
        state["yaw"] = float(start.get("yaw", state["yaw"]))
        if seconds >= float(end.get("t", 0.0)):
            state["x"], state["z"] = float(end.get("x", x)), float(end.get("z", z))
            state["base"] = float(end.get("base", state["base"]))
            state["yaw"] = float(end.get("yaw", state["yaw"]))
        else:
            for index in range(1, len(keys)):
                low, high = keys[index - 1], keys[index]
                low_t, high_t = float(low.get("t", 0.0)), float(high.get("t", 0.0))
                if low_t <= seconds <= high_t:
                    blend = 0.0 if high_t == low_t else (seconds - low_t) / (high_t - low_t)
                    state["x"] = float(low.get("x", x)) + (float(high.get("x", x)) - float(low.get("x", x))) * blend
                    state["z"] = float(low.get("z", z)) + (float(high.get("z", z)) - float(low.get("z", z))) * blend
                    state["base"] = (
                        float(low.get("base", state["base"]))
                        + (float(high.get("base", state["base"])) - float(low.get("base", state["base"]))) * blend
                    )
                    state["yaw"] = (
                        float(low.get("yaw", state["yaw"]))
                        + (float(high.get("yaw", state["yaw"])) - float(low.get("yaw", state["yaw"]))) * blend
                    )
                    break
    for index, move in enumerate(prop.get("primitives") or []):
        where = f"prop {prop.get('id')}.primitives[{index}]"
        kind = normalize_name(move.get("type"))
        start, end = primitive_window(move, where)
        progress = move_progress(move, seconds, where)
        if kind in {"move", "scroll"}:
            start_x, start_z = (
                parse_ground_point(move["from"], f"{where}.from") if "from" in move else (state["x"], state["z"])
            )
            to_x, to_z = parse_ground_point(move["to"], f"{where}.to") if "to" in move else (start_x, start_z)
            if seconds >= end:
                state["x"], state["z"] = to_x, to_z
            elif seconds >= start:
                state["x"] = start_x + (to_x - start_x) * progress
                state["z"] = start_z + (to_z - start_z) * progress
        elif kind in {"throw", "jump"}:
            start_x, start_z = (
                parse_ground_point(move["from"], f"{where}.from") if "from" in move else (state["x"], state["z"])
            )
            to_x, to_z = parse_ground_point(move["to"], f"{where}.to") if "to" in move else (start_x, start_z)
            height = float(move.get("height", 0.6))
            if seconds >= end:
                state["x"], state["z"] = to_x, to_z
                state["base"] = float(move.get("base", state["base"]))
            elif seconds >= start:
                state["x"] = start_x + (to_x - start_x) * progress
                state["z"] = start_z + (to_z - start_z) * progress
                state["base"] += height * 4.0 * progress * (1.0 - progress)
        elif kind == "turn":
            amount = float(move.get("degrees", move.get("amount", 0.0)))
            if seconds >= end:
                state["yaw"] += amount
            elif seconds >= start:
                state["yaw"] += amount * progress
        elif kind == "occlude":
            if start <= seconds < end:
                state["visible"] = False
        elif kind == "reveal":
            # A future reveal must not hide a prop that is visible now. Set
            # visible: false on the prop to start hidden.
            if seconds >= start:
                state["visible"] = True
    return state


def actor_faces(actor: dict, scene: Scene) -> list[tuple[Polygon, tuple[int, int, int], str]]:
    """Return the proxy faces of one actor.

    A clean guide carries no marker, label or gaze box on the actor. The
    overhead map draws the facing tick; the guide shows only the proxy body.
    """
    character = scene.characters[actor["id"]]
    label = actor["id"]
    height = character.height
    facing = float(actor.get("facing", 0.0))
    origin = (float(actor["x"]), float(actor.get("y", 0.0)), float(actor["z"]))
    color = character.color
    faces: list[tuple[Polygon, tuple[int, int, int], str]] = []

    if character.proxy == "capsule":
        body_start = add(origin, rotate_y((0.0, 0.10 * height, 0.0), facing))
        body_end = add(origin, rotate_y((0.0, 0.88 * height, 0.0), facing))
        faces.extend(segment_faces(body_start, body_end, 0.16 * height, color, label))
        head_start = add(origin, rotate_y((0.0, 0.88 * height, 0.0), facing))
        head_end = add(origin, rotate_y((0.0, 1.02 * height, 0.0), facing))
        faces.extend(segment_faces(head_start, head_end, 0.11 * height, color, label))
        return faces

    if character.proxy in {"geometry", "box"}:
        body = add(origin, rotate_y((0.0, 0.45 * height, 0.0), facing))
        faces.extend(box_faces(body, (0.32 * height, 0.82 * height, 0.20 * height), facing, color, label))
        head = add(origin, rotate_y((0.0, 0.92 * height, 0.0), facing))
        faces.extend(box_faces(head, (0.18 * height, 0.18 * height, 0.18 * height), facing, color, label))
        return faces

    if character.proxy == "vehicle":
        chassis = add(origin, rotate_y((0.0, 0.30 * height, 0.0), facing))
        faces.extend(box_faces(chassis, (0.48 * height, 0.34 * height, 1.0 * height), facing, color, label))
        cabin = add(origin, rotate_y((0.0, 0.58 * height, -0.08 * height), facing))
        faces.extend(box_faces(cabin, (0.40 * height, 0.28 * height, 0.46 * height), facing, color, label))
        for side_x in (-0.24, 0.24):
            for side_z in (-0.32, 0.32):
                wheel = add(origin, rotate_y((side_x * height, 0.10 * height, side_z * height), facing))
                faces.extend(box_faces(wheel, (0.08 * height, 0.18 * height, 0.18 * height), facing, color, label))
        return faces

    joints = {
        name: add(origin, rotate_y(scale(point, height), facing)) for name, point in resolve_pose(actor, scene).items()
    }
    required = (
        "head",
        "neck",
        "hip",
        "shoulder_left",
        "shoulder_right",
        "elbow_left",
        "elbow_right",
        "wrist_left",
        "wrist_right",
        "hip_left",
        "hip_right",
        "knee_left",
        "knee_right",
        "ankle_left",
        "ankle_right",
    )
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
    return faces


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


def scene_faces(
    scene: Scene, world_time: str, seconds: float, include_actors: bool = True, people_only: bool = False
) -> list[tuple[Polygon, tuple[int, int, int], str, str]]:
    """Every face at a world time, tagged with its category for masks and occlusion."""
    faces: list[tuple[Polygon, tuple[int, int, int], str, str]] = []
    actors = scene.timeline[world_time].get("actors", [])
    all_states = {}
    if include_actors:
        for actor in actors:
            state = actor_at(actor, seconds)
            all_states[state["id"]] = state
    states = {actor_id: state for actor_id, state in all_states.items() if state.get("visible", True)}
    held = {str(state["held"]): actor_id for actor_id, state in all_states.items() if state.get("held")}

    if not people_only:
        floor_color = (232, 230, 225)
        faces.append(([(x, 0.0, z) for x, z in scene.room_floor], floor_color, "FLOOR", "floor"))
        for index, wall in enumerate(scene.walls):
            label = str(wall.get("id", f"W{index + 1}"))
            for polygon, color, name in wall_faces(wall, label):
                faces.append((polygon, color, name, "wall"))
        visible_props = scene.timeline[world_time].get("props")
        for index, prop in enumerate(scene.props):
            label = str(prop.get("id", f"P{index + 1}"))
            if visible_props is not None and label not in visible_props:
                continue
            state = prop_at(prop, seconds)
            if not state.get("visible", True):
                continue
            prop_height = float(prop.get("height", 1.0))
            x, z, size_x, size_z = state["x"], state["z"], state["width"], state["depth"]
            base = state["base"]
            if label in held:
                holder = all_states[held[label]]
                if not holder.get("visible", True):
                    continue
                hand = hand_position(holder, scene)
                x, z = hand[0], hand[2]
                base = hand[1] - prop_height / 2.0
            elif include_actors and not prop.get("path") and not prop.get("primitives"):
                dropped = released_hand_position(label, actors, scene, seconds)
                if dropped is not None:
                    x, z = dropped[0], dropped[2]
                    base = dropped[1] - prop_height / 2.0
            color = parse_color(prop.get("color", "#b8b2a6"), f"scene.room.props[{index}].color")
            center = (x, base + prop_height / 2.0, z)
            for polygon, shaded, name in box_faces(center, (size_x, prop_height, size_z), state["yaw"], color, label):
                faces.append((polygon, shaded, name, "prop"))

    for state in states.values():
        for polygon, color, name in actor_faces(state, scene):
            faces.append((polygon, color, name, "actor"))
    return faces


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
    faces = scene_faces(scene, world_time, seconds, include_actors, people_only)

    prepared = []
    for polygon, color, label, category in faces:
        if people_only and category != "actor":
            continue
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


def point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    """Ray casting on the projected face. Edges are not counted as inside."""
    x, y = point
    inside = False
    for index, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[index - 1]
        if (y1 > y) != (y2 > y):
            crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < crossing:
                inside = not inside
    return inside


def face_depth_at(polygon: list[Vec3], screen: tuple[float, float], camera: Camera, width: int, height: int) -> float:
    """The view-space depth of a planar face under a screen point.

    A face's average depth can be smaller than the depth where the line of sight
    crosses it. A long side wall then looks nearer than an actor in front of it,
    and hides the actor in the report. This returns the depth at the crossing.
    """
    normal = face_normal(polygon)
    focal = (height / 2.0) / math.tan(math.radians(camera.fov) / 2.0)
    ray = ((screen[0] - width / 2.0) / focal, -(screen[1] - height / 2.0) / focal, 1.0)
    denominator = dot(normal, ray)
    if abs(denominator) < 1e-9:
        return sum(point[2] for point in polygon) / len(polygon)
    return dot(normal, polygon[0]) / denominator


def occlusion_report(
    scene: Scene, camera: Camera, world_time: str, seconds: float, width: int, height: int
) -> dict[str, float]:
    """The fraction of each actor's key points hidden by a nearer face."""
    prepared = []
    for polygon, _color, label, category in scene_faces(scene, world_time, seconds):
        view = [to_view(point, camera) for point in polygon]
        clipped = clip_near(view)
        if len(clipped) < 3:
            continue
        screen = [project(point, camera, width, height) for point in clipped]
        prepared.append((clipped, screen, label, category))

    scores = {}
    for actor in scene.timeline[world_time].get("actors", []):
        state = actor_at(actor, seconds)
        if not state.get("visible", True):
            continue
        points = actor_key_points(state, scene)
        covered = 0
        for point in points:
            view = to_view(point, camera)
            if view[2] < NEAR:
                continue
            screen = project(view, camera, width, height)
            for clipped, polygon, label, category in prepared:
                if category == "floor":
                    continue
                if category == "actor" and label == actor["id"]:
                    continue
                if (
                    point_in_polygon(screen, polygon)
                    and face_depth_at(clipped, screen, camera, width, height) < view[2] - 1e-6
                ):
                    covered += 1
                    break
        scores[actor["id"]] = covered / max(1, len(points))
    return scores


def occlusion_samples(times: list[float], limit: int = 48) -> tuple[list[float], list[int]]:
    """A sampled subset of guide times, with the real frame indices.

    The stride is ceil(count / limit), so a guide with 95 frames samples 48, not 95.
    The last frame is always included.
    """
    if not times:
        return ([], [])
    if limit < 1:
        raise SceneError("the occlusion sample limit must be positive")
    step = max(1, math.ceil(len(times) / limit))
    indices = list(range(0, len(times), step))
    if indices[-1] != len(times) - 1:
        indices.append(len(times) - 1)
    return ([times[index] for index in indices], indices)


def max_occlusion(
    scene: Scene,
    camera: Camera,
    world_time: str,
    times: list[float],
    width: int,
    height: int,
    indices: list[int],
    lookup=None,
) -> dict:
    """The earliest sampled time with the highest actor occlusion.

    `indices` maps each sampled time to its real guide frame. The returned
    `frame` is always the guide frame, never the sample position.
    """
    if len(indices) != len(times):
        raise SceneError("max_occlusion needs one frame index per sampled time")
    best = {"time": 0.0, "frame": 0, "actor": None, "score": 0.0}
    for index, seconds in enumerate(times):
        current = camera_at(camera, seconds, lookup) if lookup is not None else camera
        scores = occlusion_report(scene, current, world_time, seconds, width, height)
        if not scores:
            continue
        actor_id, score = max(scores.items(), key=lambda item: (item[1], item[0]))
        if score > best["score"] + 1e-9:
            best = {"time": float(seconds), "frame": indices[index], "actor": actor_id, "score": score}
    return best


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
        for key in prop.get("path") or []:
            xs.append(float(key["x"]))
            zs.append(float(key["z"]))
        for move in prop.get("primitives") or []:
            for field in ("from", "to"):
                if field in move and isinstance(move[field], (list, tuple)):
                    point_x, point_z = parse_ground_point(move[field], f"prop {prop.get('id')}.{field}")
                    xs.append(point_x)
                    zs.append(point_z)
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
            for move in actor.get("primitives") or []:
                for field in ("from", "to"):
                    if field in move and isinstance(move[field], (list, tuple)):
                        point_x, point_z = parse_ground_point(move[field], f"actor {actor.get('id')}.{field}")
                        xs.append(point_x)
                        zs.append(point_z)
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
        route = [(x, z)]
        route.extend((float(key["x"]), float(key["z"])) for key in prop.get("path") or [])
        for move in prop.get("primitives") or []:
            for field in ("from", "to"):
                if field in move and isinstance(move[field], (list, tuple)):
                    route.append(parse_ground_point(move[field], f"prop {label}.{field}"))
        if len(route) > 1:
            draw.line([place(point_x, point_z) for point_x, point_z in route], fill=(120, 120, 120), width=2)
        footprint = [place(corner_x, corner_z) for corner_x, corner_z in corners]
        draw.polygon(footprint, fill=(226, 222, 214), outline=(120, 120, 120))
        draw.text((footprint[0][0] + 3, footprint[0][1] + 2), label, fill=(80, 80, 80), font=FONT)

    for state_id, state in scene.timeline.items():
        for actor in state.get("actors", []):
            character = scene.characters[actor["id"]]
            path = actor.get("path") or []
            route = [(float(actor["x"]), float(actor["z"]))]
            route.extend((float(key["x"]), float(key["z"])) for key in path)
            for move in actor.get("primitives") or []:
                for field in ("from", "to"):
                    if field in move and isinstance(move[field], (list, tuple)):
                        route.append(parse_ground_point(move[field], f"actor {actor.get('id')}.{field}"))
            if len(route) > 1:
                draw.line([place(x, z) for x, z in route], fill=character.color, width=2)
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


def camera_at(camera: Camera, seconds: float, actor_lookup=None) -> Camera:
    """Resolve a camera at a time. Primitive moves take precedence over a path.

    `actor_lookup` returns (x, z) for an actor id at a time. It is needed only
    for a tracking move.
    """
    if camera.primitives:
        return _camera_with_moves(camera, seconds, actor_lookup)
    return _camera_path_at(camera, seconds)


def clear_of_aim(position: Vec3, aim: Vec3, fallback_forward: Vec3) -> Vec3:
    """Keep a lens off its aim point, so a zero-length direction cannot exist."""
    offset = vec(position, aim)
    distance = math.sqrt(dot(offset, offset))
    if distance >= MIN_CAMERA_DISTANCE:
        return position
    direction = fallback_forward if distance < 1e-9 else scale(offset, 1.0 / distance)
    return add(aim, scale(direction, -MIN_CAMERA_DISTANCE))


def _camera_with_moves(camera: Camera, seconds: float, actor_lookup=None) -> Camera:
    position, aim, fov = camera.position, camera.aim, camera.fov
    base_right, _, base_forward = camera_basis(camera)

    def right_axis() -> Vec3:
        offset = vec(position, aim)
        if dot(offset, offset) < 1e-12:
            return base_right
        return camera_basis(Camera(position, aim, fov, "", []))[0]

    for index, move in enumerate(camera.primitives):
        where = f"camera {camera.label}.primitives[{index}]"
        kind = normalize_name(move.get("type"))
        _start, _end = primitive_window(move, where)
        progress = move_progress(move, seconds, where)
        if kind == "fixed":
            continue
        if kind == "pan":
            degrees = float(move.get("degrees", move.get("amount", 0.0))) * progress
            aim = add(position, rotate_y(vec(position, aim), degrees))
        elif kind == "tilt":
            degrees = float(move.get("degrees", move.get("amount", 0.0))) * progress
            aim = add(position, rotate_axis(vec(position, aim), right_axis(), degrees))
        elif kind in {"dolly", "push_in", "pull_back"}:
            if kind == "push_in":
                distance = float(move.get("distance", move.get("amount", 1.0)))
            elif kind == "pull_back":
                distance = -float(move.get("distance", move.get("amount", 1.0)))
            else:
                distance = float(move.get("distance", move.get("amount", 0.0)))
            offset = vec(position, aim)
            forward = base_forward if dot(offset, offset) < 1e-12 else unit(offset)
            travel = distance * progress
            if travel > 0:
                reachable = max(0.0, math.sqrt(dot(offset, offset)) - MIN_CAMERA_DISTANCE)
                travel = min(travel, reachable)
            position = clear_of_aim(add(position, scale(forward, travel)), aim, base_forward)
            if kind == "push_in" and "zoom" in move:
                fov = max(5.0, fov - float(move["zoom"]) * progress)
        elif kind == "truck":
            distance = float(move.get("distance", move.get("amount", 0.0)))
            position = add(position, scale(right_axis(), distance * progress))
        elif kind == "pedestal":
            position = add(position, (0.0, float(move.get("height", move.get("amount", 0.0))) * progress, 0.0))
        elif kind == "crane":
            height = float(move.get("height", move.get("amount", 0.0)))
            center = parse_point(move["center"], f"{where}.center") if "center" in move else aim
            raised = add(position, (0.0, height * progress, 0.0))
            position = add(center, rotate_y(vec(center, raised), float(move.get("arc", 0.0)) * progress))
            if move.get("keep_aim", True):
                aim = center
        elif kind in {"orbit", "arc"}:
            center = parse_point(move["center"], f"{where}.center") if "center" in move else aim
            degrees = float(move.get("degrees", move.get("amount", 0.0))) * progress
            position = add(center, rotate_y(vec(center, position), degrees))
            if move.get("keep_aim", True):
                aim = center
        elif kind == "tracking":
            target = str(move.get("target", ""))
            if not target:
                raise SceneError(f"{where}.tracking needs target")
            if actor_lookup is None:
                raise SceneError(f"{where}.tracking needs an actor timeline")
            origin = (
                parse_ground_point(move["from"], f"{where}.from") if "from" in move else actor_lookup(target, _start)
            )
            follow_time = min(max(float(seconds), _start), _end)
            now = actor_lookup(target, follow_time)
            delta = (now[0] - origin[0], 0.0, now[1] - origin[1])
            position = add(position, delta)
            if move.get("aim", True):
                aim = add(aim, delta)
            if "offset" in move:
                position = add(position, parse_point(move["offset"], f"{where}.offset"))
        elif kind == "handheld":
            if _start <= seconds <= _end:
                amplitude = float(move.get("amplitude", 0.02))
                frequency = float(move.get("frequency", 2.0))
                phase = stable_phase(str(move.get("seed", camera.label)))
                time = float(seconds)
                shift = (
                    amplitude * math.sin(frequency * time + phase),
                    amplitude * 0.5 * math.sin(frequency * 1.7 * time + phase * 1.3),
                    amplitude * 0.7 * math.sin(frequency * 1.3 * time + phase * 0.7),
                )
                position = add(position, shift)
                aim = add(aim, scale(shift, 0.6))
        elif kind == "combined":
            nested = _camera_with_moves(
                Camera(position, aim, fov, camera.label, [], list(move.get("moves") or [])), seconds, actor_lookup
            )
            position, aim, fov = nested.position, nested.aim, nested.fov
        else:
            raise SceneError(f"{where} has an unknown camera move {move.get('type')!r}")
    return Camera(clear_of_aim(position, aim, base_forward), aim, fov, camera.label, [])


def _camera_path_at(camera: Camera, seconds: float) -> Camera:
    """A camera path holds timed keys. Between keys the position and aim move linearly."""
    if not camera.path:
        return camera
    try:
        fallback = unit(vec(camera.position, camera.aim))
    except SceneError:
        fallback = (0.0, 0.0, 1.0)

    def path_camera(position: Vec3, aim: Vec3) -> Camera:
        # A path can pass through its own aim. Keep a valid lens there too.
        return Camera(clear_of_aim(position, aim, fallback), aim, camera.fov, camera.label, [])

    keys = sorted(camera.path, key=lambda key: float(key.get("t", 0.0)))
    if seconds <= float(keys[0].get("t", 0.0)):
        first = keys[0]
        return path_camera(parse_point(first["position"], "path position"), parse_point(first["aim"], "path aim"))
    if seconds >= float(keys[-1].get("t", 0.0)):
        last = keys[-1]
        return path_camera(parse_point(last["position"], "path position"), parse_point(last["aim"], "path aim"))
    for index in range(1, len(keys)):
        low, high = keys[index - 1], keys[index]
        low_t, high_t = float(low.get("t", 0.0)), float(high.get("t", 0.0))
        if low_t <= seconds <= high_t:
            blend = 0.0 if high_t == low_t else (seconds - low_t) / (high_t - low_t)
            return path_camera(
                lerp(
                    parse_point(low["position"], "path position"), parse_point(high["position"], "path position"), blend
                ),
                lerp(parse_point(low["aim"], "path aim"), parse_point(high["aim"], "path aim"), blend),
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
    lookup = actor_lookup(scene, world_time)
    start = camera_at(camera, 0.0, lookup)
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

    if (
        camera.path
        or camera.primitives
        or any(actor.get("path") or actor.get("primitives") for actor in scene.timeline[world_time].get("actors", []))
    ):
        preview_dir = out.parent / "previews"
        preview_dir.mkdir(exist_ok=True)
        duration = float(shot.get("duration", 5.0))
        times = [0.0, duration / 2.0, duration]
        names = ["start", "mid", "end"]
        previews = []
        for name, seconds in zip(names, times, strict=True):
            frame, _ = render_frame(
                scene, camera_at(camera, seconds, lookup), world_time, width, height, seconds=seconds
            )
            path = preview_dir / f"{shot['id']}-{name}.png"
            frame.save(path)
            previews.append(relative(out.parent, path))
        records["previews"] = previews
        if gif:
            fps = int((project.get("settings") or {}).get("fps", 24) or 24)
            count = max(2, frame_count(duration, fps))
            gif_frames = []
            for index in range(count):
                seconds = duration * index / max(1, count - 1)
                frame, _ = render_frame(
                    scene, camera_at(camera, seconds, lookup), world_time, width, height, seconds=seconds
                )
                gif_frames.append(frame.resize((max(2, width // 2), max(2, height // 2)), Image.Resampling.LANCZOS))
            path = preview_dir / f"{shot['id']}-blockout.gif"
            gif_frames[0].save(path, save_all=True, append_images=gif_frames[1:], duration=round(1000 / fps), loop=0)
            records["gif"] = relative(out.parent, path)
        if video:
            fps = int((project.get("settings") or {}).get("fps", 24) or 24)
            # The MP4 drives the video model, so it uses the guide's exact grid:
            # one frame at index / fps, and the exclusive end is never sampled.
            count = guide_frame_count(duration, fps, frames_override)
            frames_dir = preview_dir / f"{shot['id']}-frames"
            if frames_dir.exists():
                shutil.rmtree(frames_dir)
            frames_dir.mkdir()
            for index, seconds in enumerate(sample_seconds(duration_for_frames(count, fps), fps, count)):
                frame, _ = render_frame(
                    scene, camera_at(camera, seconds, lookup), world_time, width, height, seconds=seconds
                )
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


def actor_lookup(scene: Scene, world_time: str):
    """A deterministic actor position function for a tracking camera."""
    actors = {actor["id"]: actor for actor in scene.timeline[world_time].get("actors", [])}

    def lookup(actor_id: str, seconds: float) -> tuple[float, float]:
        if actor_id not in actors:
            raise SceneError(f"camera tracks {actor_id!r}, which is not at world time {world_time}")
        state = actor_at(actors[actor_id], seconds)
        return (float(state["x"]), float(state["z"]))

    return lookup


def write_silent_mp4(frames_dir: pathlib.Path, fps: int, path: pathlib.Path, ffmpeg: str | None = None) -> None:
    """Encode the rendered PNG frames. No audio input, so the guide is silent."""
    executable = ffmpeg or shutil.which("ffmpeg")
    if not executable:
        raise SceneError("a motion guide needs ffmpeg on PATH")
    subprocess.run(
        [
            executable,
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(frames_dir / "%04d.png"),
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
    )


def contact_sheet(frame_paths: list[pathlib.Path], labels: list[str], width: int) -> Image.Image:
    """A deterministic three-panel camera preview."""
    panel_width = max(2, width // max(1, len(frame_paths)))
    panels = []
    for path in frame_paths:
        with Image.open(path) as image:
            height = max(2, round(image.height * panel_width / image.width))
            panels.append(image.resize((panel_width, height), Image.Resampling.LANCZOS).convert("RGB"))
    panel_height = max(panel.height for panel in panels)
    sheet = Image.new("RGB", (panel_width * len(panels), panel_height + 20), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    for index, (panel, label) in enumerate(zip(panels, labels, strict=True)):
        sheet.paste(panel, (index * panel_width, 20))
        draw.text((index * panel_width + 6, 5), label, fill=(20, 20, 20), font=FONT)
    return sheet


def render_motion_guide(
    project: dict,
    scene: Scene,
    shot: dict,
    out_dir: pathlib.Path,
    width: int,
    height: int,
    fps: int | None = None,
    duration: float | None = None,
    frames: int | None = None,
    masks: bool = False,
    camera_id: str | None = None,
    world_time: str | None = None,
    clip: str | None = None,
    time_offset: float | None = None,
    ffmpeg: str | None = None,
) -> dict:
    """Render one deterministic motion guide: frames, silent MP4, keyframes and metadata.

    Pass `clip` to select a `scene.sequence.clips[]` entry. Its camera, world
    time, duration, fps and offset fill any value not passed explicitly.
    """
    sequence = scene.sequence or {}
    selected = None
    if clip is not None:
        if not sequence:
            raise SceneError(f"--clip {clip!r} needs a scene.sequence block")
        selected = next((item for item in sequence.get("clips", []) if str(item.get("id")) == clip), None)
        if selected is None:
            raise SceneError(f"scene.sequence has no clip {clip!r}")
        camera_id = camera_id or selected.get("camera")
        world_time = world_time or selected.get("world_time")
        if duration is None:
            duration = float(selected.get("duration", shot.get("duration", 5.0)))
        if fps is None:
            fps = int(sequence.get("fps", (project.get("settings") or {}).get("fps", 24) or 24))
        if time_offset is None:
            time_offset = float(selected.get("offset", 0.0))

    card = shot.get("staging") or {}
    camera_id = camera_id or card.get("camera")
    world_time = world_time or card.get("world_time")
    if camera_id not in scene.cameras:
        raise SceneError(f"{shot['id']}: staging.camera {camera_id!r} is not in scene.cameras")
    if world_time not in scene.timeline:
        raise SceneError(f"{shot['id']}: staging.world_time {world_time!r} is not in scene.timeline")
    fps = int(fps if fps is not None else (project.get("settings") or {}).get("fps", 24) or 24)
    duration = float(shot.get("duration", 5.0) if duration is None else duration)
    time_offset = 0.0 if time_offset is None else float(time_offset)
    count = guide_frame_count(duration, fps, frames)
    actual_duration = duration_for_frames(count, fps)
    times = sample_seconds(actual_duration, fps, count)
    world_times = [seconds + time_offset for seconds in times]

    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir()
    masks_dir = out_dir / "masks"
    if masks_dir.exists():
        shutil.rmtree(masks_dir)
    if masks:
        masks_dir.mkdir()

    camera = scene.cameras[camera_id]
    lookup = actor_lookup(scene, world_time)
    for index, world_seconds in enumerate(world_times):
        current = camera_at(camera, world_seconds, lookup)
        image, _ = render_frame(scene, current, world_time, width, height, seconds=world_seconds)
        image.save(frames_dir / f"{index:04d}.png")
        if masks:
            mask, _ = render_frame(scene, current, world_time, width, height, people_only=True, seconds=world_seconds)
            mask.save(masks_dir / f"{index:04d}.png")

    video_path = out_dir / "motion-guide.mp4"
    write_silent_mp4(frames_dir, fps, video_path, ffmpeg)
    map_path = out_dir / "staging-map.png"
    render_plan(scene).save(map_path)

    keyframes_dir = out_dir / "keyframes"
    if keyframes_dir.exists():
        shutil.rmtree(keyframes_dir)
    keyframes_dir.mkdir()
    middle = count // 2
    key_indices = {"start": 0, "middle": middle, "end": count - 1}
    for name, index in key_indices.items():
        shutil.copyfile(frames_dir / f"{index:04d}.png", keyframes_dir / f"{name}.png")

    contacts = []
    used_labels = set()
    for index, contact in enumerate(shot.get("contacts") or []):
        if isinstance(contact, dict):
            contact_time = float(contact.get("time", contact.get("t", 0.0)))
            label = str(contact.get("label", contact.get("id", index + 1)))
        else:
            contact_time = float(contact)
            label = str(index + 1)
        if not 0.0 <= contact_time <= actual_duration:
            raise SceneError(
                f"{shot['id']}: contact {label!r} at {contact_time:g} s is outside the "
                f"guide's 0 to {actual_duration:g} s window"
            )
        frame = frame_for_time(contact_time, fps, count)
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-") or str(index + 1)
        base_label = safe_label
        suffix = 2
        while safe_label in used_labels:
            safe_label = f"{base_label}-{suffix}"
            suffix += 1
        used_labels.add(safe_label)
        path = keyframes_dir / f"contact-{safe_label}.png"
        shutil.copyfile(frames_dir / f"{frame:04d}.png", path)
        contacts.append(
            {
                "label": label,
                "time": contact_time,
                "world_time": contact_time + time_offset,
                "frame": frame,
                "file": relative(out_dir, path),
            }
        )

    sampled, sampled_indices = occlusion_samples(world_times)
    occlusion = max_occlusion(scene, camera, world_time, sampled, width, height, sampled_indices, lookup)
    occlusion_time = float(occlusion["time"])
    occlusion_frame = int(occlusion["frame"])
    occlusion_path = keyframes_dir / "max-occlusion.png"
    shutil.copyfile(frames_dir / f"{occlusion_frame:04d}.png", occlusion_path)

    preview_path = out_dir / "camera-preview.png"
    contact_sheet(
        [frames_dir / f"{index:04d}.png" for index in (0, middle, count - 1)],
        ["start", "middle", "end"],
        width,
    ).save(preview_path)

    metadata = {
        "shot": shot["id"],
        "camera": camera_id,
        "world_time": world_time,
        "fps": fps,
        "frame_count": count,
        "width": width,
        "height": height,
        "duration": actual_duration,
        "start": 0.0,
        "end": actual_duration,
        "clip": clip,
        "time_offset": time_offset,
        "world_start": time_offset,
        "world_end": time_offset + actual_duration,
        "frames": relative(out_dir, frames_dir),
        "masks": relative(out_dir, masks_dir) if masks else None,
        "video": relative(out_dir, video_path),
        "map": relative(out_dir, map_path),
        "camera_preview": relative(out_dir, preview_path),
        "keyframes": {
            **{name: relative(out_dir, keyframes_dir / f"{name}.png") for name in key_indices},
            "contacts": contacts,
            "max_occlusion": {
                "file": relative(out_dir, occlusion_path),
                "time": occlusion_time,
                "local_time": occlusion_time - time_offset,
                "frame": occlusion_frame,
                "actor": occlusion["actor"],
                "score": round(float(occlusion["score"]), 6),
            },
        },
        "ids": scene_ids(scene),
    }
    (out_dir / "guide.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return metadata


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
        scene,
        camera_at(scene.cameras[camera_id], 0.0, actor_lookup(scene, world_time)),
        world_time,
        width,
        height,
        include_actors=False,
    )
    path = pathlib.Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    print(f"wrote the empty plate {path} from {camera_id} at {world_time}")
    return 0


def guide_command(args) -> int:
    project, root = load_project(pathlib.Path(args.project))
    scene = load_scene(staging_scene(project, root))
    shot = next((item for item in project.get("shots", []) if item.get("id") == args.shot), None)
    if shot is None:
        raise SceneError(f"no shot {args.shot} in the project")
    out_dir = pathlib.Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = root / out_dir
    width, height = frame_size(project, args.width, args.height)
    metadata = render_motion_guide(
        project,
        scene,
        shot,
        out_dir,
        width,
        height,
        fps=args.fps,
        duration=args.duration,
        frames=args.frames,
        masks=args.masks,
        camera_id=args.camera,
        world_time=args.world_time,
        clip=args.clip,
        time_offset=args.time_offset,
    )
    print(f"wrote the motion guide for {shot['id']}: {metadata['frame_count']} frames at {metadata['fps']} fps")
    print(f"  video: {out_dir / 'motion-guide.mp4'}")
    print(f"  metadata: {out_dir / 'guide.json'}")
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
    build_parser.add_argument("--out-dir", default="05-board/staging/v001")
    build_parser.add_argument("--width", type=int)
    build_parser.add_argument("--height", type=int)
    build_parser.add_argument("--frames", type=int, help="frame count for the MP4 guide; it must fit the shot duration")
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
    guide_parser = commands.add_parser("guide", help="write a deterministic motion guide for one shot")
    guide_parser.add_argument("project")
    guide_parser.add_argument("--shot", required=True)
    guide_parser.add_argument("--out-dir", required=True)
    guide_parser.add_argument("--fps", type=int)
    guide_parser.add_argument("--duration", type=float)
    guide_parser.add_argument("--frames", type=int)
    guide_parser.add_argument("--width", type=int)
    guide_parser.add_argument("--height", type=int)
    guide_parser.add_argument("--masks", action="store_true")
    guide_parser.add_argument("--camera", help="override the shot's staging camera")
    guide_parser.add_argument("--world-time", help="override the shot's world time")
    guide_parser.add_argument("--clip", help="select a scene.sequence.clips[] entry")
    guide_parser.add_argument("--time-offset", type=float, help="world-time offset in seconds")
    guide_parser.set_defaults(handler=guide_command)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except SceneError as error:
        print(f"layout: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
