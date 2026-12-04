"""Layout to Render on the resident LTX CUDA components."""

from functools import wraps
from pathlib import Path
from types import SimpleNamespace

UPSAMPLER_REPOSITORY = "Lightricks/LTX-2.5-Diffusers"
UPSAMPLER_REVISION = "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"
"""The base repository commit whose `latent_upsampler` Layout to Render reads."""


def runtime():
    """Load the engine modules inside its isolated child environment."""
    import torch
    from diffusers import LTX2InContextPipeline, LTX2LatentUpsamplePipeline, LTX2LatentUpsamplerModel
    from diffusers.pipelines.ltx2 import LTX2VideoCondition
    from diffusers.pipelines.ltx2.pipeline_ltx2_ic_lora import LTX2ReferenceCondition
    from diffusers.pipelines.ltx2.utils import DISTILLED_SIGMA_VALUES, STAGE_2_DISTILLED_SIGMA_VALUES
    from diffusers.schedulers.scheduling_flow_match_euler_discrete import FlowMatchEulerDiscreteScheduler
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    class AncestralScheduler(FlowMatchEulerDiscreteScheduler):
        """Rectified-flow ancestral update used by the Layout recipe."""

        def step(self, model_output, timestep, sample, *args, return_dict=True, **kwargs):
            if self.step_index is None:
                self._init_step_index(timestep)
            sigma = float(self.sigmas[self.step_index])
            next_sigma = float(self.sigmas[self.step_index + 1])
            denoised = sample.float() - sigma * model_output.float()
            result = denoised
            if next_sigma:
                down = next_sigma * next_sigma / sigma
                ratio = down / sigma
                result = ratio * sample.float() + (1.0 - ratio) * denoised
                alpha_next, alpha_down = 1.0 - next_sigma, 1.0 - down
                noise_scale = max(next_sigma**2 - down**2 * alpha_next**2 / alpha_down**2, 0.0) ** 0.5
                result = (alpha_next / alpha_down) * result + torch.randn_like(result) * noise_scale
            self._step_index += 1
            result = result.to(model_output.dtype)
            if return_dict:
                from diffusers.schedulers.scheduling_flow_match_euler_discrete import (
                    FlowMatchEulerDiscreteSchedulerOutput,
                )

                return FlowMatchEulerDiscreteSchedulerOutput(prev_sample=result)
            return (result,)

    def upsampler_source():
        # Checked before stage one, so a missing upsampler costs no GPU time.
        try:
            model = snapshot_download(
                UPSAMPLER_REPOSITORY,
                revision=UPSAMPLER_REVISION,
                local_files_only=True,
            )
        except LocalEntryNotFoundError:
            model = None
        if model is None or not (Path(model) / "latent_upsampler" / "config.json").is_file():
            raise ValueError("Install the Layout to Render upsampler from the LTX CUDA setup guide before editing.")
        return model

    def upsampler(model):
        return LTX2LatentUpsamplerModel.from_pretrained(
            model, subfolder="latent_upsampler", torch_dtype=torch.bfloat16, local_files_only=True
        )

    return SimpleNamespace(
        # The constructor, not from_pipe: from_pipe casts the shared text encoder's float32
        # buffers, and a later Generate changes. ltx25_cuda_child.shared_components says why.
        editor=lambda pipe: LTX2InContextPipeline(
            **{name: component for name, component in pipe.components.items() if name != "duration_head"}
        ),
        scheduler=AncestralScheduler.from_config,
        condition=LTX2VideoCondition,
        reference=LTX2ReferenceCondition,
        upsampler_source=upsampler_source,
        upsampler=upsampler,
        upsample=lambda vae, model: LTX2LatentUpsamplePipeline(vae=vae, latent_upsampler=model),
        seed=torch.manual_seed,
        sigmas=DISTILLED_SIGMA_VALUES,
        refine_sigmas=STAGE_2_DISTILLED_SIGMA_VALUES,
    )


def virtual_look_coordinates(editor):
    """Place the appended look image before the first generated frame."""
    original = editor._prepare_keyframe_coords

    @wraps(original)
    def coordinates(*args, **kwargs):
        kwargs["pixel_frame_idx"] = -1
        return original(*args, **kwargs)

    editor._prepare_keyframe_coords = coordinates


def layout_edit(pipe, edit, arguments, weight, frames, install, move):
    """Render a Layout edit. The look is the sole item in arguments['conditions'].

    `install` loads the adapter through ordinary memory, and `move` stages the upsampler
    the same way; the child passes both, so this module runs in the same process without
    reading the script again.
    """
    engine = runtime()
    source = engine.upsampler_source()
    engine.seed(arguments["generator"].initial_seed())
    editor = engine.editor(pipe)
    editor.scheduler = engine.scheduler(editor.scheduler.config)
    virtual_look_coordinates(editor)
    height, width = arguments["height"], arguments["width"]
    common = dict(arguments)
    look = common["conditions"][0]
    common["conditions"] = [engine.condition(frames=look.frames, index=1, strength=look.strength, crf=0)]
    for name in ("height", "width", "output_type", "return_dict"):
        common.pop(name, None)
    reference = [engine.reference(frames=frames, strength=1.0)]
    guidance = dict(
        guidance_scale=1.0,
        stg_scale=0.0,
        modality_scale=1.0,
        guidance_rescale=0.0,
        audio_guidance_scale=1.0,
        audio_stg_scale=0.0,
        audio_modality_scale=1.0,
        audio_guidance_rescale=0.0,
    )
    try:
        install(editor, weight, "layout")
        editor.set_adapters("layout", edit["strength"])
        video, audio = editor(
            **common,
            **guidance,
            height=height // 2,
            width=width // 2,
            reference_conditions=reference,
            reference_downscale_factor=1,
            sigmas=engine.sigmas,
            output_type="latent",
            return_dict=False,
        )
        model = engine.upsampler(source)
        move(model, editor._execution_device)
        upsample = engine.upsample(editor.vae, model)
        video = upsample(latents=video, latents_normalized=False, output_type="latent", return_dict=False)[0]
        del upsample, model
        callback = common.get("callback_on_step_end")
        if callback is not None:

            def refine_progress(pipeline, index, timestep, values):
                return callback(pipeline, index + len(engine.sigmas), timestep, values)

            common["callback_on_step_end"] = refine_progress
        return editor(
            **common,
            **guidance,
            height=height,
            width=width,
            reference_conditions=reference,
            reference_downscale_factor=1,
            latents=video,
            audio_latents=audio,
            sigmas=engine.refine_sigmas,
            output_type=arguments.get("output_type", "np"),
            return_dict=False,
        )
    finally:
        editor.unload_lora_weights()
