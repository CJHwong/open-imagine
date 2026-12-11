import base64
import json

import pytest

from studio.l1_entities.errors import InvalidJob, OperationMissing
from studio.l1_entities.music_job import MusicResult
from studio.l1_entities.video_job import VideoResult
from studio.l1_entities.voice_job import SpeechResult
from studio.l3_interface_adapters.api import result_media
from studio.l3_interface_adapters.api.result_media import ORIGINS, ResultReads, reference_record, resolve_request

MP4 = b"\x00\x00\x00\x18ftypmp42"
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "
PNG = b"\x89PNG\r\n\x1a\nfake"


def encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def image_result(*images: bytes):
    return {"images": [{"png_base64": encoded(image), "width": 8, "height": 8} for image in images]}


RESULTS = {
    "clip": VideoResult(MP4, 8, 8, 1, 24, 1),
    "voice": SpeechResult(WAV, 1.0, 24000, 1, 8),
    "song": MusicResult(WAV + b"m", 1.0, 44100, 1),
    "still": image_result(PNG),
    "chain": image_result(PNG, PNG + b"2"),
    "rewrite": {"prompt": "longer"},
}


class Reader:
    """The results one caller may read, and every read it was asked for."""

    def __init__(self, results=None, items=None):
        self.results = RESULTS if results is None else results
        self.items = items or {}
        self.reads = []

    def __call__(self, operation_id, item):
        self.reads.append((operation_id, item))
        if item is not None:
            if (operation_id, item) not in self.items:
                raise OperationMissing("This batch item has no retained result.")
            return self.items[operation_id, item]
        if operation_id not in self.results:
            raise OperationMissing("The operation expired or does not exist.")
        return self.results[operation_id]


def test_every_medium_can_name_an_earlier_result_and_keeps_its_own_fields():
    request = {
        "prompt": "a kite",
        "pictures": [{"result_id": "still"}],
        "references": [
            {"kind": "video", "result_id": "clip", "with_sound": True},
            {"kind": "picture", "name": "cast.png", "image": encoded(PNG)},
            {"kind": "audio", "result_id": "song"},
            {"result_id": "still", "frame_index": 0, "strength": 0.8},
        ],
        "audio": {"result_id": "voice", "role": "drive", "start_seconds": 1.5},
        "source": {"result_id": "clip"},
    }

    resolved = resolve_request(request, Reader())

    assert resolved["pictures"] == [{"name": "still.png", "image": encoded(PNG)}]
    assert resolved["references"] == [
        {"kind": "video", "with_sound": True, "name": "clip.mp4", "data": encoded(MP4)},
        {"kind": "picture", "name": "cast.png", "image": encoded(PNG)},
        {"kind": "audio", "name": "song.wav", "data": encoded(WAV + b"m")},
        {"frame_index": 0, "strength": 0.8, "name": "still.png", "image": encoded(PNG)},
    ]
    assert resolved["audio"] == {"role": "drive", "start_seconds": 1.5, "name": "voice.wav", "data": encoded(WAV)}
    assert resolved["source"] == {"name": "clip.mp4", "data": encoded(MP4)}
    assert resolved[ORIGINS] == {
        "source": {"result_id": "clip"},
        "audio": {"result_id": "voice"},
        "pictures": [{"result_id": "still"}],
        "references": [{"result_id": "clip"}, None, {"result_id": "song"}, {"result_id": "still"}],
    }
    assert "result_id" not in json.dumps({key: value for key, value in resolved.items() if key != ORIGINS})


def test_a_body_that_names_no_result_reads_nothing_and_carries_no_origins():
    reader = Reader()
    request = {"prompt": "a", "references": [{"kind": "picture", "name": "a.png", "image": "AAAA"}]}

    assert resolve_request(request, reader) == request
    assert reader.reads == []


