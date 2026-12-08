import pytest

from studio.l1_entities.capabilities import TEMPLATE_BLANK
from studio.l1_entities.errors import InvalidJob
from studio.l3_interface_adapters.api.prompt_builder import prepare_prompt

MODE = {
    "looks": [
        {
            "name": "Light",
            "options": [("Soft", "Soft window light."), ("Hard", "Direct sunlight.")],
            "avoids": [("Soft", "harsh shadows")],
        }
    ],
    "templates": [{"name": "Portrait", "text": "A portrait of {{subject}} in {{place}}."}],
    "params": [{"id": "negative", "default": ""}, {"id": "guidance", "default": 1, "with_negative": 2.5}],
    "each_reference": True,
}


def test_plain_requests_keep_their_values():
    assert prepare_prompt({"prompt": "a pear", "guidance": 1}, MODE) == {"prompt": "a pear", "guidance": 1}


def test_looks_follow_image_punctuation_and_negative_rules():
    result = prepare_prompt({"prompt": "a pear", "looks": {"Light": ["Soft"]}, "negative": "blur"}, MODE)
    assert result == {"prompt": "a pear. Soft window light.", "negative": "blur, harsh shadows", "guidance": 2.5}


@pytest.mark.parametrize(
    "prompt,expected",
    [
        ("", "Soft window light."),
        ("a pear!", "a pear! Soft window light."),
        ("a pear。", "a pear。 Soft window light."),
    ],
)
def test_looks_keep_existing_sentence_endings(prompt, expected):
    assert prepare_prompt({"prompt": prompt, "looks": {"Light": "Soft"}}, MODE)["prompt"] == expected


def test_video_looks_append_without_image_punctuation_or_avoids():
    result = prepare_prompt({"prompt": "a pear", "looks": {"Light": "Soft"}}, MODE, video=True)
    assert result == {"prompt": "a pear Soft window light."}


def test_template_fields_compile_from_capabilities():
    result = prepare_prompt(
        {"template": "Portrait", "template_values": {"subject": "a woman", "place": "a garden"}}, MODE
    )
    assert result == {"prompt": "A portrait of a woman in a garden."}


@pytest.mark.parametrize(
    "payload",
    [
        {"looks": []},
        {"looks": {"Unknown": "Soft"}},
        {"looks": {"Light": ["Soft", "Hard"]}},
        {"looks": {"Light": "Unknown"}},
        {"template": "Unknown"},
        {"template": "Portrait"},
        {"template": "Portrait", "template_values": []},
        {"template": "Portrait", "template_values": {"subject": 1, "place": "a room"}},
        {"per_reference_prompts": []},
        {"per_reference_prompts": ["one"]},
        {"per_reference_prompts": [1], "each_reference": True, "references": ["image"]},
    ],
)
def test_invalid_prompt_aids_fail_explicitly(payload):
    with pytest.raises(InvalidJob):
        prepare_prompt(payload, MODE)


def test_per_reference_prompts_keep_master_words_and_looks_last():
    result = prepare_prompt(
        {
            "prompt": "Change the wall",
            "each_reference": True,
            "references": ["first", "second"],
            "per_reference_prompts": ["make it blue", "make it green"],
            "looks": {"Light": "Hard"},
        },
        MODE,
    )
    assert result["per_reference_prompts"] == [
        "Change the wall. make it blue. Direct sunlight.",
        "Change the wall. make it green. Direct sunlight.",
    ]
    assert result["prompt"] == result["per_reference_prompts"][0]


def test_empty_look_selection_adds_nothing():
    assert prepare_prompt({"prompt": "a pear", "looks": {"Light": []}}, MODE) == {"prompt": "a pear"}


def test_invalid_prompt_and_scale_have_explicit_errors():
    with pytest.raises(InvalidJob, match="prompt must"):
        prepare_prompt({"prompt": 1}, MODE)
    with pytest.raises(InvalidJob, match="guidance"):
        prepare_prompt({"prompt": "a pear", "guidance": "bad", "looks": {"Light": "Soft"}}, MODE)


