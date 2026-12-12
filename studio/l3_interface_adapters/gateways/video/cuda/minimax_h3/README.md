# MiniMax H3 CUDA gateway

The child drives diffusers' modular `MiniMaxH3Blocks` at the pinned release
`1cc7549f2cf0af8ff2f09b24f3c57303c8aa6317`. The pipeline picks its workflow from the inputs:
text alone is `t2va`, a first or last frame is `fl2va`, and pictures, with or without an audio
track, are `ref2va`, which runs on its own transformer. The child holds the encoder and both transformers.

## What it takes

- Text, with up to three stills on any frames. The prompt names them `<Picture 1>` on, in time
  order. Every still is cover-cropped to the canvas, because the pipeline would stretch it.
  diffusers takes keyframes only at the ends, so the child adds the frames between: a still on
  frame i sits at the rotary time of pixel frame i, the text length plus i times 5/3, which is
  the rule of the Mac engine and of Phosphene. A first and last frame pack as diffusers packs
  them, bit for bit.
- MiniMax's alignment sentence opens the prompt when a still sits inside the clip: "How the
  reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the
  0.00-second mark ...". MiniMax-H3's prompt guide writes it for a first and last frame and
  for a last frame alone; its code never adds it. The Mac adds it for every run but a first
  frame alone. Here a run on its ends alone keeps its prompt as it was, so it draws the same
  clip as before, and differs from the Mac there. A prompt that opens with the sentence
  already keeps it as written.
- Up to nine pictures of who or what to show, on no frame. They run `ref2va`, and the prompt
  names them as `<Picture 1>` on, in the order sent. Stills beside pictures run `ref2va` too, as
  Viggle Remake runs them (`inference/sample.py`, 7e5be143): each still is encoded on the canvas
  and spliced in at the first target audio row, at the target's rotary origin plus its frame
  times 5/3, and counts as conditioning, so every step holds it. The stills take no picture
  number there, so `<Picture 1>` is the first picture, and the prompt gets no alignment
  sentence. Every picture goes on a 512-pixel short edge, as on the Mac, in place of the
  pipeline's 2048. The Mac runs pictures beside stills on its keyframe layout and numbers the
  stills first.
- An audio track with at least one picture, named `<Audio 1>`. The track steers the sound the
  model generates, as a voice or a sound to follow, but the pipeline places it before the clip
  on its own clock, so the picture is not timed to it and the clip carries the generated sound.
  The pipeline refuses a track with no picture. A track beside stills needs a picture too: a
  still sent as a picture would lose its frame. Send the track with `"role": "drive"` to follow
  it on stills alone.
- A drive track, sent with `"role": "drive"`, on text, keyframes or pictures. The clip follows
  the track and carries it as its sound, from `start_seconds` in, padded with silence to the
  clip's length. A track sent without a role is still the reference track above.
- Up to three reference clips, each 22 to 345 frames on the model's 24 fps clock, and up to three
  audio references, beside pictures in the order the request lists them, with a reference track last. The clip goes on
  a canvas of `reference_edge` on its short side, 288 by default. Before a run the gateway asks
  the child for the clip's frame count after the resample to 24 fps, and refuses a clip outside
  those lengths before any weight loads. The same probe finds whether the clip holds a sound
  stream: a clip sent `with_sound: true` that holds none is refused by its label, "<Video n> has no
  sound track. Turn off its soundtrack." Three clips on diffusers' own 768 edge ran the Spark out
  of memory on 2026-11-24. On 288, on 2026-12-11, three 73-frame clips ran on Base at a floor of
  51.4 GiB and on Flash at 68.3 GiB. The clips, pictures and sounds take at most 16,858 reference
  rows together, the rows of one 345-frame clip on the widest canvas with its own sound. That clip
  ran on Base at a floor of 47.4 GiB and on Flash at 63.9 GiB. Three clips fit up to 107 frames,
  with their sounds or without; three 107-frame clips ran on Base at 51.8 GiB and on Flash at 67.0
  GiB. A request past the budget gets `400`. diffusers takes 12 references in all.
- Stills beside a reference clip or an audio reference keep their frames, as stills beside
  pictures do: each is spliced in at the first target audio row, after every reference's own
  rows, at its frame's time. They take no label, so the prompt names only the listed media.
