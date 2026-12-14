import pytest

from studio.l1_entities.prompt_assistance import PromptReference
from studio.l2_use_cases.prompt_assistant_instructions import (
    asks_for_replacement,
    clean_answer,
    malformed_dialogue_tags,
    malformed_warning,
    missing_text,
    missing_text_warning,
    quoted_lines,
    tagged_lines,
    user_text,
)
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE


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


def test_missing_text_matches_inside_a_tag_with_a_language_note():
    assert missing_text("A vendor. <d>[English] Two more minutes!</d>", ("Two more minutes!",)) == ()


def test_missing_text_matches_visible_text_outside_a_tag():
    # The sign is visible text, not speech. Requiring a <d> tag would make it speak.
    assert missing_text('A sign reads "OPEN" above the door.', ("OPEN",)) == ()


def test_missing_text_is_case_sensitive():
    assert missing_text("A vendor. <d>two more minutes!</d>", ("Two more minutes!",)) == ("Two more minutes!",)


def test_tagged_lines_folds_whitespace_and_deduplicates():
    assert tagged_lines("She says <d>你好，\n我遲到了。</d> twice: <d>你好， 我遲到了。</d>") == (  # noqa: RUF001
        "你好， 我遲到了。",  # noqa: RUF001
    )


def test_asks_for_replacement_reads_english_and_Chinese_instructions():
    assert asks_for_replacement('Replace her line with "我到了。"')
    assert asks_for_replacement("把她的台詞改成「我到了。」")
    assert not asks_for_replacement("Make the camera push in slowly.")


def test_user_text_uses_the_plan_labels_and_names_media_the_writer_did_not_receive():
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        1,
        3.04,
        (
            PromptReference("keyframe", "<Picture 1>"),
            PromptReference("picture", "<Picture 2>"),
            PromptReference("video", "<Video 1>"),
            PromptReference("audio", "<Audio 1>"),
        ),
    )

    assert "Attached pictures, in order: <Picture 2>." in text
    assert "<Picture 1> (keyframe)" in text
    assert "<Video 1> (video)" in text
    assert "<Audio 1> (audio)" in text
    assert "did not receive" in text
    assert "do not describe its contents" in text
    assert "Duration: 3.04 seconds" in text


def test_user_text_numbers_pictures_from_one_when_the_request_names_no_plan():
    text = user_text("enhance", "A kite rises.", "", PROFILE.mode("ref2va"), 2, None)

    assert "Attached pictures, in order: <Picture 1>, <Picture 2>." in text
    assert "did not receive" not in text


def test_malformed_dialogue_tags_detect_an_unclosed_or_unopened_tag():
    assert malformed_dialogue_tags("She says <d>また明日。[/d]")
    assert malformed_dialogue_tags("She says </d>また明日。")
    assert not malformed_dialogue_tags("She says <d>また明日。</d>")
    assert not malformed_dialogue_tags("No tag here.")


def test_malformed_warning_names_the_tag():
    assert malformed_warning() == "The model wrote an unclosed <d> tag. The prompt was kept as written."


def test_missing_text_warning_names_each_missing_line():
    assert missing_text_warning(("A", "B")) == (
        'The model did not keep the quoted text verbatim: "A"; "B". The prompt was kept as written.'
    )