def test_look_avoids_only_apply_to_a_mode_with_negative_input():
    assert prepare_prompt({"looks": {"Light": "Soft"}}, {**MODE, "params": []}) == {"prompt": "Soft window light."}


def test_empty_reference_instruction_keeps_master_and_look():
    result = prepare_prompt(
        {"prompt": "", "references": ["one"], "each_reference": True, "per_reference_prompts": [""]}, MODE
    )
    assert result["prompt"] == ""


@pytest.mark.parametrize("references,mask", [(None, False), (3, False), (["one"], True)])
def test_reference_instructions_refuse_invalid_references_or_masks(references, mask):
    with pytest.raises(InvalidJob):
        prepare_prompt(
            {"references": references, "mask": mask, "each_reference": True, "per_reference_prompts": ["change"]}, MODE
        )


def test_non_scalar_guidance_has_an_explicit_error():
    with pytest.raises(InvalidJob, match="guidance"):
        prepare_prompt({"looks": {"Light": "Soft"}, "guidance": []}, MODE)


def test_instruction_count_must_match_the_references():
    with pytest.raises(InvalidJob, match="one instruction per reference"):
        prepare_prompt(
            {"references": ["one", "two"], "each_reference": True, "per_reference_prompts": ["change"]}, MODE
        )


def test_a_request_with_no_prompt_or_selections_stays_empty():
    assert prepare_prompt({"looks": {}}, MODE) == {}


def test_localized_image_template_uses_canonical_field_ids_even_when_order_changes():
    from dataclasses import asdict

    from studio.l3_interface_adapters.gateways.image.qwen_runtime.prompt_aids import GENERATE_TEMPLATES

    template = GENERATE_TEMPLATES[0]

    values = {key: "VALUE:" + key for key in TEMPLATE_BLANK.findall(template.text)}
    result = prepare_prompt(
        {"template": template.name, "template_locale": "zh-TW", "template_values": values},
        {"templates": [asdict(template)]},
    )
    assert result["prompt"].startswith("在VALUE:place、VALUE:time of day拍攝VALUE:who: age, hair, look")
    assert "template_locale" not in result


def test_unknown_template_language_falls_back_to_canonical_text_and_rejects_bad_type():
    from studio.l1_entities.errors import InvalidJob

    mode = {"templates": [{"name": "sample", "text": "A {{subject}}"}]}
    assert (
        prepare_prompt(
            {"template": "sample", "template_locale": "unknown", "template_values": {"subject": "teapot"}}, mode
        )["prompt"]
        == "A teapot"
    )
    with pytest.raises(InvalidJob, match="template_locale"):
        prepare_prompt({"template": "sample", "template_locale": True}, mode)


def test_square_brackets_in_a_template_are_the_models_words_not_blanks():
    """Some models read [..] as their own syntax, so a template keeps it as written."""
    mode = {"templates": [{"name": "tagged", "text": "A {{subject}} [style: ink]"}]}

    result = prepare_prompt({"template": "tagged", "template_values": {"subject": "teapot"}}, mode)

    assert result["prompt"] == "A teapot [style: ink]"


def test_the_region_marker_is_filled_from_template_values_like_before():
    from studio.l1_entities.errors import InvalidJob

    mode = {"templates": [{"name": "Mark a region", "text": "Change only {{what}} in [the region you marked]."}]}
    values = {"what": "the hat", "the region you marked": "the orange area of <image2>"}

    result = prepare_prompt({"template": "Mark a region", "template_values": values}, mode)

    assert result["prompt"] == "Change only the hat in the orange area of <image2>."
    with pytest.raises(InvalidJob, match="Fill template field: the region you marked"):
        prepare_prompt({"template": "Mark a region", "template_values": {"what": "the hat"}}, mode)
