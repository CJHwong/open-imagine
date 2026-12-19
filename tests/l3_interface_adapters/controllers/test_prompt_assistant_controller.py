import base64
import io
from dataclasses import replace
from unittest.mock import ANY, Mock

import pytest
from PIL import Image

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import (
    PromptAssistRequest,
    PromptAssistResult,
    PromptAssistTimings,
    PromptReference,
)
from studio.l2_use_cases.assist_prompt_use_case import AssistPromptUseCase
from studio.l2_use_cases.select_language_model_use_case import (
    LanguageModelEntry,
    PromptAssistantDescription,
    SelectLanguageModelUseCase,
)
from studio.l3_interface_adapters.controllers import image_import_controller
from studio.l3_interface_adapters.controllers.prompt_assistant_controller import PromptAssistantController
from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE

PAYLOAD = {"prompt": "A kite.", "target_model": "minimax_h3"}


def _picture() -> str:
    output = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(output, "PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


RESULT = PromptAssistResult(
    "A red kite.",
    "enhance",
    "writer",
    "minimax_h3",
    "minimax_h3",
    "t2va",
    True,
    PromptAssistTimings(0.12348, 0.23456, 0.32103, 0.9999),
    100,
    50,
    3,
    0,
    2.123,
)


@pytest.fixture
def controller():
    assist = Mock(spec=AssistPromptUseCase)
    assist.execute.return_value = RESULT
    models = Mock(spec=SelectLanguageModelUseCase)
    return PromptAssistantController(assist, models), assist, models


def test_profile_replaces_the_generation_model_id(controller):
    prompts, assist, _ = controller
    prompts.enhance({"prompt": "A kite.", "profile": "guide"})
    request = assist.execute.call_args.args[0]
    assert request.target_model == ""
    assert request.profile == "guide"


def test_enhance_maps_request_and_returns_the_public_result(controller):
    prompts, assist, _ = controller
    result = prompts.enhance({**PAYLOAD, "target_mode": "T2VA", "model": "writer", "duration_seconds": 5})

    assist.execute.assert_called_once_with(
        PromptAssistRequest(
            "enhance", "A kite.", "minimax_h3", target_mode="t2va", language_model="writer", duration_seconds=5.0
        ),
        ANY,
    )
    assert result == {
        "prompt": "A red kite.",
        "note": "",
        "operation": "enhance",
        "model": "writer",
        "profile": "minimax_h3",
        "target_model": "minimax_h3",
        "target_mode": "t2va",
        "images": 0,
        "cold_start": True,
        "timings": {"load_seconds": 0.123, "prefill_seconds": 0.235, "generate_seconds": 0.321, "total_seconds": 1.0},
        "tokens": {"prompt": 100, "cached_prompt": 50, "generated": 3},
        "peak_memory_gib": 2.12,
        "max_peak_memory_gib": None,
        "warning": "",
        "changed_sections": [],
        "diff": [],
        "attempts": [],
        "selected_attempt": 0,
    }


def test_a_dialogue_warning_is_passed_through(controller):
    prompts, assist, _ = controller
    assist.execute.return_value = replace(RESULT, warning="The model did not keep the quoted line.")

    result = prompts.enhance(PAYLOAD)

    assert result["warning"] == "The model did not keep the quoted line."


@pytest.mark.parametrize("operation", ["enhance", "refine"])
def test_both_operations_pass_the_callers_rules(controller, operation):
    prompts, assist, _ = controller
    payload = {**PAYLOAD, "custom_instructions": "Name no brand."}
    if operation == "refine":
        payload["instruction"] = "Make it dusk."

    getattr(prompts, operation)(payload)

    assert assist.execute.call_args.args[0].custom_instructions == "Name no brand."


def test_refine_decodes_data_url_and_bare_base64_pictures_to_png_in_order(controller):
    prompts, assist, _ = controller
    pictures = []
    for size in ((4, 2), (3, 5)):
        output = io.BytesIO()
        Image.new("RGB", size, "red").save(output, "JPEG")
        pictures.append(base64.b64encode(output.getvalue()).decode("ascii"))
    assist.execute.return_value = replace(RESULT, operation="refine", images=2, peak_memory_gib=None)

    result = prompts.refine(
        {
            **PAYLOAD,
            "instruction": "Make it red",
            "model": None,
            "images": [f"data:image/jpeg;base64,{pictures[0]}", f" {pictures[1]} "],
        }
    )

    request = assist.execute.call_args.args[0]
    assert request.operation == "refine"
    assert request.instruction == "Make it red"
    assert request.language_model == ""
    assert request.duration_seconds is None
    assert [(picture.width, picture.height) for picture in request.images] == [(4, 2), (3, 5)]
    for picture in request.images:
        with Image.open(io.BytesIO(picture.png)) as decoded:
            assert decoded.format == "PNG"
    assert result["images"] == 2
    assert result["peak_memory_gib"] is None


def test_reference_labels_keep_the_plan_labels_in_order(controller):
    prompts, assist, _ = controller

    prompts.enhance(
        {
            **PAYLOAD,
            "reference_labels": [
                {"kind": "keyframe", "labels": ["<Picture 1>"]},
                {"kind": "picture", "labels": ["<Picture 2>", "<Picture 3>"]},
                {"kind": "audio", "labels": ["<Audio 1>"]},
            ],
        }
    )

    request = assist.execute.call_args.args[0]
    assert request.references == (
        PromptReference("keyframe", "<Picture 1>"),
        PromptReference("picture", "<Picture 2>"),
        PromptReference("picture", "<Picture 3>"),
        PromptReference("audio", "<Audio 1>"),
    )


def test_more_images_than_picture_labels_is_refused(controller):
    prompts, _, _ = controller
    output = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(output, "PNG")
    picture = base64.b64encode(output.getvalue()).decode("ascii")

    with pytest.raises(InvalidJob, match=r"names 1 picture\(s\); the request carries 2 images"):
        prompts.enhance(
            {
                **PAYLOAD,
                "images": [picture, picture],
                "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>"]}],
            }
        )


