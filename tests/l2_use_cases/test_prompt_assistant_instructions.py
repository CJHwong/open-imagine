import pytest

from studio.l2_use_cases.prompt_assistant_instructions import (
    clean_answer,
    dialogue_warning,
    missing_dialogue,
    quoted_lines,
)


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


def test_quoted_lines_folds_whitespace_and_deduplicates():
    assert quoted_lines('She says "Two   more minutes!" and "Two more minutes!".', "no quotes") == (
        "Two more minutes!",
    )


def test_quoted_lines_skips_an_empty_or_whitespace_pair():
    assert quoted_lines('He said "" aloud.') == ()
    assert quoted_lines('He said "   " aloud.') == ()


def test_missing_dialogue_matches_inside_a_tag_with_a_language_note():
    assert missing_dialogue("A vendor. <d>[English] Two more minutes!</d>", ("Two more minutes!",)) == ()


def test_missing_dialogue_is_case_sensitive():
    assert missing_dialogue("A vendor. <d>two more minutes!</d>", ("Two more minutes!",)) == ("Two more minutes!",)


def test_dialogue_warning_names_each_missing_line():
    assert dialogue_warning(("A", "B")) == (
        'The model did not keep the quoted line(s) inside a <d> tag: "A"; "B". The prompt was kept as written.'
    )
