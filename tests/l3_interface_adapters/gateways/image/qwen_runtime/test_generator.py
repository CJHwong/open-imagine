"""The mflux half of qwen21: the form mapped to generate_image, and the model's life."""

import weakref
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from studio.l1_entities.errors import Cancelled
from studio.l1_entities.image_job import ImageJob
from studio.l3_interface_adapters.gateways.image.qwen_runtime import generator as generator_module
from studio.l3_interface_adapters.gateways.image.qwen_runtime.generator import (
    Qwen21Generator,
    build_model,
    generate_kwargs,
)
from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import StepHook
from tests.support.heavy import heavy_modules
from tests.support.images import png


def job(mode="generate", references=(), **options):
    defaults = {"size": "1024x1024", "steps": 8, "guidance": 1.0, "strength": 0.4, "negative": ""}
    return ImageJob(mode=mode, prompt="a pear", seed=5, options={**defaults, **options}, references=references)


def never_stop():
    return False


def no_steps(step, total):
    pass


def test_generate_maps_the_form_to_mflux():
    kwargs = generate_kwargs(job(size="768x432", negative="blur", guidance=2.5))
    assert kwargs == {
        "seed": 5,
        "prompt": "a pear",
        "negative_prompt": "blur",
        "width": 768,
        "height": 432,
        "num_inference_steps": 8,
        "guidance": 2.5,
        "scheduler": "linear",
    }


def test_the_scheduler_the_backend_chose_reaches_mflux():
    """A distilled adapter samples on its own sigma nodes, and the schedule is the
    only thing that makes those six steps mean what its training meant."""
    assert generate_kwargs(job(), scheduler="viggle_turbo")["scheduler"] == "viggle_turbo"


def test_a_mode_that_offers_no_guidance_still_maps():
    """Viggle Turbo's generate declares no guidance and no negative prompt, because
    the distillation was trained without classifier-free guidance, so the form never
    carries them. The adapter has to take the engine's own defaults instead. This
    raised KeyError until that backend was run for real."""
    bare = ImageJob(
        mode="generate",
        prompt="a pear",
        seed=5,
        options={"size": "512x512", "steps": 6, "strength": 0.4},
        references=(),
    )
    kwargs = generate_kwargs(bare)
    assert kwargs["guidance"] == 1.0 and kwargs["negative_prompt"] is None
    assert kwargs["num_inference_steps"] == 6


def test_a_reference_brings_its_strength_and_is_passed_as_an_image():
    kwargs = generate_kwargs(job(references=(png(64, 48),), strength=0.6))
    assert kwargs["image_strength"] == 0.6
    assert kwargs["image_path"].size == (64, 48)


def test_match_keeps_the_reference_shape_at_one_megapixel():
    kwargs = generate_kwargs(job(references=(png(1600, 900),), size="match"))
    assert (kwargs["width"], kwargs["height"]) == (1360, 768)
    assert generate_kwargs(job(size="match"))["width"] == 1024  # no reference: the square default


LIVE_ENCODER = object()  # stands in for the 17.5 GB Qwen3-VL text encoder while it is resident


class FakeEngine:
    """An mflux model stand-in. It records the kwargs and reports steps like the real loop."""

    def __init__(self, hook=None, text_encoder=LIVE_ENCODER, cache=()):
        self.hook = hook
        self.text_encoder = text_encoder
        self.prompt_cache = dict.fromkeys(cache)
        self.kwargs = None

    def generate_image(self, **kwargs):
        self.kwargs = kwargs
        for index in range(kwargs["num_inference_steps"]):
            if self.hook is not None:
                self.hook.call_in_loop(index, None, None, None, None, None)
        return SimpleNamespace(image=Image.new("RGB", (kwargs["width"], kwargs["height"])))


class EngineBuilder:
    """A build stand-in: it hands out one engine per call and keeps the ones it built."""

    def __init__(self, engines):
        self.pending = list(engines)
        self.built = []

    def __call__(self, quantize, hook, lora_path=None):
        engine = self.pending.pop(0)
        engine.hook = hook
        engine.lora_path = lora_path
        self.built.append(engine)
        return engine


