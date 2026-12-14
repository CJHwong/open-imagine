"""The H3 envelope: one short clip with its own soundtrack, from text, keyframes or a track."""

from dataclasses import dataclass, replace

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
from studio.l3_interface_adapters.gateways.video.shared.h3_layout import h3_latent_frames

from .references import MAX_CLIPS, MAX_REFERENCES, MAX_SOUNDS, MIN_CLIP_FRAMES, REFERENCE_EDGE

# A still at frame 0 is the first frame, and a still on any later frame is a keyframe there.
# Three were measured on 2026-11-07 on an M5 Pro with 64 GiB, at 512 x 288 and 73 frames.
# Through the Studio API, a first frame, a keyframe at frame 36 and a last frame took 100 s,
# against 75.6 s for text. A spike that drove the worker directly saw a 27.0 GiB MLX peak.
MAX_KEYFRAMES = 3
# Pictures of who or what to show, which the engine packs like MiniMax's `ref2va` pictures and
# names after the keyframes: with two keyframes the first picture is <Picture 3>. Nine is
# MiniMax's own `ref2va` limit; two were run. The engine encodes each one at PICTURE_SIZE on its
# short edge. On 2026-11-24, on the M5 Pro with 64 GiB, 512 x 288 at 73 frames, seed 7, through a
# scratch copy of the worker: text took 77 s; two pictures took 99 s at 512 and 599 s at the
# engine's default 2048, which also carried one picture's backdrop into the scene. A first frame
# and a picture took 95 s. Every run peaked at 33.0 to 33.1 GiB in the transformer load.
MAX_PICTURES = 9
PICTURE_SIZE = 512
# The rows a picture adds at most: the engine takes pictures within 4:1, so 2048 x 512 at most,
# 64 x 16 cells of 32 pixels.
PICTURE_ROWS = (4 * PICTURE_SIZE // 32) * (PICTURE_SIZE // 32)
MAX_DIMENSION = 1280

# A still keeps its full weight: the engine takes no strength.
KEYFRAMES = ReferenceKind(KEYFRAME, 0, MAX_KEYFRAMES, strength=ReferenceStrength(1.0, 1.0, 1.0, 1.0))
# A track drives the clip and is its sound. The engine reads it from `start_seconds` in, for the
# picture and for the delivered sound alike, and pads it with silence to the clip's length.
DRIVE_TRACK = ReferenceKind(AUDIO, 0, 1, role=DRIVE, start_offset=True)
# Clips and sounds to follow, in the order the request lists them beside the pictures. The worker
# packs them on the reference transformer, h3-ref-dit-q8 or h3-flash-ref-dit-q8, and reads each clip
# at references.REFERENCE_EDGE on its short side, cut to the clip being made. The counts are the
# engine's own limits, MiniMax's ref2va release: 3 clips, 3 sounds, 12 references together. No run
# has measured more than one clip or one sound yet, so the counts are what the model takes, not a
# measured envelope. An audio reference needs a picture or a clip beside it: diffusers refuses a
# sound alone, and the packing has no layout for one.
REFERENCE_CLIPS = ReferenceKind(VIDEO, 0, MAX_CLIPS, min_seconds=MIN_CLIP_FRAMES / 24)
REFERENCE_SOUNDS = ReferenceKind(AUDIO, 0, MAX_SOUNDS, requires_any=(PICTURE, VIDEO), role=REFERENCE)
# The rows Generate's pictures, clips and sounds may take together: the largest mix each model ran
# to completion, counted as the controller counts a request. The limit is the model's; whether a
# machine fits a run is the memory admission's answer. On the M5 Pro with 64 GiB on 2026-12-11, at
# 512 x 288 x 124, tree 8273a307, 910 x 512 pictures, 3 s and 5 s clips at 288, 8 s sounds:
#
#   model  mix                                           rows     footprint  floor     wall
#   Base   6 pictures, 3 clips (1 with sound), 3 sounds  21,438   46.57 GiB  2.94 GiB  1002 s
#   Flash  4 pictures, 2 clips (1 with sound), 2 sounds  14,430   46.38 GiB  3.59 GiB   513 s
#
# A 910 x 512 picture is 28 x 16 cells at 512, 448 rows. The controller holds a clip's bytes only,
# so a clip counts 124 frames, 37 latent frames, on the widest canvas at 288, 154 cells: 5,698. A
# sound counts the clip's 5.17 s at 40 latents a channel, 207 x 2 = 414 rows, and a clip's own
# sound counts as one more. Base: 6 x 448 + 3 x 5,698 + 4 x 414. Flash: 4 x 448 + 2 x 5,698 + 3 x 414.
# Flash's 12-reference mix stopped twice before its first step, at about 3 GiB free, so it is
# unproven, and Flash keeps the 8-reference mix's rows.
BASE_REFERENCE_ROWS = 21_438
FLASH_REFERENCE_ROWS = 14_430

GENERATE = VideoMode(
    "generate",
    "Generate",
    references=(KEYFRAMES, ReferenceKind(PICTURE, 0, MAX_PICTURES), REFERENCE_CLIPS, REFERENCE_SOUNDS, DRIVE_TRACK),
    lists_media=True,
    max_media_references=MAX_REFERENCES,
    # A track sent without a role is a reference for new sound, as on CUDA: the user's decision D3
    # on 2026-12-11. The page still lets each file be set to drive the clip instead.
    default_audio_role=REFERENCE,
    pictures_with_keyframes=True,
    # The keyframes ride the target's own rows after the references, in the layout
    # references.build_layout draws, so a clip can sit beside them.
    clips_with_keyframes=True,
    # The gateway sends the pictures after the keyframes, which the prompt numbers first.
    numbered_keyframes=True,
    placeholder="Describe the scene, the motion and the sound.",
    max_reference_rows=ReferenceRows(BASE_REFERENCE_ROWS, REFERENCE_EDGE, PICTURE_SIZE),
)

# The longest source clips measured on 2026-12-08, both at 24 fps: an extend of a 145-frame source,
# 6.04 s, and a video to audio of a 124-frame one, 5.17 s. The gateway reads a source's length as
# its frames over its rate, so each limit is that measured clip's own length.
EXTEND_SOURCE_SECONDS = 145 / 24
SCORE_SOURCE_SECONDS = 124 / 24
NO_FAST_SOURCE = "An H3 extend or video-to-audio run has no Fast mode. Turn Fast mode off."
EXTEND = VideoMode(
    "extend",
    "Extend",
    placeholder="Describe what happens next, and how it sounds.",
    run_label="Extend video",
    adds_frames=True,
    takes_loras=False,
    # The new frames continue the source's own sound.
    can_skip_audio=False,
    references=(
        ReferenceKind(SOURCE, 1, 1, max_seconds=EXTEND_SOURCE_SECONDS),
        # An ending frame, on the last frame of the extended clip.
        ReferenceKind(KEYFRAME, 0, 1, positions=(-1,)),
    ),
    no_fast=NO_FAST_SOURCE,
)
VIDEO_TO_AUDIO = VideoMode(
    "video_to_audio",
    "Video to audio",
    placeholder="Describe the sound: the voices, the effects and the music.",
    run_label="Generate soundtrack",
    takes_loras=False,
    # The sound is what this mode makes.
    can_skip_audio=False,
    references=(ReferenceKind(SOURCE, 1, 1, max_seconds=SCORE_SOURCE_SECONDS),),
    no_fast=NO_FAST_SOURCE,
)
# An edit reads its source as <Video 1>, a reference on the Ref2VA transformer, and makes a clip of
# the chosen size and length. The source is cut to that length. No edit has been measured yet, so
# the source limit is the longest clip the engine reads in one window.
EDIT_SOURCE_SECONDS = 175 / 24
# The rows an edit's pictures, clips and sounds may take together, beside its source. The largest
# edit run with references, row 15 on 2026-12-11 (M5 Pro 64 GiB, 512 x 288 x 124, tree 8273a307),
# took an 832 x 480 picture, a 5 s clip without its sound and an 8 s sound on Base and on Flash:
# 448 + 5,698 + 414 = 6,560 rows, counted as Generate's rows are. Before clips and sounds, an MLX
# edit took nine pictures, and nine 4:1 pictures take 9 x 1,024 = 9,216 rows. The limit is the
# larger of the two, so no edit that took pictures alone is refused.
EDIT_REFERENCE_ROWS = max(6_560, MAX_PICTURES * PICTURE_ROWS)
EDIT = VideoMode(
    "edit",
    "Edit",
    placeholder="Describe the edited video: what changes, and what stays as it is.",
    run_label="Edit video",
    source_label=True,
    # The gateway sends the source with its sound when the probe finds one, and the worker then
    # names it <Audio 1> before <Video 1> (minimax_h3_backend_gateway._edit_references).
    source_sound_label=SOURCE_SOUND_WHEN_PRESENT,
    sized_source=True,
    references=(
        ReferenceKind(SOURCE, 1, 1, min_seconds=MIN_CLIP_FRAMES / 24, max_seconds=EDIT_SOURCE_SECONDS),
        KEYFRAMES,
        ReferenceKind(PICTURE, 0, MAX_PICTURES),
        # The source is the first of the engine's clips, so an edit takes one clip fewer.
        replace(REFERENCE_CLIPS, maximum=MAX_CLIPS - 1),
        REFERENCE_SOUNDS,
    ),
    lists_media=True,
    max_media_references=MAX_REFERENCES - 1,
    # An edit takes no drive, and a track without a role drove an H3 clip on MLX before decision
    # D3, so such a track is refused rather than read as either role.
    audio_role_required=True,
    # An edit runs Generate's layout with the source as its first reference, so the keyframes,
    # the pictures and the clips go together as they do there, and the prompt names the keyframes
    # <Picture 1> on, before the pictures. A keyframe pins a frame of the clip being made; it does
    # not align that frame with the source's own frame.
    pictures_with_keyframes=True,
    clips_with_keyframes=True,
    numbered_keyframes=True,
    no_fast="An H3 edit has no Fast mode. Turn Fast mode off.",
    max_reference_rows=ReferenceRows(EDIT_REFERENCE_ROWS, REFERENCE_EDGE, PICTURE_SIZE),
)

# The base schedule has nine sigma points, so eight transformer evaluations. Fast mode runs
# four on the same weights. On 2026-11-09, on an M5 Pro with 64 GiB, seven 1024 x 576 clips of
# 124 frames, each from one still, took about 417 s at four against 754 s at eight, with the
# same 29.2 GiB worker peak. The engine's authors found that a shorter schedule fails first on
# long clips. That is a risk to the quality and no limit of the machine, so Fast mode takes a
# larger clip too: the note of the mode names the size that was measured, FAST_MEASURED_ROWS,
# and the person judges the clip. The memory gate still refuses what the machine cannot hold.
# A still adds one latent frame of rows.
BASE_FORWARDS = 8
FAST_FORWARDS = 4
# A LoRA that declares the FL2VA transformer, Viggle Remake, runs its own six forwards. The worker
# holds the same number as REMAKE_FORWARDS; the gateway counts the steps it reports by this one.
REMAKE_FORWARDS = 6
# The transformers a LoRA table may name. FL2VA is the first pack, in the ref2va layout.
TRANSFORMERS = ("fl2va",)
# A transformer LoRA remakes a source clip from 1 to 4 painted frames, so its table scopes it to
# edit with keyframes in this range. The worker holds the same range as REMAKE_PAINTED.
REMAKE_KEYFRAMES = (1, 4)
FAST_MEASURED_ROWS = (37 + 1) * (1024 // 32) * (576 // 32)


def video_rows(width, height, frames, stills, pictures=0):
    """The packed video rows of a clip: 17n + 5 frames make 5n + 2 latent frames of 32-pixel cells,
    each still adds one more latent frame, and each picture at most PICTURE_ROWS."""
    return (h3_latent_frames(frames) + stills) * (width // 32) * (height // 32) + pictures * PICTURE_ROWS


# 1280 x 704 is the high quality class. It is LTX's own 16:9 size, 2.3 percent wide, so a clip
# from either model has the same frame. Its short side stays under H3's released 768 pixels.
SHAPES = (
    VideoShape("16:9", 512, 288),
    VideoShape("16:9", 1024, 576),
    VideoShape("16:9", 1280, 704),
    VideoShape("9:16", 288, 512),
    VideoShape("9:16", 576, 1024),
    VideoShape("9:16", 704, 1280),
    VideoShape("1:1", 512, 512),
)


# Measured on 2026-12-07 and 08 through the Studio API: M5 Pro 64 GiB, Q8, seed 42, text, sound on,
# one run at a time, with the GPU to itself. The seconds are the wall time of the request. The
# fit takes eight runs and minimizes the relative error. The 768 x 448 run at 175 frames stayed
# out of it, and the fit misses it by 1.2%. That run lies between sizes the fit holds, so it checks
# the fit inside its range, not past it.
#
#   size         frames  tokens  forwards  measured  this fit
#   512 x 288      73     1.44      8         78 s      79 s
#   512 x 512     124     4.10      8        240 s     232 s
#   768 x 448     124     5.38      8        323 s     329 s
#   768 x 448     175     7.39      8        517 s     511 s   held out
#   1024 x 576    124     9.22      8        700 s     707 s
#   1024 x 576    175    12.67      8      1,172 s   1,163 s
#   512 x 288      73     1.44      4         52 s      52 s
#   768 x 448     124     5.38      4        177 s     178 s
#   1024 x 576    124     9.22      4        370 s     369 s
#
# A step costs 3.95 N + 0.566 N^2 seconds over N thousand `video_estimate.tokens`. The decode
# costs 0.12 s for each megapixel of all the frames, and the rest, 22.8 s, is the text encoder
# and the loads. Both come from the fit. The pairs at 8 and 4 steps leave 25.6, 30.8 and 39.4 s
# outside the steps at the three sizes, and the fit leaves 24.1, 27.9 and 31.6 s. In the same session, seven runs with a
# track at 512 x 288 and 73 frames took 74.5 to 85.8 s, against 78 s for text, so the fit adds
# nothing for a track. A keyframe adds rows the fit does not hold.
# The run at 1024 x 576 and 175 frames came after a fit of the first seven, which reached 9.2
# thousand tokens, and that fit missed it by 2.2%. The older runs at 175 frames below took longer:
# 1,258 s at 1024 x 576, 7% over the run of 2026-12-08, and 2,541 s at 1280 x 704, where this fit
# says 2,351 s and macOS free memory fell by 48.6 GiB. A third run at 1024 x 576 and 175 frames, on
# the measured-memory page's source 3, took 1,653.8 s on older code. No run of this fit goes past
# 12.7 thousand tokens, and the older runs past it took about 8% longer than it says.
BASE_ESTIMATE = VideoEstimate(
    load=(0.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(3.95, 0.566),
    decode=(0.0, 0.12),
    fixed_seconds=22.8,
    forwards=BASE_FORWARDS,
    fast_forwards=FAST_FORWARDS,
    excludes=("weight download", "queue wait", "keyframe rows", "LoRA time"),
)

# The source modes read their source on its own canvas, an edit at the clip's short edge, so a plan
# prices them from the source's size and length. Every forward keeps the model's curve and count,
# and Fast mode does not apply. What a mode pays outside its forwards is a constant and a slope over
# the megapixels of the frames it decodes: the source's for video to audio, the new frames' for an
# extend and an edit. An extend's forward also reads the 17 frames of source before its first new
# frame, 1.45 rows per row of them, as on CUDA. An edit's forward reads the source at 0.833 rows per
# row of the clip and 0.137 thousand rows per latent frame, from the step gaps of the three Base
# edits below. Each constant and slope is the pair whose worst row reads lowest while the plan, as
# shown rounded to 10 s, reads every row at or above its run. Some rows sit under 5 s over: 1.4 s
# for video to audio at 768 x 448 and 1.6 s at 512 x 288 x 73. Office M5
# Pro 64 GiB, through the studio, seed 42; the child loads per call, so the load is inside each
# figure. Rows: h3-mac O2, api-7 a3, mac-ref O5, 2026-12-08 and 09, and h3-api F12, 2026-12-10.
#
#   mode    model  source           new  measured  plan
#   V2A     Base   768 x 448 x 73     -    288.6 s   290 s   +0.5%
#   V2A     Base   1024 x 576 x 73    -    479.6 s   570 s  +18.9%
#   V2A     Base   512 x 288 x 90     -    110.3 s   140 s  +26.9%
#   V2A     Flash  512 x 288 x 73     -     91.3 s   100 s   +9.6%
#   Extend  Base   1024 x 576 x 73   73    635.0 s   660 s   +3.9%
#   Extend  Base   512 x 288 x 90    73    122.6 s   140 s  +14.2%
#   Extend  Base   512 x 288 x 103   73    119.4 s   140 s  +17.3%
#   Extend  Base   512 x 288 x 98    73    120.5 s   140 s  +16.2%
#   Extend  Base   1280 x 704 x 73   73   1123.0 s  1240 s  +10.4%
#   Extend  Flash  512 x 288 x 73    73     99.5 s   110 s  +10.6%
#   Edit    Base   672 x 384         73    463.5 s   470 s   +1.4%
#   Edit    Base   1024 x 576        73   1159.9 s  1210 s   +4.3%
#   Edit    Base   1280 x 704        73   2193.2 s  2200 s   +0.3%
#   Edit    Flash  1024 x 576        73    887.0 s   910 s   +2.6%
#
# Three runs went through a harness or the worker's own protocol, not the studio, so they stay out
# of the fit: a video to audio of a 1248 x 704 source took 750.6 s (the plan reads 950 s), and at
# 512 x 288 x 73 a video to audio took 109.8 s (110 s) and an extend by 72 frames 105.8 s (120 s).
# No source mode ran past 73 new frames. Each Flash mode reads Base's slope with its own constant:
# a Flash extend and video to audio rest on two rows, one here and one in block 2 below, and a
# Flash edit on three. The plans are as they read now.
#
# The office calibration of 2026-12-10 (mac-ref, group 1, tree 269f72e1), Base, the same path:
#
#   mode    model  source           new  pictures  measured  plan
#   Extend  Base   512 x 288 x 73    73      -      133.3 s   140 s   +5.0%
#   Extend  Base   512 x 288 x 145   73      -      125.2 s   140 s  +11.8%
#   Extend  Base   1280 x 704 x 73   73      -     1195.3 s  1240 s   +3.7%
#   Extend  Base   1280 x 704 x 145  73      -     1164.8 s  1240 s   +6.5%
#   Extend  Base   704 x 1280 x 73   73      -     1148.7 s  1240 s   +7.9%
#   V2A     Base   512 x 288 x 73     -      -      108.4 s   110 s   +1.4%
#   V2A     Base   512 x 288 x 124    -      -      172.9 s   200 s  +15.7%
#   V2A     Base   1280 x 704 x 73    -      -      763.8 s   990 s  +29.6%
#   V2A     Base   1280 x 704 x 124   -      -     1737.3 s  1950 s  +12.2%
#   Edit    Base   512 x 288 x 73    73      0      206.8 s   290 s  +40.3%
#   Edit    Base   512 x 288 x 73    73      1      214.1 s   310 s  +44.8%
#   Edit    Base   512 x 288 x 73    73      9      494.5 s   520 s   +5.2%
#
# The first extend read 130 s, under its run, so the extend pair was fitted again by the same rule
# over all ten Base rows: 35.4 s and 0.794 became 37.5 s and 1.196. Flash keeps its own constant
# on Base's slope, so its plan only rises. An edit's pictures were unpriced; nine cost 288 s over
# the bare edit and one cost 7 s, so a Base edit's picture adds 0.3 thousand rows to each step, the
# least that reads the nine-picture run at or above it. The Flash rows peaked at 39.62 GiB (extend)
# and 40.12 GiB (video to audio), with 7.31 and 6.93 GiB free at their lowest.
#
# The office calibration of 2026-12-11 (mac-ref, block 2, main 75d27bc2), the same path, every run
# cold. The plans are main's, with the source's size named as the page names it:
#
#   mode    model  source           new  pictures  measured  plan before  plan now
#   V2A     Base   704 x 1280 x 73    -      -      785.8 s     990 s      990 s  +26.0%
#   Extend  Flash  1280 x 704 x 145  73      -      840.5 s     850 s      850 s   +1.1%
#   V2A     Flash  1280 x 704 x 124   -      -     1201.4 s    1480 s     1480 s  +23.2%
#   Edit    Flash  1280 x 704 x 73   73      0     1557.0 s    1540 s     1560 s   +0.2%
#   Edit    Flash  1280 x 704 x 73   73      9     2065.9 s    1540 s     2070 s   +0.2%
#   Edit    Base   1280 x 704 x 73   73      0     2062.2 s    2200 s     2200 s   +6.7%
#   Edit    Base   1280 x 704 x 73   73      9     2747.3 s    2740 s     2760 s   +0.5%
#
# The bare Flash edit read 17 s under its run, so its constant rose from 94.2 s to 110.8 s, the least
# that reads it at or above. A Flash edit's pictures were unpriced; nine cost 509 s over the bare
# edit, so a Flash edit's picture adds 0.44 thousand rows to each step, the least that reads the
# nine-picture run at or above it. A Flash Generate's pictures stay unpriced. Base's nine pictures at
# 1280 x 704 cost 685 s and read 7 s under, so its picture term rose from 0.3 to 0.31 thousand rows,
# the least that reads that run at or above; the 512 x 288 nine-picture edit now reads 520 s (+5.2%).
SOURCE_CANVAS = {
    "source_edge": MAX_DIMENSION,
    "source_area": 0.0,
    "source_rows": (0.0, 0.0),
    "source_seconds": (0.0, 0.0),
    "fast_forwards": 0,
}
EXTEND_ROWS = {"source_rows": (0.0, 1.45), "source_frames": 17}
EDIT_ROWS = {"source_rows": (0.137, 0.833)}
# What a picture adds to each step of an edit, in thousands of rows: see the calibrations above.
EDIT_PICTURE_TOKENS = 0.31
FLASH_EDIT_PICTURE_TOKENS = 0.44
# Each model's edit constant, in seconds: see the calibrations above.
BASE_EDIT_SECONDS = 60.1
FLASH_EDIT_SECONDS = 110.8
# Remake reads its source as an edit does, and the LoRA's 6 forwards replace the model's. mac-ref O6,
# 2026-12-09, through the studio: 1024 x 576 x 73, 1 painted frame, 974.9 s, the load inside it. The
# edit's terms read 960 s; the constant here takes the painted frame's rows, and reads 980 s (+0.5%).


def edit_estimate(model: VideoEstimate, fixed: float) -> VideoEstimate:
    """An edit's constants on `model`'s forwards: Base's slope, and this constant."""
    return replace(model, fixed_seconds=fixed, decode=(0.0, 3.015), **(SOURCE_CANVAS | EDIT_ROWS))


def source_modes(model: VideoEstimate, extend: float, score: float, edit: float) -> tuple[VideoMode, ...]:
    """The source modes on `model`'s forwards, each with its own constant: extend, video to audio and
    edit. The slopes are Base's."""
    return (
        replace(
            EXTEND, estimate=replace(model, fixed_seconds=extend, decode=(0.0, 1.196), **(SOURCE_CANVAS | EXTEND_ROWS))
        ),
        replace(VIDEO_TO_AUDIO, estimate=replace(model, fixed_seconds=score, decode=(0.0, 5.429), **SOURCE_CANVAS)),
        replace(EDIT, estimate=edit_estimate(model, edit)),
    )


BASE_EXTEND, BASE_VIDEO_TO_AUDIO, BASE_EDIT = source_modes(
    BASE_ESTIMATE, extend=37.5, score=0.0, edit=BASE_EDIT_SECONDS
)
BASE_EDIT = replace(
    BASE_EDIT,
    estimate=replace(edit_estimate(BASE_ESTIMATE, BASE_EDIT_SECONDS), picture_tokens=EDIT_PICTURE_TOKENS),
    lora_estimate=edit_estimate(BASE_ESTIMATE, 80.0),
)


AUDIO_TRACK_NOTE = (
    "Turn off to make a clip with no sound. The run skips the sound's decode. The picture stays the "
    "same. A clip that follows an audio track keeps that track as its sound."
)

# 175 frames is 7.3 s at 24 fps. Measured on 2026-11-07 on the same machine through the Studio API,
# at 512 x 288: text took 187 s, and a first frame, a last frame and a voice track took 209 s.
# One page run each at 175 frames: 1024 x 576 took 1,258 s with a 32.9 GiB worker footprint in the
# denoise, and 1280 x 704 took 2,541 s with 39.3 GiB. In the 1280 x 704 run, macOS free memory
# fell by about 48.6 GiB at its lowest. Other shapes have runs only at 512 x 288. On a 64 GiB
# Mac the studio's memory gate refuses 175 frames at 1280 x 704 and takes up to 158.
CAPABILITIES = VideoCapabilities(
    prompt_profile="minimax_h3",
    backend_id="minimax_h3",
    name="MiniMax H3",
    badge="Q8, 24 fps",
    description="MiniMax's 33B omni-modal model: clips with stereo sound and dialogue, from text, a first or last frame, pictures, or an audio track.",
    shapes=SHAPES,
    default_shape_ratio="16:9",
    min_frames=73,
    max_frames=175,
    frame_step=17,
    duration_presets=(73, 124, 175),
    default_frames=73,
    frame_rate=24,
    # Edit follows Generate, as on CUDA and on LTX, so a mode keeps its place on both machines.
    modes=(GENERATE, BASE_EDIT, BASE_EXTEND, BASE_VIDEO_TO_AUDIO),
    max_references=MAX_KEYFRAMES,
    min_reference_strength=1.0,
    max_reference_strength=1.0,
    reference_strength_step=1.0,
    default_reference_strength=1.0,
    min_seed=0,
    max_seed=2**32 - 1,
    min_dimension=256,
    max_dimension=MAX_DIMENSION,
    dimension_step=32,
    precision="int8",
    # A private run's source clip, track and stills stay in pipes and in memory, and a corrupt
    # source fails with no path. The review on 2026-12-08 traced the files the worker wrote, sampled
    # the process list and scanned the machine for the run's bytes. API.md lists what remains.
    private_media_reviewed=True,
    estimate=BASE_ESTIMATE,
    # Generate only, which is one engine window. The joint denoise runs as before, so the picture
    # stays the same, and the window skips its audio decode.
    can_skip_audio=True,
    # The page's i18n tables repeat this text under label.audiotrack.minimax_h3 and
    # label.audiotrack.minimax_h3_flash. Change all of them.
    audio_track_note=AUDIO_TRACK_NOTE,
    fast_mode=True,
    # The page's zh-TW table repeats this text under label.fastmode.minimax_h3. Change both.
    fast_mode_note=(
        "Runs half the denoise steps on the same weights. Faster; generated details and motion "
        "may differ. Tested up to 1024 x 576 at 124 frames with one keyframe: a larger clip runs, "
        "and it can repeat a subject or break the motion."
    ),
)

# HyperFlow H3 Flash: H3 distilled to six steps, with three blocks fewer. It takes a track and the
# LoRAs of base H3 by the user's decision on 2026-11-11, and no run tried either on its weights:
# a LoRA trained on base H3 can fit the distilled weights badly. Fast mode stays off.
FLASH_FORWARDS = 6
# Flash has a second transformer for pictures, distilled from `ref2va` with one block fewer. On
# 2026-12-01, on the M5 Pro with 64 GiB, through this gateway and worker, seed 42, 73 frames, one
# picture at PICTURE_SIZE, one run at a time:
#
#   size        input                        picture pack   pack for text
#   512 x 288   picture                          77 s           67 s
#   768 x 448   picture, four scenes         134-151 s      135-146 s
#   768 x 448   first frame and picture         151 s            -
#
# The picture pack kept the subject's clothes in all four scenes, and the pack for text changed
# them in three. Every 768 x 448 run peaked at 28.1 to 28.6 GiB in the worker, and macOS free
# memory fell by 26.4 to 27.8 GiB. More than one picture was not run.
FLASH_PICTURE_MODE = replace(
    GENERATE, max_reference_rows=ReferenceRows(FLASH_REFERENCE_ROWS, REFERENCE_EDGE, PICTURE_SIZE)
)

# Fitted to five text runs through the Studio API on 2026-11-11: M5 Pro 64 GiB, Q8, seed 42, six
# steps, sound on, one run at a time. The seconds are the wall time of the request.
#
#   size         frames  tokens  measured  this fit
#   512 x 288      73     1.44      59 s      56 s
#   512 x 512     124     4.10     170 s     176 s
#   768 x 448     124     5.38     247 s     248 s
#   768 x 448     175     7.39     388 s     379 s
#   1024 x 576    124     9.22     511 s     515 s
#
# A step costs 3.92 N + 0.454 N^2 seconds over N thousand latent tokens. N is the count of
# `video_estimate.tokens`, on the LTX grid: a measure of the clip's size, not H3's own rows. The decode costs 0.8 s
# for each megapixel of all the frames: a spike run timed it at 26.8 s for 512 x 512 at 124
# frames. The rest, 8 s, is the text encoder and the loads. The formula has no term for a
# keyframe, and a keyframe adds rows: one first frame took 181 s at 512 x 512, and a first and
# a last frame took 277 s at 768 x 448. So a figure is 6 to 12% low for a clip with keyframes.
FLASH_ESTIMATE = VideoEstimate(
    load=(0.0, 0.0),
    stage_1=(0.0, 0.0),
    stage_2=(3.92, 0.454),
    decode=(0.0, 0.8),
    fixed_seconds=8.0,
    forwards=FLASH_FORWARDS,
    # The fit holds the text run only. It has no term for the rows a keyframe adds, and it
    # adds no LoRA time, because no run measured either. The shared video estimate names the
    # two every figure lacks, so this one names them too. The plan adds Pictures to its
    # exclusions when the clip uses them. The four 768 x 448 runs with one picture took
    # 134 to 151 s against 140 s for this fit. The 512 x 288 run took 77 s against 60 s.
    excludes=("weight download", "queue wait", "keyframe rows", "LoRA time"),
)

FLASH_EXTEND, FLASH_VIDEO_TO_AUDIO, FLASH_EDIT = source_modes(
    FLASH_ESTIMATE, extend=35.9, score=0.0, edit=FLASH_EDIT_SECONDS
)
FLASH_EDIT = replace(
    FLASH_EDIT,
    estimate=replace(edit_estimate(FLASH_ESTIMATE, FLASH_EDIT_SECONDS), picture_tokens=FLASH_EDIT_PICTURE_TOKENS),
)
FLASH_SOURCE_MODES = (FLASH_EDIT, FLASH_EXTEND, FLASH_VIDEO_TO_AUDIO)
# A Flash edit runs on the picture pack. Without it the record still offers the edit, and the run
# names the pack it lacks, but it lists only what an MLX edit took before clips and sounds: its
# source and pictures. A clip or a sound it listed would be refused only at Run.
FLASH_PLAIN_EDIT = replace(
    FLASH_EDIT,
    references=tuple(kind for kind in FLASH_EDIT.references if kind.kind in (SOURCE, PICTURE)),
    lists_media=False,
    max_media_references=None,
    audio_role_required=False,
    pictures_with_keyframes=False,
    clips_with_keyframes=False,
    numbered_keyframes=False,
    max_reference_rows=None,
)

FLASH_CAPABILITIES = replace(
    CAPABILITIES,
    # The record of a folder without the picture pack. `flash_capabilities` gives the other one.
    # Flash offers an edit without its picture pack too, and the run names the pack it lacks. The
    # [minimax_h3] LoRA tables serve both models, so a table scoped to edit must find the mode here.
    modes=(
        # Pictures, clips and sounds all run on the picture pack, so without it Generate takes none.
        replace(
            GENERATE,
            references=(KEYFRAMES, DRIVE_TRACK),
            # Without the pack no sound is a reference, so the one track drives the clip.
            default_audio_role=DRIVE,
            pictures_with_keyframes=False,
            clips_with_keyframes=False,
            lists_media=False,
            max_media_references=None,
            max_reference_rows=None,
        ),
        FLASH_PLAIN_EDIT,
        FLASH_EXTEND,
        FLASH_VIDEO_TO_AUDIO,
    ),
    backend_id="minimax_h3_flash",
    name="HyperFlow H3 Flash",
    badge="Q8 · 6 steps · 24 fps",
    description="Video Rebirth's pruned H3, under half the size, in six steps: clips with stereo sound, from text, a first or last frame, pictures, or an audio track.",
    fast_mode=False,
    fast_mode_note="",
    estimate=FLASH_ESTIMATE,
)


@dataclass(frozen=True)
class Variant:
    """One model on the H3 engine: its record, the name in its messages, the folder of its
    transformer under the model folder, and the transformer evaluations of its schedule."""

    capabilities: VideoCapabilities
    name: str
    pack: str
    forwards: int
    flash: bool = False
    picture_pack: str | None = None
    """The transformer of a clip with pictures, when it is not `pack`."""
    setup_step: str = "Install the engine"
    """The section of the H3 setup guide that installs `pack`, named when the pack is incomplete."""


def flash_capabilities(pictures: bool) -> VideoCapabilities:
    """The Flash record: with pictures when the model folder holds the picture pack."""
    return (
        replace(FLASH_CAPABILITIES, modes=(FLASH_PICTURE_MODE, *FLASH_SOURCE_MODES)) if pictures else FLASH_CAPABILITIES
    )


BASE = Variant(CAPABILITIES, "H3", "h3-dit-q8", BASE_FORWARDS)
FLASH = Variant(
    FLASH_CAPABILITIES,
    "H3 Flash",
    "h3-flash-dit-q8",
    FLASH_FORWARDS,
    flash=True,
    picture_pack="h3-flash-ref-dit-q8",
    setup_step="Install the Flash pack",
)
