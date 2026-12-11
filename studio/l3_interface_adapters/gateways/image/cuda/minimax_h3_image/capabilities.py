"""MiniMax H3-Image on a CUDA GPU: six fixed steps, generation and edits.

The sizes and the step count are the model's, copied from the MLX backend's table because
a backend may not import another backend. The pipeline conditions on reference images
itself: passing `image` runs its image-conditioned blocks, which resize the references for
the vae and for the text encoder, and the prompt names them `<Picture 1>`, `<Picture 2>`.
So an edit needs no second checkpoint and no second load.

The Looks and templates are the ones that worked when the aids were sampled on this engine.
PROMPT_EVALUATION.md beside this file holds the verdicts.
"""

from dataclasses import replace

from studio.l1_entities.capabilities import Capabilities, Choice, Estimate, ModeSpec, ParamSpec
from studio.l3_interface_adapters.gateways.image.qwen_runtime.prompt_aids import (
    EDIT_LOOKS as EDIT_LOOK_CATALOG,
)
from studio.l3_interface_adapters.gateways.image.qwen_runtime.prompt_aids import (
    pick_looks,
    pick_templates,
)
from studio.l3_interface_adapters.gateways.prompt_aids import pick_looks as pick_from_catalog

# Sampled on this engine on 2026-12-12. A row keeps the Mac's picks only when every option
# tested in it worked here; a row with a failed option keeps only its tested options that
# worked. Color is out: Warm and Cool both turned the photo into an illustration.
LOOKS = pick_looks(
    {
        "Medium": ("Watercolor", "3D render", "Skeleton"),
        "Film": ("Portra 400", "Ektachrome", "Black and white"),
        "Light": ("Golden hour", "Studio", "Night with neon"),
        "Camera": ("Close-up 85mm", "Wide 24mm"),
        "Room for text": ("Left",),
        "Realism": ("Real person",),
        "Portrait": ("Over the shoulder", "Candid glance"),
    }
)
# Telephoto kept the source framing, so Lens offers only Shallow depth, the one that worked.
# Retouch is out: its sentence names a marked area, this model takes no mask, and the sample
# ran it with that clause cut, so the sentence the page sends was never tested here.
EDIT_LOOKS = pick_from_catalog(
    EDIT_LOOK_CATALOG,
    {
        "Exposure": ("Brighter", "Darker"),
        "White balance": ("Cooler", "Warmer"),
        "Grade": ("Teal and orange", "Muted filmic"),
        "Lens": ("Shallow depth",),
        "Finish": ("Film grain", "Vignette", "Halation"),
    },
)
# Every template the Mac offers worked here too.
TEMPLATES = pick_templates(
    ("Portrait photo", "Product shot", "Landscape", "Poster with text", "Illustration", "Deadpan absurdity", "Banner")
)
EDIT_TEMPLATES = pick_templates(
    ("Replace the background", "Add text", "Add an object", "Turn into a skeleton", "Turn into a pose figure")
)

# The engine takes sides that are multiples of 32, from 256 to 4096.
GRID = 32
SIZES = (
    ("1024 x 1024", 1024, 1024),
    ("2048 x 2048", 2048, 2048),
    ("1024 x 576 (16:9)", 1024, 576),
    ("1536 x 864 (16:9)", 1536, 864),
    ("2560 x 1440 (16:9)", 2560, 1440),
    ("576 x 1024 (9:16)", 576, 1024),
    ("864 x 1536 (9:16)", 864, 1536),
    ("1440 x 2560 (9:16)", 1440, 2560),
    ("1152 x 864 (4:3)", 1152, 864),
    ("2304 x 1728 (4:3)", 2304, 1728),
    ("864 x 1152 (3:4)", 864, 1152),
    ("1728 x 2304 (3:4)", 1728, 2304),
)
SIZE = ParamSpec("size", "choice", "1024x1024", choices=tuple(Choice(f"{w}x{h}", label) for label, w, h in SIZES))
# The checkpoint is distilled to six steps and the engine has no other schedule.
STEP_COUNT = 6
STEPS = ParamSpec("steps", "number", STEP_COUNT, minimum=STEP_COUNT, maximum=STEP_COUNT, integer=True, step=1)

MATCH = "match"
EDIT_SIZE = ParamSpec(
    "size",
    "choice",
    MATCH,
    match_first_reference_dimensions=True,
    choices=(
        *(Choice(f"{w}x{h}", label) for label, w, h in SIZES),
        Choice(MATCH, "Match first reference dimensions (256 to 4096 per side, up to 4 MP, 4:1)"),
    ),
)
# The engine takes 16. Do not advertise more than the measurement reached.
MAX_REFERENCES = 4

