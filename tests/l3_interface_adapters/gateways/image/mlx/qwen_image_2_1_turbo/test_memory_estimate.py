"""Memory estimation and admission regression coverage, without engines."""

import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib


def reference(size=(1024, 1024)):
    return {"png_base64": encoded_png(*size)}


def test_generate_uses_the_measured_steps():
    assert estimate("image", "qwen_image_2_1_turbo", size="512x512") == 32.5
    assert estimate("image", "qwen_image_2_1_turbo", size="768x768") == 41.7
    assert estimate("image", "qwen_image_2_1_turbo", size="1024x1024") == 52.0
    assert estimate("image", "qwen_image_2_1_turbo", size="1328x1328") == 52.0


# The highest 2026-12-06 headroom drop of each bf16 generate on a fresh studio, compile off.
@pytest.mark.parametrize(("size", "measured"), (("512x512", 30.95), ("768x768", 38.26), ("960x640", 40.13)))
def test_a_bf16_generate_covers_every_measured_drop(size, measured):
    estimate_gib = estimate("image", "qwen_image_2_1_turbo", size=size)

    assert estimate_gib is not None and measured < estimate_gib - 1.5 and estimate_gib < measured + 6


@pytest.mark.parametrize(
    ("size", "expected"),
    (("1024x576", 41.7), ("896x672", 41.7), ("960x640", 41.7), ("1152x768", 52.0), ("1280x720", 52.0)),
)
def test_generate_takes_the_stair_of_its_pixel_area(size, expected):
    assert estimate("image", "qwen_image_2_1_turbo", size=size) == expected


def test_match_generate_uses_one_megapixel():
    assert estimate("image", "qwen_image_2_1_turbo", size="match") == 52.0


def test_edit_is_linear_in_output_area_and_reference_count():
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="1024"
    ) == pytest.approx(52.02, abs=0.01)
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()] * 4, resolution="1024"
    ) == pytest.approx(57.78, abs=0.01)
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()] * 10, resolution="1024"
    ) == pytest.approx(69.3, abs=0.01)


def test_edit_output_size_moves_the_peak():
    small = estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="512")
    large = estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="1024")

    assert small == pytest.approx(29.6, abs=0.01)
    assert large > small


def test_an_edit_above_1_2_megapixels_takes_the_56_gib_floor():
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="1344") == 56.0


def test_a_mask_counts_as_one_more_reference():
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference(), reference()], resolution="1024", mask=True
    ) == pytest.approx(53.94, abs=0.01)


def test_each_reference_keeps_one_image_in_memory():
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()] * 4, resolution="1024", each_reference=True
    ) == pytest.approx(52.02, abs=0.01)


def test_match_uses_the_last_reference_and_its_cap():
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="match"
    ) == pytest.approx(52.02, abs=0.01)
    assert (
        estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference((4032, 3024))], resolution="match")
        == 56.0
    )


def test_edit_fails_closed_without_a_reference_or_with_too_many():
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[], resolution="1024") is None
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()] * 11, resolution="1024") is None


def test_a_mask_needs_a_picture_beside_it():
    assert (
        estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="1024", mask=True)
        is None
    )


def test_edit_accepts_a_numeric_side_and_refuses_an_unknown_one():
    assert estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="768"
    ) == pytest.approx(35.6, abs=0.01)
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution=768) == pytest.approx(
        35.6, abs=0.01
    )
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="bad") is None


def test_an_unmeasured_quantization_fails_closed():
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "1024x1024"}

    assert estimate_peak_gib(payload, 64, qwen_turbo_quantize=4) is None


def q8(mode="generate", **options):
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": mode, **options}
    return estimate_peak_gib(payload, 64, qwen_turbo_quantize=8)


# The highest headroom drop of each 8-bit case with compile off, 2026-12-06, and for the 768
# edits with two and three images 2026-12-08. The estimate covers it before the 1.5 GiB margin
# and stays within 6 GiB of it.
@pytest.mark.parametrize(
    ("mode", "options", "measured"),
    (
        ("generate", {"size": "512x512"}, 24.62),
        ("generate", {"size": "768x768"}, 32.03),
        ("generate", {"size": "960x640"}, 33.55),
        ("edit", {"resolution": "512", "references": [reference()]}, 22.44),
        ("edit", {"resolution": "512", "references": [reference()] * 3}, 21.37),
        ("edit", {"resolution": "512", "references": [reference()] * 6}, 22.85),
        ("edit", {"resolution": "768", "references": [reference()]}, 27.49),
        ("edit", {"resolution": "768", "references": [reference()] * 2}, 28.41),
        ("edit", {"resolution": "768", "references": [reference()] * 3}, 29.62),
        ("edit", {"resolution": "1024", "references": [reference()]}, 43.18),
    ),
)
def test_an_8_bit_estimate_covers_every_clean_row(mode, options, measured):
    estimate = q8(mode, **options)

    assert estimate is not None and measured < estimate - 1.5 and estimate < measured + 6


