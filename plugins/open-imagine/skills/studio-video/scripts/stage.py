#!/usr/bin/env python3
"""A 3D stage for a film: one set, one clock, and as many cameras on the same movement as the scene needs.

    blender -b --factory-startup --python stage.py -- scene.py OUT [SHOT ...] [--9:16] [--quick] [--map]

scene.py says `from stage import *`, builds the set, gives people their actions in seconds, and places one camera per
shot. For each shot this writes OUT/<SHOT>/guide.mp4, first.png and last.png, and OUT/<SHOT>/sees.json: who and what
that camera sees, and where the frame cuts them. OUT/map-<scene>.png is the stage from above. --quick makes the first
pictures only, to check a scene in seconds. --facts writes sees.json only. --map makes the map only. --9:16 and --1:1
film in another shape than 16:9; film.py passes on the one of the plan.

Metres. x goes right, y goes away from the first camera, z goes up. A target is (x, y), (x, y, z), the name of a prop
or a person, or (name, part), such as ("AHE", "grip.R").
"""

import array
import contextlib
import fnmatch
import itertools
import json
import math
import os
import pathlib
import runpy
import subprocess
import sys
import tempfile

import bmesh
import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Quaternion, Vector, noise

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from stage_body import (
    PATTERNS,
    baked,
    ball,
    block,
    cone,
    joined,
    limb,
    linear,
    measured,
    modelled,
    paint,
    rounded,
    tube,
)
from stage_land import grass, ground, heap, hills, sea  # noqa: F401  a scene file says `from stage import *`
from stage_motion import Recording
from stage_people import CAST, FPS, THINGS, Animal, Model, Person, Thing, act_all, ease, where
from stage_props import (  # noqa: F401  a scene file says `from stage import *`
    SCREENS,
    chair,
    clutter,
    curtain,
    lights,
    picture,
    screen,
    sign,
    sofa,
    stool,
    table,
    window,
)

CAMERAS = {}
SHAPES = {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (1024, 1024)}  # the shapes H3 films, so nothing is cropped
FORMAT = {"size": SHAPES["16:9"]}
FEWEST, STEP, MOST = 73, 17, 345  # the frame counts H3 makes
LIGHT_ENOUGH = 0.30
FILL = 0.25  # a soft light at the camera, so no face is black
HEAD = 0.24  # metres from the chin to the top
SIDE_LENS, SIDE_TILT = 85, math.radians(12)  # of the picture that shows an object from its side
HIGH = 2.3  # what hangs above this is left out of the map
GRID = 96  # sight lines along the long side of a frame, enough to find a bowl in a hand
EDGE = 0.01  # the share of the frame from which a piece of somebody at its edge counts
ABOVE = 0.85  # of a line of sight that points down: from there on nobody has a front


# ---- the set


def sky(color="#9fb4c8", strength=0.6, horizon=None):
    """The light of the whole place and what shows behind the set. `horizon` is another colour near the ground, for an
    evening or a morning."""
    world = bpy.data.worlds.new("sky")
    bpy.context.scene.world = world
    world.use_nodes = True
    world.color = linear(horizon or color)
    background = world.node_tree.nodes["Background"]
    background.inputs[0].default_value = (*linear(color), 1)
    background.inputs[1].default_value = strength
    if horizon:
        _fade(world.node_tree, background, linear(horizon), linear(color))


def _fade(tree, background, low, high):
    """From one colour at the horizon to another one a third of the way up."""
    height, ramp = tree.nodes.new("ShaderNodeSeparateXYZ"), tree.nodes.new("ShaderNodeValToRGB")
    for part, place, color in zip(ramp.color_ramp.elements, (0.0, 0.35), (low, high), strict=True):
        part.position, part.color = place, (*color, 1)
    tree.links.new(tree.nodes.new("ShaderNodeTexCoord").outputs["Generated"], height.inputs[0])
    tree.links.new(height.outputs["Z"], ramp.inputs[0])
    tree.links.new(ramp.outputs[0], background.inputs[0])


def lamp(kind, at, aim=(0, 0, 0), power=100, color="#ffffff", size=1.0):
    """kind is sun, area, point or spot. A sun needs a power near 3, the others need 30 to 300."""
    bpy.ops.object.light_add(type=kind.upper(), location=at)
    made = bpy.context.object
    made.data.energy, made.data.color = power, linear(color)
    if kind == "area":
        made.data.size, made.data.specular_factor = size, 0.05  # a wet floor would mirror it as a white square
    made.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    return made


def switch(light, *moments):
    """A lamp that goes on and off at once: (second, power) pairs, such as (0, 0), (35, 60) for a phone that lights up."""
    for second, power in moments:
        light.data.energy = power
        light.data.keyframe_insert("energy", frame=round(second * FPS))
    owner = light.data.animation_data
    for curve in action_get_channelbag_for_slot(owner.action, owner.action_slot).fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "CONSTANT"
    return light


def _thing(name, mesh, at, color, yaw, says, look):
    mesh.data.materials.clear()
    mesh.data.materials.append(color if not isinstance(color, str) else paint(color, **look))
    for kind in PATTERNS.keys() & look.keys():
        measured(mesh, kind)
    return Thing(name, mesh, at, yaw, says)


