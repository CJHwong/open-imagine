import pytest

from studio.l3_interface_adapters.gateways.music.cuda.ace_music_v1_flash.capabilities import (
    MAX_TEXT_CHARACTERS,
    ace_music_capabilities,
    badge_for,
)


def test_ace_music_offers_generate_and_score_planning_within_its_prompt_limit():
    caps = ace_music_capabilities()

    assert caps.backend_id == "ace_music_v1_flash"
    assert caps.name == "ACE Music v1 Flash"
    assert caps.badge == "CUDA INT8" and caps.engine == "cuda"
    assert caps.modes == ("generate", "plan")
    assert caps.planning_modes == ("full", "off") and caps.default_planning == "full"
    assert caps.synthesis_steps == (8, 16, 32) and caps.default_steps == 16
    assert caps.max_text_characters == MAX_TEXT_CHARACTERS == 4096
    assert caps.max_style_characters == 4096 and caps.max_lyrics_characters == 4096
    assert caps.sampling_fields == ("temperature", "top_p", "top_k", "repetition_penalty", "penalty_window")
    assert caps.cfg_scale_range == (1.0, 20.0)
    assert caps.sampling_bounds == (
        ("temperature", 0.05, 2.0),
        ("top_p", 0.01, 1.0),
        ("top_k", 1, 1000),
        ("repetition_penalty", 1.0, 2.0),
        ("penalty_window", 0, 100),
    )
    assert caps.plan_controls is True and caps.duration_range == (0.08, 600.0)
    assert caps.transcription_tasks == ("full", "melody-full", "melody-vocal")
    assert caps.sample_rate == 48000 and caps.channels == 2
    assert caps.estimate is not None
    assert caps.streaming is True and caps.retake is True and caps.score_tools is True
    assert caps.prompt_examples is True and caps.loop_depths == (1, 2, 3) and caps.default_loop_depth == 2
    assert caps.estimate.seconds("generate", 33) == pytest.approx(25.1, abs=0.1)
    assert caps.estimate.seconds("generate", 250) == pytest.approx(61.2, abs=0.1)
    assert caps.estimate.seconds("generate", 0, instrumental=True) == pytest.approx(127.4, abs=0.1)
    assert caps.estimate.seconds("plan") == pytest.approx(11.0)
    assert caps.estimate.seconds("cover") == pytest.approx(29.1)
    assert caps.estimate.seconds("transcribe") == pytest.approx(21.1)


def test_the_badge_names_the_build_that_runs():
    assert badge_for(8, "vllm") == "CUDA INT8"
    assert badge_for(4, "vllm") == "CUDA INT4"
    assert badge_for(16, "vllm") == "CUDA BF16"
    assert badge_for(16, "transformers") == "CUDA BF16"
    assert ace_music_capabilities("CUDA BF16").badge == "CUDA BF16"
    assert ace_music_capabilities("CUDA BF16").estimate is None
    assert ace_music_capabilities("CUDA INT4").estimate is None
