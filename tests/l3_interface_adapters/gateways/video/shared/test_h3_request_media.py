import pytest

from studio.l1_entities.errors import UnreadableImage
from studio.l1_entities.reference import AUDIO, DRIVE, PICTURE, REFERENCE, VIDEO
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import ReferenceFacts
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import request_media


def test_untyped_and_keyframe_entries_are_keyframes_and_pictures_lead_the_listed_ones():
    media = request_media(
        {
            "pictures": [{"data": "p"}],
            "references": [
                {"frame_index": 0},
                {"kind": "keyframe", "frame_index": 9},
                {"kind": VIDEO, "data": "c", "with_sound": True},
                {"kind": PICTURE, "data": "q"},
                {"kind": AUDIO, "data": "s"},
            ],
        },
        DRIVE,
    )
    assert media is not None
    assert media.keyframes == 2
    assert [facts.kind for facts in media.references] == [PICTURE, VIDEO, PICTURE, AUDIO]
    assert (media.pictures, media.clips, media.sounds, media.sound_track) == (2, 1, 1, None)
    assert media.references[1].sound


def test_metadata_on_an_entry_is_read_and_a_bad_value_is_left_out():
    media = request_media(
        {
            "references": [
                {"kind": VIDEO, "width": 1920, "height": 1080, "seconds": 2.5, "with_sound": True, "has_audio": False},
                {"kind": PICTURE, "width": 640, "height": True, "seconds": -1},
                {"kind": AUDIO, "seconds": "3"},
            ]
        },
        DRIVE,
    )
    assert media is not None
    assert media.references == (
        ReferenceFacts(VIDEO, 1920, 1080, 2.5, sound=False),
        ReferenceFacts(PICTURE),
        ReferenceFacts(AUDIO),
    )


@pytest.mark.parametrize(
    "payload",
    (
        {"references": "still"},
        {"pictures": {"data": "p"}},
        {"references": ["still"]},
        {"references": [{"kind": "smell"}]},
    ),
)
def test_a_shape_this_cannot_read_has_no_media(payload):
    assert request_media(payload, DRIVE) is None


@pytest.mark.parametrize(
    ("payload", "default", "track"),
    (
        ({}, REFERENCE, None),
        ({"audio": {"data": "t"}}, DRIVE, None),
        ({"audio": {"data": "t"}}, REFERENCE, ReferenceFacts(AUDIO)),
        ({"audio": {"data": "t", "role": DRIVE}}, REFERENCE, None),
        ({"audio": {"data": "t", "role": REFERENCE, "seconds": 4.0}}, DRIVE, ReferenceFacts(AUDIO, seconds=4.0)),
        ({"audio": "t"}, REFERENCE, ReferenceFacts(AUDIO)),
        ({"has_audio": True}, REFERENCE, ReferenceFacts(AUDIO)),
        ({"has_audio": True}, DRIVE, None),
        ({"has_audio": True, "audio_role": REFERENCE}, DRIVE, ReferenceFacts(AUDIO)),
        ({"has_audio": True, "audio_role": DRIVE}, REFERENCE, None),
        ({"has_audio": True, "audio_role": REFERENCE, "audio": {"role": DRIVE}}, DRIVE, None),
    ),
)
def test_a_track_adds_rows_in_the_reference_role_only(payload, default, track):
    media = request_media(payload, default)
    assert media is not None and media.sound_track == track


# -- the facts a runtime decodes at Run ---------------------------------------------------------

import base64  # noqa: E402
import io  # noqa: E402
import struct  # noqa: E402
import zlib  # noqa: E402

from PIL import Image  # noqa: E402

from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import (  # noqa: E402
    ClipFacts,
    with_decoded_facts,
)


