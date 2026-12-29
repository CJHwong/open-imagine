import pytest

from studio.l3_interface_adapters.gateways.music.cuda.yue_2.capabilities import (
    MAX_LYRICS_CHARACTERS,
    yue2_cuda_capabilities,
)


def test_the_cuda_engine_offers_generate_and_plan_only():
    capabilities = yue2_cuda_capabilities()

    assert capabilities.backend_id == "yue_2"
    assert capabilities.modes == ("generate", "plan", "transcribe", "cover")
    assert capabilities.estimate is not None
    assert capabilities.sample_rate == 48000 and capabilities.channels == 2


def test_the_badge_names_the_build_that_runs():
    assert yue2_cuda_capabilities("yue_2_nvfp4", "YuE2 NVFP4", "nvfp4").badge == "nvfp4"
    assert yue2_cuda_capabilities().badge == "bf16"


def test_the_form_refuses_the_lyric_the_engine_would_refuse():
    capabilities = yue2_cuda_capabilities()

    assert capabilities.max_lyrics_characters == MAX_LYRICS_CHARACTERS == 2500


def test_the_packed_entry_reads_the_pack_s_sweep():
    estimate = yue2_cuda_capabilities("yue_2_nvfp4", "YuE2 NVFP4", "nvfp4").estimate
    assert estimate is not None

    # 483 characters sang 164.5 s, and the line through the four pack runs reads 136.9 s.
    assert estimate.seconds("generate", lyrics_characters=483) == pytest.approx(136.9, abs=0.5)
    assert estimate.seconds("plan") == 9.0


def test_the_bf16_entry_reads_its_own_sweep():
    estimate = yue2_cuda_capabilities().estimate
    assert estimate is not None

    # 535 characters took 202.6 s and 1,582 took 217 s. The bf16 line reads 201.1 and 267.1 s.
    assert estimate.seconds("generate", lyrics_characters=535) == pytest.approx(201.1, abs=0.5)
    assert estimate.seconds("generate", lyrics_characters=1582) == pytest.approx(267.1, abs=0.5)
    assert estimate.seconds("cover") == 126.3
