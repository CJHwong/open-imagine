"""The real rewriter: one rewrite left alone, and one stopped while it writes.

Nothing here is mocked. The unit test beside this file stubs mlx-vlm through
`heavy_modules`, and the streaming call this repo now iterates is the one thing
that stub cannot vouch for: the real stream hands over word-sized segments and
the answer parses only when every one of them is joined. This is the test that
tells a break in that apart from a break this repo caused, which is the same gap
`PORTABILITY.md` named for the image engines.

It needs the rewriter's own weights, which are a separate 18.84 GB per mode, so a
machine without them skips rather than fails.
"""

from pathlib import Path
from typing import cast

import pytest

from studio.l1_entities.errors import Cancelled
from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter import Qwen21Rewriter

CACHE = Path.home() / ".cache/huggingface/hub/models--Qwen--Qwen-Image-2.1-PE-T2I/snapshots"


def local_weights() -> bool:
    return CACHE.is_dir() and any(CACHE.iterdir())


@pytest.mark.live
@pytest.mark.skipif(not local_weights(), reason="no local PE-T2I rewriter")
def test_live_one_rewrite_and_one_stopped_between_segments():
    """Two claims, both about the stream rather than about the wording.

    The first rewrite proves the assembly: the model answers in segments and only
    the joined text is the JSON this repo parses. The second proves the stop: the
    flag is read at the top of the loop, so the answer never reaches the parser and
    the model is left for the caller to free.
    """
    rewriter = Qwen21Rewriter({"generate": "Qwen/Qwen-Image-2.1-PE-T2I"})
    phases: list[str] = []
    typed = "a cat on a table"
    answer = rewriter.rewrite(typed, "generate", (), lambda: phases.append("writing"), lambda: False)

    assert phases == ["writing"]  # once, once the weights are resident
    assert answer.prompt.strip() and answer.prompt != typed
    assert len(answer.prompt) > len(typed)  # a rewriter lengthens

    # The stop lands within one segment. The model writes hundreds of them, so a
    # flag that turns true on the third read is read a third time.
    asked: list[bool] = []

    def stop_after_two():
        asked.append(True)
        return len(asked) > 2

    with pytest.raises(Cancelled):
        rewriter.rewrite(typed, "generate", (), lambda: None, stop_after_two)
    assert len(asked) == 3

    # Freeing is what the page's cancel does with the answer and the memory, and it
    # has to be safe once the loop has stopped, which is where this leaves it.
    rewriter.release()


def configured_cards() -> dict | None:
    """The cards the shipped studio.toml names for Qwen Turbo, a converted local card first."""
    from studio.l3_interface_adapters.gateways.image.qwen_runtime.rewriter_configuration import (
        qwen21_rewrite_models,
    )
    from studio.l4_frameworks_and_drivers.config import load_config

    config = load_config(Path(__file__).resolve().parents[5] / "studio.toml")
    models = qwen21_rewrite_models(config, "qwen_image_2_1_turbo")
    if not models or not all(Path(card).is_dir() for card in models.values()):
        return None
    return models


@pytest.mark.live
@pytest.mark.skipif(configured_cards() is None, reason="the configured rewriter cards are not converted here")
def test_live_a_seeded_rewrite_repeats_and_leaves_the_global_random_state_alone():
    """The seed fixes the draws of the real sampler, which this stub-free run is the only proof of.

    One request, seeded, comes back the same after a cancel and after the other card was
    held in between. The global mx.random state, which an unseeded draw and any other model
    in this process would read, is put back after a seeded rewrite.

    The load is left out of that check: building the model draws from the global state
    before its weights land, seeded or not, on 2026-12-06 as before this change. The image
    models key their noise by their own seed, so that draw does not reach a picture.
    """
    import mlx.core as mx

    from tests.support.images import png

    models = configured_cards()
    assert models is not None
    rewriter = Qwen21Rewriter(models, quantize=8, seed=7)
    typed = "a cat on a table"
    try:
        first = rewriter.rewrite(typed, "generate", (), lambda: None, lambda: False)
        # A state the seed cannot produce, so a rewrite that left its seeded state behind
        # reads differently from one that put this state back.
        mx.random.seed(99)
        # mlx types the state as a plain object; it indexes like a list of key arrays.
        state = cast(list, mx.random.state)
        before = [mx.array(key) for key in state]
        assert rewriter.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt
        assert all(mx.array_equal(old, new).item() for old, new in zip(before, state, strict=True))

        asked: list[bool] = []
        with pytest.raises(Cancelled):
            rewriter.rewrite(typed, "generate", (), lambda: None, lambda: asked.append(True) or len(asked) > 2)
        assert rewriter.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt

        rewriter.rewrite("make it night", "edit", (png(64, 64),), lambda: None, lambda: False)
        assert rewriter.rewrite(typed, "generate", (), lambda: None, lambda: False).prompt == first.prompt
    finally:
        rewriter.release()
