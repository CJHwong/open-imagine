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
- Up to nine pictures of who or what to show, on no frame. The prompt names them as
  `<Picture 1>` on, in the order sent, after the stills when there are stills. Without stills
  they run `ref2va`. With stills they run `fl2va` as the Mac runs them: each picture on its own
  canvas, at `reference_edge` on its short side, on one rotary slot after the text. The Mac
  packs the picture rows before the stills and this child packs them after. Attention has no
  mask, so that changes only the order the conditioning noise is drawn in.
- An audio track with at least one picture, named `<Audio 1>`. The track steers the sound the
  model generates, as a voice or a sound to follow, but the pipeline places it before the clip
  on its own clock, so the picture is not timed to it and the clip carries the generated sound.
  The pipeline refuses a track with no picture, and a track beside stills: no released
  workflow takes both, and a still sent as a picture would lose its frame.
- A drive track, sent with `"role": "drive"`, on text, keyframes or pictures. The clip follows
  the track and carries it as its sound, from `start_seconds` in, padded with silence to the
  clip's length. A track sent without a role is still the reference track above.
- No clip as a reference. `ref2va` takes three, and the studio does not offer them: on
  2026-11-24 one clip took 22 times a text run at 512 × 288 and copied its own scene over the
  picture beside it, and three clips ran the Spark out of memory even at 288p.
- 73 to 345 frames at 24 fps, which is 3 to 14.4 s. The pipeline's own floor is 5 s, a class
  property that only its two input checks read. The child lowers it to 3 s, the Mac backend's
  floor. On the DGX Spark on 2026-12-02, at 512 × 288 and 73 frames, Flash text, Flash first and
  last frame, and base text each made a 73-frame clip with 3.05 s of audio.
- 50 steps, the default of diffusers and SGLang, or 20 in Fast mode. 50 is not a limit of the
  weights: the MLX backend runs the same base checkpoint at eight transformer calls. No shorter
  schedule was tried here.

Edit, LoRAs, the 2K regenerate and the release's prompt system (Context-IR) are not offered.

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
A picture adds about 3.78 thousand tokens to each step. Two pictures solved to 3.77 at 512 × 288
and 3.79 at 1024 × 576, so the cost does not move with the clip: the picture is encoded at its own
size. A clip with a track keeps the measured 4.4 factor instead.
The slow figure counts the 49 forwards of a full run; `fast_forwards` counts Fast's 19, so a
Fast clip is planned at its own size.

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

## HyperFlow H3 Flash

`minimax_h3_flash` runs [HyperFlow H3 Flash](https://huggingface.co/VideoRebirthAI/hyperflow-h3-flash),
Video Rebirth's pruned H3, on this child with `--flash`. It takes the same inputs as base H3 here:
text, a first or last frame, up to nine pictures, and pictures with a track. It runs six steps and
has no Fast mode.

The time estimate is fitted on the five text runs in the measurement table, including the
345-frame clip, and reads each within 7.2%. It counts six forwards; the tail pays 0.66 s per
megapixel plus 1.178 s per second of audio mux.

The Flash text clips' sound measured 6.8 dB quieter than base H3 at seed 7; the picture clips
were level. The child lifts a text-only clip's generated sound by 6.8 dB to match base H3. A
picture clip, a keyframe clip or a clip with a track keeps the model's own level.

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