def test_a_client_cannot_send_origins_of_its_own():
    forged = {"references": [{"result_id": "someone-elses"}]}

    assert ORIGINS not in resolve_request({"prompt": "a", ORIGINS: forged}, Reader())
    resolved = resolve_request({"source": {"result_id": "clip"}, ORIGINS: forged}, Reader())
    assert resolved[ORIGINS] == {"source": {"result_id": "clip"}}


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("source", {"result_id": "voice"}, "holds no video clip. Name a finished video operation"),
        ("references", [{"kind": "video", "result_id": "still"}], "reference clip names a video result"),
        ("references", [{"kind": "audio", "result_id": "clip"}], "audio reference names a voice or music result"),
        ("audio", {"result_id": "still"}, "audio track names a voice or music result"),
        ("pictures", [{"result_id": "song"}], "picture names an image result"),
        ("references", [{"kind": "picture", "result_id": "rewrite"}], "picture names an image result"),
        ("references", [{"result_id": "clip", "frame_index": 0}], "keyframe names an image result"),
        ("references", [{"kind": "source", "result_id": "clip"}], "A 'source' reference cannot name"),
        ("references", [{"kind": ["video"], "result_id": "clip"}], "^A that kind of reference cannot name an"),
        ("references", [{"kind": {"a": 1}, "result_id": "clip"}], "^A that kind of reference cannot name an"),
        ("references", [{"kind": "x" * 33, "result_id": "clip"}], "^A that kind of reference cannot name an"),
    ],
)
def test_a_result_must_hold_the_medium_its_kind_takes(field, value, message):
    with pytest.raises(InvalidJob, match=message):
        resolve_request({field: value}, Reader())


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"result_id": "clip", "data": "AAAA"}, "names a result or carries data, not both"),
        ({"result_id": "still", "kind": "picture", "image": "AAAA"}, "names a result or carries data, not both"),
        ({"result_id": ""}, "result_id must be an operation id"),
        ({"result_id": 7}, "result_id must be an operation id"),
        ({"result_id": "chain", "kind": "picture", "item": 0}, "item must be a whole number from 1"),
        ({"result_id": "chain", "kind": "picture", "item": True}, "item must be a whole number from 1"),
    ],
)
def test_a_named_result_is_checked_before_it_is_read(value, message):
    reader = Reader()

    with pytest.raises(InvalidJob, match=message):
        resolve_request({"references": [value]}, reader)
    assert reader.reads == []


def test_a_result_of_several_images_needs_its_item():
    picked = resolve_request({"pictures": [{"result_id": "chain", "item": 2}]}, Reader())

    assert picked["pictures"][0]["image"] == encoded(PNG + b"2")
    assert picked[ORIGINS]["pictures"] == [{"result_id": "chain", "item": 2}]
    with pytest.raises(InvalidJob, match=r"holds 2 items\. Name one with item, from 1\.$"):
        resolve_request({"pictures": [{"result_id": "chain"}]}, Reader())
    with pytest.raises(InvalidJob, match=r"holds 2 items\. Name one with item, from 1 to 2\."):
        resolve_request({"pictures": [{"result_id": "chain", "item": 3}]}, Reader())


def test_a_result_of_one_medium_takes_item_one_or_none():
    assert resolve_request({"source": {"result_id": "clip", "item": 1}}, Reader())["source"]["name"] == "clip.mp4"
    with pytest.raises(InvalidJob, match="holds one medium"):
        resolve_request({"source": {"result_id": "clip", "item": 2}}, Reader())


def test_a_batch_result_reads_the_item_it_names():
    manifest = {"items": [{"index": 1}, {"index": 2}], "batch_total": 2}
    reader = Reader({"batch": manifest}, {("batch", 2): RESULTS["clip"], ("batch", 1): image_result(PNG)})

    resolved = resolve_request({"source": {"result_id": "batch", "item": 2}}, reader)

    assert resolved["source"]["data"] == encoded(MP4)
    assert reader.reads == [("batch", None), ("batch", 2)]
    assert resolve_request({"pictures": [{"result_id": "batch", "item": 1}]}, reader)["pictures"][0]["image"]
    with pytest.raises(InvalidJob, match="holds 2 items"):
        resolve_request({"source": {"result_id": "batch"}}, reader)


def test_a_batch_of_one_needs_no_item():
    reader = Reader({"batch": {"items": [{}], "batch_total": 1}}, {("batch", 1): RESULTS["clip"]})

    assert resolve_request({"source": {"result_id": "batch"}}, reader)["source"]["data"] == encoded(MP4)


def test_a_missing_result_answers_as_missing():
    with pytest.raises(OperationMissing, match="expired or does not exist"):
        resolve_request({"references": [{"kind": "video", "result_id": "gone"}]}, Reader())


def test_one_body_names_a_bounded_number_of_results_before_any_read():
    reader = Reader()
    many = [{"kind": "video", "result_id": "clip"}] * result_media.RESULT_LIMIT

    resolve_request({"references": many}, reader)
    reader.reads.clear()
    with pytest.raises(InvalidJob, match=f"at most {result_media.RESULT_LIMIT} earlier results"):
        resolve_request({"references": many, "source": {"result_id": "clip"}}, reader)
    assert reader.reads == []


def test_one_result_past_the_clip_limit_is_refused(monkeypatch):
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(MP4) - 1)

    with pytest.raises(InvalidJob, match="The reference clip is larger than 64 MB"):
        resolve_request({"references": [{"kind": "video", "result_id": "clip"}]}, Reader())


def test_the_results_of_one_body_share_one_budget(monkeypatch):
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(WAV) + len(MP4))
    reader = Reader()
    both = [{"kind": "video", "result_id": "clip"}, {"kind": "audio", "result_id": "voice"}]

    assert len(resolve_request({"references": both}, reader)["references"]) == 2
    with pytest.raises(InvalidJob, match="earlier results one video run reads add up to more than 64 MB"):
        resolve_request({"references": both, "audio": {"result_id": "song"}}, reader)


