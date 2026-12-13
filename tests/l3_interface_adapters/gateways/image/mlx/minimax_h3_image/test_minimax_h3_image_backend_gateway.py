import io
import shutil
from pathlib import Path

import pytest
from PIL import Image

from studio.l1_entities.errors import StudioError
from studio.l1_entities.image_estimate import estimate_image
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image import (
    minimax_h3_image_backend_gateway as h3_image_module,
)
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.capabilities import (
    EDIT_SIZES,
    SIZES,
    minimax_h3_image_capabilities,
)
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.minimax_h3_image_backend_gateway import (
    WEIGHT_FILES,
    MinimaxH3ImageBackendGateway,
    engine_failure,
    image_size,
    reference_png,
    uv_launcher,
)
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.minimax_h3_image_child import read_frame
from studio.plugins.image import Cancelled, ImageJob, InvalidJob, ReferenceImage

CAPABILITIES = minimax_h3_image_capabilities()


def png(size=(64, 48)):
    data = io.BytesIO()
    Image.new("RGB", size, "blue").save(data, format="PNG")
    return data.getvalue()


def job(mode="generate", size="1024x1024", references=()):
    return ImageJob(mode, "A sign that reads OPEN", 7, {"size": size, "steps": 6}, references)


def weights(tmp_path):
    for name in WEIGHT_FILES:
        path = tmp_path / "models" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"weights")
    return tmp_path / "models"


def gateway(runner, tmp_path):
    return MinimaxH3ImageBackendGateway(str(weights(tmp_path)), runner)


def stage_of(command):
    return command[4]


def answer(kwargs, data):
    """What a stage child writes to stdout, in the pieces a pipe read can split it into."""
    kwargs["consume_output"](data[:7])
    kwargs["consume_output"](data[7:])


def test_capabilities_are_the_declared_ones(tmp_path):
    assert gateway(None, tmp_path).capabilities() == CAPABILITIES


def test_declared_native_controls():
    for mode in CAPABILITIES.modes:
        assert {p.id for p in mode.params} == {"size", "steps"}
        steps = next(p for p in mode.params if p.id == "steps")
        assert (steps.default, steps.minimum, steps.maximum) == (6, 6, 6)
        assert mode.looks and mode.templates and not mode.loras
    generate, edit = CAPABILITIES.mode("generate"), CAPABILITIES.mode("edit")
    assert (generate.min_references, generate.max_references) == (0, 0)
    assert (edit.min_references, edit.max_references) == (1, 4)
    assert generate.params[0].default == "1024x1024" and edit.params[0].default == "match"


def test_every_size_is_on_the_engine_grid():
    for _, width, height in SIZES:
        assert width % 32 == height % 32 == 0
        assert min(width, height) >= 256 and max(width, height) <= 4096


def test_edit_offers_every_generate_size():
    values = [choice.value for choice in CAPABILITIES.mode("edit").params[0].choices]
    assert values == [f"{width}x{height}" for _, width, height in SIZES] + ["match"]
    assert EDIT_SIZES == SIZES


@pytest.mark.parametrize(
    "reference,expected",
    [
        ((1024, 1024), (1024, 1024)),
        ((1600, 900), (1600, 896)),
        ((900, 1600), (896, 1600)),
        ((1024, 256), (1024, 256)),
    ],
)
def test_match_uses_the_nearest_supported_canvas(reference, expected):
    references = (ReferenceImage(b"", *reference), ReferenceImage(b"", 512, 4096))
    assert image_size(job("edit", "match", references)) == expected


@pytest.mark.parametrize("dimensions", [(2049, 2049), (4097, 2048), (31, 32), (255, 256), (1041, 3989)])
def test_match_refuses_unmeasured_output_size(dimensions):
    with pytest.raises(InvalidJob, match="Match"):
        image_size(job("edit", "match", (ReferenceImage(b"", *dimensions),)))


def test_match_restores_exact_output_dimensions_after_grid_generation(tmp_path):
    reference = ReferenceImage(png((1030, 575)), 1030, 575)
    sizes = []

    def run(command, **kwargs):
        request, _ = read_frame(kwargs["input_bytes"])
        if stage_of(command) == "vae":
            sizes.append((request["width"], request["height"]))
        answer(kwargs, png((request["width"], request["height"])))

    result = gateway(run, tmp_path).run(job("edit", "match", (reference,)), lambda *args: None, lambda: False)
    assert sizes == [(1024, 576)]
    assert (result.width, result.height) == (1030, 575)
    with Image.open(io.BytesIO(result.png)) as image:
        assert image.size == (1030, 575)


