import io
import sys
from dataclasses import replace
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from studio.l1_entities.errors import Cancelled, InvalidJob, StudioError
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.l1_entities.prompt_assistance import LanguageReply
from studio.l3_interface_adapters.gateways.language.mlx_vlm_runtime.mlx_vlm_language_model_gateway import (
    MlxVlmLanguageModelGateway,
    smaller_picture,
    without_thoughts,
)

TEXT = LanguageCapabilities("writer", "Text writer")
VISION = LanguageCapabilities("vision", "Vision writer", inputs=("text", "image"), max_images=4)


def picture(size):
    stream = io.BytesIO()
    Image.new("RGBA", size, (12, 34, 56, 255)).save(stream, "PNG")
    return ReferenceImage(stream.getvalue(), *size)


@pytest.fixture
def engine(monkeypatch):
    def module(name, **attributes):
        fake = ModuleType(name)
        fake.__path__ = []
        for key, value in attributes.items():
            setattr(fake, key, value)
        monkeypatch.setitem(sys.modules, name, fake)
        return fake

    model = object()
    tokenizer = Mock(spec=["encode"])
    tokenizer.encode.return_value = [11, 12, 13, 14]
    processor = SimpleNamespace(tokenizer=tokenizer)
    load = Mock(return_value=(model, processor))
    segments = [
        SimpleNamespace(
            text="A red ", prompt_tokens=27, generation_tokens=1, cached_tokens=12, peak_memory=2.0, finish_reason=None
        ),
        SimpleNamespace(
            text="kite.", prompt_tokens=27, generation_tokens=2, cached_tokens=12, peak_memory=3.0, finish_reason="stop"
        ),
    ]
    stream_generate = Mock(side_effect=lambda *args, **kwargs: iter(segments))
    config = {"vision_config": {}}
    load_config = Mock(return_value=config)
    template = Mock(return_value="rendered chat")
    cache = Mock(side_effect=object)
    clear_cache = Mock()
    reset_peak_memory = Mock()
    disable_bars = Mock()
    quiet = Mock()
    # A hub id resolves to this folder. The gateway never hands mlx-vlm a hub id, so a
    # request cannot download on the request thread.
    snapshot_download = Mock(return_value="owner/writer")
    module("mlx", core=module("mlx.core", clear_cache=clear_cache, reset_peak_memory=reset_peak_memory))
    module(
        "huggingface_hub",
        logging=SimpleNamespace(set_verbosity_error=quiet),
        snapshot_download=snapshot_download,
    )
    module("huggingface_hub.utils", disable_progress_bars=disable_bars)
    module("mlx_vlm", load=load, stream_generate=stream_generate)
    module("mlx_vlm.prompt_utils", apply_chat_template=template)
    module("mlx_vlm.utils", load_config=load_config)
    module("mlx_vlm.generate")
    module("mlx_vlm.generate.common", PromptCacheState=cache)
    return SimpleNamespace(
        model=model,
        processor=processor,
        load=load,
        generate=stream_generate,
        segments=segments,
        config=config,
        load_config=load_config,
        template=template,
        cache=cache,
        clear_cache=clear_cache,
        reset_peak_memory=reset_peak_memory,
        disable_bars=disable_bars,
        quiet=quiet,
        snapshot_download=snapshot_download,
    )


