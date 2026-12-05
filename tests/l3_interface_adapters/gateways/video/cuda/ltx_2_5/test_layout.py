from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5 import layout


@pytest.mark.parametrize("with_progress", [True, False])
def test_layout_carries_look_and_source_through_both_stages(monkeypatch, with_progress):
    calls = []
    look = SimpleNamespace(frames="look", strength=0.7)
    condition = Mock(side_effect=lambda **fields: SimpleNamespace(**fields))
    reference = Mock(side_effect=lambda **fields: SimpleNamespace(**fields))
    editor = Mock()
    editor._execution_device = "cuda"
    editor.scheduler.config = {}
    editor.vae = object()
    editor._prepare_keyframe_coords = Mock(return_value="coordinates")

    def run_stage(**kwargs):
        calls.append(kwargs)
        if with_progress:
            kwargs["callback_on_step_end"](editor, 0, None, {})
        return ("video", "audio") if len(calls) == 1 else ("result", "sound")

    editor.side_effect = run_stage
    upsampler = Mock()
    upsample = Mock(return_value=("upscaled",))
    runtime = SimpleNamespace(
        editor=lambda pipe: editor,
        scheduler=lambda config: "scheduler",
        condition=condition,
        reference=reference,
        upsampler_source=lambda: "/upsampler",
        upsampler=Mock(return_value=upsampler),
        upsample=lambda vae, model: upsample,
        seed=Mock(),
        sigmas=[1, 0.5],
        refine_sigmas=[0.9, 0.4],
    )
    monkeypatch.setattr(layout, "runtime", lambda: runtime)
    progress = Mock(side_effect=lambda _pipe, _step, _time, values: values)
    arguments = {
        "callback_on_step_end": progress,
        "height": 448,
        "width": 768,
        "num_frames": 97,
        "conditions": [look],
        "generator": SimpleNamespace(initial_seed=lambda: 42),
        "output_type": "np",
    }
    if not with_progress:
        del arguments["callback_on_step_end"]
    install, move = Mock(), Mock()
    result = layout.layout_edit(
        object(), {"strength": 0.8}, arguments, Path("/models/layout.safetensors"), ["frame"], install, move
    )
    assert result == ("result", "sound")
    assert [(call["height"], call["width"]) for call in calls] == [(224, 384), (448, 768)]
    assert all(call["reference_conditions"][0].frames == ["frame"] for call in calls)
    assert all(call["conditions"][0].index == 1 and call["conditions"][0].crf == 0 for call in calls)
    assert calls[1]["latents"] == "upscaled" and calls[1]["audio_latents"] == "audio"
    runtime.upsampler.assert_called_once_with("/upsampler")
    install.assert_called_once_with(editor, Path("/models/layout.safetensors"), "layout")
    move.assert_called_once_with(upsampler, "cuda")
    assert calls[0]["sigmas"] == runtime.sigmas and calls[1]["sigmas"] == runtime.refine_sigmas
    editor.unload_lora_weights.assert_called_once_with()
    assert arguments["conditions"][0] is look
    assert [call.args[1] for call in progress.call_args_list] == ([0, 2] if with_progress else [])


def test_layout_refuses_a_missing_upsampler_before_any_stage(monkeypatch):
    editor = Mock()
    runtime = SimpleNamespace(
        upsampler_source=Mock(side_effect=ValueError("Install the Layout to Render upsampler")),
        editor=lambda pipe: editor,
    )
    monkeypatch.setattr(layout, "runtime", lambda: runtime)
    with pytest.raises(ValueError, match="Install the Layout to Render upsampler"):
        layout.layout_edit(object(), {"strength": 1}, {}, Path("/layout"), ["frame"], Mock(), Mock())
    editor.assert_not_called()
    editor.load_lora_weights.assert_not_called()


def test_layout_unloads_adapter_if_generation_fails(monkeypatch):
    editor = Mock()
    editor.scheduler.config = {}
    editor._prepare_keyframe_coords = Mock()
    editor.side_effect = RuntimeError("generation failed")
    runtime = SimpleNamespace(
        editor=lambda pipe: editor,
        scheduler=lambda config: None,
        condition=lambda **fields: SimpleNamespace(**fields),
        reference=lambda **fields: fields,
        seed=Mock(),
        sigmas=[1],
        refine_sigmas=[1],
        upsampler_source=lambda: "/upsampler",
    )
    monkeypatch.setattr(layout, "runtime", lambda: runtime)
    arguments = {
        "height": 448,
        "width": 768,
        "conditions": [SimpleNamespace(frames="look", strength=1)],
        "generator": SimpleNamespace(initial_seed=lambda: 7),
    }
    with pytest.raises(RuntimeError, match="generation failed"):
        layout.layout_edit(object(), {"strength": 1}, arguments, Path("/layout"), ["frame"], Mock(), Mock())
    editor.unload_lora_weights.assert_called_once_with()


def test_virtual_look_coordinate_uses_frame_before_zero():
    original = Mock(return_value="coordinates")
    editor = SimpleNamespace(_prepare_keyframe_coords=original)
    layout.virtual_look_coordinates(editor)
    assert editor._prepare_keyframe_coords(pixel_frame_idx=9, fps=24) == "coordinates"
    original.assert_called_once_with(pixel_frame_idx=-1, fps=24)


