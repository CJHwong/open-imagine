"""A tiny old noodle shop and its street, at night. Change the name, the dishes and the colours, and it is another shop.

The street is y < 0, the shop is y > 0, the ground is z = 0. The cook stands behind COUNTER at (0.7, 3.45), guests sit on
stool 0 to stool 3 at y = 2.05, the glass DOOR is at x = 0. Outside, a line of people or cats has room from x = -14 to
x = -1 at y = -0.9. Other cameras that worked: along the front from (3.4, -3.2, 1.2), out of the shop from (0.6, 3.6, 1.4).
To try it:

LIN = person("LIN", at=(0.7, 3.45), face=0).look(-1, "COUNTER")
LIN.reach(-1, -0.5, "R", (0.9, 2.9, 0.95)).reach(-1, -0.5, "L", (0.55, 2.9, 0.95))
BO = person("BO", at=(0.45, 2.05), face=180).sit(-1, -0.5, "stool 1", face=180)
camera("FRONT", at=(0.3, -6.2, 1.5), aim=(0.1, 0, 1.45), lens=30)
camera("COUNTER", at=(-1.5, 0.75, 1.45), aim=(0.75, 3.2, 1.1), lens=30)

In the plan:

{"is": "a tiny old Taiwanese noodle shop",
"light": "Night. One warm lamp over the counter, deep shadows",
"wear": "black cables hang along the walls, the green tiles have chipped corners and yellow joints, rust runs down
from the pipes, an old wall fan, stained cloths, stacked bowls with blue rims, bottles with labels, the steel
counter is scratched"}
"""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    box,
    clutter,
    cylinder,
    glass,
    lamp,
    picture,
    sign,
    sky,
    stool,
    table,
)

NAME, DISHES = "阿河麵店", ("牛肉麵", "陽春麵", "餛飩湯", "滷肉飯", "榨菜肉絲麵", "燙青菜")
GREEN, CREAM, WOOD = "#5f8c78", "#d8cfb8", "#8a6a48"
sky("#141f30", 0.28)

# ---- the street
box("road", (-5, -6.6, -0.12), (40, 8.8, 0.1), "#23272e", rough=0.12, says="wet dark asphalt that mirrors the lights")
box("sidewalk", (-5, -1.0, -0.1), (40, 2.4, 0.1), "#6b6963", rough=0.2, tiles=0.3, says="wet sidewalk tiles")
for name, x, wide in (("left", -3.9, 2.6), ("right", 4.1, 3.0)):
    box(f"facade {name}", (x, 0.3), (wide, 0.3, 3.2), "#6d675c", tiles=0.12, says="old tiled facade")
box("facade top", (0, 0.3, 2.35), (5.2, 0.3, 1.6), "#6a5a45", tiles=0.12)
box("awning", (0, -0.62, 2.28), (5.2, 1.5, 0.05), "#a33a2a", boards=0.22, says="faded red canvas awning")
box("awning edge", (0, -1.38, 2.12), (5.2, 0.02, 0.18), "#8c2f22", boards=0.22)
sign("sign", (0, 0.02, 2.80), (2.4, 0.12, 0.56), NAME, says=f'glowing shop sign with the red letters "{NAME}"')
box("sign frame", (0, 0.1, 2.75), (2.52, 0.1, 0.66), "#5a3a26")
for number, x in enumerate((-6.7, -9.7, -12.7, -15.7, 7.2)):
    box(f"shutter {number}", (x, 0.3), (2.7, 0.2, 2.6), "#59616b", boards=0.09, metal=0.4, says="closed metal shutters")
    box(f"upper floor {number}", (x, 0.35, 2.6), (3.0, 0.3, 2.6), "#5c5850", tiles=0.12)
for number, x in enumerate((-15, -11, -7, -3, 1, 5, 9)):
    box(
        f"opposite {number}",
        (x, -11.2),
        (3.7, 0.3, 5.0),
        "#2d3138",
        boards=0.12,
        says="dark shop fronts across the street",
    )
for number, (x, wide) in enumerate(((-2.86, 0.07), (-4.4, 0.05), (2.85, 0.07), (3.3, 0.05))):
    cylinder(f"pipe {number}", (x, 0.08), wide / 2, 3.2, "#7a7468", says="old pipes on the facade")
clutter("street plants", (-2.72, -0.05), (0.7, 0.3), "plants", count=4, says="potted plants")