def test_the_model_is_built_with_the_memory_saver_and_the_step_hook():
    """MemorySaver drops the 17.5 GB text encoder before the loop, which is why a run
    peaks at 30.68 GB instead of 45.01 GB. The hook is registered once, not per run."""
    registered = []

    class FakeCallbacks:
        def register(self, callback):
            registered.append(callback)

    class FakeQwenImage21:
        def __init__(self, quantize):
            self.quantize = quantize
            self.callbacks = FakeCallbacks()

    memory_saver = Mock(return_value="the memory saver")
    with heavy_modules(
        {
            "mflux.callbacks.instances.memory_saver": {"MemorySaver": memory_saver},
            "mflux.models.qwen21.variants.txt2img.qwen_image_21": {"QwenImage21": FakeQwenImage21},
        }
    ):
        hook = StepHook()
        model = build_model(quantize=8, hook=hook)

    assert model.quantize == 8
    assert registered == ["the memory saver", hook]
    assert memory_saver.call_args.kwargs == {
        "model": model,
        "keep_transformer": True,
        "cache_limit_bytes": None,
        "num_seeds": 1,
    }


def test_a_local_turbo_model_receives_its_path_and_official_scheduler_config(monkeypatch):
    from studio.l3_interface_adapters.gateways.image.shared import mflux_runtime

    registered = []
    expected_config = object()

    class FakeCallbacks:
        def register(self, callback):
            registered.append(callback)

    class FakeQwenImage21:
        def __init__(self, quantize, model_path, model_config):
            self.quantize = quantize
            self.model_path = model_path
            self.model_config = model_config
            self.callbacks = FakeCallbacks()

    memory_saver = Mock(return_value="the memory saver")
    monkeypatch.setattr(mflux_runtime, "official_turbo_model_config", lambda: expected_config)
    with heavy_modules(
        {
            "mflux.callbacks.instances.memory_saver": {"MemorySaver": memory_saver},
            "mflux.models.qwen21.variants.txt2img.qwen_image_21": {"QwenImage21": FakeQwenImage21},
        }
    ):
        model = build_model(quantize=8, hook=StepHook(), model_path="/local/qwen-turbo")

    assert model.model_path == "/local/qwen-turbo"
    assert model.model_config is expected_config
    assert registered[0] == "the memory saver"


def test_a_checkpoint_folder_takes_the_config_and_the_callbacks_it_names():
    """A checkpoint record's folder needs the base model's config, not the Turbo card's, and
    an ancestral sampler needs its seed hook before the step hook."""
    registered = []
    base_config = object()

    class FakeCallbacks:
        def register(self, callback):
            registered.append(callback)

    class FakeQwenImage21:
        def __init__(self, quantize, model_path, model_config):
            self.model_path = model_path
            self.model_config = model_config
            self.callbacks = FakeCallbacks()

    with heavy_modules(
        {
            "mflux.callbacks.instances.memory_saver": {"MemorySaver": Mock(return_value="the memory saver")},
            "mflux.models.qwen21.variants.txt2img.qwen_image_21": {"QwenImage21": FakeQwenImage21},
        }
    ):
        hook = StepHook()
        model = build_model(
            quantize=8,
            hook=hook,
            model_path="/local/checkpoint",
            model_config=lambda: base_config,
            callbacks=("the seed hook",),
        )

    assert model.model_config is base_config
    assert registered == ["the memory saver", "the seed hook", hook]


def test_the_model_is_built_once_and_kept_for_the_next_run():
    builder = EngineBuilder([FakeEngine(), FakeEngine()])
    generator = Qwen21Generator(quantize=None, build=builder)
    generator.load()
    generator.load()
    generator.run(job(), no_steps, never_stop)
    assert len(builder.built) == 1  # the second engine was never needed
    assert builder.built[0].kwargs is not None