def test_layout_unloads_adapter_if_upsampler_load_fails(monkeypatch):
    editor = Mock(return_value=("video", "audio"))
    editor.scheduler.config = {}
    editor._prepare_keyframe_coords = Mock()
    runtime = SimpleNamespace(
        editor=lambda pipe: editor,
        scheduler=lambda config: None,
        condition=lambda **fields: SimpleNamespace(**fields),
        reference=lambda **fields: fields,
        seed=Mock(),
        sigmas=[1],
        refine_sigmas=[1],
        upsampler_source=lambda: "/upsampler",
        upsampler=Mock(side_effect=RuntimeError("upsampler unavailable")),
    )
    monkeypatch.setattr(layout, "runtime", lambda: runtime)
    arguments = {
        "height": 448,
        "width": 768,
        "conditions": [SimpleNamespace(frames="look", strength=1)],
        "generator": SimpleNamespace(initial_seed=lambda: 7),
    }
    with pytest.raises(RuntimeError, match="upsampler unavailable"):
        layout.layout_edit(object(), {"strength": 1}, arguments, Path("/layout"), ["frame"], Mock(), Mock())
    editor.unload_lora_weights.assert_called_once_with()


def test_runtime_scheduler_and_local_upsampler(monkeypatch, tmp_path):
    import sys
    import types

    # torch lives in the engine child's environment, not the studio's. The CUDA host
    # skips this test and omits the module in coverage.cuda.toml; the Mac suite covers it.
    torch = pytest.importorskip("torch")

    class Scheduler:
        def __init__(self):
            self._step_index = None
            self.sigmas = [1.0, 0.5, 0.0]

        @property
        def step_index(self):
            return self._step_index

        def _init_step_index(self, timestep):
            self._step_index = 0

        @classmethod
        def from_config(cls, config):
            return cls()

    def install(name, **attributes):
        module = types.ModuleType(name)
        for key, value in attributes.items():
            setattr(module, key, value)
        monkeypatch.setitem(sys.modules, name, module)
        return module

    editor_factory = Mock(return_value="editor")
    upsampler_factory = Mock(return_value="upsampler")
    upsample_factory = Mock(return_value="upsample pipeline")
    install(
        "diffusers",
        LTX2InContextPipeline=editor_factory,
        LTX2LatentUpsamplerModel=SimpleNamespace(from_pretrained=upsampler_factory),
        LTX2LatentUpsamplePipeline=upsample_factory,
    )
    install("diffusers.pipelines")
    install("diffusers.pipelines.ltx2", LTX2VideoCondition="condition")
    install("diffusers.pipelines.ltx2.pipeline_ltx2_ic_lora", LTX2ReferenceCondition="reference")
    install("diffusers.pipelines.ltx2.utils", DISTILLED_SIGMA_VALUES=[1], STAGE_2_DISTILLED_SIGMA_VALUES=[0.5])
    install("diffusers.schedulers")
    install(
        "diffusers.schedulers.scheduling_flow_match_euler_discrete",
        FlowMatchEulerDiscreteScheduler=Scheduler,
        FlowMatchEulerDiscreteSchedulerOutput=lambda **values: SimpleNamespace(**values),
    )
    (tmp_path / "latent_upsampler").mkdir()
    (tmp_path / "latent_upsampler" / "config.json").write_text("{}")
    snapshot = Mock(return_value=str(tmp_path))
    monkeypatch.setattr("huggingface_hub.snapshot_download", snapshot)
    monkeypatch.setattr(torch, "randn_like", lambda tensor: torch.zeros_like(tensor))
    engine = layout.runtime()
    pipe = SimpleNamespace(components={"transformer": "transformer", "duration_head": "head"})
    assert engine.editor(pipe) == "editor"
    editor_factory.assert_called_once_with(transformer="transformer")
    assert engine.upsampler_source() == str(tmp_path)
    snapshot.assert_called_once_with(
        "Lightricks/LTX-2.5-Diffusers", revision="4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3", local_files_only=True
    )
    assert engine.upsampler(str(tmp_path)) == "upsampler"
    upsampler_factory.assert_called_once_with(
        str(tmp_path), subfolder="latent_upsampler", torch_dtype=torch.bfloat16, local_files_only=True
    )
    # A snapshot without the upsampler folder, and no snapshot at all, both name the setup guide.
    snapshot.return_value = str(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="Install the Layout to Render upsampler"):
        engine.upsampler_source()
    from huggingface_hub.errors import LocalEntryNotFoundError

    snapshot.side_effect = LocalEntryNotFoundError("not cached")
    with pytest.raises(ValueError, match="Install the Layout to Render upsampler"):
        engine.upsampler_source()
    assert engine.upsample("vae", "model") == "upsample pipeline"
    scheduler = engine.scheduler({})
    sample, velocity = torch.tensor([1.0]), torch.tensor([0.4])
    first = scheduler.step(velocity, 1, sample, return_dict=False)[0]
    assert first.item() == pytest.approx(0.6 * (0.5 / 0.75) * 0.75 + 0.25 * (0.5 / 0.75))
    assert scheduler.step(velocity, 0.5, sample).prev_sample.item() == pytest.approx(0.8)
