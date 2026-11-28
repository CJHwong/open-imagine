# Models

Normal startup offers Qwen-Image-2.1-Turbo in Image, and one model in each other workspace. Krea 2 Turbo and MiniMax H3-Image are optional: add `krea2` or `minimax_h3_image` to `visible_backends`, or select one with `--backend`. `--all-backends` exposes optional models; it does not install their weights.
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

These descriptions do not list every limit. The table and runtime capabilities below define the application's available controls.
MiniMax H3 keeps its experimental warning in both languages of the model picker.

| Workspace | Model | API backend ID | Modes | Precision |
|---|---|---|---|---|
| Image | **Qwen-Image-2.1-Turbo (default)** | `qwen21_turbo` | Generate, starting image, instruction Edit with up to 10 references | Full precision by default; eight-step checkpoint schedule |
| Image | Qwen-Image-2.1 | `qwen21` | Generate, starting image, instruction Edit with up to 10 references | Full precision by default |
| Image | Viggle Turbo | `viggle_turbo` | Generate and Edit | Qwen base plus six-step adapter |
| Image | FLUX.2 klein-base-9B, uncensored | `flux2` | Generate and Edit with up to four references | Full precision by default |
| Image | Krea 2 Turbo | `krea2` | Generate and starting image | Eight-bit stored weights; distilled 8-step schedule |
| Image | FLUX3 Image Klein | `flux3` | Generate and Edit with up to two references | Eight-bit by default; distilled 16-step schedule |
| Image | MiniMax H3-Image | `minimax_h3_image` | Generate up to 4 MP, and Edit with up to four references at about 4 MP | Eight-bit stored weights; six steps without guidance; pinned h3-image-mlx script environment |
| Video | **LTX-2.5 (default)** | `ltx25_mlx` | Generate and model-specific Edit effects | Eight-bit MLX pack |
| Video | LTX-2.3 | `ltx23_mlx` | Generate and supported Edit effects | Optional eight-bit MLX pack |
| Video | [MiniMax H3](../../studio/l3_interface_adapters/gateways/video/minimax_h3/README.md), experimental | `minimax_h3` | Short clips with native sound from text, up to three keyframes or an audio track, and one LoRA from your settings | Staged Q8; 512 x 288 runs of 73 and 175 frames, and one run each of 1024 x 576 and 1280 x 704 at 175 frames, measured on M5 Pro 64 GiB. With one LoRA, one run each of 512 x 288 at 73 frames and 1024 x 576 at 175 |
| Video | [HyperFlow H3 Flash](../../studio/l3_interface_adapters/gateways/video/minimax_h3/README.md#h3-flash), experimental | `minimax_h3_flash` | Short clips with native sound from text, up to three keyframes or an audio track, and one LoRA from your settings; the track and the LoRA are untested on these weights | Staged Q8; six steps with no guidance. Five text runs from 512 x 288 at 73 frames to 1024 x 576 at 124, measured on M5 Pro 64 GiB |
| Video | [HyperFlow H3 Flash on CUDA](../../studio/l3_interface_adapters/gateways/video/minimax_h3_cuda/README.md#hyperflow-h3-flash) | `minimax_h3_flash_cuda` | The inputs of MiniMax H3 on CUDA, in six steps | NVFP4 encoder and transformers, with Flash's low-rank layers in bf16; six steps with no guidance. Text, pictures, a track and keyframes from 512 x 288 to 1280 x 704 through the studio, on a DGX Spark |
| Video | [MiniMax H3 on CUDA](../../studio/l3_interface_adapters/gateways/video/minimax_h3_cuda/README.md) | `minimax_h3_cuda` | 5 to 14 s clips with native sound from text, a first or last frame, or pictures with an audio track | NVFP4 encoder and transformers; 50 steps, or 20 in Fast mode. 512 x 288 runs at 124 frames through the studio, on a DGX Spark |
| Voice | **AuK Flash (default)** | `auk` | Design, Clone, Edit | Eight-bit Flash; four steps |
| Voice | **AuK Flash on CUDA (default on NVIDIA)** | `auk_flash_cuda` | Design, Clone, Edit | bf16 release and its Qwen encoder; four steps with guidance off. First prepare downloads about 18 GB, measured on a DGX Spark |
| Voice | Drama-3 | `drama3` | Generate and Clone | Eight-bit MLX checkpoint |
| Voice | AuK (optional) | `auk_base` | Design, Clone, Edit | Eight-bit base; 32 steps, guidance 2 |
| Voice | AuK on CUDA (optional) | `auk_cuda` | Design, Clone, Edit | bf16 base release and its Qwen encoder; 32 steps with guidance 2. First prepare downloads about 18 GB on a fresh machine, measured on a DGX Spark |

Capabilities from `GET /api/v1/studio` are the runtime source of truth for supported modes, controls, sizes, templates, and limits.
[Measured memory and time](measured-memory-and-time.md) gives the peak memory and elapsed time for each measured case.
Image quantization is controlled by each backend’s `quantize` setting; `-q 8` overrides the opening Image model. `krea2` and `minimax_h3_image` run their stored eight-bit weights and refuse any other quantize.
Image Rewrite quantizes its rewriter as it loads when the backend sets `rewrite_quantize`. The shipped `studio.toml` sets 8, which halves a rewrite; 0, the default, keeps full precision.

## Video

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
The official known-good size is 1920×1088. Source audio is not preserved.
See the [official workflow](https://docs.ltx.io/open-source-model/vfx-post-production/layout-to-render).

Video Rewrite and automatic Generate enhancement use native Gemma instructions.
Image-aware enhancement reads the first keyframe. Later keyframes remain generator inputs.
An unchanged enhanced prompt and first image can reuse the current session’s enhancement result.
Edit adapter prompts are not enhanced.

LTX-2.5 **Fast mode** uses float16 transformer computation with the same eight-bit weights.
Generated details can change. See the [Fast-mode API contract](../../API.md#video-fast-mode).

## Voice

| Contract | Drama-3 | AuK / AuK Flash |
|---|---|---|
| Reference | Clean recording and matching transcript for Clone | Recording for Clone or Edit |
| Reference limit | 15 seconds | 120 seconds, 32 MiB WAV |
| Duration | Automatic | Model-specific duration controls |
| Voice direction | Inline cues in the script | Separate description or Edit instruction |
| Output | One continuous clip per script | One continuous clip per script |

The browser trims Drama-3 references to the first 15 seconds and clears a copied transcript after trimming.
API callers trim explicitly with `/api/v1/audio/trim`.
Drama-3 references normalize to 44.1 kHz; outputs and selected exports preserve native output bandwidth.
Its internal text chunks are an engine detail. Token exhaustion fails the operation instead of returning incomplete speech.
AuK Design starts with an empty description or an editable Template.
On CUDA, `auk_flash_cuda` runs the same three modes from Tencent's PyTorch release: 24 kHz
output, four steps with guidance off, about 21.5 GiB of device memory while loaded, and a
30.3 GiB machine peak during a 4 s run. `auk_cuda` runs the base release: 32 steps with
guidance 2, 29.4 GiB of machine memory while loaded, and a warm 4 s request in 28.5 s for
Design, 12.0 s for Clone and 11.6 s for Edit.

All three workspaces accept ordered API batches of up to 16 items.
The engines reuse supported models and conditioning; this does not imply parallel execution or a universal speedup.

## Music

| Model | Workspace | Inputs | Output |
|---|---|---|---|
| YuE2 (`yue2`) | Music | Style, lyrics, ABC score or reference audio | 48 kHz stereo WAV, ABC, transcription MIDI/LAB |

[Music setup and API](../how-to/music.md). The separate worker uses native MLX Q8 on Apple Silicon;
weights are installed explicitly before generating. Song duration follows the composition.
