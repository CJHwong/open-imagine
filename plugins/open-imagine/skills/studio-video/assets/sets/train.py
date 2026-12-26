"""A local train at night with nobody else in it. The lamps of the line fly past behind the dark windows.

The carriage goes along y from -3 to 12 and is 2.76 m wide. The benches stand along both walls: somebody sits at
(1.05, y) and faces 270, or at (-1.05, y) and faces 90. To try it:

LIN = person("LIN", at=(1.05, 1.4), face=270).sit(-1, -0.5, "seat 112", face=270).look(-1, (-3, 2.4, 1.1))
camera("AISLE", at=(0.0, -2.4, 1.25), aim=(0.1, 3, 0.95), lens=24)
camera("BENCH", at=(-0.75, 0.55, 1.15), aim=(1.05, 1.45, 0.95), lens=30)

In the plan:

{"is": "an old local train at night, with nobody else in it",
"light": "Night. Cold white ceiling lamps, every second one dark, orange lamps pass outside the windows",
"wear": "the blue seat cushions are worn shiny and their seams are frayed, the floor is full of scuff marks and
dried stains, finger marks and fine scratches cover the windows and the steel, a crumpled newspaper lies on a bench"}
"""

import random

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    arc,
    box,
    cylinder,
    glass,
    lamp,
    prop,
    sky,
)

LONG, HALF, SEAT, STEEL, WALLS = 15.0, 1.38, "#2b5f86", "#d7dadb", "#c6ccc6"
MIDDLE = LONG / 2 - 3
sky("#0f1626", 0.2)
box(
    "floor",
    (0, MIDDLE, -0.1),
    (2 * HALF, LONG, 0.1),
    "#6b7072",
    rough=0.24,
    says="worn grey train floor that mirrors the lamps",
)
box("ceiling", (0, MIDDLE, 2.2), (2 * HALF, LONG, 0.1), "#c9cec9", tiles=0.98)
box("end wall", (0, LONG - 3, 0), (2 * HALF, 0.1, 2.2), WALLS)
box("end door", (0, LONG - 3.08, 0), (0.75, 0.05, 1.95), "#8b9697", says="door at the far end of the carriage")
box("end window", (0, LONG - 3.12, 1.05), (0.45, 0.04, 0.7), "#101722", rough=0.1)
for side in (-1, 1):
    box(f"low wall {side}", (side * (HALF + 0.05), MIDDLE, 0), (0.1, LONG, 0.90), WALLS)
    box(f"high wall {side}", (side * (HALF + 0.05), MIDDLE, 1.62), (0.1, LONG, 0.6), WALLS)
    cylinder(
        f"rail {side}",
        (side * 0.46, MIDDLE, 1.95),
        0.014,
        LONG,
        STEEL,
        lies=True,
        metal=0.9,
        rough=0.2,
        says="steel poles",
    )
    for number in range(24):
        y = -2.2 + number * 0.55
        ring = arc("ring", (0, 0, 0), 0.05, 0.014, "#e9e6da", sweep=359, thick=0.014, rough=0.4)
        ring.mesh.rotation_euler = (1.5708, 0, 0)
        prop(
            f"ring {side}{number}",
            (side * 0.46, y, 1.58),
            [ring, box("strap", (0, 0, 0.05), (0.022, 0.005, 0.30), "#4a4d50")],
            says="hanging rings in two long rows",
        )
    for number in range(5):
        y = -1.55 + number * 2.95
        for place in range(4):  # single cushions, worn at the edges
            along = y - 0.765 + place * 0.51
            box(
                f"seat {side}{number}{place}",
                (side * (HALF - 0.25), along, 0.31),
                (0.46, 0.495, 0.12),
                SEAT,
                round_edges=0.045,
                says="long blue train benches along both walls",
            )
            box(
                f"back {side}{number}{place}",
                (side * (HALF - 0.075), along, 0.47),
                (0.10, 0.495, 0.42),
                SEAT,
                round_edges=0.040,
            )
        box(
            f"heater {side}{number}",
            (side * (HALF - 0.13), y, 0.0),
            (0.24, 1.98, 0.30),
            "#878e8f",
            rough=0.5,
            metal=0.4,
        )
        for end in (-1, 1):
            cylinder(
                f"pole {side}{number}{end}",
                (side * (HALF - 0.46), y + end * 1.07, 0),
                0.016,
                2.2,
                STEEL,
                metal=0.9,
                rough=0.2,
                says="steel poles",
            )
            box(
                f"panel {side}{number}{end}",
                (side * (HALF - 0.24), y + end * 1.07, 0.30),
                (0.42, 0.018, 0.62),
                "#aeb5b2",
                rough=0.4,
                metal=0.3,
            )
        glass(
            f"window {side}{number}",
            (side * (HALF + 0.02), y, 0.90),
            (1.85, 0.06, 0.72),
            "#8d9495",
            yaw=90,
            says="dark train windows",
        )
        for leaf in (-1, 1):  # the sliding door between two benches
            middle = y + 1.475 + leaf * 0.215
            box(
                f"door {side}{number}{leaf}",
                (side * (HALF - 0.012), middle, 0.02),
                (0.03, 0.42, 1.90),
                "#a9b0b0",
                metal=0.5,
                rough=0.4,
                says="sliding doors of steel",
            )
            box(
                f"door window {side}{number}{leaf}",
                (side * (HALF - 0.030), middle, 0.95),
                (0.012, 0.30, 0.72),
                "#0e141d",
                rough=0.08,
            )
for number in range(5):
    lit, y = number % 2 == 0, -1.2 + number * 2.95
    box(
        f"tube {number}",
        (0, y, 2.16),
        (0.22, 1.5, 0.03),
        "#eafbf6" if lit else "#7f8a88",
        glow=5 if lit else 0,
        says="cold ceiling lamps",
    )
    if lit:
        lamp("area", (0, y, 2.1), aim=(0, y, 0), power=30, color="#dff5ee", size=1.0)
dice = random.Random(4)
for number in range(60):  # lamps along the line: 7.75 metres in a second
    side, high = (-1 if number % 2 else 1), dice.uniform(0.9, 1.6)
    box(
        f"passing {number}",
        (side * (3.2 + dice.uniform(0, 3)), 14 + number * 2.1, high),
        (0.12, 0.9, 0.16),
        dice.choice(["#ffb35a", "#ffd9a0", "#bfe2ff"]),
        glow=9,
    ).move(0, 20, by=(0, -155, 0))
