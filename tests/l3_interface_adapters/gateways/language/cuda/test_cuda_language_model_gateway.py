import base64
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InvalidJob, StudioError
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l3_interface_adapters.gateways.language.cuda import cuda_language_model_gateway as module
from studio.l3_interface_adapters.gateways.language.cuda.cuda_language_model_gateway import (
    CudaLanguageModelGateway,
    _ignore_step,
)

TEXT = LanguageCapabilities("writer", "Text writer", engine="cuda")
VISION = LanguageCapabilities("vision", "Vision writer", inputs=("text", "image"), max_images=2, engine="cuda")
NINE_PICTURES = LanguageCapabilities(
    "gemma_4_e4b", "Gemma 4 E4B", inputs=("text", "image"), max_images=9, engine="cuda"
)

REPLY = {
    "text": "A red kite.",
    "prompt_tokens": 27,
    "cached_prompt_tokens": 12,
    "generated_tokens": 3,
    "prefill_seconds": 0.25,
    "generate_seconds": 0.75,
    "peak_memory_gib": 2.5,
    "truncated": False,
}


def picture():
    return ReferenceImage(png=b"png-bytes", width=8, height=6)


def gateway(tmp_path, capabilities=TEXT, child=None, prepare_child=None, ticks=()):
    folder = tmp_path / "weights"
    folder.mkdir(exist_ok=True)
    child = child or Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    clock = iter(ticks) if ticks else None
    return CudaLanguageModelGateway(
        capabilities,
        str(folder),
        {"temperature": 0.7, "top_p": 0.8},
        child,
        prepare_child,
        clock=(lambda: next(clock)) if clock is not None else lambda: 0.0,
    )


def test_text_generation_loads_once_and_maps_the_child_reply(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child, clock=lambda: 0.0)
    (tmp_path / "weights").mkdir()

    reply = model.generate("guide", "request", (), 128, lambda: False)

    assert reply == LanguageReply("A red kite.", 27, 3, 0.25, 0.75, 12, 2.5, load_seconds=0.0)
    child.wait_ready.assert_called_once_with()
    payload, on_step, should_stop = child.request.call_args.args
    assert payload == {
        "system": "guide",
        "user": "request",
        "images": [],
        "max_tokens": 128,
        "context_tokens": 32_768,
    }
    on_step(1, 1)  # the child reports no steps, so this must stay silent
    assert should_stop() is False
    assert _ignore_step(1, 1) is None
    assert model.is_loaded()


def test_a_warm_request_reports_no_load_time_and_a_cold_one_does(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    ticks = iter((10.0, 12.5, 20.0))
    model = CudaLanguageModelGateway(TEXT, str(tmp_path), {}, child, clock=lambda: next(ticks))
    (tmp_path / "weights").mkdir(exist_ok=True)
    model._repo = str(tmp_path / "weights")

    cold = model.generate("guide", "request", (), 128, lambda: False)
    warm = model.generate("guide", "request", (), 128, lambda: False)

    assert cold.load_seconds == 2.5
    assert warm.load_seconds == 0.0
    child.wait_ready.assert_called_once_with()


def test_the_stop_flag_reaches_the_child_that_streams_the_answer(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child, clock=lambda: 0.0)
    (tmp_path / "weights").mkdir()

    def stop():
        return True

    model.generate("guide", "request", (), 32, stop)

    assert child.request.call_args.args[2] is stop


def test_a_picture_request_crosses_as_base64_and_carries_the_sampling(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    model = CudaLanguageModelGateway(
        VISION, str(tmp_path / "weights"), {"temperature": 1.0, "top_k": 64}, child, clock=lambda: 0.0
    )
    (tmp_path / "weights").mkdir()

    model.generate("guide", "request", (picture(),), 32, lambda: False)

    payload = child.request.call_args.args[0]
    assert payload["images"] == [base64.b64encode(b"png-bytes").decode("ascii")]
    assert (payload["temperature"], payload["top_k"]) == (1.0, 64)


def test_a_text_only_model_refuses_pictures_before_a_child_starts(tmp_path):
    child = Mock()
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child)
    (tmp_path / "weights").mkdir()

    with pytest.raises(InvalidJob, match="Text writer reads text only"):
        model.generate("guide", "request", (picture(),), 32, lambda: False)

    child.wait_ready.assert_not_called()
    child.request.assert_not_called()


def test_a_model_refuses_more_pictures_than_it_declares(tmp_path):
    child = Mock()
    model = CudaLanguageModelGateway(VISION, str(tmp_path / "weights"), {}, child)
    (tmp_path / "weights").mkdir()

    with pytest.raises(InvalidJob, match="at most 2"):
        model.generate("guide", "request", (picture(), picture(), picture()), 32, lambda: False)

    child.request.assert_not_called()


def test_gemma_4_accepts_nine_pictures_and_refuses_a_tenth(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    model = CudaLanguageModelGateway(NINE_PICTURES, str(tmp_path / "weights"), {}, child, clock=lambda: 0.0)
    (tmp_path / "weights").mkdir()

    model.generate("guide", "request", tuple(picture() for _ in range(9)), 32, lambda: False)

    payload = child.request.call_args.args[0]
    assert len(payload["images"]) == 9
    with pytest.raises(InvalidJob, match="at most 9"):
        model.generate("guide", "request", tuple(picture() for _ in range(10)), 32, lambda: False)


def test_a_failed_request_stops_the_child_so_the_next_one_is_cold(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.side_effect = RuntimeError("the child went away")
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child, clock=lambda: 0.0)
    (tmp_path / "weights").mkdir()
    model.load()

    with pytest.raises(RuntimeError, match="went away"):
        model.generate("guide", "request", (), 32, lambda: False)

    # A child that answered an error is still running; leaving it would reuse a bad engine.
    child.stop.assert_called_once_with()
    assert not model.is_loaded()


def test_a_wrong_job_leaves_the_healthy_child_loaded(tmp_path):
    child = Mock()
    child.running.return_value = True
    child.request.side_effect = InvalidJob("The model holds 32768 tokens")
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child, clock=lambda: 0.0)
    (tmp_path / "weights").mkdir()
    model.load()

    with pytest.raises(InvalidJob, match="32768"):
        model.generate("guide", "request", (), 32, lambda: False)

    child.stop.assert_not_called()
    assert model.is_loaded()


def test_is_loaded_also_checks_that_the_child_still_runs(tmp_path):
    child = Mock()
    child.running.return_value = False
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child)
    (tmp_path / "weights").mkdir()
    model._loaded = True

    assert model.is_loaded() is False


