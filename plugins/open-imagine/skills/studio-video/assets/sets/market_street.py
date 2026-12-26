"""A narrow market street at night after closing, in fine rain, full of neon light. People walk along y, from -3 to 16.

The street is 6 m wide, the shops stand at x = -3.1 and x = 3.1. Low cameras look best, because the wet ground mirrors the
signs. To try it:

LIN = person("LIN", at=(0.5, 6), face=0).walk(-1, 4, (0.2, 1.5))
camera("LOW", at=(-0.6, -2.4, 0.35), aim=(0.3, 5, 1.5), lens=26)
camera("TOWARDS", at=(1.5, 0.6, 1.4), aim=(0.3, 4.6, 1.35), lens=36)

In the plan:

{"is": "a narrow old night market street after closing time in fine rain, with neon signs on both sides",
"light": "Night. Pink, teal and amber neon light that shines on the wet ground",
"wear": "tangled black cables hang across the street, the shutters have dents, rust and faded paint, wet cardboard
and plastic crates stand along the walls, air conditioners drip, the asphalt has cracks and puddles, the awnings are
torn and stained"}
"""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    box,
    clutter,
    cylinder,
    lamp,
    lights,
    sign,
    sky,
)

COLORS, WORDS = ("#ff3f7f", "#29d3c4", "#ffb52e", "#7a5cff", "#ff5a36", "#35a7ff"), ("麵", "茶", "藥", "香", "米", "花")
sky("#141a33", 0.35)
box("road", (0, 6, -0.1), (12, 34, 0.1), "#1c2028", rough=0.22, says="wet black asphalt that mirrors the neon light")
for side in (-1, 1):
    for number in range(8):
        y, color = -5 + number * 3.2, COLORS[(number * 2 + (side > 0)) % 6]
        box(
            f"house {side}{number}",
            (side * 3.9, y),
            (1.6, 3.1, 6.6),
            "#343a46",
            bricks=0.22,
            says="old houses on both sides",
        )
        box(
            f"shutter {side}{number}",
            (side * 3.08, y),
            (0.06, 2.5, 2.4),
            "#59616b",
            boards=0.09,
            metal=0.4,
            says="closed metal shutters",
        )
        box(
            f"awning {side}{number}",
            (side * 2.75, y, 2.5),
            (0.75, 2.7, 0.04),
            ("#7a2f2a", "#2f5a55", "#6a5a2f")[number % 3],
            boards=0.25,
            says="canvas awnings",
        )
        sign(
            f"sign {side}{number}",
            (side * 2.5, y + 0.6, 2.75),
            (0.6, 0.12, 1.1),
            WORDS[(number + (side > 0) * 3) % 6],
            color="#fff6e8",
            panel=color,
            glow=3,
            says="glowing neon signs in pink, teal and amber on both sides",
        )
        clutter(
            f"crates {side}{number}",
            (side * 2.75, y - 0.7),
            (0.4, 0.9),
            "boxes plants",
            count=3,
            yaw=90,
            says="crates and potted plants along the shops",
        )
        if number < 5:
            lamp("point", (side * 2.2, y + 0.4, 2.6), power=55, color=color)
for number in range(4):
    cylinder(
        f"cable {number}", (0, 1 + number * 4.5, 4.3 + 0.2 * (number % 2)), 0.012, 6.2, "#0d0f12", lies=True, yaw=90
    )
lights("far city", (0, 22), (9, 5))
lamp("area", (0, 9, 6), aim=(0, 0, 0.8), power=420, color="#8fb4ff", size=3)