def test_match_keeps_grid_aligned_output_without_resizing(tmp_path):
    reference = ReferenceImage(png((256, 256)), 256, 256)
    output = png((256, 256))

    def run(command, **kwargs):
        answer(kwargs, output)

    result = gateway(run, tmp_path).run(job("edit", "match", (reference,)), lambda *args: None, lambda: False)
    assert (result.width, result.height) == (256, 256)
    assert result.png == output


@pytest.mark.parametrize("dimensions", [(4100, 1000), (1000, 4100)])
def test_match_refuses_a_reference_past_four_to_one(dimensions):
    with pytest.raises(InvalidJob, match="4:1"):
        image_size(job("edit", "match", (ReferenceImage(b"", *dimensions),)))


@pytest.mark.parametrize("dimensions", [(410, 100), (100, 410)])
def test_a_reference_longer_than_the_measured_shapes_does_not_launch(dimensions, tmp_path):
    reference = ReferenceImage(png(), *dimensions)
    with pytest.raises(InvalidJob, match="too narrow"):
        gateway(lambda *args, **kwargs: pytest.fail("launched"), tmp_path).run(
            job("edit", "2048x2048", (reference,)), lambda *args: None, lambda: False
        )


@pytest.mark.parametrize(
    "mode,count,stages",
    [("generate", 0, ["text", "dit", "vae"]), ("edit", 2, ["text", "references", "dit", "vae"])],
)
def test_each_stage_runs_as_its_own_child_and_hands_its_output_to_the_next(mode, count, stages, tmp_path):
    ran, frames = [], {}
    refs = tuple(ReferenceImage(png(), 64, 48) for _ in range(count))
    pictures = {f"reference-{index}": png() for index in range(count)}
    outputs = {"text": b"embedding bytes", "references": b"latents of the references", "dit": b"latent bytes"}

    def run(command, **kwargs):
        uv, run_flag, script, child, stage = command
        frames[stage] = read_frame(kwargs["input_bytes"])
        ran.append(stage)
        assert [run_flag, script] == ["run", "--script"] and Path(uv).name == "uv"
        assert Path(child).name == "minimax_h3_image_child.py"
        # The launcher is absolute, and no stage needs a binary from PATH.
        assert kwargs["environment"] == {"HF_HUB_OFFLINE": "1"}
        assert not kwargs["cancelled"]()
        kwargs["consume"]("loading\n")
        if stage == "dit":
            # Subprocess reads can split in the middle of a JSON event.
            for part in [
                "\nH3_IMAGE_EV",
                'ENT {"type":"step",',
                '"step":1}\n',
                'H3_IMAGE_EVENT {"type":"step","step":6}\n',
            ]:
                kwargs["consume"](part)
        kwargs["consume"]('H3_IMAGE_EVENT {"type":"result","stage":"x"}\n')
        answer(kwargs, outputs.get(stage) or png((2048, 2048)))

    progress = []
    model = gateway(run, tmp_path)
    result = model.run(job(mode, "2048x2048", refs), lambda *args: progress.append(args), lambda: False)
    assert ran == stages
    assert (result.width, result.height, result.seed, result.steps) == (2048, 2048, 7, 6)
    request = frames["text"][0]
    assert all(frames[stage][0] == request for stage in stages)
    assert set(request) == {"prompt", "models", "width", "height", "seed", "backend", "dit_mode"}
    assert request["prompt"] == "A sign that reads OPEN" and request["seed"] == 7
    assert (request["width"], request["height"]) == (2048, 2048)
    assert request["models"] == str(tmp_path / "models")
    assert (request["backend"], request["dit_mode"]) == ("auto", "auto")
    # Each stage gets what it reads and no more: the pictures, or the earlier stages' output.
    assert frames["text"][1] == pictures
    held = {"embedding": b"embedding bytes"}
    if count:
        assert frames["references"][1] == pictures
        held["references"] = b"latents of the references"
    assert frames["dit"][1] == held
    assert frames["vae"][1] == {"latent": b"latent bytes"}
    assert progress == [(0, 6), (1, 6), (6, 6)]


