import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import BackendBusy, Cancelled, InvalidJob, UnsupportedInput
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import (
    LanguageReply,
    PromptAssistRequest,
    PromptAssistTimings,
    PromptReference,
)
from studio.l1_entities.prompt_profile import PromptGuide
from studio.l2_use_cases.assist_prompt_use_case import (
    MAX_CUSTOM_INSTRUCTIONS_CHARACTERS,
    MAX_PROMPT_CHARACTERS,
    AssistPromptUseCase,
)
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l3_interface_adapters.gateways.in_memory.language_model_catalog_gateway import (
    InMemoryLanguageModelCatalogGateway,
)
from studio.l3_interface_adapters.gateways.in_memory.operation_gateway import InMemoryOperationGateway
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE

REQUEST = PromptAssistRequest("enhance", " A kite rises. ", "minimax_h3")
PICTURE = ReferenceImage(b"opaque to the use case", 32, 24)


@pytest.fixture
def assistant():
    text = Mock(spec=LanguageModelGateway)
    text.capabilities.return_value = LanguageCapabilities("text_writer", "Text writer", max_output_tokens=320)
    text.is_loaded.return_value = False
    text.generate.return_value = LanguageReply(" A red kite rises. ", 34, 7, 0.25, 0.5, 12, 2.5)
    vision = Mock(spec=LanguageModelGateway)
    vision.capabilities.return_value = LanguageCapabilities(
        "vision_writer", "Vision writer", inputs=("text", "image"), max_images=3
    )
    vision.is_loaded.return_value = False
    vision.generate.return_value = text.generate.return_value
    catalog = InMemoryLanguageModelCatalogGateway({"text_writer": text, "vision_writer": vision})
    profiles = Mock(spec=PromptProfileGateway)
    profiles.profiles.return_value = (PROFILE,)
    profiles.profile_for.side_effect = lambda target: PROFILE if target in PROFILE.target_models else None
    profiles.guide.side_effect = lambda profile, mode: PromptGuide(profile, mode, "H3 guide text", (), PROFILE.source)
    residency = Mock(spec=ModelResidencyGateway)
    lock = threading.Lock()
    return SimpleNamespace(
        run=AssistPromptUseCase(catalog, profiles, residency, lock).execute,
        catalog=catalog,
        profiles=profiles,
        residency=residency,
        lock=lock,
        text=text,
        vision=vision,
    )


def test_text_enhance_reports_the_gateways_load_time_and_reuses_the_resident_model(assistant):
    clock = iter((10.0, 16.0, 20.0, 22.0))
    run = AssistPromptUseCase(
        assistant.catalog, assistant.profiles, assistant.residency, assistant.lock, lambda: next(clock)
    ).execute
    reply = assistant.text.generate.return_value

    def generate(*args):
        load_seconds = 0.0 if assistant.text.is_loaded.return_value else 3.0
        assistant.text.is_loaded.return_value = True
        return replace(reply, load_seconds=load_seconds)

    assistant.text.generate.side_effect = generate

    cold = run(REQUEST)
    warm = run(REQUEST)

    assert cold.prompt == warm.prompt == "A red kite rises."
    assert cold.target_mode == PROFILE.default_mode == "t2va"
    assert cold.target_model == "minimax_h3"
    assert cold.profile == PROFILE.id
    assert cold.language_model == "text_writer"
    assert cold.cold_start is True
    assert warm.cold_start is False
    assert cold.timings == PromptAssistTimings(3.0, 0.25, 0.5, 6.0)
    assert warm.timings == PromptAssistTimings(0.0, 0.25, 0.5, 2.0)
    assistant.text.load.assert_not_called()
    assert (
        cold.prompt_tokens,
        cold.cached_prompt_tokens,
        cold.generated_tokens,
        cold.images,
        cold.peak_memory_gib,
    ) == (34, 12, 7, 0, 2.5)
    system, user, pictures, max_tokens, should_stop = assistant.text.generate.call_args.args
    assert "<guide>\nH3 guide text\n</guide>" in system
    assert "TASK: ENHANCE" in system
    assert user.endswith("Request:\nA kite rises.")
    assert pictures == ()
    assert max_tokens == 320
    assert not should_stop()
    assistant.residency.release_active.assert_not_called()
    assert not assistant.lock.locked()


def test_the_callers_rules_reach_the_model_after_the_rules_of_the_operation(assistant):
    assistant.run(replace(REQUEST, custom_instructions="Name no brand."))

    system = assistant.text.generate.call_args.args[0]
    assert system.index("TASK: ENHANCE") < system.index("USER RULES")
    assert system.endswith("<user_rules>\nName no brand.\n</user_rules>")


@pytest.mark.parametrize("duration_seconds", [3.04, 4.0, 15.0])
def test_refine_with_pictures_infers_the_image_mode_and_passes_the_edit_instruction(assistant, duration_seconds):
    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            instruction=" Make the kite red. ",
            images=(PICTURE, PICTURE),
            language_model="vision_writer",
            duration_seconds=duration_seconds,
        )
    )

    assert result.target_mode == PROFILE.image_mode == "ref2va"
    assert result.images == 2
    assistant.profiles.guide.assert_called_once_with(PROFILE.id, "ref2va")
    assistant.residency.claim.assert_called_once_with("vision_writer")
    assistant.text.generate.assert_not_called()
    system, user, pictures, _, _ = assistant.vision.generate.call_args.args
    assert "TASK: REFINE" in system
    assert f"Duration: {duration_seconds:g} seconds" in user
    assert "<Picture 1>, <Picture 2>" in user
    assert PROFILE.mode("ref2va").images in user
    assert user.endswith("Existing prompt:\nA kite rises.\n\nInstruction:\nMake the kite red.")
    assert pictures == (PICTURE, PICTURE)


