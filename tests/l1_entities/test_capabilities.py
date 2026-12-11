import pytest

from studio.l1_entities.capabilities import Capabilities, Choice, ModeSpec, ParamSpec
from studio.l1_entities.errors import InvalidJob, InvalidSetting, UnsupportedMode
from studio.l1_entities.reference import IMAGE, ReferenceKind, ReferenceStrength

STEPS = ParamSpec(id="steps", kind="number", default=40, minimum=1, maximum=100, integer=True)
GUIDANCE = ParamSpec(id="guidance", kind="number", default=1.0, minimum=0)
SIZE = ParamSpec(
    id="size",
    kind="choice",
    default="1024x1024",
    choices=(Choice("1024x1024", "1024 x 1024"), Choice("512x512", "512 x 512")),
)
NEGATIVE = ParamSpec(id="negative", kind="text", default="")
BATCH = ParamSpec(id="batch", kind="number", default=1, maximum=4, integer=True)
GENERATE = ModeSpec(id="generate", label="Generate", params=(STEPS, GUIDANCE, SIZE, NEGATIVE), max_references=1)
EDIT = ModeSpec(id="edit", label="Edit", params=(STEPS,), min_references=1, max_references=10)
CAPS = Capabilities(backend_id="fake", name="Fake", badge="bf16", modes=(GENERATE, EDIT), max_batch=4)


def test_blank_values_take_the_defaults():
    assert GENERATE.parse_options({}) == {"steps": 40, "guidance": 1.0, "size": "1024x1024", "negative": ""}


def test_values_are_typed():
    parsed = GENERATE.parse_options({"steps": "8", "guidance": "2.5", "size": "512x512", "negative": " blur "})
    assert parsed == {"steps": 8, "guidance": 2.5, "size": "512x512", "negative": "blur"}


def test_fields_the_mode_does_not_declare_are_ignored():
    assert "guidance" not in EDIT.parse_options({"guidance": "3"})


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("steps", "0", "steps must be between 1 and 100"),
        ("steps", "4.5", "steps must be a whole number"),
        ("guidance", "-1", "guidance must be at least 0"),
        ("guidance", "abc", "guidance must be a number"),
        ("size", "999x999", "size must be one of 1024x1024, 512x512"),
    ],
)
def test_bad_values_are_refused_with_the_rule(field, value, message):
    with pytest.raises(InvalidJob, match=message):
        GENERATE.parse_options({field: value})


@pytest.mark.parametrize(
    "field, value, code, values",
    [
        ("steps", "0", "setting.range", {"setting": "steps", "low": "1", "high": "100"}),
        ("steps", "4.5", "setting.whole", {"setting": "steps"}),
        ("guidance", "-1", "setting.min", {"setting": "guidance", "low": "0"}),
        ("guidance", "abc", "setting.number", {"setting": "guidance"}),
        ("size", "999x999", "setting.choice", {"setting": "size"}),
    ],
)
def test_a_refusal_names_its_rule_by_code_for_the_page(field, value, code, values):
    """The page writes the refusal in its own language from the code and the numbers."""
    with pytest.raises(InvalidSetting) as refused:
        GENERATE.parse_options({field: value})
    assert (refused.value.code, refused.value.values) == (code, values)


def test_a_refusal_past_a_ceiling_names_the_ceiling():
    with pytest.raises(InvalidSetting) as refused:
        BATCH.parse("5")
    assert (refused.value.code, refused.value.values) == ("setting.max", {"setting": "batch", "high": "4"})


def test_a_ceiling_without_a_floor_is_refused_at_the_ceiling():
    # A setting can carry only an upper bound, as the batch count does. A missing
    # floor must not be read as a floor of zero, or a negative count would pass.
    assert BATCH.parse("4") == 4
    assert BATCH.parse("-9") == -9
    with pytest.raises(InvalidJob, match="batch must be at most 4"):
        BATCH.parse("5")


def test_reference_count_follows_the_mode():
    EDIT.check_references(1)
    GENERATE.check_references(0)
    with pytest.raises(InvalidJob, match="needs at least 1 reference image"):
        EDIT.check_references(0)
    with pytest.raises(InvalidJob, match="takes at most 1 reference image"):
        GENERATE.check_references(2)


def test_an_undeclared_mode_is_unsupported():
    assert CAPS.mode("edit") is EDIT
    with pytest.raises(UnsupportedMode, match="Fake has no control mode"):
        CAPS.mode("control")


def test_a_marking_mode_needs_room_for_the_mask():
    # The mask is one more reference, so a mode that carries it needs a slot past
    # the picture. One slot would make every marked run a refusal.
    with pytest.raises(ValueError, match="leave room for the mask"):
        ModeSpec(
            id="edit",
            label="Edit",
            params=(STEPS,),
            min_references=1,
            max_references=1,
            region_marking=True,
        )


def test_a_marking_mode_with_room_is_built():
    mode = ModeSpec(
        id="edit",
        label="Edit",
        params=(STEPS,),
        min_references=1,
        max_references=2,
        region_marking=True,
    )
    assert mode.region_marking and mode.max_references == 2


def test_a_mode_checks_its_lora_picks_against_its_own_offer():
    from studio.l1_entities.lora import Lora, LoraUse

    mode = ModeSpec(id="edit", label="Edit", params=(), loras=(Lora("warm", "Warm"),), max_loras=1)

    assert mode.parse_loras('[{"id": "warm", "strength": 0.5}]') == (LoraUse("warm", 0.5),)
    with pytest.raises(ValueError, match="max_loras must be at least 1"):
        ModeSpec(id="edit", label="Edit", params=(), loras=(Lora("warm", "Warm"),))


STRENGTH = ParamSpec(id="strength", kind="number", default=0.4, minimum=0.05, maximum=1.0, step=0.05)
WITH_STRENGTH = ModeSpec(id="generate", label="Generate", params=(STRENGTH,), max_references=1)
NO_RANGE = ModeSpec(
    id="generate", label="Generate", params=(ParamSpec(id="strength", kind="number", default=1.0),), max_references=1
)


def test_an_image_mode_exposes_its_reference_contract():
    kind = WITH_STRENGTH.references[0]

    assert (kind.kind, kind.minimum, kind.maximum) == (IMAGE, 0, 1)
    assert kind.strength == ReferenceStrength(0.05, 1.0, 0.4, 0.05)
    assert WITH_STRENGTH.min_references == 0 and WITH_STRENGTH.max_references == 1
    assert GENERATE.references[0].strength is None
    assert NO_RANGE.references[0].strength is None
    assert EDIT.references[0].maximum == 10


def test_a_declared_image_contract_fills_the_counts():
    mode = ModeSpec(id="edit", label="Edit", params=(), references=(ReferenceKind(IMAGE, 1, 3),))

    assert (mode.min_references, mode.max_references) == (1, 3)
    with pytest.raises(ValueError, match="no image reference kind"):
        ModeSpec(id="edit", label="Edit", params=(), references=(ReferenceKind("picture", 1, 3),))