def box(name, at, size, color="#b8b2a7", yaw=0, pivot=(0, 0), round_edges=0.0, says="", **look):
    """`at` is the middle of its base. `pivot` moves the point it turns around, so a door can swing on its edge.
    `says` is what a viewer would call it: the shot list names it only where a camera sees it."""
    mesh = joined([block((-pivot[0], -pivot[1], size[2] / 2), size)])
    if round_edges:
        rounded(mesh, round_edges)
    return _thing(name, mesh, at, color, yaw, says, look)


def cylinder(name, at, radius, height, color="#b8b2a7", top=None, lies=False, yaw=0, says="", **look):
    """Upright, or `lies` on its side. `top` is another radius for a cone, a bowl or a shade."""
    top = radius if top is None else top
    mesh = cone(radius, top, height, 40)
    mesh.rotation_euler, mesh.location = (
        ((math.radians(90), 0, 0), (0, 0, radius)) if lies else ((0, 0, 0), (0, 0, height / 2))
    )
    mesh = joined([mesh])
    for face in mesh.data.polygons:
        face.use_smooth = len(face.vertices) == 4
    return _thing(name, mesh, at, color, yaw, says, look)


def arc(name, at, radius, height, color="#b8b2a7", sweep=90, toward=0, thick=0.02, yaw=0, says="", **look):
    """A curved plate, a part of a tube: a bumper, a rim, the back of a round bench. `toward` is where its middle faces.
    A row of small boxes around a curve comes back as patches."""
    shape, rings, steps = bmesh.new(), [], max(4, round(sweep / 5))
    corners = ((radius, 0), (radius, height), (radius - thick, height), (radius - thick, 0))
    for number in range(steps + 1):
        angle = math.radians(toward + sweep * (number / steps - 0.5))
        rings.append([shape.verts.new((far * math.sin(angle), -far * math.cos(angle), up)) for far, up in corners])
    for before, after in itertools.pairwise(rings):
        for one, other in ((0, 1), (1, 2), (2, 3), (3, 0)):
            shape.faces.new((before[one], after[one], after[other], before[other])).smooth = True
            shape.edges.get((before[one], after[one])).smooth = False
    shape.faces.new(rings[0])
    shape.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(shape, faces=shape.faces)
    return _thing(name, modelled(shape), at, color, yaw, says, look)


def glass(name, at, size, frame="#7d8387", yaw=0, says="", bar=0.05):
    """A pane in a frame: a window, a glass door, a shop front. It lies along its longer side, so a window in a side wall
    needs no turn. Move it like any other prop."""
    wide, deep, high = size
    if deep > wide:
        wide, deep, yaw = deep, wide, yaw + 90
    bars = [((0, 0, bar / 2), (wide, deep, bar)), ((0, 0, high - bar / 2), (wide, deep, bar))]
    bars += [((side * (wide - bar) / 2, 0, high / 2), (bar, deep, high)) for side in (1, -1)]
    pieces = []
    for place, shape in [((0, 0, high / 2), (wide, 0.01, high)), *bars]:
        piece = block(place, shape)
        piece.data.materials.append(paint(frame) if pieces else paint("#26323a", rough=0.05, clear=0.94))
        pieces.append(piece)
    pane = pieces[0].data.materials[0].node_tree.nodes["Principled BSDF"]
    pane.inputs["Specular IOR Level"].default_value = 0  # a lamp in the pane would become a white ball in the photo
    return Thing(name, joined(pieces), at, yaw, says)


def sphere(name, at, radius, color="#b8b2a7", says="", **look):
    mesh = joined([ball((0, 0, radius), radius, 32)])
    for face in mesh.data.polygons:
        face.use_smooth = True
    return _thing(name, mesh, at, color, 0, says, look)


def _loose(piece):
    """The mesh of a thing that becomes a part of another one."""
    return baked(THINGS.pop(piece.name).mesh)


def prop(name, at, pieces, yaw=0, lies=False, says=""):
    """Several boxes, cylinders and spheres as one thing: an umbrella, a radio, a machine. They stand around (0, 0, 0),
    the point that a hand holds. `lies` puts it on its side, with its top away from the first camera."""
    mesh = joined([_loose(piece) for piece in pieces])
    if lies:
        mesh.rotation_euler = (-math.pi / 2, 0, 0)
        mesh = joined([mesh])
    return Thing(name, mesh, at, yaw, says)


def room(
    size=(6, 5),
    height=2.8,
    wall="#d9d6cd",
    floor="#a39a8c",
    ceiling="#e6e4de",
    leave=(),
    walls=None,
    floors=None,
    skirting=None,
):
    """Floor, ceiling and four walls around (0, 0). `leave` names the open sides: back, front, left, right, ceiling.
    `walls` and `floors` give their pattern: walls={"tiles": 0.1}, floors={"boards": 0.12}. `skirting` is the colour of the
    board along the foot of the walls."""
    wide, deep = size
    sides = {
        "back": ((0, deep / 2 + 0.05), (wide + 0.2, 0.1, height)),
        "front": ((0, -deep / 2 - 0.05), (wide + 0.2, 0.1, height)),
        "left": ((-wide / 2 - 0.05, 0), (0.1, deep, height)),
        "right": ((wide / 2 + 0.05, 0), (0.1, deep, height)),
    }
    box("floor", (0, 0, -0.1), (wide + 0.2, deep + 0.2, 0.1), floor, **{"rough": 0.4} | (floors or {}))
    for side, (at, shape) in sides.items():
        if side not in leave:
            box(f"{side} wall", at, shape, wall, **(walls or {}))
        if side not in leave and skirting:
            box(f"{side} skirting", at, (shape[0] + 0.03, shape[1] + 0.03, 0.09), skirting)
    if "ceiling" not in leave:
        box("ceiling", (0, 0, height), (wide + 0.2, deep + 0.2, 0.1), ceiling)