def test_a_result_named_again_is_read_once_and_counted_once(monkeypatch):
    monkeypatch.setattr(result_media, "RESULT_BYTES", len(MP4))
    reader = Reader()
    reads = ResultReads(reader)
    twice = [{"kind": "video", "result_id": "clip"}] * 2

    resolved = resolve_request({"references": twice, "source": {"result_id": "clip"}}, reads)
    again = resolve_request({"source": {"result_id": "clip"}}, reads)

    assert resolved["source"] == again["source"] == {"name": "clip.mp4", "data": encoded(MP4)}
    assert resolved["references"][0]["data"] is resolved["references"][1]["data"] is again["source"]["data"]
    assert reader.reads == [("clip", None)]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("source", {"result_id": "clip", "bogus": 1}, "A source names a result or carries data, not both."),
        ("source", {"result_id": "clip", "name": "a.mp4"}, "A source names a result or carries data, not both."),
        ("source", {"result_id": "clip", "with_sound": True}, "A source names a result or carries data, not both."),
        ("audio", {"result_id": "voice", "bogus": 1}, "An audio track that names a result takes no bogus."),
        ("pictures", [{"result_id": "still", "frame_index": 0}], "A picture that names a result takes no frame_index."),
        # A plan describes a result picture by its size; a run names it and reads the size off it.
        (
            "references",
            [{"kind": "picture", "result_id": "still", "width": 910, "height": 512}],
            "A picture that names a result takes no height, width.",
        ),
        ("pictures", [{"result_id": "still", "width": 910}], "A picture that names a result takes no width."),
        (
            "references",
            [{"kind": "video", "result_id": "clip", "name": "a"}],
            "reference clip that names a result takes no name.",
        ),
        ("references", [{"kind": "audio", "result_id": "voice", "role": "drive"}], "takes no role."),
        (
            "references",
            [{"result_id": "still", "with_sound": True, "x": 1}],
            "keyframe that names a result takes no with_sound, x.",
        ),
    ],
)
def test_a_named_result_carries_only_the_keys_its_place_takes(field, value, message):
    reader = Reader()

    with pytest.raises(InvalidJob, match=message):
        resolve_request({field: value}, reader)
    assert reader.reads == []


def test_the_record_names_each_medium_its_place_and_its_origin():
    request = resolve_request(
        {
            "pictures": [{"name": "cast.png", "image": encoded(PNG)}],
            "references": [
                {"result_id": "still", "frame_index": 0, "strength": 0.8},
                {"kind": "video", "result_id": "clip", "with_sound": True},
                {"kind": "video", "name": "walk.mp4", "data": encoded(MP4)},
                {"kind": "audio", "result_id": "voice"},
            ],
            "audio": {"name": "drum.wav", "data": encoded(WAV), "start_seconds": 2},
            "source": {"result_id": "clip"},
            "clip": {"name": "edit.mp4", "data": encoded(MP4)},
        },
        Reader(),
    )

    record = reference_record(request, "drive")

    assert record == [
        {"field": "pictures", "position": 0, "kind": "picture", "origin": "upload"},
        {
            "field": "references",
            "position": 0,
            "kind": "keyframe",
            "frame_index": 0,
            "strength": 0.8,
            "origin": "result",
            "id": "still",
        },
        {"field": "references", "position": 1, "kind": "video", "with_sound": True, "origin": "result", "id": "clip"},
        {
            "field": "references",
            "position": 2,
            "kind": "video",
            "with_sound": False,
            "origin": "upload",
        },
        {"field": "references", "position": 3, "kind": "audio", "origin": "result", "id": "voice"},
        {
            "field": "audio",
            "kind": "audio",
            "role": "drive",
            "origin": "upload",
            "start_seconds": 2,
        },
        {"field": "source", "kind": "source", "origin": "result", "id": "clip"},
        {"field": "clip", "kind": "clip", "origin": "upload"},
    ]
    text = json.dumps(record)
    for secret in (encoded(PNG), encoded(MP4), encoded(WAV), "cast.png", "walk.mp4", "drum.wav", "/"):
        assert secret not in text


def test_the_record_keeps_the_item_a_result_was_read_from():
    request = resolve_request({"pictures": [{"result_id": "chain", "item": 2}]}, Reader())

    assert reference_record(request) == [
        {"field": "pictures", "position": 0, "kind": "picture", "origin": "result", "id": "chain", "item": 2}
    ]


def test_an_upload_is_recorded_by_its_origin_alone():
    record = reference_record({"references": [{"kind": "video", "name": "a", "data": encoded(MP4)}, "junk"]})

    assert record == [{"field": "references", "position": 0, "kind": "video", "with_sound": False, "origin": "upload"}]
    assert reference_record({"prompt": "a", "references": "junk"}) == []
