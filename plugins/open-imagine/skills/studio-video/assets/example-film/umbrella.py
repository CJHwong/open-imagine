"""The example scene: two people, one umbrella, one minute of a rainy evening. Keep the pattern, change everything else.

Metres, seconds, and hex colours. The street is y < 0, the shop is y > 0, the ground is z = 0. Everybody moves once, on
one clock, and every camera films that same movement. Give crowds their own hair and clothes: whoever looks like the
lead in 3D looks like the lead in the film."""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    box,
    camera,
    clutter,
    cylinder,
    glass,
    lamp,
    person,
    prop,
    sign,
    sky,
    sphere,
    stool,
)

sky("#26344a", 0.35, horizon="#54688a")

# The place: only what a camera sees. `says` is what a viewer would call the thing; the picture is told these words.
box("floor", (0, 1.5, -0.1), (5, 5, 0.1), "#7d6a55", boards=0.14, says="worn wooden floor")
box(
    "pavement",
    (0, -2.5, -0.1),
    (12, 3, 0.1),
    "#4a4d52",
    rough=0.35,
    tiles=0.3,
    says="wet pavement that mirrors the light",
)
box("back wall", (0, 4.05), (5, 0.1, 2.8), "#54707a", says="blue plaster wall")
box("left wall", (-2.55, 1.5), (0.1, 5, 2.8), "#54707a", says="blue plaster wall")
box("right wall", (2.55, 1.5), (0.1, 5, 2.8), "#54707a", says="blue plaster wall")
box("ceiling", (0, 1.5, 2.8), (5.2, 5, 0.1), "#3c4a50")
cylinder("lamp", (-0.8, 2.4, 1.75), 0.20, 0.16, "#e9c27a", top=0.06, glow=2.5, says="hanging lamp with a warm bulb")
cylinder("lamp cord", (-0.8, 2.4, 1.9), 0.008, 0.9, "#1c1c1c")
glass("window", (-1.45, -0.95), (2.1, 0.06, 2.5), says="shop window")
glass("DOOR", (1.95, -0.95), (1.0, 0.06, 2.5), says="open glass door")
sign("SIGN", (0.2, -1.1, 2.50), (2.0, 0.1, 0.36), "收音機修理", says='lit shop sign with the letters "收音機修理"')
for side in (-1, 1):
    box(f"facade {side}", (side * 5.1, -0.9), (5.0, 0.2, 5), "#5a5f63", bricks=0.24, says="old brick facade")
box("facade above", (0, -0.9, 2.7), (5.2, 0.2, 2.3), "#5a5f63", bricks=0.24, says="old brick facade")
lamp("point", (-0.8, 2.3, 1.65), power=90, color="#ffc27a")
lamp("area", (0.4, 0.6, 2.6), aim=(0.4, 0, 0.8), power=45, color="#ffd9a0", size=2)
lamp("area", (-5, -6, 6), aim=(0, -1, 0), power=200, color="#5c86c9", size=4)

# What makes a wide shot look like a real shop, and not like a doll's house: legs, drawers, small things in rows.
box("BENCH", (-0.9, 2.6, 0.84), (1.9, 0.7, 0.08), "#96683f", boards=0.12, says="old wooden workbench")
for side in (-1.72, -0.08):
    box(f"drawers {side}", (side, 2.6), (0.24, 0.62, 0.84), "#7c5433")
    for number in range(4):
        box(f"drawer {side} {number}", (side, 2.28, 0.06 + number * 0.19), (0.2, 0.02, 0.16), "#8d623c")
clutter("tools", (-1.55, 2.8, 0.92), (0.5, 0.2), "jars boxes cups", count=4, says="jars of small screws")
for high in (1.5, 2.0):
    box(f"shelf {high}", (-0.9, 3.9, high), (2.4, 0.26, 0.04), "#96683f", says="shelves full of old radios")


def radio(name, at, color):
    """The parts that make a box a radio: a dark loudspeaker, a lit dial and two knobs. Write such a thing once and call it."""
    parts = [
        box("case", (0, 0), (0.36, 0.18, 0.23), color, round_edges=0.03),
        cylinder("speaker", (-0.08, -0.09, 0.04), 0.075, 0.02, "#2b2420", lies=True),
        box("dial", (0.09, -0.09, 0.12), (0.12, 0.012, 0.06), "#f0c777", glow=0.8),
        *[sphere(f"knob {x}", (x, -0.095, 0.05), 0.016, "#d8cfae") for x in (0.05, 0.13)],
    ]
    return prop(name, at, parts)


