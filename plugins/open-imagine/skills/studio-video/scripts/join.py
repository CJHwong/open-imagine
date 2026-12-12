#!/usr/bin/env python3
"""Choose a cut on a shared frame timeline. No interpolation or audio splicing."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageChops, ImageStat


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(path):
    """Count decoded frames and reject timing that cannot use a frame offset."""
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_streams",
                "-show_entries",
                "frame=best_effort_timestamp:stream=width,height,avg_frame_rate,time_base",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    frames = info["frames"]
    if not info["streams"] or not frames:
        raise ValueError("A video stream with frames is required")
    stream = info["streams"][0]
    fps = Fraction(stream["avg_frame_rate"])
    tick = Fraction(stream["time_base"])
    start = frames[0]["best_effort_timestamp"]
    if fps <= 0 or any(
        abs((frame["best_effort_timestamp"] - start) * tick * fps - i) > Fraction(1, 10)
        for i, frame in enumerate(frames)
    ):
        raise ValueError("Use a constant frame rate before joining the clips")
    return (stream["width"], stream["height"], fps), len(frames)


def audio_length(path):
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=duration",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    if not data["streams"] or "duration" not in data["streams"][0]:
        raise ValueError("Expected a timed audio stream")
    return float(data["streams"][0]["duration"])


def samples(path, start, count, shape):
    width, height, _ = shape
    size = (max(1, round(128 * width / max(width, height))), max(1, round(128 * height / max(width, height))))
    stride = size[0] * size[1] * 3
    filters = f"trim=start_frame={start}:end_frame={start + count},scale={size[0]}:{size[1]}:flags=area,format=rgb24"
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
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
    )
    if len(data) != stride * count:
        raise ValueError("Incomplete overlap")
    return [Image.frombytes("RGB", size, data[i : i + stride]) for i in range(0, len(data), stride)]


def distance(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def rank(left, right, offset):
    """Compare aligned appearance and signed motion across each possible seam."""
    alignment = [distance(a, b) for a, b in zip(left, right, strict=True)]
    scores = []
    for k in range(1, len(left)):
        # Compare cut velocity with the original velocity on both sides.
        # Half scale lets signed channel differences fit into a byte.
        def delta(prev, cur):
            return ImageChops.subtract(cur, prev, scale=2, offset=128)

        cross = delta(left[k - 1], right[k])
        differences = [distance(cross, delta(seq[k - 1], seq[k])) for seq in (left, right)]
        motion = sum(differences)
        # Using neighboring increments penalizes a momentary pause or jump.
        neighbors = []
        if k >= 2:
            neighbors.append(distance(cross, delta(left[k - 2], left[k - 1])))
        if k + 1 < len(right):
            neighbors.append(distance(cross, delta(right[k], right[k + 1])))
        change = sum(neighbors) / len(neighbors) if neighbors else 0
        alignment_cost = (alignment[k - 1] + alignment[k]) / 2
        scores.append(
            dict(
                cut=offset + k,
                b_start=k,
                score=round(alignment_cost + motion + change, 5),
                appearance=round(alignment_cost, 5),
                motion=round(motion, 5),
                change=round(change, 5),
            )
        )
    return sorted(scores, key=lambda r: (r["score"], abs(2 * r["b_start"] - len(left)), r["cut"]))


def assemble(a, b, overlap, out, audio=None, cut=None):
    report = out.with_suffix(".json")
    if out.suffix.lower() != ".mp4":
        raise ValueError("Choose an MP4 destination")
    if out.exists() or report.exists():
        raise FileExistsError("Choose a fresh output and report name")
    inputs = [a, b] + ([audio] if audio else [])
    hashes = [digest(path) for path in inputs]
    shape, na = inspect(a)
    other, nb = inspect(b)
    if shape != other:
        raise ValueError("The two sources must have identical dimensions and frame rates")
    if not 2 <= overlap < min(na, nb):
        raise ValueError("Overlap must contain two or more frames and leave exclusive footage on both sides")
    offset = na - overlap
    frames = offset + nb
    fps = shape[2]
    duration = frames / float(fps)
    if audio and abs(audio_length(audio) - duration) > 0.001:
        raise ValueError(f"Provide one master recording matching {frames} frames at {fps} fps ({duration:.6f} seconds)")
    scores = rank(samples(a, offset, overlap, shape), samples(b, 0, overlap, shape), offset)
    n = scores[0]["cut"] if cut is None else cut
    if not offset < n < na:
        raise ValueError(f"Cut must be inside the overlap, from {offset + 1} through {na - 1}")
    k = n - offset
    clock = f"settb={fps.denominator}/{fps.numerator},setpts=N"
    graph = (
        f"[0:v:0]trim=end_frame={n},{clock}[a];[1:v:0]trim=start_frame={k},{clock}[b];"
        f"[a][b]concat=n=2:v=1:a=0,{clock}[v]"
    )
    args = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(a), "-i", str(b)]
    if audio:
        args.extend(["-i", str(audio)])
    args.extend(
        [
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
        ]
    )
    args.extend(["-map", "2:a:0", "-c:a", "aac", "-b:a", "256k"] if audio else ["-an"])
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        movie = Path(tmp) / "join.mp4"
        subprocess.run([*args, "-movflags", "+faststart", str(movie)], check=True)
        if inspect(movie) != (shape, frames) or (audio and abs(audio_length(movie) - duration) > 0.01):
            raise ValueError("Output failed frame or audio verification")
        if hashes != [digest(path) for path in inputs]:
            raise ValueError("An input changed during the edit")
        result = dict(
            cut=n,
            b_start=k,
            frames=frames,
            fps=str(fps),
            overlap=overlap,
            selection="auto" if cut is None else "manual",
            sources=[a.name, b.name],
            audio=audio.name if audio else None,
            sha256=digest(movie),
            input_sha256=hashes,
            candidates=scores,
        )
        staged = Path(tmp) / "join.json"
        staged.write_text(json.dumps(result, indent=2) + "\n")
        os.link(movie, out)
        try:
            os.link(staged, report)
        except OSError:
            out.unlink()
            raise
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--overlap", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cut", type=int, help="first output frame from B, zero-based")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audio", type=Path)
    group.add_argument("--silent", action="store_true")
    args = parser.parse_args()
    try:
        result = assemble(args.a, args.b, args.overlap, args.out, args.audio, args.cut)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"Review A[{result['cut'] - 1}] to B[{result['b_start']}], {result['frames']} frames total. {args.out}")


if __name__ == "__main__":
    main()
