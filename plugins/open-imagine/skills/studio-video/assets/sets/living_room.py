"""A lived-in living room in the evening: a sofa, a shelf full of books, a window over the city, one warm lamp.

x goes from -2.8 to 2.8, y from -2.4 (camera side, open) to 2.4 (window and sofa). Somebody sits on SOFA with x from 0.3 to
1.5. The DOOR is in the left wall at y = 0.6. For a day scene change `outside`, the lamp of the window and `sky`. To try it:

LIN = person("LIN", at=(1.3, 1.35), face=0).sit(-1, -0.5, "SOFA", face=0, at=(1.3, 1.85)).look(-1, (0.7, 0.55, 0.45))
BO = person("BO", at=(-1.1, 1.75), face=180).look(-1, (-1.1, 9, 1.4))
camera("WHOLE", at=(-2.2, -2.3, 1.45), aim=(0.75, 1.2, 0.95), lens=24)
camera("ON THE SOFA", at=(0.2, -0.7, 1.15), aim=(1.15, 1.7, 0.85), lens=36)

In the plan:

{"is": "the living room of an old flat",
"light": "Evening. One warm table lamp, a little blue light from the window, soft shadows",
"wear": "the walls have fine cracks and hand marks near the door, the sofa cushions are worn and sagging, the wooden
floor is scratched, a cable runs along the skirting, old newspapers and a remote control lie about, the books are of
many sizes with worn backs, the lampshade is a little crooked"}
"""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    box,
    clutter,
    curtain,
    cylinder,
    lamp,
    picture,
    room,
    sky,
    sofa,
    sphere,
    table,
    window,
)

WALL, WOOD = "#a8a089", "#7a5434"
sky("#1c2536", 0.22)
room(
    (5.6, 4.8),
    2.65,
    wall=WALL,
    floors={"boards": 0.12, "rough": 0.35},
    floor="#6e4b31",
    leave=("front",),
    skirting="#e4ddcc",
)


sofa("SOFA", (0.9, 1.85), says="an old green sofa with soft cushions")
box("cushion", (1.6, 1.80, 0.43), (0.42, 0.14, 0.40), "#c9803a", yaw=-12, round_edges=0.07, says="an orange cushion")
box(
    "blanket",
    (0.15, 1.72, 0.435),
    (0.42, 0.72, 0.03),
    "#d8cdb4",
    round_edges=0.012,
    says="a knitted blanket over the sofa",
)
box("rug", (0.6, 0.3, 0.001), (2.6, 1.8, 0.012), "#7d3a32", says="a worn red rug")
box("rug edge", (0.6, 0.3, 0.002), (2.4, 1.6, 0.013), "#a55b43")
table("coffee table", (0.7, 0.55), (1.0, 0.52, 0.40), color=WOOD, says="a low wooden table")
clutter("on the table", (0.7, 0.55, 0.40), (0.8, 0.3), "cups books", count=4, says="a cup of tea and a few books")
window("window", (-1.15, 2.38, 0.95), (1.25, 1.25), outside="night", says="a window with the lit houses of the city")
for x in (-1.98, -0.32):
    curtain(f"curtain {x}", (x, 2.30, 0.12), (0.42, 2.25), "#c9b48a")
table("side table", (-1.75, 1.75), (0.5, 0.45, 0.58), color=WOOD, says="a small table")
cylinder("lamp foot", (-1.75, 1.75, 0.58), 0.05, 0.24, "#b08a4a", metal=0.7, rough=0.3)
cylinder("lamp", (-1.75, 1.75, 0.80), 0.17, 0.22, "#f1cf94", top=0.11, glow=2.6, says="a table lamp with a warm light")
clutter("window plants", (-1.05, 2.25, 0.95), (0.8, 0.12), "plants", count=3, says="plants on the window sill")
for high in range(5):
    box(f"shelf {high}", (2.62, 0.55, 0.30 + high * 0.42), (0.30, 1.7, 0.03), WOOD, says="a wooden shelf full of books")
    clutter(
        f"shelf things {high}",
        (2.62, 0.55, 0.33 + high * 0.42),
        (1.6, 0.22),
        ("books books boxes", "books books jars", "books plants books", "books books bowls", "boxes books")[high],
        count=10,
        yaw=270,
        says="books, boxes and small things",
    )
for y in (-0.3, 1.4):
    box(f"shelf side {y}", (2.62, y), (0.30, 0.03, 2.12), WOOD)
for number, (x, high, wide) in enumerate(((0.45, 1.45, 0.42), (0.98, 1.52, 0.30), (1.42, 1.42, 0.36))):
    picture(f"photo {number}", (x, 2.38, high), (wide, wide * 0.75), says="framed family photos on the wall")
DOOR = box("DOOR", (-2.76, 0.6), (0.05, 0.88, 2.05), "#6b4a33", says="a wooden door")
sphere("handle", (-2.70, 0.28, 1.0), 0.03, "#c9a765", metal=0.9, rough=0.2)

lamp("point", (-1.75, 1.72, 1.12), power=46, color="#ffbf7a")
lamp("area", (-0.6, -0.4, 2.5), aim=(0.4, 1.4, 0.5), power=26, color="#ffd2a0", size=1.4)
lamp("area", (-1.15, 2.15, 1.7), aim=(-0.4, 0, 0.6), power=30, color="#6f9be0", size=1.0)
lamp("area", (2.2, -2.2, 2.2), aim=(0.6, 1.0, 0.8), power=22, color="#8fb0e8", size=2.0)
