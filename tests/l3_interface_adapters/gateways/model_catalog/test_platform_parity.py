"""A model reads the same input the same way on the Mac and on the CUDA machine."""

import json
import re
from pathlib import Path

import pytest

from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.capabilities import qwen21_cuda_capabilities
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1_turbo.capabilities import qwen21_turbo_capabilities
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    flash_capabilities as h3_flash_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import minimax_h3_cuda_capabilities
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES as H3_MLX
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    flash_capabilities as h3_flash_mlx_capabilities,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities, auk_cuda_capabilities
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.capabilities import drama_cuda_capabilities
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities


@pytest.mark.parametrize(
    "capabilities",
    [H3_MLX, h3_flash_mlx_capabilities(pictures=True), minimax_h3_cuda_capabilities(), h3_flash_cuda_capabilities()],
    ids=lambda capabilities: capabilities.backend_id + "@" + capabilities.engine,
)
def test_h3_generate_reads_a_track_sent_without_a_role_as_a_reference_on_both_machines(capabilities):
    """The user's decision D3 on 2026-12-11: a dropped sound is a reference for new sound."""
    assert capabilities.mode("generate").default_audio_role == "reference"


def test_flash_without_its_picture_pack_still_drives_the_clip_with_its_one_track():
    """Without the pack Generate takes no audio reference, so its one track can only drive."""
    assert h3_flash_mlx_capabilities(pictures=False).mode("generate").default_audio_role == "drive"


I18N = Path(__file__).parents[4] / "studio/l4_frameworks_and_drivers/web/i18n"
VOICE_RECORDS = [
    auk_capabilities("flash"),
    auk_capabilities("base"),
    auk_cuda_capabilities(),
    auk_cuda_capabilities("base"),
    drama_capabilities(),
    drama_cuda_capabilities(),
]


@pytest.mark.parametrize("language", ["en", "zh-TW"])
@pytest.mark.parametrize(
    "capabilities", VOICE_RECORDS, ids=lambda capabilities: capabilities.backend_id + "@" + capabilities.engine
)
def test_each_voice_download_note_is_keyed_by_its_engine_and_names_its_own_size(capabilities, language):
    """One model id names an MLX and a CUDA build with different downloads, so a note keyed by
    the id alone showed one machine the other's size."""
    table = json.loads((I18N / (language + ".json")).read_text())
    note = table.get(f"label.loading.{capabilities.backend_id}.{capabilities.engine}.note")

    other = "mlx" if capabilities.engine == "cuda" else "cuda"
    sibling = table.get(f"label.loading.{capabilities.backend_id}.{other}.note")

    assert note, f"{language} has no download note for this build"
    # Every figure of the server's note, in order: a size, a load time.
    assert re.findall(r"\d+", note) == re.findall(r"\d+", capabilities.loading.note)
    assert note != sibling
    if language == "en" and not re.search(r"\d", capabilities.loading.note):
        # The Mac's AuK note names no figure to compare, so its words are the check.
        assert note == capabilities.loading.note
    assert f"label.loading.{capabilities.backend_id}.note" not in table


def _guidance(mode):
    return [
        (param.id, param.minimum, param.maximum, param.step, param.default, param.with_negative)
        for param in mode.params
        if param.id in ("guidance", "cfg")
    ]


def test_turbo_edit_offers_one_guidance_control_on_both_machines():
    """The pinned diffusers runs true CFG only above 1 with a negative, as mflux does, so a value
    below 1 meant 1 on CUDA. Edit takes `cfg` from 1 to 10 on both, with the page's edit hint."""
    mac, cuda = qwen21_turbo_capabilities().mode("edit"), qwen21_cuda_capabilities("bf16").mode("edit")

    assert _guidance(cuda) == _guidance(mac) == [("cfg", 1, 10, 0.5, 1.0, 2.5)]
