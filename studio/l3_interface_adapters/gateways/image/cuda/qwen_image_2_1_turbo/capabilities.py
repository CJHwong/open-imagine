"""What Qwen-Image-2.1 offers when it runs on a CUDA GPU.

The same checkpoints as `qwen_image_2_1` and `qwen_image_2_1_turbo`, on a different engine. The form is
the shared Qwen form, with the differences this engine forces.

Both modes run the same checkpoint and the same pipeline. The 2.1 pipeline conditions on
images itself: the Qwen3-VL text encoder reads them as vision context and the VAE
prepends their latents to the noise, so an edit needs no second checkpoint. Generate
starts from one picture or none, the same as on MLX; Edit takes one to ten.

Edit runs the Turbo eight-step schedule and the model's own guidance of 1, because the
checkpoint is distilled and the pipeline is the same one.

Edit offers no Looks and three templates: the ones that changed the picture when the aids
were sampled on this engine's path. PROMPT_EVALUATION.md beside this file holds the verdicts.
"""

from dataclasses import replace

from studio.l1_entities.capabilities import Capabilities, Estimate, ModeSpec
from studio.l3_interface_adapters.gateways.image.qwen_runtime.prompt_aids import GENERATE_LOOKS
from studio.l3_interface_adapters.gateways.image.shared.qwen_image_controls import (
    CFG,
    EDIT_TEMPLATES,
    MAX_BATCH,
    MAX_REFERENCES,
    NEGATIVE,
    RESOLUTION,
    generate_mode,
    steps_param,
)
from studio.l3_interface_adapters.gateways.prompt_aids import pick_looks, pick_templates

# The Turbo checkpoint samples eight steps on its own schedule, and it is meant to be
# sampled without guidance, so 1.0 is the default the form opens on. The pipeline runs the
# checkpoint's eight-node table whatever step count it is asked for, so the count is fixed at
# eight, as on MLX: a count the run ignores would make the estimate and the strength hint wrong.
TURBO_STEPS = steps_param(8, 8, 8)

# Generate offers the shared templates and every shared Look but one. They were sampled on
# these weights through the MLX engine, and on this engine on 2026-12-12 in two runs that
# covered all 31 Looks: all 7 templates and 30 Looks worked. Deep focus left the street behind
# the subject as soft as the bare control did, so Camera offers the other five.
NOT_OFFERED = {("Camera", "Deep focus")}
TURBO_LOOKS = pick_looks(
    GENERATE_LOOKS,
    {row.name: tuple(name for name, _ in row.options if (row.name, name) not in NOT_OFFERED) for row in GENERATE_LOOKS},
)
#
# The measured cost, DGX Spark GB10, bf16 weights, eight steps, guidance 1, one operation
# at a time through the studio API on 2026-11-15. Warm runs, one run of each size unless the
# count says otherwise:
#
#   Generate   512x512 3.0 (2)   768x768 7.0 (2)   1024x1024 12.0 (2)   1328x1328 19.1
#   Edit       512 out, 1 ref 4.1 (2)   2 refs 4.2   4 refs 6.4   1344 out, 1 ref 28.2
#
# A line through the generate points gives 1.466 s per step at one megapixel with the pixel
# count to the power 0.91 and no fixed cost. It reads 3.3, 6.9, 11.7 and 19.2 s, so the worst
# error is 0.3 s. A free intercept reaches -1.6 s, which a request cannot pay, and gains 0.2 s
# of fit.
#
# The edit points hold two sizes and three reference counts. The line through the two sizes
# has a fixed cost of 0.21 s at an exponent of 1.0. The 0.91 of the generate fit would make
# that fixed cost -1.6 s, and the two sizes cannot separate the two, so the simpler exponent
# stands. One more reference reads as 0.17 times the step cost: the 4-reference point alone
# gives 0.19 and the 2-reference point 0.03, and the middle value reads 4.8 and 6.2 s against
# 4.2 and 6.4 s.
#
# An NVFP4 build was measured on 2026-11-15 and its entry was dropped the same day: it ran
# 512 3.0, 768 6.0, 1024 11.0, 1328 18.1, and an edit at 512 out in 3.1 and at 1344 out in
# 25.2. That is 5 to 14% for visible grain and 4.7 GiB of memory, which does not pay. The
# rows are in docs/reference/measured-memory-and-time.md.
#
# Refit on 2026-11-19 once the transformer was compiled, from warm studio runs: generate 512
# 2.3, 768 5.1, 1024 9.0, 1328 15.4 s; edit 1024 out with 1, 2, 4, 8 and 10 references 12.5,
# 15.8, 22.6, 37.6 and 46.2 s, 512 out 2.7, 768 out 7.3, 1344 out 22.8 s. Generate reads within
# 0.1 s, edit within 1.5 s. The figures are a guide, not a promise.
GENERATE_ESTIMATE = Estimate(1.056, 1.033, 0.183, overhead_per_image=True)
EDIT_ESTIMATE = Estimate(1.503, 1.093, 0.0, overhead_per_image=True, per_reference=0.281)


