import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.reference import ReferenceKind, ReferenceStrength, format_seconds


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
        ReferenceKind("audio", requires=("mystery",), role="drive")


def test_a_reference_clip_and_a_source_clip_are_kinds_of_their_own():
    assert ReferenceKind("video", 0, 3).kind == "video"
    assert ReferenceKind("source", 1, 1).kind == "source"


@pytest.mark.parametrize("role", ["drive", "reference"])
def test_an_audio_kind_names_its_role(role):
    assert ReferenceKind("audio", 0, 1, role=role).role == role


def test_a_role_belongs_to_audio_and_is_drive_or_reference():
    with pytest.raises(ValueError, match="drive or reference"):
        ReferenceKind("audio", role="soundtrack")
    with pytest.raises(ValueError, match="drive or reference"):
        ReferenceKind("audio")
    with pytest.raises(ValueError, match="only an audio kind"):
        ReferenceKind("picture", role="reference")


def test_a_length_limit_is_above_zero():
    assert ReferenceKind("video", 0, 3, max_seconds=10.0).max_seconds == 10.0
    with pytest.raises(ValueError, match="above 0"):
        ReferenceKind("video", max_seconds=0.0)


def test_requires_any_names_known_kinds():
    assert ReferenceKind("audio", requires_any=("picture", "video"), role="reference").requires_any == (
        "picture",
        "video",
    )
    with pytest.raises(ValueError, match="unknown kind"):
        ReferenceKind("audio", requires_any=("mystery",), role="reference")


def test_only_a_drive_track_can_start_part_way_in():
    assert ReferenceKind("audio", 0, 1, role="drive", start_offset=True).start_offset is True
    with pytest.raises(ValueError, match="start offset"):
        ReferenceKind("audio", 0, 1, role="reference", start_offset=True)
    with pytest.raises(ValueError, match="start offset"):
        ReferenceKind("video", 0, 3, start_offset=True)


def test_labels_number_each_kind_in_packed_order():
    from studio.l1_entities.reference import Labelled, reference_labels

    media = (("picture", False), ("video", True), ("audio", False), ("picture", False), ("video", False))

    labels = reference_labels(media, keyframes=2, numbered_keyframes=False, reference_track=True)

    assert labels == (
        Labelled("picture", ("<Picture 1>",)),
        Labelled("video", ("<Audio 1>", "<Video 1>")),
        Labelled("audio", ("<Audio 2>",)),
        Labelled("picture", ("<Picture 2>",)),
        Labelled("video", ("<Video 2>",)),
        Labelled("track", ("<Audio 3>",)),
    )


def test_numbered_keyframes_take_the_first_picture_numbers():
    from studio.l1_entities.reference import Labelled, reference_labels

    labels = reference_labels((("picture", False),), keyframes=2, numbered_keyframes=True, reference_track=False)

    assert labels == (
        Labelled("keyframe", ("<Picture 1>",)),
        Labelled("keyframe", ("<Picture 2>",)),
        Labelled("picture", ("<Picture 3>",)),
    )


def test_a_run_with_nothing_named_has_no_labels():
    from studio.l1_entities.reference import reference_labels

    assert reference_labels((), keyframes=2, numbered_keyframes=False, reference_track=False) == ()


def test_a_clip_kind_refuses_a_clip_outside_its_lengths_by_name():
    reference = ReferenceKind("video", 0, 1, max_seconds=14.375, min_seconds=22 / 24)
    source = ReferenceKind("source", 1, 1, max_seconds=6.0)

    reference.check_length(22, 24)
    reference.check_length(345, 24)
    with pytest.raises(InvalidJob, match=r"reference clip of at least 0\.92 s\. Use a longer clip\.$"):
        reference.check_length(21, 24)
    with pytest.raises(InvalidJob, match=r"reference clip of at most 14\.38 s\. Trim the clip\.$"):
        reference.check_length(346, 24)
    with pytest.raises(InvalidJob, match=r"source clip of at most 6 s\."):
        source.check_length(145, 24)


def test_a_limit_reads_in_two_decimals_and_compares_exactly():
    edge = ReferenceKind("source", 1, 1, max_seconds=145 / 24)

    # The clip at the limit passes at every source rate it came from; one frame more is refused.
    edge.check_length(145, 24)
    with pytest.raises(InvalidJob, match=r"at most 6\.04 s\."):
        edge.check_length(146, 24)
    # A limit rounded to its words would refuse the clip at the limit.
    with pytest.raises(InvalidJob):
        ReferenceKind("source", 1, 1, max_seconds=6.04).check_length(145, 24)


@pytest.mark.parametrize("min_seconds", [0, -1, 20.0])
def test_a_shortest_length_sits_above_zero_and_within_the_longest(min_seconds):
    with pytest.raises(ValueError, match="shortest length"):
        ReferenceKind("video", 0, 1, max_seconds=14.375, min_seconds=min_seconds)


@pytest.mark.parametrize(
    ("value", "words"), [(145 / 24, "6.04"), (6.0, "6"), (0.16, "0.16"), (22 / 24, "0.92"), (5.2, "5.2")]
)
def test_a_time_reads_in_at_most_two_decimals(value, words):
    assert format_seconds(value) == words


def test_a_named_source_is_the_first_video_and_the_pictures_follow():
    from studio.l1_entities.reference import Labelled, reference_labels

    media = (("picture", False), ("video", False))

    labels = reference_labels(media, keyframes=0, numbered_keyframes=False, reference_track=False, source=True)

    assert labels == (
        Labelled("source", ("<Video 1>",)),
        Labelled("picture", ("<Picture 1>",)),
        Labelled("video", ("<Video 2>",)),
    )


def test_a_pin_outside_the_decoded_source_is_refused():
    from studio.l1_entities.errors import InvalidJob
    from studio.l1_entities.reference import check_pins

    check_pins((0, 199), 200)
    with pytest.raises(InvalidJob, match=r"^A keyframe at frame 200 is outside the source clip's 200 frames\.$"):
        check_pins((12, 200), 200)
