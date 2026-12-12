"""What a clip costs, before it runs.

A program that plans a queue reads this figure with the settings that the clip will run
with. It reads the model's `VideoEstimate` only, so it loads no weights. The figure is
provisional: its constants come from a handful of runs on one machine, and the first step of
a clip moves with the machine's memory, so two runs of one clip can differ by a quarter.
"""

from dataclasses import dataclass, replace

from studio.l1_entities.estimate_stages import Stage, split
from studio.l1_entities.video_capabilities import VideoAdapter, VideoEstimate

# A latent token covers 32 x 32 pixels, and a latent frame covers 8 frames after the first.
TOKEN_SIDE = 32
FRAMES_PER_LATENT = 8
# The H3 and Flash clips run at 24 fps; a model that sets `mux_seconds` uses this.
FRAMES_PER_SECOND = 24
# The steps that the runner asks for: the distilled path, the guided path of an audio track
# or a keyframe on 2.3, and an effect, with the refinement of an effect that conditions stage 2.
DISTILLED_STEPS = (8, 3)
GUIDED_STEPS = (30, 3)
EDIT_STEPS = 8
REFINE_STEPS = 3
FAST_MODE = "Fast mode speedup"
PICTURES = "Pictures"
# Media no fit holds yet. A plan that carries one names it here and gives no seconds,
# rather than price the run as if it were absent.
REFERENCE_CLIPS = "Reference clips"
AUDIO_REFERENCES = "Audio references"
SOURCE_CLIP = "Source clip"
TRACK_ROLE = "Track role"
PROMPT_PASS = "prompt pass"


@dataclass(frozen=True)
class ClipEstimate:
    """The seconds that a clip costs, in the shape of an image estimate.

    `basis` is "provisional" when the model declares a `VideoEstimate`, and "unavailable"
    when it does not. The seconds are then None. `setup_seconds` is the fixed part of the
    clip, and `per_item_seconds` the rest. Both are rounded so that they add up to
    `total_seconds`, which is to the nearest 10 s. `excludes` names the time that the figure
    does not hold. The other fields mean what they mean on an image estimate; the computed
    stage is "generation".
    """

    basis: str
    steps: int
    width: int
    height: int
    reference_count: int
    per_item_seconds: float | None = None
    setup_seconds: float | None = None
    total_seconds: float | None = None
    excludes: tuple[str, ...] = ()
    stages: tuple[Stage, ...] = ()
    load_seconds: float | None = None
    resident: bool | None = None
    with_load_seconds: float | None = None
    may_add: tuple[Stage, ...] = ()


def estimate_clip(
    model: VideoEstimate | None,
    width: int,
    height: int,
    num_frames: int,
    *,
    references: int = 0,
    pictures: int = 0,
    loras: int = 0,
    audio: bool = False,
    enhance: bool = True,
    fast_mode: bool = False,
    adapter: VideoAdapter | None = None,
    forwards: int = 0,
    source: bool = False,
    source_frames: int = 0,
) -> ClipEstimate:
    """The estimate of one clip. `adapter` is the effect of an Edit, and None for Generate.

    Fast mode uses `fast_forwards` when the model sets it. A model without that count keeps
    the default speed, so the figure names the saving in its excludes. `forwards` is a picked
    LoRA's own count of transformer calls, which replaces the model's. A model without
    `picture_tokens` has no cost for a picture, so the figure names the pictures there too.
    `source` adds a sized source on a model that sets `source_edge`, and nothing on another.
    `source_frames` is the source's own length when it differs from the clip's, as an extend's
    does; 0 takes the clip's.
    """
    guided = adapter is None and (audio or (references > 0 and model is not None and model.guided_with_references))
    fast = model is not None and fast_mode and model.fast_forwards > 0
    if fast and model is not None:
        model = replace(model, forwards=model.fast_forwards)
    if forwards and model is not None:
        model = replace(model, forwards=forwards)
    steps = forwards or _steps(model, adapter, guided)
    if model is None:
        return ClipEstimate("unavailable", steps, width, height, references)
    count = tokens(width, height, num_frames)
    if adapter is None:
        setup = model.fixed_seconds - (0.0 if enhance else model.enhance_seconds)
        extra = 0.0 if audio else pictures * model.picture_tokens
        sourced = source_tokens(model, width, height, source_frames or num_frames) if source else 0.0
        if sourced:
            latent_frames = (num_frames - 1) // FRAMES_PER_LATENT + 1
            extra += model.source_rows[0] * latent_frames + model.source_rows[1] * sourced
        clip = setup + model.scale * model.pack_factor * run_seconds(model, width, height, num_frames, extra)
        clip *= model.guided_factor if guided else 1.0
        clip += model.source_seconds[0] + model.source_seconds[1] * sourced if sourced else 0.0
    else:
        # An edit is never enhanced, so its floor is the loads alone. The effect's factor scales
        # the fit only: an effect that samples faster still loads the same weights.
        setup = model.fixed_seconds - model.enhance_seconds
        if model.edit_setup_seconds is not None:
            setup = model.edit_setup_seconds
        if adapter.seconds is not None:
            overhead, step_cost, exponent = adapter.seconds
            setup = overhead
            clip = overhead + step_cost * count**exponent
        else:
            clip = max(setup, (model.edit[0] + model.edit[1] * count) * adapter.cost_factor)
    total = _tens(clip + loras * model.lora_seconds)
    fixed = min(_tens(setup), total)
    unmeasured = pictures and not model.picture_tokens
    excludes = model.excludes + ((FAST_MODE,) if fast_mode and not fast else ()) + ((PICTURES,) if unmeasured else ())
    return ClipEstimate(
        "provisional",
        steps,
        width,
        height,
        references,
        float(total - fixed),
        float(fixed),
        float(total),
        excludes,
        stages=split(_fixed_parts(model, adapter is None and enhance), setup, float(fixed), "generation", float(total)),
    )


