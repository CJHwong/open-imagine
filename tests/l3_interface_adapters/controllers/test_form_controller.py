"""The form the page posts, turned into use case calls.

The controller is the only place that reads a raw form value. So each test
asserts the request the use case received, not only that the method returned.
"""

import base64
import io
import json
from unittest.mock import Mock

import pytest
from PIL import Image, PngImagePlugin

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l2_use_cases.describe_studio_use_case import StudioView
from studio.l2_use_cases.run_image_use_case import RunImageRequest
from studio.l3_interface_adapters.controllers.form_controller import (
    FormController,
    plan_request,
    rewrite_request,
    run_request,
)
from tests.support.fakes import fake_capabilities


def encoded(fmt="PNG", size=(40, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "blue").save(buffer, format=fmt)
    return base64.b64encode(buffer.getvalue()).decode()


def reference_of(payload):
    """The one reference a form with a single base64 blob turns into."""
    return run_request({"prompt": "p", "references": json.dumps([payload])}).references[0]


@pytest.fixture
def uses():
    return {
        name: Mock()
        for name in (
            "describe",
            "run",
            "read_progress",
            "cancel",
            "switch",
            "rewrite",
            "read_rewrite_progress",
            "cancel_rewrite",
            "release_model",
            "plan",
        )
    }


@pytest.fixture
def controller(uses):
    return FormController(**uses)


def test_the_page_is_the_view_the_use_case_returns(controller, uses):
    view = StudioView(active=fake_capabilities(), backends=(("fake", "Fake", "", "mlx"), ("other", "Other", "", "mlx")))
    uses["describe"].execute.return_value = view
    assert controller.page() is view


def test_a_run_is_the_form_turned_into_a_request(controller, uses):
    form = {
        "mode": "edit",
        "prompt": "make it night",
        "seed": "3",
        "steps": "8",
        "count": "2",
        "backend": "fake",
    }
    answer = Mock()
    uses["run"].execute.return_value = answer
    assert controller.run(form) is answer
    request = uses["run"].execute.call_args.args[0]
    assert isinstance(request, RunImageRequest)
    assert (request.mode, request.prompt, request.seed, request.total, request.index) == (
        "edit",
        "make it night",
        "3",
        2,
        1,
    )
    # The raw form goes through as the options, so the mode parses its own values.
    assert request.options is form and request.backend == "fake"


def test_a_rewrite_carries_the_prompt_and_the_pictures(controller, uses):
    form = {"mode": "edit", "prompt": "a cat", "references": json.dumps([encoded()])}
    answer = Mock()
    uses["rewrite"].execute.return_value = answer
    assert controller.rewrite(form) is answer
    request = uses["rewrite"].execute.call_args.args[0]
    assert (request.prompt, request.mode) == ("a cat", "edit")
    assert [(reference.width, reference.height) for reference in request.references] == [(40, 30)]
    # The image form names no workspace, and the image one is what it is.
    assert request.workspace == "image"


def test_a_video_rewrite_says_which_workspace_asked(controller, uses):
    controller.rewrite({"prompt": "a cat on a wall", "mode": "generate", "workspace": "video"})
    assert uses["rewrite"].execute.call_args.args[0].workspace == "video"


def test_the_progress_is_the_one_the_use_case_reports(controller, uses):
    state = Mock()
    uses["read_progress"].execute.return_value = state
    assert controller.progress() is state


def test_a_cancel_stops_the_run_in_flight(controller, uses):
    controller.cancel()
    assert uses["cancel"].execute.call_count == 1


def test_a_workspace_switch_releases_the_resident_model(controller, uses):
    controller.release_model()
    assert uses["release_model"].execute.call_count == 1


def test_the_rewrite_state_is_the_one_the_use_case_reports(controller, uses):
    # The page polls this to learn which side of the load the rewrite is on, so
    # the controller must hand back the state itself and not a copy.
    state = Mock()
    uses["read_rewrite_progress"].execute.return_value = state
    assert controller.rewrite_state() is state


def test_a_rewrite_cancel_stops_the_rewrite_in_flight(controller, uses):
    controller.cancel_rewrite()
    assert uses["cancel_rewrite"].execute.call_count == 1


@pytest.mark.parametrize("form, backend", [({"backend": "flux_2_klein"}, "flux_2_klein"), ({}, "")])
def test_a_switch_names_the_backend_from_the_form(controller, uses, form, backend):
    # A blank name reaches the use case, which refuses it as an unknown backend.
    controller.switch(form)
    assert uses["switch"].execute.call_args.args == (backend,)


def test_the_form_becomes_a_request():
    form = {
        "mode": "edit",
        "prompt": "make it night",
        "seed": "3",
        "steps": "8",
        "count": "2",
        "references": json.dumps([encoded("JPEG")]),
        "reference_token": "",
    }
    request = run_request(form)
    assert (request.mode, request.prompt, request.seed, request.total, request.index) == (
        "edit",
        "make it night",
        "3",
        2,
        1,
    )
    assert request.options["steps"] == "8"
    reference = request.references[0]
    assert (reference.width, reference.height) == (40, 30) and reference.png[:4] == b"\x89PNG"


def test_a_chain_request_carries_its_position_and_token():
    request = run_request({"prompt": "p", "total": "3", "index": "2", "reference_token": "abc", "references": "[]"})
    assert (request.mode, request.total, request.index, request.reference_token) == ("generate", 3, 2, "abc")


def test_the_form_carries_the_backend():
    assert run_request({"prompt": "p", "backend": "flux_2_klein"}).backend == "flux_2_klein"


def test_a_bad_count_is_a_form_error():
    with pytest.raises(InvalidJob, match="count must be a whole number"):
        run_request({"prompt": "p", "count": "two"})


def test_a_bad_index_is_a_form_error():
    with pytest.raises(InvalidJob, match="index must be a whole number"):
        run_request({"prompt": "p", "index": "1.5"})


def test_references_that_are_not_json_are_a_form_error():
    with pytest.raises(InvalidJob, match="references must be a JSON array"):
        run_request({"prompt": "p", "references": "not json"})


def test_a_broken_image_is_named():
    with pytest.raises(UnreadableImage, match="Could not read that reference image"):
        run_request({"prompt": "p", "references": json.dumps([base64.b64encode(b"nope").decode()])})


def test_a_rewrite_reads_the_same_pictures_a_run_would():
    # The page leaves the mask out of the form it posts here. So the rewriter sees
    # the scene, and the request holds no field for a mask at all.
    form = {"prompt": "a cat", "references": json.dumps([encoded("JPEG"), encoded("PNG")])}
    request = rewrite_request(form)
    assert (request.prompt, request.mode) == ("a cat", "generate")
    assert [(reference.width, reference.height) for reference in request.references] == [(40, 30), (40, 30)]
    assert not hasattr(request, "mask")


def test_a_rewrite_without_a_mode_is_a_generate_rewrite():
    assert rewrite_request({"prompt": "a cat"}).mode == "generate"


def test_a_rewrite_without_pictures_carries_none():
    assert rewrite_request({"prompt": "a cat", "mode": "edit"}).references == ()


def test_a_rotated_photo_is_turned_upright():
    image = Image.new("RGB", (40, 30), "blue")
    exif = image.getexif()
    exif[0x0112] = 6  # the camera was turned: show it rotated 90 degrees
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    reference = reference_of(base64.b64encode(buffer.getvalue()).decode())
    assert (reference.width, reference.height) == (30, 40)


def test_a_png_is_encoded_again_without_its_text():
    # A PNG can carry a prompt as text. Re-encoding drops it, so the engine never
    # reads a second prompt out of the picture.
    image = Image.new("RGB", (8, 8), "blue")
    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", "a secret prompt")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", pnginfo=info)
    assert b"a secret prompt" not in reference_of(base64.b64encode(buffer.getvalue()).decode()).png


