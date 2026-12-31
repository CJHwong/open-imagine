#!/usr/bin/env python3
"""Put real pages on the white monitors of a filmed shot. A head or a hand in front of a monitor stays in front.

    screens.py find CLIP.mp4 CORNERS.json --at 540,300 --at 720,300 [--locked]   the corners of each white screen, and a picture to check them
    screens.py find CLIP.mp4 CORNERS.json --corners 457,257,631,251,632,350,463,359   the same by hand, when a head covers a corner
    screens.py put  CLIP.mp4 CORNERS.json SHOW.json OUT.mp4 [--size 1920x1080]  the pages on those screens

`--at` is a point on each screen in the first frame, in pixels of the clip. The first one is screen 0. With `--locked` the camera stands
still and one set of corners serves the whole clip, also when somebody walks past. Without it every frame gets its own corners, and a
screen that leaves the picture moves on with one that stays. `--corners` is for a camera that stands still: top left, top right,
bottom right, bottom left. Give it once for each screen.

SHOW.json gives each screen its pages and the second at which each one appears. Paths start at its folder:
    {"screens": [[[0, "inbox.png"], [2.2, "mail.png"]], [[0, "map.png"]]], "into": 0}
`into` moves the camera on into that screen during the clip, until its page fills the picture: the next shot is then that page full frame.
Leave it out for a normal shot.

Film the monitors plain white and brighter than what stands before them. The page takes the white of the screen, so its tint and its light fit.
Needs ffmpeg, numpy and Pillow.
"""

import argparse
import json
import subprocess
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from safe_media import picture_facts, ready, write_film

COARSE = 4  # the screen is found on every fourth pixel, and its corners on all of them
WHITE = 0.72  # a pixel belongs to the screen from this share of the light at the marked point
FRONT, SCREEN = (
    0.6,
    0.85,
)  # below the first share of the screen's white something stands in front, above the second it is screen
DARK = 60  # a screen below this light is off and shows no page
EDGE = 3  # pixels. A corner this near to the border of the picture may lie outside it
JUMP = 0.2  # share of the picture. A screen does not move this far in one frame, so another one was found
SMOOTH = 13  # frames. The grain moves a corner by a pixel or two
SPREAD = 1.02  # the page is this much larger than the white, so no white line stays around it
RIM = (
    0.97  # outside this share of the screen its light fades into the dark frame, which is not something in front of it
)
HOLD = 0.3  # share of the clip before the camera moves on into the screen


def facts(clip):
    stream = picture_facts(clip)
    return stream["width"], stream["height"], stream["rate"]


def frames_of(clip, size, filters=()):
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(clip),
        *filters,
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    count = size[0] * size[1] * 3
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        while len(raw := process.stdout.read(count)) == count:
            yield np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3)


def grown(area):
    """The area and its neighbours to the left, right, top and bottom."""
    wide = area.copy()
    wide[1:] |= area[:-1]
    wide[:-1] |= area[1:]
    wide[:, 1:] |= area[:, :-1]
    wide[:, :-1] |= area[:, 1:]
    return wide


def connected(bright, start):
    """The part of the bright area that hangs together with the bright pixel nearest to the start."""
    rows, columns = np.nonzero(bright)
    if not len(rows):
        return bright
    nearest = np.argmin((columns - start[0]) ** 2 + (rows - start[1]) ** 2)
    area = np.zeros_like(bright)
    area[rows[nearest], columns[nearest]] = True
    size = 0
    while size != (size := int(area.sum())):
        for _ in range(8):
            area = grown(area) & bright
    return area


def corners(light, start, level):
    """Top left, top right, bottom right and bottom left of the white screen around the start."""
    bright = light > level * WHITE
    coarse = connected(bright[::COARSE, ::COARSE], (start[0] / COARSE, start[1] / COARSE))
    near = np.kron(grown(coarse), np.ones((COARSE, COARSE), bool))[: light.shape[0], : light.shape[1]]
    rows, columns = np.nonzero(bright & near)
    if len(rows) < 100:
        return None
    down, across = columns + rows, columns - rows
    places = (down.argmin(), across.argmax(), down.argmax(), across.argmin())
    return [[float(columns[place]), float(rows[place])] for place in places]


