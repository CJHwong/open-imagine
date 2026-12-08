from dataclasses import replace

import pytest

from studio.l3_interface_adapters.gateways.video.ltx_runtime.prompt_aids import VIDEO_LOOKS, VIDEO_TEMPLATES
from studio.l3_interface_adapters.gateways.video.shared.capabilities import (
    ltx23_mlx_capabilities,
    ltx25_mlx_capabilities,
    ltx_checkpoint_capabilities,
)


def test_the_2_5_pack_offers_generate_and_the_seven_effects():
    """The q8 port runs the 2.5 effects on its single-stage path, so Edit is offered there."""
    capabilities = ltx25_mlx_capabilities()

    assert capabilities.backend_id == "ltx_2_5"
    assert capabilities.name == "LTX-2.5"
    assert capabilities.precision == "int8"
    assert capabilities.fast_mode is True
    assert [mode.id for mode in capabilities.modes] == ["generate", "edit"]
    assert capabilities.modes[0].accepts_audio is True
    assert capabilities.modes[0].looks == VIDEO_LOOKS
    assert capabilities.templates[: len(VIDEO_TEMPLATES)] == VIDEO_TEMPLATES
    assert [template.name for template in capabilities.templates[len(VIDEO_TEMPLATES) :]] == [
        "Speak to camera",
        "Fixed composition",
        "Slow push-in",
    ]
    assert [adapter.id for adapter in capabilities.adapters] == [
        "custom",
        "layout-to-render",
        "day-to-night",
        "water-simulation",
        "clean-plate",
        "deblur",
        "decompression",
        "restore",
        "upscale-2x",
    ]
    assert [one.id for one in capabilities.adapters if one.doubles_output] == ["upscale-2x"]


def test_custom_edit_uses_no_lora_or_preset_prompt_and_keeps_the_clip_geometry():
    custom = ltx25_mlx_capabilities().adapters_for("edit")[0]

    assert custom.id == "custom"
    assert custom.label == "Custom"
    assert custom.file == custom.prompt == custom.card == ""
    assert (custom.width, custom.height, custom.num_frames) == (0, 0, 0)
    assert "No LoRA" in custom.hint
    assert custom.min_strength == custom.strength == custom.max_strength == 1.0


def test_every_effect_renders_inside_the_model_s_bounds():
    """An effect's card size is the run's size, and the form cannot offer a pair past the
    model's largest side. Clean plate at 1024 x 576 and water at 1280 x 704 both sit inside."""
    capabilities = ltx25_mlx_capabilities()

    for adapter in capabilities.adapters:
        if not adapter.width or not adapter.height:
            continue
        assert capabilities.min_dimension <= adapter.width <= capabilities.max_dimension
        assert capabilities.min_dimension <= adapter.height <= capabilities.max_dimension
        assert adapter.width % 32 == 0 and adapter.height % 32 == 0


def test_the_2_3_pack_offers_generate_only():
    capabilities = ltx23_mlx_capabilities()

    assert capabilities.backend_id == "ltx_2_3"
    assert capabilities.name == "LTX-2.3"
    assert capabilities.fast_mode is False
    assert [mode.id for mode in capabilities.modes] == ["generate"]
    assert capabilities.adapters == ()
    assert capabilities.templates == VIDEO_TEMPLATES


@pytest.mark.parametrize(
    ("family", "base_record"), [("ltx25", ltx25_mlx_capabilities), ("ltx23", ltx23_mlx_capabilities)]
)
def test_a_plugin_pack_takes_the_base_frame_and_offers_no_prompt_aids_or_fast_mode(family, base_record):
    """The Looks, the templates and Fast mode were tried on the base packs, so a pack offers none."""
    pack = ltx_checkpoint_capabilities("example_pack", "Example pack", family)
    base = base_record()

    assert (pack.backend_id, pack.name, pack.precision) == ("example_pack", "Example pack", "int8")
    assert pack.description.startswith(f"An {base.name} pack")
    assert (pack.shapes, pack.max_frames, pack.frame_rate) == (base.shapes, base.max_frames, base.frame_rate)
    assert pack.fast_mode is False
    assert pack.templates == () and pack.modes[0].looks == ()
    assert [mode.id for mode in pack.modes] == ["generate"]
    assert pack.modes[0].accepts_audio is False and pack.adapters == ()


