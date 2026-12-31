"""What remake.py, screens.py and narrate.py share: no output over an input, no half film, and ffmpeg's own words when it fails."""

import contextlib
import json
import subprocess
from fractions import Fraction


def run(command, about):
    """The output of a command, or a stop that names the file and says what ffmpeg said."""
    done = subprocess.run([str(word) for word in command], capture_output=True)
    if done.returncode:
        raise SystemExit(f"{about}: {done.stderr.decode(errors='replace').strip() or 'ffmpeg failed'}")
    return done.stdout


def ready(out, *inputs):
    """Make the folder of an output. Refuse an output that is one of the inputs, because ffmpeg would destroy it."""
    for source in inputs:
        if source and out.exists() and source.exists() and out.samefile(source):
            raise SystemExit(f"{out} is also an input. Give the result another name")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def picture_facts(film, *more, count=False):
    """What ffprobe knows of the picture, with the size as it is shown: a phone stores a tall film lying down."""
    fields = ",".join(("width", "height", "r_frame_rate", *more))
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", *(["-count_packets"] if count else [])]
    command += ["-show_entries", f"stream={fields}:stream_side_data=rotation", "-of", "json", film]
    streams = json.loads(run(command, film))["streams"]
    if not streams:
        raise SystemExit(f"{film} has no picture")
    stream = streams[0]
    turned = any(round(entry.get("rotation", 0)) % 180 for entry in stream.get("side_data_list", []))
    size = (stream["height"], stream["width"]) if turned else (stream["width"], stream["height"])
    return stream | {"width": size[0], "height": size[1], "rate": Fraction(stream["r_frame_rate"])}


def write_film(frames, command, out):
    """Send raw frames to ffmpeg. The film gets its name only when it is whole, so a failed run destroys nothing."""
    part = out.with_name(f"{out.stem}.part{out.suffix}")
    writer = subprocess.Popen([*map(str, command), str(part)], stdin=subprocess.PIPE)
    try:
        # When ffmpeg stops early the pipe breaks. Its exit code below says so, and its message is already on the screen.
        with contextlib.suppress(BrokenPipeError):
            for frame in frames:
                writer.stdin.write(frame)
        with contextlib.suppress(BrokenPipeError):
            writer.stdin.close()
        if writer.wait():
            raise SystemExit(f"ffmpeg could not write {out}")
        part.replace(out)
    finally:
        if writer.poll() is None:
            writer.kill()
            writer.wait()
        with contextlib.suppress(BrokenPipeError):
            writer.stdin.close()
        part.unlink(missing_ok=True)