def smoothed(track):
    """Every corner as the mean of its neighbours in time."""
    width = min(SMOOTH, len(track) // 2 * 2 - 1)
    if width < 3:
        return track
    flat = np.pad(track.reshape(len(track), 8), ((width // 2, width // 2), (0, 0)), "reflect", reflect_type="odd")
    kernel = np.ones(width) / width
    return np.stack([np.convolve(flat[:, column], kernel, "valid") for column in range(8)], 1).reshape(-1, 4, 2)


def follow(lights, point):
    """The corners of one screen in every frame, starting at a point on it."""
    column, row = point
    if not (0 <= column < lights[0].shape[1] and 0 <= row < lights[0].shape[0]):
        raise SystemExit(f"{column},{row} lies outside the picture of {lights[0].shape[1]}x{lights[0].shape[0]}")
    level = float(np.median(lights[0][max(row - 4, 0) : row + 5, max(column - 4, 0) : column + 5]))
    if level < DARK:
        raise SystemExit(f"{column},{row} is dark in the first frame. Give a point on the white screen")
    track, centre = np.full((len(lights), 4, 2), np.nan), None
    for number, light in enumerate(lights):
        quad = corners(light, point if centre is None else centre, level)
        if quad is None or (centre is not None and np.abs(np.mean(quad, 0) - centre).max() > JUMP * light.shape[1]):
            break  # the screen has left the picture
        track[number] = quad
        centre = np.mean(quad, 0)
    return track


def whole(track, size):
    """In which frames all four corners lie inside the picture."""
    inside = (track > EDGE) & (track < np.array(size) - 1 - EDGE)
    return inside.all(axis=(1, 2))


def carried(track, seen, others):
    """The corners of a screen that is cut off by the border, moved on with a screen that is still in full view."""
    out = track.copy()
    for number in np.flatnonzero(~seen):
        known = [
            (abs(number - last), last, other)
            for other, there in others
            if there[number]
            for last in np.flatnonzero(seen & there)
        ]
        if known:
            _, last, other = min(known, key=lambda entry: entry[0])
            out[number] = through(np.append(warp(other[last], other[number]), 1).reshape(3, 3), track[last])
    return out


def completed(tracks, size):
    seen = [whole(track, size) for track in tracks]
    full = []
    for number, track in enumerate(tracks):
        others = [(tracks[place], seen[place]) for place in range(len(tracks)) if place != number]
        full.append(carried(track, seen[number], others))
        lost = np.flatnonzero(np.isnan(full[-1]).any(axis=(1, 2)))
        if len(lost):
            raise SystemExit(f"Screen {number} is gone in frame {lost[0]}, and no other screen shows where it went")
    return full


def draw_check(clip, size, tracks, out):
    """Six moments of the clip with the corners that were found."""
    frames = list(frames_of(clip, size))
    shown = [frames[round(place * (len(frames) - 1) / 5)] for place in range(6)]
    wide = 640
    high = round(wide * size[1] / size[0])
    sheet = Image.new("RGB", (3 * wide, 2 * high))
    for place, frame in enumerate(shown):
        picture = Image.fromarray(frame)
        draw = ImageDraw.Draw(picture)
        for track in tracks:
            quad = track[min(round(place * (len(frames) - 1) / 5), len(track) - 1)]
            draw.polygon([tuple(corner) for corner in quad], outline=(255, 0, 60), width=3)
        sheet.paste(picture.resize((wide, high)), (place % 3 * wide, place // 3 * high))
    sheet.save(out, quality=92)


def find(clip, out, points, locked):
    """The corners of every screen, measured in the clip."""
    width, height, _ = facts(clip)
    lights = [frame.min(axis=2) for frame in frames_of(clip, (width, height))]
    tracks = completed([follow(lights, point) for point in points], (width, height))
    for number, track in enumerate(tracks):
        jump = np.abs(np.diff(track, axis=0)).max() if len(track) > 1 else 0
        print(f"screen {number}: largest step of a corner between two frames {jump:.0f} pixels")
    tracks = [np.median(track, 0, keepdims=True) if locked else smoothed(track) for track in tracks]
    keep(clip, out, (width, height), tracks)


def keep(clip, out, size, tracks):
    out.write_text(json.dumps({"size": size, "screens": [track.round(2).tolist() for track in tracks]}))
    picture = out.with_suffix(".jpg")
    draw_check(clip, size, tracks, picture)
    print(f"Look at {picture}: the red line has to lie on the edge of each screen. A hand over a corner moves it.")


def warp(target, source):
    """The eight numbers of Pillow's PERSPECTIVE: where each pixel of the target quad lies in the source quad."""
    rows, wanted = [], []
    for (x, y), (u, v) in zip(target, source, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        wanted += [u, v]
    return np.linalg.solve(np.array(rows, float), np.array(wanted, float))


def box(size):
    return np.array([[0, 0], [size[0], 0], [size[0], size[1]], [0, size[1]]], float)


@cache
def page_picture(path):
    return Image.open(path).convert("RGB")


def around(quad, frame, margin):
    """The box of whole pixels around a screen, inside the picture."""
    left, top = np.maximum(np.floor(quad.min(0)).astype(int) - margin, 0)
    right, bottom = np.minimum(np.ceil(quad.max(0)).astype(int) + margin, (frame.shape[1], frame.shape[0]))
    return left, top, right, bottom


def screen_white(frame, quad):
    """The colour of the empty screen inside its corners, without what stands in front of it."""
    left, top, right, bottom = around(quad, frame, 0)
    inside = frame[top:bottom:3, left:right:3].reshape(-1, 3)
    if not len(inside):
        return np.zeros(3, np.float32)
    light = inside.min(axis=1)
    return np.median(inside[light >= np.percentile(light, 60)], 0).astype(np.float32)


def as_large(page, quad):
    """The page no larger than the screen shows it. A large page on a far screen breaks its small letters into dots."""
    across = max(np.linalg.norm(quad[1] - quad[0]), np.linalg.norm(quad[2] - quad[3]))
    down = max(np.linalg.norm(quad[3] - quad[0]), np.linalg.norm(quad[2] - quad[1]))
    share = max(across / page.width, down / page.height)
    if share >= 1:
        return page
    return page.resize((max(round(page.width * share), 1), max(round(page.height * share), 1)), Image.LANCZOS)


def past_the_rim(seen, quad):
    """Where the screen shows, with its rim judged by the screen just inside it. The dark frame would shine through as a grey line."""
    height, width = seen.shape
    centre, step = quad.mean(0), RIM / SPREAD
    inner = Image.new("L", (width, height), 0)
    ImageDraw.Draw(inner).polygon([tuple(corner) for corner in centre + (quad - centre) * RIM], fill=1)
    across, down = centre * (1 - step)
    inside = Image.fromarray(seen).transform(
        (width, height), Image.AFFINE, (step, 0, across, 0, step, down), Image.BILINEAR
    )
    return np.where(np.asarray(inner), seen, np.maximum(seen, np.asarray(inside)))


def lay_page(frame, page, quad, pull=0.0):
    """One page on one screen. `pull` 1 means that the page is in full view, in its own colours and with nothing in front."""
    white = screen_white(frame, quad)
    if white.min() < DARK and not pull:
        return frame
    centre = quad.mean(0)
    wide = centre + (quad - centre) * (1 + (SPREAD - 1) * (1 - pull**6))
    left, top, right, bottom = around(wide, frame, 4)
    if right <= left or bottom <= top:
        return frame
    region = frame[top:bottom, left:right]
    height, width = region.shape[:2]
    wide = wide - (left, top)
    page = as_large(page, wide)
    placed = page.transform((width, height), Image.PERSPECTIVE, warp(wide, box(page.size)), Image.BICUBIC)
    cover = Image.new("L", (width, height), 0)
    ImageDraw.Draw(cover).polygon([tuple(corner) for corner in wide], fill=255)
    cover = cover if pull == 1 else cover.filter(ImageFilter.GaussianBlur(1))
    seen = np.clip((region.min(axis=2) / max(white.min(), 1) - FRONT) / (SCREEN - FRONT), 0, 1)
    seen = (
        np.asarray(Image.fromarray((seen * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1)), np.float32) / 255
    )
    seen = past_the_rim(seen, quad - (left, top))
    share = (np.maximum(seen, pull) * np.asarray(cover, np.float32) / 255)[..., None]
    tint = white / 255 * (1 - pull) + pull
    frame[top:bottom, left:right] = region * (1 - share) + np.asarray(placed, np.float32) * tint * share
    return frame


def pull_at(share):
    """How far the camera has moved into the screen: nothing at first, then a soft start and a soft end."""
    moved = np.clip((share - HOLD) / (1 - HOLD), 0, 1)
    return float(moved * moved * (3 - 2 * moved))


def page_at(pages, moment):
    shown = [path for start, path in pages if start <= moment + 1e-6]
    return page_picture(shown[-1]) if shown else None


def composed(frame, quads, pages, into, pull):
    """One frame with its pages, seen from the place of the camera on its way into the screen."""
    picture = frame.astype(np.float32)
    height, width = frame.shape[:2]
    if into is not None and pull:
        goal = quads[into] + (box((width, height)) - quads[into]) * pull
        moved = Image.fromarray(frame).transform(
            (width, height), Image.PERSPECTIVE, warp(goal, quads[into]), Image.BICUBIC
        )
        terms = np.append(warp(quads[into], goal), 1).reshape(3, 3)
        picture = np.asarray(moved, np.float32).copy()
        quads = [through(terms, quad) for quad in quads]
    for number, (page, quad) in enumerate(zip(pages, quads, strict=True)):
        if page is not None:
            picture = lay_page(picture, page, quad, pull if number == into else 0.0)
    return np.clip(picture + 0.5, 0, 255).astype(np.uint8)


def through(terms, quad):
    """Corners after a perspective move."""
    placed = np.column_stack([quad, np.ones(4)]) @ terms.T
    return placed[:, :2] / placed[:, 2:]


def fitted(tracks, clip_size, size):
    """The corners in pixels of the output, where the clip covers the picture and its rest is cut off."""
    scale = max(size[0] / clip_size[0], size[1] / clip_size[1])
    shift = (np.array(size) - np.array(clip_size) * scale) / 2
    return [np.array(track) * scale + shift for track in tracks]


def read_show(path, screens):
    show = json.loads(path.read_text())
    if len(show["screens"]) != screens:
        raise SystemExit(f"{path} has pages for {len(show['screens'])} screens, and the corners are of {screens}")
    show["screens"] = [sorted((start, path.parent / name) for start, name in pages) for pages in show["screens"]]
    return show


def shown_frames(frames, tracks, show, rate):
    """Every frame with its pages, as the bytes that ffmpeg reads."""
    into = show.get("into")
    for number, frame in enumerate(frames):
        quads = [track[min(number, len(track) - 1)] for track in tracks]
        pages = [page_at(entries, number / rate) for entries in show["screens"]]
        pull = pull_at(number / max(len(frames) - 1, 1)) if into is not None else 0.0
        yield composed(frame, quads, pages, into, pull).tobytes()


def put(clip, corners_path, show_path, out, size):
    width, height, rate = facts(clip)
    found = json.loads(corners_path.read_text())
    size = size or (width // 2 * 2, height // 2 * 2)
    tracks = fitted(found["screens"], (width, height), size)
    show = read_show(show_path, len(tracks))
    if size[0] % 2 or size[1] % 2:
        raise SystemExit(f"{size[0]}x{size[1]}: both sides of a film have to be even")
    fill = f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase:flags=lanczos,crop={size[0]}:{size[1]}"
    frames = list(frames_of(clip, size, ["-vf", fill]))
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}"]
    command += ["-r", rate, "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p"]
    write_film(shown_frames(frames, tracks, show, rate), command, out)
    print(f"{out}: {len(frames)} frames, {len(tracks)} screens")


def pair(text, mark):
    first, second = text.split(mark)
    return int(first), int(second)


def quad_of(text):
    numbers = [float(number) for number in text.split(",")]
    if len(numbers) != 8:
        raise argparse.ArgumentTypeError("a screen has four corners, so eight numbers")
    return np.array(numbers).reshape(1, 4, 2)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    look = steps.add_parser("find")
    look.add_argument("clip", type=Path)
    look.add_argument("out", type=Path)
    place = look.add_mutually_exclusive_group(required=True)
    place.add_argument("--at", action="append", type=lambda text: pair(text, ","))
    place.add_argument("--corners", action="append", type=quad_of)
    look.add_argument("--locked", action="store_true")
    show = steps.add_parser("put")
    for name in ("clip", "corners_file", "show", "out"):
        show.add_argument(name, type=Path)
    show.add_argument("--size", type=lambda text: pair(text, "x"))
    options = parser.parse_args(arguments)
    ready(options.out, *(getattr(options, name, None) for name in ("clip", "corners_file", "show")))
    if options.step == "find" and options.corners:
        keep(options.clip, options.out, facts(options.clip)[:2], options.corners)
    elif options.step == "find":
        find(options.clip, options.out, options.at, options.locked)
    else:
        put(options.clip, options.corners_file, options.show, options.out, options.size)


if __name__ == "__main__":
    main()
