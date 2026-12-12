"""Every H3 memory estimate, on both platforms and both models: a request with a reference clip or
a sound never reads under the figure of the same request without it."""

import itertools
from functools import partial

import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import flash_memory_estimate as cuda_flash
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import memory_estimate as cuda_base
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import memory_estimate as mlx
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import flash_capabilities

ESTIMATES = {
    "mlx": mlx.estimate_peak_gib,
    # Flash with its picture pack, the record that takes every medium.
    "mlx_flash": partial(mlx.flash_estimate_peak_gib, capabilities=flash_capabilities(True)),
    "cuda": cuda_base.estimate_peak_gib,
    "cuda_flash": cuda_flash.estimate_peak_gib,
}
MEDIA = (
    [{"kind": "video", "data": "c"}],
    [{"kind": "video", "data": "c", "width": 64, "height": 64, "seconds": 0.5}],
    [{"kind": "video", "data": "c", "with_sound": True}],
    [{"kind": "audio", "data": "s"}],
    [{"kind": "audio", "data": "s", "seconds": 0.1}],
)
BASES = [
    ({"mode": "generate", "width": width, "height": height, "num_frames": frames}, stills)
    for (width, height), frames, stills in itertools.product(
        ((512, 288), (1024, 576), (1280, 704)), (73, 124, 175), ([], [{"frame_index": 0}], [{"kind": "picture"}])
    )
]


@pytest.mark.parametrize("name", ESTIMATES)
def test_a_clip_or_a_sound_never_reads_under_the_figure_of_the_request_without_it(name):
    estimate = ESTIMATES[name]
    for (base, stills), media in itertools.product(BASES, MEDIA):
        text = estimate({**base, "references": stills})
        with_media = estimate({**base, "references": [*stills, *media]})
        # Not strictly more: CUDA's measured media line can read under the text line's cold-case
        # picture term, and a tiny clip shares the text line's floor, so a media figure is held
        # at the text figure there. It is never less, because admission must never read lower
        # for a request that holds more. The one exception: a Bounded text figure is an
        # inference, and an inference never overrides a measured media row.
        if isinstance(text, Bounded) and with_media is not None and not isinstance(with_media, Bounded):
            continue
        assert with_media is None or text is None or with_media >= text, (base, stills, media)
