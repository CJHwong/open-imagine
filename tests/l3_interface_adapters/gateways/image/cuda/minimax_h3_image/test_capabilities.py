import pytest

from studio.l1_entities.image_estimate import estimate_image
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


# DGX Spark, 2026-12-07, warm, the mean of two runs where two ran: (size, reference sides,
# fp8 seconds, mixed seconds, held out of the fit).
MEASURED = (
    ("1024x576", (), 2.69, 3.90, False),
    ("1024x1024", (), 4.50, 6.12, False),
    ("1152x864", (), 4.02, 6.25, False),
    ("864x1536", (), 5.21, 7.85, True),
    ("1536x864", (), 5.30, 7.70, True),
    ("2048x2048", (), 21.20, 21.97, False),
    ("2560x1440", (), 16.68, 18.15, False),
    ("match", ((1024, 1024),), 15.42, 18.36, False),
    ("1024x1024", ((1024, 1024),) * 2, 36.47, 31.13, True),
    ("match", ((1024, 1024),) * 4, 77.23, 60.51, False),
    ("1024x1024", ((2048, 2048),), 51.27, 40.34, False),
    ("1024x576", ((2048, 2048),), 44.62, 36.65, False),
    ("match", ((1536, 864),), 33.32, 28.83, True),
    ("match", ((2048, 2048),), 76.36, 58.43, False),
    ("match", ((2048, 2048),) * 4, 249.50, 202.85, False),
)


@pytest.mark.parametrize(("badge", "column"), [("fp8", 2), ("fp8-encoder", 3)])
def test_estimates_follow_the_output_and_every_reference_pixel(badge, column):
    capabilities = minimax_h3_image_cuda_capabilities("h3", badge=badge)
    errors = {}
    for row in MEASURED:
        size, references, measured = row[0], row[1], row[column]
        mode = capabilities.mode("edit" if references else "generate")
        figure = estimate_image(mode, mode.parse_options({"size": size}), references, 1).total_seconds
        errors[size, len(references), references[:1]] = (figure - measured) / measured
    # Generates read within 10%. An edit reads within 22%: the worst is the long 1536 x 864
    # reference, 21% low on fp8, which no fit row covers.
    assert all(abs(error) <= 0.10 for (_, count, _), error in errors.items() if not count)
    assert all(abs(error) <= 0.22 for error in errors.values())


def test_nvfp4_keeps_its_measured_fit():
    measurements = ((19.36, 21.15, 34.30), (29.51, 31.26, 44.29), 64.79)
    generate_times, edit_times, four_references = measurements
    capabilities = minimax_h3_image_cuda_capabilities("h3", badge="nvfp4")
    generate = capabilities.mode("generate").estimate
    edit = capabilities.mode("edit").estimate
    assert generate is not None and edit is not None
    for pixels, generate_time, edit_time in zip(
        (0.589824, 1.048576, 4.194304), generate_times, edit_times, strict=True
    ):
        assert generate.overhead + 6 * generate.step_cost * pixels**generate.exponent == pytest.approx(
            generate_time, rel=0.04
        )
        assert edit.overhead + 6 * edit.step_cost * pixels**edit.exponent == pytest.approx(edit_time, rel=0.04)
    four = edit.overhead + 6 * edit.step_cost * 1.048576**edit.exponent * (1 + 3 * edit.per_reference)
    assert four == pytest.approx(four_references, rel=0.04)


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


def picked(rows):
    return {row.name: [name for name, _ in row.options] for row in rows}


def test_generate_offers_the_aids_that_worked_on_this_engine():
    # PROMPT_EVALUATION.md beside the backend. Color is out: Warm and Cool turned the photo
    # into an illustration. Only an option this engine ran and that worked is offered:
    # Ektachrome drew a slide mount with the film name lettered on it, so Film keeps two.
    mode = minimax_h3_image_cuda_capabilities().mode("generate")

    assert picked(mode.looks) == {
        "Medium": ["Watercolor", "3D render", "Skeleton"],
        "Film": ["Portra 400", "Black and white"],
        "Light": ["Golden hour", "Studio", "Night with neon"],
        "Camera": ["Close-up 85mm", "Wide 24mm"],
        "Room for text": ["Left"],
        "Realism": ["Real person"],
        "Portrait": ["Over the shoulder", "Candid glance"],
    }
    assert [template.name for template in mode.templates] == [
        "Portrait photo",
        "Product shot",
        "Landscape",
        "Poster with text",
        "Illustration",
        "Deadpan absurdity",
        "Banner",
    ]


def test_edit_offers_the_aids_that_worked_on_this_engine():
    # Only an option this engine ran and that worked is offered. Telephoto kept the source
    # framing. Retouch is out: its sentence names a marked area, and this model takes no mask.
    mode = minimax_h3_image_cuda_capabilities().mode("edit")

    assert picked(mode.looks) == {
        "Exposure": ["Brighter", "Darker"],
        "White balance": ["Cooler", "Warmer"],
        "Grade": ["Teal and orange", "Muted filmic"],
        "Lens": ["Shallow depth"],
        "Finish": ["Film grain", "Vignette", "Halation"],
    }
    assert [template.name for template in mode.templates] == [
        "Replace the background",
        "Add text",
        "Add an object",
        "Turn into a skeleton",
        "Turn into a pose figure",
    ]
