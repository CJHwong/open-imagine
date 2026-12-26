"""A small old home kitchen in the morning: tiled walls, a stove, a window with daylight from the left, a table for two.

x goes from -2.1 to 2.1, y from -2.3 (camera side, open) to 2.0. Somebody who cooks stands at (0.35, 1.05) and faces the
STOVE, or turns around to the TABLE at (-0.5, -0.4). Two people sit at (-1.05, -0.4) and (0.05, -0.4). To try it:

LIN = person("LIN", at=(0.35, 1.05), face=180).look(-1, "POT").reach(-1, -0.5, "R", (0.28, 1.62, 1.2))
BO = person("BO", at=(-1.05, -0.4), face=90).sit(-1, -0.5, "chair left", face=90).look(-1, ("LIN", "head"))
camera("WHOLE", at=(1.7, -2.6, 1.45), aim=(-0.35, 0.8, 0.95), lens=25)
camera("TABLE", at=(0.9, -1.9, 1.25), aim=(-0.8, 0.2, 0.95), lens=34)

In the plan:

{"is": "the small kitchen of an old flat",
"light": "Morning. Soft warm daylight from the window at the left, clear shadows",
"wear": "the wall tiles have chipped corners and yellow joints, there are grease spots behind the stove, the
cupboard doors are worn at their edges, dish cloths hang on a rail, paper notes hang on the fridge, the kettle has a
dent, crumbs lie on the table"}
"""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    arc,
    box,
    chair,
    clutter,
    cylinder,
    lamp,
    picture,
    room,
    sky,
    sphere,
    table,
    window,
)

TILE, WOOD, FRONT = "#dfe3d2", "#9a6b41", "#7f9a8c"
sky("#cfdcea", 0.5)
room(
    (4.2, 4.3),
    2.6,
    wall=TILE,
    walls={"tiles": 0.12, "rough": 0.3},
    floors={"tiles": 0.3, "rough": 0.35},
    floor="#a86f4e",
    leave=("front",),
    skirting="#8d5a3c",
)
for number in range(6):
    x = -1.75 + number * 0.7
    box(f"cupboard {number}", (x, 1.82), (0.68, 0.6, 0.86), FRONT, round_edges=0.01, says="old green kitchen cupboards")
    box(f"cupboard gap {number}", (x + 0.345, 1.515, 0.06), (0.012, 0.01, 0.76), "#3c4a43")
    sphere(f"knob {number}", (x + 0.24, 1.50, 0.66), 0.018, "#d9c48a", metal=0.8, rough=0.3)
box("worktop", (0, 1.80, 0.86), (4.2, 0.66, 0.04), "#c7b79a", rough=0.35, says="a stone worktop")
for number in range(3):
    x = 0.55 + number * 0.55
    box(
        f"wall cupboard {number}",
        (x, 1.93, 1.62),
        (0.53, 0.34, 0.66),
        FRONT,
        round_edges=0.01,
        says="old green kitchen cupboards",
    )
    sphere(f"wall knob {number}", (x - 0.18, 1.75, 1.72), 0.016, "#d9c48a", metal=0.8, rough=0.3)
box("STOVE", (0.35, 1.78, 0.90), (0.58, 0.5, 0.05), "#2a2d30", rough=0.3, metal=0.5, says="a gas stove")
for x in (0.21, 0.49):
    cylinder(f"burner {x}", (x, 1.76, 0.95), 0.085, 0.02, "#15171a", metal=0.5)
cylinder("POT", (0.21, 1.76, 0.97), 0.13, 0.17, "#c7cbce", metal=0.8, rough=0.25, says="a steaming steel pot")
cylinder("kettle", (0.49, 1.76, 0.97), 0.10, 0.13, "#b5382c", top=0.06, rough=0.3, says="a red kettle")
clutter("spices", (1.35, 1.96, 0.90), (1.2, 0.2), "bottles jars cups", count=9, says="oil bottles, spice jars and cups")
clutter("dishes", (-0.55, 1.88, 0.90), (0.6, 0.3), "bowls cups", count=4, says="a stack of bowls beside the sink")
box("sink", (-1.25, 1.78, 0.885), (0.55, 0.42, 0.02), "#aeb4b7", metal=0.8, rough=0.25, says="a steel sink")
arc("tap", (-1.25, 1.98, 0.90), 0.03, 0.22, "#d5dadd", sweep=350, metal=0.9, rough=0.2)
window("window", (-1.25, 1.985, 1.15), (0.95, 0.95), outside="day", says="a window with morning light")
for number, x in enumerate((-0.35, -0.22, -0.08, 0.06)):
    cylinder(
        f"ladle {number}",
        (x, 2.10, 1.42 + 0.03 * (number % 2)),
        0.012,
        0.30,
        "#b9bdc0",
        metal=0.9,
        rough=0.25,
        says="ladles that hang on the wall",
    )
box(
    "fridge",
    (1.78, 0.75),
    (0.62, 0.64, 1.62),
    "#e8e4d6",
    round_edges=0.05,
    rough=0.35,
    says="an old cream white fridge with magnets",
)
box("fridge gap", (1.465, 0.75, 1.05), (0.01, 0.62, 0.012), "#7d7a70")
for number, (y, high, color) in enumerate(((0.60, 1.35, "#c8453a"), (0.82, 1.42, "#3f7fae"), (0.74, 1.22, "#e0b23c"))):
    box(f"magnet {number}", (1.462, y, high), (0.012, 0.09, 0.07), color)
TABLE = table("TABLE", (-0.5, -0.4), (0.95, 0.75, 0.74), color=WOOD, says="a small wooden kitchen table")
chair("chair left", (-1.12, -0.4), face=90), chair("chair right", (0.12, -0.4), face=270)
clutter("breakfast", (-0.5, -0.32, 0.74), (0.6, 0.35), "bowls cups jars", count=5, says="bowls, cups and a jar of jam")
picture("calendar", (-2.08, -0.2, 1.4), (0.3, 0.4), yaw=90, says="a calendar on the wall")

lamp("sun", (-6, 5, 5), aim=(0, 0, 0.6), power=2.2, color="#ffe3bd")
lamp("area", (-1.25, 1.75, 1.75), aim=(-0.3, -0.4, 0.7), power=70, color="#fff0d8", size=0.9)
lamp("area", (0.6, -1.8, 2.5), aim=(0, 1.0, 0.8), power=30, color="#dbe7f5", size=2.0)
