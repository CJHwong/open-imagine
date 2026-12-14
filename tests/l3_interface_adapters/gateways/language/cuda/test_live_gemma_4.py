"""The CUDA Gemma 4 E4B writer, with its real weights, through its provider factory.

    HF_HUB_DISABLE_IMPLICIT_TOKEN=1 uv run pytest -m live tests/l3_interface_adapters/gateways/language/cuda/test_live_gemma_4.py

The test reads the hub cache, so it downloads nothing when the prepare already ran. It is
excluded from the default suite by the `live` marker. Run it on the Spark only when no other
model is loaded: one model fits in memory at a time.
"""

import io
import shutil
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from studio.l1_entities.image_job import ReferenceImage
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l3_interface_adapters.gateways.language.cuda import gemma_4_e4b
from studio.l3_interface_adapters.gateways.language.cuda.language_cuda_child import THOUGHT_MARKS

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("nvidia-smi") is None,
        reason="needs an NVIDIA GPU",
    ),
]

# About 2,000 tokens, so the shared prefix is much larger than one user turn.
GUIDE = "You write short video prompts. Follow these rules.\n" + "\n".join(
    f"Rule {number}: keep the subject, the light and the camera as the request states them." for number in range(120)
)


def writer():
    config = Mock(spec=ModelConfigurationGateway)
    config.backend.return_value = {}
    return gemma_4_e4b.gemma4_e4b_language_model(config)


def test_live_gemma_4_e4b_reads_the_guide_again_without_a_cached_prefix():
    """Gemma 4's hybrid cache has no crop, so the CUDA child drops it and the second request
    reads the guide again. The MLX provider keeps the model's checkpoint cache."""
    model = writer()
    try:
        model.prepare()
        first = model.generate(GUIDE, "Write one sentence about a red kite over a hill.", (), 64, lambda: False)
        second = model.generate(GUIDE, "Write one sentence about a boat on a lake.", (), 64, lambda: False)
        assert first.cached_prompt_tokens == 0
        assert second.cached_prompt_tokens == 0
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


def test_live_gemma_4_e4b_reads_a_picture_the_request_does_not_describe():
    # The photograph in docs/images/edit.jpg: an elevator whose doors open on a beach.
    model = writer()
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
        assert not any(mark in reply.text for mark in THOUGHT_MARKS)
    finally:
        model.release()
