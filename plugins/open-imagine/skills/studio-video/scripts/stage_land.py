"""Ground, sea, hills and grass for a set outdoors. It runs inside Blender.

Plain strips are enough: from waves like these the video model made real water that rolls in, breaks and runs out on the
sand. The water has to move in the guide, or the sea stands still in the take.
"""

import itertools
import math
import random

import bmesh
from mathutils import Matrix, Vector, noise
from stage_body import joined, modelled, paint
from stage_people import Thing

OUT = 27.0  # metres from the beach at which a wave begins
WAVES = 4
ROLLS = 0.45  # metres a second


def steps(first, last, count):
    return [first + (last - first) * number / count for number in range(count + 1)]


def sheet(across, along, spot):
    """A grid of faces. `spot` turns a number of each side into a place."""
    shape = bmesh.new()
    rows = [[shape.verts.new(spot(one, other)) for one in across] for other in along]
    for near, far in itertools.pairwise(rows):
        for left in range(len(across) - 1):
            shape.faces.new((near[left], near[left + 1], far[left + 1], far[left])).smooth = True
    return modelled(shape)


def dressed(piece, color, **look):
    piece.data.materials.append(paint(color, **look))
    return piece


def ground(name, at, size, height=None, color="#c6a679", says="wide empty ground", **look):
    """Land around `at`, its middle. `height(x, y)` says how many metres it rises there, for a dune or a field. Without it
    the land is a little uneven. It knows its own `high(x, y)`, for everybody who stands or walks on it."""
    rises, middle = height or (lambda x, y: 0.03 * noise.noise((x * 1.7, y * 1.7, 4))), Vector((*at, 0)[:3])
    across, along = (steps(-side / 2, side / 2, min(220, max(8, round(side / 0.08)))) for side in size)
    made = sheet(across, along, lambda x, y: (x, y, rises(middle.x + x, middle.y + y)))
    land = Thing(name, dressed(made, color, **{"rough": 0.95} | look), middle, 0, says)
    land.high = lambda x, y: middle.z + rises(x, y)
    return land


def heap(name, at, radius, high, color="#d8bd8c", says="heap of loose sand", seed=1):
    """Sand, snow, leaves or rice that somebody poured out: dents, a crooked border and single grains around it. A smooth
    heap came back from the picture model as a round mat."""
    pick, grains = random.Random(seed), bmesh.new()

    def reach(turn):
        x, y = math.cos(turn), math.sin(turn)
        return radius * (1 + 0.24 * noise.noise((x * 1.3, y * 1.3, seed)) + 0.16 * noise.noise((x * 5, y * 5, seed)))

    def spot(turn, share):
        x, y = math.cos(turn) * share, math.sin(turn) * share
        lumps = 0.3 * noise.noise((x * 5, y * 5, seed)) + 0.17 * noise.noise((x * 14, y * 14, seed))
        rises = high * (1 - share**1.7 + lumps * (1 - share**4))
        return x * reach(turn), y * reach(turn), max(0.002, rises)

    body = sheet(steps(0, math.tau, 160), steps(0, 1, 40), spot)
    for _ in range(500):
        turn, wide = pick.uniform(0, math.tau), radius * pick.choice((0.004, 0.006, 0.009, 0.014))
        out = reach(turn) * (0.96 + abs(pick.gauss(0, 0.14)))
        place = Matrix.Translation((math.cos(turn) * out, math.sin(turn) * out, wide / 2))
        bmesh.ops.create_cube(grains, size=wide, matrix=place @ Matrix.Rotation(turn * 7, 4, "Z"))
    pieces = [dressed(body, color, rough=0.95), dressed(modelled(grains), color, rough=0.95)]
    return Thing(name, joined(pieces), at, 0, says)


def hills(name, at, size, color="#6d7d99", yaw=0, says="distant blue hills", seed=1):
    """A far line of hills or of a forest, flat and upright. `size` is how long and how high it is."""
    long, high = size

    def rises(x):
        ends = min(1.0, 5 * (0.5 - abs(x) / long))  # they fall to the ground at both ends
        return ends * (
            0.55 + 0.45 * noise.noise((6 * x / long, seed, 1)) + 0.08 * noise.noise((40 * x / long, seed, 5))
        )

    made = sheet(steps(-long / 2, long / 2, 160), (0, 1), lambda x, up: (x, 0, up * high * rises(x)))
    return Thing(name, dressed(made, color, glow=0.35), at, yaw, says)


def grass(name, at, size, high=0.45, tufts=80, on=None, color="#6f7a45", says="high grass", seed=1):
    """Tufts of long blades over a piece of land. `on` is the `ground` they grow from."""
    pick, shape, middle = random.Random(seed), bmesh.new(), Vector((*at, 0)[:3])
    for _ in range(tufts):
        x, y = (pick.uniform(-side / 2, side / 2) for side in size)
        foot = Vector((x, y, on.high(middle.x + x, middle.y + y) - middle.z if on else 0))
        for _ in range(26):
            _blade(shape, pick, foot, high)
    return Thing(name, dressed(modelled(shape), color), middle, 0, says)


