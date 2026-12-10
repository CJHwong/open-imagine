import pytest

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
