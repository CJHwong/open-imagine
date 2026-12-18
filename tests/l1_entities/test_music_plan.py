"""Music plan document tests."""

from studio.l1_entities.music_job import MusicJob, MusicResult
from studio.l1_entities.music_plan import PLAN_VERSION, plan_document


def test_plan_document_carries_inputs_and_result_fields():
    job = MusicJob("piano", "hello", 7, abc="X:1\nK:C\nC|", loop_depth=2, score_semitones=1)
    plain = plan_document(job)
    assert plain["plan_version"] == PLAN_VERSION and plain["kind"] == "music"
    assert plain["style"] == "piano" and plain["seed"] == 7 and plain["loop_depth"] == 2
    assert plain["score_semitones"] == 1 and "score" not in plain and "seconds" not in plain
    result = MusicResult(b"wav", 1.5, 48000, 7, score="X:1\nK:C\nC|")
    with_result = plan_document(job, result)
    assert with_result["score"] == "X:1\nK:C\nC|" and with_result["seconds"] == 1.5


def test_retake_plan_records_retake_inputs():
    job = MusicJob("", "", 8, mode="retake", retake_of="token", retake_seconds=30, retake_abc_prefix="C|")
    document = plan_document(job)
    assert document["mode"] == "retake" and document["retake_seconds"] == 30
    assert document["retake_abc_prefix"] == "C|"
