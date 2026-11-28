"""What Viggle Turbo may offer the page, and what it may not.

The distillation fixes two things: no classifier-free guidance was trained, and
the schedule has six sigma nodes and no others. Both are asserted here, because
both are invisible at runtime until a run comes back wrong.
"""

from studio.l3_interface_adapters.gateways.image.mlx.viggle_turbo.capabilities import viggle_turbo_capabilities


def capabilities(badge="bf16"):
    return viggle_turbo_capabilities(badge)


def params(mode_id):
    return {param.id for param in capabilities().mode(mode_id).params}


def test_the_backend_names_itself_in_full():
    """Named after the model it is, not after the publisher alone: this is
    Qwen-Image-2.1 with Viggle's adapter, and the row says so."""
    assert capabilities().name == "Qwen-Image-2.1-viggle-turbo"
    assert capabilities().backend_id == "viggle_turbo"


def test_the_picker_line_says_what_it_is():
    """The picker draws this under the name, so a reader knows what the model is
    before switching to it. The name already carries the lineage, so the line does
    not repeat it."""
    assert (
        capabilities().description
        == "A six-step distill, about five times faster than the full model and best near 1 MP. Runs on MLX."
    )


def test_six_steps_is_the_only_step_count_offered():
    """mflux's ViggleTurboScheduler raises on any other count before the model
    loads, so a free field here would offer a control whose every other value is
    refused. Both bounds are the same number on purpose."""
    steps = next(param for param in capabilities().mode("generate").params if param.id == "steps")
    assert (steps.default, steps.minimum, steps.maximum) == (6, 6, 6)
    assert params("edit") == {"resolution", "steps"}


def test_the_modes_that_need_guidance_are_not_offered():
    """The student was distilled without CFG, so there is no guidance, no negative
    prompt and no scale to set."""
    for mode_id in ("generate", "edit"):
        assert not params(mode_id) & {"guidance", "negative", "cfg"}


def test_generate_takes_one_reference_and_edit_takes_ten():
    assert capabilities().mode("generate").max_references == 1
    edit = capabilities().mode("edit")
    assert (edit.min_references, edit.max_references) == (1, 10)


def test_the_looks_and_templates_the_sample_passed_are_offered():
    """Every row and template below ran on this model's own schedule and did what its
    sentence says. An option chosen on the 40-step base is not evidence on a distilled
    one, so nothing untested is offered beside them: the count is the number of options
    the sample kept, and the one it ran and dropped is named to prove the cut is real.
    PROMPTS.md holds the sample. Region marking stays out, because the tool's wording
    and brush were tested on the base and not on this schedule."""
    generate = capabilities().mode("generate")
    assert [row.name for row in generate.looks] == [
        "Medium",
        "Film",
        "Color",
        "Light",
        "Camera",
        "Room for text",
        "Realism",
        "Portrait",
    ]
    kept = [option[0] for row in generate.looks for option in row.options]
    assert len(kept) == 30 and "Deep focus" not in kept
    assert [template.name for template in generate.templates] == [
        "Portrait photo",
        "Product shot",
        "Landscape",
        "Poster with text",
        "Illustration",
        "Deadpan absurdity",
        "Banner",
    ]
    edit = capabilities().mode("edit")
    assert [template.name for template in edit.templates] == [
        "Change a color or material",
        "Replace the background",
        "Add text",
        "Alternate reality",
        "Add an object",
        "Turn into a skeleton",
        "Turn into a pose figure",
        "Mark a region",
    ]
    # The mark is offered on edit, which is where the tool lives, and not on generate.
    assert generate.region_marking is False and edit.region_marking is True


def test_the_edit_rows_are_offered_in_full_because_this_sample_kept_them():
    """A distilled six-step schedule reads these sentences the way the forty-step base does:
    15 options were sampled on 2026-10-10 and all 15 landed, so the edit form offers the
    shared catalog itself and nothing is cut. The count is therefore the whole catalog, and
    the rows are in its order. PROMPTS.md holds the table and the mark's own limit."""
    edit = capabilities().mode("edit")
    assert [row.name for row in edit.looks] == [
        "Exposure", "White balance", "Grade", "Lens", "Finish", "Retouch",
    ]  # fmt: skip
    assert sum(len(row.options) for row in edit.looks) == 15


def test_every_mode_carries_an_estimate_and_a_badge():
    for mode_id in ("generate", "edit"):
        assert capabilities().mode(mode_id).estimate is not None
    assert capabilities("int8").badge == "int8"


def test_an_edit_carries_the_area_budget_and_its_cap():
    """The edit engine sizes from an area, so "match" follows the reference and the
    cap bounds what a large screenshot can ask for."""
    resolution = next(param for param in capabilities().mode("edit").params if param.id == "resolution")
    values = [choice.value for choice in resolution.choices]
    assert resolution.default == "match" and "1024" in values
    assert capabilities().mode("edit").estimate.match_cap is not None


def test_the_generate_estimate_predicts_the_tiers_it_was_measured_at():
    """Bind the constant to the runs the comment above it records.

    Nothing did, and the cost is on the record: the estimate is a module-level name,
    so a second assignment to it wins without a word, and for one day the page showed
    the pair that reads the middle tier about three times slow. The runs and the
    spread are in the comment and in PROMPTS.md.
    """
    estimate = capabilities().mode("generate").estimate
    measured = ((0.26, 5.5), (0.59, 10.1), (1.05, 23.7))
    for megapixels, seconds in measured:
        predicted = estimate.overhead + 6 * estimate.step_cost * megapixels**estimate.exponent
        assert 0.75 * seconds <= predicted <= 1.25 * seconds, (megapixels, predicted, seconds)


def test_only_the_edit_mode_edits_each_reference_on_its_own():
    """Several references mean one picture in generate, where they are the scene, and they can
    mean one result each in edit, which is the batch the page offers. The page draws that choice
    only where a mode declares it, so the declaration is what this pins."""
    assert capabilities().mode("generate").each_reference is False
    assert capabilities().mode("edit").each_reference is True