def test_refine_takes_the_change_note_out_of_the_prompt_and_enhance_keeps_each_line(assistant):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(reply, text="A red kite rises.\nCHANGE: The kite is red now.")

    refined = assistant.run(replace(REQUEST, operation="refine", instruction="Make the kite red."))
    enhanced = assistant.run(REQUEST)

    assert (refined.prompt, refined.note) == ("A red kite rises.", "The kite is red now.")
    assert "CHANGE:" in assistant.text.generate.call_args_list[0].args[0]
    assert (enhanced.prompt, enhanced.note) == ("A red kite rises.\nCHANGE: The kite is red now.", "")


SECTIONED = "summary: A kite rises.\n\noverall_soundscape: Wind."


def test_refine_of_a_sectioned_prompt_merges_the_changed_sections(assistant):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(reply, text="summary: A red kite rises.\nCHANGE: The kite is red.")
    request = replace(REQUEST, operation="refine", prompt=f" {SECTIONED} ", instruction="Make the kite red.")

    refined = assistant.run(request)

    assert refined.prompt == "summary: A red kite rises.\n\noverall_soundscape: Wind."
    assert refined.note == "The kite is red."
    system, user = assistant.text.generate.call_args.args[:2]
    assert "TASK: REFINE SECTIONS" in system
    assert "Sections of the existing prompt, in order: summary, overall_soundscape." in user


@pytest.mark.parametrize(
    "answer, message",
    [
        ("summary: A kite rises.\nCHANGE: Nothing.", "changed no section of the prompt"),
        ("CHANGE: Nothing.", "returned an empty prompt"),
    ],
)
def test_refine_of_a_sectioned_prompt_refuses_an_answer_without_a_change(assistant, answer, message):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(reply, text=answer)

    with pytest.raises(InvalidJob, match=message):
        assistant.run(replace(REQUEST, operation="refine", prompt=SECTIONED, instruction="Make the kite red."))


def test_refine_with_only_a_change_note_has_no_prompt(assistant):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(reply, text="CHANGE: nothing")

    with pytest.raises(InvalidJob, match="returned an empty prompt"):
        assistant.run(replace(REQUEST, operation="refine", instruction="Make the kite red."))


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"operation": "rewrite"}, "operation must be one of enhance, refine"),
        ({"prompt": " \n"}, "Write a prompt first"),
        ({"operation": "refine", "prompt": ""}, "Send the prompt to refine"),
        ({"operation": "refine", "instruction": " "}, "Refine needs an instruction"),
        ({"prompt": "x" * (MAX_PROMPT_CHARACTERS + 1)}, "at most 20000 characters"),
        ({"operation": "refine", "instruction": "x" * (MAX_PROMPT_CHARACTERS + 1)}, "at most 20000 characters"),
        (
            {"custom_instructions": "x" * (MAX_CUSTOM_INSTRUCTIONS_CHARACTERS + 1)},
            "custom_instructions holds at most 2000 characters",
        ),
        ({"language_model": "unknown"}, "Offered: text_writer, vision_writer"),
        ({"target_model": "unknown"}, "No prompt profile covers unknown. Covered: minimax_h3, minimax_h3_flash"),
        ({"target_model": ""}, "No prompt profile covers an unnamed target model"),
        ({"target_mode": "unknown"}, "Modes: t2va, i2va, fl2va, l2va, ref2va, extend"),
        ({"images": (PICTURE,) * 4, "language_model": "vision_writer"}, "Vision writer reads at most 3 pictures"),
        (
            {"images": (PICTURE,) * 2, "language_model": "vision_writer", "target_mode": "i2va"},
            "I2VA takes at most 1 pictures",
        ),
        pytest.param(
            {"images": (PICTURE,), "language_model": "vision_writer", "target_mode": "fl2va"},
            r"FL2VA needs 2 picture\(s\); the request carries 1",
            id="missing-last-frame",
        ),
    ],
)
def test_invalid_requests_are_refused_before_any_claim_or_inference(assistant, changes, message):
    with pytest.raises(InvalidJob, match=message):
        assistant.run(replace(REQUEST, **changes))

    assistant.residency.claim.assert_not_called()
    assistant.text.generate.assert_not_called()
    assistant.vision.generate.assert_not_called()
    assistant.profiles.guide.assert_not_called()


@pytest.mark.parametrize("offer_vision", [True, False])
def test_text_model_refuses_pictures_and_names_the_available_vision_model(assistant, offer_vision):
    models = {"text_writer": assistant.text}
    if offer_vision:
        models["vision_writer"] = assistant.vision
    run = AssistPromptUseCase(
        InMemoryLanguageModelCatalogGateway(models), assistant.profiles, assistant.residency, assistant.lock
    )

    with pytest.raises(UnsupportedInput, match="Text writer reads text only") as failure:
        run.execute(replace(REQUEST, images=(PICTURE,)))

    assert ("Models that read pictures: vision_writer." in str(failure.value)) is offer_vision
    assistant.residency.claim.assert_not_called()
    assistant.text.load.assert_not_called()
    assistant.vision.load.assert_not_called()


def test_text_to_video_mode_refuses_a_picture_even_with_a_vision_model(assistant):
    with pytest.raises(UnsupportedInput, match="T2VA takes no pictures"):
        assistant.run(replace(REQUEST, language_model="vision_writer", target_mode="t2va", images=(PICTURE,)))

    assistant.residency.claim.assert_not_called()
    assistant.vision.load.assert_not_called()


def test_a_model_can_offer_enhance_without_refine(assistant):
    assistant.text.capabilities.return_value = replace(
        assistant.text.capabilities.return_value, operations=("enhance",)
    )

    with pytest.raises(InvalidJob, match="Text writer does not refine prompts"):
        assistant.run(replace(REQUEST, operation="refine", instruction="Make it red"))

    assistant.residency.claim.assert_not_called()
    assistant.text.load.assert_not_called()


def test_a_studio_with_no_language_models_refuses_the_request(assistant):
    run = AssistPromptUseCase(
        InMemoryLanguageModelCatalogGateway({}), assistant.profiles, assistant.residency, assistant.lock
    )
    with pytest.raises(InvalidJob, match="offers no language model"):
        run.execute(REQUEST)
    assistant.residency.claim.assert_not_called()