# These filled the machine or were never run, so the 8-bit request keeps the bf16 bound.
@pytest.mark.parametrize(
    ("mode", "options", "measured"),
    (
        ("generate", {"size": "1024x1024"}, 45.50),
        ("generate", {"size": "1328x1328"}, 48.55),
        # Not run; four or six images need at least what three did.
        ("edit", {"resolution": "768", "references": [reference()] * 4}, 29.62),
        ("edit", {"resolution": "768", "references": [reference()] * 6}, 29.62),
        ("edit", {"resolution": "1024", "references": [reference()] * 3}, 50.72),
        ("edit", {"resolution": "1024", "references": [reference()] * 6}, 51.05),
        ("edit", {"resolution": "match", "references": [reference((2048, 1536))]}, 50.86),
    ),
)
def test_a_larger_8_bit_request_keeps_the_bf16_bound(mode, options, measured):
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": mode, **options}
    estimate = q8(mode, **options)
    bf16 = estimate_peak_gib(payload, 64)

    # An 8-bit request past the measured tiers keeps the line, never the lower bf16 tiers.
    assert estimate is not None and bf16 is not None and measured < estimate and estimate >= bf16


def test_an_8_bit_edit_past_six_images_keeps_the_bf16_bound():
    assert q8("edit", resolution="512", references=[reference()] * 7) == estimate(
        "image", "qwen_image_2_1_turbo", "edit", resolution="512", references=[reference()] * 7
    )


@pytest.mark.parametrize("quantize", (None, 8))
def test_a_matched_edit_of_each_image_on_its_own_is_sized_by_its_largest_image(quantize):
    """The first run edits the first image, so a smaller last image must not size the run."""
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "edit", "resolution": "match"}
    mixed = [reference((1024, 1024)), reference((768, 768))]

    each = estimate_peak_gib({**payload, "references": mixed, "each_reference": True}, 64, qwen_turbo_quantize=quantize)
    largest = estimate_peak_gib({**payload, "references": mixed[:1]}, 64, qwen_turbo_quantize=quantize)

    assert each == largest


def test_an_8_bit_edit_of_each_image_on_its_own_holds_one_image():
    one = q8("edit", resolution="512", references=[reference()])

    assert q8("edit", resolution="512", references=[reference()] * 8, each_reference=True) == one


@pytest.mark.parametrize("size", ("800x800", "896x896", "1024x640", "1152x768", "1024x1024", "1328x1328"))
def test_an_8_bit_generate_above_the_0_6_megapixel_tier_takes_the_bf16_step(size):
    """The 1024 rows left 6.6 GiB, under a clean row's 7, and an earlier run read 45.50."""
    assert q8(size=size) == 52.0


def test_an_8_bit_mask_edit_of_a_picture_and_its_mask_takes_the_measured_tier():
    """Measured 20.80 GiB at most at 512 and 28.91 at 768, under the tiers of 23.0 and 29.7."""
    pair = [reference(), reference()]
    assert q8("edit", resolution="512", references=pair, mask=True) == 24.5
    assert q8("edit", resolution="768", references=pair, mask=True) == 31.2


@pytest.mark.parametrize(
    "options",
    (
        {"resolution": "512", "references": [reference()] * 3},
        {"resolution": "1024", "references": [reference(), reference()]},
        {"resolution": "512", "references": [reference()] * 3, "each_reference": True},
    ),
)
def test_an_unmeasured_8_bit_mask_edit_keeps_the_bf16_bound(options):
    bf16 = estimate("image", "qwen_image_2_1_turbo", "edit", mask=True, **options)

    assert q8("edit", mask=True, **options) == bf16
    assert isinstance(q8("edit", mask=True, **options), Bounded)


def test_a_small_8_bit_generate_takes_the_512_step():
    assert q8(size="256x256") == q8(size="512x512") < q8(size="640x640") == q8(size="768x768") == q8(size="960x640")


def test_an_8_bit_edit_takes_the_tier_of_its_size_and_image_count():
    assert q8("edit", resolution="512", references=[reference()] * 6) == 24.5
    assert q8("edit", resolution="768", references=[reference()]) == 29.1
    assert q8("edit", resolution="1024", references=[reference()]) == 44.8
    assert q8("edit", resolution="768", references=[reference()] * 2) == 31.2
    assert q8("edit", resolution="768", references=[reference()] * 3) == 31.2
    assert q8("edit", resolution="768", references=[reference()] * 4) == estimate(
        "image", "qwen_image_2_1_turbo", "edit", resolution="768", references=[reference()] * 4
    )


def test_an_8_bit_request_fails_closed_where_bf16_does():
    assert q8(size="2048x2048") is None
    assert q8("edit", resolution="bad", references=[reference()]) is None


def test_an_unmeasured_lora_fails_closed():
    assert estimate("image", "qwen_image_2_1_turbo", size="512x512", loras=[{"id": "extra"}]) is None


@pytest.mark.parametrize("size", (None, 512, "bad-size", "2048x2048"))
def test_generate_fails_closed_for_invalid_or_oversized_shapes(size):
    assert estimate("image", "qwen_image_2_1_turbo", size=size) is None


