import base64
import contextlib
import io
import json
import sys
import types
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.language.cuda import language_cuda_child as child


class Ids:
    def __init__(self, values):
        self.values = list(values)

    @property
    def shape(self):
        return (1, len(self.values))

    def __getitem__(self, key):
        return SimpleNamespace(tolist=lambda: list(self.values))

    def tolist(self):
        return list(self.values)


class Inputs(dict):
    def __init__(self, values):
        super().__init__(input_ids=Ids(values))
        self.device = None

    def to(self, device):
        self.device = device
        return self


class Processor:
    def __init__(self, ids):
        self.ids = list(ids)
        self.tokenizer = object()
        self.messages: list = []
        self.calls: list[dict] = []
        self.template_kwargs: dict = {}

    def apply_chat_template(self, messages, tokenize, add_generation_prompt, **kwargs):
        self.messages = messages
        self.template_kwargs = kwargs
        return "formatted"

    def __call__(self, text, images=None, **kwargs):
        self.calls.append({"text": text, "images": images, "return_tensors": kwargs.get("return_tensors")})
        return Inputs(self.ids)


class Cache:
    def __init__(self, length=0, crop_error=None, crop_noop=False):
        self.length = length
        self.crop_error = crop_error
        self.crop_noop = crop_noop
        self.crops = []

    def get_seq_length(self):
        return self.length

    def crop(self, tokens):
        self.crops.append(tokens)
        if self.crop_error is not None:
            raise self.crop_error
        if not self.crop_noop:
            self.length += tokens


class Sequences:
    def __init__(self, length, last):
        self.shape = (1, length)
        self.last = last

    def __getitem__(self, key):
        if key == (0, -1):
            return SimpleNamespace(item=lambda: self.last)
        raise IndexError(key)


class Model:
    def __init__(self, generated=2, cache=None, fail=None, no_cache=False, eos=None, last=None):
        self.generated = generated
        self.cache = cache
        self.fail = fail
        self.no_cache = no_cache
        self.generation_config = SimpleNamespace(eos_token_id=eos)
        self.last_token = last if last is not None else (eos if isinstance(eos, int) else 0)
        self.kwargs: dict = {}
        self.evaluated = False
        self.weights: list = []
        self.held: list = []

    def eval(self):
        self.evaluated = True
        return self

    def parameters(self):
        return self.weights

    def buffers(self):
        return self.held

    def generate(self, **kwargs):
        self.kwargs = kwargs
        if self.fail is not None:
            raise self.fail
        prompt = kwargs["input_ids"].shape[1]
        if self.cache is not None:
            self.cache.length = prompt + self.generated
        return SimpleNamespace(
            sequences=Sequences(prompt + self.generated, self.last_token),
            past_key_values=None if self.no_cache else self.cache,
        )


class Streamer:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.ended = 0

    def __iter__(self):
        return iter(self.chunks)

    def end(self):
        self.ended += 1


class MappedTensor:
    """A tensor on the CPU. It counts its clones and refuses to go to the device itself, as the
    memory-mapped original must."""

    def __init__(self):
        self.clones = 0

    def clone(self):
        self.clones += 1
        return SimpleNamespace(to=lambda device: SimpleNamespace(device=device))

    def data_ptr(self):
        return id(self)


def fake_torch(monkeypatch, available=True, peak=2.0):
    torch: Any = types.ModuleType("torch")
    torch.bfloat16 = "bfloat16"
    torch.inference_mode = contextlib.nullcontext
    torch.cuda = SimpleNamespace(
        is_available=lambda: available,
        synchronize=Mock(),
        reset_peak_memory_stats=Mock(),
        max_memory_allocated=Mock(return_value=peak * 1024**3),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    return torch


def fake_transformers(monkeypatch, processor, model, vision_model=None) -> Any:
    module: Any = types.ModuleType("transformers")
    module.AutoProcessor = SimpleNamespace(from_pretrained=Mock(return_value=processor))
    module.AutoModelForCausalLM = SimpleNamespace(from_pretrained=Mock(return_value=model))
    module.AutoModelForImageTextToText = SimpleNamespace(from_pretrained=Mock(return_value=vision_model or model))
    module.TextIteratorStreamer = lambda *args, **kwargs: None
    utils: Any = types.ModuleType("transformers.utils")
    logging: Any = types.ModuleType("transformers.utils.logging")
    logging.set_verbosity_error = Mock()
    utils.logging = logging
    module.utils = utils
    monkeypatch.setitem(sys.modules, "transformers", module)
    monkeypatch.setitem(sys.modules, "transformers.utils", utils)
    monkeypatch.setitem(sys.modules, "transformers.utils.logging", logging)
    return module


def fake_hub(monkeypatch, hub_cache) -> Any:
    constants: Any = SimpleNamespace(HF_HUB_CACHE=str(hub_cache))
    module: Any = types.ModuleType("huggingface_hub")
    module.constants = constants
    utils: Any = types.ModuleType("huggingface_hub.utils")
    utils.disable_progress_bars = Mock()
    module.utils = utils
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)
    monkeypatch.setitem(sys.modules, "huggingface_hub.utils", utils)
    return module


