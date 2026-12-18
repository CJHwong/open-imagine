"""Controller validation for retake, loop depth and score shifts."""

from dataclasses import replace

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.music_capabilities import MusicCapabilities
from studio.l3_interface_adapters.controllers.music_controller import music_job

CAPS = MusicCapabilities(
    "ace_music_v1_flash",
    "ACE",
    "MLX 4-bit",
    modes=("generate", "plan", "transcribe", "cover"),
    planning_modes=("full", "off"),
    default_planning="full",
    max_text_characters=4096,
    cfg_scale_range=(1.0, 20.0),
    plan_controls=True,
    duration_range=(0.08, 600.0),
    streaming=True,
    retake=True,
    loop_depths=(1, 2, 3),
    default_loop_depth=2,
    score_tools=True,
    prompt_examples=True,
)
SCORE = 'X:1\nK:C\n"C"CDEF|\n'


def payload(**values):
    return {"style": "piano", "lyrics": "hello", "seed": 7, **values}


def test_defaults_for_loop_depth_and_shifts():
    job = music_job(payload(), CAPS)
    assert job.loop_depth == 2 and job.score_semitones == 0 and job.score_octaves == 0
    assert job.retake_of == "" and job.retake_seconds is None and job.retake_abc_prefix == ""


def test_loop_depth_checks_capability_and_choices():
    assert music_job(payload(loop_depth=3), CAPS).loop_depth == 3
    with pytest.raises(InvalidJob, match="loop_depth must be one of"):
        music_job(payload(loop_depth=4), CAPS)
    yue = replace(CAPS, loop_depths=(), default_loop_depth=None)
    assert music_job(payload(), yue).loop_depth is None
    with pytest.raises(InvalidJob, match="not supported"):
        music_job(payload(loop_depth=2), yue)


def test_score_shifts_need_support_and_a_score():
    job = music_job(payload(abc=SCORE, score_semitones=2, score_octaves=-1), CAPS)
    assert job.score_semitones == 2 and job.score_octaves == -1
    for patch in (
        {"score_semitones": 1},
        {"abc": SCORE, "score_semitones": 13},
        {"abc": SCORE, "score_octaves": 3},
        {"abc": SCORE, "score_semitones": True},
    ):
        with pytest.raises(InvalidJob):
            music_job(payload(**patch), CAPS)
    with pytest.raises(InvalidJob, match="not supported"):
        music_job(payload(abc=SCORE, score_semitones=1), replace(CAPS, score_tools=False))


def test_retake_accepts_time_or_score_prefix_and_refuses_bad_combinations():
    time_job = music_job(payload(mode="retake", retake_of="abc_123", retake_seconds=30, seed=8), CAPS)
    assert time_job.mode == "retake" and time_job.retake_seconds == 30.0 and time_job.seed == 8
    prefix_job = music_job(payload(mode="retake", retake_of="abc_123", retake_abc_prefix=SCORE), CAPS)
    assert prefix_job.retake_abc_prefix == SCORE and prefix_job.retake_seconds is None
    for patch in (
        {"retake_of": ""},
        {"retake_of": "bad token"},
        {"retake_seconds": None, "retake_abc_prefix": ""},
        {"retake_seconds": 1, "retake_abc_prefix": SCORE},
        {"retake_seconds": "x"},
        {"retake_seconds": -1},
        {"retake_seconds": 601},
        {"retake_abc_prefix": "x" * 100001},
    ):
        with pytest.raises(InvalidJob):
            music_job(payload(mode="retake", **{"retake_of": "abc_123", **patch}), CAPS)
    with pytest.raises(InvalidJob, match="not supported"):
        music_job(payload(mode="retake", retake_of="abc", retake_seconds=1), replace(CAPS, retake=False))
    with pytest.raises(InvalidJob, match="only valid for a retake"):
        music_job(payload(retake_of="abc"), CAPS)
    with pytest.raises(InvalidJob, match="only valid for a retake"):
        music_job(payload(retake_seconds=1), CAPS)
    with pytest.raises(InvalidJob, match="only valid for a retake"):
        music_job(payload(retake_abc_prefix=SCORE), CAPS)
