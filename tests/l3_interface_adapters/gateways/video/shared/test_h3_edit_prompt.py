import pytest

from studio.l3_interface_adapters.gateways.video.shared.h3_edit_prompt import edit_prompt


def test_an_edit_prompt_without_the_summary_sentence_gets_it_in_front():
    assert edit_prompt("The man becomes a bear.") == (
        "The target video is an edited version of <Video 1>. The man becomes a bear."
    )


@pytest.mark.parametrize(
    "prompt",
    [
        "The target video is an edited version of <Video 1>. The man becomes a bear.",
        "subject_definitions: a bear\nsummary: [video editing + character replacement] "
        "The target video is an edited version of <Video 1> in which the man becomes a bear.",
    ],
)
def test_an_edit_prompt_that_holds_the_sentence_anywhere_keeps_it_once(prompt):
    assert edit_prompt(prompt) == prompt