# ---- the cast


def person(
    name,
    at,
    face=0,
    height=1.70,
    top="#c8443c",
    bottom="#2c3140",
    skin="#d9a988",
    hair="#17130f",
    shoes="#e8e4da",
    apron=None,
    **shape,
):
    """One actor in the colours of the real clothes. shape: build (1.0; a loose hoodie or a coat is 1.3), skirt (hem
    height 0 to 0.6), sleeves, long_hair, wears={"headphones": "#15151a"} (also glasses, cap, hat, hood, backpack)."""
    colors = {"skin": skin, "hair": hair, "top": top, "bottom": bottom, "shoes": shoes}
    if apron:
        colors["apron"] = apron
    return Person(name, at, face, height, colors, **shape)


def cat(name, at, face=0, coat="#c9772b", belly="#efe6d8", height=0.25, length=0.42):
    return Animal(name, at, face, height, length, {"coat": coat, "belly": belly})


def dog(name, at, face=0, coat="#8a6a45", belly="#d9c7a8", height=0.45, length=0.65):
    return Animal(name, at, face, height, length, {"coat": coat, "belly": belly}, ears=0.03)


def hero(name, at, pieces, face=0):
    """A thing that plays a part: a robot, a toy, a car, a product. `pieces` are boxes, cylinders and spheres around (0, 0),
    the front toward the first camera. It glides with walk, and it can turn, rise, tilt and be held."""
    return Model(name, at, face, pieces)


# ---- the cameras


class Camera:
    """One shot: a place, an aim and a lens, for a stretch of the stage clock."""

    def __init__(self, shot, start, seconds, keys, follow, shake, roll, without):
        self.shot, self.start, self.keys, self.follow, self.shake, self.roll = shot, start, keys, follow, shake, roll
        self.without = without
        steps = max(0, math.ceil((seconds * FPS - FEWEST) / STEP))
        self.frames = min(MOST, FEWEST + STEP * steps)
        lens = bpy.data.cameras.new(shot)
        lens.sensor_width = lens.sensor_height = 36  # the long side of the frame, whichever that is
        lens.clip_start, lens.clip_end = 0.02, 500
        lens.sensor_fit = "HORIZONTAL" if FORMAT["size"][0] >= FORMAT["size"][1] else "VERTICAL"
        self.object = bpy.data.objects.new(shot, lens)
        self.object.rotation_mode = "QUATERNION"
        bpy.context.scene.collection.objects.link(self.object)
        CAMERAS[shot] = self

    def state(self, seconds):
        after = next((number for number, key in enumerate(self.keys) if key["at"] > seconds), None)
        if after == 0 or len(self.keys) == 1:
            return self.keys[0]
        if after is None:
            return self.keys[-1]
        before, goal = self.keys[after - 1], self.keys[after]
        share = ease((seconds - before["at"]) / (goal["at"] - before["at"]))
        mixed = {name: before[name].lerp(goal[name], share) for name in ("place", "aim")}
        return mixed | {"lens": before["lens"] + (goal["lens"] - before["lens"]) * share}

    @property
    def first(self):
        return round(self.start * FPS)

    def track(self, tracks):
        """Where the followed joint is in every frame, smoothed, so the camera breathes instead of shaking."""
        if not self.follow:
            return None
        points, half = tracks[self.follow[:2]][self.first : self.first + self.frames], round(self.follow[2] * FPS / 2)
        held = [points[0]] * half + points + [points[-1]] * half
        return [sum(held[i : i + 2 * half + 1], Vector()) / (2 * half + 1) for i in range(len(points))]

    def film(self, tracks):
        """Write the camera's own movement for its frames."""
        track, first = self.track(tracks), self.first
        for frame in range(self.frames):
            state = self.state(frame / FPS)
            place, aim = state["place"].copy(), state["aim"].copy()
            if track:
                aim = track[frame] + aim
                place = place + (track[frame] - track[0]) if state.get("rides") or self.keys[0].get("rides") else place
            for axis in range(3):
                place[axis] += noise.noise((frame / FPS * 1.3, 7.0 * axis + 3, 1.5)) * self.shake * 0.6
                aim[axis] += noise.noise((frame / FPS * 1.7, 11.0 * axis + 5, 3.5)) * self.shake
            turn = (aim - place).to_track_quat("-Z", "Y") @ Quaternion((0, 0, 1), math.radians(self.roll))
            self.object.location, self.object.rotation_quaternion, self.object.data.lens = place, turn, state["lens"]
            for owner, path in (
                (self.object, "location"),
                (self.object, "rotation_quaternion"),
                (self.object.data, "lens"),
            ):
                owner.keyframe_insert(path, frame=first + frame)


