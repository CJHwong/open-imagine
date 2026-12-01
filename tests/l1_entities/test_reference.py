import pytest

from studio.l1_entities.reference import ReferenceKind, ReferenceStrength


def test_a_strength_range_opens_inside_itself():
    strength = ReferenceStrength(0.05, 1.0, 0.4, 0.05)

    assert strength.default == 0.4


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((0.05, 1.0, 2.0), "outside"),
        ((0.05, 1.0, 0.4, 0.0), "step"),
    ],
)
def test_a_strength_outside_its_contract_is_refused(args, message):
    with pytest.raises(ValueError, match=message):
        ReferenceStrength(*args)


@pytest.mark.parametrize("kind", ["mystery", "Image", ""])
def test_an_unknown_kind_is_refused(kind):
    with pytest.raises(ValueError, match="not one of"):
        ReferenceKind(kind)


def test_a_count_range_is_ordered():
    with pytest.raises(ValueError, match="takes"):
        ReferenceKind("image", 2, 1)


def test_positions_are_frame_indices_with_minus_one_for_the_last():
    with pytest.raises(ValueError, match="no position"):
        ReferenceKind("keyframe", positions=())
    with pytest.raises(ValueError, match="below -1"):
        ReferenceKind("keyframe", positions=(-2,))
    with pytest.raises(ValueError, match="repeats"):
        ReferenceKind("keyframe", positions=(0, 0))


def test_a_required_kind_must_exist():
    with pytest.raises(ValueError, match="unknown kind"):
        ReferenceKind("audio", requires=("mystery",))
