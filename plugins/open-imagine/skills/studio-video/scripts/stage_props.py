"""Furniture and small things for the set. It runs inside Blender.

A picture model keeps the shapes it gets: a table that is one box stays a box in the photo. These have legs, boards and
necks of bottles, so a wide view of a room looks lived in.
"""

import itertools
import math
import pathlib
import random
import subprocess

import bmesh
import bpy
from mathutils import noise
from stage_body import baked, ball, block, cone, joined, modelled, paint, rounded, tube
from stage_people import FPS, Thing

GLASS_COLORS = ("#2f4a34", "#5b3a1e", "#7d8f86", "#8a2f22", "#c9c2ae")
JAR_COLORS = ("#8a2f22", "#c79a3a", "#4c3a2a", "#d8d3c4", "#5d7a4a")
PAPER_COLORS = ("#b89a6b", "#8c4a3a", "#3f5a78", "#d9cfae", "#4f6a4a", "#c9a23a")


def painted(piece, color, **look):
    piece.data.materials.append(paint(color, **look))
    return piece


def upright(radius, top, low, high):
    """A round piece from one height to another."""
    piece = cone(radius, top, high - low, 20)
    piece.location = (0, 0, (low + high) / 2)
    return piece


def legs(across, deep, high, thick, spread=0.0):
    """Four legs under a seat or a table. `spread` moves the feet outward."""
    corners = [(x, y) for x in (-across, across) for y in (-deep, deep)]
    return [tube((x * (1 + spread), y * (1 + spread), 0), (x, y, high), thick * 0.85, thick) for x, y in corners]


def table(name, at, size=(0.8, 0.8, 0.74), color="#8a6a48", yaw=0, says="wooden table"):
    """A top, a frame under it and four legs."""
    long, deep, high = size
    pieces = [
        block((0, 0, high - 0.015), (long, deep, 0.03)),
        block((0, 0, high - 0.07), (long - 0.08, deep - 0.08, 0.08)),
    ]
    pieces += legs(long / 2 - 0.06, deep / 2 - 0.06, high - 0.03, 0.025)
    return Thing(name, joined([painted(piece, color) for piece in pieces]), at, yaw, says)


def stool(name, at, height=0.45, color="#a9683a", says="wooden stool"):
    """A round seat on four legs with a ring between them."""
    pieces = [upright(0.165, 0.165, height - 0.035, height), *legs(0.095, 0.095, height - 0.03, 0.016, spread=0.45)]
    ring = [(0.125, -0.125), (0.125, 0.125), (-0.125, 0.125), (-0.125, -0.125)]
    pieces += [
        tube((*one, height * 0.35), (*other, height * 0.35), 0.009, 0.009)
        for one, other in zip(ring, ring[1:] + ring[:1], strict=True)
    ]
    return Thing(name, joined([painted(piece, color) for piece in pieces]), at, 0, says)


def chair(name, at, face=0, color="#8a6a48", says="wooden chair"):
    """Its front looks the way that `face` says, like a person who sits on it."""
    pieces = [block((0, 0, 0.44), (0.42, 0.42, 0.035)), *legs(0.17, 0.17, 0.43, 0.018, spread=0.12)]
    pieces += [tube((x, 0.18, 0.44), (x, 0.24, 0.88), 0.017, 0.014) for x in (-0.17, 0.17)]
    pieces += [block((0, 0.205 + 0.13 * share, 0.44 + share * 0.44), (0.34, 0.018, 0.055)) for share in (0.5, 0.92)]
    return Thing(name, joined([painted(piece, color) for piece in pieces]), at, face, says)


def cushion(place, size):
    return baked(rounded(joined([block(place, size)]), min(0.06, min(size) * 0.4)))