# The engine resizes each reference's short edge into 1024 to 2048 and attends to every one of
# its pixels, so a step costs by the output's pixels plus the references'. Each reference also
# pays a fixed encode. Measured on the DGX Spark on 2026-12-07 through the Studio API, resident
# child, six steps, warm (a first run after a load adds 41 to 45 s on fp8, 57 to 61 s on the
# mixed build). Each figure is the mean of two runs where two ran. "held" rows were named before
# the fit and kept out of it.
#                                   fp8 s  fit     mixed s  fit
# generate 1024 x 576                 2.69   2.70     3.90   3.92
# generate 1024 x 1024                4.50   4.27     6.12   6.34
# generate 1152 x 864                 4.02   4.07     6.25   6.06
# generate 864 x 1536 (held)          5.21   5.36     7.85   7.75
# generate 1536 x 864 (held)          5.30   5.36     7.70   7.75
# generate 2048 x 2048               21.20  20.40    21.97  21.14
# generate 2560 x 1440               16.68  17.34    18.15  18.87
# edit 1024, one ref at 1024         15.42  17.8     18.36  18.1
# edit 1024, two at 1024 (held)      36.47  32.7     31.13  32.3
# edit 1024, four at 1024            77.23  65.4     60.51  61.8
# edit 1024, one at 2048             51.27  45.0     40.34  38.5
# edit 1024 x 576, one at 2048       44.62  40.5     36.65  35.4
# edit match 1536 x 864 (held)       33.32  26.3     28.83  24.8
# edit 2048, one at 2048             76.36  79.1     58.43  61.6
# edit 2048, four at 2048           249.50 278.5    202.85 191.1
# NVFP4 keeps its 2026-11-16 fit through one 512 reference; no run measured it since.
FP8_GENERATE_ESTIMATE = Estimate(0.451, 1.360, 1.38, overhead_per_image=True)
FP8_EDIT_ESTIMATE = Estimate(
    0.668, 1.360, 0.0, overhead_per_image=True, reference_short_edge=(1024, 2048), per_reference_seconds=6.80
)
MIXED_GENERATE_ESTIMATE = Estimate(0.957, 0.898, 0.35, overhead_per_image=True)
MIXED_EDIT_ESTIMATE = Estimate(
    0.715, 1.190, 0.0, overhead_per_image=True, reference_short_edge=(1024, 2048), per_reference_seconds=7.75
)
NVFP4_GENERATE_ESTIMATE = Estimate(0.693, 1.0, 16.86, overhead_per_image=True)
NVFP4_EDIT_ESTIMATE = Estimate(0.686, 1.0, 27.02, overhead_per_image=True, per_reference=2.584)
ESTIMATES = {
    "fp8": (FP8_GENERATE_ESTIMATE, FP8_EDIT_ESTIMATE),
    "fp8-encoder": (MIXED_GENERATE_ESTIMATE, MIXED_EDIT_ESTIMATE),
    "nvfp4": (NVFP4_GENERATE_ESTIMATE, NVFP4_EDIT_ESTIMATE),
}


GENERATE = ModeSpec(
    id="generate",
    label="Generate",
    params=(SIZE, STEPS),
    prompt_hint="Describe the image. Put any text you want rendered in quotes.",
    looks=LOOKS,
    templates=TEMPLATES,
)

EDIT = ModeSpec(
    id="edit",
    label="Edit",
    params=(EDIT_SIZE, STEPS),
    min_references=1,
    max_references=MAX_REFERENCES,
    prompt_hint="Say what to change. Name a reference as <Picture 1>, <Picture 2>, in the order you added them.",
    prompt_required="An edit instruction is required.",
    looks=EDIT_LOOKS,
    templates=EDIT_TEMPLATES,
)


# backend id -> what sets the build apart in the picker, which shows no badge.
DESCRIPTIONS = {
    "minimax_h3_image": "A 33B model known for close instruction following: six steps up to 4.2 MP, and edits from up to 4 references.",
}


def minimax_h3_image_cuda_capabilities(
    backend_id: str = "minimax_h3_image", name: str = "MiniMax H3-Image", badge: str = "fp8"
) -> Capabilities:
    """The record for one build. A build no run measured takes the fp8 figures."""
    generate_estimate, edit_estimate = ESTIMATES.get(badge, ESTIMATES["fp8"])
    return Capabilities(
        backend_id=backend_id,
        name=name,
        badge=badge,
        modes=(
            replace(GENERATE, estimate=generate_estimate),
            replace(EDIT, estimate=edit_estimate),
        ),
        # A batch is a chain of single runs in the resident child, as on the Mac.
        max_batch=4,
        description=DESCRIPTIONS.get(backend_id, DESCRIPTIONS["minimax_h3_image"]),
        engine="cuda",
    )
