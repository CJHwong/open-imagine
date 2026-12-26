"""An empty old theatre. The stage is y > -3 and z = 0, the red curtain is at y = 5.6, the seats look at it from y < -5.

One beam falls on (0, 0.4). To try it:

LIN = person("LIN", at=(0, 0.4), face=0).look(-1, (0, -9, 3))
camera("FIRST ROW", at=(0.6, -4.3, 0.35), aim=(0, 0.4, 1.2), lens=30)
camera("FROM BEHIND", at=(-1.5, 4.7, 1.3), aim=(0.2, -2, 1.0), lens=26)

In the plan:

{"is": "the stage of a grand old theatre with empty red seats",
"light": "One strong warm beam of light from above, dust that glows in it, everything else dark",
"wear": "the boards are scratched and worn pale in the middle, strips of old tape stick to them, the red velvet is
faded at its folds, some seats have worn edges, ropes and an old lamp stand at the side"}
"""

from stage import box, lamp, sky  # ty: ignore[import-not-found] - Blender's Python adds this folder

sky("#0c0a10", 0.12)
box("boards", (0, 1.6, -0.1), (13, 9.4, 0.1), "#5b3b26", rough=0.25, boards=0.16, says="dark shining stage boards")
box("hall floor", (0, -10, -1.1), (16, 14, 0.1), "#1d1416")
for number in range(27):
    box(
        f"fold {number}",
        (-6.5 + number * 0.5, 5.6 + 0.12 * (number % 2)),
        (0.52, 0.25, 6.5),
        "#8c1420",
        round_edges=0.08,
        says="heavy red velvet curtain",
    )
for side in (-1, 1):
    box(f"wing {side}", (side * 6.6, 1.6), (0.2, 9, 6.5), "#1b1216")
for row in range(6):
    for seat in range(14):
        box(
            f"seat {row}{seat}",
            (-4.9 + seat * 0.75, -5.2 - row * 1.05, -1.0 + row * 0.16),
            (0.6, 0.55, 0.95),
            "#9b1b2a",
            round_edges=0.06,
            says="rows of empty red seats",
        )
lamp("spot", (0.5, -9, 6.5), aim=(0, 0.4, 0.8), power=2600, color="#ffe2b0")
lamp("area", (3.5, 4.6, 5.0), aim=(0, 0, 1), power=200, color="#ffb866", size=1.0)
lamp("area", (0, -3, 5.5), aim=(0, 1, 0), power=60, color="#ffd9a0", size=3)
