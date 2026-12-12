#!/usr/bin/env python3
"""Find possible extra horizontal rails in a visible, backlit one-rail crop.

Inspect a short, fixed region with bright panes above and below one dark
horizontal divider. Counts are hints for visual review. A person's head,
a moving frame, or another object entering the crop can also create bands.
"""

import argparse
import json
import re
import subprocess
from itertools import groupby

from PIL import Image, ImageFilter


def bands(crop, threshold=130, thickness=8):
    """Count columns with one or more and two or more dark bars between bright runs."""
    if not 0 < threshold < 256 or thickness < 1:
        raise ValueError("Expected a threshold of 1 to 255 and a positive band thickness")
    image = crop.convert("L").filter(ImageFilter.BoxBlur(2)).transpose(Image.Transpose.TRANSPOSE)
    w, h = image.size
    pixels = image.point([int(i >= threshold) for i in range(256)]).tobytes()
    one = two = 0
    run = re.compile(rb"(.)\1{" + str(thickness - 1).encode() + rb",}", re.DOTALL)
    for i in range(0, w * h, w):
        column = pixels[i : i + w]
        # Ignore posts and dark foreground that reach the top of the crop.
        if sum(column[: 3 * thickness]) < 2 * thickness:
            continue
        # Merge like runs separated only by noise. Count dark runs bounded by light.
        runs = b"".join(value for value, _ in groupby(m[1] for m in run.finditer(column)))
        count = runs.strip(b"\x00").count(b"\x00")
        one += count >= 1
        two += count >= 2
    return one, two


def audit(path, roi, start, frames, threshold=130, thickness=8, columns=40):
    x, y, width, height = roi
    if min(x, y, start) < 0 or min(columns, frames, thickness) < 1 or columns > width or height < 5 * thickness:
        raise ValueError("Check the region, frame range, band thickness and minimum column count")
    # FFmpeg silently slides an out-of-bounds crop back into the frame.
    probe = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "json",
        str(path),
    ]
    streams = json.loads(subprocess.check_output(probe))["streams"]
    if not streams or x + width > streams[0]["width"] or y + height > streams[0]["height"]:
        raise ValueError("Region must lie inside the video frame")
    filters = f"trim=start_frame={start}:end_frame={start + frames},format=gray,crop={width}:{height}:{x}:{y}"
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-noautorotate",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-vf",
        filters,
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    raw = subprocess.check_output(command)
    stride = width * height
    if len(raw) != stride * frames:
        raise ValueError("Requested frame range not present in the clip")
    result = {"possible_extra_rail": [], "insufficient_visibility": [], "peak_columns": 0}
    for i in range(frames):
        crop = Image.frombytes("L", (width, height), raw[i * stride : (i + 1) * stride])
        visible, extra = bands(crop, threshold, thickness)
        if visible < columns:
            result["insufficient_visibility"].append(i + start)
        if extra >= columns:
            result["possible_extra_rail"].append(i + start)
        result["peak_columns"] = max(result["peak_columns"], extra)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip")
    parser.add_argument("--roi", nargs=4, type=int, required=True, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--start-frame", type=int, default=0)
    parser.add_argument("--frames", type=int, required=True)
    parser.add_argument("--threshold", type=int, default=130)
    parser.add_argument("--thickness", type=int, default=8)
    parser.add_argument("--columns", type=int, default=40)
    args = parser.parse_args()
    print(
        json.dumps(
            audit(args.clip, args.roi, args.start_frame, args.frames, args.threshold, args.thickness, args.columns)
        )
    )


if __name__ == "__main__":
    main()
