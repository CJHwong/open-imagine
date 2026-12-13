import pytest

from studio.l1_entities.language_capabilities import LanguageCapabilities


@pytest.mark.parametrize(
    "backend_id, name, settings, message",
    [
        ("Invalid-ID", "Writer", {}, "lowercase letters"),
        ("writer", " ", {}, "needs a name"),
        ("writer", "Writer", {"operations": ()}, "operations must come from"),
        ("writer", "Writer", {"operations": ("enhance", "translate")}, "operations must come from"),
        ("writer", "Writer", {"inputs": ("image",), "max_images": 1}, "inputs must hold text"),
        ("writer", "Writer", {"inputs": ("text", "audio")}, "inputs must hold text"),
        ("writer", "Writer", {"inputs": ("text", "image")}, "if and only if it reads images"),
        ("writer", "Writer", {"max_images": 1}, "if and only if it reads images"),
        ("writer", "Writer", {"max_output_tokens": 0}, "context must hold more than the answer"),
        ("writer", "Writer", {"context_tokens": 5, "max_output_tokens": 5}, "context must hold more than the answer"),
    ],
)
def test_a_language_model_must_declare_usable_capabilities(backend_id, name, settings, message):
    with pytest.raises(ValueError, match=message):
        LanguageCapabilities(backend_id, name, **settings)