def camera(
    shot,
    at,
    aim,
    lens=35,
    start=0.0,
    seconds=3.0,
    to=None,
    aim_to=None,
    lens_to=None,
    keys=None,
    follow=None,
    rides=False,
    shake=0.0,
    roll=0.0,
    without=(),
):
    """The camera of one shot, on the stage clock from `start`.

    lens: 18 to 24 wide, 35 normal, 50 to 85 close and flat. `to`, `aim_to` and `lens_to` are the end of one smooth move.
    `keys` is a list of (seconds, place, aim, lens) for a longer path. `follow` is (name, part, calm seconds): then `aim`
    is an offset from that joint, (0, 0, 0) for the middle of the face with part "head", and with `rides` the camera
    travels along. `shake` 0.02 to 0.06 is a hand-held camera. `without` names props to take away for this shot only, as
    a film crew takes out a wall that stands before the lens. "chair*" means every name that begins with chair.
    Shots with the same `start` see the same moment from another side."""
    offset = Vector if follow else where
    if keys is None:
        keys = [(0, at, aim, lens)]
        if to is not None or aim_to is not None or lens_to is not None:
            keys.append((seconds, to or at, aim_to or aim, lens_to or lens))
    whole = [
        {"at": key[0], "place": where(key[1]), "aim": offset(key[2]), "lens": key[3], "rides": rides} for key in keys
    ]
    follow = follow and (*follow, *("chest", 0.8)[len(follow) - 1 :])
    return Camera(shot, start, seconds, whole, follow, shake, roll, without)


# ---- what a camera sees


def seen_joint(name, part):
    """A joint in the frame Blender shows now."""
    actor = CAST[name]
    if isinstance(actor, SOLID):
        return (
            actor.parts["head" if part == "head" else "body"]
            .evaluated_get(bpy.context.evaluated_depsgraph_get())
            .matrix_world.translation.copy()
        )
    rig = actor.body.rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    if part.startswith("grip"):
        bone = rig.pose.bones["hand" + part[4:]]
        return rig.matrix_world @ ((bone.head + bone.tail) / 2)
    bone = rig.pose.bones[part]
    return rig.matrix_world @ (bone.tail if part == "head" else bone.head)


LEVELS = [
    ("head", "the top of the head"),
    ("neck", "the neck"),
    ("chest", "the chest"),
    ("hips", "the hips"),
    ("shin.L", "the knees"),
    ("foot.L", "the feet"),
]


SOLID = (Animal, Model)  # actors without a skeleton: their head and their body are things of their own


def head_size(actor):
    """Metres that carry the likeness: a head, or the whole of an object that plays a part."""
    if isinstance(actor, Model):
        return max(actor.high, actor.long)
    return actor.long * 0.32 if isinstance(actor, Animal) else HEAD


def head_ahead(actor):
    """The way the head points now. It can turn far away from the body."""
    seen = bpy.context.evaluated_depsgraph_get()
    if isinstance(actor, SOLID):
        turn = actor.parts["head"].evaluated_get(seen).matrix_world.to_3x3()
        return (turn @ Vector((0, 1, 0))).normalized()
    rig = actor.body.rig.evaluated_get(seen)
    turn = rig.matrix_world @ rig.pose.bones["head"].matrix @ actor.body.rest["head"].inverted()
    return (turn.to_3x3() @ Vector((0, -1, 0))).normalized()


def nod(ahead):
    """How the head is bent. Without this in words, a portrait lifts the face again."""
    return "bent down" if ahead.z < -0.3 else "raised" if ahead.z > 0.3 else None


def looks(ahead, camera, place):
    """Where a head looks, as the viewer sees it. None for a head that is seen from behind or from above."""
    eye = camera.object.matrix_world
    toward = (eye.translation - place).normalized()
    if toward.z > ABOVE or ahead.dot(toward) < -0.4:
        return None
    if ahead.angle(toward) < math.radians(8):
        return "into the camera"
    across, up, _ = eye.to_3x3().inverted() @ (ahead - toward)
    words = ["down" if up < -0.2 else "up" if up > 0.2 else ""]
    words.append("to frame left" if across < -0.2 else "to frame right" if across > 0.2 else "")
    return " and ".join(word for word in words if word) or "just past the camera"


def direction(yaw, camera, place):
    """Which way a body or a head faces, as the viewer sees it."""
    toward = camera.object.matrix_world.translation - place
    if toward.normalized().z > ABOVE:
        return "seen from straight above"
    turn = math.degrees((yaw - math.atan2(toward.x, -toward.y) + math.pi) % (2 * math.pi) - math.pi)
    side = "right" if turn > 0 else "left"
    if abs(turn) < 25:
        return "faces the camera"
    if abs(turn) < 65:
        return f"three-quarter view, turned to frame {side}"
    if abs(turn) < 115:
        return f"in profile, faces frame {side}"
    return "seen from behind" if abs(turn) > 155 else f"seen from behind, turned to frame {side}"


def clear(thing, face, seen):
    """Whether this face of a mesh is glass. The face numbers count the rounded edges too, so ask the finished mesh."""
    slots, mesh = thing.material_slots, thing.evaluated_get(seen).data
    material = slots[mesh.polygons[face].material_index].material if slots else None
    return material is not None and material.diffuse_color[3] < 0.5


def along(scene, eye, ahead, left):
    """Every mesh a line of sight meets, in order, and whether it is glass there."""
    seen = bpy.context.evaluated_depsgraph_get()
    while left > 0.01:
        hit, place, _, face, thing, _ = scene.ray_cast(seen, eye, ahead, distance=left)
        if not hit:
            return
        yield thing.name, clear(thing, face, seen)
        left -= (place - eye).length + 0.005
        eye = place + ahead * 0.005


