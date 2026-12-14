# Set up model weights and engines

Use this guide to prepare a model before running it. Start from the repository root with `uv` on the server and child processes’ `PATH`, or set `UV` to the `uv` executable.
Edit [studio.toml](../../studio.toml) to change engine paths or model directories.
For model capabilities and reference requirements, see [Models](../reference/models.md).

## Default Image: Qwen Image Turbo

Press **Generate** on the page, or run `uv run studio --prepare`, to download `Qwen/Qwen-Image-2.1-Turbo` into `[qwen_image_2_1_turbo].model_dir` (about 32.5 GB). The first Generate downloads the model, then runs. No later generation downloads.
Set that directory before starting if you want another disk or already have the checkpoint.

## Prompt Assistant on CUDA

Name `qwen3_4b_instruct`, `gemma_3_12b` or `gemma_4_e4b` in `visible_language_models`, then
run `uv run studio --config studio.cuda.toml --prepare`. The prepare builds the child's pinned
environment and downloads the bf16 weights: `Qwen/Qwen3-4B-Instruct-2507` (about 8 GB),
`google/gemma-3-12b-it` (about 24 GB) or `google/gemma-4-E4B-it` (about 16 GB). The Gemma 3
repository is gated: accept its terms and set a valid Hugging Face token first. The Gemma 4
repositories are ungated. If the host stores an expired token, set
`HF_HUB_DISABLE_IMPLICIT_TOKEN=1` for the prepare, so the hub reads anonymously. A prompt
request never downloads; it reads the local snapshot and answers 503 until the prepare has
finished.

## Video: LTX-2.5

