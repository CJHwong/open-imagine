"""The H3-Image CUDA peak follows the measured generate and reference curve."""

import pytest

from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.memory_estimate import estimate_peak_gib
from tests.support.memory_estimates import encoded_png


def reference(size=(2048, 2048)):
    return {"png_base64": encoded_png(*size)}


def test_generate_up_to_one_megapixel_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="fp8") == 63.5
    assert estimate_peak_gib({"mode": "generate", "size": "1024x576"}, quantize="fp8") == 63.5


def test_generate_grows_with_the_output_tokens():
    assert estimate_peak_gib({"mode": "generate", "size": "2048x2048"}, quantize="fp8") == 65.8
    assert estimate_peak_gib({"mode": "generate", "size": "2560x1440"}, quantize="fp8") == 65.4
    assert estimate_peak_gib({"mode": "generate", "size": "2304x1728"}, quantize="fp8") == 65.6


def test_an_unmeasured_quantize_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="nvfp4") is None
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="bf16") is None
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024"}) is None


def test_a_lora_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024", "loras": [{"id": "x"}]}, quantize="fp8") is None


def test_edit_adds_the_measured_reference_cost():
    one = estimate_peak_gib({"mode": "edit", "size": "match", "references": [reference()]}, quantize="fp8")
    four = estimate_peak_gib({"mode": "edit", "size": "match", "references": [reference()] * 4}, quantize="fp8")

    assert one == 69.3
    assert four == 78.6


# Whole-machine peaks measured on the DGX Spark on 2026-12-06, fp8, each from a freshly loaded
# model, and the highest of the same request inside a sequence. The estimate must cover each.
MEASURED_EDIT_PEAKS = (
    ((1024, 1024), 1, 63.61),
    ((1024, 1024), 2, 65.91),
    ((1024, 1024), 4, 69.95),
    ((1536, 1536), 4, 71.65),
    ((2048, 2048), 1, 66.35),
    ((2048, 2048), 2, 71.68),
    ((2048, 2048), 4, 76.74),
)


@pytest.mark.parametrize(("size", "count", "measured"), MEASURED_EDIT_PEAKS)
def test_every_measured_edit_peak_is_covered(size, count, measured):
    payload = {"mode": "edit", "size": "match", "references": [reference(size)] * count}

    assert estimate_peak_gib(payload, quantize="fp8") >= measured


def test_each_reference_carries_a_fixed_cost_beside_its_tokens():
    # Above the output's own peak, four references at 1024 added 3.3 GiB more than one at
    # 2048, although they hold the same tokens: every reference also costs a fixed amount.
    four_small = estimate_peak_gib(
        {"mode": "edit", "size": "2048x2048", "references": [reference((1024, 1024))] * 4}, quantize="fp8"
    )
    one_large = estimate_peak_gib({"mode": "edit", "size": "2048x2048", "references": [reference()]}, quantize="fp8")

    assert four_small is not None and one_large is not None
    assert four_small - one_large == pytest.approx(3.3, abs=0.05)


def test_a_smaller_reference_costs_less_and_match_uses_it_as_the_canvas():
    small = estimate_peak_gib(
        {"mode": "edit", "size": "match", "references": [reference((1024, 1024))]}, quantize="fp8"
    )

    assert small == pytest.approx(65.5, abs=0.1)


def test_edit_fails_closed_without_or_with_too_many_references():
    assert estimate_peak_gib({"mode": "edit", "size": "match", "references": []}, quantize="fp8") is None
    assert estimate_peak_gib({"mode": "edit", "size": "match"}, quantize="fp8") is None
    assert estimate_peak_gib({"mode": "edit", "size": "match", "references": [reference()] * 5}, quantize="fp8") is None


def test_an_unmeasured_reference_fails_closed():
    # A 4:3 reference is 21888 rows after the short-edge clamp, above the measured 16384.
    assert (
        estimate_peak_gib(
            {"mode": "edit", "size": "1024x1024", "references": [reference((4032, 3024))]}, quantize="fp8"
        )
        is None
    )
    # A long strip would need a side above the model's 4096 limit after the clamp.
    assert (
        estimate_peak_gib({"mode": "edit", "size": "1024x1024", "references": [reference((5000, 500))]}, quantize="fp8")
        is None
    )


def test_a_match_canvas_above_the_measured_area_fails_closed():
    assert (
        estimate_peak_gib({"mode": "edit", "size": "match", "references": [reference((4032, 3024))]}, quantize="fp8")
        is None
    )


def test_a_malformed_reference_list_fails_closed():
    assert estimate_peak_gib({"mode": "edit", "size": "1024x1024", "references": 42}, quantize="fp8") is None


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "plan", "size": "1024x1024"}, quantize="fp8") is None


@pytest.mark.parametrize("size", (None, 512, "bad-size", "4096x4096", "128x128"))
def test_generate_fails_closed_for_an_invalid_or_oversized_shape(size):
    assert estimate_peak_gib({"mode": "generate", "size": size}, quantize="fp8") is None


def test_generate_fails_closed_when_a_reference_is_present():
    assert (
        estimate_peak_gib({"mode": "generate", "size": "1024x1024", "references": [reference()]}, quantize="fp8")
        is None
    )


# The fp8-encoder build on the DGX Spark on 2026-12-06, whole-machine peaks: the highest row of
# each case across two fresh-load repeats, every request run in a sequence, and the cold reload
# right after a cancel. A row in a sequence carries the pool earlier requests left behind.
MIXED_GENERATE_PEAKS = (
    ("1024x1024", 93.6),
    ("1024x576", 94.41),
    ("2304x1728", 94.41),
    ("2048x2048", 94.33),
    ("2560x1440", 94.32),
)
MIXED_EDIT_PEAKS = (
    ((1024, 1024), 1, 96.2),
    ((1024, 1024), 2, 96.79),
    ((1024, 1024), 4, 100.65),
    ((1536, 1536), 4, 101.48),
    ((2048, 2048), 1, 96.49),
    ((2048, 2048), 2, 101.31),
    ((2048, 2048), 4, 104.24),
)
MARGIN_GIB = 1.5


@pytest.mark.parametrize(("size", "measured"), MIXED_GENERATE_PEAKS)
def test_every_measured_mixed_generate_peak_sits_inside_the_margin(size, measured):
    estimate = estimate_peak_gib({"mode": "generate", "size": size}, quantize="fp8-encoder")

    assert estimate is not None and estimate - MARGIN_GIB >= measured


@pytest.mark.parametrize(("size", "count", "measured"), MIXED_EDIT_PEAKS)
def test_every_measured_mixed_edit_peak_sits_inside_the_margin(size, count, measured):
    payload = {"mode": "edit", "size": "match", "references": [reference(size)] * count}

    estimate = estimate_peak_gib(payload, quantize="fp8-encoder")

    assert estimate is not None and estimate - MARGIN_GIB >= measured


def test_the_mixed_edit_values_are_pinned():
    def edit(size, count):
        payload = {"mode": "edit", "size": "match", "references": [reference(size)] * count}
        return estimate_peak_gib(payload, quantize="fp8-encoder")

    assert edit((1024, 1024), 1) == 98.3
    assert edit((2048, 2048), 2) == 102.9
    assert edit((2048, 2048), 4) == 109.1


def test_the_mixed_build_sits_above_fp8_by_its_bf16_transformer():
    fp8 = estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="fp8")
    mixed = estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="fp8-encoder")

    assert (fp8, mixed) == (63.5, 96.0)