def test_generator_passes_a_configured_local_model_path_to_its_builder():
    class LocalBuilder:
        def __init__(self):
            self.model_path = None

        def __call__(self, quantize, hook, lora_path=None, model_path=None):
            self.model_path = model_path
            return FakeEngine(hook=hook)

    builder = LocalBuilder()
    generator = Qwen21Generator(quantize=None, build=builder, model_path="/local/qwen-turbo")

    generator.load()

    assert builder.model_path == "/local/qwen-turbo"


def test_a_run_reports_every_step_and_returns_the_image():
    builder = EngineBuilder([FakeEngine()])
    generator = Qwen21Generator(quantize=None, build=builder)
    reported = []
    result = generator.run(job(size="640x384", steps=3), lambda step, total: reported.append((step, total)), never_stop)

    # Step 0 says the engine started, the way the edit child does, so the page can
    # show the load until it and the prompt reading after it.
    assert reported == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert builder.built[0].kwargs["width"] == 640 and builder.built[0].kwargs["num_inference_steps"] == 3
    assert (result.width, result.height, result.seed, result.steps) == (640, 384, 5, 3)
    assert result.png[:4] == b"\x89PNG"


def test_the_generate_loop_runs_with_compile_off(monkeypatch):
    """The compiled transformer kept about 9.5 GB per 512 generate that no release freed."""
    switched = []

    @contextmanager
    def compile_off():
        switched.append("off")
        yield
        switched.append("on")

    class RecordingEngine(FakeEngine):
        def generate_image(self, **kwargs):
            switched.append("generate")
            return super().generate_image(**kwargs)

    monkeypatch.setattr(generator_module, "compile_off", compile_off)
    generator = Qwen21Generator(quantize=None, build=EngineBuilder([RecordingEngine()]))

    generator.run(job(), no_steps, never_stop)

    assert switched == ["off", "generate", "on"]


def test_a_cancel_leaves_the_loop_and_still_frees_the_buffers(monkeypatch):
    """The release sits in a finally, so a cancelled run gives its 22.42 GB back too."""
    freed = Mock()
    monkeypatch.setattr(generator_module, "release_mlx_buffers", freed)
    generator = Qwen21Generator(quantize=None, build=EngineBuilder([FakeEngine()]))
    reported = []

    def on_step(step, total):
        reported.append(step)

    def stop_after_two():
        return len(reported) >= 2

    with pytest.raises(Cancelled, match="stopped at step 2"):
        generator.run(job(steps=3), on_step, stop_after_two)
    assert reported == [0, 1] and freed.call_count == 1


def test_a_cached_prompt_does_not_rebuild_the_model():
    """MemorySaver drops the text encoder before every loop, so after the first image it
    is gone. Rebuilding costs 1.0s where the image costs 40s, so the cache saves that."""
    cached = ("a pear",)
    builder = EngineBuilder([FakeEngine(text_encoder=None, cache=cached), FakeEngine(text_encoder=None, cache=cached)])
    generator = Qwen21Generator(quantize=None, build=builder)
    generator.run(job(), no_steps, never_stop)
    generator.run(job(), no_steps, never_stop)
    assert len(builder.built) == 1


def test_an_uncached_prompt_rebuilds_the_model():
    """Rebuilding costs 1.0s against 40s for the image, so the model is rebuilt rather
    than run without the encoder its prompt still needs."""
    builder = EngineBuilder([FakeEngine(text_encoder=None), FakeEngine(text_encoder=None)])
    generator = Qwen21Generator(quantize=None, build=builder)
    generator.run(job(), no_steps, never_stop)
    assert len(builder.built) == 2
    assert builder.built[0].kwargs is None  # the encoder-less model never ran
    assert builder.built[1].kwargs["prompt"] == "a pear"


def test_a_configured_restore_keeps_the_model_for_a_new_prompt():
    engine = FakeEngine(text_encoder=None)
    builder = EngineBuilder([engine])
    restore = Mock(side_effect=lambda model: setattr(model, "text_encoder", "restored"))
    generator = Qwen21Generator(None, build=builder, restore_encoder=restore)
    generator.run(job(), no_steps, never_stop)
    restore.assert_called_once_with(engine)
    assert builder.built == [engine]
    assert engine.kwargs is not None
    assert engine.kwargs["prompt"] == "a pear"