def png(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height)).save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_pictures_take_their_size_from_their_header_and_clips_and_the_source_from_the_probe():
    asked = []

    def probe(clips, sounds, longest):
        asked.append((clips, sounds, longest))
        return [ClipFacts(1920, 1080, 2.5, True), None, ClipFacts(512, 288, 73 / 24, False)], []

    payload = {
        "mode": "edit",
        "pictures": [{"name": "a", "image": png(40, 30)}],
        "references": [
            {"frame_index": 0, "image": png(8, 8)},
            {"kind": "picture", "image": png(30, 40)},
            {"kind": "video", "data": "Y2xpcA=="},
            {"kind": "video", "data": "YnJva2Vu"},
            {"kind": "picture", "image": "bm90IGFuIGltYWdl"},
        ],
        "source": {"name": "s.mp4", "data": "c291cmNl"},
    }
    decoded = with_decoded_facts(payload, probe, REFERENCE)

    assert asked == [(["Y2xpcA==", "YnJva2Vu", "c291cmNl"], [], None)]
    pictures, references = decoded["pictures"], decoded["references"]
    assert isinstance(pictures, list) and isinstance(references, list)
    assert pictures[0] | {"image": ""} == {"name": "a", "image": "", "width": 40, "height": 30}
    first, picture, clip, broken, unreadable = references
    # A keyframe takes its size too: a Remake sends it again as a picture.
    assert (first["width"], first["height"]) == (8, 8) and (picture["width"], picture["height"]) == (30, 40)
    assert (clip["width"], clip["height"], clip["seconds"], clip["has_audio"]) == (1920, 1080, 2.5, True)
    assert "width" not in broken and "width" not in unreadable
    assert (decoded["source_width"], decoded["source_height"], decoded["source_frames"]) == (512, 288, 73)
    assert decoded["source_has_audio"] is False
    # The request itself is left as it was.
    assert "width" not in payload["references"][1]


def test_a_run_without_a_clip_a_source_or_a_sound_asks_no_probe():
    def probe(clips, sounds, longest):
        raise AssertionError("nothing to probe")

    payload = {"references": [{"kind": "audio", "name": "s"}], "pictures": "odd", "audio": "odd"}
    assert with_decoded_facts(payload, probe, REFERENCE) == payload
    assert with_decoded_facts({"source": {"result_id": "r"}}, probe, REFERENCE) == {"source": {"result_id": "r"}}
    # A driving track adds no rows, so it is not read.
    drive = {"audio": {"data": "dHJhY2s=", "role": "drive", "seconds": 4.0}}
    assert with_decoded_facts(drive, probe, REFERENCE) == {"audio": {"data": "dHJhY2s=", "role": "drive"}}


def test_a_source_the_probe_cannot_read_keeps_no_facts():
    decoded = with_decoded_facts(
        {"source": {"data": "c291cmNl"}}, lambda clips, sounds, longest: ([None], []), REFERENCE
    )
    assert "source_width" not in decoded


def test_a_picture_entry_without_an_image_or_of_another_shape_keeps_no_facts():
    payload = {"pictures": ["odd", {"name": "b"}], "references": [{"kind": "picture", "image": 7}]}

    assert with_decoded_facts(payload, lambda clips, sounds, longest: ([], []), REFERENCE) == payload


def png_header(width, height):
    """A PNG that holds only its header: Pillow reads the size from it without the pixels."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    return base64.b64encode(b"\x89PNG\r\n\x1a\n" + header + chunk(b"IDAT", b"")).decode("ascii")


@pytest.mark.parametrize("field", ("pictures", "references"))
def test_a_picture_header_past_pillows_pixel_limit_is_refused_as_unreadable_not_a_crash(field):
    """The controller answered this with a 400 before the recheck at Run read headers; a
    DecompressionBombError that escaped here became a 500."""
    entry = {"image": png_header(20_000, 20_000)} | ({"kind": "picture"} if field == "references" else {})

    with pytest.raises(UnreadableImage, match=r"^Could not read that image\.$"):
        with_decoded_facts({field: [entry]}, lambda clips, sounds, longest: ([], []), REFERENCE)
