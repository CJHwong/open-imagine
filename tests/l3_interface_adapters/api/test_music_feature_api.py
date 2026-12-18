"""JsonApi edge cases for Music plan, FLAC, examples and score tools."""

from typing import Any, cast

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.music_job import MusicResult
from studio.l3_interface_adapters.api.json_api import JsonApi


def fake_api(result):
    api: Any = cast(Any, JsonApi.__new__(JsonApi))
    api._readable = lambda operation_id, viewer="": {"id": operation_id, "status": "succeeded"}
    api.operation_result = lambda operation_id, viewer="": result
    return api


def test_operation_plan_refuses_non_music_and_falls_back_without_plan_metadata():
    with pytest.raises(InvalidJob, match="no Music plan"):
        fake_api({"images": []}).operation_plan("x")
    api: Any = fake_api(MusicResult(b"", 0, 48000, 7, score="X:1", metadata={"mode": "plan"}))
    assert api.operation_plan("x") == {
        "plan_version": 1,
        "kind": "music",
        "mode": "plan",
        "seed": 7,
        "score": "X:1",
        "seconds": 0,
    }


def test_music_flac_refuses_missing_wav_and_bad_wav(monkeypatch):
    with pytest.raises(InvalidJob, match="no Music audio"):
        fake_api(MusicResult(b"", 0, 48000, 7)).music_flac("x")
    with pytest.raises(InvalidJob, match="could not be encoded") as refused:
        fake_api(MusicResult(b"not a wav", 1, 48000, 7)).music_flac("x")
    assert refused.value.code == "music.flac"


def test_music_examples_normalizes_list_and_scalar_filters():
    api: Any = cast(Any, JsonApi.__new__(JsonApi))
    assert api.music_examples({"language": ["en"]})["count"] > 0
    assert api.music_examples({"language": []})["count"] == 200
    with pytest.raises(InvalidJob, match="Unknown example filter"):
        api.music_examples({"nope": "x"})
    with pytest.raises(InvalidJob, match="must be text"):
        api.music_examples({"language": 7})


def test_score_transform_reports_score_errors():
    api: Any = cast(Any, JsonApi.__new__(JsonApi))
    with pytest.raises(InvalidJob, match="whole number"):
        api.score_transform({"abc": "X:1\nK:C\nC|", "score_octaves": 3})
    with pytest.raises(InvalidJob, match="whole number"):
        api.score_transform({"abc": "X:1\nK:C\nC|", "score_semitones": True})
    # A structurally surprising score still transforms; the invalid value path is a bad shift.
    assert api.score_transform({"abc": "X:1\nK:C\nC|", "score_semitones": 0})["abc"].startswith("X:1")