def test_batch_preparation_restores_the_encoder_without_rebuilding(monkeypatch):
    engine = FakeEngine(text_encoder=None)
    builder = EngineBuilder([engine])
    restore = Mock(side_effect=lambda model: setattr(model, "text_encoder", "restored"))
    generator = Qwen21Generator(None, build=builder, restore_encoder=restore)
    monkeypatch.setattr(
        generator_module, "_cache_prompt", lambda model, prompt: model.prompt_cache.update({prompt: ()})
    )
    generator.prepare_batch([job()], never_stop)
    restore.assert_called_once_with(engine)
    assert builder.built == [engine]


def test_a_true_cfg_run_rebuilds_for_the_negative_prompt_it_will_encode():
    """mflux encodes the negative prompt only when guidance is above 1, so the same
    cached prompt needs a rebuild in that case and in no other."""
    cached = ("a pear",)
    builder = EngineBuilder([FakeEngine(text_encoder=None, cache=cached), FakeEngine(text_encoder=None, cache=cached)])
    generator = Qwen21Generator(quantize=None, build=builder)
    generator.run(job(negative="blur", guidance=1.0), no_steps, never_stop)
    assert len(builder.built) == 1
    generator.run(job(negative="blur", guidance=2.5), no_steps, never_stop)
    assert len(builder.built) == 2 and builder.built[1].kwargs["negative_prompt"] == "blur"


def test_the_model_the_rebuild_replaces_is_collected_first():
    """The rebuild allocates a second copy of the weights, so the one it replaces has to
    be gone before it. The frame names the old model, and that name is the only thing
    holding it: measured 2026-10-06 on three prompts at 768 x 768 in one process, the
    peak read 16.9 + 30.7 = 47.6 GB with the name held and 30.7 GB without it.

    A rebuild that overlaps two copies is what a long session climbs into: the same
    growth reached 64.4 GB over a 35 image sample on a 64 GB machine.
    """
    alive_when_built = []
    built = []

    def build(quantize, hook, lora_path=None):
        alive_when_built.append(sum(1 for reference in built if reference() is not None))
        engine = FakeEngine(text_encoder=None)
        built.append(weakref.ref(engine))
        return engine

    generator = Qwen21Generator(quantize=None, build=build)
    generator.run(job(), no_steps, never_stop)
    generator.run(job(), no_steps, never_stop)
    # Two runs build three times: the second run rebuilds for its own prompt, and no
    # build ever found the model it replaces still alive.
    assert alive_when_built == [0, 0, 0]


def test_batch_preparation_encodes_each_needed_prompt_once(monkeypatch):
    from dataclasses import replace

    engine = FakeEngine()
    encoded = []

    def cache(model, prompt):
        encoded.append(prompt)
        model.prompt_cache[prompt] = ("embedding", "mask")

    monkeypatch.setattr(generator_module, "_cache_prompt", cache, raising=False)
    generator = Qwen21Generator(None, build=EngineBuilder([engine]))
    jobs = [job(negative="unused", guidance=1.0), replace(job(negative="blur", guidance=2.5), prompt="a cup"), job()]
    generator.prepare_batch(jobs, never_stop)
    assert encoded == ["a pear", "a cup", "blur"]
    assert generator._model is engine


def test_batch_preparation_keeps_an_encoderless_model_when_every_prompt_is_cached(monkeypatch):
    engine = FakeEngine(text_encoder=None, cache=["a pear"])
    builder = EngineBuilder([engine])
    generator = Qwen21Generator(None, build=builder)
    generator.prepare_batch([job()], never_stop)
    assert builder.built == [engine]


