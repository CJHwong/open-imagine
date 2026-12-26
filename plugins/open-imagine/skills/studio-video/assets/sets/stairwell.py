"""The stairwell of an old block of flats. The landing with the front DOOR is at z = 0, ten steps go down to the right.

Step n (1 to 10) is at x = n * 0.28 - 0.14 and z = -n * 0.17. For an evening put `glow` of the tube to 0 and a warm lamp at
the street door below. To try it:

LIN = person("LIN", at=(-0.5, 0), face=90).walk(0.5, 4, (1.6, 0, -1.02)).look(-1, (3, 0, -1.2))
camera("UP THE STAIRS", at=(4.6, -0.1, -0.75), aim=(0.4, 0.05, 0.3), lens=26)
camera("LANDING", at=(1.7, -0.55, 1.2), aim=(-0.9, 0.2, 0.75), lens=24)

In the plan:

{"is": "the stairwell of an old block of flats",
"light": "Night. A greenish white tube on the landing, a little warm light from below",
"wear": "old paint flakes off the green walls, long scratches and dark hand marks run along them, the edges of the
steps are chipped and worn round, dust and dry leaves lie in the corners, old notices are glued beside the door"}
"""

from itertools import pairwise

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    Thing,
    box,
    clutter,
    cylinder,
    joined,
    lamp,
    paint,
    prop,
    sky,
    tube,
)

STEPS, DEEP, HIGH = 10, 0.28, 0.17
LOW, END = -STEPS * HIGH, (STEPS - 1) * DEEP
STONE, GREEN, WHITE = "#9d968a", "#5f8f7b", "#cdd3c8"
sky("#16202c", 0.12)
box("landing", (-1.6, 0, -0.17), (3.2, 1.3, 0.17), STONE, rough=0.3, says="worn terrazzo landing")
box("landing block", (-1.6, 0, LOW - 0.1), (3.2, 1.28, -LOW - 0.07), GREEN)
box(
    "lower landing",
    (END + 1.3, 0, LOW - 0.1),
    (2.6, 1.3, 0.1),
    STONE,
    rough=0.3,
    says="floor at the foot of the stairs",
)
for step in range(1, STEPS):
    box(
        f"step {step}",
        (step * DEEP - DEEP / 2, 0, -step * HIGH - 0.20),
        (DEEP, 1.3, 0.20),
        STONE,
        rough=0.35,
        says="worn terrazzo stairs",
    )
    box(
        f"under step {step}",
        (step * DEEP - DEEP / 2, 0, LOW - 0.1),
        (DEEP, 1.28, max(0.01, -LOW - 0.1 - step * HIGH)),
        GREEN,
    )
for step in range(STEPS):
    box(f"edge {step}", (step * DEEP - 0.025, 0, -step * HIGH), (0.035, 1.3, 0.004), "#2f2f2f")
for name, y in (("far", 0.70), ("near", -0.72)):
    box(
        f"{name} wall low",
        (0.6, y, LOW - 0.1),
        (9, 0.1, -LOW + 1.25),
        GREEN,
        says="stairwell walls, green below and white above",
    )
    box(f"{name} wall high", (0.6, y, 1.15), (9, 0.1, 2.2), WHITE, says="stairwell walls, green below and white above")
box("end wall low", (END + 2.65, 0, LOW - 0.1), (0.1, 1.5, 1.35), GREEN)
box("end wall high", (END + 2.65, 0, LOW + 1.25), (0.1, 1.5, 3.4), WHITE)
box("door wall low", (-3.25, 0), (0.1, 1.5, 1.15), GREEN)
box("door wall high", (-3.25, 0, 1.15), (0.1, 1.5, 2.2), WHITE)
box("ceiling", (0.6, 0, 2.62), (9, 1.5, 0.1), "#b9c0b4")
DOOR = box("DOOR", (-3.18, -0.05), (0.05, 0.9, 2.03), "#5c4433", says="closed front door")


def pipe(name, places, thick, color, says=""):
    """A handrail or a pipe that goes through these places."""
    made = joined([tube(one, other, thick, thick) for one, other in pairwise(places)])
    made.data.materials.append(paint(color, rough=0.45))
    return Thing(name, made, (0, 0, 0), 0, says)


pipe(
    "rail",
    [
        (-3.1, 0.62, 0.88),
        (0.05, 0.62, 0.88),
        (END + 0.1, 0.62, LOW + HIGH + 0.88),
        (END + 2.4, 0.62, LOW + HIGH + 0.88),
    ],
    0.024,
    "#8a3a28",
    "red wooden handrail",
)
pipe(
    "pipes", [(-3.1, 0.628, 1.42), (0.55, 0.628, 1.42), (0.55, 0.628, 2.6)], 0.013, "#b9bdb4", "grey pipes on the wall"
)
box(
    "meter box",
    (END - 0.10, -0.655, LOW + 0.98),
    (0.40, 0.07, 0.46),
    "#8f9790",
    round_edges=0.01,
    says="an old grey meter box on the wall",
)
for number in range(2):
    cylinder(
        f"meter {number}",
        (END - 0.20 + number * 0.19, -0.622, LOW + 1.17),
        0.066,
        0.05,
        "#d9dcd4",
        lies=True,
        says="an old grey meter box on the wall",
    )
for number, (x, color, turn) in enumerate(
    (
        (-1.30, "#7b2f2a", 4),
        (-1.19, "#7b2f2a", -7),
        (-1.00, "#2f3d57", 9),
        (-0.89, "#2f3d57", 2),
        (-0.72, "#8a6a48", -5),
        (-0.61, "#8a6a48", 12),
    )
):
    sole = box("sole", (0, 0, 0), (0.092, 0.265, 0.020), "#d8d2c4", round_edges=0.009)
    toe = box("toe", (0, -0.055, 0.016), (0.086, 0.145, 0.048), color, round_edges=0.022)
    heel = box("heel", (0, 0.068, 0.016), (0.080, 0.115, 0.076), color, round_edges=0.022)
    prop(f"shoe {number}", (x, 0.49), [sole, toe, heel], yaw=turn, says="a row of old shoes along the wall")
clutter("landing plant", (-1.75, 0.45), (0.3, 0.2), "plants", count=1, says="a potted plant")
box("tube", (-1.2, 0.60, 2.15), (1.2, 0.05, 0.05), "#f2fff4", glow=6, says="fluorescent tube")

lamp("area", (-1.0, 0.35, 2.1), aim=(-0.6, 0, 0), power=60, color="#dcf5e2", size=0.9)
lamp("area", (END + 1.6, 0.2, LOW + 2.3), aim=(END, 0, LOW), power=26, color="#ffcf90", size=0.5)
