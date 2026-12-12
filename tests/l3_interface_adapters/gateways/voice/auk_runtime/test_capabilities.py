import re

import pytest

from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import (
    EDIT_TEMPLATES,
    auk_capabilities,
    auk_cuda_capabilities,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import estimate_seconds


def test_flash_and_base_are_two_backends():
    flash, base = auk_capabilities("flash"), auk_capabilities("base")
    assert (flash.backend_id, flash.name, base.backend_id, base.name) == ("auk_flash", "AuK Flash", "auk_base", "AuK")
    fast, slow = flash.mode("clone").estimate, base.mode("clone").estimate
    assert fast is not None and slow is not None and fast.rtf < slow.rtf


def test_loading_policy_names_the_same_pinned_weights_as_the_child():
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.auk_child import WEIGHTS_REPO, WEIGHTS_REVISION

    loading = auk_capabilities("flash").loading
    assert loading.policy == "download_on_prepare"
    assert loading.repository == WEIGHTS_REPO
    assert loading.revision == WEIGHTS_REVISION
    assert "first Voice run downloads" in loading.note


def test_the_three_modes_take_the_clips_they_need():
    caps = auk_capabilities("flash")
    assert [(m.id, m.min_references, m.max_references) for m in caps.modes] == [
        ("design", 0, 0),
        ("clone", 1, 1),
        ("edit", 1, 1),
    ]


def test_only_design_takes_a_voice_and_clone_has_no_templates():
    caps = auk_capabilities("flash")
    params = {mode.id: [param.id for param in mode.params] for mode in caps.modes}
    assert params == {
        "clone": ["seconds", "convert"],
        "design": ["voice", "seconds", "convert"],
        "edit": ["seconds", "convert"],
    }
    assert caps.mode("edit").templates == EDIT_TEMPLATES and caps.mode("clone").templates == ()


def test_a_blank_form_asks_the_adapter_to_choose_the_length_and_to_convert():
    assert auk_capabilities("flash").mode("clone").parse_options({}) == {"seconds": 0, "convert": "tw2s"}


def test_the_templates_that_failed_the_test_are_not_offered():
    texts = " ".join(template.text for template in EDIT_TEMPLATES).lower()
    assert "lyric" not in texts and "telephone" not in texts and "first speaker" not in texts


@pytest.mark.parametrize("template", EDIT_TEMPLATES, ids=lambda template: template.name)
def test_every_template_has_a_name_and_an_instruction(template):
    assert template.name and template.text.strip()


GROUPS = ("Words", "Sound", "Voice", "Clean-up")


@pytest.mark.parametrize("template", EDIT_TEMPLATES, ids=lambda template: template.name)
def test_every_template_sits_in_a_group(template):
    assert template.group in GROUPS


@pytest.mark.parametrize("template", EDIT_TEMPLATES, ids=lambda template: template.name)
def test_the_fields_of_a_template_are_the_placeholders_of_its_text(template):
    placeholders = set(re.findall(r"\{(\w+)\}", template.text))
    assert placeholders == {field.id for field in template.fields}


@pytest.mark.parametrize("template", EDIT_TEMPLATES, ids=lambda template: template.name)
def test_a_field_default_is_a_value_the_field_accepts(template):
    for field in template.fields:
        assert field.parse(None) == field.default or field.kind == "text"
        if field.kind == "choice":
            assert field.default in [choice.value for choice in field.choices]


def test_only_speed_scales_the_length_and_it_names_its_field():
    scaled = [template for template in EDIT_TEMPLATES if template.length_by]
    assert [template.name for template in scaled] == ["Speed"]
    assert scaled[0].length_by in [field.id for field in scaled[0].fields]


def test_every_group_has_a_template():
    assert {template.group for template in EDIT_TEMPLATES} == set(GROUPS)


@pytest.mark.parametrize("variant", ["flash", "base"])
def test_design_offers_six_general_templates_with_editable_defaults(variant):
    caps = auk_capabilities(variant)
    templates = caps.mode("design").templates
    assert [template.name for template in templates] == [
        "Voice profile",
        "Conversation",
        "Narration",
        "Commanding delivery",
        "Dramatic character",
        "Emotional delivery",
    ]
    assert next(param for param in caps.mode("design").params if param.id == "voice").default == ""
    for template in templates:
        assert 3 <= len(template.fields) <= 4
        assert set(re.findall(r"\{(\w+)\}", template.text)) == {field.id for field in template.fields}
        assert all(field.kind == "text" and field.default for field in template.fields)
        assert template.text.format(**{field.id: field.default for field in template.fields})


@pytest.mark.parametrize(
    "capabilities",
    [
        auk_capabilities("flash"),
        auk_capabilities("base"),
        auk_cuda_capabilities("flash"),
        auk_cuda_capabilities("base"),
    ],
    ids=["mlx-flash", "mlx-base", "cuda-flash", "cuda-base"],
)
def test_an_automatic_length_is_priced_from_the_speech_the_engine_fits(capabilities):
    # AuK fills the length it is given, and with seconds at 0 that length comes from the
    # script through chunks.estimate_seconds. The estimate reads the same rates, so the page
    # can price the run. Edit with seconds at 0 keeps the reference's length instead.
    for mode in ("design", "clone"):
        estimate = capabilities.mode(mode).estimate
        assert estimate is not None and estimate.speech_rate is not None
        text = "今天早上的列車從三號月台出發。 The morning train leaves from platform three at seven."
        assert estimate.speech_rate.seconds(text) == estimate_seconds(text)
    edit = capabilities.mode("edit").estimate
    assert edit is not None and edit.speech_rate is None


def test_flash_prices_design_and_clone_separately_and_keeps_edit():
    for model, expected in (
        (auk_capabilities("flash"), [(1.87, 0.281), (0.28, 0.289), (2.0, 1.3)]),
        (auk_cuda_capabilities("flash"), [(0.89, 0.184), (0.45, 0.179), (2.0, 0.3)]),
    ):
        for mode, pair in zip(("design", "clone", "edit"), expected, strict=True):
            estimate = model.mode(mode).estimate
            assert estimate is not None
            assert (estimate.overhead, estimate.rtf) == pair