def test_load_and_release_are_idempotent_and_stop_the_child(tmp_path):
    child = Mock()
    child.running.return_value = True
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child)
    (tmp_path / "weights").mkdir()

    model.load()
    model.load()
    model.release()
    model.load()

    assert child.wait_ready.call_count == 2
    child.stop.assert_called_once_with()
    assert model.is_loaded()


def test_prepare_stops_the_run_child_then_loads_and_stops_the_downloader(tmp_path):
    child, prepare_child = Mock(), Mock()
    fetch = Mock()
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child, prepare_child, fetch=fetch)

    model.prepare()

    assert [call[0] for call in child.method_calls] == ["stop"]
    fetch.assert_not_called()
    prepare_child.wait_ready.assert_called_once_with()
    prepare_child.stop.assert_called_once_with()


def test_prepare_fetches_a_whole_hub_repository_before_the_child_loads_it(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    child, prepare_child = Mock(), Mock()
    fetch = Mock(return_value=str(tmp_path / "snapshot"))
    model = CudaLanguageModelGateway(TEXT, "owner/writer", {}, child, prepare_child, fetch=fetch)

    model.prepare()

    fetch.assert_called_once_with("owner/writer")
    prepare_child.wait_ready.assert_called_once_with()
    prepare_child.stop.assert_called_once_with()


def test_prepare_without_a_downloader_loads_the_run_child(tmp_path):
    child = Mock()
    child.running.return_value = True
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "weights"), {}, child)
    (tmp_path / "weights").mkdir()

    model.prepare()

    child.wait_ready.assert_called_once_with()
    child.stop.assert_not_called()


def test_a_hub_model_that_was_never_fetched_refuses_before_a_child_starts(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        module,
        "cached_snapshot",
        Mock(side_effect=StudioError("owner/writer is not in the hub cache. Prepare the model first.")),
    )
    child = Mock()
    model = CudaLanguageModelGateway(TEXT, "owner/writer", {}, child)

    with pytest.raises(StudioError, match="Prepare the model first"):
        model.load()

    child.wait_ready.assert_not_called()


def test_a_prepared_hub_model_starts_without_asking_again(monkeypatch, tmp_path):
    cached = Mock(return_value=str(tmp_path / "snapshot"))
    monkeypatch.setattr(module, "cached_snapshot", cached)
    child = Mock()
    child.running.return_value = True
    child.request.return_value = dict(REPLY)
    model = CudaLanguageModelGateway(TEXT, "owner/writer", {}, child, clock=lambda: 0.0)

    model.generate("guide", "request", (), 32, lambda: False)
    model.generate("guide", "request", (), 32, lambda: False)

    cached.assert_called_once_with("owner/writer")
    assert model.is_loaded()


def test_a_local_folder_that_is_not_there_names_the_prepare(tmp_path):
    child = Mock()
    model = CudaLanguageModelGateway(TEXT, str(tmp_path / "missing"), {}, child)

    with pytest.raises(StudioError, match="Prepare the model first"):
        model.load()

    child.wait_ready.assert_not_called()