def test_a_busy_engine_refuses_to_read_the_guide_or_claim_the_slot(assistant):
    with assistant.lock, pytest.raises(BackendBusy):
        assistant.run(REQUEST)

    assistant.profiles.guide.assert_not_called()
    assistant.residency.claim.assert_not_called()
    assistant.text.load.assert_not_called()


def test_failed_generation_frees_the_active_model_and_unlocks_the_engine(assistant):
    error = RuntimeError("generation failed")
    assistant.text.generate.side_effect = error

    with pytest.raises(RuntimeError) as failure:
        assistant.run(REQUEST)

    assert failure.value is error
    assistant.residency.release_active.assert_called_once_with()
    assert not assistant.lock.locked()


def test_a_nonresident_model_is_released_after_success(assistant):
    assistant.text.capabilities.return_value = replace(assistant.text.capabilities.return_value, stays_resident=False)

    assert assistant.run(REQUEST).prompt == "A red kite rises."
    assistant.residency.release_active.assert_called_once_with()
    assert not assistant.lock.locked()


def test_a_nonresident_retry_runs_inside_the_same_claim(assistant):
    assistant.text.capabilities.return_value = replace(assistant.text.capabilities.return_value, stays_resident=False)
    events: list[str] = []
    assistant.residency.claim.side_effect = lambda model: events.append("claim")
    assistant.residency.release_active.side_effect = lambda: events.append("release")
    missing = LanguageReply("A vendor flips noodles.", 34, 7, 0.25, 0.5)
    kept = LanguageReply("A vendor flips noodles. <d>Two more minutes!</d>", 34, 7, 0.25, 0.5)
    assistant.text.generate.side_effect = lambda *args: (
        events.append("generate") or (kept if events.count("generate") == 2 else missing)
    )

    result = assistant.run(replace(REQUEST, prompt='She says "Two more minutes!" to a customer.'))

    assert events == ["claim", "generate", "generate", "release"]
    assert result.prompt == "A vendor flips noodles. <d>Two more minutes!</d>"
    assert result.warning == ""


def test_a_failed_retry_on_a_nonresident_model_releases_once(assistant):
    assistant.text.capabilities.return_value = replace(assistant.text.capabilities.return_value, stays_resident=False)
    missing = LanguageReply("A vendor flips noodles.", 34, 7, 0.25, 0.5)
    assistant.text.generate.side_effect = [missing, RuntimeError("the retry failed")]

    result = assistant.run(replace(REQUEST, prompt='She says "Two more minutes!" to a customer.'))

    assert assistant.text.generate.call_count == 2
    assistant.residency.release_active.assert_called_once_with()
    assert result.prompt == "A vendor flips noodles."


def test_an_answer_with_only_reasoning_is_refused(assistant):
    assistant.text.generate.return_value = replace(assistant.text.generate.return_value, text="<think>Idea</think>  ")

    with pytest.raises(InvalidJob, match="Text writer returned an empty prompt"):
        assistant.run(REQUEST)

    assert not assistant.lock.locked()


def test_a_truncated_answer_is_refused_even_if_it_contains_a_prompt(assistant):
    assistant.text.generate.return_value = replace(assistant.text.generate.return_value, truncated=True)

    with pytest.raises(InvalidJob, match="Text writer reached its 320-token answer budget"):
        assistant.run(REQUEST)

    assert not assistant.lock.locked()


@pytest.mark.parametrize("mode", ["i2va", "fl2va", "l2va", "ref2va"])
def test_a_text_model_writes_in_a_picture_mode_without_the_pictures(assistant, mode):
    result = assistant.run(replace(REQUEST, operation="refine", instruction="Make her smile.", target_mode=mode))

    assert result.target_mode == mode
    assistant.profiles.guide.assert_called_once_with(PROFILE.id, mode)
    _system, user, pictures, *_ = assistant.text.generate.call_args.args
    assert pictures == ()
    assert f"Writing grammar: {mode.upper()}" in user
    assert "No pictures are attached." in user
    assert PROFILE.mode(mode).images in user
    assert "Keep each picture label, subject label and subject description" in user


def test_a_vision_model_writes_without_the_pictures_that_the_caller_keeps_back(assistant):
    result = assistant.run(replace(REQUEST, language_model="vision_writer", target_mode="ref2va"))

    assert (result.target_mode, result.images) == ("ref2va", 0)
    _, user, pictures, *_ = assistant.vision.generate.call_args.args
    assert pictures == ()
    assert "No pictures are attached." in user


def test_a_request_with_pictures_sends_all_that_the_mode_needs(assistant):
    with pytest.raises(InvalidJob, match=r"FL2VA needs 2 picture\(s\); the request carries 1"):
        assistant.run(replace(REQUEST, language_model="vision_writer", target_mode="fl2va", images=(PICTURE,)))

    assistant.residency.claim.assert_not_called()
    assistant.vision.generate.assert_not_called()


def test_a_text_to_video_request_has_no_picture_note(assistant):
    assistant.run(replace(REQUEST, target_mode="t2va"))

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "picture" not in user.lower()


TRANSLATED_TEXT = "A vendor flips noodles. <d>[Chinese] 两分钟！</d>"  # noqa: RUF001 - the recorded answer
TRANSLATED = LanguageReply(TRANSLATED_TEXT, 34, 7, 0.25, 0.5, peak_memory_gib=2.5)
KEPT = LanguageReply("A vendor flips noodles. <d>Two more minutes!</d>", 34, 7, 0.25, 0.5, peak_memory_gib=2.5)
SPOKEN_REQUEST = replace(REQUEST, prompt='She says "Two more minutes!" to a customer.')


def test_a_quoted_line_missing_from_a_dialogue_tag_is_retried_once(assistant):
    assistant.text.generate.side_effect = [TRANSLATED, KEPT]

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == "A vendor flips noodles. <d>Two more minutes!</d>"
    assert result.warning == ""


