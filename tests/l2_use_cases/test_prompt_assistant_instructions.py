import pytest

from studio.l2_use_cases.prompt_assistant_instructions import clean_answer


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("  A kite. \n", "A kite."),
        pytest.param(
            "<think>First thought</think><think>Another</think> A kite.",
            "<think>Another</think> A kite.",
            id="one-leading-think-block",
        ),
        pytest.param('A sign reads "</think>".', 'A sign reads "</think>".', id="literal-closing-tag"),
        pytest.param("<think> A kite.", "<think> A kite.", id="unclosed-opening-tag"),
        pytest.param("<think>Thinking</think>\n```text\nA kite.\n```", "A kite.", id="tagged-fence"),
        pytest.param("```\nA kite.\n```", "A kite.", id="untagged-fence"),
        pytest.param("```A kite.\nIt rises.\n```", "A kite.\nIt rises.", id="first-line-is-prompt"),
        ("```A kite.```", "A kite."),
        ("```\nA kite.", "```\nA kite."),
    ],
)
def test_answer_keeps_the_prompt_and_removes_outer_reasoning_and_fences(answer, expected):
    assert clean_answer(answer) == expected