def test_image_labels_pair_each_attached_picture_with_its_plan_label(controller):
    prompts, assist, _ = controller
    picture = _picture()

    prompts.enhance(
        {
            **PAYLOAD,
            "images": [picture],
            "reference_labels": [
                {"kind": "picture", "labels": ["<Picture 1>", "<Picture 2>", "<Picture 3>"]},
                {"kind": "audio", "labels": ["<Audio 1>"]},
            ],
            "image_labels": ["<Picture 3>"],
        }
    )

    request = assist.execute.call_args.args[0]
    assert request.references[-1] == PromptReference("audio", "<Audio 1>")
    assert request.image_labels == ("<Picture 3>",)


def test_a_plan_with_two_pictures_keeps_the_old_order_when_image_labels_are_absent(controller):
    prompts, assist, _ = controller

    prompts.enhance(
        {
            **PAYLOAD,
            "images": [_picture(), _picture()],
            "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>", "<Picture 2>"]}],
        }
    )

    assert assist.execute.call_args.args[0].image_labels == ()


def test_one_picture_with_a_plan_keeps_the_simple_order_contract(controller):
    prompts, assist, _ = controller

    prompts.enhance(
        {
            **PAYLOAD,
            "images": [_picture()],
            "reference_labels": [{"kind": "picture", "labels": ["<Picture 2>"]}],
        }
    )

    assert assist.execute.call_args.args[0].image_labels == ()


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"image_labels": ["<Picture 1>"]}, "image_labels needs reference_labels"),
        (
            {
                "images": [_picture()],
                "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>"]}],
                "image_labels": ["<Picture 1>", "<Picture 2>"],
            },
            r"names 2 label\(s\); the request carries 1 image\(s\)",
        ),
        (
            {
                "images": [_picture()],
                "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>"]}],
                "image_labels": ["<Picture 9>"],
            },
            "which reference_labels does not name",
        ),
        (
            {
                "images": [_picture()],
                "reference_labels": [{"kind": "audio", "labels": ["<Audio 1>"]}],
                "image_labels": ["<Audio 1>"],
            },
            "not a picture",
        ),
        (
            {
                "images": [_picture(), _picture()],
                "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>"]}],
                "image_labels": ["<Picture 1>", "<Picture 1>"],
            },
            "image_labels repeats",
        ),
        (
            {
                "reference_labels": [
                    {"kind": "picture", "labels": ["<Picture 1>"]},
                    {"kind": "picture", "labels": ["<Picture 1>"]},
                ]
            },
            "reference_labels repeats",
        ),
    ],
)
def test_an_inconsistent_reference_mapping_is_refused_by_the_controller(controller, changes, message):
    prompts, assist, _ = controller
    with pytest.raises(InvalidJob, match=message):
        prompts.enhance({**PAYLOAD, **changes})
    assist.execute.assert_not_called()