def sofa(name, at, face=0, wide=2.1, color="#4f6a5e", says="old sofa with soft cushions"):
    """Single cushions between two arms. Its front looks the way that `face` says."""
    seats = max(1, round((wide - 0.4) / 0.62))
    each = (wide - 0.4) / seats
    middles = [(number - (seats - 1) / 2) * each for number in range(seats)]
    pieces = [cushion((0, 0, 0.20), (wide, 0.84, 0.16)), cushion((0, 0.33, 0.50), (wide, 0.20, 0.64))]
    pieces += [cushion((side * (wide / 2 - 0.10), 0, 0.36), (0.20, 0.84, 0.48)) for side in (-1, 1)]
    pieces += [cushion((x, -0.07, 0.355), (each - 0.02, 0.66, 0.15)) for x in middles]
    pieces += [cushion((x, 0.19, 0.62), (each - 0.02, 0.18, 0.42)) for x in middles]
    painted_legs = [painted(leg, "#2c2018") for leg in legs(wide / 2 - 0.12, 0.34, 0.14, 0.025)]
    return Thing(
        name, joined([*[painted(piece, color, rough=0.95) for piece in pieces], *painted_legs]), at, face, says
    )


def lettering(text, high, wide):
    """Words as a flat upright piece that looks at the first camera, around the origin and no wider than `wide`."""
    bpy.ops.object.text_add()
    made = bpy.context.object
    made.data.body, made.data.size, made.data.extrude = text, high, 0.004
    made.data.align_x = made.data.align_y = "CENTER"
    bpy.ops.object.convert(target="MESH")
    made = bpy.context.object
    share = min(1.0, wide / made.dimensions.x)
    made.scale, made.rotation_euler = (share, share, 1), (math.pi / 2, 0, 0)
    return made


def sign(name, at, size, text, color="#b3261e", panel="#fbe9c6", glow=0.9, yaw=0, says=""):
    """A lit panel with real letters on its front. A photo keeps them when they are large in the frame: one word or a few
    characters. An empty panel looks like a mistake."""
    wide, deep, high = size
    letters = lettering(text, high * 0.72, wide * 0.88)
    letters.location = (0, -deep / 2 - 0.004, high / 2)
    pieces = [painted(block((0, 0, high / 2), size), panel, glow=glow), painted(letters, color)]
    return Thing(name, joined(pieces), at, yaw, says or f'glowing sign with the letters "{text}"')


def bottle(pick):
    color, tall = pick.choice(GLASS_COLORS), pick.uniform(0.15, 0.2)
    return [
        painted(upright(0.034, 0.034, 0, tall), color, rough=0.15),
        painted(upright(0.034, 0.013, tall, tall + 0.045), color, rough=0.15),
        painted(upright(0.013, 0.013, tall + 0.045, tall + 0.09), color, rough=0.15),
        painted(upright(0.0355, 0.0355, tall * 0.3, tall * 0.75), "#e4dcc4"),
    ]


def jar(pick):
    tall = pick.uniform(0.09, 0.14)
    return [
        painted(upright(0.048, 0.048, 0, tall), pick.choice(JAR_COLORS), rough=0.25),
        painted(upright(0.05, 0.05, tall, tall + 0.018), pick.choice(("#b8bcc0", "#8a2f22", "#d8d3c4")), metal=0.4),
    ]


def bowl(pick):
    return [
        painted(upright(0.042, 0.078, 0.018 * step, 0.018 * step + 0.062), "#f0ece2", rough=0.3)
        for step in range(pick.randint(1, 5))
    ]


def cup(pick):
    return [painted(upright(0.03, 0.037, 0, 0.085), pick.choice(("#e9e4d8", "#7d9aa8", "#c9a27a")), rough=0.3)]


def box_of_goods(pick):
    size = (pick.uniform(0.08, 0.14), pick.uniform(0.07, 0.11), pick.uniform(0.08, 0.2))
    return [painted(block((0, 0, size[2] / 2), size), pick.choice(PAPER_COLORS))]