def test_a_plugin_pack_offers_edit_audio_and_fast_mode_only_when_it_asks():
    pack = ltx_checkpoint_capabilities(
        "example_pack",
        "Example pack",
        "ltx25",
        description="A pack.",
        precision="int4",
        edit=True,
        audio=True,
        fast_mode=True,
    )

    assert (pack.description, pack.precision, pack.fast_mode) == ("A pack.", "int4", True)
    assert [mode.id for mode in pack.modes] == ["generate", "edit"]
    assert pack.modes[0].accepts_audio is True
    # The same effects; only LTX-2.5 on MLX carries Layout's own measured time fit.
    assert pack.adapters == tuple(replace(adapter, seconds=None) for adapter in ltx25_mlx_capabilities().adapters)


@pytest.mark.parametrize(
    ("family", "options", "message"),
    [
        ("ltx2", {}, "ltx25 or ltx23"),
        ("ltx23", {"edit": True}, "only an ltx25 pack can offer Edit"),
        ("ltx23", {"fast_mode": True}, "only an ltx25 pack can offer Fast mode"),
    ],
)
def test_a_plugin_pack_with_a_family_it_cannot_have_is_refused(family, options, message):
    with pytest.raises(ValueError, match=message):
        ltx_checkpoint_capabilities("example_pack", "Example pack", family, **options)


def test_new_camera_templates_keep_the_measured_scene_and_motion():
    from studio.l1_entities.capabilities import TEMPLATE_BLANK

    templates = {template.name: template for template in ltx25_mlx_capabilities().templates}
    values = {
        "Subject": "A blue ceramic teapot",
        "surface": "a wooden table",
        "Foreground object": "A red cup",
        "background object": "a green plant",
        "subject name": "the teapot",
        "light": "Soft daylight enters through a window",
        "sound": "quiet room tone",
    }
    scene = (
        "A blue ceramic teapot rests on a wooden table. A red cup stands closer to the camera, "
        "and a green plant stands behind the teapot. Soft daylight enters through a window. "
    )
    endings = {
        "Fixed composition": "The camera stays fixed, holding the same composition. ",
        "Slow push-in": "The camera slowly moves toward the teapot, ending in a closer view while the teapot stays still. ",
    }
    for name, ending in endings.items():
        prompt = TEMPLATE_BLANK.sub(lambda match: values[match[1]], templates[name].text)
        assert prompt == scene + ending + "One continuous shot with quiet room tone."


def test_speech_template_keeps_the_measured_dialogue_and_single_speaker():
    from studio.l1_entities.capabilities import TEMPLATE_BLANK

    template = next(item for item in ltx25_mlx_capabilities().templates if item.name == "Speak to camera")
    values = {
        "speaker": "a woman in a blue shirt",
        "background": "a plain gray wall",
        "light": "Soft window light illuminates her face",
        "Subject pronoun": "She",
        "Possessive pronoun": "Her",
        "language": "English",
        "dialogue": "Please bring my blue bag.",
        "sound": "quiet room tone",
    }
    prompt = TEMPLATE_BLANK.sub(lambda match: values[match[1]], template.text)
    assert prompt == (
        "A front-facing medium close-up shows a woman in a blue shirt against a plain gray wall. "
        "Soft window light illuminates her face. She looks into the lens and clearly says in English, "
        '"Please bring my blue bag." Her lips and jaw move naturally with each word. '
        "The camera stays fixed throughout the continuous shot. Her voice is clear over quiet room tone."
    )