def test_batch_preparation_rebuilds_once_when_the_encoder_is_missing(monkeypatch):
    old = FakeEngine(text_encoder=None)
    new = FakeEngine()
    builder = EngineBuilder([old, new])
    generator = Qwen21Generator(None, build=builder)
    monkeypatch.setattr(
        generator_module, "_cache_prompt", lambda model, prompt: model.prompt_cache.update({prompt: ()}), raising=False
    )
    generator.prepare_batch([job(), job()], never_stop)
    assert generator._model is new
    assert len(builder.built) == 2


def test_batch_preparation_checks_cancel_before_model_load():
    builder = EngineBuilder([])
    generator = Qwen21Generator(None, build=builder)
    with pytest.raises(Cancelled):
        generator.prepare_batch([job()], lambda: True)
    assert builder.built == []


def test_batch_preparation_checks_cancel_between_prompts(monkeypatch):
    from dataclasses import replace

    encoded = []
    monkeypatch.setattr(generator_module, "_cache_prompt", lambda model, prompt: encoded.append(prompt), raising=False)
    generator = Qwen21Generator(None, build=EngineBuilder([FakeEngine()]))
    with pytest.raises(Cancelled):
        generator.prepare_batch([job(), replace(job(), prompt="a cup")], lambda: bool(encoded))
    assert encoded == ["a pear"]


def test_empty_batch_preparation_needs_no_model():
    builder = EngineBuilder([])
    Qwen21Generator(None, build=builder).prepare_batch([], never_stop)
    assert not builder.built


def test_prompt_cache_materializes_both_arrays_before_memory_saver_frees_the_encoder():
    encoder = Mock()
    encoder.encode_prompt.return_value = ("embedding", "mask")
    evaluate = Mock()
    model = SimpleNamespace(
        prompt_cache={}, tokenizers={generator_module.TOKENIZER: "tokenizer"}, text_encoder="encoder"
    )
    with heavy_modules(
        {
            "mflux.models.qwen21.model.qwen21_text_encoder.qwen21_prompt_encoder": {"Qwen21PromptEncoder": encoder},
            "mlx.core": {"eval": evaluate},
        }
    ):
        generator_module._cache_prompt(model, "a pear")
    encoder.encode_prompt.assert_called_once_with("a pear", model.prompt_cache, "tokenizer", "encoder")
    evaluate.assert_called_once_with("embedding", "mask")


def test_the_prompt_cache_reads_the_tokenizer_by_the_name_mflux_gives_it():
    # The mock above takes whatever key the code uses, so only the library itself can
    # say whether a batch finds its tokenizer.
    from mflux.models.qwen21.weights.qwen_image21_weight_definition import QwenImage21WeightDefinition

    names = [tokenizer.name for tokenizer in QwenImage21WeightDefinition.get_tokenizers()]
    assert generator_module.TOKENIZER in names


class LoraEngine(FakeEngine):
    loras: tuple = ()
    model_path: str | None = None


class LoraBuilder:
    """A build stand-in that records the picked LoRAs each model was built with."""

    def __init__(self):
        self.built = []

    def __call__(self, quantize, hook, lora_path=None, loras=(), model_path=None):
        engine = LoraEngine(hook=hook)
        engine.loras = loras
        engine.model_path = model_path
        self.built.append(engine)
        return engine


def picked(strength=0.7):
    from studio.l1_entities.lora import LoraUse

    return (LoraUse("example_warm", strength),)


def test_a_lora_pick_builds_the_model_with_its_file_and_a_new_set_rebuilds_it(tmp_path):
    from dataclasses import replace

    from tests.support.loras import lora_table

    files = lora_table(tmp_path)
    path = files.files[0].path
    builder = LoraBuilder()
    generator = Qwen21Generator(quantize=None, build=builder, lora_files=files, model_path="/local/turbo")

    generator.run(replace(job(), loras=picked()), no_steps, never_stop)
    generator.run(replace(job(), loras=picked()), no_steps, never_stop)  # the same set keeps the model
    generator.run(replace(job(), loras=picked(1.1)), no_steps, never_stop)
    generator.run(job(), no_steps, never_stop)

    assert [engine.loras for engine in builder.built] == [((path, 0.7),), ((path, 1.1),), ()]
    assert {engine.model_path for engine in builder.built} == {"/local/turbo"}