def books(pick):
    pieces, along = [], -0.05
    while along < 0.05:
        wide, high = pick.uniform(0.018, 0.035), pick.uniform(0.18, 0.25)
        pieces.append(painted(block((along + wide / 2, 0, high / 2), (wide, 0.15, high)), pick.choice(PAPER_COLORS)))
        along += wide
    return pieces


def plant(pick):
    leaves = []
    for number in range(9):
        turn, high = number * 2.4, 0.13 + 0.012 * number
        leaf = ball((0.045 * math.cos(turn), 0.045 * math.sin(turn), high), (0.022, 0.05, 0.012), 12)
        leaf.rotation_euler = (0.5, 0, turn)
        leaves.append(painted(leaf, pick.choice(("#3f6a3a", "#56843f", "#2f5232"))))
    return [painted(upright(0.045, 0.06, 0, 0.1), "#a9623f"), *leaves]


SMALL = {
    "bottles": bottle,
    "jars": jar,
    "bowls": bowl,
    "cups": cup,
    "boxes": box_of_goods,
    "books": books,
    "plants": plant,
}


def clutter(name, at, size, things="bottles jars bowls", count=8, yaw=0, says="", seed=1):
    """Small things in a row on a counter or a shelf. `at` is the middle of that place, `size` its length and depth.
    Another `seed` gives another row."""
    unknown = [kind for kind in things.split() if kind not in SMALL]
    if unknown:
        raise SystemExit(f"clutter knows no {', '.join(unknown)}. Use: {', '.join(SMALL)}")
    pick, (long, deep) = random.Random(f"{name}{seed}"), size
    step, pieces = (long - 0.12) / max(1, count - 1), []
    for number in range(count):
        kind = pick.choice(things.split())
        place = (-(long - 0.12) / 2 + number * step, pick.uniform(-0.5, 0.5) * max(0, deep - 0.17))
        for piece in SMALL[kind](pick):
            piece.location = (piece.location.x + place[0], piece.location.y + place[1], piece.location.z)
            pieces.append(piece)
    return Thing(name, joined(pieces), at, yaw, says or things.replace(" ", ", "))


# ---- what hangs on a wall


OUTSIDE = {  # sky, its glow, the houses in front of it, their lit windows
    "night": ("#2c4a78", 0.42, ("#141b29", "#192234", "#121824"), ("#ffcf87", "#ffe2b0", "#cfe6dc")),
    "day": ("#c3d6e4", 0.7, ("#b3a999", "#a39d92", "#c2b5a0"), ()),
}
SEEN_OUTSIDE = {
    "night": "window with dark houses and a few lit windows outside",
    "day": "window with pale houses in daylight outside",
}


def _houses(size, colors, lit, pick):
    """A row of plain house shapes, each with a few windows where somebody is at home."""
    (wide, high), pieces, along = size, [], -size[0] / 2
    while along < wide / 2 - 0.01:
        broad, tall = min(wide * pick.uniform(0.14, 0.28), wide / 2 - along), high * pick.uniform(0.35, 0.75)
        pieces.append(painted(block((along + broad / 2, 0.012, tall / 2), (broad, 0.004, tall)), pick.choice(colors)))
        for floor in range(int((tall - 0.12) / 0.13) if lit else 0):
            if pick.random() < 0.45:
                place = (along + broad * pick.choice((0.3, 0.68)), 0.008, tall - 0.1 - 0.13 * floor)
                pieces.append(painted(block(place, (0.045, 0.004, 0.055)), pick.choice(lit), glow=0.9))
        along += broad
    return pieces


