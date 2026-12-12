from dataclasses import replace

import pytest

from studio.l3_interface_adapters.gateways.model_registration.mlx_language_checkpoint_validation import validate
from studio.plugins.language import MlxLanguageCheckpointRegistration

CHECKPOINT = MlxLanguageCheckpointRegistration("writer", "Writer", "owner/model")


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"api_version": 99}, "API version"),
        ({"backend_id": "other"}, "backend_id 'writer'"),
        ({"name": 3}, "name must be text"),
        ({"repo": None}, "repo must be text"),
        ({"description": 3}, "description must be text"),
        ({"name": " "}, "needs a name"),
        ({"repo": " "}, "needs a repo"),
        ({"images": 1}, "images must be True or False"),
        ({"max_images": 1}, "if and only if it reads images"),
        ({"images": True}, "if and only if it reads images"),
        ({"context_tokens": 1024}, "context must hold more than the answer"),
        ({"max_output_tokens": 0}, "context must hold more than the answer"),
        ({"sampling": [("temperature", 0.7)]}, r"sampling must be \(name, value\) pairs"),
        ({"sampling": (["temperature", 0.7],)}, r"sampling must be \(name, value\) pairs"),
        ({"sampling": (("temperature",),)}, r"sampling must be \(name, value\) pairs"),
        ({"sampling": ((7, 0.7),)}, r"sampling must be \(name, value\) pairs"),
        pytest.param({"sampling": (("max_tokens", 32),)}, "cannot set max_tokens", id="reserved-sampling-key"),
    ],
)
def test_language_checkpoint_refuses_invalid_declarations(changes, message):
    with pytest.raises(ValueError, match=message):
        validate(replace(CHECKPOINT, **changes), "language", "writer")


def test_language_checkpoint_belongs_only_to_the_language_entry_point_group():
    with pytest.raises(ValueError, match=r"register it under open_imagine\.models\.language"):
        validate(CHECKPOINT, "image", "writer")
