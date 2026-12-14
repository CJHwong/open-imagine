import pytest

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l3_interface_adapters.gateways.stub.language_model_gateway import StubLanguageModelGateway


def test_the_stub_exposes_the_declared_capabilities_and_echoes_the_task_and_picture_count():
    caps = LanguageCapabilities("writer", "Writer", inputs=("text", "image"), max_images=1)
    model = StubLanguageModelGateway(caps)
    assert model.capabilities() == caps
    assert not model.is_loaded()
    model.load()
    assert model.is_loaded()

    enhance = model.generate("TASK: ENHANCE", "A kite", (), 32, lambda: False)
    refine = model.generate("TASK: REFINE", "Make it red", (ReferenceImage(b"picture", 4, 4),), 32, lambda: False)

    assert enhance.text == "[stub writer ENHANCE, 0 picture(s)]\nA kite"
    assert refine.text == "[stub writer REFINE, 1 picture(s)]\nMake it red\nCHANGE: The stub changed nothing."
    assert refine.prompt_tokens == 5
    assert refine.generated_tokens == len(refine.text.split())
    model.release()
    assert not model.is_loaded()


def test_a_cancelled_stub_request_does_not_make_the_model_resident():
    model = StubLanguageModelGateway(LanguageCapabilities("writer", "Writer"))
    with pytest.raises(Cancelled, match="stopped while writing the prompt"):
        model.generate("TASK: ENHANCE", "A kite", (), 32, lambda: True)
    assert not model.is_loaded()
