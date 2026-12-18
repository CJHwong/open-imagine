"""A voice or music plan: the job's settings and its time, with no run."""

from dataclasses import replace

from studio.l1_entities.estimate_stages import Stage
from studio.l1_entities.music_job import MusicJob
from studio.l1_entities.voice_job import SpeechJob
from studio.l2_use_cases.plan_audio_use_case import plan_song, plan_speech
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.capabilities import drama_cuda_capabilities

FIRST_RUN = (Stage("compile", 20.0),)


def test_a_voice_plan_holds_the_job_s_settings_and_the_declared_load():
    capabilities = replace(drama_cuda_capabilities(), load_seconds=45.0, may_add=FIRST_RUN)
    job = SpeechJob("generate", "x" * 100, 7, {"temperature": 0.7})

    response = plan_speech("drama_3", capabilities, job)

    assert (response.backend, response.mode, response.count) == ("drama_3", "generate", 1)
    assert response.effective_options == {"temperature": 0.7}
    assert (response.loras, response.offers_loras) == ((), False)
    # 100 characters at 0.077 s is 7.7 s of speech: 0.28 + 1.383 x 7.7.
    assert response.estimate.total_seconds == 10.9
    assert (response.estimate.load_seconds, response.estimate.may_add) == (45.0, FIRST_RUN)


def test_a_music_plan_holds_the_settings_but_not_the_words_or_the_media():
    capabilities = replace(yue2_capabilities(), load_seconds=90.0)
    job = MusicJob("pop", "la la", 7, cot="melody", abc="X:1", steps=16, reference_audio=b"RIFF")

    response = plan_song("yue_2", capabilities, job)

    assert response.effective_options == {
        "instrumental": False,
        "cot": "melody",
        "steps": 16,
        "cfg_scale": 1.0,
        "transcription_task": "melody-full",
        "sampling": {},
    }
    assert response.estimate.basis == "constants"
    assert response.estimate.load_seconds == 90.0
    assert [stage.name for stage in response.estimate.stages] == ["fixed", "generation"]


def test_a_music_plan_carries_engine_plan_controls_only_when_the_model_takes_them():
    capabilities = replace(yue2_capabilities(), plan_controls=True, duration_range=(0.08, 600.0))
    job = MusicJob(
        "pop",
        "la la",
        7,
        duration=60.0,
        max_duration=120.0,
        bpm=90.0,
        keyscale="A minor",
        timesignature="4",
        language="en",
        plan_caption="Warm",
    )

    response = plan_song("ace_music_v1_flash", capabilities, job)

    assert response.effective_options["duration"] == 60.0
    assert response.effective_options["max_duration"] == 120.0
    assert response.effective_options["bpm"] == 90.0
    assert response.effective_options["keyscale"] == "A minor"
    assert response.effective_options["timesignature"] == "4"
    assert response.effective_options["language"] == "en"
    assert response.effective_options["plan_caption"] == "Warm"
