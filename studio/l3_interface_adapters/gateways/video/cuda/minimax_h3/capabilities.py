"""MiniMax H3 on the CUDA engine: diffusers' modular blocks, NVFP4 weights.

The form is the released checkpoint's, not the MLX backend's. diffusers takes a still only as
the first or the last frame; the child places one on any frame, by the rule of the MLX engine.
diffusers also refuses a clip under 5 s, a property of its pipeline and not of the weights: the
MLX backend renders 3 s on the same checkpoint, and the child lowers that floor to match. Pictures of what to show and an audio track go
through the `ref2va` workflow, which takes no keyframe and refuses a track alone.
"""

from dataclasses import replace
from typing import Any

from studio.l1_entities.reference import (
    AUDIO,
    DRIVE,
    KEYFRAME,
    PICTURE,
    REFERENCE,
    SOURCE,
    VIDEO,
    ReferenceKind,
    ReferenceStrength,
)
from studio.l1_entities.reference_rows import ReferenceRows
from studio.l1_entities.video_capabilities import (
    SOURCE_SOUND_WHEN_PRESENT,
    VideoCapabilities,
    VideoEstimate,
    VideoMode,
    VideoShape,
)

# Sigma points, the unit diffusers' MiniMaxH3Scheduler counts: n points make n - 1 transformer
# calls. 9 and 5 points are 8 calls and 4 in Fast mode, the counts the MLX backend runs on the
# same base checkpoint, so both platforms run one schedule. diffusers' own default is 50 points.
STEPS = 9
FAST_STEPS = 5
# HyperFlow H3 Flash samples 4, 6 or 8 transformer calls on its own grid, 6 by default. On the
# DGX Spark on 2026-11-24, at 512 x 288 and 124 frames, through the child directly, a call took
# 2.8 s for text and 17.0 s for two pictures, against 3.3 s and 18.8 s for a base call.
FLASH_STEPS = 6
# At 24 fps diffusers refuses over 360 frames, after rounding up to 17n + 5, so 345 is the last
# count on that grid. It refused 73 and 97 on 2026-11-20 by its 5 s floor, which the child lowers
# to 3 s: 73 frames is the MLX backend's shortest clip.
MIN_FRAMES = 73
DEFAULT_FRAMES = 124
MAX_FRAMES = 345
MAX_DIMENSION = 1280
# Keyframes on any frame, three at most, the MLX backend's measured count.
MAX_STILLS = 3
# `ref2va` takes up to nine pictures and three clips. On 2026-11-24 one clip took 22 times a text
# run at 512 x 288, and three clips ran the Spark out of memory even at 288p. diffusers put each
# clip on its own 768-pixel short edge, whatever the clip being made: 1344 x 768, seven times the
# rows of a 512 x 288 target of the same length. The child puts a clip on REFERENCE_EDGE instead,
# which `[minimax_h3] reference_edge` overrides.
MAX_PICTURES = 9
# Block B on the DGX Spark on 2026-12-11, 512 x 288, seed 42, every row on Base and on Flash, none
# out of memory (seconds, then the floor in GiB, Base then Flash):
#   B1 one 73-frame clip                          49.2  52.78    39.2  70.13
#   B2 two 73-frame clips                         78.9  52.70    64.6  70.09
#   B3 three 73-frame clips                      110.5  51.43    90.2  68.27
#   B4 a picture and two sounds, 124 frames       43.9  55.46    33.3  72.72
#   B5 a picture and three sounds, 124 frames     45.5  55.41    34.8  72.35
#   B6 a clip with its sound, two sounds and a
#      picture, 124 frames                        77.5  52.48    61.2  69.60
# So Generate takes diffusers' own 3 clips and 3 sounds, within REFERENCE_ROWS. An edit's source is
# one of diffusers' 3 videos, and no edit with more than one clip or one sound has run, so an edit
# keeps one of each.
MAX_CLIPS = 3
MAX_SOUNDS = 3
EDIT_CLIPS = 1
EDIT_SOUNDS = 1
UPSTREAM_REFERENCES = 12
# The shortest reference clip, the same on the Mac: 22 frames on the model's 24 fps clock.
MIN_CLIP_FRAMES = 22
REFERENCE_EDGE = 288
# A picture goes on a 512-pixel short edge, as on the Mac (mlx capabilities.py PICTURE_SIZE). On
# the DGX Spark on 2026-12-09, through the studio, 512 x 288 x 73, seeds 7 and 42, one picture
# alone: a mug printed with "OI 42", a 20-pixel line of text, a star and a stripe kept every mark
# at 512 and at diffusers' 2048, and lost the small line at 288. A blue cube kept its look at all
# three. Warm, Flash took 17.6 s at 512 against 16.7 s at 288 and 57 s at 2048; base in Fast mode
# 45.2 s against 43.3 s and 157 s.
PICTURE_EDGE = 512
# The studio holds only a clip's bytes, so it counts each clip on the widest canvas a clip takes at
# REFERENCE_EDGE, 154 cells, cut to the target's length, and a clip sent with its sound adds the
# sound's rows. The budget is the longest clip that ran, with its sound: one 345-frame clip at
# 3.3:1, which takes those 154 cells, 102 latent frames (5 x 20 + 2): 102 x 154 = 15,708 rows, and
# its 14.375 s of sound, 575 latents on two channels: 1,150. 15,708 + 1,150 = 16,858.
# On the DGX Spark on 2026-12-11, 512 x 288 x 345, without its sound (L1) Base took 353.9 s at a
# floor of 47.48 GiB and Flash 276.2 s at 63.76 GiB; with its sound (L1s) Base took 375.3 s at
# 47.41 GiB and Flash 283.2 s at 63.94 GiB. Three 107-frame clips (B3-107, 14,784 rows) took
# 200.4 s at 51.81 GiB on Base and 159.0 s at 67.00 GiB on Flash.
# B3's three 73-frame clips count 3 x 22 x 154 = 10,164.
REFERENCE_ROWS = 16_858

