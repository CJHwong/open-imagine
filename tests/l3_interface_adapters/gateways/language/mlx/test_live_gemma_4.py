"""Each Gemma 4 writer, with its real weights, through the gateway its factory builds.

    uv run pytest -m live tests/l3_interface_adapters/gateways/language/mlx/test_live_gemma_4.py

The tests fetch the weights when they are not cached, so they need a free GPU and network.
They are excluded from the default suite by the `live` marker.
"""

import io
from pathlib import Path
from unittest.mock import Mock

import pytest

from studio.l1_entities.image_job import ReferenceImage
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.mlx.gemma_4_26b_a4b.construction import (
    gemma4_26b_a4b_language_model,
)
from studio.l3_interface_adapters.gateways.language.mlx.gemma_4_e4b.construction import (
    THOUGHT_MARKS,
    gemma4_e4b_language_model,
)

FACTORIES = pytest.mark.parametrize(
    "factory", [gemma4_e4b_language_model, gemma4_26b_a4b_language_model], ids=["e4b", "26b-a4b"]
)

# About 2,000 tokens, so the shared prefix crosses several cache checkpoints.
GUIDE = "You write short video prompts. Follow these rules.\n" + "\n".join(
    f"Rule {number}: keep the subject, the light and the camera as the request states them." for number in range(120)
)


def writer(factory):
    pytest.importorskip("mlx.core")
    pytest.importorskip("mlx_vlm")
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = {}
    return factory(config)


@pytest.mark.live
@FACTORIES
def test_live_gemma_4_serves_a_shared_guide_from_the_checkpoint_cache(factory):
    model = writer(factory)
    try:
        model.prepare()
        first = model.generate(GUIDE, "Write one sentence about a red kite over a hill.", (), 64, lambda: False)
        second = model.generate(GUIDE, "Write one sentence about a boat on a lake.", (), 64, lambda: False)
        assert first.cached_prompt_tokens == 0
        assert second.cached_prompt_tokens >= 1024
        for reply in (first, second):
            assert reply.text.strip()
            assert not reply.truncated
            assert not any(mark in reply.text for mark in THOUGHT_MARKS)
    finally:
        model.release()


def elevator_picture():
    from PIL import Image

    with Image.open(Path(__file__).parents[5] / "docs/images/edit.jpg") as screenshot:
        photo = screenshot.convert("RGB").crop((70, 95, 1117, 683))
    written = io.BytesIO()
    photo.save(written, format="PNG")
    return ReferenceImage(written.getvalue(), photo.width, photo.height)


@pytest.mark.live
@FACTORIES
def test_live_gemma_4_reads_a_picture_the_request_does_not_describe(factory):
    # The photograph in docs/images/edit.jpg: an elevator whose doors open on a beach.
    model = writer(factory)
    try:
        model.prepare()
        reply = model.generate(
            "You describe pictures for a video prompt. Name the main things you see.",
            "Describe the attached picture in two sentences.",
            (elevator_picture(),),
            128,
            lambda: False,
        )
        words = reply.text.lower()
        assert any(word in words for word in ("beach", "sea", "ocean", "sand", "shore"))
        assert any(word in words for word in ("elevator", "lift", "door"))
        assert not reply.truncated
    finally:
        model.release()