def test_generate_fails_closed_when_a_reference_is_present():
    assert estimate("image", "qwen_image_2_1_turbo", references=[reference()]) is None


@pytest.mark.parametrize("flag", ("mask", "each_reference"))
def test_generate_fails_closed_for_reference_modes(flag):
    assert estimate("image", "qwen_image_2_1_turbo", size="512x512", **{flag: True}) is None


def test_other_modes_are_unmeasured():
    assert estimate("image", "qwen_image_2_1_turbo", "plan", size="512x512") is None


@pytest.mark.parametrize("loras", (None, "", "[]", []))
def test_empty_lora_selections_are_not_extra_weights(loras):
    assert estimate("image", "qwen_image_2_1_turbo", size="512x512", loras=loras) is not None


@pytest.mark.parametrize("loras", ([{"id": "extra"}], "[{}]", "not-json"))
def test_nonempty_or_invalid_loras_are_unmeasured(loras):
    assert estimate("image", "qwen_image_2_1_turbo", size="512x512", loras=loras) is None


def test_an_edit_that_needs_an_unreadable_reference_is_refused():
    from studio.l1_entities.errors import InvalidJob

    with pytest.raises(InvalidJob, match="not readable"):
        estimate("image", "qwen_image_2_1_turbo", "edit", references=[{"png_base64": "bad"}], resolution="1024")


# The highest headroom drop of each clean bf16 edit case after the edit drops its text encoder.
# The estimate covers it before the 1.5 GiB margin and stays within 6 GiB of it.
@pytest.mark.parametrize(
    ("options", "measured"),
    (
        ({"resolution": "512", "references": [reference()]}, 28.06),
        ({"resolution": "512", "references": [reference()] * 3}, 28.04),
        ({"resolution": "512", "references": [reference()] * 6}, 29.24),
        ({"resolution": "768", "references": [reference()]}, 34.02),
    ),
)
def test_a_bf16_edit_covers_every_clean_row(options, measured):
    peak = estimate("image", "qwen_image_2_1_turbo", "edit", **options)

    assert peak is not None and measured < peak - 1.5 and peak < measured + 6


def test_a_512_edit_fits_a_64_gib_mac_with_the_reserve():
    """About 46 GiB is free on the idle office Mac; the check adds 8 for the system."""
    assert estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="512") + 8 < 46


@pytest.mark.parametrize(
    "options",
    (
        {"resolution": "512", "references": [reference()] * 7},
        {"resolution": "512", "references": [reference(), reference()], "mask": True},
        {"resolution": "768", "references": [reference()] * 2},
        {"resolution": "1024", "references": [reference()]},
        {"resolution": "match", "references": [reference((2048, 1536))]},
    ),
)
def test_an_unmeasured_bf16_edit_keeps_the_line(options):
    line = (
        48.22
        + 0.65 * (0.2621 if options["resolution"] == "512" else 0.5898 if options["resolution"] == "768" else 1.0)
        + 1.92 * len(options["references"])
        + 1.2
    )
    peak = estimate("image", "qwen_image_2_1_turbo", "edit", **options)

    assert peak is not None and peak >= 50.0
    if options["resolution"] != "match":
        assert peak == pytest.approx(line, abs=0.05)


def test_a_bf16_edit_of_each_image_on_its_own_holds_one_image():
    one = estimate("image", "qwen_image_2_1_turbo", "edit", references=[reference()], resolution="512")
    each = estimate(
        "image", "qwen_image_2_1_turbo", "edit", references=[reference()] * 8, resolution="512", each_reference=True
    )

    assert each == one


@pytest.mark.parametrize(
    ("mode", "options"),
    (
        ("generate", {"size": "1024x1024"}),
        ("edit", {"resolution": "512", "references": [reference()] * 3, "mask": True}),
        ("edit", {"resolution": "768", "references": [reference()] * 4}),
    ),
)
def test_an_8_bit_request_on_the_bf16_figure_is_a_bound(mode, options):
    assert isinstance(q8(mode, **options), Bounded)


@pytest.mark.parametrize("quantize", (None, 8))
def test_an_edit_above_1_2_megapixels_is_a_bound_from_the_run_that_failed(quantize):
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "edit", "resolution": "match"}
    large = estimate_peak_gib({**payload, "references": [reference((1344, 1344))]}, 64, qwen_turbo_quantize=quantize)
    measured = estimate_peak_gib({**payload, "references": [reference((1024, 1024))]}, 64, qwen_turbo_quantize=quantize)

    assert isinstance(large, Bounded)
    assert measured is not None and not isinstance(measured, Bounded)


@pytest.mark.parametrize(
    ("mode", "options"),
    (("generate", {"size": "960x640"}), ("edit", {"resolution": "512", "references": [reference()] * 6})),
)
def test_a_measured_8_bit_tier_is_not_a_bound(mode, options):
    figure = q8(mode, **options)

    assert figure is not None and not isinstance(figure, Bounded)