def test_a_quoted_line_still_missing_after_one_retry_is_kept_with_a_warning(assistant):
    assistant.text.generate.side_effect = [TRANSLATED, TRANSLATED]

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == TRANSLATED_TEXT
    assert '"Two more minutes!"' in result.warning
    assert "prompt was kept" in result.warning


def test_a_truncated_retry_keeps_the_first_answer_with_the_warning(assistant):
    assistant.text.generate.side_effect = [TRANSLATED, replace(TRANSLATED, truncated=True)]

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == TRANSLATED_TEXT
    assert '"Two more minutes!"' in result.warning


def test_a_failed_retry_keeps_the_first_answer_with_the_warning(assistant):
    assistant.text.generate.side_effect = [TRANSLATED, RuntimeError("the second load failed")]

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == TRANSLATED_TEXT
    assert '"Two more minutes!"' in result.warning
    assistant.residency.release_active.assert_called_once()


SPOKEN_SECTIONS = 'summary: She says "Two more minutes!".\n\noverall_soundscape: Wind.'
SPOKEN_REFINE = replace(REQUEST, operation="refine", prompt=SPOKEN_SECTIONS, instruction="Make her shout.")
SHOUTED = replace(KEPT, text="summary: She shouts <d>[Chinese] 两分钟！</d>\nCHANGE: She shouts.")  # noqa: RUF001


def test_a_sectioned_retry_that_changes_no_section_keeps_the_first_answer(assistant):
    unchanged = replace(KEPT, text='summary: She says "Two more minutes!".\nCHANGE: Nothing.')
    assistant.text.generate.side_effect = [SHOUTED, unchanged]

    result = assistant.run(SPOKEN_REFINE)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == "summary: She shouts <d>[Chinese] 两分钟！</d>\n\noverall_soundscape: Wind."  # noqa: RUF001
    assert result.note == "She shouts."
    assert '"Two more minutes!"' in result.warning


def test_a_sectioned_retry_that_keeps_the_line_gives_its_own_prompt_and_note(assistant):
    kept = replace(KEPT, text="summary: She shouts <d>Two more minutes!</d>\nCHANGE: She shouts the line.")
    assistant.text.generate.side_effect = [SHOUTED, kept]

    result = assistant.run(SPOKEN_REFINE)

    assert result.prompt == "summary: She shouts <d>Two more minutes!</d>\n\noverall_soundscape: Wind."
    assert result.note == "She shouts the line."
    # The instruction names no section, so the changed summary is outside its named scope.
    assert "changed a section the instruction did not name: summary" in result.warning


def test_a_quoted_line_inside_a_dialogue_tag_is_not_retried(assistant):
    assistant.text.generate.return_value = KEPT

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


def test_a_language_note_inside_the_dialogue_tag_still_keeps_the_line(assistant):
    assistant.text.generate.return_value = LanguageReply(
        "A vendor flips noodles. <d>[English] Two more minutes!</d>", 34, 7, 0.25, 0.5
    )

    result = assistant.run(SPOKEN_REQUEST)

    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


SIGN_REQUEST = replace(REQUEST, prompt='A neon sign that reads "OPEN" flickers above a door.')
SIGN_KEPT = LanguageReply('A neon sign reading "OPEN" flickers above a door.', 34, 7, 0.25, 0.5)


def test_visible_text_in_quotes_is_not_retried_or_warned_about(assistant):
    assistant.text.generate.return_value = SIGN_KEPT

    result = assistant.run(SIGN_REQUEST)

    assert assistant.text.generate.call_count == 1
    assert result.prompt == 'A neon sign reading "OPEN" flickers above a door.'
    assert result.warning == ""


CANTONESE = "A woman passes a shop. She says <d>你好，我遲到了。</d> Fixed camera."  # noqa: RUF001 - the spoken line
NO_LINE = "A woman passes a shop. Fixed camera."


def test_refine_protects_a_tagged_line_when_the_instruction_changes_something_else(assistant):
    assistant.text.generate.side_effect = [
        LanguageReply(NO_LINE, 34, 7, 0.25, 0.5),
        LanguageReply(CANTONESE, 34, 7, 0.25, 0.5),
    ]

    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            prompt=CANTONESE,
            instruction="Make the camera push in slowly.",
        )
    )

    assert assistant.text.generate.call_count == 2
    assert result.prompt == CANTONESE
    assert result.warning == ""


def test_a_camera_replacement_keeps_the_tagged_line_protected(assistant):
    assistant.text.generate.side_effect = [
        LanguageReply(NO_LINE, 34, 7, 0.25, 0.5),
        LanguageReply(CANTONESE, 34, 7, 0.25, 0.5),
    ]

    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            prompt=CANTONESE,
            instruction="Replace the camera movement with a slow push in.",
        )
    )

    assert assistant.text.generate.call_count == 2
    assert result.prompt == CANTONESE
    assert result.warning == ""


def test_refine_allows_replacing_a_tagged_line_when_the_instruction_asks(assistant):
    replaced = "A woman passes a shop. She says <d>我到了。</d> Fixed camera."
    assistant.text.generate.return_value = LanguageReply(replaced, 34, 7, 0.25, 0.5)

    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            prompt="A woman passes a shop. She says <d>I will be late.</d> Fixed camera.",
            instruction='Replace her line with "我到了。"',
        )
    )

    assert assistant.text.generate.call_count == 1
    assert result.prompt == replaced
    assert result.warning == ""


def test_plan_labels_reach_the_writer_prompt(assistant):
    assistant.text.generate.return_value = LanguageReply("A red kite rises.", 34, 7, 0.25, 0.5)

    assistant.run(replace(REQUEST, references=(PromptReference("video", "<Video 1>"),)))

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "<Video 1> (video)" in user
    assert "did not receive" in user


MALFORMED = LanguageReply("A man speaks <d>また明日。[/d]", 34, 7, 0.25, 0.5)
FIXED = LanguageReply("A man speaks <d>また明日。</d>", 34, 7, 0.25, 0.5)


