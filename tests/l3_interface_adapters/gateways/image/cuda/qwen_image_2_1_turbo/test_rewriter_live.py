"""The real CUDA rewriter child, seeded. Needs the DGX Spark and both rewriter cards.

The child stays resident between rewrites and samples from the device's global random
state, so the seed is proven here, against the real transformers sampler, and not only
against the stubs beside this file.
"""

import time
from pathlib import Path

import pytest

from studio.l1_entities.errors import Cancelled
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.construction import (
    rewriter_command,
    rewriter_pack_dir,
)
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.rewriter import (
    Qwen21CudaRewriter,
    rewrite_models,
)
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild
from studio.l4_frameworks_and_drivers.config import load_config
from tests.support.images import png


@pytest.mark.live
def test_live_a_seeded_rewrite_repeats_and_leaves_unseeded_rewrites_random():
    """One child, two adapters on it: one seeded, one not.

    Seeded, unseeded, seeded, unseeded. The seeded pair matches. The unseeded pair differs,
    which it would not if the seed stayed behind in the child: both would then follow from
    the same seeded state. A cancel kills the child, and the seeded request still matches
    after the restart and after the other card was held in between. The cards load from their
    fp8 packs, so the prepare comes first.
    """
    config = load_config(Path(__file__).resolve().parents[6] / "studio.toml")
    models = rewrite_models(config, "qwen_image_2_1_turbo")
    assert models is not None
    child = StdioChild(rewriter_command(models, "fp8", rewriter_pack_dir(config)))
    seeded = Qwen21CudaRewriter(child, models, seed=7)
    # A run reads the fp8 packs and never builds them; the prepare builds any that is missing.
    seeded.prepare()
    unseeded = Qwen21CudaRewriter(child, models)
    typed = "a cat on a table"
    try:
        first = seeded.rewrite(typed, "generate", (), lambda: None, lambda: False)
        random_one = unseeded.rewrite(typed, "generate", (), lambda: None, lambda: False)
        assert seeded.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt
        random_two = unseeded.rewrite(typed, "generate", (), lambda: None, lambda: False)
        assert random_one.prompt != random_two.prompt

        # The card is resident by now, so three seconds in lands while it writes.
        deadline = time.monotonic() + 3
        with pytest.raises(Cancelled):
            seeded.rewrite(typed, "generate", (), lambda: None, lambda: time.monotonic() > deadline)
        assert seeded.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt

        seeded.rewrite("make it night", "edit", (png(64, 64),), lambda: None, lambda: False)
        assert seeded.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt
    finally:
        child.stop()