# A run from a starting picture runs only the steps its strength keeps, and adds one VAE
# encode of the picture. Measured on 2026-11-23, DGX Spark GB10, bf16 and compiled, warm, one
# picture at a time through the studio API, three runs of each, which agreed within 0.05 s:
#
#   seconds          512x512   768x768   1024x1024
#   strength 0.4       2.28      4.38       7.15      (five of eight steps)
#   strength 0.75      1.63      2.82       4.35      (two of eight steps)
#   no picture         2.3       5.1        9.1       (the generate fit's own points)
#
# The fixed cost grows with the frame, because the encode and the decode both do, and the
# fit has one fixed cost. A least-squares fit over the six points errs by 0.34 s at the
# smallest (+21%) and 0.41 s at the largest (-9%). The figures are a guide, not a promise.
GENERATE_REFERENCE_ESTIMATE = Estimate(1.146, 1.407, 1.645, overhead_per_image=True, strength_scales_steps=True)

# The shared Generate: the sizes with Match, strength, and one starting picture.
TURBO_GENERATE = replace(generate_mode(TURBO_STEPS, GENERATE_ESTIMATE, GENERATE_REFERENCE_ESTIMATE), looks=TURBO_LOOKS)


TURBO_EDIT = ModeSpec(
    avoid_reference_seed=True,
    id="edit",
    label="Edit",
    # The Mac's edit control: diffusers 0.43.0 runs true CFG only above 1 with a negative
    # (pipeline_qwenimage21.py:678), as mflux does, so a scale below 1 was the same as 1.
    # Spark Edit took `guidance` before it took `cfg`, so an older caller's `guidance` still
    # counts when the request sends no `cfg`.
    params=(RESOLUTION, TURBO_STEPS, replace(CFG, former_id="guidance"), NEGATIVE),
    min_references=1,
    # The family's reference limit, the same one the MLX backends offer. Several
    # references are one conditioning set for the pipeline, not one run each.
    max_references=MAX_REFERENCES,
    prompt_hint="For example: make it night, with the lights on",
    prompt_required="An edit instruction is required.",
    # Sampled on this engine on 2026-12-12, at the form's own cfg of 1.0: these three changed
    # the picture as asked. No edit Look did, though all of them work through MLX, and neither
    # did the other five templates. PROMPT_EVALUATION.md beside this file holds the table.
    templates=pick_templates(EDIT_TEMPLATES, ("Change a color or material", "Add text", "Add an object")),
    # The page sends a marked region as one more reference: an opaque mask whose colours name
    # the areas, and a sentence that names each area by its colour. This child passes every
    # reference to the pipeline as vision context, the same as the MLX engine, so the mask needs
    # no engine code. The figure that offers it here is this engine's own; PROMPT_EVALUATION.md
    # beside this file holds it.
    region_marking=True,
    # Each reference is edited on its own through the one-reference call measured above, so a
    # batch adds runs and not a new engine path.
    each_reference=True,
)


def qwen21_cuda_capabilities(badge: str) -> Capabilities:
    return Capabilities(
        backend_id="qwen_image_2_1_turbo",
        name="Qwen-Image-2.1-Turbo",
        badge=badge,
        modes=(
            TURBO_GENERATE,
            replace(TURBO_EDIT, estimate=EDIT_ESTIMATE),
        ),
        max_batch=MAX_BATCH,
        description="Qwen's own accelerated checkpoint: eight steps for generation and edits with up to 10 references.",
        engine="cuda",
    )