def test_image_labels_must_be_non_empty_strings(controller):
    prompts, _, _ = controller
    payload = {
        **PAYLOAD,
        "images": [_picture()],
        "reference_labels": [{"kind": "picture", "labels": ["<Picture 1>"]}],
    }
    for value in ("<Picture 1>", [None], [""], ["<Picture 1>"] * 17):
        with pytest.raises(InvalidJob, match="image_labels"):
            prompts.enhance({**payload, "image_labels": value})


def test_generation_mode_is_refused_when_unknown(controller):
    prompts, assist, _ = controller
    with pytest.raises(InvalidJob, match="Unknown generation mode slideshow"):
        prompts.enhance({**PAYLOAD, "generation_mode": "slideshow"})
    assist.execute.assert_not_called()


def test_the_answer_publishes_the_section_diff_and_attempt_costs(controller):
    prompts, assist, _ = controller
    from studio.l1_entities.prompt_assistance import LanguageAttempt, PromptSectionDiff

    assist.execute.return_value = replace(
        RESULT,
        operation="refine",
        changed_sections=("summary",),
        diff=(PromptSectionDiff("summary", "summary: old", "summary: new"),),
        attempts=(
            LanguageAttempt(0, False, 10, 2, 3, 0.1, 0.2, 0.3, None),
            LanguageAttempt(1, True, 20, 4, 5, 0.0, 0.5, 0.7, 3.0, truncated=False),
        ),
        selected_attempt=1,
        max_peak_memory_gib=3.0,
    )

    result = prompts.refine({**PAYLOAD, "instruction": "Change the summary."})

    assert result["changed_sections"] == ["summary"]
    assert result["diff"] == [{"name": "summary", "before": "summary: old", "after": "summary: new"}]
    assert [one["selected"] for one in result["attempts"]] == [False, True]
    assert result["selected_attempt"] == 1
    assert result["max_peak_memory_gib"] == 3.0


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"instructions": "Typo"}, r"Unknown field\(s\) for enhance: instructions"),
        ({"duration_seconds": True}, "duration_seconds must be a number"),
        ({"duration_seconds": "4"}, "duration_seconds must be a number"),
        ({"duration_seconds": 0.5}, "duration_seconds must be from 1 to 60"),
        ({"duration_seconds": 61}, "duration_seconds must be from 1 to 60"),
        ({"profile": "guide"}, "either profile or target_model"),
        ({"target_model": ""}, "target_model must name the generation model"),
        ({"prompt": 5}, "prompt must be a string"),
        ({"custom_instructions": ["Name no brand."]}, "custom_instructions must be a string"),
        ({"images": "abc"}, "images must be an array"),
        ({"images": ["abc"] * 17}, "images holds at most 16 pictures"),
        ({"images": [None]}, "Each picture must be a base64 string"),
        ({"images": [" "]}, "Each picture must be a base64 string"),
        ({"reference_labels": "abc"}, "reference_labels must be an array"),
        ({"reference_labels": [None]}, r"must be an array of \{kind, labels\} objects"),
        ({"reference_labels": [{}]}, "needs a kind"),
        ({"reference_labels": [{"kind": " ", "labels": ["x"]}]}, "needs a kind"),
        ({"reference_labels": [{"kind": "picture"}]}, "needs a non-empty labels array"),
        ({"reference_labels": [{"kind": "picture", "labels": [""]}]}, "has an empty label"),
        ({"reference_labels": [{"kind": "a", "labels": ["x"]}] * 65}, "holds at most 64 labels"),
    ],
)
def test_invalid_payload_is_refused_before_the_use_case(controller, changes, message):
    prompts, assist, _ = controller
    with pytest.raises(InvalidJob, match=message):
        prompts.enhance({**PAYLOAD, **changes})
    assist.execute.assert_not_called()


