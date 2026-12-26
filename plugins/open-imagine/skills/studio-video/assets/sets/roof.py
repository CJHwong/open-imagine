"""A flat roof at sunset, with white sheets that dry in the wind and the city far below. The sun stands behind them.

The wall at the edge is at y = 5.2. To try it:

LIN = person("LIN", at=(-0.4, 1.4), face=30).reach(-1, -0.5, "R", (-0.6, 2.6, 1.9)).look(-1, (-0.6, 2.9, 1.9))
camera("LOW", at=(-2.4, -3.1, 0.75), aim=(-0.2, 1.4, 1.2), lens=28)
camera("CLOSE", at=(1.4, -0.9, 1.5), aim=(-0.4, 1.8, 1.3), lens=38)

In the plan:

{"is": "the flat roof of an old house with rows of white sheets that dry in the wind",
"light": "Golden hour. The low sun shines through the white sheets, warm haze, long soft shadows",
"wear": "the concrete has cracks, moss and dark water stains, rusty pipes and a rusty antenna, clothes pegs on the
lines, old plastic buckets, the wall at the edge has flaked paint, black hoses lie on the floor"}
"""

from stage import box, clutter, cylinder, lamp, sky  # ty: ignore[import-not-found] - Blender's Python adds this folder

sky("#7f97bd", 0.45, horizon="#ffb375")
box("roof", (0, 0, -0.1), (16, 14, 0.1), "#7d7168", rough=0.7, tiles=1.2, says="flat concrete roof")
box("parapet", (0, 5.2), (16, 0.2, 0.9), "#8d8074", bricks=0.24, says="low wall at the edge of the roof")
SHEETS = ((-3.6, 2.6, 2.3), (-1.0, 3.0, 2.1), (1.7, 2.7, 2.4), (4.3, 3.1, 2.2), (-4.4, 0.2, 1.8), (4.6, 0.4, 1.8))
for number, (x, y, wide) in enumerate(SHEETS):
    box(
        f"sheet {number}",
        (x, y, 0.45),
        (wide, 0.03, 1.75),
        "#fbf7ee",
        yaw=(number % 3 - 1) * 7,
        says="rows of white sheets that dry in the wind",
    )
for y in (2.8, 0.3):
    box(f"line {y}", (0, y, 2.2), (13, 0.02, 0.02), "#5b5148")
cylinder("tank", (5.6, 4.2), 0.7, 1.9, "#c9ced1", metal=0.7, rough=0.3, says="round steel water tank")
clutter("roof plants", (-5.6, 4.4), (1.6, 0.6), "plants", count=6, says="potted plants")
for number in range(16):
    box(
        f"tower {number}",
        (-34 + number * 4.6, 46 + (number * 7) % 13, -20),
        (3.6, 3.6, 20 + (number * 5) % 11),
        "#c08f78",
        tiles=1.1,
        says="the hazy city far below",
    )
lamp("sun", (-20, 24, 9), aim=(0, 0, 1), power=5.5, color="#ffb469")
lamp("area", (0, -6, 5), aim=(0, 0, 1), power=90, color="#ffd9bd", size=5)
