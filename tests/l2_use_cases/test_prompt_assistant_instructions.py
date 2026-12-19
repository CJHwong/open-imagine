import pytest

from studio.l1_entities.prompt_assistance import PromptReference
from studio.l1_entities.prompt_profile import FileLabel, PromptGuide
from studio.l2_use_cases.prompt_assistant_instructions import (
    GENERATION_TASKS,
    MAX_NOTE_CHARACTERS,
    asks_for_replacement,
    clean_answer,
    malformed_dialogue_tags,
    malformed_warning,
    merge_sections,
    missing_text,
    missing_text_warning,
    named_labels,
    quoted_lines,
    section_diff,
    section_names,
    split_change_note,
    stray_labels,
    system_text,
    tagged_lines,
    unnamed_sections,
    unnamed_sections_warning,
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


def test_tagged_lines_read_english_traditional_chinese_japanese_and_cantonese():
    prompt = "<d>I will be late.</d> <d>我會遲到。</d> <d>遅れます。</d> <d>我遲到喇。</d>"

    assert tagged_lines(prompt) == (
        "I will be late.",
        "我會遲到。",
        "遅れます。",
        "我遲到喇。",
    )


def test_a_mixed_language_tagged_line_stays_one_protected_text():
    prompt = "A woman waves. She says <d>Hello, 我遲到喇。I am here.</d> Fixed camera."

    assert tagged_lines(prompt) == ("Hello, 我遲到喇。I am here.",)
    assert missing_text(prompt, ("Hello, 我遲到喇。I am here.",)) == ()


def test_quoted_visible_text_is_not_treated_as_spoken_dialogue():
    # A subtitle, a sign and a title stay visible text: the presence check keeps the words,
    # and does not require a <d> tag around them.
    assert missing_text('A sign reads "OPEN".', ("OPEN",)) == ()
    assert missing_text('A subtitle reads "Two more minutes!".', ("Two more minutes!",)) == ()
    assert missing_text('The title "Arrival" appears on screen.', ("Arrival",)) == ()


def test_quoted_names_and_titles_survive_without_becoming_dialogue():
    assert missing_text('A poster for "Arrival" hangs on the wall.', ("Arrival",)) == ()
    assert missing_text('She reads the name "Mara" aloud.', ("Mara",)) == ()


def test_asks_for_replacement_reads_english_and_Chinese_instructions():
    assert asks_for_replacement('Replace her line with "我到了。"')
    assert asks_for_replacement("把她的台詞改成「我到了。」")
    assert not asks_for_replacement("Make the camera push in slowly.")


@pytest.mark.parametrize(
    "instruction",
    [
        "Replace the camera movement with a slow push in.",
        "Replace the red jacket with a blue one.",
        "Change the lighting to dusk.",
        "改成夜晚的燈光。",
        "把鏡頭換成特寫。",
        "Move her line to three seconds.",
        "Change the speaker to the man in the doorway.",
        "把她的台詞移到三秒。",
        "Change the timing of the scene.",
    ],
)
def test_a_picture_or_appearance_change_does_not_drop_dialogue_protection(instruction):
    assert not asks_for_replacement(instruction)


@pytest.mark.parametrize(
    "instruction",
    [
        "Replace her line with a whisper.",
        "Change the dialogue to Japanese.",
        "Change what she says to a whisper.",
        "改成她說「我到了。」",
        "把對白換成日文。",
        "セリフを変更してください。",
    ],
)
def test_a_deliberate_dialogue_change_allows_the_old_line_to_go(instruction):
    assert asks_for_replacement(instruction)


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
        image_labels=("<Picture 2>",),
    )

    assert "Attached pictures, in order: <Picture 2>." in text
    assert "<Picture 1> (keyframe)" in text
    assert "<Video 1> (video)" in text
    assert "<Audio 1> (audio)" in text
    assert "did not receive" in text
    assert "do not describe its contents" in text
    assert "Describe only the attached pictures." in text
    assert "Duration: 3.04 seconds" in text
    assert "Writing grammar: REF2VA" in text
    assert "Generation task" not in text


def test_user_text_names_each_attached_image_by_its_plan_label():
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        1,
        None,
        (
            PromptReference("picture", "<Picture 1>"),
            PromptReference("picture", "<Picture 2>"),
            PromptReference("picture", "<Picture 3>"),
        ),
        image_labels=("<Picture 3>",),
    )

    assert "Attached pictures, in order: <Picture 3>." in text
    assert "<Picture 1> (picture)" in text
    assert "<Picture 2> (picture)" in text
    assert "<Picture 3> (picture)" not in text


def test_user_text_keeps_the_old_plan_order_when_image_labels_are_absent():
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        2,
        None,
        (PromptReference("picture", "<Picture 1>"), PromptReference("picture", "<Picture 2>")),
    )

    assert "Attached pictures, in order: <Picture 1>, <Picture 2>." in text


def test_user_text_keeps_the_single_picture_plan_contract():
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        1,
        None,
        (PromptReference("picture", "<Picture 2>"),),
    )

    assert "Attached pictures, in order: <Picture 2>." in text