# ---- the shop
box("shop floor", (0, 2.45, -0.1), (5.2, 4.5, 0.1), "#8c8271", rough=0.35, tiles=0.3, says="worn terrazzo floor")
box(
    "back wall",
    (0, 4.6),
    (5.2, 0.1, 2.8),
    GREEN,
    tiles=0.1,
    rough=0.3,
    says="back wall of small old glazed green tiles",
)
box("left wall", (-2.6, 2.4), (0.1, 4.4, 2.8), CREAM, says="cream wall with handwritten menu strips")
box("left wall tiles", (-2.545, 2.4), (0.01, 4.4, 1.15), GREEN, tiles=0.1, rough=0.3)
box("right wall", (2.6, 2.4), (0.1, 4.4, 2.8), GREEN, tiles=0.1, rough=0.3, says="wall of small old glazed green tiles")
box("shop ceiling", (0, 2.4, 2.8), (5.2, 4.4, 0.06), "#4b443a", boards=0.25)
box("COUNTER", (0.7, 2.75), (2.9, 0.54, 0.88), "#8f959a", rough=0.35, metal=0.5, boards=0.36, says="long steel counter")
box("counter top", (0.7, 2.75, 0.88), (3.0, 0.66, 0.04), "#b9bec1", rough=0.3, metal=0.6)
clutter(
    "counter things", (1.72, 2.86, 0.92), (0.8, 0.3), "bottles jars cups", count=7, says="bottles, jars and chopsticks"
)
box("stove", (0.9, 4.1), (2.6, 0.7, 0.85), "#8f9498", metal=0.6, boards=0.4, says="steel stove")
cylinder("POT", (0.55, 4.0, 0.85), 0.24, 0.32, "#c5c9cc", metal=0.7, rough=0.25, says="big steaming pot")
for high, things in ((1.55, "bowls bowls jars"), (1.95, "bottles jars boxes")):
    box(f"shelf {high}", (1.0, 4.42, high), (2.2, 0.26, 0.03), WOOD, says="shelves with bowls, jars and bottles")
    clutter(
        f"on shelf {high}",
        (1.0, 4.42, high + 0.03),
        (2.15, 0.24),
        things,
        count=12,
        says="stacks of white bowls, old jars and bottles",
    )
for number, dish in enumerate(DISHES):
    column, strips = (
        "\n".join(dish),
        {"color": "#241a14", "panel": "#efe0b8", "glow": 0, "says": "handwritten menu strips on the wall"},
    )
    sign(f"menu {number}", (-2.05 + number * 0.24, 4.54, 1.42), (0.15, 0.012, 0.74), column, **strips)
    sign(f"left menu {number}", (-2.54, 1.5 + number * 0.24, 1.42), (0.15, 0.012, 0.74), column, yaw=90, **strips)
box("calendar", (2.54, 2.55, 1.5), (0.01, 0.34, 0.46), "#f2efe6", says="old calendar")
box("calendar picture", (2.532, 2.55, 1.74), (0.01, 0.3, 0.2), "#b5402f")
for number, high in enumerate((1.62, 1.98)):
    picture(f"photo {number}", (2.54, 3.15, high), (0.36, 0.27), yaw=270, says="small old framed photos")
cylinder("lamp", (0.4, 2.45, 1.95), 0.24, 0.16, "#e9c27a", top=0.06, glow=2.5, says="hanging lamp with a warm bulb")
cylinder("lamp cord", (0.4, 2.45, 2.11), 0.008, 0.69, "#1d1b18")
for number, x in enumerate((-0.35, 0.45, 1.25)):
    stool(f"stool {number}", (x, 2.05))
table("table", (-1.85, 2.9), says="small wooden table")
stool("table stool", (-1.85, 2.25)), stool("table stool 2", (-1.25, 3.0))
clutter("table things", (-1.85, 3.1, 0.74), (0.5, 0.2), "jars cups bottles", count=4, says="chili jar and chopsticks")
glass("front left", (-1.72, 0.22), (1.76, 0.05, 2.3), says="glass shop front")
glass("front right", (1.66, 0.22), (1.84, 0.05, 2.3), says="glass shop front")
DOOR = glass("DOOR", (-0.05, 0.15), (1.6, 0.05, 2.3), says="sliding glass door")

lamp("point", (0.4, 2.35, 1.85), power=95, color="#ffc27a")
lamp("area", (0.9, 3.7, 2.6), aim=(0.9, 3.4, 0.9), power=40, color="#ffd9a0", size=1.2)
lamp("area", (0, -1.2, 2.2), aim=(0, 0.8, 0.6), power=14, color="#ffb066", size=1.5)
lamp("area", (0, 0.9, 2.2), aim=(-0.5, -2.5, 0), power=30, color="#ffb873", size=2.0)
lamp("area", (-7, -7, 6), aim=(-2, -1, 0), power=220, color="#5c86c9", size=4)