def _fixed_parts(model: VideoEstimate, enhanced: bool) -> tuple[Stage, ...]:
    """The declared parts of a clip's fixed cost. The parts split the cost without the prompt
    pass, so the pass joins them as its own stage when this clip pays for it. An edit is
    never enhanced."""
    if not model.fixed_parts:
        return ()
    if not enhanced or not model.enhance_seconds:
        return model.fixed_parts
    return (*model.fixed_parts, Stage(PROMPT_PASS, model.enhance_seconds))


def run_seconds(model: VideoEstimate, width: int, height: int, num_frames: int, extra: float = 0.0) -> float:
    """The seconds of the fit for a Generate run: the loads, the steps of stage 1 on a quarter
    of the tokens, the steps of stage 2 on all of them, and the decode. The first step of
    stage 1 counts with the loads, so stage 1 times one step fewer. A model with one stage
    takes its own count of steps on all the tokens. `extra` is the thousands of tokens that
    the clip's pictures add to each step of stage 2; the decode does not see them. `mux_seconds`
    grows with the seconds of the clip."""
    count = tokens(width, height, num_frames)
    quarter = count / 4
    step_1 = model.stage_1[0] * quarter + model.stage_1[1] * quarter**2
    rows = count + extra
    step_2 = model.stage_2[0] * rows + model.stage_2[1] * rows**2
    pixels, factor = model.large_canvas
    step_2 *= factor if pixels and width * height > pixels else 1.0
    decode = max(0.0, model.decode[0] + model.decode[1] * num_frames * width * height / 1e6)
    mux = model.mux_seconds * num_frames / FRAMES_PER_SECOND
    if model.forwards:
        return model.load[0] + model.load[1] * count + model.forwards * step_2 + decode + mux
    first, second = DISTILLED_STEPS
    return model.load[0] + model.load[1] * count + (first - 1) * step_1 + second * step_2 + decode + mux


def source_tokens(model: VideoEstimate, width: int, height: int, num_frames: int) -> float:
    """The thousands of tokens of a sized source on the model's `source_edge`, never above the
    clip's own short edge. The plan sees neither the source's shape nor its length, so it takes
    both from the clip: the run cuts the source to the clip's length, and a source of another
    shape keeps the same short edge. diffusers' canvas rule caps the area at 768 x 1344 for a 768
    edge, the same shape of cap at any edge, so a 16:9 source keeps its short edge and loses a
    little of its long side. A model whose engine reads the source on its own canvas sets
    `source_area` to 0, and the source keeps the clip's shape."""
    if not model.source_edge:
        return 0.0
    num_frames = min(num_frames, model.source_frames) if model.source_frames else num_frames
    edge = min(model.source_edge, width, height)
    long_side = edge * max(width, height) / min(width, height)
    long_side = min(long_side, edge * model.source_area) if model.source_area else long_side
    return tokens(int(long_side), edge, num_frames)


def tokens(width: int, height: int, num_frames: int) -> float:
    """The thousands of latent tokens of a clip of this size and length."""
    latent_frames = (num_frames - 1) // FRAMES_PER_LATENT + 1
    return latent_frames * (width // TOKEN_SIDE) * (height // TOKEN_SIDE) / 1000


def _steps(model: VideoEstimate | None, adapter: VideoAdapter | None, guided: bool) -> int:
    if adapter is not None:
        return EDIT_STEPS + (REFINE_STEPS if adapter.stage_2_conditioning else 0)
    if model is not None and model.forwards:
        return model.forwards
    return sum(GUIDED_STEPS if guided else DISTILLED_STEPS)


def _tens(seconds: float) -> int:
    """The nearest 10 s. Python's round() takes a half to even."""
    return round(seconds / 10) * 10
