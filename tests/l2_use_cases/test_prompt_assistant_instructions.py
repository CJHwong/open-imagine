import pytest

from studio.l1_entities.prompt_assistance import PromptReference
from studio.l1_entities.prompt_profile import PromptGuide
from studio.l2_use_cases.prompt_assistant_instructions import (
    MAX_NOTE_CHARACTERS,
    asks_for_replacement,
    clean_answer,
    malformed_dialogue_tags,
    malformed_warning,
    merge_sections,
    missing_text,
    missing_text_warning,
    quoted_lines,
    section_names,
    split_change_note,
    system_text,
    tagged_lines,
    user_text,
)
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE

SECTIONED = """\
Reference generation task.
summary: A girl walks in the rain.

detailed_description:
[Shot 1] She walks. note: the rain is heavy.
She stops.

overall_soundscape: Rain on stone."""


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


@pytest.mark.parametrize(
    "answer, prompt, note",
    [
        ("A kite rises.\nCHANGE: The kite is red now.", "A kite rises.", "The kite is red now."),
        pytest.param(
            "A kite.\n\n**Change:**  Made  the kite red. ", "A kite.", "Made the kite red.", id="markdown-label"
        ),
        pytest.param("A kite.\n- Changes: `none`", "A kite.", "none", id="list-mark-and-plural"),
        pytest.param("A kite rises.", "A kite rises.", "", id="no-note"),
        pytest.param("CHANGE: the wind\nA kite rises.", "CHANGE: the wind\nA kite rises.", "", id="not-the-last-line"),
        pytest.param("A sign reads: no change: stay.", "A sign reads: no change: stay.", "", id="word-inside-a-line"),
        pytest.param("CHANGE: only a note", "", "only a note", id="no-prompt"),
    ],
)
def test_refine_answer_splits_into_the_prompt_and_the_last_change_line(answer, prompt, note):
    assert split_change_note(answer) == (prompt, note)


def test_a_long_change_note_is_cut():
    prompt, note = split_change_note("A kite.\nCHANGE: " + "word " * 100)

    assert prompt == "A kite."
    assert len(note) == MAX_NOTE_CHARACTERS and note.endswith("…")


@pytest.mark.parametrize(
    "prompt, names",
    [
        (SECTIONED, ("summary", "detailed_description", "overall_soundscape")),
        ("A kite rises.", ()),
        ("summary: A kite rises.", ()),
        ("summary: one\nsummary: two", ()),
    ],
)
def test_a_prompt_has_sections_when_it_names_two_or_more_once_each(prompt, names):
    assert section_names(prompt) == names


def test_a_sectioned_refine_asks_for_the_changed_sections_only():
    guide = PromptGuide(PROFILE.id, PROFILE.modes[0].id, "H3 guide text", (), PROFILE.source)
    names = section_names(SECTIONED)

    whole = system_text("refine", guide)
    sectioned = system_text("refine", guide, True)
    request = user_text("refine", SECTIONED, "Make her run.", PROFILE.modes[0], 0, 7.0, sections=names)

    assert "TASK: REFINE\n" in whole and "Output the whole revised prompt." in whole
    assert "TASK: REFINE SECTIONS" in sectioned and "Output only the sections that change." in sectioned
    assert "Sections of the existing prompt, in order: summary, detailed_description, overall_soundscape." in request
    assert "Sections of" not in user_text("refine", SECTIONED, "Make her run.", PROFILE.modes[0], 0, 7.0)


@pytest.mark.parametrize("operation, sectioned", [("enhance", False), ("refine", False), ("refine", True)])
def test_the_callers_rules_follow_the_rules_of_the_operation(operation, sectioned):
    guide = PromptGuide(PROFILE.id, PROFILE.modes[0].id, "H3 guide text", (), PROFILE.source)
    plain = system_text(operation, guide, sectioned)

    custom = system_text(operation, guide, sectioned, "  Write the dialogue in Japanese.\n")

    # The text of each caller starts with the same guide and rules, so one prefix cache serves them.
    assert custom.startswith(plain + "\n\nUSER RULES\n")
    assert custom.endswith("<user_rules>\nWrite the dialogue in Japanese.\n</user_rules>")
    assert "The guide and the rules above come first." in custom
    assert ("only to the text that the instruction changes" in custom) == (operation == "refine")


@pytest.mark.parametrize("custom", ["", " \n\t"])
def test_no_rules_of_the_caller_leave_the_system_text_as_it_is(custom):
    guide = PromptGuide(PROFILE.id, PROFILE.modes[0].id, "H3 guide text", (), PROFILE.source)

    assert system_text("refine", guide, True, custom) == system_text("refine", guide, True)


def test_merge_replaces_the_answered_sections_and_keeps_each_other_character():
    answer = "Here it is.\ndetailed_description: [Shot 1] She runs.\nnote: the rain is light.\nsummary: A girl runs in the rain."

    merged, changed = merge_sections(SECTIONED, answer)

    assert changed == ("summary", "detailed_description")
    assert (
        merged
        == """\
Reference generation task.
summary: A girl runs in the rain.

detailed_description:
[Shot 1] She runs.
note: the rain is light.

overall_soundscape: Rain on stone."""
    )


def test_merge_ignores_a_section_that_only_changes_its_layout():
    answer = "summary:\nA girl walks in the rain.\noverall_soundscape: Rain on stone."

    assert merge_sections(SECTIONED, answer) == (SECTIONED, ())
