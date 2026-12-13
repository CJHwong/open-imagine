"""One real language model answers one prompt. Needs the MLX stack and its weights.

    uv run pytest -m live tests/l3_interface_adapters/gateways/language/mlx/test_live_language_model.py

The test fetches the weights when they are not cached, so it needs a free GPU and network.
It is excluded from the default suite by the `live` marker.
"""

import pytest

from studio.l3_interface_adapters.gateways.language.mlx.qwen3_4b_instruct.construction import (
    CAPABILITIES,
    REPO,
    SAMPLING,
)
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
)


@pytest.mark.live
def test_live_qwen3_loads_and_answers_one_prompt():
    pytest.importorskip("mlx.core")
    pytest.importorskip("mlx_vlm")
    model = MlxVlmLanguageModelGateway(CAPABILITIES, REPO, SAMPLING)
    try:
        model.prepare()
        reply = model.generate(
            "You write short prompts. Follow the request exactly.",
            'Write one sentence that keeps the words "red kite" as they are.',
            (),
            32,
            lambda: False,
        )
        assert reply.text.strip()
        assert not reply.truncated
        assert reply.generated_tokens > 0
    finally:
        model.release()
