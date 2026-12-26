"""Whether an edit of a picture kept the camera where it was.

A picture model that is asked for something outside the frame steps back until it fits. The people get smaller, the photo
no longer fits its 3D guide, and at a quick look it still seems fine. This lays the outlines of the picture before on the
picture after, in several sizes and places, and tells how the best one differs. Pillow only.

    python3 same_frame.py BEFORE.png AFTER.png
"""

import sys

WIDE = 160  # the width at which the outlines are compared: grain, light and small new things do not count
SIZES = range(70, 116, 3)  # in percent of the picture before
STEP = 2
LEAST_FIT = 0.6  # 38 edits that kept the frame reached 0.72 to 0.91, two crops and one step back 0.43 to 0.49
MOST_SCALE, MOST_SHIFT = 0.045, 0.03  # those 38 stayed within 0.03 and 0.012
ALIKE = 0.5  # a photo beside the 3D frame it was made from: 68 of 84 reached this, close faces and empty places did not
SMALLER = 0.1  # 4 of those 68 were 12% to 18% smaller, and all 4 showed more of the place. Up to 9% nobody sees it


def outlines(path):
    """The edges of a picture as soft light lines on black, without its border."""
    from PIL import Image, ImageFilter

    picture = Image.open(path).convert("L")
    high = round(4 * WIDE * picture.height / picture.width)
    large = picture.resize((4 * WIDE, high), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.5))
    drawn = Image.new("L", large.size)
    drawn.paste(large.filter(ImageFilter.FIND_EDGES).crop((4, 4, 4 * WIDE - 4, high - 4)), (4, 4))
    small = drawn.resize((WIDE, high // 4), Image.BOX).filter(ImageFilter.GaussianBlur(1.2))
    return small.point(lambda light: min(255, light * 4))


def shared(one, other):
    """How much light two pictures have in the same places."""
    from PIL import ImageChops, ImageStat

    return ImageStat.Stat(ImageChops.multiply(one, other)).sum[0]


def laid(before, after, percent, right, down):
    """How well the picture before fits, from 0 to 1, in this size and place."""
    from PIL import Image

    size = [round(side * percent / 100) for side in after.size]
    page = Image.new("L", after.size)
    middle = [(side - part) // 2 for side, part in zip(after.size, size, strict=True)]
    page.paste(before.resize(size, Image.BILINEAR), (middle[0] + right, middle[1] + down))
    return shared(page, after) / max(1, shared(page, page) * shared(after, after)) ** 0.5


def places(percent):
    """The shifts to try. A smaller picture has more room to move."""
    reach = round(WIDE * 0.06) + round(abs(100 - percent) / 200 * WIDE)
    return [
        (right, down)
        for right in range(-(reach // STEP) * STEP, reach + 1, STEP)
        for down in range(-(reach // 2 // STEP) * STEP, reach // 2 + 1, STEP)
    ]


def compared(before, after):
    """(fit, scale, shift to the right, shift down): the shifts as shares of the width."""
    before, after = outlines(before), outlines(after)
    if not (before.getbbox() and after.getbbox()):
        return 1.0, 1.0, 0.0, 0.0  # an empty picture has nothing to compare
    tried = [(laid(before, after, size, *spot), size, *spot) for size in SIZES for spot in places(size)]
    fit, size, right, down = max(tried)
    return fit, size / 100, right / WIDE, down / WIDE


def moved(before, after):
    """None where the camera stayed. Otherwise what a viewer would call the change."""
    fit, scale, right, down = compared(before, after)
    if fit < LEAST_FIT:
        return "it shows another part of the place"
    if abs(1 - scale) > MOST_SCALE:
        return f"everything is {abs(1 - scale):.0%} {'smaller' if scale < 1 else 'larger'}"
    if max(abs(right), abs(down)) > MOST_SHIFT:
        return f"everything moved by {max(abs(right), abs(down)):.0%} of the width"
    return None


def drawn_on(still, photo, width):
    """The photo with the outlines of its 3D frame on it. Somebody twice as large, or a counter in another place, shows at
    once. Faint lines, such as the joints of tiles, stay out."""
    from PIL import Image, ImageFilter

    size = (width, round(width * photo.height / photo.width))
    soft = still.convert("L").resize(size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.7))
    edges = Image.new("L", size)
    inner = (2, 2, size[0] - 2, size[1] - 2)
    edges.paste(soft.filter(ImageFilter.FIND_EDGES).crop(inner), inner)
    page = photo.convert("RGB").resize(size, Image.LANCZOS)
    page.paste("#ffe600", (0, 0, *size), edges.point(lambda light: min(255, max(0, light - 40) * 9)))
    return page


def stepped_back(still, photo):
    """How much smaller everything is in a photo than in the 3D frame it was made from: 0.18 for 18%. 0 where it fits,
    where it is larger, and where the two have too few outlines in common for an answer."""
    fit, scale, _, _ = compared(still, photo)
    return 1 - scale if fit >= ALIKE and 1 - scale > SMALLER else 0


if __name__ == "__main__":
    print(moved(*sys.argv[1:3]) or "The camera stayed.")