def _blade(shape, pick, foot, high):
    """One blade that bends outward and ends in a point."""
    turn, lean, tall = pick.uniform(0, math.tau), pick.uniform(0.1, 0.6), high * pick.uniform(0.6, 1.2)
    root = foot + Vector((pick.uniform(-0.12, 0.12), pick.uniform(-0.12, 0.12), -0.03))
    out, side = Vector((math.cos(turn), math.sin(turn), 0)), Vector((-math.sin(turn), math.cos(turn), 0)) * 0.006
    middle, tip = root + out * lean * tall * 0.35 + Vector((0, 0, tall * 0.6)), root + out * lean * tall
    low = [shape.verts.new(place) for place in (root - side, root + side, middle + side, middle - side)]
    shape.faces.new(low)
    shape.faces.new((low[3], low[2], shape.verts.new(tip + Vector((0, 0, tall)))))


class Water(Thing):
    """A line of water that never rests. `path` gives its y, and how high it stands, for every second."""

    def __init__(self, name, mesh, path, says):
        self.path, self.share = path, 1.0
        super().__init__(name, mesh, (0, path(0)[0], 0), 0, says)

    def settle(self, seconds):
        self.place.y, self.share = self.path(seconds)

    def follow(self, seconds, frame):
        super().follow(seconds, frame)
        self.mesh.scale = (1, 1, self.share)
        for path in ("location", "scale") if frame is not None else ():
            self.mesh.keyframe_insert(path, frame=frame)


def _wave(wide, high, color, seed):
    """A wave that leans toward the beach, with white water over its top and in soft fingers down its front."""
    deep = 1.2 + 2.4 * high

    def tall(x):
        return high * (0.90 + 0.13 * noise.noise((x * 0.22, seed, 0.5)) + 0.04 * noise.noise((x * 0.9, seed, 2.5)))

    def body(share, x, over=0.0):
        lean = math.sin(max(0.02, min(0.98, share)) * math.pi) ** 1.5
        return x, (share - 0.5 - 0.35 * lean**2) * deep - over, tall(x) * lean + over

    def foam(down, x):
        reach = 0.21 + 0.13 * noise.noise((x * 0.30, seed + 4, 0.5)) + 0.05 * noise.noise((x * 1.6, seed + 6, 0.5))
        return body(0.60 - reach * down, x, 0.03 + 0.07 * high * (0.5 + noise.noise((x * 3.0, down * 7, seed))))

    along = steps(-wide / 2, wide / 2, 4 * round(wide))
    water = sheet(along, steps(0, 1, 14), lambda x, share: body(share, x))
    white = sheet(along, steps(1, 0, 10), lambda x, down: foam(down, x))
    return joined([dressed(water, color, rough=0.12), dressed(white, "#f4f8f8", glow=0.22)])


def _foam(wide, deep, seed):
    """A flat tongue of foam with a ragged edge toward the beach."""

    def spot(x, share):
        edge = 0.35 * noise.noise((x * 0.7, seed + share, 0.5)) + 0.08 * noise.noise((x * 1.9, seed + 7, 0.5))
        return x, edge + share * deep, 0.03 if share else 0.004

    return dressed(sheet(steps(-wide / 2, wide / 2, 4 * round(wide)), (0, 0.1, 1), spot), "#f4f7f5", rough=0.35)


def sea(name, shore=2.0, high=0.8, wide=80, wet="#8d7757", color="#3c7f8f", says="the open sea", seed=1):
    """Water from `shore`, a y, to the horizon behind it. The waves rise far out, roll in and end on the beach, for as long
    as the scene lasts. `high` is the height of a wave in metres: 0.1 makes a lake, 1.6 a storm. `wet` is the colour of
    the wet sand in front of the water, or None for a quay or rocks."""

    def rolls(number):
        def path(seconds):
            out = OUT * (1 - (number / WAVES + ROLLS * seconds / OUT) % 1.0)
            return shore + 1.2 + out, max(0.01, min(1.0, out / 7, (OUT - out) / 5))

        return path

    def washes(back, reach):
        return lambda seconds: (shore + back + reach * math.sin(0.9 * seconds + back), 1.0)

    def still(x, y):
        return x, y, 0.12 * high * min(1.0, y / 6) * noise.noise((x * 0.3, y * 0.6, seed))

    if wet:
        sand = sheet((-wide / 2, wide / 2), (-1.8, 2.0), lambda x, y: (x, y, 0.004))
        Thing(f"{name} sand", dressed(sand, wet, rough=0.12), (0, shore, 0), 0, "wet sand that mirrors the sky")
    flat = sheet(steps(-200, 200, 80), [190 * share**2 for share in steps(0, 1, 90)], still)
    water = Thing(name, dressed(flat, color, rough=0.15), (0, shore, 0), 0, says)
    for number in range(WAVES):
        Water(
            f"{name} wave {number}", _wave(wide, high, color, seed + number), rolls(number), "white waves that roll in"
        )
    for number, (back, reach) in enumerate(((1.6, 0.5), (0.1, 0.35))):
        Water(
            f"{name} foam {number}", _foam(wide, 1.2, seed + 5 * number), washes(back, reach), "white foam on the sand"
        )
    return water
