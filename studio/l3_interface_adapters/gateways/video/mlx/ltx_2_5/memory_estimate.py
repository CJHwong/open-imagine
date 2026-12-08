"""Calibrated memory estimate for ltx25. No engine is loaded."""

from collections.abc import Mapping

from studio.l1_entities.video_estimate import tokens
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.memory.inputs import (
    _positive_integer,
)

GIB = 1024**3

# The 384 square, 25 frame LTX run used 25 GiB of system headroom. A 1920 by
# 1088, 97 frame run stayed within 64 GiB. Keep 10 GiB for host overhead there.
#
# Measured again on 2026-11-12, office M5 Pro, 64 GiB, one seed per case, through
# the studio's own API, with free memory and the process tree sampled once a
# second. Drop is the fall in free memory; footprint is the whole server tree.
#
#   case                              drop GiB   footprint GiB   seconds
#   384x384x25                         21.33       49.04          26.2
#   768x768x97                         12.80       51.04         135.1
#   1280x704x97                        14.08       53.04         269.2
#   1920x1088x97                       14.08       59.04         750.9
#   frames 25 / 49 / 121 at 768        15.36 / 13.44 / 15.36   59.4 / 88.7 / 200.6
#   keyframes 1 / 2 / 4 / 8 at 768     16.64 / 16.64 / 18.35 / 18.56
#                                      162.3 / 171.4 / 199.7 / 245.9
#   fast 768x768x121                   20.48       51.04         149.1
#   no-enhance 768x768x97              21.76       51.04         160.3
#   audio 768x768x97                   24.96       58.04         849.1
#
# The drop of the large case is small because its weights were already in the
# server. The footprint is the figure that approaches the machine's limit, and
# the largest was 59.04 GiB. A line from 25 GiB at 384x384x25 to a 54 GiB ceiling at
# 1920x1088x97 charged the prompt pass until 2026-12-07; the rows below replaced it.
#
# Measured on 2026-12-03, office M5 Pro, through the studio API, each case from released
# models. The figure is the process tree's `phys_footprint` peak less the 13 GiB the idle
# studio process held before it.
#
#   case                              above idle GiB   formula GiB   seconds
#   768x448x121                          24.0             30.4         95.7
#   768x448x97, one keyframe             26.0             29.2         87.8
#
# So the formula covers 121 frames. Keyframes raised the server's footprint by at most 8 GiB
# over the same clip without them: 8 keyframes at 768x768x97 with no enhance peaked at 32.07
# GiB against 24.07 (docs/reference/measured-memory-and-time.md). Keyframes add 8 GiB, and
# only up to the 768 by 768 by 97 frame shape, the largest one measured with keyframes.
LTX_SMALL_TOKENS = tokens(384, 384, 25)
LTX_MAX_FRAMES = 361
# Keyframes were measured on clips of up to 97 frames.
LTX_KEYFRAME_MAX_FRAMES = 121
LTX_KEYFRAME_MEASURED_FRAMES = 97
LTX_MAX_KEYFRAMES = 8
LTX_KEYFRAME_GIB = 8.0
LTX_KEYFRAME_TOKENS = tokens(768, 768, 97)