def test_text_generation_applies_chat_template_reuses_cache_and_reports_stream_metrics(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    cold_ticks = (10.0, 12.0, 12.25, 12.5, 13.25)
    warm_ticks = (20.0, 20.5, 21.0, 22.0)
    reload_ticks = (30.0, 31.0, 31.25, 31.5, 32.25)
    ticks = iter(cold_ticks + warm_ticks + reload_ticks)
    gateway = MlxVlmLanguageModelGateway(TEXT, "~/weights", {"temperature": 0.7}, clock=lambda: next(ticks))
    assert gateway.capabilities() == TEXT
    assert not gateway.is_loaded()

    reply = gateway.generate("guide", "request", (), 128, lambda: False)

    expected_repo = str(tmp_path / "weights")
    engine.load_config.assert_called_once_with(expected_repo)
    engine.load.assert_called_once_with(expected_repo)
    engine.disable_bars.assert_called_once_with()
    engine.quiet.assert_called_once_with()
    engine.template.assert_called_once_with(
        engine.processor,
        engine.config,
        [{"role": "system", "content": "guide"}, {"role": "user", "content": "request"}],
        num_images=0,
    )
    assert engine.generate.call_args.args == (engine.model, engine.processor, "rendered chat")
    options = engine.generate.call_args.kwargs
    assert options == {
        "image": None,
        "max_tokens": 128,
        "verbose": False,
        "temperature": 0.7,
        "prompt_cache_state": options["prompt_cache_state"],
    }
    assert reply == LanguageReply("A red kite.", 27, 2, 0.25, 0.75, 12, 3e9 / 1024**3, load_seconds=2.0)
    assert gateway.is_loaded()

    warm = gateway.generate("guide", "second request", (), 128, lambda: False)
    assert warm.load_seconds == 0.0
    engine.load.assert_called_once()
    engine.cache.assert_called_once()
    assert engine.generate.call_args.kwargs["prompt_cache_state"] is options["prompt_cache_state"]

    gateway.release()
    gateway.release()
    engine.clear_cache.assert_called_once_with()
    assert not gateway.is_loaded()
    gateway.generate("guide", "after release", (), 128, lambda: False)
    assert engine.load.call_count == 2
    assert engine.cache.call_count == 2
    assert engine.generate.call_args.kwargs["prompt_cache_state"] is not options["prompt_cache_state"]


def test_vision_generation_passes_rgb_pil_images_at_bounded_size(engine):
    gateway = MlxVlmLanguageModelGateway(VISION, "owner/vision", {}, prefix_cache=False)
    small, large = picture((8, 4)), picture((2048, 1024))

    gateway.generate("guide", "request", (small, large), 25, lambda: False)

    assert engine.template.call_args.kwargs == {"num_images": 2}
    options = engine.generate.call_args.kwargs
    assert "prompt_cache_state" not in options
    kept, resized = options["image"]
    assert isinstance(kept, Image.Image) and isinstance(resized, Image.Image)
    assert kept.mode == resized.mode == "RGB"
    assert kept.getpixel((0, 0)) == (12, 34, 56)
    assert kept.size == (8, 4)
    assert resized.size == (1448, 724)
    engine.cache.assert_not_called()


def test_a_picture_request_bypasses_and_discards_the_previous_text_cache(engine):
    gateway = MlxVlmLanguageModelGateway(VISION, "owner/vision", {})
    gateway.generate("guide", "request", (), 32, lambda: False)
    previous_cache = engine.generate.call_args.kwargs["prompt_cache_state"]

    gateway.generate("guide", "request", (picture((4, 4)),), 32, lambda: False)
    assert "prompt_cache_state" not in engine.generate.call_args.kwargs

    gateway.generate("guide", "request", (), 32, lambda: False)
    assert engine.generate.call_args.kwargs["prompt_cache_state"] is not previous_cache


@pytest.mark.parametrize("uses_tokenizer", [True, False], ids=["processor-with-tokenizer", "direct-tokenizer"])
def test_context_budget_counts_prompt_picture_and_answer_tokens(engine, uses_tokenizer):
    tokenizer = engine.processor.tokenizer
    if not uses_tokenizer:
        engine.load.return_value = (engine.model, tokenizer)
    capabilities = replace(VISION, context_tokens=1060, max_output_tokens=32)
    gateway = MlxVlmLanguageModelGateway(capabilities, "owner/vision", {})
    images = (picture((4, 4)),)

    assert gateway.generate("guide", "request", images, 32, lambda: False).text == "A red kite."
    with pytest.raises(InvalidJob, match="Vision writer holds 1060 tokens; this request needs about 1061"):
        gateway.generate("guide", "request", images, 33, lambda: False)

    tokenizer.encode.assert_called_with("rendered chat")
    engine.generate.assert_called_once()


def test_peak_memory_is_reset_before_each_generation(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})

    def stream(*args, **kwargs):
        assert engine.reset_peak_memory.call_count == engine.generate.call_count
        return iter(engine.segments)

    engine.generate.side_effect = stream

    gateway.generate("guide", "cold request", (), 32, lambda: False)
    gateway.generate("guide", "warm request", (), 32, lambda: False)

    assert engine.reset_peak_memory.call_count == 2


def test_sampling_cannot_override_the_answer_budget(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {"max_tokens": 999, "temperature": 0.7})

    gateway.generate("guide", "request", (), 32, lambda: False)

    assert engine.generate.call_args.kwargs["max_tokens"] == 32
    assert engine.generate.call_args.kwargs["temperature"] == 0.7


def test_a_token_limit_finish_marks_the_reply_truncated(engine):
    engine.segments[-1].finish_reason = "length"
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})

    reply = gateway.generate("guide", "request", (), 2, lambda: False)

    assert reply.text == "A red kite."
    assert reply.truncated is True


def test_resizing_a_thin_picture_keeps_at_least_one_pixel_on_each_axis():
    assert smaller_picture(picture((128, 1)).png, pixels=4).size == (23, 1)


def test_a_text_model_refuses_pictures_before_loading(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})
    with pytest.raises(InvalidJob, match="Text writer reads text only"):
        gateway.generate("guide", "request", (picture((4, 4)),), 128, lambda: False)
    engine.load_config.assert_not_called()
    engine.load.assert_not_called()


def test_vision_declaration_requires_a_vision_tower_before_loading_weights(engine):
    engine.load_config.return_value = {}
    gateway = MlxVlmLanguageModelGateway(VISION, "owner/text-model", {})

    with pytest.raises(InvalidJob, match="owner/text-model has no vision tower"):
        gateway.load()

    engine.load.assert_not_called()
    assert not gateway.is_loaded()