def test_an_unclosed_dialogue_tag_is_retried_once(assistant):
    assistant.text.generate.side_effect = [MALFORMED, FIXED]

    result = assistant.run(REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == "A man speaks <d>また明日。</d>"
    assert result.warning == ""


def test_an_unclosed_tag_after_one_retry_is_kept_with_a_warning(assistant):
    assistant.text.generate.side_effect = [MALFORMED, MALFORMED]

    result = assistant.run(REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == "A man speaks <d>また明日。[/d]"
    assert result.warning == "The model wrote a mismatched <d> tag. The prompt was kept as written."


def test_a_prompt_takes_the_operation_slot_when_the_slot_is_free(assistant):
    operations = InMemoryOperationGateway(max_queue=8)
    run = AssistPromptUseCase(
        assistant.catalog,
        assistant.profiles,
        assistant.residency,
        assistant.lock,
        operations=operations,
    ).execute

    assert run(REQUEST).prompt == "A red kite rises."
    assert not operations.busy()
    assert not assistant.lock.locked()


def test_a_queued_video_operation_keeps_its_slot_and_the_prompt_is_refused(assistant):
    operations = InMemoryOperationGateway(max_queue=8)
    operations.begin({"kind": "image", "workspace": "image", "mode": "generate"})
    video = operations.begin({"kind": "video", "workspace": "video", "mode": "generate"}, queued=True)
    run = AssistPromptUseCase(
        assistant.catalog,
        assistant.profiles,
        assistant.residency,
        assistant.lock,
        operations=operations,
    ).execute

    with pytest.raises(BackendBusy, match="studio is busy"):
        run(REQUEST)

    assert operations.get(video["id"])["status"] == "queued"
    assert operations.queue_position(video["id"]) == 1
    assistant.residency.claim.assert_not_called()
    assistant.text.generate.assert_not_called()
    assert not assistant.lock.locked()


def test_a_sectioned_refine_keeps_a_tagged_line_of_an_untouched_section_with_no_retry(assistant):
    prompt = "summary: A vendor at dusk.\n\ndetailed_description: She says <d>Two more minutes!</d>"
    assistant.text.generate.return_value = replace(KEPT, text="summary: A vendor at night.\nCHANGE: Night.")

    result = assistant.run(replace(REQUEST, operation="refine", prompt=prompt, instruction="Make it night."))

    assert assistant.text.generate.call_count == 1
    assert result.prompt == "summary: A vendor at night.\n\ndetailed_description: She says <d>Two more minutes!</d>"
    assert "did not keep the quoted text" not in result.warning
    assert "changed a section the instruction did not name: summary" in result.warning


def test_profile_needs_no_local_video_model(assistant):
    result = assistant.run(replace(REQUEST, profile=PROFILE.id, target_model=""))
    assert result.profile == PROFILE.id
    assistant.profiles.profile_for.assert_not_called()
    with pytest.raises(InvalidJob, match="Unknown prompt profile"):
        assistant.run(replace(REQUEST, profile="missing", target_model=""))


def test_a_caller_that_left_before_the_lock_frees_no_model_and_reads_no_guide(assistant):
    with pytest.raises(Cancelled, match="stopped before writing the prompt"):
        assistant.run(REQUEST, lambda: True)

    assistant.profiles.guide.assert_not_called()
    assistant.residency.claim.assert_not_called()
    assistant.text.generate.assert_not_called()
    assert not assistant.lock.locked()


def test_a_caller_that_left_while_the_guide_was_read_frees_no_model(assistant):
    answers = iter((False, True))

    with pytest.raises(Cancelled, match="stopped before writing the prompt"):
        assistant.run(REQUEST, lambda: next(answers))

    assistant.profiles.guide.assert_called_once()
    assistant.residency.claim.assert_not_called()
    assistant.text.generate.assert_not_called()
    assert not assistant.lock.locked()


def test_the_model_reads_the_callers_stop_signal_at_each_token(assistant):
    def should_stop():
        return False

    assistant.run(REQUEST, should_stop)

    assert assistant.text.generate.call_args.args[4] is should_stop


def test_a_caller_that_left_after_the_first_answer_gets_no_retry(assistant):
    answers = iter((False, False, True))
    assistant.text.generate.return_value = TRANSLATED

    result = assistant.run(SPOKEN_REQUEST, lambda: next(answers))

    assert assistant.text.generate.call_count == 1
    assert '"Two more minutes!"' in result.warning
    assistant.residency.release_active.assert_not_called()


def test_two_plan_pictures_with_no_image_labels_keep_the_old_order(assistant):
    references = (
        PromptReference("picture", "<Picture 1>"),
        PromptReference("picture", "<Picture 2>"),
    )

    result = assistant.run(
        replace(
            REQUEST,
            language_model="vision_writer",
            target_mode="ref2va",
            images=(PICTURE, PICTURE),
            references=references,
        )
    )

    _, user, *_ = assistant.vision.generate.call_args.args
    assert result.images == 2
    assert "Attached pictures, in order: <Picture 1>, <Picture 2>." in user


def test_the_use_case_pairs_only_the_attached_plan_picture(assistant):
    references = (
        PromptReference("picture", "<Picture 1>"),
        PromptReference("picture", "<Picture 2>"),
        PromptReference("picture", "<Picture 3>"),
        PromptReference("audio", "<Audio 1>"),
    )
    result = assistant.run(
        replace(
            REQUEST,
            language_model="vision_writer",
            target_mode="ref2va",
            images=(PICTURE,),
            references=references,
            image_labels=("<Picture 3>",),
        )
    )

    _, user, *_ = assistant.vision.generate.call_args.args
    assert result.images == 1
    assert "Attached pictures, in order: <Picture 3>." in user
    assert "<Picture 1> (picture)" in user
    assert "<Picture 2> (picture)" in user
    assert "<Audio 1> (audio)" in user


def test_a_model_or_host_switch_uses_the_new_plans_labels(assistant):
    # The same request moves from a plan where a keyframe holds Picture 1 to one where the
    # attached picture is Picture 1. The writer reads the labels of the plan it was given.
    assistant.run(
        replace(
            REQUEST,
            language_model="vision_writer",
            target_mode="ref2va",
            images=(PICTURE,),
            references=(PromptReference("keyframe", "<Picture 1>"), PromptReference("picture", "<Picture 2>")),
            image_labels=("<Picture 2>",),
        )
    )
    assistant.run(
        replace(
            REQUEST,
            language_model="vision_writer",
            target_mode="ref2va",
            images=(PICTURE,),
            references=(PromptReference("picture", "<Picture 1>"),),
            image_labels=("<Picture 1>",),
        )
    )

    first, second = (call.args[1] for call in assistant.vision.generate.call_args_list)
    assert "Attached pictures, in order: <Picture 2>." in first
    assert "Attached pictures, in order: <Picture 1>." in second
    assert "<Picture 1> (keyframe)" in first


def test_the_use_case_keeps_the_simple_one_picture_plan_pairing(assistant):
    assistant.run(
        replace(
            REQUEST,
            language_model="vision_writer",
            target_mode="ref2va",
            images=(PICTURE,),
            references=(PromptReference("picture", "<Picture 2>"),),
        )
    )

    _, user, *_ = assistant.vision.generate.call_args.args
    assert "Attached pictures, in order: <Picture 2>." in user


@pytest.mark.parametrize(
    "references, image_labels, images, message",
    [
        (
            (PromptReference("picture", "<Picture 1>"),),
            ("<Picture 9>",),
            (PICTURE,),
            "which reference_labels does not name",
        ),
        (
            (PromptReference("audio", "<Audio 1>"),),
            ("<Audio 1>",),
            (PICTURE,),
            "not a picture",
        ),
        (
            (PromptReference("picture", "<Picture 1>"),),
            ("<Picture 1>", "<Picture 2>"),
            (PICTURE,),
            "names 2 label\\(s\\); the request carries 1 image\\(s\\)",
        ),
        (
            (PromptReference("picture", "<Picture 1>"),),
            ("<Picture 1>", "<Picture 1>"),
            (PICTURE, PICTURE),
            "image_labels repeats",
        ),
        (
            (PromptReference("picture", "<Picture 1>"), PromptReference("picture", "<Picture 1>")),
            (),
            (),
            "reference_labels repeats",
        ),
        (
            (),
            ("<Picture 1>",),
            (PICTURE,),
            "image_labels needs reference_labels",
        ),
        (
            (PromptReference("picture", "<Picture 1>"),),
            (" ",),
            (PICTURE,),
            "each image_labels entry must be a non-empty label",
        ),
    ],
)
def test_an_inconsistent_reference_mapping_is_refused(assistant, references, image_labels, images, message):
    with pytest.raises(InvalidJob, match=message):
        assistant.run(
            replace(
                REQUEST,
                language_model="vision_writer",
                target_mode="ref2va",
                images=images,
                references=references,
                image_labels=image_labels,
            )
        )

    assistant.residency.claim.assert_not_called()
    assistant.vision.generate.assert_not_called()


def test_an_unknown_generation_mode_is_refused_before_the_claim(assistant):
    with pytest.raises(InvalidJob, match="Unknown generation mode slideshow"):
        assistant.run(replace(REQUEST, generation_mode="slideshow"))

    assistant.residency.claim.assert_not_called()
    assistant.text.generate.assert_not_called()


def test_the_generation_task_is_separate_from_the_writing_grammar(assistant):
    assistant.run(replace(REQUEST, target_mode="ref2va", generation_mode="edit"))

    _, user, *_ = assistant.text.generate.call_args.args
    assert "Writing grammar: REF2VA (full-reference video with audio)" in user
    assert "Generation task: edit the source clip." in user


def test_a_sectioned_refine_returns_the_changed_names_and_the_diff(assistant):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(reply, text="summary: A red kite rises.\nCHANGE: The kite is red.")
    request = replace(REQUEST, operation="refine", prompt=f" {SECTIONED} ", instruction="Make the kite red.")

    refined = assistant.run(request)

    assert refined.changed_sections == ("summary",)
    assert [(one.name, one.before, one.after) for one in refined.diff] == [
        ("summary", "summary: A kite rises.", "summary: A red kite rises."),
    ]


def test_a_sectioned_refine_warns_about_a_changed_section_the_instruction_did_not_name(assistant):
    reply = assistant.text.generate.return_value
    assistant.text.generate.return_value = replace(
        reply,
        text="summary: A storm rises.\noverall_soundscape: A storm.\nCHANGE: Storm.",
    )
    request = replace(
        REQUEST, operation="refine", prompt=SECTIONED, instruction="Change the overall soundscape to a storm."
    )

    refined = assistant.run(request)

    assert refined.changed_sections == ("summary", "overall_soundscape")
    assert "changed a section the instruction did not name: summary" in refined.warning


def test_a_retry_that_is_worse_does_not_replace_the_first_answer_and_its_cost_is_reported(assistant):
    first = replace(TRANSLATED, peak_memory_gib=2.5)
    worse = LanguageReply("A vendor flips noodles. Fixed camera.", 40, 9, 0.3, 0.7, peak_memory_gib=4.5)
    assistant.text.generate.side_effect = [first, worse]

    result = assistant.run(SPOKEN_REQUEST)

    assert result.prompt == TRANSLATED_TEXT
    assert result.selected_attempt == 0
    assert [one.selected for one in result.attempts] == [True, False]
    assert [one.index for one in result.attempts] == [0, 1]
    assert result.max_peak_memory_gib == 4.5
    assert result.peak_memory_gib == 2.5
    assert result.generated_tokens == TRANSLATED.generated_tokens
    assert '"Two more minutes!"' in result.warning


def test_a_retry_with_the_same_miss_and_more_unnamed_changes_is_not_selected(assistant):
    existing = 'summary: She says "Two more minutes!".\n\noverall_soundscape: Wind.'
    first = LanguageReply("summary: A storm.\nCHANGE: Storm.", 34, 7, 0.25, 0.5)
    extra = LanguageReply("summary: A storm.\noverall_soundscape: Rain.\nCHANGE: Storm and rain.", 34, 7, 0.25, 0.5)
    assistant.text.generate.side_effect = [first, extra]

    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            prompt=existing,
            instruction="Change the summary to a storm.",
        )
    )

    assert assistant.text.generate.call_count == 2
    assert result.prompt == "summary: A storm.\n\noverall_soundscape: Wind."
    assert result.selected_attempt == 0
    assert result.changed_sections == ("summary",)
    assert '"Two more minutes!"' in result.warning


