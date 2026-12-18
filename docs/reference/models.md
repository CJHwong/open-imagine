# Models

Both shipped configurations open on Qwen Turbo, H3 Flash, AuK Flash and YuE2.
LTX-2.5, Drama-3 and ACE Music v1 Flash are also visible.
Use `--all-backends` to inspect optional models, or set the visible lists in
[configuration](configuration.md). Visibility does not install weights.

[Set up models](../how-to/set-up-models.md) before using optional engines or checkpoints.

The model picker describes each model's main use in one sentence. Its descriptions use the following primary sources:

| Models | Source |
|---|---|
| Qwen-Image-2.1 and Turbo | [Qwen model card](https://huggingface.co/Qwen/Qwen-Image-2.1), [Turbo model card](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo) |
| Viggle Turbo | [Viggle model card](https://huggingface.co/Viggle/Qwen-Image-2.1-viggle-turbo) |
| FLUX.2 klein 9B | [Base model card](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B), [installed derivative's card](https://huggingface.co/darknight9121/FLUX.2-klein-base-9B-bucket-uncensored) |
| FLUX3 Image Klein | [Black Forest Labs model page](https://bfl.ai/models/flux-3-image-klein) |
| Krea 2 Turbo | [Krea model overview](https://www.krea.ai/krea-2-open-source) |
| LTX-2.5 and LTX-2.3 | [LTX-2.5 model card](https://huggingface.co/Lightricks/LTX-2.5), [LTX-2.3 model card](https://huggingface.co/Lightricks/LTX-2.3) |
| MiniMax H3 | [MiniMax model card](https://huggingface.co/MiniMaxAI/MiniMax-H3) |
| Drama-3 | [Fish Audio model card](https://huggingface.co/fishaudio/drama-3) |
| AuK and AuK Flash | [Tencent model documentation](https://github.com/Tencent-Hunyuan/AuK) |
| YuE2 | [YuE2 model documentation](https://github.com/multimodal-art-projection/YuE) |
| ACE Music v1 Flash | [ACE Music model documentation](https://github.com/ACE-Music/ACE-Music-V1-Flash) |
| Qwen3 4B Instruct 2507 | [Qwen3 model card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) |
| Gemma 3 12B IT | [Gemma 3 model card](https://huggingface.co/google/gemma-3-12b-it) |
| Gemma 4 E4B IT | [Gemma 4 E4B model card](https://huggingface.co/google/gemma-4-E4B-it) |
| Gemma 4 26B-A4B IT | [Gemma 4 26B-A4B model card](https://huggingface.co/google/gemma-4-26B-A4B-it) |

These descriptions do not list every limit. The table and runtime capabilities below define the application's available controls.
MiniMax H3 keeps its experimental warning in both languages of the model picker.

| Workspace | Model | API backend ID | Platform | Modes | Precision |
|---|---|---|---|---|---|
| Image | **Qwen-Image-2.1-Turbo (default)** | `qwen_image_2_1_turbo` | MLX and CUDA | Generate, starting image, instruction Edit with up to 10 references | Eight-step checkpoint on both engines |
| Image | Qwen-Image-2.1 | `qwen_image_2_1` | MLX | Generate, starting image, instruction Edit with up to 10 references | Full precision |
| Image | Viggle Turbo | `viggle_turbo` | MLX | Generate and Edit | Qwen base plus six-step adapter |
| Image | FLUX.2 klein-base-9B, uncensored | `flux_2_klein` | MLX | Generate and Edit with up to four references | Full precision |
| Image | Krea 2 Turbo | `krea_2` | MLX | Generate and starting image | Eight-bit stored weights; distilled 8-step schedule |
| Image | FLUX3 Image Klein | `flux_3_klein` | MLX | Generate and Edit with up to two references | Eight-bit by default; distilled 16-step schedule |
| Image | MiniMax H3-Image | `minimax_h3_image` | MLX and CUDA | Generate up to 4 MP, and Edit with up to four references at about 4 MP | Eight-bit MLX; FP8 CUDA; six steps without guidance |
| Video | LTX-2.5 | `ltx_2_5` | MLX and CUDA | Generate and model-specific Edit effects | Eight-bit MLX; bf16 CUDA |
| Video | LTX-2.3 | `ltx_2_3` | MLX | Generate only | Optional eight-bit MLX pack |
| Video | [MiniMax H3](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md), experimental | `minimax_h3` | MLX and CUDA | Clips with native sound from text, keyframes, pictures, reference clips and sounds, or an audio track | Q8 on MLX; NVFP4 on CUDA. 3 to 7.3 s on MLX, 3 to 14.4 s on CUDA |
| Video | [HyperFlow H3 Flash](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#h3-flash), experimental (default) | `minimax_h3_flash` | MLX and CUDA | Six steps, with pack-dependent reference support | Q8 on MLX; NVFP4 on CUDA; low-rank layers in bf16 on CUDA |

Both setups offer Base H3 beside Flash. A run on Base before its engine and weights are installed answers with the setup gap and downloads nothing.
| Voice | **AuK Flash (default)** | `auk_flash` | MLX and CUDA | Design, Clone, Edit | Eight-bit MLX; bf16 CUDA; four steps |
| Voice | Drama-3 | `drama_3` | MLX and CUDA | Generate and Clone | Eight-bit MLX; FP8 CUDA |
| Voice | AuK (optional) | `auk_base` | MLX and CUDA | Design, Clone, Edit | Eight-bit MLX; bf16 CUDA; 32 steps, guidance 2 |

Capabilities from `GET /api/v1/studio` are the runtime source of truth for supported modes, controls, sizes, templates, and limits.
[Measured memory and time](measured-memory-and-time.md) gives the peak memory and elapsed time for each measured case.
Image quantization is controlled by each backend’s `quantize` setting; `-q 8` overrides the opening Image model. On the Mac, `krea_2` and `minimax_h3_image` run their stored eight-bit weights and refuse any other quantize. The CUDA H3-Image build takes `fp8`, `nvfp4`, `bf16` or `fp8-encoder`; see [configuration](configuration.md).
Image Rewrite quantizes its rewriter as it loads when the backend sets `rewrite_quantize`. The shipped `studio.toml` sets 8, which halves a rewrite; 0, the default, keeps full precision.

## Video

### H3

Both experimental models offer Generate, Edit, Extend and Video to audio.
Generate uses 24 fps and a 32-pixel grid up to 1280 × 704 landscape or the
corresponding portrait canvas. Frame counts advance by 17 from 73. Base takes
eight denoising steps or four with Fast enabled. Flash takes six and has no Fast mode.

| Platform | Generate frames (default) | Generate reference rows, Base / Flash | Edit alongside a source |
|---|---|---|---|
| MLX | 73–175 (73) | 21,438 / 14,430 | Up to 9 pictures, 2 clips and 3 sounds within 9,216 rows, plus up to 3 keyframes |
| CUDA | 73–345 (124) | 16,858 / 16,858 | Up to 9 pictures, 1 clip and 1 sound. A mixed-modal Edit with a source, an extra clip, a sound and a picture succeeded on the Spark on 2026-12-13 |

Generate takes up to three timed keyframes and up to twelve listed references
(9 pictures, 3 clips, 3 sounds). Edit leaves eleven listed slots after the source.
Counts and row limits both apply. A sound reference needs a picture or clip.
A drive track has a separate role. Check [the plan's labels](../../API.md)
before naming a picture alongside keyframes, since the platforms number them differently.

On Mac install the [reference pack](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#the-reference-pack)
for Base mixed media and Edit. Flash shares the encoder and VAEs and needs its own
[reference transformer](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#install-the-flash-picture-pack)
for pictures, listed media and Edit. Restart after installing it. CUDA has its own
[pack and LoRA requirements](../../studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md).
Viggle Remake requires Base and its FL2VA LoRA. An ordinary LoRA loading on
Flash does not establish its quality on the distilled weights.

### LTX

LTX Generate accepts a prompt, optional image keyframes, and one audio track. A source clip in the timeline is not automatically a Generate conditioning input.
Dimensions lie on the engine’s 64-pixel grid. The current catalog supports 9–361 frames in steps of eight at 24 fps.
The 720 class is 1280×704; the 1080 class is 1920×1088.
An audio track selects the guided audio-to-video pipeline and is padded when shorter than the requested clip.
The input track is returned with the video; this route does not promise lip synchronization.

LTX-2.5 Edit exposes Day to Night, Water Simulation, Clean Plate, Deblur, Decompression, Restore, Upscale 2×, and Layout to Render.
Each effect declares its own geometry, duration, and conditioning settings.
Layout to Render requires a layout/playblast clip and one art-directed image derived from its first frame.
In Edit, choose the adapter, add both inputs through Media, and describe the finished materials and lighting.
It uses eight low-resolution steps, a trained 2× latent upscale, and three full-resolution steps with both references.
The public look image uses frame 0; Studio maps it to the engine's virtual position -1.
Keep the clip's dimensions on the 64-pixel grid and length at 8k+1 frames, at 24 fps.
The upstream example uses 1920×1088. Check [local memory limits](measured-memory-and-time.md#ltx-25-layout-to-render-2026-12-07) before choosing that size. The result keeps the source clip's first audio track, padded or cut to its length.
See the [official workflow](https://docs.ltx.io/open-source-model/vfx-post-production/layout-to-render).

LTX Video Rewrite and automatic Generate enhancement use native Gemma instructions.
Image-aware enhancement reads the first keyframe. Later keyframes remain generator inputs.
An unchanged enhanced prompt and first image can reuse the current session’s enhancement result.
Edit adapter prompts are not enhanced.

On MLX, LTX-2.5 **Fast mode** uses float16 transformer computation with the same eight-bit weights.
Generated details can change. See the [Fast-mode API contract](../../API.md#video-fast-mode).

## Voice

| Contract | Drama-3 | AuK / AuK Flash |
|---|---|---|
| Reference | Clean recording and matching transcript for Clone | Recording for Clone or Edit |
| Reference limit | 15 seconds | 120 seconds, 32 MiB WAV; 64.5 seconds for Base on CUDA |
| Duration | Automatic | Model-specific duration controls |
| Voice direction | Inline cues in the script | Separate description or Edit instruction |
| Output | One continuous clip per script | One continuous clip per script |

The browser keeps the original recording and sends the first 15 seconds to Drama-3. Supply a transcript matching the excerpt.
API callers trim explicitly with `/api/v1/audio/trim`.
Drama-3 references normalize to 44.1 kHz; outputs and selected exports preserve native output bandwidth.
Its internal text chunks are an engine detail. Token exhaustion fails the operation instead of returning incomplete speech.
AuK Design starts with an empty description or an editable Template.
On GB10 the integrated-memory path budgets 16.2 GiB resident for either AuK
variant. Peak admission also depends on call length and reference length.
See [measured memory and time](measured-memory-and-time.md) for the tested engines.

The public API accepts ordered batches of up to 16 items.
The engines reuse supported models and conditioning; this does not imply parallel execution or a universal speedup.

## Music

| Model | Workspace | Inputs | Output |
|---|---|---|---|
| YuE2 (`yue_2`) | Music | Style, lyrics, ABC score or reference audio | 48 kHz stereo WAV, ABC, transcription MIDI/LAB |
| ACE Music v1 Flash (`ace_music_v1_flash`) | Music | Style, lyrics, optional ABC score, optional reference audio | 48 kHz stereo WAV, ABC, plan metadata, transcription artifacts |

[Music setup and API](../how-to/music.md). The separate worker uses native MLX Q8 on Apple Silicon;
CUDA offers bf16. Lyrics allow 20,000 characters on MLX and 600 on CUDA.
Both allow 4,000 style characters and 100,000 ABC characters. Song duration follows the composition.

ACE Music v1 Flash runs on MLX and CUDA and appears beside YuE2 in both shipped pickers. It offers Generate and Compose;
Cover and Transcribe also appear when SheetSage2 is configured. Style and lyrics together
allow 4,096 characters. The default is midpoint with 16
steps. MLX uses 4-bit or 8-bit language weights; CUDA uses vLLM with INT8 weights, with
INT4 and BF16 Transformers selectable. Both platforms add live PCM streaming, time and
score-prefix Retake from warm sessions, FLAC export, ABC transpose and vocal octave tools,
score-level mashup, the 200-prompt ACE example library, plan JSON save and load, and loop
depth 1, 2 or 3 with default 2. Weights use the ACE Music v1 Flash Community
License; see [model licenses](model-licenses.md).

## Prompt

The Prompt Assistant is an opt-in proof of concept. It runs on MLX and on CUDA, and
`uv run studio` loads no language model at start. A prompt route answers 503 until the guide
and the weights are on disk; run `uv run studio --prepare` once on a new machine. A request
downloads nothing.

| Model | API backend ID | Platform | Inputs | Default |
|---|---|---|---|---|
| Qwen3 4B Instruct 2507 | `qwen3_4b_instruct` | MLX (4-bit) and CUDA (bf16) | Text | Yes, for speed |
| Gemma 3 12B IT | `gemma_3_12b` | MLX (4-bit) and CUDA (bf16) | Text and up to 4 pictures | No, the dialogue-safe choice |
| Gemma 4 E4B IT | `gemma_4_e4b` | MLX (4-bit) and CUDA (bf16) | Text and up to 9 pictures | No; offered only when named |
| Gemma 4 26B-A4B IT, 4-bit | `gemma_4_26b_a4b` | MLX | Text and up to 9 pictures | No; offered only when named |

On MLX, Qwen3 4B answers a warm request in about 5 seconds and holds about 4.2 GiB idle.
Gemma 3 12B answers in about 13 seconds, reads pictures natively, and holds about 9.7 GiB
idle. On CUDA both models run in a pinned child: Qwen3 4B peaks at about 8.4 GiB, and Gemma
3 12B has about 24 GB of bf16 weights and is not yet measured on CUDA. Gemma 4 E4B and Gemma
4 26B-A4B write only the sections that a Refine changes, and keep a checkpoint cache in
memory. On MLX they hold about 6.3 GiB and 17.5 GiB, and a file offers them only when
`visible_language_models` names them. On CUDA, Gemma 4 E4B loads the official bf16 weights at
about 14.9 GiB; its CUDA idle peak is not yet measured. Qwen3 4B sometimes translates a quoted English line
into Chinese; the request check catches it, retries once, and warns.
[Prompt Assistant](prompt-assistant.md) has the measured table, the API and the remaining
limits.

The weights take their own licenses: Qwen3 4B and Gemma 4 are Apache-2.0, and Gemma 3 is under
the Gemma Terms of Use. See [model licenses](model-licenses.md).
