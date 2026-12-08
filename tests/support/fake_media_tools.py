"""A stand-in ffmpeg and ffprobe for the H3 media tests, so the suite needs no media tools.

The first argument names the tool. ffmpeg only decodes here: H3 writes its clips with PyAV, and
the stand-in PyAV in the tests writes the same header that names what arrived. As ffprobe, it
reads that header back in ffprobe's JSON shape, and it counts packets only when the command asks
for them.

A command that asks for `f32le` decodes a track from stdin. Each 1000 bytes of the track are one
second, and the answer is stereo float32 with a ramp on the left and its negative on the right.
`-ss` and `-t` cut it as they do in ffmpeg. An MP4 whose `moov` index follows its `mdat` data
gives no samples, as it does in ffmpeg on a pipe, because a pipe cannot go back to the data.
ffmpeg reports "partial file" there and still exits 0.

A source clip is the same header, naming its `frames`, `fps`, `width`, `height` and, when it has
sound, `channels` and `rate`. A command with `-vf` decodes its picture onto the canvas that the
filter crops to, at the filter's frame rate, as zeros. ffprobe with
`-show_format` reports a clip's frame rate and its duration, or the header's `container` seconds
when it names them, and leaves out a sound it lacks.
"""

import json
import struct
import sys

HEADER = b"\0\0\0\x18ftypfake"


def decode(arguments: list[str]) -> None:
    inputs = [arguments[index + 1] for index, value in enumerate(arguments) if value == "-i"]
    if inputs != ["pipe:0"] or arguments[-1] != "pipe:1" or arguments[arguments.index("-ac") + 1] != "2":
        sys.exit("fake ffmpeg: the track must arrive on stdin and leave as stereo on stdout")
    track = sys.stdin.buffer.read()
    if track[4:8] == b"ftyp" and 0 <= track.find(b"mdat") < track.find(b"moov"):
        print("fake ffmpeg: partial file", file=sys.stderr)
        return
    rate = int(arguments[arguments.index("-ar") + 1])
    start = float(arguments[arguments.index("-ss") + 1]) if "-ss" in arguments else 0.0
    seconds = max(0.0, len(track) / 1000 - start)
    if "-t" in arguments:
        seconds = min(seconds, float(arguments[arguments.index("-t") + 1]))
    count = round(seconds * rate)
    left = [index / rate for index in range(count)]
    sys.stdout.buffer.write(struct.pack(f"<{2 * count}f", *(value for sample in left for value in (sample, -sample))))


def decode_picture(arguments: list[str]) -> None:
    if arguments[arguments.index("-i") + 1] != "pipe:0" or arguments[-1] != "pipe:1":
        sys.exit("fake ffmpeg: the clip must arrive on stdin and leave on stdout")
    data = sys.stdin.buffer.read()
    if not data.startswith(HEADER):
        sys.exit("fake ffmpeg: invalid clip")
    facts = json.loads(data[len(HEADER) :])
    rate, _, rest = arguments[arguments.index("-vf") + 1].partition(",")
    width, height = map(int, rest.rpartition("crop=")[2].split(":"))
    frames = round(facts["frames"] / facts.get("fps", 24) * float(rate.removeprefix("fps=")))
    if "-frames:v" in arguments:
        frames = min(frames, int(arguments[arguments.index("-frames:v") + 1]))
    sys.stdout.buffer.write(bytes(frames * width * height * 3))


def ffmpeg(arguments: list[str]) -> None:
    if "f32le" in arguments:
        return decode(arguments)
    if "-vf" in arguments:
        return decode_picture(arguments)
    sys.exit("fake ffmpeg: H3 writes its clips with PyAV, so ffmpeg only decodes")


def ffprobe(arguments: list[str]) -> None:
    data = sys.stdin.buffer.read()
    if arguments[-1] != "pipe:0" or not data.startswith(HEADER):
        sys.exit("fake ffprobe: invalid data")
    facts = json.loads(data[len(HEADER) :])
    picture = {"codec_type": "video", "width": facts["width"], "height": facts["height"]}
    if "-count_packets" in arguments:
        picture["nb_read_packets"] = str(facts["frames"])
    streams = [picture]
    if facts.get("channels"):
        streams.append({"codec_type": "audio", "sample_rate": str(facts["rate"]), "channels": facts["channels"]})
    found = {"streams": streams}
    if "-show_format" in arguments:
        picture["avg_frame_rate"] = f"{facts.get('fps', 24)}/1"
        found["format"] = {"duration": str(facts.get("container", facts["frames"] / facts.get("fps", 24)))}
    print(json.dumps(found))


if __name__ == "__main__":
    (ffmpeg if sys.argv[1] == "ffmpeg" else ffprobe)(sys.argv[2:])