# Measured on the DGX Spark on 2026-11-21 through the Studio API: text, seed 7, sound on, Fast
# mode (19 forwards), warm, one run at a time. A step is the gap between two step reports; the
# tail is the time after the last forward, which is the decode and the mux.
#
#   size          frames  tokens  step    tail    total   this fit at 19 forwards
#   512 x 288      124     2.30    3.30 s  16.3 s   79.5 s   78.6 s
#   512 x 512      124     4.10    6.14 s  27.6 s  145.0 s  147.7 s
#   1024 x 576     124     9.22   17.86 s  40.9 s  380.8 s  404.4 s
#   1280 x 704     124    14.08   33.09 s  87.5 s  716.7 s  729.5 s
#   512 x 288      345     6.34   11.52 s  51.8 s  271.3 s  249.6 s
#
# The largest clip, on the full schedule of 8 forwards, on 2026-12-09 through the studio: 1280 x
# 704 x 345, 38.72 thousand tokens, 177.1 s a forward, 1590.8 s after the first load; the fit
# reads 1643.3 s. A video-to-audio forward costs what a text forward of the same tokens costs:
# at 44.0 thousand tokens, 229.1 s against the fit's 222.0 s.
#
# A forward costs 1.1736 N + 0.0881 N^2 seconds over N thousand latent tokens, counted on the
# LTX grid of `video_estimate.tokens`, fitted over the rows above and the video-to-audio steps.
# The decode costs 4.9 s plus 0.70 s per megapixel of all the frames. The fit reads each run
# within 8%. The figure counts the 8 forwards of a full run; `fast_forwards` counts Fast mode's
# 4. A first and last frame added 8%.
#
# A reference track adds no time: Base runs no guidance here. Through the studio on 2026-12-09,
# warm, 1024 x 576 x 124 on the full schedule, a picture on the 512 edge with a 5.17 s reference
# track took 190.3 s at 18.8 s a step, against 186.3 s at 18.5 s a step for text. The former 4.4
# times a text clip came from a picture at the pipeline's 2048 edge with a cold start: at 512 x 288
# on Fast's former 19 forwards, a 3.78 thousand token picture makes a 10.5 s step, so 19 steps, the
# 16 s tail and the 135 s first load come to about 350 s, against the 360.6 s it measured.
#
# Pictures without a track, seed 7, two 512 x 512 pictures, through a scratch copy of the child
# driven directly rather than the studio, on 2026-11-23 and 2026-11-24:
#
#   size          frames  forwards  total   per forward  tokens it solves to
#   512 x 288      124       49     992 s     19.87 s        9.85
#   1024 x 576     124       19     873 s     42.96 s       16.79
#
# Less the clip's own 2.30 and 9.22 thousand tokens, each picture adds 3.77 and 3.79 thousand:
# a picture is encoded at its own size, so its cost does not move with the clip.
# A picture's rows follow its shape: cells of 32 pixels over the picture on PICTURE_EDGE. A 16:9
# picture there is 28 x 16 cells, 448 rows; at diffusers' 2048 it was 7,296, which is where the
# fits below measured 3.78 and 7.0 thousand. The one-picture runs above sit at the text figure of
# both fits with this count.
PICTURE_TOKENS = (PICTURE_EDGE * 16 // 9 // 32) * (PICTURE_EDGE // 32) / 1000
# An edit's source rides as rows of the same sequence, on REFERENCE_EDGE with its long side
# capped by diffusers' area rule (`source_tokens`), and is encoded once. Through the studio on the
# DGX Spark on 2026-12-09, 124 frames, a 5.17 s source of 124 frames with its sound, the full
# schedule. A step is the mean gap between two step reports. The first two rows include the first
# load, about 135 s, which the figure excludes; the totals here are without it.
#
#   model  size          edge  source  step    this fit   total    plan
#   Base   672 x 384      384   4.03   18.7 s   18.6 s    227 s    220 s  (-3.2%)
#   Base   1024 x 576     288   2.16   28.1 s   28.1 s    307 s    310 s  (+0.9%)
#   Base   1024 x 576     576   8.93   58.0 s   58.4 s    585 s    600 s  (+2.5%)
#   Base   1280 x 704     704  13.38  113.0 s  112.8 s   1102 s   1090 s  (-1.1%)
#   Flash  1024 x 576     576   8.93   55.5 s   55.5 s    451 s    460 s  (+1.9%)
#   Flash  1024 x 576     288   2.16   24.9 s   26.1 s    218 s    230 s  (+5.6%)
#
# Each step adds 0.05 thousand rows per latent frame, likely the source's sound, and 1.11 rows per
# row of the source. The four Base rows set the step term, and both Flash rows, which had no part
# in it, read within 5% a step. What a clip pays once for its source differs by model. On Base it
# is 12.0 s and 7.24 s per thousand source tokens, fitted on what the Base rows leave after their
# steps and decode. On Flash it is 7.5 s per thousand tokens and no constant: the smallest slope
# that keeps the plan at or above both Flash rows. A line through those two rows would start at
# -11.9 s and price a short source below nothing. The last row is a warm run of the studio on
# 2026-12-09, which reached its first step 29.9 s after the request, so its encode is about 5 s.
# Two Base rows read under their runs at 12.0 s, the warm 1280 x 704 row among them. A Base edit
# therefore pays 22.5 s once, the smallest constant that reads every Base row at or above its run:
# 230, 320, 610 and 1110 s, +1.3%, +4.2%, +4.3% and +0.7%. SOURCE_SECONDS stays as fitted. The
# first two rows subtract an estimated load, so no warm run stands behind the low end.
# Every row ran 124 frames, so how the cost grows with a longer source is the fit's assumption,
# not a measurement.
SOURCE_ROWS = (0.05, 1.11)
SOURCE_SECONDS = (12.0, 7.24)
FLASH_SOURCE_SECONDS = (0.0, 7.5)
ESTIMATE = VideoEstimate(
    load=(0.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(1.1736, 0.0881),
    decode=(4.9, 0.70),
    fixed_seconds=0.6,
    picture_tokens=PICTURE_TOKENS,
    forwards=STEPS - 1,
    fast_forwards=FAST_STEPS - 1,
    # A drive fills audio rows the clip has anyway. Through the studio on 2026-12-08, warm, first
    # frame, 512 x 288 x 73, seed 42: 101.8 s with a drive against 100.8 s without.
    drive_adds_no_time=True,
    track_adds_no_time=True,
    source_edge=REFERENCE_EDGE,
    source_rows=SOURCE_ROWS,
    source_seconds=SOURCE_SECONDS,
    excludes=("weight download", "queue wait", "the first load, about 135 s", "keyframe rows"),
)

# A video-to-audio run and an extend read their source on its own canvas, so a plan prices them
# from the source's size and length. Every forward keeps the model's curve and count, and Fast mode
# does not apply. What a mode pays outside its forwards is a constant and a slope over the
# megapixels of the frames it decodes: the source's for video to audio, the new frames' for an
# extend. An extend's forward also reads the 17 frames of source before its first new frame, 1.45
# rows per row of them, from the step gaps of the rows below. Each constant and slope is the pair
# whose worst row reads lowest while the plan, as shown rounded to 10 s, reads every row at or
# above its run. Three Flash rows at 512 x 288 sit under 5 s over: 2.5, 3.9 and 4.7 s. Spark,
# through the studio, warm, seed 42, timed from the
# end of the first load (h3-spark S4, S5b and S5c, 2026-12-09):
#
#   mode    model  source           new  measured  plan
#   V2A     Base   512 x 288 x 73     -     33.5 s    40 s  +19.4%
#   V2A     Base   1024 x 576 x 73    -    120.8 s   150 s  +24.2%
#   V2A     Base   1280 x 704 x 73    -    219.0 s   250 s  +14.2%
#   V2A     Base   512 x 288 x 124    -     54.5 s    70 s  +28.4%
#   V2A     Base   1280 x 800 x 345   -   2179.3 s  2330 s   +6.9%
#   V2A     Flash  512 x 288 x 73     -     27.5 s    30 s   +9.1%
#   V2A     Flash  1024 x 576 x 73    -     95.0 s   120 s  +26.3%
#   V2A     Flash  1280 x 704 x 73    -    173.7 s   190 s   +9.4%
#   V2A     Flash  512 x 288 x 124    -     45.3 s    50 s  +10.5%
#   V2A     Flash  1280 x 800 x 345   -   1980.9 s  2090 s   +5.5%
#   Extend  Base   512 x 288 x 73    73     30.4 s    40 s  +31.4%
#   Extend  Base   1024 x 576 x 73   73    148.5 s   180 s  +21.2%
#   Extend  Base   1280 x 704 x 73   73    279.6 s   310 s  +10.9%
#   Extend  Base   512 x 288 x 124   73     31.5 s    40 s  +26.9%
#   Extend  Flash  512 x 288 x 73    73     21.9 s    30 s  +36.7%
#   Extend  Flash  1024 x 576 x 73   73    107.6 s   140 s  +30.1%
#   Extend  Flash  1280 x 704 x 73   73    199.8 s   250 s  +25.1%
#   Extend  Flash  512 x 288 x 124   73     26.1 s    30 s  +15.1%
#   Extend  Flash  512 x 288 x 120   73     24.4 s    30 s  +23.1%
#
# On Flash, a video-to-audio forward past 1280 x 704 costs more than the curve says: 270.8 s at
# 1280 x 800 x 345 (44.0 thousand tokens) against the curve's 219.4 s, 1.234 times. A Generate
# forward at 1280 x 704 x 345 sits on the curve, so the step is in the canvas, not the tokens, and
# only this mode takes it.
#
# The Spark calibration of 2026-12-10 (spark-ops), Base, warm, seed 42, the same path. Its first
# run was cold, and its total less the load, which reached the first step at 146.7 s, is under 50 s.
#
#   mode    model  source           new  measured  plan
#   Extend  Base   512 x 288 x 145   124    53.0 s    60 s  +13.2%
#   Extend  Base   1280 x 704 x 49   124   491.1 s   530 s   +7.9%
#   Extend  Base   1280 x 704 x 145  124   492.1 s   530 s   +7.7%
#   Extend  Base   1280 x 704 x 145  328  1790.3 s  1850 s   +3.3%
#   V2A     Base   512 x 288 x 124    -     55.3 s    70 s  +26.7%
#   V2A     Base   512 x 288 x 345    -    166.1 s   180 s   +8.4%
#   V2A     Base   1280 x 704 x 124   -    416.4 s   450 s   +8.1%
#
# The 345-frame row at 512 x 288 read 160 s, under its run, so the Base video-to-audio pair was
# fitted again by the same rule over all eight rows: 11.2 s and 1.262 became 11.7 s and 1.528. The
# last row's final minute ran beside a disk walk on the Spark, so it may read high; it only had to
# read at or above its run, and the pair the other rows set reads 34 s above it anyway.
SOURCE_CANVAS = {
    "source_edge": MAX_DIMENSION,
    "source_area": 0.0,
    "source_rows": (0.0, 0.0),
    "source_seconds": (0.0, 0.0),
    "fast_forwards": 0,
    "mux_seconds": 0.0,
}
EXTEND_ROWS = {"source_rows": (0.0, 1.45), "source_frames": 17}
V2A_ESTIMATE = replace(ESTIMATE, fixed_seconds=11.7, decode=(0.0, 1.528), **SOURCE_CANVAS)
EXTEND_ESTIMATE = replace(ESTIMATE, fixed_seconds=1.5, decode=(0.0, 1.182), **(SOURCE_CANVAS | EXTEND_ROWS))
# Remake keeps its source on the canvas of the clip being made, so the edit's source terms read the
# clip's own tokens, and the LoRA's 6 forwards replace the model's. Main's NVFP4 Remake through the
# studio on Spark (spark-ops R2, 2026-12-09): 832 x 480 x 226, 2 painted frames, 824.35 s cold. Less
# the first load, about 135 s, that is 689.4 s; this figure reads 700 s (+1.5%). The constant holds
# what the edit's terms leave, the FL2VA swap among it; the painted frames' rows are inside it too.
EDIT_ESTIMATE = replace(ESTIMATE, source_seconds=(22.5, SOURCE_SECONDS[1]))
REMAKE_ESTIMATE = replace(ESTIMATE, fixed_seconds=20.0, source_edge=MAX_DIMENSION, source_area=0.0, fast_forwards=0)

# A reference track is what a track without a role has always been here, so it stays the default
# role, whatever order the kinds take. A drive track rides on text, keyframes or pictures, and adds no rows: it fills the
# target audio rows at t = 1, where the noise would be. On the DGX Spark on 2026-12-08 through the
# child, a driven first-frame clip at 512 x 288 and 73 frames took 100.7 s against 98.0 s for text.
GENERATE = VideoMode(
    "generate",
    "Generate",
    references=(
        ReferenceKind(KEYFRAME, 0, MAX_STILLS, strength=ReferenceStrength(1.0, 1.0, 1.0, 1.0)),
        ReferenceKind(PICTURE, 0, MAX_PICTURES),
        ReferenceKind(VIDEO, 0, MAX_CLIPS, max_seconds=MAX_FRAMES / 24, min_seconds=MIN_CLIP_FRAMES / 24),
        # An audio reference needs a picture or a clip beside it. diffusers 0.43.0 refuses one
        # alone (modular_pipelines/minimax_h3/before_encoder.py:417-421): "An audio reference has
        # to be paired with at least one image or video reference and cannot be used on its
        # own." Its `ref2va` packing could not run one either: before_denoise.py:965-974 builds
        # the conditioning rows with torch.cat over the visual references, an empty list there.
        # A keyframe is no such reference: it rides the video rows, not the `references` list.
        ReferenceKind(AUDIO, 0, MAX_SOUNDS, requires_any=(PICTURE, VIDEO), role=REFERENCE),
        ReferenceKind(AUDIO, 0, 1, role=DRIVE, start_offset=True),
    ),
    lists_media=True,
    # diffusers' own total (before_encoder.py:175): 12 references of any kind in one request.
    max_media_references=UPSTREAM_REFERENCES,
    max_reference_rows=ReferenceRows(REFERENCE_ROWS, REFERENCE_EDGE, PICTURE_EDGE),
    default_audio_role=REFERENCE,
    # A LoRA is a forward hook on the transformer's linear layers (the child's `attach_lora`),
    # which read audio rows as they read video rows. A drive only holds its rows between steps,
    # and a reference track is one more reference, so a track changes nothing about the hooks.
    # Remake already runs its LoRA with the source's sound as a drive. No plain generate has run
    # a LoRA beside a track on hardware yet.
    loras_with_audio=True,
    # Keyframes beside pictures, reference clips or audio references ride the `ref2va` layout,
    # each spliced in on its own frame (the child's `splice_keyframes`), as Remake runs them.
    pictures_with_keyframes=True,
    clips_with_keyframes=True,
    numbered_keyframes=True,
    # Beside listed media, keyframes ride the video rows, which the vision tower never sees, so
    # only the listed media take a label there.
    numbered_keyframes_beside_pictures=False,
    placeholder="Describe the scene, the motion and the sound.",
)

# A video-to-audio run holds the source's picture in one clip, so the source runs at most as long
# as the longest clip, 345 frames at 24 fps. It is read on its own size on the 32-pixel grid, as
# the MLX backend reads it, within the sizes below and the pipeline's area cap.
SCORE_SOURCE_SECONDS = MAX_FRAMES / 24
NO_FAST_SOURCE = "An H3 extend or video-to-audio run has no Fast mode. Turn Fast mode off."
MOST_PIXELS = 768 * 1344
VIDEO_TO_AUDIO = VideoMode(
    "video_to_audio",
    "Video to audio",
    placeholder="Describe the sound: the voices, the effects and the music.",
    run_label="Generate soundtrack",
    # The child's source runs apply no LoRA, so a pick is refused rather than dropped, as on the Mac.
    takes_loras=False,
    references=(ReferenceKind(SOURCE, 1, 1, max_seconds=SCORE_SOURCE_SECONDS),),
    estimate=V2A_ESTIMATE,
    no_fast=NO_FAST_SOURCE,
)

# An edit runs `ref2va` with the source as <Video 1> and its own sound, and pictures after it, on
# the released weights, and makes a clip of the size and length the request names. The source
# goes on REFERENCE_EDGE, never above the clip's short edge: on 2026-12-09 a 1024 x 576 edit took
# 28.1 s a step with its source on 288 against 58.0 s on 576, and followed the source's camera and
# motion as closely. MiniMax's guide calls this a video editing task; the model may
# resynthesize motion and cuts, which SGLang warns of. It takes no Fast mode this round.
#
# Pictures, a reference clip and an audio reference follow the source in the order sent, packed as
# Generate packs them (edit_references), so the source stays <Video 1> and a clip after it is
# <Video 2>. The source is a video reference in that packing, so an audio reference beside it
# alone meets diffusers' rule. diffusers counts the source among its 3 videos and 12 references.
# One clip and one sound until the Spark measures an edit with more: the source and the clip are
# two of diffusers' three videos.
EDIT = VideoMode(
    "edit",
    "Edit",
    references=(
        ReferenceKind(SOURCE, 1, 1, max_seconds=MAX_FRAMES / 24, min_seconds=MIN_CLIP_FRAMES / 24),
        ReferenceKind(PICTURE, 0, MAX_PICTURES),
        ReferenceKind(VIDEO, 0, EDIT_CLIPS, max_seconds=MAX_FRAMES / 24, min_seconds=MIN_CLIP_FRAMES / 24),
        ReferenceKind(AUDIO, 0, EDIT_SOUNDS, role=REFERENCE),
    ),
    lists_media=True,
    max_media_references=UPSTREAM_REFERENCES - 1,
    # As on Generate: a LoRA hook reads audio rows as it reads video rows.
    loras_with_audio=True,
    sized_source=True,
    source_label=True,
    # The gateway sends the source with its sound when the probe finds a sound stream in it
    # (_sound_as_found), so diffusers names it <Audio 1> before <Video 1> only then, as on the Mac.
    source_sound_label=SOURCE_SOUND_WHEN_PRESENT,
    takes_loras=True,
    placeholder="Describe the edited video: what changes, and what stays as it is.",
    run_label="Edit video",
    estimate=EDIT_ESTIMATE,
    lora_estimate=REMAKE_ESTIMATE,
    no_fast="An H3 edit has no Fast mode. Turn Fast mode off.",
)

# An extend runs one window: the source's last frame anchors its first frame and the 17 frames
# before it ride as carried rows, so the new frames and that frame fit one clip. 345 new frames
# would need 346, past the longest clip, so the most is the next clip length down. The source
# limit is the MLX backend's measured one, 145 frames at 24 fps.
EXTEND_SOURCE_SECONDS = 145 / 24
MAX_EXTEND_FRAMES = MAX_FRAMES - 17
EXTEND = VideoMode(
    "extend",
    "Extend",
    placeholder="Describe what happens next, and how it sounds.",
    run_label="Extend video",
    adds_frames=True,
    max_frames=MAX_EXTEND_FRAMES,
    # As for video to audio: the source run applies no LoRA.
    takes_loras=False,
    # The new frames continue the source's own sound.
    can_skip_audio=False,
    references=(
        ReferenceKind(SOURCE, 1, 1, max_seconds=EXTEND_SOURCE_SECONDS),
        # An ending frame, on the last frame of the extended clip.
        ReferenceKind(KEYFRAME, 0, 1, positions=(-1,)),
    ),
    estimate=EXTEND_ESTIMATE,
    no_fast=NO_FAST_SOURCE,
)
# The MLX backend's canvases. 1280 x 704 stays under the pipeline's area cap, 768 x 1344.
SHAPES = (
    VideoShape("16:9", 512, 288),
    VideoShape("16:9", 1024, 576),
    VideoShape("16:9", 1280, 704),
    VideoShape("9:16", 288, 512),
    VideoShape("9:16", 576, 1024),
    VideoShape("9:16", 704, 1280),
    VideoShape("1:1", 512, 512),
)

# The cost, DGX Spark GB10, encoder and both transformers in NVFP4 W4A4, 124 frames, through
# diffusers directly rather than the studio, 2026-11-20. The seconds are one transformer call.
#
#   text,    512 x 288    3.4 s    (FP8: 7.7 s)
#   text,   1024 x 576   17.9 s    (FP8: 34.6 s)
#   picture and track, 512 x 288   17.5 to 19.2 s
#
# A reference run costs five times a text run of the same size: the picture and the track are
# rows of the same sequence. ESTIMATE above holds the fit.
CAPABILITIES = VideoCapabilities(
    prompt_profile="minimax_h3",
    backend_id="minimax_h3",
    name="MiniMax H3",
    badge="NVFP4, 24 fps",
    description=(
        "MiniMax's 33B omni-modal model: clips with stereo sound and dialogue, from text, a first "
        "or last frame, pictures, or an audio track."
    ),
    shapes=SHAPES,
    default_shape_ratio="16:9",
    min_frames=MIN_FRAMES,
    max_frames=MAX_FRAMES,
    frame_step=17,
    duration_presets=(73, 124, 243, 345),
    default_frames=DEFAULT_FRAMES,
    frame_rate=24,
    modes=(GENERATE, EDIT, EXTEND, VIDEO_TO_AUDIO),
    max_references=MAX_STILLS,
    min_reference_strength=1.0,
    max_reference_strength=1.0,
    reference_strength_step=1.0,
    default_reference_strength=1.0,
    min_seed=0,
    max_seed=2**32 - 1,
    min_dimension=256,
    max_dimension=MAX_DIMENSION,
    dimension_step=32,
    engine="cuda",
    precision="nvfp4",
    # A private run's prompt, stills, pictures, clips, sounds, drive and source go to the child on
    # its stdin and are decoded from memory buffers (test_child_privacy.py). The one file a run
    # writes is the finished clip, in a temporary folder inside SPEECH_GEN_SCRATCH, which the
    # child removes after the encode and StdioChild removes after a cancel's kill. The code review
    # on 2026-12-10 is in API.md's "What a run still holds"; Flash runs the same child.
    private_media_reviewed=True,
    fast_mode=True,
    # The page's zh-TW table repeats this text under label.fastmode.minimax_h3_cuda. Change both.
    fast_mode_note="Runs 4 denoise steps instead of 8 on the same weights. Faster; details and motion may differ.",
    audio_track_note=(
        "Turn off to make a clip with no sound. The run skips the sound's decode. An audio track steers the "
        "sound the model generates; the clip is not timed to the track and does not carry it."
    ),
    can_skip_audio=True,
    estimate=ESTIMATE,
    most_pixels=MOST_PIXELS,
)


def minimax_h3_cuda_capabilities() -> VideoCapabilities:
    return CAPABILITIES


# HyperFlow H3 Flash, measured on the DGX Spark on 2026-11-24 through the Studio API: text, seed 7,
# sound on, warm, one run at a time. A step is the gap between two step reports, read once a
# second; the tail is the time after the last step report, which is the last forward, the decode
# and the mux.
#
#   size          frames  tokens  step     tail     total     this fit
#   512 x 288      124     2.30    3.0 s    18.1 s    32.1 s    35.0 s
#   512 x 512      124     4.10    5.0 s    32.1 s    58.2 s    61.1 s
#   1024 x 576     124     9.22   16.1 s    60.2 s   138.5 s   154.9 s
#   1280 x 704     124    14.08   30.1 s   115.3 s   261.7 s   270.7 s
#   512 x 288      345     6.34   10.0 s    60.1 s   109.3 s   109.8 s
#   1280 x 704     345    38.72  163.5 s   340.4 s  1146.8 s  1269.1 s
#
# The last row ran on 2026-12-09 through the studio, timed from the end of the first load.
# A forward costs 0.9659 N + 0.09138 N^2 seconds over N thousand tokens, fitted over the rows
# above and the video-to-audio steps. The tail pays a decode of 0.66 s per megapixel plus an
# audio mux of 1.178 s per second of clip: the VAE is the base's, and the mux grows with the
# 345-frame clip's 14 s of sound. The decode constant is 0: the mux carries it for a short clip.
# The fit reads every clip at or above its run, within 12%, and the largest 10.7% high. One
# video-to-audio forward, at 44.0 thousand tokens past the largest shape, took 270.8 s, 1.66
# times the 38.72 thousand token forward; no quadratic holds both, and the curve reads it 19% low. A picture adds 7.0 thousand tokens to each
# forward at either size. The step gaps alone solve to 6.4; 7.0 fits the totals, and so takes
# up the tail, which grew from 20 to 41 s with a second picture. No clip had more than two.
# The pictures were 512 x 288. Measured on Spark on 2026-12-08 at 73 frames, seed 7, warm,
# through the studio:
#
#   size          pictures  step     total                    this fit
#   512 x 288      1        12.1 s   98.4, 101.1, 98.4 s      93.6 s
#   512 x 288      2        30.6 s   226.7 s                  213.7 s
#   1024 x 576     1        23.3 s   173.5 s                  183.5 s
#
# A picture with a 5 s reference track took 100.7 and 101.1 s, the time of the picture alone:
# Flash runs no guidance, so a track of either role adds no time. A first frame took 34.1 s and
# a first and last frame 36.2 s. The first clip of the child took 128.6 s, about 96 s more than
# a warm one.
FLASH_ESTIMATE = VideoEstimate(
    load=(0.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(0.9659, 0.09138),
    decode=(0.0, 0.66),
    mux_seconds=1.178,
    fixed_seconds=0.6,
    picture_tokens=PICTURE_TOKENS,
    forwards=FLASH_STEPS,
    # The same runs on Flash: 15.9 s with a drive against 15.6 s without.
    drive_adds_no_time=True,
    track_adds_no_time=True,
    source_edge=REFERENCE_EDGE,
    source_rows=SOURCE_ROWS,
    source_seconds=FLASH_SOURCE_SECONDS,
    excludes=("weight download", "queue wait", "the first load, about 95 s", "keyframe rows"),
)
FLASH_V2A_ESTIMATE = replace(
    FLASH_ESTIMATE, fixed_seconds=10.8, decode=(0.0, 1.275), large_canvas=(1280 * 704, 1.24), **SOURCE_CANVAS
)
FLASH_EXTEND_ESTIMATE = replace(FLASH_ESTIMATE, fixed_seconds=2.6, decode=(0.0, 1.314), **(SOURCE_CANVAS | EXTEND_ROWS))

FLASH_CAPABILITIES = replace(
    CAPABILITIES,
    backend_id="minimax_h3_flash",
    name="HyperFlow H3 Flash",
    badge="NVFP4, 6 steps, 24 fps",
    description=(
        "Video Rebirth's pruned H3, under half the size, in six steps: clips with stereo sound, from "
        "text, a first or last frame, pictures, or an audio track."
    ),
    fast_mode=False,
    fast_mode_note="",
    estimate=FLASH_ESTIMATE,
    # Remake runs on Base; no Flash Remake was measured, so its plan names the source unpriced.
    modes=(
        GENERATE,
        replace(EDIT, estimate=None, lora_estimate=None),
        replace(EXTEND, estimate=FLASH_EXTEND_ESTIMATE),
        replace(VIDEO_TO_AUDIO, estimate=FLASH_V2A_ESTIMATE),
    ),
)


def flash_capabilities() -> VideoCapabilities:
    return FLASH_CAPABILITIES


TRANSFORMER_RUNS: dict[str, dict[str, Any]] = {
    "fl2va": {
        "ref_transformer": "fl2va",
        "sigmas": "swap",
        "pins_until": 0.9,
        "forwards": 6,
        "presentation": "text",
        "weights": "bf16",
    },
}
"""How a LoRA that declares a transformer runs, by Viggle Remake (Viggle/Viggle-Remake@7e5be143,
inference/sample.py): the FL2VA transformer in the `ref2va` slot, the 6-step swap grid, and the
keyframe pins let go once the noise falls below 0.9, and a text-only presentation: the
conditioner reads each reference's label and no pixels. FL2VA runs in bf16: in NVFP4 it followed
the source at 0.61 motion correlation against 0.89 for bf16, with Viggle's own script. The gateway
sends these fields, and the offered LoRA carries `forwards`, so the plan prices the run the
gateway sends."""