- An audio reference needs a picture or a clip beside it. diffusers 0.43.0 refuses one alone
  (`before_encoder.py:417-421`), and its packing has no visual reference to build the
  conditioning rows from (`before_denoise.py:965-974`). A still is no such reference.
- A source clip to extend, up to 145 frames at 24 fps, with an optional ending frame on the last
  new frame. The source's last frame anchors the window's first frame, and the 17 frames before
  it ride with their sound as carried rows before the window, as the MLX engine extends. diffusers
  has no carried rows, so the child places them itself, in the MLX engine's layout. The clip keeps
  every source frame at its own time and adds the new frames at 24 fps from the source's end.
- 73 to 345 frames at 24 fps, which is 3 to 14.4 s. The pipeline's own floor is 5 s, a class
  property that only its two input checks read. The child lowers it to 3 s, the Mac backend's
  floor. On the DGX Spark on 2026-12-02, at 512 × 288 and 73 frames, Flash text, Flash first and
  last frame, and base text each made a 73-frame clip with 3.05 s of audio.
- 8 transformer calls, or 4 in Fast mode, the counts the MLX backend runs on the same base
  checkpoint. diffusers counts sigma points, one more than the calls, so the child asks it for 9
  and 5. diffusers' own default is 50 points.

- Edit, on base and Flash: a source clip of 22 to 345 frames as `<Video 1>`, with its own sound
  as `<Audio 1>` when the probe finds a sound stream in it (a silent source goes without one),
  then up to 9 pictures, one reference clip and one audio reference in the order sent, on
  `ref2va` with the released weights. The listed media count on after the source, so a clip with
  its sound is `<Audio 2>` and `<Video 2>`. A reference clip there is held to the reference clip
  rule, the source to the source rule. The extra clip and sound are not yet run on hardware. The request names the
  size and length of the clip it makes. The source goes on `reference_edge` on its short side,
  288 by default, and never above the output's short edge. On the Spark on 2026-12-09, a
  1024 x 576 edit of 124 frames took 28.1 s a step with the source on 288 against 58.0 s on 576,
  and followed the source's camera and motion as closely. A plan prices the source on that edge.
  Remake keeps the source on the output's own canvas, and its plan prices the source there, on
  Base only: main's Remake on the Spark took 824.35 s cold at 832 x 480 x 226, and the plan reads
  700 s without the first load. The prompt names the edit once: the gateway
  adds "The target video is an edited version of <Video 1>." in front when the prompt does not
  hold it. No Fast mode. It takes a LoRA, such as Remake (see [LoRAs](#loras)). The model writes a new soundtrack from the source's.
  SGLang warns that `ref2va` treats the source as reference material, not a pixel-aligned edit
  source, so motion and cuts can change.

The 2K regenerate and the release's prompt system (Context-IR) are not offered. LoRAs are, as
[LoRAs](#loras) describes.

## Why it looks like this

All on the DGX Spark, 2026-11-20, seed 42 unless the row says otherwise. The precision and
load rows drove diffusers directly; the clip rows ran through the Studio operations API.

| What | FP8 | NVFP4 W4A4 |
|---|---:|---:|
| One step, text, 512 × 288, 124 frames | 7.7 s | 3.4 s |
| One step, text, 1024 × 576, 124 frames | 34.6 s | 17.9 s |
| Encoder and one transformer held | 62.7 GiB | 39.1 GiB |
| Encoder and both transformers held | 93.6 GiB | 56.3 GiB |

The NVFP4 frames showed no grain at either size, unlike H3-Image's NVFP4 build. The same seed
draws a different scene under each precision, so the comparison was by eye.

There is no pack of quantized weights. Each linear lands on the device one at a time and is
quantized as it lands, so a load from the bf16 files took 133 s and free memory never fell
under 48.7 GiB. A pack would save part of that load and nothing else.

A reference run costs about five times a text run of the same size: 17.5 to 19.2 s per step
at 512 × 288 against 3.4 s. Scaling the picture to a 768-pixel short side saved 9%, so the
cost is the reference rows, not memory pressure.

| Clip, through the studio, 512 × 288, 124 frames, Fast mode | Time |
|---|---:|
| Text, first clip of the child, load included | 226.7 s |
| Text, warm | 82.3 s |
| First and last frame, warm | 88.5 s |
| One picture and a 5 s track, warm | 360.6 s |
| Two pictures, no track, full 50 steps, through a scratch copy of the child | 992 s |
| Cancel during a 50-step run | stopped at step 19 within 2 s |

A studio idle with the model loaded had 62.3 GiB less free memory than before its first clip,
read on 2026-11-28. A cold run peaked at 70.34 GiB, and the warm 1280 × 704 clip at 72.48 GiB;
admission charges 71.8 to 74.0 GiB on a line in packed rows.
The time estimate is fitted on five Fast text runs from 512 × 288 to 1280 × 704, and reads each within 8%.
An extend and a video to audio are priced from the source's size and length, which the page reads off the clip and the plan checks as the run does. Each mode has its own constants in `capabilities.py`, with the table of runs they read.
At the pipeline's 2048 edge a picture added about 3.78 thousand tokens to each step. Two pictures
solved to 3.77 at 512 × 288 and 3.79 at 1024 × 576, so the cost does not move with the clip: the
picture is encoded at its own size. On the 512 edge the studio uses, a 16:9 picture is 448 rows. A reference track adds no time, because Base runs no guidance: at 1024 × 576 × 124, a picture with a track took 190.3 s against 186.3 s for text. The former 4.4 factor came from a picture at the 2048 edge and a cold start.
The figure counts the 8 forwards of a full run; `fast_forwards` counts Fast's 4, so a Fast clip
is planned at its own size.

The rotary embedding stays eager. diffusers applies it to 96 of each head's 128 channels with
cos and sin broadcast over the heads, so PyTorch runs it through strided bf16 kernels. One
12,950-row chunk took 9.09 ms eager and 1.70 ms compiled, an estimated 13% of an H3 Flash
1024 × 576 × 73 generate. On 2026-12-06 a `torch.compile` of
that one function, with emulated precision casts so each bf16 rounding matched, made every clip
byte-identical, in four studio rounds at seed 7. Eager ran beside the first two:

| Clip | Eager (s) | Compiled (s) |
|---|---:|---:|
| Base, 512 × 288 × 73, warm | 101.58 | 91.52 to 94.72 |
| Base, 512 × 288 × 73, cold | 232.25 to 241.2 | 234.29 to 249.51 |
| Flash, 1024 × 576 × 73, warm | 60.17 | 55.98 to 61.87 |
| Flash, 1024 × 576 × 73, cold | 143.6 to 153.49 | 140.2 to 156.33 |

The base warm clip won every round. The Flash warm clip did not, and eager has one warm sample.
The cold clips overlap. Base landed up to 8.3 s above the eager range in the first round, and
up to 4.7 s above it once the compile ran in one thread, so the compile does not ship. A third
compile still ran inside the first request after the load warm-up: the pipeline passes cos and
sin in float32, and the warm-up passed bf16. A warm-up in float32 is untested.

Each NVFP4 activation reads its amax in one pass. torchao 0.18 takes the per-tensor amax as
`torch.max(torch.abs(x))`, which writes the whole absolute value and reads it back, before
every quantized linear. The infinity norm is the same exact maximum in one read: 4.72 ms
against 1.58 ms for 12,950 rows by 14,336, inside a 15.1 ms NVFP4 linear, byte-equal on NaN,
infinity, -0 and subnormals. The child registers its own linear, mm and addmm handlers that
quantize the input that way and hand it to torchao's handlers, and it refuses to start if
those handlers no longer compute the amax as above. On 2026-12-06, base H3 at
512 × 288 × 73, seed 7, one studio at a time, every clip was byte-identical:

| Clip | torchao amax (s) | One-pass amax (s) |
|---|---:|---:|
| Base, 512 × 288 × 73, cold | 235.9 | 232.43 |
| Base, 512 × 288 × 73, warm | 102.21, 101.35 | 96.27, 94.7 |

The drive track takes the target audio rows. The child encodes it with the audio VAE, writes it
where the sampler would draw noise for the clip's sound, and counts those rows as conditioning,
so every step holds them at the clean end, t = 1. It restores the count before the rows are
unpacked. diffusers has no such input; the child inserts one step before each workflow's
timestep plan and one before its unpack, in all three workflows. A drive adds no rows and no
guidance. On the DGX Spark on 2026-12-08, through the studio at 512 × 288 and 73 frames, a warm
first-frame clip with seed 42 took 101.8 s with a drive against 100.8 s without one on base, and
15.9 s against 15.6 s on Flash. Through the child, free memory fell to 48.95 GiB on a driven base
clip against 48.43 on a text one. On the CPU, with diffusers' real blocks, the drive rows left the loop bit-identical to the
encoded track. Without a drive, the clips before and after this step decoded to the same frames and
sound, base and Flash.

Video edit runs without pinned frames. On 2026-12-09, a 9.4 s subject swap at 512 × 288, 50 steps, seed 0, two painted frames pinned over sigma 1.0 to 0.80 moved the released weights from camera r 0.61, motion r 0.58 and SSIM 0.46 against the source to 0.56, 0.60 and 0.48.
The Remake LoRA on the Mac, at 832 × 480 with its own pins, scored 0.95, 0.95 and 0.73 on the same source. The gap is not the pins, so Remake ships as a LoRA.

A reference clip goes on a 288-pixel short edge. On the DGX Spark on 2026-12-09, Flash at
512 × 288 × 73 with one 73-frame clip of a ball rolling on a curve, seed 7, through the studio:

| Clip short edge | Clip rows | Seconds per step | The ball's path |
|---:|---:|---:|---|
| 288 | 3,168 | 3.4 | follows the clip within 2 px |
| 384 | 5,544 | 5.1 | follows |
| 512 | 9,856 | 9.2 | two ghost balls and a flat copy of the clip, one seed |
| 768, the pipeline's own | 22,176 | 25.1 | follows |

A text run of the same size takes 1.5 s per step, and base H3 with the clip at 288 takes 4.0.
The source clip was 512 × 288, so the edges above 288 are upscales. The Mac measured its own
ladder and agrees. With a sharp 1080p source, Flash at 1280 × 704 × 73 on the Mac kept the person
at both 288 (3,168 rows, 615.7 s) and 448 (7,700 rows, 820.5 s), and 288 kept a sweater's band
better, so 448 bought nothing.

Stills beside pictures had two candidate layouts, tried on one build on 2026-12-09: `fl2va` with
each picture on its own rotary slot after the text, as the Mac packs them, against Viggle's
`ref2va` splice. The case was a red ball pinned by stills at frames 0, 36 and 72, and a picture
of a blue cube that no still shows, at 512 × 288 × 73, seed 7, on Flash and on base in Fast mode.
Both put the ball within 6 px of its still on every pinned frame of all 12 cases. Both kept the
cube poorly, because the stills contradict it: it showed between stills and was gone at the next
pinned frame. Share of sampled frames that show the cube:

| Case | `fl2va` | `ref2va` | `fl2va` s | `ref2va` s |
|---|---:|---:|---:|---:|
| Flash, frames 0, 36 and 72 | 0.00 | 0.31 | 20.1 | 18.8 |
| Flash, the same with a drive track | 0.00 | 0.08 | 20.8 | 19.3 |
| Flash, the same with nine pictures | 0.23 | 0.00 | 27.8 | 24.4 |
| Flash, frame 36 alone, first run of the child | 0.46 | 0.46 | 112.0 | 105.0 |
| Base, frames 0, 36 and 72 | 0.00 | 0.00 | 53.7 | 49.1 |
| Base, frames 0 and 72 | 0.00 | 0.00 | 50.9 | 45.4 |
| Base, the same with nine pictures | 0.00 | 0.00 | 73.1 | 64.0 |

`ref2va` ships. Placement tied, it is 3 to 12% faster because the stills are not in the vision
presentation, and only it runs stills with a picture and a reference track: ball within 1 px,
19.2 s on Flash and 51.4 s on base. Viggle releases each still from 1 - t = 0.9; this child holds
every still through every step, and the release is untested on these weights.

A picture goes on a 512-pixel short edge. On 2026-12-09, through the studio, 512 × 288 × 73,
seeds 7 and 42, one picture alone at three edges: a mug printed with "OI 42", a 20-pixel line of
text, a star and a stripe kept every mark at 512 and at 2048, and at 288 the small line broke into
other letters. A plain blue cube kept its look at all three. Warm seconds:

| Picture short edge | Flash | Base, Fast mode |
|---:|---:|---:|
| 288 | 16.7 | 43.3 |
| 512 | 17.6 | 45.2 |
| 2048, the pipeline's own | 57 | 157 |

In the same window, stills that show the picture's cube kept it in every sampled frame, with the
picture and without it, on both models and both seeds, so the stills carry what they show.

## HyperFlow H3 Flash

`minimax_h3_flash` runs [HyperFlow H3 Flash](https://huggingface.co/VideoRebirthAI/hyperflow-h3-flash),
Video Rebirth's pruned H3, on this child with `--flash`. Generate takes the same keyframes, listed media and drive track as Base under the limits above.
Flash runs six steps and has no Fast mode. Viggle Remake requires Base.

The time estimate is fitted on the five text runs in the measurement table, including the
345-frame clip, and reads each within 7.2%. It counts six forwards; the tail pays 0.66 s per
megapixel plus 1.178 s per second of audio mux.

The Flash text clips' sound measured 6.8 dB quieter than base H3 at seed 7; the picture clips
were level. The child lifts a text-only clip's generated sound by 6.8 dB to match base H3. A
picture clip, a keyframe clip, a clip with a track, an edit and a clip with listed media keep the
model's own level. On Spark on 2026-12-11, a Flash edit read -22.1 LUFS without the lift against
-41.5 on Base, and picture + clip -29.6 against -33.8: those runs are already louder than Base.

Flash keeps base H3's encoder, VAEs and workflows. It replaces the two transformers with its own,
13.7 and 13.9 billion parameters against about 31 billion, where most large layers are low-rank
pairs. Its sampler hands each step the time it steps to as well as the time it is at, so the
child swaps Flash's two sampler blocks into the three workflows before it builds the pipeline. A
swap on a built pipeline does not reach the blocks it runs. The block swap is Flash's private
code, so the child checks that it replaced three of each and refuses to start otherwise.

The transformers land in NVFP4 from the bf16 files, as base H3's do. The low-rank pairs, the
per-block AdaLN projections and the output norm stay in bf16, as Flash's own code keeps them. The
last two take a 16-wide input, which the NVFP4 kernel refused.

### Weights

The child fetches `fl2va_bf16/` and `ref2va_bf16/` of `VideoRebirthAI/hyperflow-h3-flash` at revision
`6834923e1a9ca4d15a2349a622b6677bea1404cb`, 52 GiB, and the encoder and VAEs of the base release.
It never fetches the base transformers. The sampler comes from the
[`hyperflow-h3-flash`](https://github.com/Video-Rebirth/hyperflow-h3-flash) package at commit
`dc67ea7`, pinned in the child's script header. Deleting Flash's storage removes only its
transformers; the encoder and the VAEs belong to base H3. Flash's storage lists the base release
as well, so deleting base H3's storage now shows Flash as missing those files, not as ready.

The weights are a Model Derivative of MiniMax-H3 under the MiniMax H3 Community License Agreement.
It is not an open-source license. It does not cover use in the European Union, the United Kingdom,
the Republic of Korea or the United States without MiniMax's authorization, and it includes an
Acceptable Use Policy.

### Measured

On the DGX Spark, 2026-11-24, through the Studio operations API, seed 7, warm:

| Clip | Base H3, Fast mode (20 steps) | Flash (6 steps) |
|---|---:|---:|
| Text, 512 × 288, 124 frames | 79.5 s | 32.1 s |
| Text, 1024 × 576, 124 frames | 380.8 s | 138.5 s |
| Text, 1280 × 704, 124 frames | 716.7 s | 261.7 s |
| Two pictures, 512 × 288 | 397.1 s, through the child directly | 142.5 s |
| One picture and a 5 s track, 512 × 288 | 222.9 to 360.6 s | 82.2 s |

A Flash step costs about nine tenths of a base step: attention costs the same, and attention
dominates at these sizes. The gain is the step count. The first clip of a child takes about 95 s
more, against about 135 s for base H3, and the loaded model holds 43.1 GiB against 62.3.

The clips at 1280 × 704 and at 345 frames kept one coherent subject, as did text and two pictures at
seeds 7, 8 and 9. The MLX notes warn that a short schedule fails first on long clips; these runs
did not show it, but none ran past 345 frames, the cap of this backend.

## LoRAs

Base and Flash take LoRA files for the transformer. List each file in a `[[minimax_h3.loras]]`
table under `[minimax_h3]`. The keys are the ones in
[the configuration reference](../../../../../../docs/reference/configuration.md#loras), with
`credit`, as on the Mac. `modes` can name `generate` and `edit` here; a table that names a
Mac-only mode stops the studio at start. Flash reads the same tables, but does not offer one that
names a `transformer`, because only Base runs it.

The child reads a file with diffusers 0.43's `MiniMaxH3LoraLoaderMixin.lora_state_dict`, which
converts each known layout to diffusers' module names. It then adds each pair as a forward hook
on its module: the output plus scale × B(A x), with A and B in bf16 beside the NVFP4 weight. It
does not add the LoRA into the weights:

- A merge into bf16 already loses most of a small update. SGLang's H3 documentation
  (`sglang_h3.mdx`, lines 865 to 867): "Distilled adapters such as the Larry Turbo LoRA sit below
  a BF16 ulp of most weights, and a merge drops 77–97% of their update in typical layers".
- A merge before NVFP4 rounds the weight and its delta together to four bits. The HyperFlow
  LoRA added that way drew a round blob, where the same LoRA beside the weights drew a clean
  kite (the section below).
- A merge would reload the transformer for each change of LoRA. A hook goes on and off in
  under 2 s.

PEFT also runs on NVFP4 weights unmerged, but it cannot wrap Flash's low-rank pairs.

Measured on the DGX Spark on 2026-12-09, at 512 × 288 and 73 frames, with seed 7:

| Run | Layers | Memory added | Clip |
|---|---:|---:|---:|
| Base, no LoRA, 50 steps | | | 96.5 to 106.9 s |
| Base, studio1939-strong | 208 | 0.31 GiB | 108.0 s |
| Base, LineartAnime | 363 | 0.63 GiB | 126.0 s |
| Flash, no LoRA | | | 16.0 to 17.0 s |
| Flash, studio1939-strong | 196, and 12 in removed blocks | 0.29 GiB | 17.7 s |

Taking a LoRA off frees what it took, and the next clip without it is byte for byte the clip
from before, on Base and on Flash.

What a job gets:

- A part in a block that Flash removed is skipped. The rest of the LoRA applies, and the result
  lists the LoRA with its skipped layers and the removed blocks they sat in.
- A part with no layer in the model, or with a layer of another width, refuses the job: "LoRA
  {id} has parts this model cannot take (n of m). No clip was made." The Mac says the same. For
  example, LineartAnime trains the AdaLN projections at Base's 2688 wide, and Flash reads 16, so
  Flash refuses it.
- A file trained for clips without pictures does not run in a clip with pictures, and the
  reverse. A file in diffusers' own names, with no partition, is a file for clips without
  pictures.
- A LoRA runs beside a drive or a reference track on Generate and Edit. A LoRA is a forward
  hook on the transformer's layers, which read audio rows as they read video rows, and Remake
  already runs its LoRA with a drive. A reference track, or a listed sound, always comes with a
  picture or a clip, so only a file trained for clips with pictures runs beside one. On Spark on
  2026-12-11, a drive beside studio1939-strong kept its sound, and that file refused a picture
  with a reference track, as the rule above says.
- Remake of a silent source keeps no soundtrack, so the clip it makes is silent too.
- A LoRA that declares a transformer, such as Remake, takes no pictures, clips or audio
  references, whatever its table says: its run refuses them, and its plan does too.

Some community LoRAs damage Base at the scale their card names. The table lists the LoRAs that
were run. It is an example, not a default. Read each license before you use a LoRA.

| LoRA | Repository and revision | License | Size | Base | Flash |
|---|---|---|---:|---|---|
| studio1939-strong | `lovis93/studio-1939-old-animation-lora-minimax-h3` @ `19214d4c` | MiniMax H3 Community License | 262 MB | At 1.0 the subject melts. At 0.25 it holds, with a weak style | At 1.0 the style holds, and the subject distorts at one seed of two |
| Realism-People | `fal/MiniMax-H3-Realism-People-LoRA` @ `039cc857` | MiniMax H3 Community License | 131 MB | At 0.7 the scene smears | Not run |
| LineartAnime | `DiffSynth-Studio/MiniMax-H3-LoRA-LineartAnime` @ `6277f8b6` | Apache-2.0 | 1.26 GB | Clean | Refused, by its AdaLN parts |

### Viggle Remake

Remake (`Viggle/Viggle-Remake` @ `7e5be143`, `lora_lowrank/swap-r128/pytorch_lora_weights.safetensors`,
1.34 GB, sha256 `0257365e…`) edits a source clip toward one to four painted frames. Use Viggle's
own file here. The Mac's Phosphene build of it is laid out for the MLX runner, and diffusers
does not read it. Its table declares what it needs:

```toml
[[minimax_h3.loras]]
id = "remake"
label = "Remake"
path = "~/.cache/open-imagine/h3-loras/viggle-remake-swap-r128.safetensors"
modes = ["edit"]
transformer = "fl2va"
keyframes = [1, 4]
pictures = false
credit = "Powered by Viggle Remake (https://huggingface.co/Viggle/Viggle-Remake)"
```

It runs on Base only, as Viggle's `inference/sample.py` runs it: the FL2VA transformer in the
picture slot, Viggle's six-step swap grid, the source first and its own sound held as the
drive, and each painted frame shown as a picture and pinned on its frame until the noise falls
below 0.9. Flash does not offer it, and refuses a run that names it. The conditioner reads each painted frame by its text label only,
as on the Mac: through diffusers' vision tower the swap followed the source at 0.53 motion
correlation against 0.71 by label.

FL2VA runs in bf16, not NVFP4. In NVFP4 it followed the source at 0.61 against 0.89, both with
Viggle's own script. A Remake therefore swaps the child's weights:

1. It frees both NVFP4 transformers and lands FL2VA in bf16, about 30 s.
2. It frees the encoder once the prompt is encoded, so the forwards run beside FL2VA alone.
3. The next Base job frees FL2VA and lands both NVFP4 transformers and the encoder again, about
   120 s. A Remake after a Remake lands only the encoder.

So the warm path bends for Remake only: a Base job after a Remake pays a load that a Base job
after a Base job does not. On the DGX Spark, the studio held 92.1 GiB while a Remake encoded,
109.9 GiB through its forwards, and 87.2 GiB idle after it, against 62.3 GiB for the NVFP4 pair.
A config with a Remake table budgets the 87.2, and admission charges a Remake its own peak.

## HyperFlow 8-step LoRA: investigated and rejected

Video Rebirth's [8-step LoRA](https://huggingface.co/VideoRebirthAI/hyperflow) for the full-size
transformers, revision `5bde94d7`, 2.8 GB, rank 256, does not ship. It was measured on the DGX
Spark on 2026-12-08 through the child, at 512 × 288 and 124 frames, text, seeds 42, 7 and 1234,
a kite prompt and a speaking prompt, against base H3 and Flash.

| Run | Steps | Mean clip | Held |
|---|---:|---:|---:|
| Base H3 | 50 | 165.3 s | 69.1 GiB |
| Base H3, Fast mode | 20 | 72.1 s (kite only) | 69.2 GiB |
| LoRA added into the weights before NVFP4 | 8 | 37.2 s | 69.5 GiB |
| LoRA beside the NVFP4 weights, as its release loads it | 8 | 46.0 s | 70.1 GiB |
| LoRA'd layers kept in bf16, `t2va` transformer only | 8 | 47.4 s (kite only) | 98.1 GiB |
| Flash | 6 | 27.0 s | 46.1 GiB |

- Against Flash, the LoRA drew a clearer kite at two of three seeds, at 1.7 times Flash's time and
  half again its memory. On the speaking prompt Flash was as good.
- The LoRA added into the weights, the only form near Flash's time, drew the kite as a round blob
  at one seed. The form the release uses, and the bf16 one, drew a clean kite at all three.
  Adding the LoRA before NVFP4 rounds the weight and its low-rank delta together to four bits.
- The LoRA kept base H3's composition at one seed in three. Fast mode kept it at all three, at
  44% of base H3's time.
- One LoRA forward costs what a base forward costs, about 3.2 s here, against 2.65 s for Flash,
  read from the step counts of the runs: Flash keeps 47 of 50 blocks and runs low-rank pairs in 17.
  The LoRA targets nearly every linear, so keeping both transformers in bf16 would hold about
  124 GiB, more than the Spark has.
