import re
import unicodedata
from pathlib import Path

import pytest

from studio.l3_interface_adapters.gateways.music.cuda.yue_2.capabilities import (
    MAX_DENSE_CHARACTERS,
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
    assert capabilities.max_dense_lyrics_characters == MAX_DENSE_CHARACTERS == 800


def test_the_page_weighs_the_same_characters_as_the_gateway():
    web = next(path for path in Path(__file__).parents if (path / "studio.toml").is_file())
    source = (web / "studio/l4_frameworks_and_drivers/web/lib/lyric-limit.js").read_text(encoding="utf-8")
    written = re.search(r"^const DENSE = /(\[.+\])/gu;$", source, re.MULTILINE)
    assert written
    dense = re.compile(re.sub(r"\\u\{(\w+)\}", lambda code: chr(int(code[1], 16)), written[1]))

    # Letters, numbers and punctuation. Emoji may differ, because the page takes whole blocks.
    for character in map(chr, range(0x110000)):
        if unicodedata.category(character)[0] in "LNP":
            wide = unicodedata.east_asian_width(character) in "WF"
            assert bool(dense.fullmatch(character)) == wide, hex(ord(character))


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