@pytest.mark.parametrize("mode, expected", [("CMYK", "RGB"), ("L", "RGB"), ("RGBA", "RGBA"), ("I;16", "RGB")])
def test_every_color_mode_becomes_rgb(mode, expected):
    buffer = io.BytesIO()
    Image.new(mode, (8, 8)).save(buffer, format="TIFF")
    png = reference_of(base64.b64encode(buffer.getvalue()).decode()).png
    assert Image.open(io.BytesIO(png)).mode == expected


def test_the_flag_for_one_result_per_reference_comes_off_the_form():
    """The page sends it only when the user asked for the batch, and only where the mode
    declares it. Absent, and every other value the page might post, means composed."""
    assert run_request({"prompt": "p"}).each_reference is False
    assert run_request({"prompt": "p", "each_reference": "1"}).each_reference is True
    assert run_request({"prompt": "p", "each_reference": ""}).each_reference is False


def test_the_marker_for_a_mask_comes_off_the_form():
    """The page sets it only when it appended the region mask as the last reference, so a form
    without it is a form whose last reference is a picture."""
    assert run_request({"prompt": "p"}).mask is False
    assert run_request({"prompt": "p", "mask": "1"}).mask is True


def test_capabilities_reads_the_named_backend(uses):
    controller = FormController(**uses)
    assert controller.capabilities("second") == uses["describe"].capabilities.return_value
    uses["describe"].capabilities.assert_called_once_with("second")