def test_a_retry_with_the_same_miss_and_fewer_unnamed_changes_is_selected(assistant):
    existing = 'summary: She says "Two more minutes!".\n\noverall_soundscape: Wind.'
    first = LanguageReply("summary: A storm.\noverall_soundscape: Rain.\nCHANGE: Storm and rain.", 34, 7, 0.25, 0.5)
    narrower = LanguageReply("summary: A storm.\nCHANGE: Storm.", 34, 7, 0.25, 0.5)
    assistant.text.generate.side_effect = [first, narrower]

    result = assistant.run(
        replace(
            REQUEST,
            operation="refine",
            prompt=existing,
            instruction="Change the summary to a storm.",
        )
    )

    assert result.selected_attempt == 1
    assert result.prompt == "summary: A storm.\n\noverall_soundscape: Wind."
    assert result.changed_sections == ("summary",)
    assert '"Two more minutes!"' in result.warning
    assert "instruction did not name" not in result.warning


def test_a_retry_that_is_more_valid_is_selected_with_the_attempt_costs(assistant):
    missing = replace(TRANSLATED, peak_memory_gib=3.0)
    kept = replace(KEPT, peak_memory_gib=2.0)
    assistant.text.generate.side_effect = [missing, kept]

    result = assistant.run(SPOKEN_REQUEST)

    assert result.prompt == KEPT.text
    assert result.selected_attempt == 1
    assert [one.selected for one in result.attempts] == [False, True]
    assert result.max_peak_memory_gib == 3.0
    assert result.peak_memory_gib == 2.0
    assert result.timings.load_seconds == KEPT.load_seconds