@pytest.mark.parametrize("build", [ltx25_mlx_capabilities, ltx23_mlx_capabilities])
def test_every_size_keeps_its_named_ratio_on_the_64_pixel_grid(build):
    capabilities = build()

    assert capabilities.dimension_step == 64
    for shape in capabilities.shapes:
        assert shape.width % 64 == 0 and shape.height % 64 == 0
        assert capabilities.min_dimension <= shape.width <= capabilities.max_dimension
        assert capabilities.min_dimension <= shape.height <= capabilities.max_dimension
        # The ladder is the model's own: 640 x 384 is the wide shape at five to three, and
        # 1280 x 704 sits 2.3 percent off 16:9 because 704 is the tallest 64 pixel side under
        # the model's 720. The 1080 class is 1920 x 1088, which is 0.7 percent off. The form
        # prints the pixels it will use under the field.


@pytest.mark.parametrize("build", [ltx25_mlx_capabilities, ltx23_mlx_capabilities])
def test_the_frame_controls_sit_on_the_port_s_grid(build):
    capabilities = build()

    assert capabilities.min_frames % capabilities.frame_step == 1
    assert capabilities.max_frames % capabilities.frame_step == 1
    for frames in capabilities.duration_presets:
        assert (frames - 1) % capabilities.frame_step == 0
        assert capabilities.min_frames <= frames <= capabilities.max_frames
    assert capabilities.default_frames in capabilities.duration_presets


def test_every_pack_carries_the_time_of_a_clip_for_its_family_and_precision():
    ltx25 = ltx25_mlx_capabilities()
    ltx23 = ltx23_mlx_capabilities()
    small = ltx_checkpoint_capabilities("small", "Small", "ltx23", precision="int4")

    assert ltx25.estimate is not None and ltx23.estimate is not None and small.estimate is not None
    # 2.3 samples a keyframe on its guided path; 2.5 keeps the distilled one.
    assert ltx23.estimate.guided_with_references is True
    assert ltx25.estimate.guided_with_references is False
    # The 4-bit weights are the measured base, and 8-bit weights run a little slower.
    assert small.estimate.pack_factor == 1.0
    assert ltx23.estimate.pack_factor > 1.0
    assert ltx25.estimate.excludes == ("weight download", "queue wait")


def test_only_the_upscaler_sits_off_the_edit_fit():
    factors = {adapter.id: adapter.cost_factor for adapter in ltx25_mlx_capabilities().adapters}

    assert factors.pop("upscale-2x") == pytest.approx(0.62)
    assert set(factors.values()) == {1.0}


@pytest.mark.parametrize(
    ("shape", "measured"),
    (
        # Held out of the fit, 2026-12-07, office M5 Pro, a Layout edit in a fresh studio.
        ((768, 448, 97), (130.9, 136.8)),
        ((768, 448, 49), (70.0, 71.6)),
    ),
)
def test_layout_takes_its_own_time_fit_on_the_mac(shape, measured):
    from studio.l1_entities.video_estimate import estimate_clip

    capabilities = ltx25_mlx_capabilities()
    layout = next(adapter for adapter in capabilities.adapters if adapter.id == "layout-to-render")

    clip = estimate_clip(capabilities.estimate, *shape, adapter=layout)

    assert clip.total_seconds is not None and abs(clip.total_seconds - sum(measured) / 2) <= 10
    # The fixed part is the fit's own overhead, not the edit fit's 72 s of loads.
    assert clip.setup_seconds == 20
    assert [adapter.id for adapter in capabilities.adapters if adapter.seconds] == ["layout-to-render"]


@pytest.mark.parametrize(
    ("shape", "measured"),
    (
        # The fitted runs, 2026-12-07, office M5 Pro.
        ((512, 320, 49), (42.8, 41.5, 40.3)),
        ((768, 448, 49), (79.9, 76.5, 71.8, 72.0, 77.1)),
        ((1280, 704, 49), (202.2, 200.5)),
    ),
)
def test_the_layout_fit_holds_its_measured_runs_before_rounding(shape, measured):
    from studio.l1_entities.video_estimate import tokens

    seconds = next(adapter.seconds for adapter in ltx25_mlx_capabilities().adapters if adapter.id == "layout-to-render")
    assert seconds is not None
    overhead, step_cost, exponent = seconds

    assert abs(overhead + step_cost * tokens(*shape) ** exponent - sum(measured) / len(measured)) <= 5