def test_targeted_cancel_watch_forwards_identity_and_callbacks():
    from types import SimpleNamespace

    calls = []
    controller = object.__new__(FormController)
    from typing import Any, cast

    controller._cancel = cast(Any, SimpleNamespace(watch=lambda *arguments: calls.append(arguments)))
    active, guard = lambda: True, lambda release: release()
    controller.watch_cancel("operation", active, guard)
    assert calls == [(active, guard, "operation")]


def test_a_native_batch_parses_all_forms_before_the_use_case(controller, uses):
    forms = [{"prompt": "cat", "seed": "7"}, {"prompt": "dog", "seed": "8"}]
    completed, started, cancelled = (Mock() for _ in range(3))
    uses["run"].execute_batch.return_value = ["results"]
    assert controller.run_batch(forms, completed, started, cancelled) == ["results"]
    requests, *callbacks = uses["run"].execute_batch.call_args.args
    assert [item.prompt for item in requests] == ["cat", "dog"]
    assert callbacks == [completed, started, cancelled]


def test_a_plan_reads_the_form_of_a_run(controller, uses):
    answer = object()
    uses["plan"].execute.return_value = answer
    form = {
        "mode": "edit",
        "references": json.dumps([encoded(size=(40, 30)), encoded(size=(20, 10))]),
        "count": "3",
        "backend": " other ",
        "each_reference": "1",
        "mask": "1",
        "steps": "4",
    }

    assert controller.plan(form) is answer
    request = uses["plan"].execute.call_args.args[0]
    assert request.mode == "edit"
    assert request.options is form
    assert request.reference_sizes == ((40, 30), (20, 10))
    assert (request.total, request.backend, request.each_reference, request.mask) == (3, "other", True, True)


def test_a_plan_takes_the_sizes_of_the_pictures_in_their_place():
    request = plan_request({"reference_sizes": "[[1024, 768], [512, 512]]"})

    assert request.reference_sizes == ((1024, 768), (512, 512))
    assert (request.mode, request.total, request.backend) == ("generate", 1, "")
    assert plan_request({}).reference_sizes == ()


def test_a_plan_reads_the_count_and_the_seed_as_a_run_reads_them():
    request = plan_request({"total": "3", "count": "1", "seed": "7"})

    assert (request.total, request.seed) == (3, "7")


def test_a_plan_refuses_the_pictures_and_their_sizes_together():
    with pytest.raises(InvalidJob, match="not both"):
        plan_request({"references": json.dumps([encoded()]), "reference_sizes": "[[8, 8]]"})


@pytest.mark.parametrize("raw", ["[[8, 8", '{"w": 8}', "[[8]]", "[[8, 0]]", "[[8, 8.5]]", "[[8, true]]", "[8, 8]"])
def test_a_plan_refuses_sizes_that_are_not_pairs_of_whole_numbers(raw):
    with pytest.raises(InvalidJob, match="reference_sizes must be an array"):
        plan_request({"reference_sizes": raw})


@pytest.mark.parametrize("decode", [run_request, rewrite_request, plan_request])
def test_image_reference_pixel_limit_precedes_conversion(monkeypatch, decode):
    from studio.l3_interface_adapters.controllers import image_import_controller

    monkeypatch.setattr(image_import_controller, "MAX_IMAGE_IMPORT_PIXELS", 100)
    monkeypatch.setattr(
        image_import_controller.ImageOps,
        "exif_transpose",
        lambda image: pytest.fail("Oversized image reached conversion"),
    )
    with pytest.raises(InvalidJob, match="64 megapixels"):
        decode({"prompt": "Synthetic scene", "references": json.dumps([encoded(size=(11, 10))])})


def test_a_non_text_reference_has_a_controlled_input_error():
    with pytest.raises(UnreadableImage, match="base64 text"):
        reference_of(None)


def test_image_reference_byte_limit_precedes_base64_decode(monkeypatch):
    from studio.l3_interface_adapters.controllers import image_import_controller

    monkeypatch.setattr(image_import_controller, "MAX_IMAGE_IMPORT_BYTES", 3)
    with pytest.raises(InvalidJob, match="64 MB"):
        reference_of("Zm91cg==")


def test_continuation_references_feed_the_memory_estimate(controller, uses):
    from studio.l1_entities.image_job import ReferenceImage

    uses["run"].continuation_references.return_value = (ReferenceImage(b"picture", 20, 30),)

    assert controller.continuation_references("token") == [base64.b64encode(b"picture").decode()]
    uses["run"].continuation_references.assert_called_once_with("token")