def test_a_run_writes_no_file(tmp_path, monkeypatch):
    """A private caller's prompt, references and result must not reach the disk as plaintext.
    Every scratch file of this process would land in the temp folder, so the run gets its own."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    model = gateway(lambda command, **kwargs: answer(kwargs, png((256, 256))), tmp_path)
    before = sorted(path for path in tmp_path.rglob("*"))

    result = model.run(
        job("edit", "match", (ReferenceImage(png((256, 256)), 256, 256),)), lambda *a: None, lambda: False
    )

    assert result.png == png((256, 256))
    assert sorted(path for path in tmp_path.rglob("*")) == before and not list(scratch.iterdir())


def test_every_stage_child_runs_under_the_uv_that_runs_the_studio(monkeypatch, tmp_path):
    """The engine lives in the child's PEP 723 environment, not in the studio's. Every stage
    starts the parent uv by its absolute path, so the child gets the same uv version."""
    monkeypatch.setenv("UV", "/parent/bin/uv")
    commands = []

    def run(command, **kwargs):
        commands.append(command[:4])
        answer(kwargs, png((1024, 1024)))

    gateway(run, tmp_path).run(job(), lambda *args: None, lambda: False)

    assert len(commands) == 3
    assert all(head[:3] == ["/parent/bin/uv", "run", "--script"] for head in commands)
    assert all(Path(head[3]).name == "minimax_h3_image_child.py" for head in commands)


def test_the_launcher_falls_back_to_uv_on_path(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: "/elsewhere/bin/uv")

    assert uv_launcher() == "/elsewhere/bin/uv"


def test_a_missing_uv_gives_setup_instruction(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)

    with pytest.raises(InvalidJob, match=r"needs uv on PATH.*set-up-models"):
        uv_launcher()


def test_the_prompt_stays_out_of_the_command_line(tmp_path):
    """A command line shows in the process list, so the prompt travels on stdin only."""
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        assert read_frame(kwargs["input_bytes"])[0]["prompt"] == "A sign that reads OPEN"
        answer(kwargs, png((1024, 1024)))

    gateway(run, tmp_path).run(job(), lambda *args: None, lambda: False)
    assert len(commands) == 3 and not any("OPEN" in part for command in commands for part in command)


def test_a_reference_reaches_the_engine_at_the_measured_pixel_count_at_most(tmp_path):
    """The engine reads the short side at up to 2048 pixels, so a 3:1 photo of 36 MP would be
    read at 6144 x 2048. Sent at 4 MP it is read at 3552 x 1184, inside the measured cost."""
    sent = []

    def run(command, **kwargs):
        if stage_of(command) == "text":
            for picture in read_frame(kwargs["input_bytes"])[1].values():
                with Image.open(io.BytesIO(picture)) as image:
                    sent.append(image.size)
        answer(kwargs, png((2048, 2048)))

    small = png((640, 480))
    references = (ReferenceImage(png((6000, 2000)), 6000, 2000), ReferenceImage(small, 640, 480))
    gateway(run, tmp_path).run(job("edit", "2048x2048", references), lambda *args: None, lambda: False)

    assert sent == [(3547, 1182), (640, 480)]
    assert sent[0][0] * sent[0][1] <= 2048 * 2048
    # A reference under the measured pixel count keeps its size, and still reaches the engine
    # as RGB, the one pixel format it reads.
    with Image.open(io.BytesIO(reference_png(references[1]))) as image:
        assert (image.mode, image.size) == ("RGB", (640, 480))


@pytest.mark.parametrize("mode", ["RGBA", "L", "P"])
def test_a_reference_of_any_pixel_format_reaches_the_engine_as_rgb(mode):
    """The engine reads one pixel format. A reference of any mode is decoded and written as
    RGB, whether or not it needed a downscale."""
    data = io.BytesIO()
    Image.new(mode, (320, 240), "blue").save(data, format="PNG")

    sent = reference_png(ReferenceImage(data.getvalue(), 320, 240))

    with Image.open(io.BytesIO(sent)) as image:
        assert (image.mode, image.size) == ("RGB", (320, 240))


@pytest.mark.parametrize("line", ["H3_IMAGE_EVENT {bad", 'H3_IMAGE_EVENT {"step": 2}', "H3_IMAGE_EVENT 7"])
def test_a_progress_line_that_does_not_parse_is_skipped(line, tmp_path):
    steps = []

    def run(command, **kwargs):
        kwargs["consume"](line + '\nH3_IMAGE_EVENT {"type": "step", "step": 3}\nH3_IMAGE_EVENT {"type": "note"}\n')
        answer(kwargs, png((1024, 1024)))

    gateway(run, tmp_path).run(job(), lambda step, total: steps.append(step), lambda: False)

    assert steps == [0, 3, 3, 3]


def test_a_failed_child_ends_the_run_at_its_stage(tmp_path):
    stages = []

    def run(command, **kwargs):
        stages.append(stage_of(command))
        raise StudioError("MiniMax H3-Image engine exited 1: boom")

    with pytest.raises(StudioError):
        gateway(run, tmp_path).run(
            job("edit", "match", (ReferenceImage(png((256, 256)), 256, 256),)), lambda *args: None, lambda: False
        )
    assert stages == ["text"]


def test_cancel_after_the_last_stage_returns_no_image(tmp_path):
    stages = []

    def run(command, **kwargs):
        stages.append(stage_of(command))
        answer(kwargs, png((1024, 1024)))

    with pytest.raises(Cancelled):
        gateway(run, tmp_path).run(job(), lambda *args: None, lambda: len(stages) == 3)
    assert stages == ["text", "dit", "vae"]


def test_cancel_before_start_does_not_launch(tmp_path):
    with pytest.raises(Cancelled):
        gateway(lambda *args, **kwargs: pytest.fail("launched"), tmp_path).run(job(), lambda *args: None, lambda: True)


def test_cancel_inside_a_stage_propagates(tmp_path):
    stages = []

    def run(command, **kwargs):
        stages.append(stage_of(command))
        raise Cancelled("Owned child terminated")

    with pytest.raises(Cancelled):
        gateway(run, tmp_path).run(job(), lambda *args: None, lambda: False)
    assert stages == ["text"]


def test_cancel_between_stages_launches_no_later_stage(tmp_path):
    stages = []

    def run(command, **kwargs):
        stages.append(stage_of(command))

    with pytest.raises(Cancelled):
        gateway(run, tmp_path).run(job(), lambda *args: None, lambda: bool(stages))
    assert stages == ["text"]


@pytest.mark.parametrize("missing", WEIGHT_FILES)
def test_any_missing_weight_file_gives_setup_instruction(missing, tmp_path):
    model = gateway(lambda *args, **kwargs: pytest.fail("launched"), tmp_path)
    (tmp_path / "models" / missing).unlink()
    with pytest.raises(InvalidJob, match=r"weights are missing.*set-up-models"):
        model.run(job(), lambda *args: None, lambda: False)


@pytest.mark.parametrize(
    "output,message",
    [
        (png((16, 16)), "unexpected image format or size"),
        (b"not a picture", "unexpected image format or size"),
        # A PNG signature with a chunk PIL refuses.
        (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 17, "unexpected image format or size"),
    ],
)
def test_wrong_output_is_not_success(output, message, tmp_path):
    with pytest.raises(InvalidJob, match=message):
        gateway(lambda command, **kwargs: answer(kwargs, output), tmp_path).run(
            job(), lambda *args: None, lambda: False
        )


@pytest.mark.parametrize("silent", ["text", "dit", "vae"])
def test_a_stage_that_answers_nothing_ends_the_run_and_is_named(silent, tmp_path):
    stages = []

    def run(command, **kwargs):
        stages.append(stage_of(command))
        if stage_of(command) != silent:
            answer(kwargs, png((1024, 1024)))

    with pytest.raises(InvalidJob, match=f"returned nothing from its {silent} stage"):
        gateway(run, tmp_path).run(job(), lambda *args: None, lambda: False)
    assert stages[-1] == silent


def test_non_png_output_is_rejected(tmp_path):
    data = io.BytesIO()
    Image.new("RGB", (1024, 1024)).save(data, format="BMP")

    with pytest.raises(InvalidJob, match="unexpected image format"):
        gateway(lambda command, **kwargs: answer(kwargs, data.getvalue()), tmp_path).run(
            job(), lambda *args: None, lambda: False
        )


def test_release_and_load_are_idempotent(tmp_path):
    model = gateway(None, tmp_path)
    model.release()
    model.load()
    model.release()
    model.load()


@pytest.mark.parametrize("lines,detail", [([], "no error output"), (["first", "last"], "last")])
def test_engine_failure_preserves_exit_and_final_diagnostic(lines, detail):
    assert engine_failure(12, lines) == f"MiniMax H3-Image engine exited 12: {detail}"


def test_the_estimates_track_the_measured_runs():
    """Compare the estimates with one-reference runs and a four-reference run."""
    caps = minimax_h3_image_capabilities()
    generate, edit = caps.mode("generate").estimate, caps.mode("edit").estimate
    assert generate is not None and edit is not None

    def seconds(estimate, megapixels, references=1):
        factor = 1 + estimate.per_reference * (references - 1)
        return 6 * estimate.step_cost * factor * megapixels**estimate.exponent + estimate.overhead

    for pixels, measured in ((0.589824, 17.13), (1.048576, 17.13), (4.194304, 48.37)):
        assert seconds(generate, pixels) == pytest.approx(measured, rel=0.15)
    for pixels, measured in ((0.589824, 36.33), (1.048576, 39.39), (4.194304, 81.69)):
        assert seconds(edit, pixels) == pytest.approx(measured, rel=0.06)
    assert seconds(edit, 1.048576, 4) == pytest.approx(136.17, rel=0.06)
    assert generate.overhead_per_image and edit.overhead_per_image


def test_match_estimate_uses_the_first_reference_dimensions():
    edit = CAPABILITIES.mode("edit")
    small = estimate_image(edit, edit.parse_options({}), ((512, 512), (1024, 1024)), 1)
    large = estimate_image(edit, edit.parse_options({}), ((1600, 900), (1024, 1024)), 1)
    assert (small.width, small.height) == (512, 512)
    assert (large.width, large.height) == (1600, 900)
    assert small.total_seconds is not None and large.total_seconds is not None
    assert small.total_seconds < large.total_seconds


def test_the_model_takes_private_operations_because_a_run_writes_no_file():
    assert minimax_h3_image_capabilities().private_operations is True


def test_the_prompt_aids_are_the_ones_the_sample_kept():
    capabilities = minimax_h3_image_capabilities()
    generate, edit = capabilities.mode("generate"), capabilities.mode("edit")
    assert [(row.name, len(row.options)) for row in generate.looks] == [
        ("Medium", 3),
        ("Film", 3),
        ("Color", 3),
        ("Light", 3),
        ("Camera", 2),
        ("Room for text", 1),
        ("Realism", 1),
        ("Portrait", 2),
    ]
    assert [(row.name, len(row.options)) for row in edit.looks] == [
        ("Exposure", 2),
        ("White balance", 2),
        ("Grade", 2),
        ("Lens", 3),
        ("Finish", 3),
        ("Retouch", 2),
    ]
    assert [template.name for template in generate.templates] == [
        "Portrait photo",
        "Product shot",
        "Landscape",
        "Poster with text",
        "Illustration",
        "Deadpan absurdity",
        "Banner",
    ]
    assert [template.name for template in edit.templates] == [
        "Replace the background",
        "Add text",
        "Add an object",
        "Turn into a skeleton",
        "Turn into a pose figure",
    ]


def test_a_look_this_model_refused_is_not_offered():
    capabilities = minimax_h3_image_capabilities()
    camera = next(row for row in capabilities.mode("generate").looks if row.name == "Camera")
    assert "Top-down" not in dict(camera.options)
    assert all(template.name != "Mark a region" for template in capabilities.mode("edit").templates)


def test_a_prepare_checks_the_weights_then_builds_the_stage_child_environment(tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(h3_image_module, "build_script_environment", built.append)

    gateway(None, tmp_path).prepare()

    assert built == [Path(h3_image_module.__file__).with_name("minimax_h3_image_child.py")]
    assert built[0].is_file()


def test_a_prepare_with_missing_weights_refuses_before_any_build(tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(h3_image_module, "build_script_environment", built.append)

    with pytest.raises(InvalidJob, match="weights are missing"):
        MinimaxH3ImageBackendGateway(str(tmp_path / "missing"), None).prepare()
    assert built == []