def test_a_checkpoint_pack_keeps_the_edit_fit_for_layout():
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx_checkpoint_capabilities

    pack = ltx_checkpoint_capabilities("pack", "Pack", "ltx25", edit=True)

    assert pack.adapters and all(adapter.seconds is None for adapter in pack.adapters)


@pytest.mark.parametrize(
    ("shape", "audio", "measured"),
    (
        # Held out of the fit, 2026-12-07, office M5 Pro, q8, a plain Generate in a fresh studio.
        ((768, 768, 49), False, 58.9),
        ((1920, 1088, 49), False, 244.4),
        # The audio track, measured on the same tree and the same day.
        ((768, 768, 97), True, 579.3),
    ),
)
def test_the_2_5_generate_on_the_mac_reads_its_measured_runs(shape, audio, measured):
    from studio.l1_entities.video_estimate import estimate_clip

    clip = estimate_clip(ltx25_mlx_capabilities().estimate, *shape, audio=audio, enhance=False)

    assert clip.total_seconds is not None and abs(clip.total_seconds - measured) <= 0.1 * measured


@pytest.mark.parametrize(
    ("shape", "measured"),
    (
        # The fitted runs, 2026-12-07, office M5 Pro, q8, the prompt pass off.
        ((384, 384, 25), (17.5, 17.9)),
        ((768, 448, 49), (38.1,)),
        ((768, 768, 97), (105.4,)),
        ((768, 768, 121), (132.3,)),
        ((1280, 704, 97), (184.0, 187.6)),
    ),
)
def test_the_2_5_generate_fit_holds_its_runs_before_rounding(shape, measured):
    from studio.l1_entities.video_estimate import run_seconds

    estimate = ltx25_mlx_capabilities().estimate
    assert estimate is not None
    seconds = estimate.fixed_seconds - estimate.enhance_seconds
    seconds += estimate.scale * estimate.pack_factor * run_seconds(estimate, *shape)

    assert abs(seconds - sum(measured) / len(measured)) <= 10


def test_no_edit_figure_moves_with_the_2_5_generate_fit():
    from studio.l1_entities.video_estimate import estimate_clip
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import video_estimate

    capabilities = ltx25_mlx_capabilities()
    before = video_estimate("ltx25", "int8")
    after = capabilities.estimate
    figures = 0
    for adapter in capabilities.adapters:
        if adapter.seconds is not None:
            continue
        for shape in capabilities.shapes:
            for frames in (capabilities.min_frames, capabilities.default_frames, capabilities.max_frames):
                for loras in (0, 1):
                    old = estimate_clip(before, shape.width, shape.height, frames, loras=loras, adapter=adapter)
                    new = estimate_clip(after, shape.width, shape.height, frames, loras=loras, adapter=adapter)
                    assert (new.setup_seconds, new.total_seconds) == (old.setup_seconds, old.total_seconds)
                    figures += 1
    assert figures > 100


def test_only_the_2_5_backend_takes_the_mac_generate_fit():
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.capabilities import ltx25_cuda_capabilities
    from studio.l3_interface_adapters.gateways.video.shared.capabilities import video_estimate

    ltx25 = ltx25_mlx_capabilities().estimate
    assert ltx25 is not None
    assert (ltx25.scale, ltx25.fixed_seconds, ltx25.guided_factor) == (0.8143, 23.0, 5.5)
    assert ltx23_mlx_capabilities().estimate == video_estimate("ltx23", "int8")
    pack = ltx_checkpoint_capabilities("pack", "Pack", "ltx25", edit=True).estimate
    assert pack == video_estimate("ltx25", "int8")
    # The old fit, which these packs and 2.3 keep until a run of their own moves it.
    assert pack is not None and (pack.scale, pack.fixed_seconds, pack.guided_factor) == (1.46, 87.0, 2.5)
    cuda = ltx25_cuda_capabilities().estimate
    assert cuda is not None and cuda.guided_factor == 2.5
    assert cuda.edit_setup_seconds is None
