import pytest

from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.capabilities import (
    minimax_h3_image_cuda_capabilities,
)


def test_the_h3_backend_offers_generate_at_six_fixed_steps():
    capabilities = minimax_h3_image_cuda_capabilities()

    assert capabilities.backend_id == "minimax_h3_image"
    assert capabilities.name == "MiniMax H3-Image"
    assert capabilities.badge == "fp8"
    assert [mode.id for mode in capabilities.modes] == ["generate", "edit"]
    steps = next(param for param in capabilities.modes[0].params if param.id == "steps")
    assert (steps.default, steps.minimum, steps.maximum) == (6, 6, 6)
    assert capabilities.modes[0].estimate is not None


def test_estimates_track_the_measured_sizes_and_reference_count():
    # The fp8 edit is an average over references of every size, so it holds these 512-reference
    # runs to within a quarter; the rest are fits through these very points.
    edit_tolerance = {"fp8": 0.25, "nvfp4": 0.04}
    measurements = {
        "fp8": ((4.03, 6.55, 30.35), (18.51, 20.73, 57.59), 94.48),
        "nvfp4": ((19.36, 21.15, 34.30), (29.51, 31.26, 44.29), 64.79),
    }
    for badge, (generate_times, edit_times, four_references) in measurements.items():
        capabilities = minimax_h3_image_cuda_capabilities("h3", badge=badge)
        generate = capabilities.mode("generate").estimate
        edit = capabilities.mode("edit").estimate
        assert generate is not None and edit is not None
        for pixels, generate_time, edit_time in zip(
            (0.589824, 1.048576, 4.194304), generate_times, edit_times, strict=True
        ):
            generate_cost = 6 * generate.step_cost * pixels**generate.exponent
            edit_cost = 6 * edit.step_cost * pixels**edit.exponent
            assert generate.overhead + generate_cost == pytest.approx(generate_time, rel=0.04)
            assert edit.overhead + edit_cost == pytest.approx(edit_time, rel=edit_tolerance[badge])
        four = edit.overhead + 6 * edit.step_cost * 1.048576**edit.exponent * (1 + 3 * edit.per_reference)
        assert four == pytest.approx(four_references, rel=edit_tolerance[badge])


def test_the_sizes_are_the_models_own_grid():
    mode = minimax_h3_image_cuda_capabilities("bf16").mode("generate")
    size = next(param for param in mode.params if param.id == "size")

    assert size.default == "1024x1024"
    assert "2048x2048" in {choice.value for choice in size.choices}
    assert all(int(side) % 32 == 0 for choice in size.choices for side in choice.value.split("x"))


def test_edit_takes_up_to_four_references_at_all_generation_sizes():
    mode = minimax_h3_image_cuda_capabilities("fp8").mode("edit")

    assert (mode.min_references, mode.max_references) == (1, 4)
    size = next(param for param in mode.params if param.id == "size")
    assert size.default == "match"
    sizes = [choice.value for choice in size.choices if choice.value != "match"]
    assert "1024x576" in sizes
    assert "2048x2048" in sizes
    assert "<Picture 1>" in mode.prompt_hint


def test_a_batch_takes_four_images_as_the_mac_build_does():
    assert minimax_h3_image_cuda_capabilities().max_batch == 4