# Without the prompt pass, and the variants, measured on the office M5 Pro, 64 GiB, the q8 pack,
# through the studio API with the check off, each case from released models. The figure is the
# peak of the process tree's `phys_footprint`, which does not follow free memory the way the
# drop does. The tree held under 0.1 GiB before each case.
#
#   enhance off, 2026-12-07 (#218 time fit)      peak GiB     line GiB
#   384x384x25                                    22.00        22.10
#   768x448x49                                    22.65        22.92
#   768x768x49                                    23.66        23.69
#   768x768x121                                   24.15        26.07
#   1280x704x97                                   25.81        27.10
#   1920x1088x49                                  26.76        28.40
#
#   variant, enhance on, 2026-12-07              peak GiB     above the line
#   fast 384x384x25 / 1280x704x97                 22.11 / 24.75     +0.01 / -2.35
#   LoRA 1.71 GB 384x384x25 / 1280x704x97         23.97 / 27.72     +1.87 / +0.62
#   track (a2v) 384x384x25 / 768x448x49 / 1024x576x97   27.47 / 28.64 / 33.52
#   track, 2026-12-07: 768x768x121 / 768x448x241 / 1280x704x97   33.20 / 33.19 / 37.90
#
# The line is the upper hull of the enhance-off rows. Fast and the LoRA ran with the prompt pass
# on and peaked at most 1.87 GiB above that line, so the pass does not raise the peak by itself.
# Fast adds 0.1 GiB and a LoRA 2.0 GiB; neither ran with the pass off. The LoRA rows used the largest
# LTX-2.5 file on hand, 1.71 GB, so the 2.0 holds for a file up to that size. A track grows with
# the clip, so it has a line of its own: the upper hull of its rows, from 27.47 at 0.576 k tokens
# to 37.90 at 11.44 k. Its top moved with the rows below; it is now 1920x1088x105, 28.56 k.
# Past 121 frames, measured on 2026-12-07 the same way, enhance off and on:
#
#   case                 ktokens   off peak GiB   on peak GiB   line GiB
#   768x448x241           10.42       25.66          25.25        28.13
#   768x448x361           15.46       27.29          27.31        30.44
#   1024x576x361          26.50       31.74          31.58        35.52
#
# The peak follows the tokens, not the frames, and the prompt pass adds nothing there. Every row
# with the pass on, on the same footing (768x448x121 at 24.0, the variants above, these three),
# sits under the enhance-off line plus the margin, so a clip with the pass on pays that line too.
# Larger clips, the pass on, measured on 2026-12-07 the same way:
#
#   case                 ktokens   peak GiB   line GiB   track case          ktokens   peak GiB   line GiB
#   1280x704x241          27.28      32.28      35.88    1024x576x153          11.52      37.82      39.51
#   1920x1088x121         32.64      33.99      38.35    1024x576x241          17.86      39.96      45.59
#   1280x704x361          40.48      37.21      41.96    1280x704x193          22.00      38.24      49.57
#
# Both lines hold. The footprint charges compressed and swapped pages at their full size, so swap
# does not make a figure low. Keyframes were measured only without a variant, so keyframes with the
# pass off, Fast or a LoRA keep no figure.
#
# Measured on 2026-12-08 the same way, OrbStack's virtual machine stopped. Peak is the footprint's
# kernel ledger: the sampled peak, then each process's own peak. Own compressed is the part of the
# tree's memory macOS had compressed or swapped; free low is the lowest free plus inactive.
#
#   case                  ktokens   peak GiB        line GiB   own compressed   free low   seconds
#   1920x1088x153          40.80    37.29 / 38.21     42.10        7.08            17.52      982
#   1920x1088x193          51.00    41.43 / 42.38     46.80       24.86             7.57     1456
#   1920x1088x241          63.24    46.35 / 47.30     52.43       23.21             7.15     2048
#   track 1280x704x209     23.76    40.84 / 40.86     51.26        0.00            20.53     2204
#   track 1024x576x361     26.50    42.90 / 42.90     53.88        0.04            19.60     2329
#   track 1920x1088x97     26.52    37.89 / 38.75     53.91        0.00            21.73     2498
#   track 1920x1088x105    28.56    38.35 / 39.27     55.86       17.79            15.01     2755
#
# The line runs to 1920x1088x153, the largest clip that finished with free memory to spare.
# 1920x1088x193 and 241 finished under heavy memory compression, with about 7 GiB left and
# swap grown by 2.3 and 3.9 GB, which is not an acceptable workload, so they keep no figure
# though the line covers them. 1920x1088x265 was not run. The track's line runs to
# 1920x1088x105; 1024x576x361 was held out of that choice and sits 11 GiB under it. Its
# two rows at 26.5 k tokens differ by 4.2 GiB: the 361-frame clip carries a 15-second track, the
# 97-frame clip a 4-second one, so the track's length also moves its peak.
NO_ENHANCE_BASE_GIB = 22.1
NO_ENHANCE_GIB_PER_KTOKEN = 0.46
NO_ENHANCE_LAST_TOKENS = tokens(1920, 1088, 153)
FAST_GIB = 0.1
LORA_GIB = 2.0
TRACK_BASE_GIB = 27.5
TRACK_GIB_PER_KTOKEN = 0.96
TRACK_LAST_TOKENS = tokens(1920, 1088, 105)
MARGIN_GIB = 1.5

