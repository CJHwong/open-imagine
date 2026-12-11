"""A stand-in ffmpeg and ffprobe for the H3 media tests, so the suite needs no media tools.

The first argument names the tool. ffmpeg only decodes pictures here: H3 writes its clips and
decodes its sound with PyAV, and the stand-in PyAV in the tests writes the same header that names
what arrived. As ffprobe, it reads that header back in ffprobe's JSON shape, and it counts packets
only when the command asks for them.

A source clip is the same header, naming its `frames`, `fps`, `width`, `height` and, when it has
sound, `channels` and `rate`. A command with `-vf` decodes its picture onto the canvas that the
filter crops to, at the filter's frame rate, as zeros, once the filter starts the picture at its
first frame. ffprobe with `-show_format` reports a clip's frame rate and its duration, or the
header's `container` seconds when it names them, and leaves out a sound it lacks. A track with no
`frames` has no picture, and its sound has `packets` packets, 1 by default. Asked for
`initial_padding`, it reports the sound's `padding`, 1024 by default. Asked for `nb_samples`, it
reports one frame per packet, each of `samples` samples, 1024 by default.
"""

import json
import sys

HEADER = b"\0\0\0\x18ftypfake"


def decode_picture(arguments: list[str]) -> None:
    if arguments[arguments.index("-i") + 1] != "pipe:0" or arguments[-1] != "pipe:1":
        sys.exit("fake ffmpeg: the clip must arrive on stdin and leave on stdout")
    data = sys.stdin.buffer.read()
    if not data.startswith(HEADER):
        sys.exit("fake ffmpeg: invalid clip")
    facts = json.loads(data[len(HEADER) :])
    start, _, filters = arguments[arguments.index("-vf") + 1].partition(",")
    if start != "setpts=PTS-STARTPTS":
        sys.exit("fake ffmpeg: the picture must start at its own first frame")
    rate, _, rest = filters.partition(",")
    width, height = map(int, rest.rpartition("crop=")[2].split(":"))
    frames = round(facts["frames"] / facts.get("fps", 24) * float(rate.removeprefix("fps=")))
    if "-frames:v" in arguments:
        frames = min(frames, int(arguments[arguments.index("-frames:v") + 1]))
    sys.stdout.buffer.write(bytes(frames * width * height * 3))


def ffmpeg(arguments: list[str]) -> None:
    if "-vf" in arguments:
        return decode_picture(arguments)
    sys.exit("fake ffmpeg: H3 writes its clips and reads its sound with PyAV, so ffmpeg only decodes pictures")


def ffprobe(arguments: list[str]) -> None:
    data = sys.stdin.buffer.read()
    if arguments[-1] != "pipe:0" or not data.startswith(HEADER):
        sys.exit("fake ffprobe: invalid data")
    facts = json.loads(data[len(HEADER) :])
    if "stream=initial_padding" in arguments:
        sound = [{"initial_padding": facts.get("padding", 1024)}] if facts.get("channels") else []
        print(json.dumps({"streams": sound}))
        return
    if "stream=sample_rate:frame=nb_samples" in arguments:
        rate = [{"sample_rate": str(facts["rate"])}] if facts.get("channels") else []
        frames = [{"nb_samples": facts.get("samples", 1024)}] * facts.get("packets", 1) if rate else []
        print(json.dumps({"streams": rate, "frames": frames}))
        return
    picture = {"codec_type": "video", "width": facts.get("width", 0), "height": facts.get("height", 0)}
    if "-count_packets" in arguments:
        picture["nb_read_packets"] = str(facts.get("frames", 0))
    # A track with no `frames` has no picture.
    streams = [picture] if "frames" in facts else []
    if facts.get("channels"):
        sound = {"codec_type": "audio", "sample_rate": str(facts["rate"]), "channels": facts["channels"]}
        if "-count_packets" in arguments:
            sound["nb_read_packets"] = str(facts.get("packets", 1))
        streams.append(sound)
    found = {"streams": streams}
    if "-show_format" in arguments:
        picture["avg_frame_rate"] = f"{facts.get('fps', 24)}/1"
        found["format"] = {"duration": str(facts.get("container", facts.get("frames", 0) / facts.get("fps", 24)))}
    print(json.dumps(found))


if __name__ == "__main__":
    (ffmpeg if sys.argv[1] == "ffmpeg" else ffprobe)(sys.argv[2:])
