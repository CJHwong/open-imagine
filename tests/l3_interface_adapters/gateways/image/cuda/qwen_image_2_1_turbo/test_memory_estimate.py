"""The Qwen Turbo CUDA peak is the idle footprint plus a measured transient."""

import pytest

from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.memory_estimate import estimate_peak_gib
from tests.support.memory_estimates import encoded_png


def reference(size=(1024, 1024)):
    return {"png_base64": encoded_png(*size)}


def test_generate_below_the_large_step_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "size": "512x512"}, quantize="bf16") == 44.9
    assert estimate_peak_gib({"mode": "generate", "size": "1024x1024"}, quantize="bf16") == 44.9
    assert estimate_peak_gib({"mode": "generate", "size": "1024x576"}, quantize="bf16") == 44.9


def test_generate_from_a_refused_reference_size_uses_the_large_peak():
    assert estimate_peak_gib({"mode": "generate", "size": "1328x1328"}, quantize="bf16") == 52.3


def test_match_generate_one_megapixel_keeps_the_small_peak():
    assert estimate_peak_gib({"mode": "generate", "size": "match"}, quantize="bf16") == 44.9


def test_edit_grows_only_when_the_reference_count_passes_the_measured_step():
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": [reference()]}, quantize="bf16") == 69.2
    )
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": [reference()] * 4}, quantize="bf16")
        == 69.2
    )
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": [reference()] * 5}, quantize="bf16")
        == 74.3
    )
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": [reference()] * 10}, quantize="bf16")
        == 74.3
    )


def test_the_largest_edit_resolution_stays_under_the_edit_peak():
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1344", "references": [reference()]}, quantize="bf16") == 69.2
    )
    assert (
        estimate_peak_gib(
            {"mode": "edit", "resolution": "match", "references": [reference((4032, 3024))]}, quantize="bf16"
        )
        == 69.2
    )


def test_many_references_above_the_large_step_use_the_ten_reference_1344_peak():
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1344", "references": [reference()] * 5}, quantize="bf16")
        == 98.8
    )
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1344", "references": [reference()] * 10}, quantize="bf16")
        == 98.8
    )


def test_edit_fails_closed_without_a_reference_or_with_too_many():
    assert estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": []}, quantize="bf16") is None
    assert (
        estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": [reference()] * 11}, quantize="bf16")
        is None
    )
    assert estimate_peak_gib({"mode": "edit", "resolution": "1024"}, quantize="bf16") is None


def test_a_marked_edit_counts_the_mask_as_a_reference():
    payload = {"mode": "edit", "resolution": "1024", "references": [reference()] * 2, "mask": True}
    assert estimate_peak_gib(payload, quantize="bf16") == 69.2


def test_a_mask_without_a_picture_fails_closed():
    payload = {"mode": "edit", "resolution": "1024", "references": [reference()], "mask": True}
    assert estimate_peak_gib(payload, quantize="bf16") is None


def test_each_reference_holds_one_reference_at_a_time():
    payload = {"mode": "edit", "resolution": "1344", "references": [reference()] * 10, "each_reference": True}
    assert estimate_peak_gib(payload, quantize="bf16") == 69.2


def test_edit_fails_closed_for_an_unknown_resolution():
    payload = {"mode": "edit", "resolution": "bad", "references": [reference()]}
    assert estimate_peak_gib(payload, quantize="bf16") is None


def test_an_unmeasured_quantize_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "size": "512x512"}, quantize="nvfp4") is None


def test_an_unmeasured_lora_fails_closed():
    assert estimate_peak_gib({"mode": "generate", "size": "512x512", "loras": [{"id": "x"}]}, quantize="bf16") is None


@pytest.mark.parametrize("size", (None, 512, "bad-size", "2048x2048"))
def test_generate_fails_closed_for_an_invalid_or_oversized_shape(size):
    assert estimate_peak_gib({"mode": "generate", "size": size}, quantize="bf16") is None


def test_generate_fails_closed_when_a_reference_or_a_reference_mode_is_present():
    assert (
        estimate_peak_gib({"mode": "generate", "size": "512x512", "references": [reference()]}, quantize="bf16") is None
    )
    assert estimate_peak_gib({"mode": "generate", "size": "512x512", "mask": True}, quantize="bf16") is None
    assert estimate_peak_gib({"mode": "generate", "size": "512x512", "each_reference": True}, quantize="bf16") is None


def test_other_modes_are_unmeasured():
    assert estimate_peak_gib({"mode": "plan", "size": "512x512"}, quantize="bf16") is None


def test_a_missing_quantize_is_not_the_calibrated_bf16_build():
    assert estimate_peak_gib({"mode": "generate", "size": "512x512"}) is None


def test_an_unreadable_reference_list_fails_closed():
    assert estimate_peak_gib({"mode": "edit", "resolution": "1024", "references": "bad"}, quantize="bf16") is None


def test_a_mask_charges_every_reference_even_with_each_reference():
    """The use case runs a marked request as one edit of every reference, so the estimate must too."""
    payload = {
        "mode": "edit",
        "resolution": "1344",
        "references": [reference()] * 6,
        "mask": True,
        "each_reference": True,
    }
    assert estimate_peak_gib(payload, quantize="bf16") == 98.8