def png(size=(4, 3), color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def state(processor=None, model=None, cache=None):
    processor = processor or Processor([1, 2, 3])
    return {
        "processor": processor,
        "model": model or Model(cache=Cache()),
        "tokenizer": object(),
        "cache": cache,
    }


def test_local_snapshot_prefers_a_folder_and_then_the_hub_cache(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path / "hub")
    local = tmp_path / "weights"
    local.mkdir()
    assert child.local_snapshot(str(local)) == str(local)

    snapshot = tmp_path / "hub" / "models--owner--model" / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    refs = snapshot.parent.parent / "refs"
    refs.mkdir()
    (refs / "main").write_text("rev")
    assert child.local_snapshot("owner/model") == str(snapshot)


def test_a_missing_model_is_refused_unless_this_child_may_download(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path / "hub")

    with pytest.raises(RuntimeError, match="Prepare the model first"):
        child.local_snapshot("owner/model")
    assert child.local_snapshot("owner/model", allow_download=True) == "owner/model"


def test_a_reference_that_names_no_snapshot_is_not_a_cache(monkeypatch, tmp_path):
    fake_hub(monkeypatch, tmp_path / "hub")
    refs = tmp_path / "hub" / "models--owner--model" / "refs"
    refs.mkdir(parents=True)
    (refs / "main").write_text("gone")

    assert child.local_snapshot("owner/model", allow_download=True) == "owner/model"


@pytest.mark.parametrize("vision", [False, True], ids=["text", "vision"])
def test_load_uses_the_model_class_the_declaration_names(monkeypatch, tmp_path, vision, capsys):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(cache=Cache())
    model.weights, model.held = [SimpleNamespace(data=MappedTensor())], [SimpleNamespace(data=MappedTensor())]
    transformers = fake_transformers(monkeypatch, processor, model)
    fake_hub(monkeypatch, tmp_path / "hub")
    local = tmp_path / "weights"
    local.mkdir()

    loaded = child.load(str(local), vision=vision)

    transformers.AutoProcessor.from_pretrained.assert_called_once_with(str(local), local_files_only=True)
    chosen = transformers.AutoModelForImageTextToText if vision else transformers.AutoModelForCausalLM
    chosen.from_pretrained.assert_called_once_with(
        str(local), dtype="bfloat16", device_map="cpu", local_files_only=True
    )
    other = transformers.AutoModelForCausalLM if vision else transformers.AutoModelForImageTextToText
    other.from_pretrained.assert_not_called()
    assert model.evaluated
    assert loaded["tokenizer"] is processor.tokenizer
    assert [tensor.data.device for tensor in (*model.weights, *model.held)] == ["cuda", "cuda"]
    assert "loaded" in capsys.readouterr().err


def test_move_by_way_of_memory_clones_once_and_keeps_shared_storage_shared():
    shared = MappedTensor()
    model = Model(cache=Cache())
    model.weights = [SimpleNamespace(data=shared), SimpleNamespace(data=shared)]

    child.move_by_way_of_memory(model, "cuda")

    first, second = model.weights
    assert shared.clones == 1
    assert first.data is second.data
    assert first.data.device == "cuda"


def test_the_prepare_child_may_ask_the_hub(monkeypatch, tmp_path):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    fake_hub(monkeypatch, tmp_path / "hub")

    child.load("owner/model", vision=False, allow_download=True)

    transformers.AutoModelForCausalLM.from_pretrained.assert_called_once_with(
        "owner/model", dtype="bfloat16", device_map="cpu", local_files_only=False
    )


def test_model_inputs_uses_the_text_content_for_a_text_only_request():
    processor = Processor([1, 2])

    inputs: Any = child.model_inputs(processor, "guide", "request", [])

    assert processor.messages == [
        {"role": "system", "content": "guide"},
        {"role": "user", "content": "request"},
    ]
    assert processor.calls == [{"text": ["formatted"], "images": None, "return_tensors": "pt"}]
    # A model that cannot think keeps the template's own default, unchanged.
    assert processor.template_kwargs == {}
    assert inputs.device == "cuda"


def test_a_thought_model_turns_thinking_off_in_the_chat_template():
    processor = Processor([1, 2])

    child.model_inputs(processor, "guide", "request", [], thoughts=True)

    assert processor.template_kwargs == {"enable_thinking": False}


def test_a_thought_model_removes_a_closed_and_an_unclosed_thought_block():
    assert child.without_thoughts("before <|channel>thought\ninside<channel|> answer") == "before  answer"
    assert child.without_thoughts("before <|channel>thought to the end") == "before "
    assert child.without_thoughts("plain answer") == "plain answer"


def test_model_inputs_places_each_picture_before_the_request():
    processor = Processor([1, 2])
    pictures = [Image.new("RGB", (2, 2)), Image.new("RGB", (2, 2))]

    child.model_inputs(processor, "guide", "request", pictures)

    assert processor.messages[1]["content"] == [
        {"type": "image"},
        {"type": "image"},
        {"type": "text", "text": "request"},
    ]
    assert processor.calls[0]["images"] is pictures


def test_a_large_picture_is_reduced_to_about_a_megapixel_and_keeps_its_shape():
    assert child.picture(png((8, 4))).size == (8, 4)

    reduced = child.picture(png((2048, 1024)))

    assert reduced.size == (1448, 724)
    assert reduced.mode == "RGB"


def test_generate_streams_the_answer_and_reports_its_costs(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2, 3]), Model(generated=2, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    streamer = Streamer(["", "A red ", "kite."])
    transformers.TextIteratorStreamer = lambda *args, **kwargs: streamer
    ticks = iter((10.0, 10.5, 12.0))

    reply = child.generate(
        state(processor, model), {"system": "guide", "user": "request", "max_tokens": 3}, lambda: next(ticks)
    )

    assert reply == {
        "text": "A red kite.",
        "prompt_tokens": 3,
        "cached_prompt_tokens": 0,
        "generated_tokens": 2,
        "prefill_seconds": 0.5,
        "generate_seconds": 1.5,
        "peak_memory_gib": 2.0,
        "truncated": False,
    }
    arguments = model.kwargs
    assert "cache" not in arguments
    assert (arguments["temperature"], arguments["top_p"], arguments["top_k"]) == (1.0, 0.95, 20)
    assert arguments["do_sample"] is True
    assert arguments["return_dict_in_generate"] is True
    assert streamer.ended >= 1


def test_a_thought_model_strips_the_thought_block_from_the_answer(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2]), Model(generated=2, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(
        ["<|channel>thought\nPlan the prompt.", "<channel|>A red ", "kite."]
    )
    current = state(processor, model)
    current["thoughts"] = True

    reply = child.generate(current, {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["text"] == "A red kite."
    assert processor.template_kwargs == {"enable_thinking": False}


def test_a_temperature_of_zero_turns_sampling_off(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=1, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["one"])

    child.generate(
        state(processor, model),
        {"system": "g", "user": "u", "temperature": 0, "max_tokens": 8},
        lambda: 0.0,
    )

    assert model.kwargs["do_sample"] is False
    assert "temperature" not in model.kwargs
    assert "top_p" not in model.kwargs
    assert "top_k" not in model.kwargs


def test_a_token_limit_marks_the_reply_truncated(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=8, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])

    reply = child.generate(state(processor, model), {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["truncated"] is True


def test_a_budget_that_ends_on_the_end_token_is_not_truncated(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=8, cache=Cache(), eos=151645)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["done"])

    reply = child.generate(state(processor, model), {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["truncated"] is False


def test_a_budget_that_ends_on_any_listed_end_token_is_not_truncated(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=8, cache=Cache(), eos=[7, 9], last=9)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["done"])

    reply = child.generate(state(processor, model), {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["truncated"] is False


def test_a_gemma_4_budget_that_ends_on_one_of_its_end_tokens_is_not_truncated(monkeypatch):
    """Gemma 4 lists three end tokens: 1, 106 and 50."""
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=8, cache=Cache(), eos=[1, 106, 50], last=106)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["done"])

    reply = child.generate(state(processor, model), {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["truncated"] is False


def test_a_reply_without_a_readable_last_token_is_not_counted_as_ended():
    model = SimpleNamespace(generation_config=SimpleNamespace(eos_token_id=7))

    assert child.ended_on_end_token(model, SimpleNamespace()) is False


def test_a_budget_that_ends_on_another_token_is_truncated(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=8, cache=Cache(), eos=7, last=2)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["cut"])

    reply = child.generate(state(processor, model), {"system": "g", "user": "u", "max_tokens": 8}, lambda: 0.0)

    assert reply["truncated"] is True


def test_a_matching_prefix_reuses_the_cache_and_is_trimmed_back_to_the_prompt(monkeypatch):
    fake_torch(monkeypatch)
    cache = Cache(5)
    processor, model = Processor([1, 2, 3, 4, 5]), Model(generated=2, cache=cache)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["two"])

    reply = child.generate(state(processor, model, cache=([1, 2, 3, 4, 5], cache)), {"system": "g", "user": "u"})

    assert reply["cached_prompt_tokens"] == 4
    assert model.kwargs["cache"] is cache
    assert cache.crops == [-1, -2]
    assert cache.length == 5


def test_a_prompt_that_extends_the_prefix_keeps_the_whole_cache(monkeypatch):
    fake_torch(monkeypatch)
    cache = Cache(3)
    processor, model = Processor([1, 2, 3, 4, 5]), Model(generated=1, cache=cache)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    current = state(processor, model, cache=([1, 2, 3], cache))

    reply = child.generate(current, {"system": "g", "user": "u"})

    # The cached state already ends at the prompt's third token, so only the answer is trimmed.
    assert reply["cached_prompt_tokens"] == 3
    assert model.kwargs["cache"] is cache
    assert cache.crops == [0, -1]


def test_a_different_prompt_drops_the_old_cache(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2]), Model(generated=1, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    old = Cache(2)
    current = state(processor, model, cache=([9], old))

    child.generate(current, {"system": "g", "user": "u"})

    assert "cache" not in model.kwargs
    assert old.crops == []
    assert current["cache"][0] == [1, 2]


def test_a_cache_that_cannot_trim_back_is_dropped(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2]), Model(generated=1, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    cache = Cache(2, crop_error=ValueError("cannot crop"))
    current = state(processor, model, cache=([1, 2], cache))

    child.generate(current, {"system": "g", "user": "u"})

    assert "cache" not in model.kwargs
    assert current["cache"][0] == [1, 2]


def test_a_cache_trimmed_to_another_length_is_dropped(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2]), Model(generated=1, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    cache = Cache(2, crop_noop=True)
    current = state(processor, model, cache=([1, 2], cache))

    child.generate(current, {"system": "g", "user": "u"})

    assert "cache" not in model.kwargs
    assert cache.crops == [-1]


def test_a_picture_request_never_reuses_the_text_cache(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2]), Model(generated=1, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    cache = Cache(2)
    current = state(processor, model, cache=([1, 2], cache))
    encoded = base64.b64encode(png()).decode()

    child.generate(current, {"system": "g", "user": "u", "images": [encoded]})

    assert "cache" not in model.kwargs
    assert current["cache"] is None
    assert processor.calls[0]["images"] is not None


def test_a_prompt_that_leaves_no_room_for_the_answer_is_refused(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1, 2, 3]), Model(cache=Cache())
    fake_transformers(monkeypatch, processor, model)

    with pytest.raises(child.InputError, match="needs about 5"):
        child.generate(
            state(processor, model),
            {"system": "g", "user": "u", "max_tokens": 2, "context_tokens": 4},
        )


def test_a_generation_that_writes_nothing_reports_no_decode_time(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=0, cache=Cache())
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer([])
    ticks = iter((10.0, 12.0))

    reply = child.generate(state(processor, model), {"system": "g", "user": "u"}, lambda: next(ticks))

    assert (reply["prefill_seconds"], reply["generate_seconds"], reply["generated_tokens"]) == (2.0, 0.0, 0)


def test_a_generation_that_raises_takes_the_request_down(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(cache=Cache(), fail=RuntimeError("out of memory"))
    transformers = fake_transformers(monkeypatch, processor, model)
    streamer = Streamer(["x"])
    transformers.TextIteratorStreamer = lambda *args, **kwargs: streamer

    with pytest.raises(RuntimeError, match="out of memory"):
        child.generate(state(processor, model), {"system": "g", "user": "u"})

    assert streamer.ended >= 1


def test_an_output_without_a_cache_leaves_no_cache(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=1, cache=None, no_cache=True)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    current = state(processor, model)

    child.generate(current, {"system": "g", "user": "u"})

    assert current["cache"] is None


def test_an_output_cache_without_a_length_is_not_kept(monkeypatch):
    fake_torch(monkeypatch)
    processor, model = Processor([1]), Model(generated=1, cache=SimpleNamespace(length=0), no_cache=False)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    current = state(processor, model)

    child.generate(current, {"system": "g", "user": "u"})

    assert current["cache"] is None


def test_a_cache_that_fails_after_generation_is_dropped(monkeypatch):
    fake_torch(monkeypatch)
    cache = Cache(0, crop_error=ValueError("cannot crop"))
    processor, model = Processor([1]), Model(generated=1, cache=cache)
    transformers = fake_transformers(monkeypatch, processor, model)
    transformers.TextIteratorStreamer = lambda *args, **kwargs: Streamer(["x"])
    current = state(processor, model)

    child.generate(current, {"system": "g", "user": "u"})

    assert current["cache"] is None


def test_main_refuses_a_host_without_cuda(monkeypatch, capsys):
    fake_torch(monkeypatch, available=False)
    monkeypatch.setattr(sys, "argv", ["child", "--model", "owner/model"])

    assert child.main() == 2
    assert "CUDA is not available" in capsys.readouterr().err


def test_main_answers_each_line_and_survives_a_failed_job(monkeypatch, capsys):
    fake_torch(monkeypatch)
    monkeypatch.setattr(child, "load", lambda model, vision, allow_download: {"model": model})
    monkeypatch.setattr(sys, "argv", ["child", "--model", "owner/model", "--vision"])
    seen = []

    def generate(current, job):
        seen.append((current.get("thoughts"), job))
        if job.get("bad") == "input":
            raise child.InputError("the prompt is too long")
        if job.get("bad") == "other":
            raise RuntimeError("boom")
        return {
            "text": "ok",
            "prompt_tokens": 1,
            "cached_prompt_tokens": 0,
            "generated_tokens": 1,
            "prefill_seconds": 0.1,
            "generate_seconds": 0.2,
            "peak_memory_gib": 1.0,
            "truncated": False,
        }

    monkeypatch.setattr(child, "generate", generate)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            "\n".join(
                [
                    json.dumps({"request_id": "a"}),
                    "",
                    json.dumps({"bad": "input", "request_id": "b"}),
                    json.dumps({"bad": "other", "request_id": "c"}),
                ]
            )
        ),
    )

    assert child.main() == 0

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == {
        "text": "ok",
        "prompt_tokens": 1,
        "cached_prompt_tokens": 0,
        "generated_tokens": 1,
        "prefill_seconds": 0.1,
        "generate_seconds": 0.2,
        "peak_memory_gib": 1.0,
        "truncated": False,
        "request_id": "a",
    }
    assert lines[1] == {"error": "the prompt is too long", "kind": "input", "request_id": "b"}
    assert lines[2] == {"error": "RuntimeError: boom", "request_id": "c"}
    assert seen[0] == (False, {"request_id": "a"})


def test_main_turns_thoughts_on_only_for_the_flag(monkeypatch, capsys):
    fake_torch(monkeypatch)
    monkeypatch.setattr(child, "load", lambda model, vision, allow_download: {"model": model})
    monkeypatch.setattr(sys, "argv", ["child", "--model", "owner/model", "--thoughts"])
    states = []

    def generate(current, job):
        states.append(current.get("thoughts"))
        return {"text": "ok"}

    monkeypatch.setattr(child, "generate", generate)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"request_id": "a"})))

    assert child.main() == 0

    assert states == [True]
    assert json.loads(capsys.readouterr().out)["text"] == "ok"


def test_the_script_enters_through_its_main_guard(monkeypatch):
    import runpy

    monkeypatch.setattr(sys, "argv", ["child", "--help"])

    with pytest.raises(SystemExit) as exited:
        runpy.run_path(child.__file__, run_name="__main__")

    assert exited.value.code == 0