# Layout to Render, measured on 2026-12-07, office M5 Pro, 64 GiB, the q8 pack, the check off,
# a fresh studio per case. The drop is the fall in `vm_stat` free plus inactive pages from the
# submit, the figure admission reads; the tree's footprint is beside it, as a record only.
#
#   output          source           look        drop GiB              footprint GiB   seconds
#   512x320x49      768x448 2 s      768x448     31.59, 34.56, 36.65   n/a, 37.05, 37.07   42.8, 41.5, 40.3
#   768x448x49      768x448 2 s      768x448     42.07, 38.42          48.08, 49.33    79.9, 76.5
#   768x448x49      384x384 2 s      384x384     38.36                 47.85           71.8
#   768x448x49      1920x1088 2 s    1920x1088   36.74                 50.30           72.0
#   768x448x49      768x448 8 s      768x448     36.17                 50.18           77.1
#   768x448x49      768x448 2 s      1920x1088   36.91, 36.09 (held)   48.01, 46.08    71.6, 70.0
#   768x448x97      768x448 4 s      768x448     40.14, 37.91 (held)   50.09, 50.15    136.8, 130.9
#   1280x704x49     768x448 2 s      768x448     44.58, 43.73          50.64, 50.39    202.2, 200.5
#   1920x1088x49    768x448 2 s      768x448     52.54 at cancel       55.12           cancelled
#
# The drop is elastic: macOS compresses and swaps to give the run what is free, so the smallest
# canvas dropped 31.59 GiB at 45.55 GiB free and 36.65 at 52.87, and every run that finished
# kept at least 7.98 GiB free. A charge from these drops either refuses runs that finished, once
# the 8 GiB reserve sits on top, or is not safe, so the canvases up to 1280x704x49 stay without
# a figure. 1920x1088x49 did not finish: the watchdog cancelled it when free memory fell under
# 3 GiB, and the probe's lowest sample was 1.36 GiB. Every larger canvas takes, by policy, that
# run's drop at the cancel plus the 1.5 GiB margin, with or without a LoRA or Fast mode, neither
# of which was measured. For 1920x1088x49 that is a lower bound; for the canvases between, no run
# was made. No run was longer than 97 frames.
LAYOUT_ADAPTER = "layout-to-render"
LAYOUT_FINISHED_TOKENS = tokens(1280, 704, 49)
LAYOUT_UNFINISHED_GIB = 52.54 + 1.5


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode == "edit" and payload.get("adapter") == LAYOUT_ADAPTER:
        return _layout_peak_gib(payload)
    if mode != "generate" or payload.get("reference_count", 0):
        return None
    keyframes = _keyframes(payload.get("references"))
    token_count = _clip_tokens(payload)
    if keyframes is None or token_count is None:
        return None
    variant = payload.get("fast_mode") or payload.get("loras") or payload.get("enhance", True) is not True
    frames = _positive_integer(payload.get("num_frames", 25)) or 0
    if keyframes and (token_count > LTX_KEYFRAME_TOKENS or frames > LTX_KEYFRAME_MAX_FRAMES or variant):
        return None
    fast = FAST_GIB if payload.get("fast_mode") else 0.0
    lora = LORA_GIB if payload.get("loras") else 0.0
    track = bool(payload.get("audio") or payload.get("has_audio"))
    if track:
        figure = _track_peak_gib(token_count, keyframes, fast + lora)
    else:
        figure = _plain_peak_gib(token_count) + (LTX_KEYFRAME_GIB if keyframes else 0.0) + fast + lora
    # Fast and a LoRA ran only with the prompt pass on and without a track, and keyframes only up
    # to 97 frames. Past those rows the figure adds the measured shares, so it is a bound.
    inferred = (fast or lora) and (track or payload.get("enhance", True) is not True)
    if figure is not None and (inferred or (keyframes and frames > LTX_KEYFRAME_MEASURED_FRAMES)):
        return Bounded(figure)
    return figure


def _clip_tokens(payload: Mapping[str, object]) -> float | None:
    """The clip's latent tokens, or None for a clip above the line's top, 1920x1088x153."""
    width = _positive_integer(payload.get("width", 384))
    height = _positive_integer(payload.get("height", 384))
    frames = _positive_integer(payload.get("num_frames", 25))
    if width is None or height is None or frames is None:
        return None
    if max(width, height) > 1920 or width * height > 1920 * 1088 or frames > LTX_MAX_FRAMES:
        return None
    token_count = tokens(width, height, frames)
    return token_count if token_count <= NO_ENHANCE_LAST_TOKENS else None