def test_user_text_names_a_source_clip_its_sound_and_a_later_track_as_unreceived():
    text = user_text(
        "enhance",
        "A runner crosses the bridge.",
        "",
        PROFILE.mode("ref2va"),
        0,
        None,
        (
            PromptReference("source", "<Audio 1>"),
            PromptReference("source", "<Video 1>"),
            PromptReference("video", "<Audio 2>"),
            PromptReference("video", "<Video 2>"),
            PromptReference("track", "<Audio 3>"),
        ),
        generation_mode="extend",
    )

    assert "Attached pictures" not in text
    assert "<Audio 1> (source)" in text
    assert "<Video 1> (source)" in text
    assert "<Audio 2> (video)" in text
    assert "<Video 2> (video)" in text
    assert "<Audio 3> (track)" in text
    assert "you did not receive their media" in text
    assert "do not describe its contents" in text
    assert "You received no picture, video or audio media. Describe none of them." in text
    assert "Attached video" not in text
    assert "Attached audio" not in text
    assert f"Generation task: {GENERATION_TASKS['extend']}" in text


def test_an_audio_drive_adds_no_label_and_no_conditioning_rule():
    # A drive track has no label. The plan omits it, so the writer is told of no audio and
    # invents no description of a track it never saw.
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        1,
        None,
        (PromptReference("picture", "<Picture 1>"),),
        image_labels=("<Picture 1>",),
        generation_mode="generate",
    )

    # No audio label is named as a file. The one mention is the rule against a made-up label.
    assert "<Audio 1>" not in text
    assert "No audio or video file is attached" in text
    assert "did not receive" not in text
    assert "Attached pictures, in order: <Picture 1>." in text


def test_a_keyframe_label_can_name_an_attached_picture():
    text = user_text(
        "enhance",
        "A kite rises.",
        "",
        PROFILE.mode("ref2va"),
        1,
        None,
        (PromptReference("keyframe", "<Picture 1>"), PromptReference("picture", "<Picture 2>")),
        image_labels=("<Picture 1>",),
    )

    assert "Attached pictures, in order: <Picture 1>." in text
    assert "<Picture 2> (picture)" in text


@pytest.mark.parametrize("generation_mode", ["generate", "edit", "extend", "video_to_audio", "remake"])
def test_each_generation_workflow_is_described_without_inventing_conditioning(generation_mode):
    text = user_text(
        "enhance",
        "A runner crosses the bridge.",
        "",
        PROFILE.mode("ref2va"),
        0,
        None,
        (PromptReference("source", "<Video 1>"),),
        generation_mode=generation_mode,
    )

    assert f"Generation task: {GENERATION_TASKS[generation_mode]}" in text
    assert text.count("Generation task:") == 1


def test_extend_generation_task_asks_for_only_the_new_part():
    assert GENERATION_TASKS["extend"] == "extend the source clip. Describe only what happens next, not the source."


def test_user_text_separates_the_writing_grammar_from_the_generation_task():
    text = user_text(
        "refine",
        "Existing prompt.",
        "Change the light.",
        PROFILE.mode("ref2va"),
        1,
        None,
        (PromptReference("keyframe", "<Picture 1>"),),
        image_labels=("<Picture 1>",),
        generation_mode="edit",
    )

    assert "Writing grammar: REF2VA (full-reference video with audio)" in text
    assert f"Generation task: {GENERATION_TASKS['edit']}" in text
    # The grammar's picture meaning is stated, and no separate Edit conditioning is invented.
    assert PROFILE.mode("ref2va").images in text
    assert "first frame" not in text


def test_user_text_numbers_pictures_from_one_when_the_request_names_no_plan():
    text = user_text("enhance", "A kite rises.", "", PROFILE.mode("ref2va"), 2, None)

    assert "Attached pictures, in order: <Picture 1>, <Picture 2>." in text
    assert "did not receive" not in text


@pytest.mark.parametrize(
    "answer",
    [
        "She says <d>また明日。[/d]",
        "She says </d>また明日。",
        "She says </d>また明日。<d>",
        "She says <d>one <d>two</d> three</d>",
        "She says <d>one</d></d>",
    ],
)
def test_malformed_dialogue_tags_detect_an_unordered_unpaired_or_nested_tag(answer):
    assert malformed_dialogue_tags(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "She says <d>また明日。</d>",
        "She says <D>one</D> and <d>two</d>",
        "No tag here.",
    ],
)
def test_well_ordered_dialogue_tags_pass(answer):
    assert not malformed_dialogue_tags(answer)


def test_malformed_warning_names_the_tag():
    assert malformed_warning() == "The model wrote a mismatched <d> tag. The prompt was kept as written."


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


