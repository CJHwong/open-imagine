import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l3_interface_adapters.gateways.image.cuda.qwen_image_2_1_turbo.capabilities import qwen21_cuda_capabilities


def test_the_cuda_backend_offers_generate_and_edit_and_no_borrowed_time():
    capabilities = qwen21_cuda_capabilities("nvfp4")

    assert capabilities.backend_id == "qwen_image_2_1_turbo"
    assert capabilities.badge == "nvfp4"
    assert [mode.id for mode in capabilities.modes] == ["generate", "edit"]
    assert all(mode.estimate is not None for mode in capabilities.modes)
    assert capabilities.private_operations is True


def test_the_estimate_reads_this_machine_s_measurement():
    generate = qwen21_cuda_capabilities("bf16").mode("generate").estimate
    edit = qwen21_cuda_capabilities("bf16").mode("edit").estimate
    assert generate is not None and edit is not None

    # Eight compiled steps at a quarter megapixel took 2.3 s.
    assert 8 * generate.step_cost * 0.25**generate.exponent + generate.overhead == pytest.approx(2.3, abs=0.4)
    # 22.8 s at 1.8 MP, which the edit fit reads as its fixed cost plus eight steps.
    assert 8 * edit.step_cost * 1.8**edit.exponent + edit.overhead == pytest.approx(22.8, abs=0.5)


def test_one_estimate_serves_every_badge():
    bf16 = qwen21_cuda_capabilities("bf16").mode("generate").estimate

    assert qwen21_cuda_capabilities("nvfp4").mode("generate").estimate == bf16


def test_generate_starts_from_one_picture_with_a_strength_and_a_match_size():
    mode = qwen21_cuda_capabilities("bf16").mode("generate")
    params = {param.id: param for param in mode.params}

    assert (mode.min_references, mode.max_references) == (0, 1)
    assert params["strength"].default == 0.4
    assert "match" in [choice.value for choice in params["size"].choices]
    assert params["size"].default == "512x512"
    assert mode.reference_estimate is not None and mode.reference_estimate.strength_scales_steps


def test_the_step_control_opens_on_the_turbo_schedule():
    mode = qwen21_cuda_capabilities("nvfp4").mode("generate")
    steps = next(param for param in mode.params if param.id == "steps")

    assert (steps.default, steps.minimum, steps.maximum) == (8, 8, 8)


def test_edit_takes_references_on_the_turbo_schedule():
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert (mode.min_references, mode.max_references) == (1, 10)
    steps = next(param for param in mode.params if param.id == "steps")
    guidance = next(param for param in mode.params if param.id == "cfg")
    resolution = next(param for param in mode.params if param.id == "resolution")
    assert (steps.default, guidance.default) == (8, 1.0)
    assert resolution.default == "match"


def test_edit_offers_a_marked_region_and_each_reference_on_its_own():
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert (mode.region_marking, mode.each_reference) == (True, True)


def test_edit_offers_only_the_templates_that_worked_on_this_engine():
    # PROMPT_EVALUATION.md beside the backend: on the CUDA engine no edit Look changed the
    # picture, and five of eight edit templates did not either.
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert mode.looks == ()
    assert [template.name for template in mode.templates] == [
        "Change a color or material",
        "Add text",
        "Add an object",
    ]


def test_a_run_from_a_picture_reads_its_measured_time():
    start = qwen21_cuda_capabilities("bf16").mode("generate").reference_estimate
    assert start is not None

    # Five steps at 0.59 MP, strength 0.4, took 4.38 s; two steps at 1 MP, strength 0.75, 4.35 s.
    assert 5 * start.step_cost * 0.5625**start.exponent + start.overhead == pytest.approx(4.38, abs=0.4)
    assert 2 * start.step_cost + start.overhead == pytest.approx(4.35, abs=0.5)


def test_an_edit_reads_the_former_guidance_field_as_cfg():
    # Spark Edit took `guidance` before it took `cfg`, as true CFG under the child's name.
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert mode.parse_options({"guidance": "4"})["cfg"] == 4.0


def test_a_former_guidance_below_one_reads_as_one():
    # The engine ran no true CFG at or below 1, so 0.5 then and 1.0 now make the same image.
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert mode.parse_options({"guidance": "0.5"})["cfg"] == 1.0


def test_cfg_wins_over_the_former_guidance_field():
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert mode.parse_options({"guidance": "4", "cfg": "2"})["cfg"] == 2.0


@pytest.mark.parametrize("blank", ("", "  "))
def test_a_blank_cfg_leaves_the_former_guidance_field_in_force(blank):
    # A form sends an empty field it did not fill, so a blank cfg is no cfg.
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    assert mode.parse_options({"guidance": "4", "cfg": blank})["cfg"] == 4.0


def test_a_former_guidance_that_is_not_a_number_is_refused_as_cfg():
    mode = qwen21_cuda_capabilities("bf16").mode("edit")

    with pytest.raises(InvalidJob, match="cfg must be a number"):
        mode.parse_options({"guidance": "strong"})


def test_generate_offers_every_shared_look_but_deep_focus():
    # PROMPT_EVALUATION.md beside the backend: on 2026-12-12 Deep focus left a street behind
    # the subject as soft as the bare control did. Every other option of the catalog worked.
    looks = qwen21_cuda_capabilities("bf16").mode("generate").looks
    camera = next(row for row in looks if row.name == "Camera")

    assert [name for name, _ in camera.options] == ["Close-up 85mm", "Wide 24mm", "Top-down", "Low angle", "Telephoto"]
    assert sum(len(row.options) for row in looks) == 30


def test_turbo_edit_avoids_the_reference_seed():
    caps = qwen21_cuda_capabilities("bf16")
    assert caps.mode("edit").avoid_reference_seed
    assert not caps.mode("generate").avoid_reference_seed