def test_a_checkpoint_cache_stays_in_memory_and_goes_to_the_stream(engine, monkeypatch):
    manager = Mock(side_effect=lambda **_: object())
    monkeypatch.setitem(sys.modules, "mlx_vlm.apc", SimpleNamespace(APCManager=manager))
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {}, checkpoint_cache=True)

    gateway.generate("guide", "request", (), 32, lambda: False)

    manager.assert_called_once_with(disk=None, overrides={"checkpoint_interval_tokens": 512, "checkpoint_entries": 4})
    engine.cache.assert_not_called()
    options = engine.generate.call_args.kwargs
    assert "prompt_cache_state" not in options
    cache = options["apc_manager"]

    gateway.generate("guide", "second request", (), 32, lambda: False)
    assert engine.generate.call_args.kwargs["apc_manager"] is cache
    manager.assert_called_once()

    gateway.release()
    gateway.generate("guide", "after release", (), 32, lambda: False)
    assert engine.generate.call_args.kwargs["apc_manager"] is not cache


def test_a_checkpoint_cache_can_be_off(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {}, prefix_cache=False, checkpoint_cache=True)

    gateway.generate("guide", "request", (), 32, lambda: False)

    assert "apc_manager" not in engine.generate.call_args.kwargs


def segment(text, finish=None):
    return SimpleNamespace(
        text=text, prompt_tokens=27, generation_tokens=1, cached_tokens=0, peak_memory=2.0, finish_reason=finish
    )


@pytest.mark.parametrize(
    "text, answer",
    [
        ("A kite.", "A kite."),
        ("<o>plan<c>A kite.", "A kite."),
        ("A kite.<o>more plan", "A kite."),
        ("A <o>x<c>kite.<o>y<c>", "A kite."),
    ],
)
def test_thought_blocks_leave_the_answer(text, answer):
    assert without_thoughts(text, "<o>", "<c>") == answer


def test_a_thought_before_the_answer_is_removed_and_the_stream_continues(engine):
    engine.segments[:] = [segment("<o>"), segment("plan"), segment("<c>"), segment("A kite.", "stop")]
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {}, thought_marks=("<o>", "<c>"))

    assert gateway.generate("guide", "request", (), 32, lambda: False).text == "A kite."


def test_a_thought_after_the_answer_stops_the_stream(engine):
    read = []
    parts = [segment("A kite."), segment("<o>"), segment("more plan"), segment("", "length")]

    def stream(*args, **kwargs):
        for part in parts:
            read.append(part.text)
            yield part

    engine.generate.side_effect = stream
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {}, thought_marks=("<o>", "<c>"))

    reply = gateway.generate("guide", "request", (), 32, lambda: False)

    assert reply.text == "A kite."
    assert read == ["A kite.", "<o>"]
    assert not reply.truncated


def test_older_runtime_without_the_cache_class_still_generates(engine, monkeypatch):
    monkeypatch.setitem(sys.modules, "mlx_vlm.generate.common", ModuleType("mlx_vlm.generate.common"))
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})

    assert gateway.generate("guide", "request", (), 32, lambda: False).text == "A red kite."
    assert "prompt_cache_state" not in engine.generate.call_args.kwargs


def test_prepare_fetches_in_a_child_then_loads_and_releases_them(engine):
    fetch = Mock(return_value="owner/writer")
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {}, fetch=fetch)

    gateway.prepare()

    fetch.assert_called_once_with("owner/writer")
    engine.load.assert_called_once_with("owner/writer")
    engine.clear_cache.assert_called_once_with()
    assert not gateway.is_loaded()


def test_prepare_loads_a_local_folder_without_a_fetch(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    fetch = Mock()
    gateway = MlxVlmLanguageModelGateway(TEXT, "~/weights", {}, fetch=fetch)

    gateway.prepare()

    fetch.assert_not_called()
    engine.load.assert_called_once_with(str(tmp_path / "weights"))


def test_a_request_resolves_a_cached_model_without_downloading(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})

    gateway.generate("guide", "request", (), 32, lambda: False)

    engine.snapshot_download.assert_called_once()
    assert engine.snapshot_download.call_args.kwargs["local_files_only"] is True


def test_a_request_refuses_a_model_that_is_neither_fetched_nor_cached(engine):
    engine.snapshot_download.side_effect = RuntimeError("not cached")
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})

    with pytest.raises(StudioError, match="Prepare the model first"):
        gateway.generate("guide", "request", (), 32, lambda: False)

    engine.load.assert_not_called()


def test_cancellation_is_checked_between_segments(engine):
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})
    should_stop = Mock(side_effect=(False, True))
    with pytest.raises(Cancelled, match="stopped while writing the prompt"):
        gateway.generate("guide", "request", (), 128, should_stop)
    assert should_stop.call_count == 2


def test_a_stream_without_segments_is_refused(engine):
    engine.generate.side_effect = lambda *args, **kwargs: iter(())
    gateway = MlxVlmLanguageModelGateway(TEXT, "owner/writer", {})
    with pytest.raises(InvalidJob, match="Text writer wrote nothing"):
        gateway.generate("guide", "request", (), 128, lambda: False)