def window(name, at, size=(1.3, 1.25), outside="night", frame="#6b6256", yaw=0, says="", seed=1):
    """A window with its view, flat on the wall, so the wall needs no hole. `outside` is night or day. A bright empty pane
    behind somebody draws the eye away from the face, so there are houses in it."""
    if outside not in OUTSIDE:
        raise SystemExit(f"window knows no {outside} outside. Use: {', '.join(OUTSIDE)}")
    (wide, high), (color, glow, houses, lit) = size, OUTSIDE[outside]
    pieces = [painted(block((0, 0.016, high / 2), (wide, 0.004, high)), color, glow=glow)]
    pieces += _houses(size, houses, lit, random.Random(f"{name}{seed}"))
    bars = [((0, high * share), (wide + 0.1, 0.05)) for share in (0, 1)]
    bars += [((side * wide / 2, high / 2), (0.05, high)) for side in (-1, 1)]
    bars += [((0, high / 2), (0.035, high)), ((0, high * 0.64), (wide, 0.03))]
    pieces += [painted(block((x, -0.01, z), (broad, 0.05, tall)), frame) for (x, z), (broad, tall) in bars]
    return Thing(name, joined(pieces), at, yaw, says or SEEN_OUTSIDE[outside])


def curtain(name, at, size=(0.6, 2.0), color="#b9ab8d", yaw=0, says="long curtain"):
    """A cloth that hangs in soft folds. Two of them make a window."""
    (wide, high), cloth, rows, steps = size, bmesh.new(), [], 160
    for number in range(steps + 1):
        x = wide * (number / steps - 0.5)
        fold = 0.024 * math.sin(x * 62) + 0.012 * noise.noise((x * 9, wide, 1))
        rows.append((cloth.verts.new((x, fold, 0)), cloth.verts.new((x, fold * 0.55, high))))
    for (low, top), (next_low, next_top) in itertools.pairwise(rows):
        cloth.faces.new((low, next_low, next_top, top))
    made = painted(modelled(cloth), color, rough=0.95)
    for face in made.data.polygons:
        face.use_smooth = True
    return Thing(name, made, at, yaw, says)


def picture(name, at, size=(0.4, 0.3), frame="#33251b", yaw=0, says="framed picture on the wall", seed=1, photo=None):
    """A frame, a white border and a small landscape. An empty frame looks like a hole. With `photo` a real picture hangs
    there: flat stand-ins for people in a frame came back as bottles."""
    if photo:
        return screen(name, at, size, photo, glow=0, frame=frame, yaw=yaw, says=says)
    (wide, high), pick = size, random.Random(f"{name}{seed}")
    inner, border = wide - 0.05, high - 0.05
    pieces = [
        painted(block((0, 0, high / 2), (wide, 0.022, high)), frame),
        painted(block((0, -0.012, high / 2), (inner, 0.004, border)), "#cfc8b8"),
        painted(block((0, -0.015, high / 2), (inner * 0.8, 0.004, border * 0.78)), pick.choice(("#8d9a96", "#b9a688"))),
    ]
    land = border * pick.uniform(0.25, 0.4)
    ground = block((0, -0.018, high / 2 - border * 0.39 + land / 2), (inner * 0.8, 0.004, land))
    pieces.append(painted(ground, pick.choice(("#4f5b4c", "#6a5a48", "#3f4f5c"))))
    return Thing(name, joined(pieces), at, yaw, says)


# ---- a film inside the film


SCREENS = []  # the guide shows pictures only when it knows that there is one
CLIPS = (".mp4", ".mov", ".webm", ".m4v")


def at_stage_speed(clip):
    """The clip with as many frames in a second as the stage. Blender counts frames, so a phone clip would play too slowly."""
    made = pathlib.Path(bpy.app.tempdir) / f"{len(SCREENS)}-{clip.stem}.mp4"
    changed = ["-an", "-vf", f"fps={FPS},scale='min(960,iw)':-2", "-crf", "14", "-pix_fmt", "yuv420p"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), *changed, str(made)], check=True)
    return made