def line_of_sight(scene, eye, ahead):
    """The panes a line of sight goes through, and the first solid thing it ends at, or None."""
    panes = set()
    for name, glass in along(scene, eye, ahead, 500.0):
        if not glass:
            return panes, name
        panes.add(name)
    return panes, None


def worded(names):
    """The first of these that has words: a board that lies on a counter has none, so it is the counter. None for none."""
    return next((name for name in names if name != "something"), "something" if names else None)


def hidden(scene, eye, goal, own):
    """What stands between the camera and a place on somebody, or None."""
    line, found = goal - eye, []
    for name, glass in along(scene, eye, line.normalized(), line.length - 0.12):
        if not glass and part_of(bpy.data.objects[name], own):
            break
        if not glass:
            found.append(called(name))
    return worded(found)


def part_of(thing, own):
    """Whether a mesh is somebody's own body, hair or ear, which never hides them."""
    while thing and thing.name != own and not thing.name.startswith(f"{own} "):
        thing = thing.parent
    return thing is not None


def owner_of(name):
    """The actor a mesh belongs to. The longest name wins, so a part of TOM 2 is not a part of TOM."""
    return max((actor for actor in CAST if part_of(bpy.data.objects[name], actor)), key=len, default=None)


def view(scene, camera):
    """The frame as a grid of sight lines: for every thing, the places in the frame where it shows."""
    eye, (wide, high) = camera.object.matrix_world, FORMAT["size"]
    large = max(wide, high)
    across, up = 36 * wide / large / camera.object.data.lens, 36 * high / large / camera.object.data.lens
    columns, rows = round(GRID * wide / large), round(GRID * high / large)
    found = {}
    for number in range(columns * rows):
        x, y = (number % columns + 0.5) / columns, (number // columns + 0.5) / rows
        ahead = eye.to_3x3() @ Vector(((x - 0.5) * across, (y - 0.5) * up, -1))
        panes, solid = line_of_sight(scene, eye.translation, ahead.normalized())
        for name in panes | ({solid} - {None}):
            found.setdefault(name, []).append(x)
    return {name: (sum(places) / len(places), len(places) / (columns * rows)) for name, places in found.items()}


def inside(point):
    return point.z > 0 and 0 <= point.x <= 1 and 0 <= point.y <= 1


def in_the_hands(name, seconds, grid):
    """The words of what somebody holds at this moment and this camera sees."""
    seen = [thing for thing in THINGS.values() if thing.says and thing.mesh.name in grid]
    return [
        thing.says
        for thing in seen
        if any(by == name and start <= seconds <= end for start, end, by, *_ in thing.holds)
    ]


def seen_actor(scene, camera, actor, seconds, grid):
    """How much of somebody shows, which way they face, and what hides the rest of them. `grid` is what `view` found."""
    parts = [("head", "the head"), ("body", "the body")] if isinstance(actor, SOLID) else LEVELS
    eye, places = camera.object.matrix_world.translation, [seen_joint(actor.name, part) for part, _ in parts]
    if not isinstance(actor, Model):
        places[0] = places[0] - Vector((0, 0, 0.08))  # just under the top of the head, not the air over it
    spots = [world_to_camera_view(scene, camera.object, place) for place in places]
    behind = [
        hidden(scene, eye, place, actor.name) if inside(spot) else None
        for place, spot in zip(places, spots, strict=True)
    ]
    shown = [number for number, spot in enumerate(spots) if inside(spot) and not behind[number]]
    piece = {}
    if not shown and not inside(spots[0]):
        shown, piece = at_the_edge(scene, camera, actor, [place.z for place in places], grid)
        if not shown:
            return None
    shown = shown or [0]
    below = worded([name for name in behind[shown[-1] + 1 :] if name])
    high = (
        36 * FORMAT["size"][1] / max(FORMAT["size"]) / camera.object.data.lens * max(spots[0].z, 0.1)
    )  # metres from edge to edge there
    ahead = head_ahead(actor)
    facts = {
        "x": round(sum(spots[number].x for number in shown) / len(shown), 2),
        "from": parts[shown[0]][1],
        "to": parts[shown[-1]][1],
        "faces": direction(math.atan2(ahead.x, -ahead.y), camera, places[0]),
        "body": direction(actor.yaw_at(seconds), camera, places[0]),
        "nod": nod(ahead),
        "looks": None if isinstance(actor, Model) else looks(ahead, camera, places[0]),
        "head_in_frame": inside(spots[0]),
        "head": round(head_size(actor) / high, 3),
        "hidden_by": behind[0],
        "covered_below_by": below,
        "holds": in_the_hands(actor.name, seconds, grid),
        "tall": round(abs(spots[0].y - spots[-1].y), 2),
    }
    return facts | piece


def at_the_edge(scene, camera, actor, heights, grid):
    """A shoulder or the back of a head that reaches into the frame while every joint is outside: which joints are nearest
    to it, and where it shows. Unsaid, it stays a piece of a plastic figure in the photo."""
    pieces = [name for name in grid if owner_of(name) == actor.name]
    share = sum(grid[name][1] for name in pieces)
    if share < EDGE:
        return [], {}
    seen, shown = bpy.context.evaluated_depsgraph_get(), []
    for piece in (bpy.data.objects[name].evaluated_get(seen) for name in pieces):
        corners = (piece.matrix_world @ corner.co for corner in piece.data.vertices)
        shown += [corner.z for corner in corners if inside(world_to_camera_view(scene, camera.object, corner))]
    middle = sum(grid[name][0] * grid[name][1] for name in pieces) / share
    near = [number for number, height in enumerate(heights) if min(shown) - 0.05 <= height <= max(shown) + 0.05]
    return near or [0], {"x": round(middle, 2), "edge": True, "tall": 0, "hidden_by": None, "covered_below_by": None}


def takes_up(scene, camera, thing):
    """The share of the frame a thing would fill if nothing stood before it. Behind the lens too means a floor or a wall."""
    corners = (thing.mesh.matrix_world @ Vector(corner) for corner in thing.mesh.bound_box)
    spots = [world_to_camera_view(scene, camera.object, corner) for corner in corners]
    if any(spot.z <= 0 for spot in spots):
        return 1.0
    wide, high = ([min(1, max(0, spot[axis])) for spot in spots] for axis in (0, 1))
    return (max(wide) - min(wide)) * (max(high) - min(high))


def noticed(scene, camera, thing, share):
    """Whether a viewer would name it. A wall in a gap between two boxes, once named, becomes a whole wall in the photo."""
    return share >= 0.02 or share >= 0.15 * takes_up(scene, camera, thing)


def called(name):
    """What stands in the way: the words of a prop, the name of an actor, or "something" for a prop without words."""
    prop = next((thing for thing in THINGS.values() if name == thing.mesh.name), None)
    return (prop.says if prop else owner_of(name)) or "something"


def sees(camera, frame):
    """Who and what this camera sees in one frame, and where the frame cuts them."""
    scene, first = bpy.context.scene, camera.first
    scene.camera = camera.object
    scene.frame_set(first + frame)
    seconds = (first + frame) / FPS
    grid = view(scene, camera)
    people = {name: seen_actor(scene, camera, actor, seconds, grid) for name, actor in CAST.items()}
    named = [(thing, *grid[thing.mesh.name]) for thing in THINGS.values() if thing.says and thing.mesh.name in grid]
    things = [(thing.says, x, share) for thing, x, share in named if noticed(scene, camera, thing, share)]
    return {
        "people": {name: found for name, found in people.items() if found},
        "things": [
            {"name": name, "x": round(x, 2), "share": round(share, 3)}
            for name, x, share in sorted(things, key=lambda one: -one[2])
        ],
    }


def crew_words(one):
    """How this camera stands and moves, measured from its first and its last frame, in the words of a film crew."""
    scene, eye = bpy.context.scene, one.object
    views = []
    for frame in (0, one.frames - 1):
        scene.frame_set(one.first + frame)
        views.append((eye.matrix_world.copy(), eye.data.lens))
    (start, lens), (stop, last_lens) = views
    back = start.to_3x3().inverted()
    gone, turned = back @ (stop.translation - start.translation), back @ (stop.to_3x3() @ Vector((0, 0, -1)))
    ahead = start.to_3x3() @ Vector((0, 0, -1))
    place = (
        "from straight above"
        if ahead.z < -0.85
        else "from high above"
        if ahead.z < -0.34
        else "from close to the ground"
        if start.translation.z < 0.7
        else "at eye level"
    )
    moves = [
        (-gone.z / 0.15, "moves closer", "moves back"),
        (gone.x / 0.15, "slides to the right", "slides to the left"),
        (gone.y / 0.15, "rises", "goes down"),
        (math.degrees(math.atan2(turned.x, -turned.z)) / 5, "turns to the right", "turns to the left"),
        (math.degrees(math.asin(max(-1, min(1, turned.y)))) / 4, "tilts up", "tilts down"),
        ((last_lens / lens - 1) / 0.08, "zooms in", "zooms out"),
    ]
    told = [
        plus if amount > 0 else minus
        for amount, plus, minus in sorted(moves, key=lambda move: -abs(move[0]))[:2]
        if abs(amount) >= 1
    ]
    pace = (
        "fast"
        if gone.length > 1.2 * one.frames / FPS
        else "slowly"
        if gone.length < 0.4 * one.frames / FPS
        else "steadily"
    )
    held = " It is hand-held, with small natural movements." if one.shake else ""
    return f"{place}. " + (
        f"The camera {' and '.join(told)} {pace}.{held}" if told else held.strip() or "The camera holds still."
    )


# ---- pictures


def draw_plain(size):
    """Flat and quick, for the guide."""
    scene, shading = bpy.context.scene, bpy.context.scene.display.shading
    scene.render.engine = "BLENDER_WORKBENCH"
    shading.light, shading.color_type = "STUDIO", "TEXTURE" if SCREENS else "MATERIAL"
    shading.show_shadows, shading.shadow_intensity = True, 0.35
    shading.show_cavity, shading.cavity_type = True, "BOTH"
    scene.display.render_aa, scene.display.light_direction = "8", (0.4, 0.5, 0.75)
    _frame(scene, size)


def draw_lit(size, samples=16):
    """With the lamps and their shadows, for the pictures an image model turns into photos."""
    scene = bpy.context.scene
    scene.render.engine, scene.eevee.taa_render_samples = "BLENDER_EEVEE", samples
    scene.eevee.use_raytracing = True  # wet ground and polished floors mirror the signs and the lit rooms
    _frame(scene, size)


def _frame(scene, size):
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    scene.render.image_settings.file_format = "PNG"


def brightness(path):
    """How light a picture is on average, from 0 to 1."""
    drawn = bpy.data.images.load(str(path), check_existing=False)
    values = array.array("f", [0.0]) * len(drawn.pixels)
    drawn.pixels.foreach_get(values)
    bpy.data.images.remove(drawn)
    return sum(values[index] for index in range(0, len(values), 4 * 37)) / max(1, len(range(0, len(values), 4 * 37)))


def lift(path, draw):
    """The exposure that makes a dark scene readable. It measures one small picture first."""
    scene, (wide, high) = bpy.context.scene, FORMAT["size"]
    draw((wide // 8, high // 8), 4)
    scene.render.filepath, scene.view_settings.exposure = str(path), 0
    bpy.ops.render.render(write_still=True)
    light = brightness(path)
    return min(3.0, 1.6 * math.log2(LIGHT_ENOUGH / max(light, 0.02))) if light < LIGHT_ENOUGH else 0


def still(camera, frame, path):
    """One lit picture. A dark scene is lifted, because an image model has to see the shapes; the prompt makes the night."""
    scene = bpy.context.scene
    scene.camera = camera.object
    scene.frame_set(camera.first + frame)
    fill = lamp("sun", (0, 0, 0), aim=(0, 0, -1), power=FILL)
    fill.data.use_shadow, fill.matrix_world = False, camera.object.matrix_world.copy()
    scene.view_settings.exposure = lift(path, draw_lit)
    draw_lit(FORMAT["size"])
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    scene.view_settings.exposure = 0
    bpy.data.objects.remove(fill)


def side_view(model, path):
    """An object that plays a part, alone in soft light, seen from its side and a little from above, its front to the right
    edge. No front portrait shows that, and an image model would invent it."""
    alone, tall = model.parts["body"].copy(), Vector((0, 0, model.high / 2))
    alone.animation_data_clear()
    alone.location, alone.rotation_quaternion = (0, 0, 0), (1, 0, 0, 0)
    eye = bpy.data.objects.new("side eye", bpy.data.cameras.new("side eye"))
    away = Vector((-math.cos(SIDE_TILT), 0, math.sin(SIDE_TILT))) * max(model.long, model.high) * 1.6 * SIDE_LENS / 36
    eye.data.lens, eye.data.clip_start = SIDE_LENS, away.length / 100
    eye.location, eye.rotation_euler = tall + away, (-away).to_track_quat("-Z", "Y").to_euler()
    light = bpy.data.objects.new("side light", bpy.data.lights.new("side light", "SUN"))
    light.data.energy, light.data.angle, light.rotation_euler = 2.0, 0.6, (0.5, -0.5, 0)
    plain = bpy.data.worlds.new("side sky")
    plain.use_nodes = True
    plain.node_tree.nodes["Background"].inputs[0].default_value = (0.7, 0.7, 0.7, 1)
    studio = bpy.data.scenes.new("side view")  # a scene of its own, so that nothing of the set shows
    for one in (alone, eye, light):
        studio.collection.objects.link(one)
    studio.camera, studio.world, studio.render.engine = eye, plain, "BLENDER_EEVEE"
    _frame(studio, (1024, 1024))
    studio.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=studio.name)
    bpy.data.scenes.remove(studio)


def guide(camera, path):
    """The silent clip that shows a video model how everything moves."""
    scene, first = bpy.context.scene, camera.first
    wide, high = FORMAT["size"]
    scene.camera, scene.frame_start, scene.frame_end = camera.object, first, first + camera.frames - 1
    with tempfile.TemporaryDirectory() as folder:
        scene.view_settings.exposure = lift(pathlib.Path(folder) / "light.png", lambda size, _: draw_plain(size))
        draw_plain((wide // 2, high // 2))
        scene.render.filepath = f"{folder}/######"
        bpy.ops.render.render(animation=True)
        scene.view_settings.exposure = 0
        frames = ["-framerate", str(FPS), "-start_number", str(first), "-i", f"{folder}/%06d.png"]
        coded = ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *frames, *coded, str(path)], check=True)


def arrow(name, start, end, color, thick=0.03):
    point = Vector(end) + (Vector(end) - Vector(start)).normalized() * thick * 7
    made = joined([*limb(start, end, thick, thick), tube(end, point, thick * 3, 0.001)])
    made.name = name
    made.data.materials.clear()
    made.data.materials.append(paint(color))
    return made


def words(text, at, size, color):
    bpy.ops.object.text_add(location=at)
    made = bpy.context.object
    made.data.body, made.data.size, made.data.align_x = text, size, "CENTER"
    made.data.materials.append(paint(color))
    return made


def stage_map(path):
    """The stage from above at the start: people with their names, and every camera with its view line."""
    scene, high = bpy.context.scene, []
    scene.frame_set(0)
    for thing in THINGS.values():
        lowest = min((thing.mesh.matrix_world @ Vector(corner)).z for corner in thing.mesh.bound_box)
        if lowest > HIGH - 0.4 and not thing.mesh.hide_render:
            thing.mesh.hide_render = True
            high.append(thing.mesh)
    marks, spots = [], []
    large = 0.03 * max(4.0, *(abs(one.object.location.y) for one in CAMERAS.values()))
    for shot, one in CAMERAS.items():
        scene.frame_set(one.first)
        place, look = one.object.matrix_world.translation.copy(), one.object.matrix_world.to_3x3() @ Vector((0, 0, -1))
        ahead = Vector((look.x, look.y, 0)).normalized() * large * 4
        marks.append(
            arrow(
                f"mark {shot}",
                (place.x, place.y, 4),
                (place.x + ahead.x, place.y + ahead.y, 4),
                "#1f6feb",
                large * 0.18,
            )
        )
        marks.append(words(shot, (place.x, place.y - large * 1.5, 4), large * 1.5, "#1f6feb"))
        spots.append(place)
    scene.frame_set(0)
    for name in CAST:
        head = seen_joint(name, "head")
        marks.append(words(name, (head.x, head.y + large, 4), large * 1.5, "#c0392b"))
        spots.append(head)
    left, right = min(spot.x for spot in spots) - 1.2, max(spot.x for spot in spots) + 1.2
    near, far = min(spot.y for spot in spots) - 1.2, max(spot.y for spot in spots) + 1.2
    lens = bpy.data.cameras.new("map")
    lens.type, lens.ortho_scale = "ORTHO", max(right - left, (far - near) * 4 / 3)
    above = bpy.data.objects.new("map", lens)
    above.location = ((left + right) / 2, (near + far) / 2, 30)
    scene.collection.objects.link(above)
    draw_plain((1200, 900))
    scene.display.shading.background_type, scene.display.shading.background_color = "VIEWPORT", (0.85, 0.87, 0.9)
    scene.camera, scene.render.filepath = above, str(path)
    bpy.ops.render.render(write_still=True)
    scene.display.shading.background_type = "WORLD"
    for mark in marks:
        bpy.data.objects.remove(mark)
    for mesh in high:
        mesh.hide_render = False


def recording(path):
    return Recording(path)


def meant(names, there):
    """The names on the stage that these words mean."""
    return [name for name in there if any(fnmatch.fnmatchcase(name, wanted) for wanted in names)]


@contextlib.contextmanager
def taken_away(names):
    """The stage without some of its props, people or animals, for as long as one camera needs it. They leave the scene,
    because a prop with its own times would come back by itself."""
    unknown = [name for name in names if not meant([name], [*THINGS, *CAST])]
    if unknown:
        raise SystemExit(f"The stage has nothing called {', '.join(unknown)} to take away")
    actors = meant(names, CAST)
    meshes = [thing for thing in bpy.data.objects if thing.type == "MESH" and owner_of(thing.name) in actors]
    meshes += [THINGS[name].mesh for name in meant(names, THINGS)]
    homes, absent = [(mesh, list(mesh.users_collection)) for mesh in meshes], {name: CAST.pop(name) for name in actors}
    for mesh, collections in homes:
        for collection in collections:
            collection.objects.unlink(mesh)
    yield
    CAST.update(absent)
    for mesh, collections in homes:
        for collection in collections:
            collection.objects.link(mesh)


def record(one, folder, want):
    """Everything about one shot: what the camera sees, its stills and its guide. "facts" and "quick" stop earlier."""
    folder.mkdir(parents=True, exist_ok=True)
    facts = {
        "shot": one.shot,
        "start": one.start,
        "frames": one.frames,
        "lens": one.keys[0]["lens"],
        "size": FORMAT["size"],
    }
    facts |= {"camera": crew_words(one)}
    facts |= {"first": sees(one, 0), "middle": sees(one, one.frames // 2), "last": sees(one, one.frames - 1)}
    (folder / "sees.json").write_text(json.dumps(facts, indent=1))
    if want == "facts":
        return
    still(one, 0, folder / "first.png")
    if want == "quick":
        return
    still(one, one.frames - 1, folder / "last.png")
    guide(one, folder / "guide.mp4")


def play(filmed):
    """Move everybody and every camera, and write only the frames these cameras film."""
    ranges = [(0, 0), *((one.first, one.first + one.frames - 1) for one in filmed)]
    tracks = act_all(ranges, {one.follow[:2] for one in filmed if one.follow})
    for one in filmed:
        one.film(tracks)


def main():
    given = sys.argv[sys.argv.index("--") + 1 :]
    scene_file, out, *shots = [word for word in given if not word.startswith("--")]
    FORMAT["size"] = next((SHAPES[word[2:]] for word in given if word[2:] in SHAPES), FORMAT["size"])
    out, scene_file = pathlib.Path(out).resolve(), pathlib.Path(scene_file).resolve()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    bpy.context.scene.display_settings.display_device = "sRGB"
    sys.path.insert(0, str(scene_file.parent))  # so two scenes can share one set file
    os.chdir(scene_file.parent)  # so a scene names a clip or a recording by its path from the scene file
    runpy.run_path(str(scene_file))
    unknown = set(shots) - CAMERAS.keys()
    if unknown:
        raise SystemExit(f"The scene has no camera for {', '.join(sorted(unknown))}")
    filmed = [CAMERAS[shot] for shot in shots or CAMERAS]
    play(filmed)
    out.mkdir(parents=True, exist_ok=True)
    want = next((word[2:] for word in given if word in ("--facts", "--quick", "--map")), "all")
    if not shots and want != "facts":
        stage_map(out / f"map-{scene_file.stem}.png")
        print("stage: map", flush=True)
    if want in ("all", "quick"):
        for name in (name for name, actor in CAST.items() if isinstance(actor, Model)):
            side_view(CAST[name], out / f"side-{name}.png")
    for one in filmed if want != "map" else []:
        with taken_away(one.without):
            record(one, out / one.shot, want)
        print(f"stage: {one.shot} {one.frames} frames", flush=True)


if __name__ == "__main__":
    import stage

    stage.main()
