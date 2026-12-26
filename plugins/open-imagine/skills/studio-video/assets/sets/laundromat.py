"""An old coin laundry late at night. Two rows of machines along the back wall, neon light from the street.

x goes from -5 to 5, the machines stand at y = 2.5 with their doors at y = 2, the glass front is at y = -2.45, the bench at
(3.1, -1.75). There is room to walk and to dance from (-4, -1.5) to (4, 1.5). WASHER is the machine that runs.
Name the glass front in `without` for a camera behind it. To try it:

LIN = person("LIN", at=(0.0, 1.35), face=180).look(-1, "WASHER").reach(-1, -0.5, "R", (0.16, 2.02, 0.95))
BO = person("BO", at=(2.8, -1.1), face=180).sit(-1, -0.5, "bench", face=(2.4, 3))
camera("WHOLE", at=(-3.9, -2.1, 1.5), aim=(0.75, 0.55, 0.85), lens=23, without=("front left", "front right"))
camera("MACHINE", at=(0.9, -0.6, 1.35), aim=(0.0, 1.4, 1.1), lens=35)

In the plan:

{"is": "a small old laundromat with mint green walls and shiny tiles",
"light": "Late at night in a dark room. One cool white pool of light from above, strong pink neon light from the
left and a little blue from the right, deep shadows",
"wear": "the steel fronts of the machines have scratches, dull spots, finger marks and small dents, a few old faded
stickers and a yellowed paper note are on them, brown rust sits at the lower edges, lint and dust lie on top of the
machines, hoses and black cables hang beside the pipe, the wall paint peels near the floor, the floor tiles are
scuffed"}
"""

from stage import (  # ty: ignore[import-not-found] - Blender's Python adds this folder
    THINGS,
    box,
    cylinder,
    glass,
    lamp,
    sky,
    sphere,
)

MACHINES = "a wall of old coin laundry machines of brushed steel, each with a bulging round glass door in a chrome ring, a chrome handle, a coin slot and a small dark panel with tiny orange lights"
MINT, CHROME = "#9fd0c2", {"metal": 0.9, "rough": 0.22}
sky("#1a2036", 0.10)
box("floor", (0, 0.2, -0.1), (10, 5.4, 0.1), "#d5e4de", rough=0.15, tiles=0.45, says="shiny pale tiles")
box("back wall", (0, 2.95), (10, 0.1, 2.9), MINT, says="mint green wall")
for side in (-1, 1):
    box(f"side wall {side}", (side * 5, 0.2), (0.1, 5.4, 2.9), MINT, says="mint green wall")
box("ceiling", (0, 0.2, 2.9), (10, 5.4, 0.06), "#e8eeea")
for number in range(3):  # only one tube is on: a pool of light in a dark room
    box(
        f"tube {number}",
        (-3 + number * 3, 0.4, 2.84),
        (1.5, 0.16, 0.05),
        "#f4fbff",
        glow=4 if number == 1 else 0.3,
        says="white light tube on the ceiling",
    )


def washer(name, x, low, runs=False):
    """A coin laundry machine with the parts that make it one. A box with a flat disc came back as a loudspeaker."""
    box(
        f"machine {name}",
        (x, 2.5, low),
        (0.84, 0.8, 1.05),
        "#a3acb1",
        metal=0.55,
        rough=0.38,
        round_edges=0.02,
        says=MACHINES,
    )
    box(f"panel {name}", (x, 2.10, low + 0.84), (0.74, 0.03, 0.15), "#22272b", rough=0.35)
    box(f"display {name}", (x - 0.20, 2.08, low + 0.885), (0.15, 0.02, 0.055), "#ff6a2a", glow=1.6 if runs else 0.5)
    box(f"slot {name}", (x + 0.29, 2.08, low + 0.865), (0.07, 0.03, 0.10), "#d5dadd", **CHROME)
    cylinder(f"button {name}", (x + 0.16, 2.08, low + 0.89), 0.026, 0.04, "#ff9a3a", lies=True, glow=2 if runs else 0.2)
    cylinder(f"ring {name}", (x, 2.09, low + 0.14), 0.32, 0.07, "#dfe4e6", lies=True, **CHROME)
    cylinder(f"rubber {name}", (x, 2.06, low + 0.20), 0.26, 0.05, "#101316", lies=True, rough=0.6)
    # The door is the cap of a big ball, so it bulges and catches the light like glass.
    sphere(
        f"door {name}",
        (x, 2.47, low - 0.04),
        0.50,
        "#b9cdd6" if runs else "#0c1216",
        rough=0.04,
        glow=0.12 if runs else 0,
    )
    box(f"handle {name}", (x + 0.31, 2.03, low + 0.38), (0.045, 0.07, 0.17), "#e6eaec", round_edges=0.01, **CHROME)
    box(f"foot {name}", (x, 2.10, low), (0.80, 0.02, 0.07), "#2b3034")


for number in range(9):
    for row, low in enumerate((0, 1.08)):
        washer(f"{number}{row}", -3.6 + number * 0.9, low, runs=(number, row) == (4, 0))
THINGS["WASHER"] = THINGS["display 40"]
cylinder(
    "duct",
    (0, 2.62, 2.42),
    0.14,
    9.8,
    "#b9c0c4",
    lies=True,
    yaw=90,
    metal=0.6,
    rough=0.4,
    says="a steel pipe under the ceiling",
)
cylinder("clock", (2.25, 2.93, 2.24), 0.17, 0.05, "#f2f0e8", lies=True, says="round wall clock")
box("bench", (3.1, -1.75, 0.39), (2.2, 0.42, 0.06), "#c98a3c", round_edges=0.02, says="wooden bench along the window")
for side in (-0.9, 0.9):
    box(f"bench leg {side}", (3.1 + side, -1.75), (0.05, 0.36, 0.39), "#3a3f43", metal=0.6)
box("BASKET", (-0.85, 1.55), (0.5, 0.36, 0.26), "#f0c33c", says="yellow laundry basket")
glass("front left", (-2.55, -2.45), (4.9, 0.06, 2.8), says="glass front")
glass("front right", (2.55, -2.45), (4.9, 0.06, 2.8), says="glass front")
for number in range(7):
    box(
        f"across {number}", (-9 + number * 3, -9.5), (2.8, 0.3, 4.4), "#27304a", says="the dark street outside at night"
    )
    box(
        f"lit window {number}",
        (-9 + number * 3, -9.3, 1.0 + (number * 7) % 3),
        (0.9, 0.05, 0.8),
        "#ff9f4a",
        glow=0.8,
        says="a few lit windows across the street",
    )
box("neon", (-2.2, -2.7, 2.0), (2.0, 0.05, 0.4), "#ff5fa2", glow=3, says="pink neon sign outside")

lamp("area", (0, 0.5, 2.75), aim=(0, 0.6, 0), power=85, color="#dff2ff", size=1.5)
lamp("area", (-3.4, -2.3, 1.9), aim=(-0.6, 1.2, 0.6), power=150, color="#ff4f9a", size=1.6)
lamp("area", (4.2, -2.2, 1.9), aim=(1.5, 1.2, 0.5), power=70, color="#3aa6ff", size=1.4)
