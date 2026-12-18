"""Plan options for ACE retake, loop depth and score shifts."""

from dataclasses import replace

from studio.l1_entities.music_capabilities import MusicCapabilities
from studio.l1_entities.music_job import MusicJob
from studio.l2_use_cases.plan_audio_use_case import plan_song

CAPS = MusicCapabilities(
    "ace_music_v1_flash",
    "ACE",
    "MLX 4-bit",
    modes=("generate", "plan", "transcribe", "cover"),
    planning_modes=("full", "off"),
    max_text_characters=4096,
    cfg_scale_range=(1.0, 20.0),
    plan_controls=True,
    duration_range=(0.08, 600.0),
    retake=True,
    loop_depths=(1, 2, 3),
    default_loop_depth=2,
    score_tools=True,
)


def test_plan_carries_loop_depth_score_shifts_and_retake_inputs():
    job = MusicJob(
        "piano",
        "hello",
        7,
        loop_depth=3,
        score_semitones=2,
        score_octaves=-1,
        retake_of="token",
        retake_seconds=12.5,
    )
    plain = plan_song("ace_music_v1_flash", CAPS, job)
    assert plain.effective_options["loop_depth"] == 3
    assert plain.effective_options["score_semitones"] == 2 and plain.effective_options["score_octaves"] == -1
    retake = plan_song("ace_music_v1_flash", CAPS, replace(job, mode="retake", retake_abc_prefix="C|"))
    assert retake.effective_options["retake_of"] == "token"
    assert retake.effective_options["retake_seconds"] == 12.5 and retake.effective_options["retake_abc_prefix"] == "C|"
    assert retake.estimate.total_seconds is None
    plain_yue = plan_song("yue_2", replace(CAPS, loop_depths=(), score_tools=False), MusicJob("piano", "hi", 7))
    assert "loop_depth" not in plain_yue.effective_options and "score_semitones" not in plain_yue.effective_options