def _plain_peak_gib(token_count: float) -> float:
    """The line without the prompt pass, with or without the pass. `_clip_tokens` stops it at the
    top, the largest clip that finished with free memory to spare."""
    above = max(0.0, token_count - LTX_SMALL_TOKENS)
    return round(NO_ENHANCE_BASE_GIB + NO_ENHANCE_GIB_PER_KTOKEN * above + MARGIN_GIB, 2)


def _track_peak_gib(token_count: float, keyframes: int, extra: float) -> float | None:
    """A track's own line, plus Fast and a LoRA. No row had a keyframe, a LoRA or a clip above the
    largest measured; a track with a LoRA takes the LoRA's 2.0 GiB unmeasured."""
    if keyframes or token_count > TRACK_LAST_TOKENS:
        return None
    above = max(0.0, token_count - LTX_SMALL_TOKENS)
    return round(TRACK_BASE_GIB + TRACK_GIB_PER_KTOKEN * above + MARGIN_GIB + extra, 2)


def fitted_peak_gib(
    width: int,
    height: int,
    frames: int,
    track: bool = False,
    fast: bool = False,
    lora: bool = False,
    keyframes: bool = False,
) -> float:
    """The measured line carried past its last row: the track's line for a clip drawn against a
    track, else the line without the prompt pass, which the rows past 121 frames show the pass does
    not raise. Fast, a LoRA and keyframes add their measured shares."""
    above = max(0.0, tokens(width, height, frames) - LTX_SMALL_TOKENS)
    if track:
        line = TRACK_BASE_GIB + TRACK_GIB_PER_KTOKEN * above
    else:
        line = NO_ENHANCE_BASE_GIB + NO_ENHANCE_GIB_PER_KTOKEN * above
    extra = (FAST_GIB if fast else 0.0) + (LORA_GIB if lora else 0.0) + (LTX_KEYFRAME_GIB if keyframes else 0.0)
    return line + MARGIN_GIB + extra


def ceiling_peak_gib(payload: Mapping[str, object]) -> float | None:
    """The fitted line of a generate, carried past its last measured row, or None for an edit or
    a shape it cannot read. It is an extrapolation, not a measured peak: admission uses it only to
    refuse a clip the calibrated machine can never hold, and the clip stays unmeasured otherwise.
    An edit has its own figures."""
    if str(payload.get("mode") or "generate") != "generate":
        return None
    width = _positive_integer(payload.get("width", 384))
    height = _positive_integer(payload.get("height", 384))
    frames = _positive_integer(payload.get("num_frames", 25))
    if width is None or height is None or frames is None:
        return None
    return fitted_peak_gib(
        width,
        height,
        frames,
        track=bool(payload.get("audio") or payload.get("has_audio")),
        fast=bool(payload.get("fast_mode")),
        lora=bool(payload.get("loras")),
        keyframes=bool(payload.get("references")),
    )


def _keyframes(references: object) -> int | None:
    """How many keyframes a clip carries, or None when it carries anything else or too many.
    A reference with no kind, or a null one, is a keyframe, as the video controller reads it."""
    if not references:
        return 0
    if not isinstance(references, list) or len(references) > LTX_MAX_KEYFRAMES:
        return None
    if not all(isinstance(item, Mapping) and item.get("kind") in (None, "keyframe") for item in references):
        return None
    return len(references)


def _layout_peak_gib(payload: Mapping[str, object]) -> float | None:
    """The charge of a Layout to Render run: none for the canvases that finished, and the
    unfinished run's lower bound above them. Only the output canvas counts, because the child
    fits the source clip to it."""
    width = _positive_integer(payload.get("width"))
    height = _positive_integer(payload.get("height"))
    frames = _positive_integer(payload.get("num_frames"))
    if width is None or height is None or frames is None:
        return None
    if tokens(width, height, frames) <= LAYOUT_FINISHED_TOKENS:
        return None
    return Bounded(round(LAYOUT_UNFINISHED_GIB, 2))