COLORS = ("#c9a15a", "#7e9b8c", "#b5563f", "#d6cbb2", "#6a4a32")
for number in range(10):
    radio(f"radio {number}", (-1.8 + number % 5 * 0.46, 3.88, 1.54 + number // 5 * 0.5), COLORS[number * 3 % 5])
stool("stool", (0.5, 2.7))
clutter("umbrella corner", (2.2, 3.6), (0.5, 0.4), "boxes books", count=3, says="old boxes")
clutter("plants", (-2.2, -1.25), (0.9, 0.3), "plants", count=3, says="potted plants at the door")
cylinder("clock", (2.46, 1.7, 1.9), 0.16, 0.04, "#e9e4d8", lies=True, yaw=90, says="round clock on the wall")
box("poster", (2.49, 0.9, 1.45), (0.01, 0.42, 0.6), "#c9a15a", says="old poster")
box("street", (0, -6.5, -0.15), (18, 5, 0.1), "#22262b", rough=0.35, says="dark wet street")
box("houses", (0, -9), (18, 0.3, 7), "#3a4048", bricks=0.4, says="dark houses on the other side of the street")
for number, x in enumerate((-5.2, -2.3, 0.3, 2.6, 5.4)):
    box(
        f"far shutter {number}",
        (x, -8.82),
        (1.7, 0.06, 2.2),
        ("#4b5a55", "#5a4a40")[number % 2],
        boards=0.1,
        says="closed shutters",
    )
    box(f"far curtain {number}", (x, -8.83, 3.3), (0.8, 0.02, 1.0), "#7d5f38", glow=0.35 * (number % 2))
    glass(f"far window {number}", (x, -8.80, 3.25), (0.9, 0.05, 1.1), says="windows with curtains")

LIN = person(
    "LIN",
    at=(-0.8, 3.2),
    face=0,
    height=1.58,
    top="#d8d0bd",
    bottom="#39404d",
    hair="#8f8d8a",
    apron="#7a5a3c",
    wears={"glasses": "#222222"},
)
BO = person("BO", at=(0.95, 0.4), face=0, height=1.76, top="#2f6f8f", bottom="#26282e", hair="#191512", build=1.2)
UMBRELLA = prop(
    "UMBRELLA",
    (-0.2, 2.62, 0.96),
    [
        cylinder("cloth", (0, 0, -0.14), 0.036, 0.50, "#c8372d", top=0.010),
        cylinder("folds", (0, 0, -0.20), 0.014, 0.06, "#a82c24", top=0.036),
        cylinder("tip", (0, 0, 0.36), 0.006, 0.05, "#c9c2ae"),
        cylinder("stick", (0, 0, -0.30), 0.008, 0.12, "#8a5a34"),
        cylinder("handle", (0, 0.025, -0.33), 0.014, 0.09, "#8a5a34", lies=True),
        cylinder("hook", (0, 0.06, -0.33), 0.014, 0.06, "#8a5a34"),
    ],
    lies=True,
    says="red folded umbrella",
)

# He stops at the door because of the rain. She sees it, takes the umbrella and brings it to him.
BO.look(0, (0.6, -5, 2.2)).turn(6.4, 7.2, (0.1, 0.75)).look(6.2, ("LIN", "head"))
LIN.look(-1, (-0.75, 2.55, 0.95)).lean(-1, -0.5, 14).reach(-1, -0.5, "R", (-0.9, 2.65, 0.98)).reach(
    -1, -0.5, "L", (-0.6, 2.65, 0.98)
)
LIN.look(1.6, ("BO", "head")).lean(1.6, 2.2, 3).rest(3.0, 3.5, "L")
LIN.look(3.0, "UMBRELLA").reach(3.0, 3.6, "R", "UMBRELLA")
UMBRELLA.held(3.7, 8.6, "LIN", "R")
LIN.reach(3.8, 4.4, "R", {"front": 0.28, "up": 0.95, "side": 0.12}).look(4.0, ("BO", "head"))
LIN.walk(4.0, 5.0, (0.5, 3.3)).walk(5.0, 6.4, (0.35, 0.9), face=(0.95, 0.3))
LIN.reach(6.6, 7.3, "R", (0.72, 0.62, 1.10)).rest(8.8, 9.4, "R")
BO.reach(7.6, 8.4, "R", (0.72, 0.62, 1.10)).look(7.4, "UMBRELLA").look(9.2, ("LIN", "head"))
UMBRELLA.held(8.6, 30, "BO", "R")
BO.lean(9.4, 10.0, 16).lean(10.4, 11.0, 0)

# One movement, several cameras. Shots with neighbouring times cut together, because everybody stands where they stood.
camera("A1", at=(1.3, -5.9, 1.25), aim=(0.1, 0.4, 1.52), lens=30, start=0.4, seconds=3.4, to=(1.1, -5.2, 1.25))
camera("A2", at=(-0.35, 1.35, 1.35), aim=(0, 0, -0.08), lens=52, start=1.2, seconds=3.0, follow=("LIN", "head", 0.8))
camera("A4", at=(-0.95, -0.6, 1.35), aim=(0.6, 0.65, 1.28), lens=32, start=6.4, seconds=4.0)
camera("A5", at=(0.35, 1.85, 1.5), aim=(0, 0, -0.08), lens=58, start=8.8, seconds=3.0, follow=("BO", "head", 0.8))
