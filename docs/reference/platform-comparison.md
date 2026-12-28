# Platform comparison: Apple M5 Pro and DGX Spark

**Historical measurements, 2026-11-12 to 2026-11-15.** This page preserves that campaign's builds, labels, and numbers.
It does not establish current hardware rankings or current feature support.
[Measured memory and time](measured-memory-and-time.md) contains the current results, explicit model states, quality limits, and the coverage record. Later changes altered the measured path of several rows here, so do not compare them with a current figure: Qwen Turbo on the Mac (8-bit and compile off since #209), H3-Image on the Spark (the Triton activation kernel since #206) and AuK on the Spark (cuBLAS 12.9 since #202).

| Item | Apple M5 Pro | DGX Spark |
|---|---|---|
| Machine | Apple M5 Pro, 64 GiB | NVIDIA GB10, 121.7 GiB unified, CUDA 13.0 |
| Engine | MLX | PyTorch, diffusers 0.43 |
| Measured | 2026-11-12 to 2026-11-14 | 2026-11-13 to 2026-11-15 |
| Path | the studio API, one operation at a time | the studio API on port 8899, one operation at a time |
| Seed | 7 for video, voice and music | 7 for every case |

A time runs from submit to terminal status. It excludes queue wait and weight download.
The historical warm label does not prove resident model reuse. Per-call engines can reuse filesystem data while still loading their models.
FLUX.3, H3-Image MLX, and LTX MLX use per-call processes. Base Qwen can rebuild its generator for a new uncached prompt.

## The builds

| Model | Mac backend and build | Spark backend and build |
|---|---|---|
| Qwen-Image-2.1 Turbo | `qwen_image_2_1_turbo`, bf16 | `qwen_image_2_1_turbo`, bf16 |
| Qwen-Image-2.1 | `qwen_image_2_1`, bf16 | none |
| MiniMax H3-Image | `minimax_h3_image`, int8 | `minimax_h3_image`, fp8 weights and activations |
| LTX-2.5 | `ltx_2_5`, q8 | `ltx_2_5`, bf16 |
| MiniMax H3 | `minimax_h3`, q8 | `minimax_h3`, NVFP4 weights and activations |
| HyperFlow H3 Flash | `minimax_h3_flash`, q8 | `minimax_h3_flash`, NVFP4 weights and activations, low-rank layers in bf16 |
| Drama-3 | `drama_3`, 8-bit | `drama_3`, FP8 W8A8 |
| YuE2 | `yue_2`, Q8 lyrics stages and BF16 decoder | `yue_2`, bf16, with the BF16 decoder |
| ACE Music v1 Flash | `ace_music_v1_flash`, MLX 4-bit | `ace_music_v1_flash`, CUDA INT8 vLLM |
| Auk | `auk_flash`, `auk_base` | `auk_flash`, `auk_base` |
| FLUX.2 klein, FLUX.3 klein, Krea 2 | MLX backends | none |

Both shipped files offer YuE2 and ACE Music v1 Flash in that order. YuE2's CUDA entry uses
bf16. The separate YuE2 NVFP4 entry was dropped, and its historical rows remain in
[Measured memory and time](measured-memory-and-time.md).

Qwen-Image-2.1 Turbo had a third entry for a day. Its NVFP4 pack was measured on 2026-11-15
and dropped: 11.0 s at 1024 against 12.0, and 18.1 at 1328 against 19.1, for visible grain
and 4.7 GiB of memory. The rows stay in
[Measured memory and time](https://github.com/CJHwong/open-imagine/blob/6530af727d5d1e664593e426372d9c713f1536a5/docs/reference/measured-memory-and-time.md#the-nvfp4-builds-2026-11-15) as the
record of the decision. The measurement that picks between the H3 builds is in the same page,
under [the precision sweep on H3-Image](https://github.com/CJHwong/open-imagine/blob/6530af727d5d1e664593e426372d9c713f1536a5/docs/reference/measured-memory-and-time.md#the-precision-sweep-on-h3-image).

## The same run on both machines

One manifest, run on both engines on 2026-11-15: the same prompts, the same seed, and the same
reference bytes. The references are one picture made by Qwen bf16 on the Spark, its resizes,
two Drama speeches with their scripts written down, and slices of one recording. The method and
the case list are in [`scripts/measure`](../../scripts/measure/README.md).

The historical `load` label uses a free-memory-drop heuristic of at least ten gigabytes. That heuristic does not prove a model lifecycle.
All other historical labels remain unchanged, but they do not prove warm resident inference.
The current measurements use explicit process, configuration, and lifecycle evidence.

## Image

| Case | M5 Pro (s) | DGX Spark (s) | Ratio |
|---|---|---|---|
| Qwen Turbo generate, 512x512 | 7.1 | 3.0 | 2.4x |
| Qwen Turbo generate, 768x768 | 12.2 | 7.0 | 1.7x |
| Qwen Turbo generate, 1024x1024 | 24.2 | 12.0 | 2.0x |
| Qwen Turbo generate, 1328x1328 | 45.5 | 24.1 | 1.9x |
| Qwen Turbo edit, 512 out, 1 ref | 13.2 | 5.6 | 2.4x |
| Qwen Turbo edit, 768 out, 1 ref | 18.2 | 9.1 | 2.0x |
| Qwen Turbo edit, 1024 out, 1 ref | 36.3 | 15.1 | 2.4x |
| Qwen Turbo edit, 1344 out, 1 ref | 84.6 | 27.2 | 3.1x |
| Qwen Turbo edit, 1024 out, 2 refs | 48.4 | 18.2 | 2.7x |
| Qwen Turbo edit, 1024 out, 4 refs | 79.7 | 25.4 | 3.1x |
| Qwen Turbo edit, 1024 out, 8 refs | 382.0 | 41.7 | 9.2x |
| Qwen Turbo edit, 1024 out, 10 refs | 515.0 | 49.8 | 10.3x |
| Qwen Turbo edit, 1024 out, input 512x512 | 37.3 | 15.2 | 2.5x |
| Qwen Turbo edit, 1024 out, input 1600x900 | 40.4 | 15.4 | 2.6x |
| Qwen Turbo edit, 1024 out, input 2048x2048 | 43.5 | 16.8 | 2.6x |
| Qwen Turbo edit, 1024 out, input 4032x3024 | 53.0 | 19.2 | 2.8x |
| H3-Image generate, 1024x1024 | 18.2 | 56.2 | 0.3x |
| H3-Image generate, 2048x2048 | 57.4 | 56.6 | 1.0x |
| H3-Image edit, 1 ref at 4 MP | 184.5 | 92.5 | 2.0x |

Qwen is 1.7 to 3.1 times faster on the Spark across every single-reference case, and the
reference count is where the two engines separate. Each extra reference costs the Mac about
100 s once past four: 8 references take 382.0 s and 10 take 515.0 s, while the Spark takes 41.7
and 49.8. The MLX backend encodes every reference in a stage of its own; the CUDA child does it
in the process that already holds the model.

During this historical campaign, CUDA raised small H3-Image requests to a 4 MP canvas.
The current backend uses the selected size. See the [current measurements](measured-memory-and-time.md) for the new results.

## Video

| Case | M5 Pro (s) | DGX Spark (s) | Ratio |
|---|---|---|---|
| LTX 768x768x97 | 156.1 | 77.4 | 2.0x |
| LTX 1280x704x97 | 252.8 | 119.5 | 2.1x |
| LTX 1920x1088x97 | 758.2 | 369.9 load | 2.0x |
| LTX 384x384x25 | 34.3 | 17.2 | 2.0x |
| LTX 768x768x25 | 58.4 | 29.1 | 2.0x |
| LTX 768x768x49 | 88.6 | 48.2 | 1.8x |
| LTX 768x768x121 | 197.3 | 118.2 | 1.7x |
| LTX 768x768x121, Fast mode | 145.2 | 119.1 | 1.2x |
| LTX 768x768x97, 1 keyframe | 158.1 | 149.2 load | 1.1x |
| LTX 768x768x97, 2 keyframes | 167.3 | 72.7 | 2.3x |
| LTX 768x768x97, 4 keyframes | 193.6 | 72.6 | 2.7x |
| LTX 768x768x97, 8 keyframes | 243.9 | 73.1 | 3.3x |
| LTX 768x768x97, no prompt pass | 163.2 | 83.4 | 2.0x |

The Spark holds 1.7 to 2.1 times across every shape and length. Two rows break the pattern.

Keyframes are nearly free on the Spark and almost linear on the Mac. A keyframe costs the
Spark nothing after the first, 72.7, 72.6 and 73.1 s for two, four and eight, where the Mac goes
167.3, 193.6 and 243.9, about 25 s each.

During this campaign, Fast mode saved the Mac a quarter of a 121-frame clip.
It saved the Spark nothing: 119.1 s against 118.2 s without it.
The current CUDA backend hides Fast mode and refuses requests that enable it.
The recorded times describe the earlier implementation.

## Voice

| Case | M5 Pro (s) | DGX Spark (s) | Ratio |
|---|---|---|---|
| Drama generate, 28 characters | 2.0 | 5.1 | 0.4x |
| Drama generate, 451 characters | 23.2 | 46.1 | 0.5x |
| Drama generate, 10 words, seed 11 | 3.0 | 7.1 | 0.4x |
| Drama generate, 200 words | 51.3 | 172.5 | 0.3x |
| Drama generate, 800 words | failed at the token cap | 477.4 | |
| Drama clone, 5.9 s reference | 5.1 | 8.2 | 0.6x |
| Drama clone, 11.7 s reference | 5.1 | 7.1 | 0.7x |

The Mac finishes each successful Drama request faster in this sample. The engines use different
weight formats and generation paths. The measurements do not isolate the cause of the difference.
The CUDA engine has a graph decode path even though it refuses `compile=True`. The retained logs
do not establish whether the measured requests used that path. Later checks show that today's
child does: on 2026-12-04 it captured four KV buckets at load, and on 2026-12-06 turning the
graphs off took warm generates from 1.35 to 1.41 s per audio second to 1.66 to 1.71.
The Spark finishes the 800-word script that reaches the Mac token cap, in 477.4 s.

The clone is much closer than the older rows suggested, 5.1 against 7.1 s, once both are warm.
The earlier 9.1 s row carried a load.

## Music

| Case | M5 Pro (s) | DGX Spark (s) | Ratio |
|---|---|---|---|
| YuE2 generate, short lyric | 145.0 | 115.3 | 1.3x |
| YuE2 generate, long lyric | 171.2 | 187.6 | 0.9x |
| YuE2 generate, instrumental | 169.2 | 193.6 | 0.9x |
| YuE2 plan | 15.1 | 16.0 | 0.9x |
| YuE2 transcribe, 10 s reference | 7.1 | 42.2 | 0.2x |
| YuE2 transcribe, 15 s reference | 5.1 | 24.1 | 0.2x |
| YuE2 cover, 10 s reference | 77.6 | 277.7 | 0.3x |
| ACE Music generate, 33 lyric chars | 16.2 | 25.1 | 0.6x |
| ACE Music generate, 250 lyric chars | 32.3 | 61.2 | 0.5x |
| ACE Music generate, instrumental | 60.5 | 127.4 | 0.5x |
| ACE Music plan | 5.1 | 11.0 | 0.5x |
| ACE Music transcribe, 10.5 s reference | 9.1 | 21.1 | 0.4x |
| ACE Music cover, new 10.5 s reference | 21.2 | 29.1 | 0.7x |

Music is close on the song itself: the Spark wins the short lyric and the Mac wins the long one
and the instrumental by about 10%. Transcribe and cover are the Mac's by a wide margin, because
the CUDA child runs the pinned SheetSage2 script as its own process with its own model, and that
model is what costs the time.

ACE Music favors the Mac on every warm case: 1.4 to 2.3 times faster on generate, plan and
transcribe, and 1.4 times faster on a new-reference cover. The Spark figures exclude model
load; each mode change on the Spark also reloads a pipeline and took 37 to 41 s. The two
platforms chose different song lengths from the same seed and prompt, so the ACE rows compare
the warm per-mode figures from the 2026-12-18 campaign, not matched audio durations.

Both platforms offer the same ACE feature surface: Generate, Compose, Cover and Transcribe
(with SheetSage2), live PCM stream preview, time and score-prefix Retake from warm sessions,
FLAC export, ABC transpose and vocal octave tools, score-level mashup, the 200-prompt example
library, plan JSON, loop depth 1, 2, and 3, and the same sampling and plan controls. The
differences are precision choices and speed. Streaming preview, Retake, loop depth 1 and 3
are not yet part of the timing or memory measurement tables.

## The estimate each backend declares

During the historical campaign, the page drew a time under the run button from these constants. `step_cost` is seconds per
step at one megapixel, `exponent` is how that grows with the pixel count, and `overhead` is
the fixed cost of a run. The video and music records have their own shapes, named in the
table.

| Backend | Constants | Measured against |
|---|---|---|
| `qwen_image_2_1_turbo` generate | 1.466 s per step, 0.91, 0 s fixed | 3.3, 6.9, 11.7, 19.2 s against 3.0, 7.0, 12.0, 19.1 s |
| `qwen_image_2_1_turbo` edit | 1.944 s per step, 1.0, 0.21 s fixed, 0.171 per extra reference | 4.1 s at 512 out and 28.3 s at 1344 out, against 4.1 and 28.2 s; 6.2 s at four references, against 6.4 s |
| `minimax_h3_image` generate | 0 s per step, 57.3 s fixed | one canvas for every size this form offers |
| `minimax_h3_image` edit | 0 s per step, 70.5 s fixed | one reference at 4 MP |
| `ltx_2_5` generate | 0.530 of the shared fit, 14.2 s fixed | 50, 80, 120 s against 48.3, 76.3, 121.5 s |
| `drama_3` generate | 1.383 per second of audio, 0.28 s fixed, 0.077 s of audio per character | 5.2, 8.8, 48.1 s against 5.0, 9.0, 48.1 s |
| `drama_3` clone | 1.383 per second of audio, 1.64 s fixed, 0.104 s of audio per character | 9.1 s |
| `yue_2` | 167.4 s plus 0.063 s per lyric character, 83.0 s for an instrumental, and one figure per stage | 169.5, 184.5, 193.4, 201.1, 216.3, 242.6, 242.6, 267.1 s against 117.2, 137.3, 318.8, 202.6, 183, 307, 236, 217 s |
| `ace_music_v1_flash` MLX 4-bit | 13.7 s plus 0.0745 s per lyric character, 46.8 s for an instrumental, and one figure per stage | 16.2, 32.3, 60.5 s against 16.2, 32.3, 60.5 s |
| `ace_music_v1_flash` CUDA INT8 | 19.6 s plus 0.1664 s per lyric character, 107.8 s for an instrumental, and one figure per stage | 25.1, 61.2, 127.4 s against 25.1, 61.2, 127.4 s |

During that campaign, every CUDA row above was new. The image, voice and music backends declared no estimate at
all before this pass, and `ltx_2_5` inherited the MLX record, which reads 270 s for the
768x768 clip that this machine runs in 76.3 s.

## What each mode offers

The CUDA records are read from a running studio's `/api/v1/studio` and its
`/api/v1/images/backends/<id>` routes on 2026-11-15. The Looks and Templates cells of the CUDA
image rows follow the 2026-12-12 sample in item 7, and the Region marking and Batch cells follow
the records as of 2026-12-12. A cell is the control the form draws.

| Backend | Mode | References | Region marking | Looks | Templates | Batch | Estimate |
|---|---|---|---|---|---|---|---|
| `qwen_image_2_1_turbo` | generate | 0 to 1, with strength | no | 8 | 7 | 4 | yes |
| `qwen_image_2_1_turbo` | generate | 0 | no | 8 | 7 | 4 | yes |
| `qwen_image_2_1_turbo` | edit | 1 to 10 | yes | 6 | 8 | 4 | yes |
| `qwen_image_2_1_turbo` | edit | 1 to 10 | yes | 0 | 3 | 4 | yes |
| `minimax_h3_image` | generate | 0 | no | 8 | 7 | 4 | yes |
| `minimax_h3_image` | generate | 0 | no | 7 | 7 | 4 | yes |
| `minimax_h3_image` | edit | 1 to 4 | no | 6 | 5 | 4 | yes |
| `minimax_h3_image` | edit | 1 to 4 | no | 5 | 5 | 4 | yes |
| `yue_2` | all four | n/a | n/a | n/a | n/a | 16 | yes, with a lyric limit of 1,500 characters, or 600 in Chinese, Japanese or Korean |

During the campaign, `ltx_2_5` inherited unsupported MLX controls.
The current backend advertises Generate only. It refuses Edit, source audio, Fast mode, and LoRAs.
It forwards the generated-audio flag and retains the pipeline's soundtrack in the MP4.
CPU checks confirm encoding with and without audio. Full CUDA inference needs another measurement.

## What is not built

These are the gaps between the two machines, in the order they cost a user. Each one is
read from the code that runs, not from the record the form draws.

1. LTX Edit remains unsupported on CUDA. The form hides it, and direct requests fail.
2. LTX source audio remains unsupported on CUDA. Generated sound is optional and retained in the MP4.
3. LTX Fast mode remains unsupported on CUDA. The form hides it, and direct requests fail.
4. LTX LoRAs. The backend declares none, so the form offers none, and the MLX backend
   offers none either. No gap.
5. Qwen generate from a reference. The MLX backend takes one reference with a strength and
   offers Match on it. The CUDA backend takes none.
6. Qwen region marking. Both edits mark a region. CUDA has it since 2026-12-02, with one
   picture per reference: the evidence is in the CUDA backend's
   [prompt evaluation](../../studio/l3_interface_adapters/gateways/image/cuda/qwen_image_2_1_turbo/PROMPT_EVALUATION.md).
   No gap.
7. Looks and templates. Sampled on the Spark on 2026-12-12, and the CUDA cells above show
   the result. Turbo Generate keeps every aid: 18 Looks tested, 13 inferred from their rows.
   Turbo Edit keeps three templates and no Look, because no tested edit Look changed the
   picture on this engine. H3-Image offers only the options this engine ran and that worked.
   It drops the Color row, the edit Lens options Telephoto and Wider view, and Retouch, whose
   sentence names a mark this model cannot take. Four Mac picks wait for a GPU run: 3D render,
   Ektachrome, Studio and Vignette. Each CUDA backend's `PROMPT_EVALUATION.md` holds the
   verdicts and marks each inferred or untested option.
8. H3-Image batch. Both machines allow 4 images. The Spark allows 4 since 2026-12-02, run as
   a chain of single runs in the resident child. No gap.

The prompt rewriter and the YuE2 transcribe and cover modes are built on both machines, so
they are not on this list.

## What is not measured

The manifest covers every case both engines can express. What it leaves out, and why:

| Case | Why it is missing |
|---|---|
| Qwen Turbo edit with a mask, and Qwen edit of each reference separately | Both were MLX-only during this campaign. CUDA has both since 2026-12-02; its figures are in [Measured memory and time](measured-memory-and-time.md), not in this manifest |
| LTX generated audio after the encoding fix | CPU encoding passes; CUDA inference has not been measured again |
| LTX source audio, Edit and Fast mode | Unsupported on CUDA |
| Qwen Turbo and H3-Image at other builds | The NVFP4 entries are measured in [Measured memory and time](https://github.com/CJHwong/open-imagine/blob/6530af727d5d1e664593e426372d9c713f1536a5/docs/reference/measured-memory-and-time.md#the-nvfp4-builds-2026-11-15); the manifest runs the shipped default |
| Drama at 800 words on the Mac | The engine's token cap refuses it, so there is no time to compare. The Spark finishes in 477.4 s |
| flux2, krea2, Qwen-Image-2.1 | No CUDA backend, and some Mac weights are not installed |
| MiniMax H3 and AuK | Their CUDA backends came after this manifest. Their Spark figures are in [Measured memory and time](measured-memory-and-time.md) |

Two rows in the tables above carry a load, marked `load`. Their warm figures exist for the
same case elsewhere on this page only where the older campaigns measured it; the harness can
repeat any row twice to separate the load from the run.

## How to repeat it

The harness is in [`scripts/measure`](../../scripts/measure/README.md). It holds the case list,
generates the references both engines must share, runs one studio per machine, and prints both
columns with every case that is missing.

```sh
uv run python scripts/measure/build_assets.py --base http://127.0.0.1:8899 \
    --image-backend qwen_image_2_1_turbo --voice-backend drama_3 --work /tmp/parity
uv run python scripts/measure/parity_matrix.py --work /tmp/parity
uv run python scripts/measure/run_matrix.py --machine cuda --base http://127.0.0.1:8899 --work /tmp/parity
uv run python scripts/measure/report.py --work /tmp/parity
```

A case that fails is retried by the next run of the same command, because only a success is
skipped. `report.py` names what is left, which is the check that a campaign otherwise lacks.
