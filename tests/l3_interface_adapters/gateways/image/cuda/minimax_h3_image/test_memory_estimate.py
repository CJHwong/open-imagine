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

    assert one == 68.8
    assert four == 76.6


def test_a_smaller_reference_costs_less_and_match_uses_it_as_the_canvas():
    small = estimate_peak_gib(
        {"mode": "edit", "size": "match", "references": [reference((1024, 1024))]}, quantize="fp8"
    )

    assert small == pytest.approx(64.6, abs=0.1)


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
