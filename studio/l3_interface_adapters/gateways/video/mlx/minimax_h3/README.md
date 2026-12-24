# MiniMax H3

Experimental MiniMax H3 Q8 generation on Apple Silicon, through Open Imagine's Video workspace.
The built-in integration drives Phosphene's staged runner at commit
`63893b3f33a62316a8b2065bcfba69ec0cc49aff`. Each large component leaves memory before the next loads.

## Current scope

- Text to video with native stereo audio, 24 fps, 73-175 frames on the `17n+5` grid, which is
  about 3 to 7.3 seconds. The page has presets for 73, 124 and 175 frames, and its slider takes
  every 17-frame step between them.
- Up to three keyframes, each on its own frame. A still at frame 0 is the first frame. A still on
  the last frame is the last frame, and a still on any other frame is a keyframe there.
  Each still is cover-cropped to the canvas. The page puts stills without a frame on the first
  frame, then the last frame, then the middle, and gives a captured frame the nearest free frame.
- Up to nine pictures of who or what to show, on no frame, beside the keyframes. The engine
  numbers the keyframes first, so with one keyframe the first picture is `<Picture 2>`, and the
  page's tray shows each label. Each picture is encoded at 512 pixels on its short edge and must be
  within 4:1. A cutout goes on white. On 2026-11-24 two pictures at 512 x 288 and 73 frames took 99 s against 77 s for
  text; at the engine's default of 2048 they took 599 s and carried one picture's backdrop into
  the scene. Two were run. Flash takes pictures on its own picture pack: see [H3 Flash](#h3-flash).
- Reference clips and audio references, listed in `references` beside the pictures, in the order
  the prompt numbers them: up to 3 clips, 3 sounds and 12 references together, the engine's own
  limits. A run with one of them sends its pictures in the same ordered list and runs on the
  reference pack, `h3-ref-dit-q8` (Flash: `h3-flash-ref-dit-q8`), which it refuses by name when
  the folder is incomplete. Text, keyframes and pictures alone keep the transformer and the request
  they always had. A clip is read at 288 on its short edge and cut to the clip being made, needs
  22 frames at 24 fps, and must be within 4:1; `with_sound` adds its soundtrack. A sound needs a
  picture or a clip beside it, because the model has no layout for a sound alone. Keyframes and a
  drive track go beside them. The gateway reads each clip and sound before the worker starts and
  refuses one it cannot take by its number. The [measured runs](../../../../../../docs/reference/measured-memory-and-time.md) cover selected combinations.
  Generate allows 21,438 listed rows on Base or 14,430 on Flash. Edit allows 9,216. An edit takes them after its source, one
  clip fewer, and takes keyframes as Generate does.
- An audio track drives the clip, for example a voice for lip sync. The clip keeps that track as
  its sound. WAV, MP3, FLAC, OGG, M4A and AIFF decode in memory, including an M4A that keeps
  its index after its audio data. A track sent without a role is a reference on Generate, as on
  CUDA. It drives the clip on Flash without its picture pack and under a LoRA that takes no
  pictures, because a reference needs a picture.
- A drive track can start part way in, at its `start_seconds`. The engine reads the track from
  there for the picture and for the delivered sound alike, and pads it with silence to the
  clip's length. A start that leaves less than 0.25 s of sound is refused before the model
  loads, with "The soundtrack ends before its start" when no sound is left at all. The worker
  checks it on the samples the engine reads, so the check and the engine agree to the sample.
- A Generate run can leave its sound out, with `include_audio` false or the page's audio switch.
  The joint denoise runs as before, so the picture stays the same, and the run skips the audio
  decode and writes an MP4 with no audio stream. A silent clip takes no audio track, and an
  extend or a video-to-audio run cannot be silent. Each of these pairs is refused by name.
- Landscape, portrait and square canvases. The initial landscape canvas is 512 x 288. The high
  quality class is 1280 x 704 and 704 x 1280, the same sizes as LTX's. On a 64 GiB Mac the
  memory gate takes them up to 158 frames. See "Memory gate" below.
- These canvases are the page's menu, not a limit. Through the API a clip can have any ratio,
  for example 640 x 480 for a 4:3 picture. Each side is from 256 to 1280 pixels, on the 32 pixel
  grid, and the clip has no more pixels than 1280 x 704. The memory gate estimates such a size
  by its packed rows, as it does for the sizes on the menu.
- The base schedule uses nine sigma points and eight transformer evaluations.
- Fast mode runs four on the same weights. It was measured up to 1024 x 576 at 124 frames with one keyframe. See
  "Fast mode" below.
- LoRA files that your settings list. See "LoRAs" below.
- Extend: a source clip of up to 6.04 s (145 frames at 24 fps), plus 73 to 175 new frames in steps of 17, with an optional
  ending frame on the last frame of the result. Fast mode is off for it. The engine reads the source on its own size, put on the 32-pixel
  grid, at 24 fps. A 30 fps source keeps its duration. The engine re-encodes the source part,
  and the result is the source and then the new frames.
- Video to audio: a source clip of up to 5.17 s (124 frames at 24 fps) gets a new soundtrack. The result copies the
  source's picture stream without a re-encode, at the source's own rate, and replaces only the
  sound. In the measured runs the picture stream's MD5 matched the source's.
- A source clip is read in memory. A clip that ffprobe cannot read is refused with "H3 could not
  read the source clip.", which names no file.
- A source larger than the largest canvas is scaled down to fit 1280 pixels a side and the pixels
  of 1280 x 704, keeping its ratio, and then put on the 32-pixel grid, which can move the ratio a
  few percent: a 1920 x 1080 phone clip is read at 1248 x 704. An extend delivers that size. A video-to-audio run reads the scaled copy and
  still delivers the source's own picture. A source whose short side ends under 256 pixels is
  refused. Time and memory follow the scaled size.
- Edit: a source clip of 0.92 to 7.29 s is remade at the size and length the person picks, as on
  Generate, with up to nine pictures. The source must be at least as long as the clip it makes.
  The prompt opens with "The target video is an edited version of <Video 1>.", once. The edit
  runs on the [reference pack](#the-reference-pack), and Flash's on its picture pack; without
  the pack, the run is refused with the step that fetches it. Fast mode is off for it.
- Remake: a LoRA whose table says `transformer = "fl2va"`, such as Viggle Remake, runs an edit
  on the first pack, `h3-dit-q8`, with 1 to 4 painted keyframes and the source's own sound. It
  runs six forwards and lets the keyframes go once the noise falls below 0.9. A source with no
  sound makes a silent clip, as on CUDA, and not a sound the model invents. It runs on Base
  only; Flash refuses it.
- Ordered batches use Studio's sequential fallback. One child renders one clip.
- Cancellation stops the owned process group, including its media encoder.

Prompt rewriting, Looks, templates, clips longer than 175 frames and
distilled Fast adapters are not offered in this version. A keyframe has no strength setting.
Base H3 and H3 Flash each publish a time estimate fitted to text runs on an M5 Pro
with 64 GiB. Base H3's table is in `capabilities.py`. Its runs reach 1024 x 576 at 175 frames;
past that, older runs took about 8% longer than its figure.
Edit, Remake, Extend and Video to audio have their own constants in `capabilities.py`, with the runs they read. An extend or a video to audio is priced from the source's size and length, which the page reads off the clip. A Flash extend and video to audio each rest on two runs, and a Flash edit on three, at 512 x 288 or 1024 x 576 and at 1280 x 704, with Base's growth past them.
See "H3 Flash" below.

## Install the engine

Use an Apple Silicon Mac with 64 GiB of unified memory, `uv`, git and ffmpeg/ffprobe on PATH.

The first clip on the page installs everything, and so does `uv run studio --prepare`. The prepare
clones the engine at its pinned commit, downloads the weights and builds the worker's environment.
It refuses at the start when the disk has no room. It skips each part that is complete, so a stopped
prepare goes on where it was, and an install by hand stays as it is.

| Model | Download | On disk |
|---|---|---|
| Text encoder and VAEs, which both models read | 34.1 GB | 34.1 GB |
| Base H3 | 35.3 GB | 35.3 GB |
| H3 Flash | 15.9 GB | about 20 GB, and 16 GB more until the conversion ends |

Read the [model terms](#license) first: their territory excludes the EU, the UK, the Republic of
Korea and the USA.

To install base H3 by hand instead, run this from the Open Imagine repository:

```sh
git clone --filter=blob:none --no-checkout https://github.com/mrbizarro/minimax-h3-mlx.git \
  ~/Library/Caches/open-imagine/engines/minimax-h3-63893b3
git -C ~/Library/Caches/open-imagine/engines/minimax-h3-63893b3 checkout --detach \
  63893b3f33a62316a8b2065bcfba69ec0cc49aff
uv run python -m studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.download
```

The worker declares the engine's packages in a PEP 723 header, pinned to the versions in
`engine-requirements.txt`. `uv` builds and caches that environment in the model's prepare, which the first clip on the page
starts, so there is no `uv venv` and no `uv pip install`. The prepare needs network access for the
packages.
The engine stays a source checkout, and the worker checks its commit and tracked source.

The download utility pins every source revision and fetches the model terms. It downloads
[`pipenetwork/MiniMax-H3-MLX-8bit`](https://huggingface.co/pipenetwork/MiniMax-H3-MLX-8bit/tree/e55f97c8ebf340066de8d6b4554a2a6767fe54e9)
at revision `e55f97c8ebf340066de8d6b4554a2a6767fe54e9` into `h3-dit-q8`. The pack is already
quantized to eight bits and holds seven shards, its index, its config and its quantization
config. The utility also fetches the Q8 text encoder, the compact VAEs and tokenizer, and the
upstream text configuration. It never loads a model. The engine's own download script follows
branch tips, so use this utility for reproducibility.

### The reference pack

A clip or a sound as a reference, and an edit, run on a second transformer: MiniMax's own
`Ref2VA/transformer`, which reads pictures, clips and sounds in order. Remake does not: its LoRA
was trained on the first one, `h3-dit-q8`.
Fetch the pack with `--reference`:

```sh
uv run python -m studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.download --reference
```

It downloads
[`blackestk/MiniMax-H3-Ref2VA-MLX-pruned-Q8`](https://huggingface.co/blackestk/MiniMax-H3-Ref2VA-MLX-pruned-Q8/tree/01ae4a8369511dfe0c26f631ee9d6b67b83e2945)
at revision `01ae4a8369511dfe0c26f631ee9d6b67b83e2945` into `h3-ref-dit-q8`: five shards, 21 GB,
with its index, configs, `LICENSE`, `NOTICE` and model card. blackestk pruned the AdaLN
projections onto a 64-wide timestep curve and quantized the core to eight bits; the files are
modified, as the `NOTICE` says. The terms are the MiniMax H3 Community License, as for the other
weights; its territory excludes the EU, the UK, the Republic of Korea and the USA.

A reference clip reads at 288 on its short edge; an edit reads its source at the output's short
edge, and Remake on the output's canvas. The vision tower reads a reference with the released
processor's statistics, 0.5 and 0.5, where a keyframe outside references keeps the engine's CLIP
statistics.

## Run in Studio

```sh
uv run studio \
  --config studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/studio.toml --port 8873 \
  --private-results-dir /tmp/open-imagine-h3-private
```

Add `--stub` to verify the form without loading models. The sample config offers
H3 and the existing LTX-2.5 backend. An ordinary config can add `minimax_h3` to
`visible_video_backends` after installing its engine and weights.

The optional `[minimax_h3]` settings are `engine_dir` and `model_dir`.
Defaults match the commands above. Startup does not inspect or load weights.
The worker checks the engine commit and tracked source before running.
Generation stays offline and refuses incomplete weights.

H3 ships with Studio. If an earlier setup installed `open-imagine-minimax-h3`, remove
that distribution from Studio's environment (`uv pip uninstall open-imagine-minimax-h3`)
and remove its old `--with` option. Its entry point would otherwise conflict with the
built-in `minimax_h3` ID; duplicate-ID protection remains enabled.

## H3 Flash

HyperFlow H3 Flash is a second Video model on this engine, with the id `minimax_h3_flash`. It is
H3 trained to finish in six steps, where base H3 takes eight. Each step tells the transformer the time that
it is at and the time that it steps to, and the model has three blocks fewer. Studio changes two
functions of the loaded engine in memory for it, so the engine tree stays at its pinned commit.

Flash uses the engine, the text encoder and the VAEs of base H3, and not its transformer. A prepare
of Flash installs those parts, so base H3 is not needed first. Flash
adds one transformer pack, `h3-flash-dit-q8`, in the same model folder. It reads the
`[minimax_h3]` settings and has no section of its own.

Flash takes text, up to three keyframes and an audio track, at the sizes and lengths of base H3.
With the [picture pack](#install-the-flash-picture-pack) it also takes up to nine pictures,
beside the keyframes, reference clips and sounds, as Base does.
It offers the LoRAs of the `[[minimax_h3.loras]]` tables, with the limits in [LoRAs](#loras).
No run tried a LoRA on the Flash weights, so one can fail or make a poor clip. A
LoRA trained on base H3 can fit the distilled weights badly. Flash refuses Fast mode.

### Install the Flash pack

A prepare does this. No pack in the engine's layout is published, so it downloads the INT8 release,
converts it on the CPU, and deletes the download. On an M1 Pro with 32 GB, beside other work, the
conversion took 12 minutes, and its files matched the pack on the M5 Pro byte for byte. These are
the same steps by hand.

Download the INT8 transformer and the model terms at the pinned revision. It is about 16 GB.

```sh
hf download VideoRebirthAI/hyperflow-h3-flash \
  --revision 61f1311bb1c8fac290d1c5121f4ebbb44525f446 \
  --include "fl2va_int8_convrot/*" LICENSE NOTICE \
  --local-dir ~/Library/Caches/models/src/hyperflow-h3-flash
```

With Studio stopped and the GPU free, convert it in an ephemeral environment with the engine's
pins. The converter makes each layer dense, gives it the engine's names and quantizes it to Q8.
It holds one layer at a time. Run it from the Open Imagine repository.

```sh
uv run --no-project --python 3.11 \
  --with-requirements studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/engine-requirements.txt \
  python scripts/convert_h3_flash.py \
  --engine ~/Library/Caches/open-imagine/engines/minimax-h3-63893b3 \
  --src ~/Library/Caches/models/src/hyperflow-h3-flash/fl2va_int8_convrot \
  --out ~/Library/Caches/models/minimax-h3/h3-flash-dit-q8
```

The shipped `studio.toml` already offers `minimax_h3_flash` and opens Video on it, so no config change is needed.

### Install the Flash picture pack

This pack is optional. Only a clip with pictures needs it. Base H3 reads pictures with the
weights of every other clip, but HyperFlow distilled `ref2va` on its own, so Flash has a second
transformer for pictures. It has one block fewer than base H3, where the first pack has three.

Download it at the same revision. It is about 16 GB, and the converted pack is about 20 GB. The
terms are the MiniMax H3 Community License, in the `LICENSE` that the Flash pack recipe downloads.

```sh
hf download VideoRebirthAI/hyperflow-h3-flash \
  --revision 61f1311bb1c8fac290d1c5121f4ebbb44525f446 \
  --include "ref2va_int8_convrot/*" \
  --local-dir ~/Library/Caches/models/src/hyperflow-h3-flash
```

Convert it with the same converter, with Studio stopped and the GPU free. It took 368 s on an
M5 Pro with 64 GiB.

```sh
uv run --no-project --python 3.11 \
  --with-requirements studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/engine-requirements.txt \
  python scripts/convert_h3_flash.py \
  --engine ~/Library/Caches/open-imagine/engines/minimax-h3-63893b3 \
  --src ~/Library/Caches/models/src/hyperflow-h3-flash/ref2va_int8_convrot \
  --out ~/Library/Caches/models/minimax-h3/h3-flash-ref-dit-q8
```

Then restart Studio. Flash reads the folder at start: with the pack it reports `max_pictures: 9`
and `pictures_with_keyframes: true`, and without it `max_pictures: 0`. A clip with pictures runs
on this pack, and every other clip runs on the first one.

Measured on 2026-12-01 on an M5 Pro with 64 GiB, through this integration's gateway and worker,
with one picture, 73 frames and seed 42, one run at a time:

| Size | Input | Picture pack | First pack |
|---|---|---|---|
| 512 x 288 | One picture | 77 s | 67 s |
| 768 x 448 | One picture, four scenes | 134 to 151 s | 135 to 146 s |
| 768 x 448 | A first frame and one picture | 151 s | not run |

The first pack reads a picture too, but it does not hold the subject: in the four scenes it
changed the subject's clothes in three, and the picture pack kept them in all four. So Studio
never sends a picture to the first pack. Each 768 x 448 run peaked at 28.1 to 28.6 GiB in the
worker, and macOS free memory fell by 26.4 to 27.8 GiB. No run gave Flash more than one picture,
or a picture at a larger size or a longer clip.

### Time estimate

`POST /api/v1/videos/plan` names the seconds of a Flash clip. The fit comes from five text runs
through the Studio API on an M5 Pro with 64 GiB, at Q8, one run at a time.

| Size | Frames | Measured | Plan |
|---|---|---|---|
| 512 x 288 | 73 | 59 s | 60 s |
| 512 x 512 | 124 | 170 s | 180 s |
| 768 x 448 | 124 | 247 s | 250 s |
| 768 x 448 | 175 | 388 s | 380 s |
| 1024 x 576 | 124 | 511 s | 510 s |

The figure has no term for a keyframe. One first frame took 181 s at 512 x 512 and 124 frames.
A first and a last frame took 277 s at 768 x 448 and 124 frames. Add about 6 to 12% for a clip
with keyframes. It has no term for a picture either: see the table under
[Install the Flash picture pack](#install-the-flash-picture-pack).

## Fast mode

Send `fast_mode: true`, or press Fast mode under Advanced on the page. H3 then runs four
transformer evaluations in place of eight, on the same weights. It differs from LTX-2.5's Fast
mode, which keeps its steps and computes in float16.

Measured on 2026-11-09 on an M5 Pro with 64 GiB. Each run drove this integration's worker directly
with one still, at 1024 x 576, 124 frames and seed 42:

| Schedule | Denoise | Whole clip | Worker peak |
|---|---|---|---|
| Eight evaluations | not recorded | 754 s, through the Studio API | about 29.3 GiB |
| Four evaluations, seven scenes | 344 to 347 s | 413 to 450 s | 29.2 GiB |

The memory gate keeps the base figure, because the peak did not change. The measured clip,
1024 x 576 at 124 frames with one keyframe, is 21,888 packed video rows. Fast mode takes a clip
with more rows too: the measured size is a guide for the quality and no limit of the machine, so
the note of the mode names it and the person judges the clip. The engine's own campaign found that a shorter schedule
fails first on long clips: eight evaluations duplicated a subject at about 25,000 rows. That
figure counts the text and audio rows too. No run here tried four evaluations on a larger clip.

No blind test compared four evaluations against eight. The seven clips at four looked coherent,
but generated details and motion can differ.

A distilled Turbo LoRA was tried for Fast mode and dropped. On the Q8 layers a LoRA cannot
merge, so each of its evaluations costs about a third more, and four of them took 609 s for the
same clip. It also burned the spoken line into the picture as a subtitle.

## LoRAs

H3 takes LoRA files for its DiT. List each file in a `[[minimax_h3.loras]]` table under the
section. The keys are the ones of a built-in model's table, in
[the configuration reference](../../../../../../docs/reference/configuration.md#loras), with
`credit`. `modes` limits a LoRA to some of H3's modes; without it, a LoRA applies to every mode.
`max_loras` sets how many LoRAs one clip can pick. It is 1
when the section does not set it. Keep it at 1: the memory gate takes one LoRA per clip.

```toml
[[minimax_h3.loras]]
id = "example_style"
label = "Example style"
path = "~/Library/Caches/models/minimax-h3/loras/example-style.safetensors"
strength = 0.7
recommended = [0.5, 0.9]
trigger = "example trigger"
```

A Remake LoRA names its transformer and its keyframes, and runs in the edit mode only:

```toml
[[minimax_h3.loras]]
id = "viggle_remake"
label = "Viggle Remake"
path = "~/Library/Caches/models/minimax-h3/loras/viggle_remake_swap_r128.safetensors"
modes = ["edit"]
keyframes = [1, 4]
pictures = false
transformer = "fl2va"
```

The page and the API show the id and the label, never the path. If the names of your LoRAs
are private, keep their tables in a settings file outside the repository, and pass that file
with `--config`.

The engine adds each LoRA beside the Q8 layers at run time, because a LoRA cannot merge into a
quantized weight. It stacks the LoRAs of a clip in the order picked. It reads:

| Part of the file | What the engine takes |
|---|---|
| Tensor names | `<module>.lora_A.weight` and `<module>.lora_B.weight`, with or without a `diffusion_model.`, `transformer.` or `model.diffusion_model.` prefix |
| Modules | `attn.qkv_proj`, `attn.out_proj`, `mlp.fc1` and `mlp.fc2` of the 50 blocks and the 2 token refiner blocks |
| Data types | BF16 and F32. It computes an F16 file in BF16, because F16 overflows in the MLP |
| Scale | The strength you pick. The engine reads no `alpha` tensor, so strength 1.0 assumes alpha equals the rank |

Before the denoise, the worker reads the engine's count of the layers it applied. It stops the
run, and the page names the LoRA by its id, in two cases:

- H3 can load no layer of the file. A kohya file with `lora_down` and `lora_up` names and a
  LoKr file are two examples.
- Some parts of the file match no layer. The adaLN pairs of a distilled speed LoRA are an
  example, because the pruned DiT has no input for them.

These limits apply:

- A clip that follows an audio track takes no LoRA. The host refuses the pair until a real run
  tries it.
- The memory gate takes one LoRA per clip, and refuses two. It adds 2.5 GiB to the clip's own
  figure up to 1024 x 576 at 175 frames, and more for a larger clip. One run measured it, with
  an 86 MB LoRA. A LoRA file of several GiB is not covered.
- The engine reads the two halves of `mlp.fc1` as `[gate; value]`. ai-toolkit trains H3 LoRAs
  in the same order, so this integration does not pass `--lora-fc1-swap`. A file in the other order
  still makes a plausible clip, and nothing reports it: the same LoRA with and without the swap
  gave two clean clips.

One LoRA costs little on the measured runs. At 512 x 288 and 73 frames, it added 2.1 s to a
53.6 s denoise and 0.14 GiB to its peak. A clip of 1024 x 576 and 175 frames with it took
1,175 s.

## Private operations

The parent sends the prompt, the keyframes, the pictures and the audio track over stdin and receives MP4
bytes over stdout. None of them enters the process command line, and their file names stay in
the parent. The worker gives the engine each still, each picture and the track under a path that does not
exist on disk, and it answers the engine's three reads from memory: the file check,
`Image.open` and `read_audio`. A read that bypasses them fails.
PyAV decodes the track in memory, in one forward pass with no seek. A seek before the decode lands
on a whole AAC frame, so a window would start up to 1024 samples late. Time 0 is the first moment
any stream of the file presents, after the AAC priming: FFmpeg skips the priming itself when it
applies the container's edit list, and the worker skips it for raw ADTS or an M4A without one.
ffprobe reads the `initial_padding` that tells the two apart, from a pipe, because PyAV 18 does
not report it. Where the edit list applies, the sound also ends where the stream's length says,
before the encoder's tail padding, which PyAV 18 decodes and PyAV 19 does not.
A sound that starts after the picture keeps its silence in front, and a window from the engine is
that clock's samples from its start, sample for sample. The adapter replaces the engine's
metrics writer with an in-memory recorder and disables persistent prompt caches.
The encoder writes a conventional MP4 into memory with PyAV (`av==18.0.0` in the worker's script
header, the newest that runs on the worker's Python 3.11), then moves its index to the front, so a browser starts to play before the end arrives.
ffmpeg cannot write a conventional MP4 to a pipe, and WebKit plays the sound of a fragmented one
about 67 ms early, because it ignores the edit list that skips the AAC encoder's 1024 priming
samples. Every sample goes to the encoder, and the edit list skips the priming and the tail
padding. The movie clock runs at 480000 ticks per second: at FFmpeg 8's default of 1000, the
edit list ends the sound up to a millisecond late. The encoder writes no B-frames, so the
picture's first frame shows at time 0.
A source clip takes the same path. The worker answers the engine's probe and frame read of the
source from memory, through ffmpeg pipes, and its audio read through PyAV, from the picture's
first frame. The frame read starts at the source's first picture too, so a picture that starts
after the sound gets no copies of its first frame in front. Its duration, size and crop appear on the ffmpeg command line while the run lasts,
with its frame rate and frame count.
An extension keeps every source frame at its own time: PyAV decodes the source again, one frame at
a time, cover-scales each frame onto the canvas and hands it to the encoder, and the new frames
follow at 24 fps from the end of the source's last frame. A 29.97 or 25 fps source keeps all of its
frames, so the result has a variable frame rate. The sound is the source's own sound, then the
engine's, from one frame before the seam, where the engine fades one into the other.
Video-to-audio copies the source's picture packets as they are, and moves each one back by the time
of the first frame shown, so the picture starts at 0 and keeps its own spacing. The new sound
starts at 0 too and lasts as long as the picture. A B-frame source decodes its first frame before
0, and the MP4 muxer keeps that with an edit list.
No prompt, still, picture, track, source, metrics, WAV, frames or MP4 file is written by this path.
Only numerical step and phase metrics cross stderr, with the index and layer counts of a LoRA
that does not fit. Engine diagnostics are suppressed.
The path of each picked LoRA goes to the worker over stdin with the rest of the request, so no
pick enters a command line. The engine reads the file from where the settings name it, and
its report on each LoRA goes to the suppressed output. A missing file is refused by its id,
and no log line names the pick.
Studio applies its existing private ownership checks and encrypted result storage.

## Why it looks like this

Studio's model provider supplies selection, LoRA settings and the shared model lock.
A separate runtime keeps H3's MLX and tokenizer dependencies out of the LTX environment.
The adapter retains the upstream staged sampler and full VAE decode.
The main subprocess driver adds optional binary pipes and owned-group cancellation.
Existing engines keep their previous transport by default.

The encoder passes a buffer view of the contiguous RGB array to FFmpeg.
Python's subprocess driver writes that view in chunks without making another complete raw clip.
The timeout, audio pipe, codec settings, and process cleanup keep their existing behavior.

An encoding-only check used Python 3.12.9 and FFmpeg 9.0.2 on an M1 Pro with 32 GiB.
The input had 97 frames at 1280 x 704, 24 fps, and stereo audio.
Three runs per path produced byte-identical MP4 files.

| Input transport | Median encoding time | Peak traced Python allocation |
|---|---|---|
| Complete bytes copy | 5.99 s | 251.09 MiB |
| Buffer view | 5.96 s | 2.96 MiB |

This check measures Python allocations during encoding, excluding the original array and FFmpeg's memory.
It demonstrates a smaller allocation peak, without a meaningful encoding speed gain.
It does not measure full model inference.

One real-model smoke test on an M5 Pro with 64 GiB passed through this integration's gateway and worker.
It rendered 512 x 288, 73 frames at 24 fps, with seed 7 and native stereo audio.
The child took 75.6 seconds. MLX peak allocation was 25.6 GiB; sampled child RSS peaked at 25.8 GiB.
These are one run's measurements, not total system memory or a speed guarantee.
The MP4 passed full video/audio decoding.
The browser stopped a real render after its first step in 0.24 seconds in a separate check.
A real private render passed ownership checks, encrypted storage checks, repeated downloads and deletion.

Keyframes and a track were measured on 2026-11-07 on the same machine, at 512 x 288, 73 frames
and seed 11. Each run went through the Studio HTTP API on this integration's gateway and worker:

| Inputs | Seconds |
|---|---|
| First frame, a keyframe at frame 36, last frame | 100 |
| An 11.7 MB M4A voice track, index after the data | 73 |
| First frame, last frame and a voice track, private | 86 |

The text-only clip above took 75.6 seconds. An earlier spike drove the same worker directly
with the same inputs. Its MLX peak was 25.6 GiB for text or a track alone and 27.0 GiB with
three stills. The text encoder sets the peak.

The first frame matched its still at about 31 dB PSNR. A keyframe or a last frame steers the
picture without copying it, at about 27 dB against 24 dB without one. The clip's sound followed
the voice track. Those clips played the AAC encoder's 1024-sample lead-in first, because a
fragmented MP4 had no edit list; a clip now carries one, and its sound starts with the track. No run left a new file under
the temp folders or the caches. The private run stayed hidden from callers without its key.
A cancel from the page's status bar stopped a real render 0.4 seconds after the press.

175-frame clips were measured on 2026-11-07 on the same machine, at 512 x 288 and seed 11.
Each run went through the Studio HTTP API on this integration's gateway and worker:

| Inputs | Seconds |
|---|---|
| Text | 187 |
| First frame, a last frame on frame 174 and a 5.9 s voice track | 209 |

Each time runs from the request to the finished operation, read by the caller every 2 seconds.
Each clip had exactly 175 frames and 7.3 seconds of stereo sound. Sampled child RSS peaked at
23.4 GiB for text and at 24.0 GiB with the stills and the track. RSS leaves out most of the GPU
memory, so these figures are low. The 1024 x 576 run below reads the footprint instead.

The two stills were frames 100 and 20 of the text clip, and both runs used seed 11. The first
frame matched its still at 31.1 dB PSNR, and frame 174 matched the last still at 31.2 dB. Frame
174 scored 26.7 dB against the other still. The stills show the same scene as the seed's own
clip, so these scores are not comparable with the 27 dB figure above. The clip's loudness
followed the voice track with a correlation of 0.80 over the track's 5.9 seconds.

The model denoises 2.4 times as many video tokens at 175 frames as at 73. The text run took 2.5
times the 75.6 s child time above, which a different clock measured.

One 1024 x 576 clip of 175 frames was measured on 2026-11-07 on the same machine. A page run
drove it through this integration's gateway and worker, on a build without the memory gate. It took
1,257.6 seconds from start to finish by the studio's own clock, about 2.5 minutes a step. Once a
second, a sampler read the worker's `phys_footprint`, which counts its GPU memory, and the free
memory that `memory_pressure` reports:

| Phase | Worker footprint | macOS free memory |
|---|---|---|
| Denoise | 32.9 GiB | 33 to 34 percent |
| Video decode, about 70 s | 12 to 13.5 GiB | 66 to 69 percent |
| MP4 encode | 1.3 GiB | 86 percent |
| After the run | none | 86 percent |

The sampler started at step 6 of 8. The denoise footprint stays flat from step to step, and the
text encoder before it peaked at 25.6 GiB in the runs above. Free memory fell by 53 percent of
64 GiB, about 34 GiB. In the same run, RSS read 17.9 GiB.

One 1280 x 704 clip of 175 frames was measured the same evening, the same way. This sampler ran
from the worker's first second. The clip took 2,540.5 seconds, about 5 minutes a step:

| Phase | Worker footprint | macOS free memory |
|---|---|---|
| Before the run | none | 87 percent |
| Text encoder, about 10 s | up to 28.8 GiB | down to 38 percent |
| Denoise, about 40 minutes | 39.3 GiB | 13 to 15 percent, 11 at the lowest |
| Video decode, about 2 minutes | 10 to 16.6 GiB | 58 to 61 percent |
| After the run | none | 83 percent |

At the lowest point, free memory fell by 76 percent of 64 GiB, about 48.6 GiB, against a 39.3
GiB footprint. Other programs moved free memory by up to 4 percent over the run. 1280 x 704 has
about 1.5 times the tokens of 1024 x 576, and the step took twice as long. 704 x 1280 has the
same tokens as 1280 x 704. It, 576 x 1024, 288 x 512 and 512 x 512 are offered, but no run
measured them at any length.
A size off the menu, such as 640 x 480, has no run either.

### Memory gate

The studio starts an H3 run only when its memory estimate plus an 8 GiB reserve fits in the
free memory that macOS reports. The estimate is the free memory drop of the two runs above, plus
1 GiB. Between them it follows a straight line by packed rows. A latent frame holds (W / 32) x
(H / 32) rows. Each still adds one latent frame of rows, and a track adds none, because the
engine writes it into the clip's own audio rows. A clip with no more rows than the 1024 x 576
run takes that run's 35.6 GiB.

An idle 64 GiB Mac reported 87 percent free, about 55.7 GiB, before the runs above. At 1280 x 704
it takes these lengths:

| Frames | Estimate plus reserve | Idle 64 GiB Mac |
|---|---|---|
| 124 | 45.9 GiB | starts |
| 158 | 53.7 GiB, 55.3 with two stills | starts |
| 158 with three stills | 56.0 GiB | refused |
| 175 | 57.6 GiB | refused |

A 175 frame clip at 1280 x 704 with any still, and any clip longer than 175 frames, has no
estimate, so the gate refuses it too. Neither measured run recorded its stills or its track.
The estimate for stills and a track comes from the engine's row layout, not from a run.
A picture counts as 2,048 rows: the 1,024 rows that one at 4:1 adds at 512, once from the VAE and
once as vision tokens in the text. The gate counts pictures in both `references` and `pictures`.
It uses the same row count for all picture sizes. At 512 x 288 and 73 frames, a run with one square
picture at 1024 saw free memory fall by 30 GiB, and a run with two fell by 29 GiB. Both are under
that clip's 35.6 GiB.

An extend or video-to-audio request names no size, because the studio reads it from the source
clip. The gate charges each mode one figure: its peak at 1280 x 704, the largest canvas H3 makes,
plus 1 GiB. That is 41.5 GiB for an extend and 44.6 GiB for video to audio. It marks the figure
bounded, not measured, because a smaller source needs less.

CPU tests verify frame counts, stereo audio, memory transport, the in-memory keyframes and track,
the M4A index move, private diagnostic suppression and cancellation.

## License

This integration's code is MIT. The engine port is Apache-2.0. The DiT pack is
[pipenetwork/MiniMax-H3-MLX-8bit](https://huggingface.co/pipenetwork/MiniMax-H3-MLX-8bit/tree/e55f97c8ebf340066de8d6b4554a2a6767fe54e9),
a pre-quantized derivative of H3. The weights use the
[MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/42ed227ee7df40d41602854ae760620d6eb651fe/LICENSE),
which includes territory restrictions. The Qwen text encoder retains its source terms.
Read the pack's LICENSE and README, and the encoder's NOTICE and modification notices,
before use or redistribution.
The H3 Flash weights are a derivative of H3 and carry the same model license. Their inference code
is Apache-2.0.
No model weights are included in this package.