def showing(clip, start, offset, glow):
    """A surface with a picture on it, or with a clip whose second `offset` plays at second `start` of the scene."""
    material = paint("#000000" if glow else "#ffffff", rough=0.4, glow=glow)
    nodes, links, moves = material.node_tree.nodes, material.node_tree.links, clip.suffix.lower() in CLIPS
    picture = nodes.new("ShaderNodeTexImage")
    picture.image = bpy.data.images.load(str(at_stage_speed(clip) if moves else clip))
    if moves:
        plays = picture.image_user
        plays.frame_duration = picture.image.frame_duration
        plays.frame_start = round(start * FPS) - round(offset * FPS)
        plays.use_auto_refresh = plays.use_cyclic = True
    links.new(picture.outputs["Color"], nodes["Principled BSDF"].inputs["Emission Color" if glow else "Base Color"])
    nodes.active = picture  # the guide draws the active picture of a surface
    return material


def screen(name, at, size, clip, start=0.0, offset=0.0, glow=1.0, frame="#15161a", yaw=0, says=""):
    """A television, a phone, a film on a wall. It shows a picture, or a clip that begins again after its end.
    `frame=None` is light on a wall, without a border. `glow=0` is a printed picture."""
    clip, (wide, high) = pathlib.Path(clip), size
    if not clip.is_file():
        raise SystemExit(f"{name} has nothing to show: there is no {clip}")
    pane = bmesh.new()
    pane.faces.new(
        [pane.verts.new((wide * x, -0.002, high * z)) for x, z in ((-0.5, 0), (0.5, 0), (0.5, 1), (-0.5, 1))]
    )
    front = modelled(pane)
    front.data.materials.append(showing(clip, start, offset, glow))
    body = [painted(block((0, 0.017, high / 2), (wide + 0.03, 0.03, high + 0.03)), frame)] if frame else []
    made = joined([front, *body])
    flat = made.data.uv_layers.new(name="picture")
    for loop in made.data.loops:
        corner = made.data.vertices[loop.vertex_index].co
        flat.data[loop.index].uv = corner.x / wide + 0.5, corner.z / high
    SCREENS.append(name)
    return Thing(name, made, at, yaw, says)


# ---- what stands far behind


WARM = ("#ffb765", "#ffc984", "#ffd9a0", "#ff9d52")
CITY = [  # middle and spread as shares of the width and the height, share of the count, colours, size
    ((-0.36, 0.33), (0.10, 0.16), 0.22, WARM, 1.0),
    ((-0.22, 0.47), (0.004, 0.20), 0.11, ("#e8404f",), 0.86),
    ((-0.15, 0.20), (0.03, 0.006), 0.05, ("#fff3dc",), 1.15),
    ((-0.07, 0.42), (0.09, 0.14), 0.14, WARM, 0.93),
    ((0.14, 0.31), (0.09, 0.16), 0.20, WARM, 1.0),
    ((0.24, 0.18), (0.02, 0.006), 0.05, ("#e8404f",), 0.8),
    ((0.31, 0.45), (0.004, 0.20), 0.11, ("#5b8fe0",), 0.86),
    ((0.39, 0.35), (0.09, 0.16), 0.12, WARM, 1.0),
]


def lights(name, at, size=(9, 3.2), count=70, yaw=0, says="soft circles of city light, far out of focus", seed=1):
    """A city at night far out of focus: shop windows, two signs, head lamps and tail lamps as soft circles. Put a dark wall
    behind it and the street in front. None is green, or people would look at a traffic light."""
    (wide, high), pick, pieces = size, random.Random(f"{name}{seed}"), []
    many = [round(count * share) for *_, share, _, _ in CITY]
    many[0] += count - sum(many)
    for group, ((x, z), (across, up), _, colors, share) in enumerate(CITY):
        for _ in range(many[group]):
            radius = 0.036 * high * share * pick.uniform(0.7, 1.25)
            place = [(x + pick.uniform(-across, across)) * wide, (z + pick.uniform(-up, up)) * high]
            disc = cone(radius, radius, 0.004, 28)
            disc.rotation_euler, disc.location = (math.pi / 2, 0, 0), (place[0], -0.012 * len(pieces), place[1])
            pieces.append(painted(disc, pick.choice(colors), glow=pick.uniform(0.12, 0.5)))
    return Thing(name, joined(pieces), at, yaw, says)
