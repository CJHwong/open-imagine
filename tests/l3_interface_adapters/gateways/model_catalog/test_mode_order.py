"""A mode keeps one place in its row on every model and on both machines."""

import pytest

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    flash_capabilities as h3_flash_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import (
    minimax_h3_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    CAPABILITIES as H3_MLX,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    flash_capabilities as h3_flash_mlx_capabilities,
)
from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities, auk_cuda_capabilities
from studio.l3_interface_adapters.gateways.voice.cuda.drama_3.capabilities import drama_cuda_capabilities
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

# Edit sits second, as it does on LTX: the modes that start from a clip follow Generate.
VIDEO_ORDER = ("generate", "edit", "extend", "video_to_audio")


@pytest.mark.parametrize(
    "capabilities",
    [
        H3_MLX,
        h3_flash_mlx_capabilities(pictures=False),
        h3_flash_mlx_capabilities(pictures=True),
        minimax_h3_cuda_capabilities(),
        h3_flash_cuda_capabilities(),
        ltx25_mlx_capabilities(),
    ],
    ids=lambda capabilities: capabilities.backend_id + "@" + capabilities.engine,
)
def test_every_video_model_lists_its_modes_in_one_order(capabilities):
    listed = [mode.id for mode in capabilities.modes]

    assert listed == [mode for mode in VIDEO_ORDER if mode in listed]


VOICE_RECORDS = [
    auk_capabilities("flash"),
    auk_capabilities("base"),
    auk_cuda_capabilities(),
    auk_cuda_capabilities("base"),
    drama_capabilities(),
    drama_cuda_capabilities(),
]


@pytest.mark.parametrize(
    "capabilities", VOICE_RECORDS, ids=lambda capabilities: capabilities.backend_id + "@" + capabilities.engine
)
def test_every_voice_model_opens_on_its_first_mode_which_needs_only_text(capabilities):
    first = capabilities.modes[0]

    assert capabilities.default_mode == first.id
    assert first.min_references == 0
    assert [mode.id for mode in capabilities.modes[1:]][:1] == ["clone"]