def test_a_lora_file_that_is_not_on_disk_is_refused_before_a_build(tmp_path):
    from dataclasses import replace

    from studio.l1_entities.errors import StudioError
    from tests.support.loras import lora_table

    files = lora_table(tmp_path)
    (tmp_path / "example_warm.safetensors").unlink()
    builder = LoraBuilder()
    generator = Qwen21Generator(quantize=None, build=builder, lora_files=files)

    with pytest.raises(StudioError, match="LoRA example_warm are not on disk") as refused:
        generator.run(replace(job(), loras=picked()), no_steps, never_stop)
    assert "safetensors" not in str(refused.value)
    assert builder.built == []


def test_a_build_error_that_names_a_lora_file_names_its_id_instead(tmp_path):
    from dataclasses import replace

    from studio.l1_entities.errors import StudioError
    from tests.support.loras import lora_table

    files = lora_table(tmp_path)
    path = files.files[0].path

    def broken(quantize, hook, lora_path=None, loras=(), model_path=None):
        raise KeyError(f"no transformer key for {path}")

    generator = Qwen21Generator(quantize=None, build=broken, lora_files=files)

    with pytest.raises(StudioError, match="no transformer key for LoRA example_warm") as failed:
        generator.run(replace(job(), loras=picked()), no_steps, never_stop)
    assert path not in str(failed.value)
    assert isinstance(failed.value.__cause__, KeyError)  # the server's traceback keeps the path


def test_batch_preparation_builds_with_the_batch_s_loras(tmp_path, monkeypatch):
    from dataclasses import replace

    from tests.support.loras import lora_table

    monkeypatch.setattr(generator_module, "_cache_prompt", lambda model, prompt: None)
    files = lora_table(tmp_path)
    builder = LoraBuilder()
    generator = Qwen21Generator(quantize=None, build=builder, lora_files=files)

    generator.prepare_batch([replace(job(), loras=picked())], never_stop)

    assert builder.built[0].loras == ((files.files[0].path, 0.7),)


def test_the_model_takes_the_picked_loras_unbaked():
    class FakeCallbacks:
        def register(self, callback):
            pass

    class FakeQwenImage21:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.callbacks = FakeCallbacks()

    with heavy_modules(
        {
            "mflux.callbacks.instances.memory_saver": {"MemorySaver": Mock()},
            "mflux.models.qwen21.variants.txt2img.qwen_image_21": {"QwenImage21": FakeQwenImage21},
        }
    ):
        model = build_model(quantize=None, hook=StepHook(), loras=(("/loras/a.safetensors", 0.7),))

    assert model.kwargs["lora_paths"] == ["/loras/a.safetensors"]
    assert model.kwargs["lora_scales"] == [0.7]
    assert model.kwargs["bake_lora"] is False


def test_a_fetch_takes_the_base_download_through_the_killable_fetch():
    fetch = Mock()
    generator = Qwen21Generator(
        quantize=None, build=EngineBuilder([]), fetch=fetch, download=lambda: ("Qwen/Qwen-Image-2.1", ["vae/*"], "abc")
    )

    generator.fetch()

    fetch.assert_called_once_with("Qwen/Qwen-Image-2.1", revision="abc", allow_patterns=["vae/*"])


def test_a_model_in_a_folder_of_its_own_fetches_nothing():
    fetch = Mock()
    generator = Qwen21Generator(quantize=None, build=EngineBuilder([]), model_path="/local/qwen-turbo", fetch=fetch)

    generator.fetch()

    fetch.assert_not_called()


def test_the_fetch_defaults_to_the_killable_fetch_of_what_mflux_loads():
    from studio.l3_interface_adapters.gateways.image.qwen_runtime import generator as module

    generator = Qwen21Generator(quantize=None)
    assert (generator._fetch, generator._download) == (module.fetch_repository, module.base_download)