def test_a_resident_model_is_claimed_once_across_a_retry(assistant):
    events: list[str] = []
    assistant.residency.claim.side_effect = lambda model: events.append("claim")
    assistant.residency.release_active.side_effect = lambda: events.append("release")
    assistant.text.generate.side_effect = lambda *args: (
        events.append("generate") or (KEPT if events.count("generate") == 2 else TRANSLATED)
    )

    assistant.run(SPOKEN_REQUEST)

    assert events == ["claim", "generate", "generate"]
    assistant.residency.release_active.assert_not_called()


def test_a_disconnect_during_the_retry_releases_the_operation_slot_and_the_model(assistant):
    operations = InMemoryOperationGateway(max_queue=8)
    assistant.text.generate.side_effect = [TRANSLATED, Cancelled("stopped while writing the prompt")]
    run = AssistPromptUseCase(
        assistant.catalog,
        assistant.profiles,
        assistant.residency,
        assistant.lock,
        operations=operations,
    ).execute

    with pytest.raises(Cancelled):
        run(SPOKEN_REQUEST)

    assert not operations.busy()
    assert not assistant.lock.locked()
    assistant.residency.release_active.assert_called_once_with()


def test_a_disconnect_during_generation_releases_the_operation_slot_and_the_model(assistant):
    operations = InMemoryOperationGateway(max_queue=8)
    answers = iter((False, False, True))

    def generate(*args):
        if args[4]():
            raise Cancelled("stopped while writing the prompt")
        return TRANSLATED

    assistant.text.generate.side_effect = generate
    run = AssistPromptUseCase(
        assistant.catalog,
        assistant.profiles,
        assistant.residency,
        assistant.lock,
        operations=operations,
    ).execute

    with pytest.raises(Cancelled):
        run(SPOKEN_REQUEST, lambda: next(answers))

    assert not operations.busy()
    assert not assistant.lock.locked()
    assistant.residency.release_active.assert_called_once_with()


REF_REQUEST = replace(REQUEST, prompt="She rides a bicycle and says a line in Japanese.", target_mode="ref2va")
INVENTED_TEXT = "summary:\n[reference generation + audio reuse] The video uses <Audio 1> for her line."
INVENTED = LanguageReply(INVENTED_TEXT, 34, 7, 0.25, 0.5, peak_memory_gib=2.5)
GENERATED = LanguageReply("summary:\n[reference generation] She says her line.", 34, 7, 0.25, 0.5, peak_memory_gib=2.5)


def test_a_reference_request_without_an_audio_label_tells_the_model_no_file_is_attached(assistant):
    assistant.text.generate.return_value = GENERATED

    result = assistant.run(REF_REQUEST)

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "No audio or video file is attached, and the text below names none." in user
    assert "Do not write a <Audio N> or <Video N> label." in user
    assert user.index("No audio or video file") < user.index("Request:")
    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