Video builds its own engine environment in its prepare, which the first run starts. The studio ships a wrapper,
`studio/l3_interface_adapters/gateways/video/ltx_runtime/ltx_engine.py`, which declares the
pinned [ltx-2-mlx](https://github.com/dgrauet/ltx-2-mlx) port and its exact package versions.
The studio starts it as `uv run --script`. It reads `UV` first, then finds `uv` on `PATH`, so the
engine uses the same `uv` binary as the studio.
`uv` builds and caches that environment, so there is no clone and no `cli_path` to set.
The prepare needs network access for the packages, about 1 GB once.

Install `ffmpeg` as well (`brew install ffmpeg` on Homebrew); its configured path is `/opt/homebrew/bin/ffmpeg`.

The engine keeps its own environment because the port pins `mlx-vlm 0.4.3` and
`transformers 5.3.0`, and the studio's image rewriters need `mlx-vlm 0.7.3` or newer with
`transformers` 5.5 or newer. One environment cannot hold both sets.

The prompt enhancer is a second script engine. `mlx_prompt_enhancement_child.py` declares
its own environment with `mlx-vlm 0.7.3`, and the studio runs it with `uv run --script`.
It uses the `uv` that started the studio, from the `UV` variable. A studio started another
way falls back to `uv` on the server's `PATH`. It needs no `cli_path`. A prepare, the
first run on the page or `--prepare`, builds both environments and fetches the enhancer's
`mlx-community/gemma-3-12b-it-4bit`, about 8 GB, so no Generate or Rewrite installs or
downloads. LTX reads `missing`, with `Rewriter`, until that Gemma is in the hub cache.

An engine checkout you already have still works. Set `[mlx_video].cli_path` to its CLI, and the
studio runs its rendering child scripts under that environment's `python`.

Accept the model terms at [dgrauet/ltx-2.5-mlx-q8](https://huggingface.co/dgrauet/ltx-2.5-mlx-q8), then authenticate:

```sh
uv run hf auth login
```

The video pack is about 72 GB. The shipped `model_ltx25` names the same cache the other models
use, `~/Library/Caches/models/ltx-2.5-q8`. The first run downloads the pack into that folder,
at the revision the studio pins. When a file the run needs is missing, the prepare downloads the
missing files only and leaves every file already there as it is, so a finetune keeps its own
weights. A complete folder needs no network. To fill it ahead of time instead:

```sh
uv run --with huggingface-hub hf download dgrauet/ltx-2.5-mlx-q8 --revision 746ca9aacb697d2c739f544d68b584214dedcc75 --local-dir ~/Library/Caches/models/ltx-2.5-q8
```

The memory figures, and the refusal of a clip the 64 GiB M5 Pro can never hold, apply only to the
pack they were measured on. The studio knows that pack by the record the download writes beside
each file, under `.cache/huggingface/download/` in the folder: each must name the revision above
and be no older than its file. A folder filled another way, such as a copy, an older revision or a
finetune written over a file, runs without a memory figure, and with the memory check on its runs
read `unmeasured`. Run the download above into the folder to write the records again. A hub id
in `model_ltx25`, even `dgrauet/ltx-2.5-mlx-q8`, has no memory figure either: the studio fetches
a hub id at the repository's latest commit, not the measured one. Use the folder.

The `--local-dir` form writes real files. The shared cache form can leave the large weights as Xet
pointers on a client without Xet support, and a run then fails on the first file it opens.
Keep `transformer-dev.safetensors` in the pack. The audio track route uses CFG guidance and fails
with `Dev transformer not found` when only the distilled transformer is present. A text-only clip
still runs without it.
LTX-2.3 keeps a repository id, so its pack downloads on first use.
The prepare takes only the files the pinned engine opens, 58.0 GB of the repository's 87.5 GB.

To use Video Edit effects, accept each adapter’s terms and either place its file in `[mlx_video].lora_dir`
or enable `[mlx_video].fetch_loras`. The default leaves adapter downloads disabled and reports the missing path.
For **Layout to Render**, accept the [adapter terms](https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render), then download to the default adapter directory:

```sh
uv run --with huggingface-hub hf download Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render \
  ltx-2.5-22b-ic-lora-layout-to-render-1.0.safetensors \
  --local-dir ~/Library/Caches/models/ltx-2.5-loras
```

The LTX-2.5 pack must include `spatial_upscaler_x2_v1_0.safetensors` and its `_config.json`.
Studio checks both before this adapter runs; the pinned engine otherwise silently leaves the upscaler untrained.
LTX-2.3 requires its own pack and is optional.

## Default Video: MiniMax H3 Flash, and H3

H3 ships with Studio. Follow its [pinned engine and weight setup](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#install-the-engine).
It clones the engine at its pinned commit and downloads the pre-quantized MLX pack
[`pipenetwork/MiniMax-H3-MLX-8bit`](https://huggingface.co/pipenetwork/MiniMax-H3-MLX-8bit/tree/e55f97c8ebf340066de8d6b4554a2a6767fe54e9)
at revision `e55f97c8ebf340066de8d6b4554a2a6767fe54e9` into `h3-dit-q8`. The pack is 35.3 GB
and needs no local quantization. The shipped `studio.toml` lists `minimax_h3` beside Flash;
until these weights are on disk, a run answers with the setup gap.
Keep `uv` on the server's PATH, including for its child processes, as the Drama-3 section says.
The worker's PEP 723 header pins the engine's packages, so `uv` builds and caches that environment.
The engine itself stays a source checkout. No model plugin installation is needed.
If you previously installed `open-imagine-minimax-h3`, remove that distribution from
Studio's environment and remove its old `--with` option to avoid a duplicate model ID.

H3 Flash is a second model on the same engine, and Video opens on it. It needs the base H3
setup and one more transformer pack. Follow [Install the Flash pack](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#install-the-flash-pack).
`studio.toml` already offers `minimax_h3_flash`, so the pack is all it needs. Flash needs a second pack for
pictures, reference clips, listed sounds and Edit. See [Install the Flash picture pack](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#install-the-flash-picture-pack).

## Voice: Drama-3

The child pins MLX Audio commit `2209e6d76c18d0a24f7ff64d35b4176258acd909` and checkpoint revision `fedc7cc92bab5a180709cbaae6208d10b390bb97`. Its separate environment is declared in the script. To download the weights into the default Hugging Face cache before a run:

```sh
uv run --with huggingface-hub==2.2.0 hf download mlx-community/fish-audio-drama-3-8bit \
  --revision fedc7cc92bab5a180709cbaae6208d10b390bb97
```

`[drama_3].python_path` can select an environment with the script's exact dependencies; otherwise `uv` builds its pinned script environment. `[drama_3].child_script` selects the child script.
The first Voice run on the page prepares the model, its environment included, then runs. `uv run studio --prepare` does it ahead of time.
Keep cold setup and warm generation time separate when assessing performance.

## Voice: AuK Flash and AuK

The studio starts its resident Voice child on the first Voice job.
The child uses the pinned AuK revision `6943a1e967409e8c73139a7a345f2a611cfb3dd6`.
Its script declares the separate environment, so the main environment does not need AuK installed.
Keep `uv` on the server's PATH, including for its child processes.
The child downloads `smcleod/AuK-MLX-8bit` at revision `abffd38adf7d9f0a94822e7c153e0c4ef70ef213`.
It uses the default Hugging Face cache. Set `HF_HOME` before starting the server to move that cache.
To fetch the required files before the first job:

```sh
uv run --with huggingface-hub==0.35.3 hf download smcleod/AuK-MLX-8bit \
  --revision abffd38adf7d9f0a94822e7c153e0c4ef70ef213 \
  --include 'dit_flash.q8.safetensors' 'fusion_flash.safetensors' \
    'config_flash.yaml' 'vae.safetensors' 'thinker/*' 'qwen/*'
```

`[auk].child_script` can select another copy of the pinned child script.
Normal startup offers AuK Flash (`auk_flash`, the default) and Drama-3 (`drama_3`). With `--all-backends`, the Voice selector also offers base AuK (`auk_base`).
Flash uses 4 steps. AuK uses the upstream 32-step schedule and guidance 2.
Both offer the same design, clone, edit, and batch controls. A switch releases the previous model.
The selected model loads on the next job. Selecting a model does not download its weights.
Base AuK is optional and hidden from the default list. It shares the Flash encoder and
decoder files, and its additional download is about 1.75 GB. To fetch its files before the
first job:

```sh
uv run --with huggingface-hub==0.35.3 hf download smcleod/AuK-MLX-8bit \
  --revision abffd38adf7d9f0a94822e7c153e0c4ef70ef213 \
  --include 'dit_base.q8.safetensors' 'fusion_base.safetensors' \
    'config_base.yaml' 'vae.safetensors' 'thinker/*' 'qwen/*'
```

## Voice: AuK Flash and AuK on CUDA

Both AuK releases also run on an NVIDIA GPU from Tencent's PyTorch engine.
The shipped `studio.cuda.toml` lists `auk_flash` and `drama_3` in
`visible_voice_backends`; AuK Flash is the default. Base `auk_base` is optional and hidden.

The child pins the AuK package revision `6943a1e967409e8c73139a7a345f2a611cfb3dd6`, with
torch 2.7.1 and transformers 4.57.6 in its PEP 723 header. `uv` builds that environment on
the first start. Both releases share the `Qwen/Qwen2.5-Omni-3B` encoder at revision
`f75b40e3da2003cdd6e1829b1f420ca70797c34e`.

Flash uses `tencent/AuK-Flash` at revision `575b92f0895f75180bf2cbd35f2e176c5732b8ed`,
about 18 GB with the encoder in the default Hugging Face cache. To fetch them before the
first job:

```sh
uv run --with huggingface-hub hf download tencent/AuK-Flash \
  --revision 575b92f0895f75180bf2cbd35f2e176c5732b8ed
uv run --with huggingface-hub hf download Qwen/Qwen2.5-Omni-3B \
  --revision f75b40e3da2003cdd6e1829b1f420ca70797c34e
```

The release locks its own four-step, guidance-off recipe. A 4 s clip takes about 1.9 s once
warm, and the first audio call of a process adds about 7 s. The model holds about 25 GiB and
returns 24 kHz mono. It offers the same Design, Clone and Edit modes as the MLX build.

AuK uses `tencent/AuK` at revision `790742b71a4430120daf2b2099192abae449eb9f` and runs the
upstream 32-step schedule with guidance 2. The base release is 6.3 GB; when the encoder is
already cached, its first prepare adds only that. On the DGX Spark a warm 4 s request took
28.5 s for Design, 12.0 s for Clone and 11.6 s for Edit. It loads in 12.7 s with the weights
cached and holds 29.4 GiB of machine memory. To fetch its files before the first job:

```sh
uv run --with huggingface-hub hf download tencent/AuK \
  --revision 790742b71a4430120daf2b2099192abae449eb9f
uv run --with huggingface-hub hf download Qwen/Qwen2.5-Omni-3B \
  --revision f75b40e3da2003cdd6e1829b1f420ca70797c34e
```

## Optional Image: Qwen and Viggle Turbo

Use `uv run studio --backend qwen_image_2_1` to open on full Qwen-Image-2.1. Its approximately 33 GB weights download when you prepare it into the default Hugging Face cache (`HF_HOME` changes the cache root).
Viggle Turbo shares that base and needs its separate adapter. Download the file to `[viggle_turbo].lora_path`:

```sh
uv run hf download Viggle/Qwen-Image-2.1-viggle-turbo \
  Qwen-Image-2.1-viggle-turbo-v0.3-6step-lora-r256.safetensors \
  --local-dir ~/Library/Caches/models/viggle-turbo
```

Then launch with `uv run studio --backend viggle_turbo`.

## Optional Image: FLUX.2

mflux reads one diffusers-layout folder, and its name must contain `klein-base-9b`. The default is `~/Library/Caches/models/mflux-klein-base-9b-uncensored`; `model_dir` in [`studio.toml`](../../studio.toml) moves it. It takes about 33 GB.

1. Everything except the encoder weights comes from the uncensored transformer repo. It is not gated.

       M=~/Library/Caches/models/mflux-klein-base-9b-uncensored
       SRC=https://huggingface.co/darknight9121/FLUX.2-klein-base-9B-bucket-uncensored/resolve/main
       for f in model_index.json scheduler/scheduler_config.json \
                text_encoder/config.json text_encoder/generation_config.json \
                tokenizer/{added_tokens.json,chat_template.jinja,merges.txt} \
                tokenizer/{special_tokens_map.json,tokenizer.json,tokenizer_config.json,vocab.json} \
                transformer/config.json transformer/diffusion_pytorch_model.safetensors.index.json \
                transformer/diffusion_pytorch_model-0000{1,2}-of-00002.safetensors \
                vae/config.json vae/diffusion_pytorch_model.safetensors; do
         curl -L -C - --create-dirs "$SRC/$f" -o "$M/$f"
       done

2. The encoder weights come from the uncensored encoder repo. It is gated: accept its conditions on the HuggingFace page, then pass your token.

       E=~/Library/Caches/models/ponpoke-uncensored-qwen3-8b
       curl -L -C - --create-dirs -H "Authorization: Bearer $HF_TOKEN" \
         https://huggingface.co/ponpoke/flux2-klein-9b-uncensored-text-encoder/resolve/main/model.safetensors \
         -o "$E/model.safetensors"
       ln -s "$E/model.safetensors" "$M/text_encoder/model.safetensors"

   Fetch only `model.safetensors`. The `.gguf` files there are for llama.cpp.

## Optional Image: FLUX3 Image Klein

The child declares its own Python 3.12 environment in a PEP 723 header, so there is no runtime to install. Put `uv` on `PATH`; the studio runs the child with `uv run --script`.

Accept the terms on [the model page](https://huggingface.co/black-forest-labs/flux-3-image-klein), authenticate with `uv run hf auth login`, then download the weights (about 20 GB):

```sh
uv run hf download black-forest-labs/flux-3-image-klein \
  --revision 337337621b8526e120f2275d250242f4a6bedd75 \
  --include 'transformer/*' --include 'text_encoder/*' --include 'vae/*' \
  --local-dir ~/Library/Caches/models/flux3-image-klein
uv run studio --backend flux_3_klein
```

Set `[flux_3_klein].model_dir` if you install elsewhere. The defaults are eight-bit weights and 16 steps. Write a full scene caption, including for edits.

The shipped `studio.toml` offers one LoRA for FLUX3 Edit: **Restore photo**, by ausboss. It redraws
the reference with less blur, noise and compression damage, and it does not enlarge it. Download
the file (161 MB) to the path that its `[[flux_3_klein.loras]]` table names:

```sh
uv run hf download ausboss/FLUX-3-Image-Klein-Restore-LoRA \
  flux-3-image-klein-restore.safetensors \
  --revision be1d0a1c5edf6655d0c370d531a8157815bb5469 \
  --local-dir ~/Library/Caches/models/flux3-loras/klein-restore
```

## Image: Krea 2 Turbo

Krea 2 Turbo is optional. Add `krea_2` to `visible_backends` in `studio.toml`, select it with
`--backend krea_2`, or use `--all-backends` to expose it alongside the other optional models.
Krea 2 runs on the mflux the studio already pins, so it needs no runtime of its own.
Download the eight-bit weights (about 22 GB):

```sh
uv run hf download mflux-community/krea-2-turbo-mflux-q8 \
  --exclude .DS_Store \
  --local-dir ~/Library/Caches/models/krea-2-turbo-mflux-q8
uv run studio --backend krea_2
```

Set `[krea_2].model_dir` if you install elsewhere. The weights are stored at eight bits, so the
section takes no `quantize`. The model runs the 8 steps it was distilled for, without guidance.
Add one reference to start from it; the strength sets how close the result stays.

## Optional Image: MiniMax H3-Image

MiniMax H3-Image is optional. It runs on [h3-image-mlx](https://github.com/Anionex/h3-image-mlx),
an Apache-2.0 MLX engine, from the PEP 723 script header of its child. uv builds and caches that
environment, so the studio's own environment needs no engine. The engine's int8 kernel needs an
M5 or M6 GPU. On another chip the engine uses its portable path, which this project did not measure. Read the [license terms](../reference/model-licenses.md) before you download.

Keep `uv` on the server's PATH, including for its child processes, as the Drama-3 and AuK
sections say. The child's script header pins the engine, so the first run builds its environment.

Download the five weight files (about 49 GB), then check their hashes. The fetch and the verify
run in an ephemeral environment with the same pinned engine:

```sh
E="h3-image-mlx @ git+https://github.com/Anionex/h3-image-mlx@64df997cd00a698302b1303f51028eee179487fe"
M=~/Library/Caches/models/minimax-h3-image
uv run --with "$E" h3-image-mlx fetch --models "$M" --source huggingface
uv run --with "$E" h3-image-mlx verify --models "$M"
uv run studio --backend minimax_h3_image
```

`fetch` resumes a partial file, so run it again if the connection drops.
Set `[minimax_h3_image].model_dir` if you install elsewhere. The weights are
stored at eight bits, so the section takes no `quantize`. The model runs six steps without guidance.
Edit takes one to four references at about 4 MP. A smaller edit came out posterized, so the studio
does not offer one. On an M5 Pro, a picture takes about 20 seconds at 1 MP and about a minute at 4 MP.
An edit takes about two and a half minutes with one large reference and about nine with four. Name a reference in the prompt as `<Picture 1>`, in the order you added it.

### Optional: the model's own prompt enhancer

MiniMax also publishes `MiniMaxAI/MiniMax-H3-Image-PE`, a 27B prompt enhancer for this model. It
ships as nvfp4 for sglang, and no MLX build exists, so this project converts it. The converter
dequantizes one tensor at a time and needs about 51 GB for the intermediate. Run it from the
repository, then let `mlx_vlm` quantize the result:

```sh
uv run --script scripts/convert_h3_image_pe.py \
  --out ~/Library/Caches/models/minimax-h3-image-pe/bf16
uv run --no-project --python 3.12 --with "mlx-vlm==0.7.3" mlx_vlm.convert \
  --hf-path ~/Library/Caches/models/minimax-h3-image-pe/bf16 \
  --mlx-path ~/Library/Caches/models/minimax-h3-image-pe/mlx-q4 \
  -q --q-bits 4 --q-group-size 64
```

Name the pack to show the page's Rewrite toggle:

```toml
[minimax_h3_image]
rewrite_model_dir = "~/Library/Caches/models/minimax-h3-image-pe/mlx-q4"
```

The enhancer runs as a script child and holds about 15 GB, so the studio releases it before an
image run. Its prompt templates ship with the release and are read from the pack. Leave the key
out and the page offers no toggle. The pack keeps the model's [license terms](../reference/model-licenses.md).

## Run on an NVIDIA machine

The same studio and the same API run on an NVIDIA GPU, and the repository carries the setup
in `studio.cuda.toml`. A new machine needs three commands:

```sh
git clone https://github.com/CJHwong/open-imagine.git
cd open-imagine
uv run studio --config studio.cuda.toml --prepare
uv run studio --config studio.cuda.toml
```

`--prepare` loads each configured model and its prompt rewriter, builds its packs and engine
environment, then releases it. It does not run inference. A first
generation can still compile kernels for its shape. A model whose files are on disk is
ready, however they got there. A model with a missing file refuses to run through the API. On the page, its first run
does the same prepare for that one model, then runs.

`uv` must be on the server's PATH, because each engine runs as a PEP 723 script child with
its own pinned environment; YuE2 moves that environment's torch to 2.15 so `mslk` will load.

Three CUDA models load a pinned snapshot, the one their memory figures were measured on:

| Model | Repository | Revision |
|---|---|---|
| Qwen-Image-2.1-Turbo | `Qwen/Qwen-Image-2.1-Turbo` | `fc13ba1986fcb905854dc8de2f52eee395f49b5b` |
| LTX-2.5 | `Lightricks/LTX-2.5-Diffusers` | `4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3` |
| Drama-3 | `fishaudio/drama-3` | `78e5ab79e49aa9a25abe8799eff2c4d73a1c3216` |

LTX-2.5 CUDA Edit needs the adapter for the selected effect in the Studio user's Hugging Face cache.
Accept the terms on the effect's Hugging Face page. For example, download Day to night with:

```sh
uv run --with huggingface-hub hf download Lightricks/LTX-2.5-22b-IC-LoRA-Day-To-Night \
  ltx-2.5-22b-ic-lora-day-to-night-0.9.safetensors \
  --revision efacd584eb2275c1cbf82c3d80093c428d4382cd
```

For another effect, replace the card, file suffix and revision with its row:

| Effect | Card | File suffix | Revision |
|---|---|---|---|
| Day to night | Day-To-Night | day-to-night-0.9 | `efacd584eb2275c1cbf82c3d80093c428d4382cd` |
| Water simulation | Water-Simulation | water-simulation-0.9 | `9e390ae5224c8416dc5e627e445c10fa9fca3ab6` |
| Clean plate | Clean-Plate | clean-plate-1.0 | `87056fa96550168c92f69a4df911a83d8b2e003a` |
| Deblur | Deblur | deblur-0.9 | `3cb83280c7559fbfd85a499a888f16728f548090` |
| Decompression | Decompression | decompression-0.9 | `34d894589c9ae0e4e62646c8d3e24fe95862a033` |
| Restore | Restore | restore-1.0 | `edcc59233ba034620962fd0fd554a37abaf64c23` |
| Upscale 2x | Pixel-Spatial-Upscaler | pixel-spatial-upscaler-x2-1.0 | `0d85601add8298d431507144d370c9aa00ac7863` |
| Layout to Render | Layout-To-Render | layout-to-render-1.0 | `892901ee494ccc0b19b0928c68c12c230fa3a06b` |

Layout to Render also needs the trained latent upsampler:

```sh
uv run --with huggingface-hub hf download Lightricks/LTX-2.5-Diffusers \
  --include 'latent_upsampler/*' --revision 4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3
```

The edit uses the source up to the requested duration. The source must cover at least nine frames
at 24 frames per second. If it is shorter than the requested output, the model generates the remainder.
Clean plate removed moving people in a test but kept a stationary motorcycle. Restore and Upscale 2x
can invent details. Custom Edit remains unavailable on CUDA: two tested prompts did not change the scene.
If `require_memory_estimate` is enabled, CUDA Edit checks the measured effect and geometry pairs; another pair runs unchecked.
Other sizes and orientations have no measured memory estimate yet.

Weights download when a model is prepared, as on the Mac. Three models keep a pack of quantized weights
rather than quantizing on every start:

| Pack | Size | First run | Later starts |
|---|---|---|---|
| MiniMax H3-Image, fp8 | 59 GiB | about 100 s to the first image, with the checkpoint on disk | 43 to 58 s to the first image |
| YuE2, nvfp4 | 1.8 GB | about 2 minutes | 19.1 s |
| Qwen Turbo prompt rewriter, fp8, per card | 10.9 GB | 70 to 93 s to build | 2.2 to 3.7 s to load, and about 54 s when a prepare checks its digest |

All sit under `~/.cache/open-imagine/` unless `pack_dir` (`rewrite_pack_dir` for the
rewriter) says otherwise. A pack is rebuilt when the torch, torchao or mslk versions change,
or transformers for the rewriter. Deleting one costs only its rebuild.
Each engine pins those versions exactly and refuses to start with others, so the studio
compares a pack with them without starting the engine. An out-of-date pack reads as not
out of date as soon as the model is picked, and Prepare again builds it.
A run never builds a pack. If a pack is missing, made for another `quantize`, or out of date
for the installed torch, the run fails and asks for a prepare, which builds it.

The rewriter builds both cards in one prepare. A card's build lowered free memory by 36.0 GiB at
its peak, and the bf16 cards it reads from stay on disk, about 18 GB each, for a later rebuild.

MiniMax H3-Image needs about 65 GiB resident in fp8, and building its pack keeps at least 45
GiB of a 121 GiB DGX Spark free. A pack built before fp8 multiplied in fp8 reads as out of date
the same way. `studio.cuda.toml` sets `[memory] policy =
"boundary"`, which keeps a loaded model while the next one fits, so coming back to it costs
nothing.

MiniMax H3 video downloads 196 GiB on its first start and keeps no pack: each start lands the
encoder and both transformers in NVFP4 from the bf16 files, about 2 minutes on the DGX Spark,
and the loaded model holds about 62 GiB. HyperFlow H3 Flash on CUDA reads the same encoder and
VAEs and downloads its own two transformers, 52 GiB; it never fetches the base transformers. It
loads in about 95 s and holds about 43 GiB.

AuK Flash on CUDA downloads about 18 GB on its first start, with its engine environment. It
loads in about 10 s with the weights cached, holds about 21.5 GiB of device memory, and a 4 s
run moves the machine by about 30.3 GiB. Base AuK shares that encoder; its release adds about
6.3 GB and loads in about 13 s. It holds 29.4 GiB of machine memory, and a cold 4 s run moves
the machine by about 29.5 GiB.

The measured time and memory of every case is in
[measured memory and time](../reference/measured-memory-and-time.md).

## Offer the installed models

Start with `uv run studio --all-backends` to show all model selectors, or configure a subset with
`visible_backends`, `visible_video_backends`, and `visible_voice_backends` in `studio.toml`.
A list set to `[]` offers that workspace nothing, which is how a machine names the workspaces it can run.
Selecting a model does not load its weights. The next operation loads it.
See [model licenses](../reference/model-licenses.md) before choosing a model for your use.

If a download stalls at a few KiB/s, set `HF_HUB_DISABLE_XET=1` for that run. Xet delivery
stalled after about 17 GB on the DGX Spark on 2026-11-13, and plain HTTP delivered 58 MB/s
on the same network.