@pytest.mark.parametrize("picture", ["x", "data:image/png;base64,eHl6", "data:image/png,xyz"])
def test_a_bad_picture_is_reported_as_unreadable(controller, picture):
    prompts, assist, _ = controller
    with pytest.raises(UnreadableImage, match="Could not read that picture"):
        prompts.enhance({**PAYLOAD, "images": [picture]})
    assist.execute.assert_not_called()


def test_a_picture_over_the_image_import_limit_keeps_the_size_error(controller, monkeypatch):
    prompts, assist, _ = controller
    monkeypatch.setattr(image_import_controller, "MAX_IMAGE_IMPORT_BYTES", 3)
    with pytest.raises(InvalidJob, match="Choose an image smaller than 64 MB"):
        prompts.enhance({**PAYLOAD, "images": ["eHl6eHl6"]})
    assist.execute.assert_not_called()


@pytest.mark.parametrize("payload", [{}, {"model": ""}, {"model": 42}])
def test_select_requires_a_model_id(controller, payload):
    prompts, _, models = controller
    with pytest.raises(InvalidJob, match="model must name a language model"):
        prompts.select(payload)
    models.select.assert_not_called()


def test_select_refuses_unknown_fields_even_with_a_valid_model_id(controller):
    prompts, _, models = controller

    with pytest.raises(InvalidJob, match=r"Unknown field\(s\) for model selection: temperature"):
        prompts.select({"model": "writer", "temperature": 0.7})

    models.select.assert_not_called()


def test_describe_and_select_publish_model_and_profile_metadata(controller):
    prompts, _, models = controller
    description = PromptAssistantDescription(
        "writer", (LanguageModelEntry(LanguageCapabilities("writer", "Writer"), True),), (PROFILE,)
    )
    models.describe.return_value = description
    models.select.return_value = replace(description, selected="other")

    described = prompts.describe()
    assert described["selected"] == "writer"
    assert described["models"] == [
        {
            "id": "writer",
            "name": "Writer",
            "description": "",
            "operations": ["enhance", "refine"],
            "inputs": ["text"],
            "max_images": 0,
            "max_output_tokens": 1024,
            "engine": "mlx",
            "resident_gib": None,
            "stays_resident": True,
            "loaded": True,
        }
    ]
    (profile,) = described["profiles"]
    assert profile["target_models"] == ["minimax_h3", "minimax_h3_flash"]
    assert profile["default_mode"] == "t2va"
    assert profile["image_mode"] == "ref2va"
    modes = {mode["id"]: mode for mode in profile["modes"]}
    assert modes["ref2va"]["min_images"] == 1
    assert modes["ref2va"]["documents"] == ["SKILL.md", "references/ref-en.txt"]
    assert (modes["ref2va"]["picture_labels"], modes["extend"]["picture_labels"]) == (True, False)
    assert prompts.select({"model": "other"}) == {**described, "selected": "other"}
    models.select.assert_called_once_with("other")