def test_an_invented_audio_label_is_retried_once(assistant):
    assistant.text.generate.side_effect = [INVENTED, GENERATED]

    result = assistant.run(REF_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.prompt == GENERATED.text
    assert result.warning == ""


def test_an_audio_label_still_invented_after_one_retry_is_kept_with_a_warning(assistant):
    assistant.text.generate.side_effect = [INVENTED, INVENTED]

    result = assistant.run(replace(REF_REQUEST, prompt='A sign reads "OPEN". She says a line.'))

    assert assistant.text.generate.call_count == 2
    assert result.prompt == INVENTED_TEXT
    assert result.warning == (
        'The model did not keep the quoted text verbatim: "OPEN". The prompt was kept as written. '
        "The model wrote <Audio 1>, audio reuse, but the request names no such file. "
        "Remove it before you use the prompt."
    )


def test_an_audio_label_the_request_names_is_kept_without_a_retry(assistant):
    assistant.text.generate.return_value = INVENTED

    result = assistant.run(replace(REF_REQUEST, prompt="Her voice follows <Audio 1>."))

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "The request names <Audio 1>. Write no other <Audio N> or <Video N> label." in user
    assert "No audio or video file" not in user
    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


def test_refine_reads_the_labels_of_the_existing_prompt_and_of_the_instruction(assistant):
    assistant.text.generate.return_value = replace(INVENTED, text="<Audio 1> rides under <Video 1>. <Audio 2> is new.")

    result = assistant.run(
        replace(
            REF_REQUEST,
            operation="refine",
            prompt="<Audio 1> is the reused track.",
            instruction="Follow the camera path of <Video 1>.",
        )
    )

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "The request names <Audio 1>, <Video 1>." in user
    assert assistant.text.generate.call_count == 2
    assert result.warning.startswith("The model wrote <Audio 2>, but the request names no such file.")


def test_a_mode_without_file_labels_gets_no_note_and_no_label_check(assistant):
    assistant.text.generate.return_value = INVENTED

    result = assistant.run(replace(REF_REQUEST, target_mode="t2va"))

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "file is attached" not in user
    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


@pytest.mark.parametrize(
    "summary, stray",
    [
        ("[video editing + audio reuse + reference generation]", "audio reuse, video editing"),
        ("[video editing + audio reference]", "audio reference, video editing"),
        ("[video continuation]", "video continuation"),
    ],
)
def test_a_task_type_that_needs_a_file_is_retried_and_warned_about_without_any_label(assistant, summary, stray):
    assistant.text.generate.return_value = replace(INVENTED, text=f"summary:\n{summary} She reuses spoken words.")

    result = assistant.run(REF_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.warning == (
        f"The model wrote {stray}, but the request names no such file. Remove it before you use the prompt."
    )


def test_a_task_type_is_kept_when_the_request_names_a_label_of_its_kind(assistant):
    answer = "summary:\n[video editing + audio reuse] <Audio 1> rides under the edit."
    assistant.text.generate.return_value = replace(INVENTED, text=answer)

    result = assistant.run(replace(REF_REQUEST, prompt="Keep the sound of <Audio 1>."))

    assert assistant.text.generate.call_count == 2
    assert result.warning.startswith("The model wrote video editing, but the request names no such file.")


def test_prose_about_sound_outside_a_bracket_is_not_a_task_type(assistant):
    answer = "summary:\n[reference generation] No audio reuse: every sound is new.\n[Shot 1] She rides."
    assistant.text.generate.return_value = replace(INVENTED, text=answer)

    result = assistant.run(REF_REQUEST)

    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


def test_a_label_of_the_generation_plan_is_kept_without_a_retry(assistant):
    assistant.text.generate.return_value = INVENTED

    result = assistant.run(replace(REF_REQUEST, references=(PromptReference("audio", "<Audio 1>"),)))

    _system, user, *_ = assistant.text.generate.call_args.args
    assert "The request names <Audio 1>. Write no other <Audio N> or <Video N> label." in user
    assert assistant.text.generate.call_count == 1
    assert result.warning == ""


EXTEND_REQUEST = replace(REQUEST, prompt="She smiles, then walks away.", target_mode="extend", duration_seconds=5.17)
CONTINUED = LanguageReply("integrated_multimodal_description: [Shot 1] She smiles.", 34, 7, 0.25, 0.5)
LABELLED = replace(CONTINUED, text="integrated_multimodal_description: [Shot 1] <Picture 1> continues <Video 1>.")


def test_extend_tells_the_model_to_write_the_new_part_without_a_source_label(assistant):
    assistant.text.generate.return_value = CONTINUED

    result = assistant.run(EXTEND_REQUEST)

    assistant.profiles.guide.assert_called_once_with(PROFILE.id, "extend")
    _system, user, *_ = assistant.text.generate.call_args.args
    assert user.startswith("Writing grammar: EXTEND (continue a source clip with audio)\nThis mode is Extend")
    assert "The source has no label." in user
    assert "Duration: 5.17 seconds" in user
    assert "Do not write a <Audio N> or <Video N> label." in user
    # The last frame is optional, so its absence is no fault. The rule against its label stays.
    assert "Attached pictures" not in user and "No pictures are attached" not in user
    assert "The target model receives no picture as a file. Write no <Picture N> label" in user
    assert (result.target_mode, result.warning) == ("extend", "")
    assert assistant.text.generate.call_count == 1


def test_extend_shows_the_last_frame_to_the_writer_and_asks_for_no_picture_label(assistant):
    assistant.vision.generate.return_value = CONTINUED

    result = assistant.run(replace(EXTEND_REQUEST, images=(PICTURE,), language_model="vision_writer"))

    _system, user, pictures, *_ = assistant.vision.generate.call_args.args
    assert pictures == (PICTURE,)
    assert "Attached pictures: 1. In this mode a picture is the last frame of the source clip" in user
    assert "Read it to match what the prompt describes. The target model receives no picture as a file." in user
    assert "Write no <Picture N> label" in user
    assert "<Picture 1>" not in user
    assert (result.images, result.warning) == (1, "")


def test_extend_retries_a_picture_or_video_label_and_then_warns(assistant):
    assistant.text.generate.side_effect = [LABELLED, LABELLED]

    result = assistant.run(EXTEND_REQUEST)

    assert assistant.text.generate.call_count == 2
    assert result.warning == (
        "The model wrote <Picture 1>, <Video 1>, but the request names no such file. "
        "Remove it before you use the prompt."
    )


def test_extend_takes_at_most_one_picture(assistant):
    with pytest.raises(InvalidJob, match="EXTEND takes at most 1 pictures"):
        assistant.run(replace(EXTEND_REQUEST, images=(PICTURE, PICTURE), language_model="vision_writer"))