def test_the_refine_rules_keep_dependent_parts_consistent_and_earlier_revisions():
    guide = PromptGuide(PROFILE.id, PROFILE.modes[0].id, "H3 guide text", (), PROFILE.source)
    sectioned = system_text("refine", guide, True)

    assert "earlier revision added" in sectioned
    assert "The parts of the prompt must agree." in sectioned
    assert "A change of the picture does not change a sound or music part." in sectioned
    assert "A time in the instruction is exact." in sectioned
    assert "If the change touches timing, keep the total duration." in sectioned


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


def test_section_diff_reads_the_merged_result_and_keeps_both_texts():
    answer = "detailed_description: [Shot 1] She runs.\nsummary: A girl runs in the rain."
    merged, _ = merge_sections(SECTIONED, answer)
    names = section_names(SECTIONED)

    diff = section_diff(SECTIONED, merged, names)

    assert [one.name for one in diff] == ["summary", "detailed_description"]
    assert diff[0].before == "summary: A girl walks in the rain."
    assert diff[0].after == "summary: A girl runs in the rain."
    assert diff[1].before.startswith("detailed_description:\n[Shot 1] She walks.")
    assert diff[1].after.startswith("detailed_description:\n[Shot 1] She runs.")


def test_section_diff_is_empty_when_the_model_changed_no_section():
    answer = "summary:\nA girl walks in the rain.\noverall_soundscape: Rain on stone."
    merged, _ = merge_sections(SECTIONED, answer)

    assert section_diff(SECTIONED, merged, section_names(SECTIONED)) == ()


def test_unnamed_sections_lists_each_changed_section_the_instruction_does_not_name():
    changed = ("summary", "detailed_description", "overall_soundscape")

    assert unnamed_sections(changed, "Change the summary to dusk.") == (
        "detailed_description",
        "overall_soundscape",
    )
    assert unnamed_sections(changed, "Change the detailed description to dusk.") == (
        "summary",
        "overall_soundscape",
    )
    assert unnamed_sections(changed, "Change the overall-soundscape to a storm.") == (
        "summary",
        "detailed_description",
    )
    # The instruction names no section, so each changed section is outside its named scope.
    assert unnamed_sections(changed, "Make it dusk.") == changed
    assert unnamed_sections(("summary",), "Change the summary to dusk.") == ()


def test_unnamed_sections_warning_names_each_section():
    assert unnamed_sections_warning(("summary",)) == (
        "The model changed a section the instruction did not name: summary. Check the prompt."
    )
    assert unnamed_sections_warning(("summary", "overall_soundscape")) == (
        "The model changed sections the instruction did not name: summary, overall_soundscape. Check the prompt."
    )


def test_named_labels_keeps_request_order_and_deduplicates():
    names = ("Audio", "Video")

    assert named_labels(names, "<Video 2> then <Audio 1>", "<Audio 1> and <Picture 3>") == ("<Video 2>", "<Audio 1>")
    assert named_labels((), "<Audio 1>") == ()


def test_stray_labels_ignores_a_named_label_and_a_label_of_another_kind():
    answer = "<Picture 1> shows her. <Audio 1> rides. <Audio 2> and <Video 1> are new. <audio 3> is prose."

    assert stray_labels(answer, (FileLabel("Audio"), FileLabel("Video")), ("<Audio 1>",)) == ("<Audio 2>", "<Video 1>")


AUDIO = (FileLabel("Audio", ("audio reuse", "audio reference")),)


@pytest.mark.parametrize(
    "answer",
    [
        "[Reference Generation + Audio Reuse] She says her line.",
        "[AUDIO REUSE] She says her line.",
        "[reference generation,audio  reuse] She says her line.",
    ],
)
def test_stray_labels_reads_a_task_type_in_any_case_spacing_and_separator(answer):
    assert stray_labels(answer, AUDIO, ()) == ("audio reuse",)


@pytest.mark.parametrize(
    "answer",
    [
        "[reference generation] ok\n[Shot 1: audio reuse suite] She clicks the mouse.",
        "[reference generation, no audio reuse] Every sound is new.",
        "[reference generation] The audio reuse is described in prose only.",
    ],
)
def test_stray_labels_takes_a_task_type_only_as_a_whole_bracket_item(answer):
    assert stray_labels(answer, AUDIO, ()) == ()


def test_a_reference_picture_is_said_to_be_no_frame_unless_the_plan_names_a_keyframe():
    brief = PROFILE.mode("ref2va").reference_brief

    plain = user_text("enhance", "A kite rises.", "", PROFILE.mode("ref2va"), 1, None)
    pictured = user_text(
        "enhance", "A kite rises.", "", PROFILE.mode("ref2va"), 1, None, (PromptReference("picture", "<Picture 1>"),)
    )
    keyed = user_text(
        "enhance", "A kite rises.", "", PROFILE.mode("ref2va"), 1, None, (PromptReference("keyframe", "<Picture 1>"),)
    )

    assert brief in plain and brief in pictured
    # The plan says the picture is a frame, so the rule against `keyframe completion` is not said.
    assert brief not in keyed
    # A mode whose guide makes every picture a frame has no such rule.
    assert "keyframe completion" not in user_text("enhance", "A kite rises.", "", PROFILE.mode("i2va"), 1, None)
