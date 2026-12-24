# CLI and configuration

Run from the checkout with `uv run studio`. The console command remains `studio`.

| Flag | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Bind address. |
| `--port` | `8765` | Server port. Browser storage belongs to the address and port. |
| `--backend` | `default_backend` | Initial Image model; adds it to the offered models. |
| `--memory-policy` | `[memory].policy` | `immediate` or `boundary`. Overrides the file for this start. |
| `--memory-boundary-percent` | `[memory].boundary_percent` | The share of physical memory loaded models may hold under the boundary policy. Overrides the file. |
| `--queue-max-size` | `[queue].max_size` | How many asynchronous operations may wait behind the running one. `0` refuses instead of queuing. Overrides the file. |
| `--all-backends` | Off | Enable model selectors across Image, Video, Voice and Music. |
| `-q`, `--quantize` | Model configuration | Opening Image model quantization: 0, 3, 4, 5, 6, or 8 bits; 0 means full precision. |
| `--config` | `studio.toml` | Configuration file. |
| `--allow-origin` | None | Let a page at this origin post, such as a Tailscale serve URL. Repeat it for each origin. See [Open from another device](../how-to/open-from-another-device.md). |
| `--prepare` | Off | Load each configured model and its prompt rewriter once, building any pack, then exit. A configured language model fetches its weights in a child a Cancel can kill, and the pinned prompt guide is fetched and checked the same way. A model with a declared file missing refuses to run, and only a prepare builds a pack. |
| `--stub` | Off | Simulated engines: placeholder images, a Voice test tone, and Video metadata. No model loading. |
| `--connect[=on|off]` | Off at startup | Use `--connect` to start the phone listener and print its QR code. `--connect=off` also disables the page controls. |

## Settings

[studio.toml](../../studio.toml) contains the current defaults and path examples.

| Key | Meaning |
|---|---|
| `default_backend`, `visible_backends` | Initial and available Image models. |
| `default_video_backend`, `visible_video_backends` | Initial and available Video models. |
| `default_voice_backend`, `visible_voice_backends` | Initial and available Voice models. |
| `default_language_model`, `visible_language_models` | Initial and available Prompt Assistant language models. `qwen3_4b_instruct` is the fast default; `gemma_3_12b` reads pictures and keeps quoted dialogue. The shipped files set `visible_language_models = []`, so the feature is off until an operator names a model; a file that omits the key offers `qwen3_4b_instruct` and `gemma_3_12b`, and `gemma_4_e4b` and `gemma_4_26b_a4b` only when the list names them. On CUDA, `gemma_4_e4b` runs the official bf16 weights in the pinned child; `gemma_4_26b_a4b` is MLX only. The feature runs on MLX and CUDA, and a prompt route answers 503 until the guide and the weights are on disk; `uv run studio --prepare` fetches the models the list names. |
| `[qwen3_4b_instruct]`, `[gemma_3_12b]`, `[gemma_4_e4b]` | `repo` overrides the Hugging Face repository, such as a local folder; `max_tokens` lowers the answer budget. The MLX defaults are `mlx-community/Qwen3-4B-Instruct-2507-4bit`, `mlx-community/gemma-3-12b-it-4bit` and `mlx-community/gemma-4-e4b-it-4bit`; the CUDA defaults are `Qwen/Qwen3-4B-Instruct-2507`, `google/gemma-3-12b-it` and `google/gemma-4-E4B-it` at bf16. The Gemma 3 CUDA repository is gated and needs a valid Hugging Face token. The Gemma 4 repositories are ungated; on a host whose stored token is expired, set `HF_HUB_DISABLE_IMPLICIT_TOKEN=1` for the prepare. Any other key in the table stops the start. |
| `require_memory_estimate` | `false`. Require a measured peak for every media run and batch item. Settings → Generation or `POST /api/v1/settings` can change this app-wide policy. `false` skips the free-memory check, including checks against known estimates. A request the calibrated machine can never hold is still refused. Saved app preferences override this startup default. |
| `settings_path` | `~/.config/open-imagine/settings.json`. Stores app preferences across restarts, without operation data. Relative paths resolve beside the TOML file. Stub servers keep preferences in memory and do not read or write this file. |
| `[memory].policy` | `immediate` or `boundary`. `immediate` frees the previous model when another runs or the page leaves its workspace. `boundary` keeps loaded models and frees the oldest first when the next would pass `boundary_percent` of physical memory. |
| `[memory].boundary_percent` | `84`. The share of physical memory that loaded models may hold under the boundary policy. |
| `[queue].max_size` | `8`. Asynchronous operations that wait behind the running one. `0` restores the single-slot refusal. |
| `[queue].max_megabytes` | `256`. The media the waiting operations may hold together. A request that would pass it answers `429`. `0` removes the budget. |
| `[queue].max_in_flight_megabytes` | `128`. The request bodies read at one time, in total. A 64 MB clip is about 93 MB of base64 while it arrives, which the queue's byte cap counts only after parsing. A body that finds no room answers `429`. `0` removes the budget. |
| `[private].max_megabytes` | `512`. The encrypted bytes private results may hold on disk. The oldest goes first, and a caller whose result went reads "no retained result". `0` removes the budget. |
| `[connect].enabled` | `false`. Start the phone listener and print a QR code at startup when enabled. |
| `[connect].allow` | Optional device public keys enrolled by the operator. The listener accepts these keys and keys approved in Settings. |
| `[connect].transport` | `dumbpipe`. The Tailcat adapter is not built yet. |
| `[connect].studio_port` | `8765`. The port the phone binds on its own loopback. Keep it equal to the studio's `--port`. |
| `[connect].phone_port` | Ten above `--port`, such as `8775`. The loopback port the phone pipe forwards to. It serves the page and the API with no `/connect` route. It must differ from `--port`. |
| `[connect].dumbpipe_path` | Blank runs the precompiled `openimagine-pipe` build for this platform in `studio/l4_frameworks_and_drivers/bin`. Set a path to use another build. |
| `[connect].identity_path` | `~/.config/open-imagine/dumbpipe-identity`. The stable dumbpipe identity, created with mode 0600. | The listener writes a line per phone connection event to `pipe.log` in the same folder: accepted, the path it moved to (Wi-Fi or relay), closed and why. No line carries a ticket, a key or a request. Past 1 MB the log moves to `pipe.log.1` when the listener starts. On the phone the same lines go to `adb logcat -s openimagine_pipe`.
| Image backend `quantize` | Weight quantization; 0, full precision, is the default. The shipped `studio.toml` sets 8 for `[qwen_image_2_1_turbo]`, so a 768 generate fits on a 64 GB Mac; 0 there keeps bf16. |
| `[qwen_image_2_1_turbo].model`, `quantize`, `revision` | Qwen-Image-2.1-Turbo on the NVIDIA backend. `model` is a Hub repo id or a local folder; `quantize` is `bf16`, which the NVIDIA config file sets, or `nvfp4`, which quantizes the transformer as it loads. It needs an NVIDIA driver and `uv`, and it runs in a child process with its own pinned packages. `nvfp4` saves 9% of the time and 4.7 GiB, and leaves a faint grain that `bf16` does not; the two builds measure 11.0 s and 12.0 s warm at 1024 and 8 steps. Generate and Edit run the same checkpoint: the diffusers pipeline conditions on reference images itself, through its Qwen3-VL text encoder and the vae, so an edit needs no second checkpoint and pays no second load. Generate can start from one picture, as on the MLX backends: the strength skips the head of the eight-step schedule, and the picture, VAE-encoded and noised to the first kept step, takes the place of the noise. |
| `[minimax_h3_image].model`, `quantize`, `pack_dir` | MiniMax H3-Image on the NVIDIA backend. `quantize` is `fp8` (default), `nvfp4`, `bf16`, or `fp8-encoder`. The default is the memory-efficient build, by a decision of 2026-12-07: `fp8` idles at 60.4 to 62.3 GiB, against 92.1 to 93.6 GiB for `fp8-encoder`. `fp8-encoder` is opt-in: the encoder stays fp8 and the transformer bf16. With the Triton activation kernel (#206), measured on 2026-12-07 (#217): `fp8` is faster for every generate and for an edit with one reference at 1024; `fp8-encoder` is faster for an edit with two or more references, or with a reference of about 1536 or larger, such as 58.4 s against 76.4 s for one reference at 2048 and a 2048 output. A first request after a load adds 57 to 61 s on `fp8-encoder` and 41 to 45 s on `fp8`. Edits differ from `fp8` by a PSNR of 27 to 45.5 dB, but 14.0 dB with four references at 1024, and generates differ in composition. It idles at 92.1 to 93.6 GiB against 60.4 to 62.3, and its pack is 89 GiB on disk. The text encoder always loads in FP8, because the full checkpoint is 135 GB. `fp8` holds the encoder and the transformer in fp8 and multiplies in fp8, one scale per row: a warm 1024 image took 4.5 s on 2026-12-07. Before #206 it took 6.6 s, against 21.2 s for `nvfp4`, which no run has measured since. `nvfp4` leaves visible grain on this model: at one prompt and seed it measured 3.94 speckle against 2.04 for `fp8`. Generate and Edit run the same checkpoint: the pipeline's image-conditioned blocks read the references, so an edit needs no second load. Edit offers the generate sizes and Match. `pack_dir` holds the quantized weights, built on the first run of each quantizer: 66 GiB on disk for `fp8`. A pack from an earlier recipe is rebuilt. A pack built by another torch, torchao or diffusers is rebuilt rather than trusted. |
| `[minimax_h3].reference_edge` | MiniMax H3 and H3 Flash on the NVIDIA backend. The short edge a reference clip and an edit's source are read at: a multiple of 32, at least 256. `288`, the default, is the measured one, and the row limit of a Generate counts each clip on this edge. A larger edge costs more per step: a 1024 × 576 edit of 124 frames took 28.1 s a step with its source on 288 and 58.0 s on 576. Remake reads its source on the output's own canvas. |
| `[yue_2].model`, `quantize`, `pack_dir` | YuE2 on the NVIDIA backend. `quantize` is `nvfp4` (default), `fp8` or `bf16`. `nvfp4` puts the weights and the activations in fp4, which needs the `mslk` Triton kernels, so the child environment moves torch to 2.15 over the engine's own 2.10 pin. `fp8` is the engine's own FP8 arithmetic for the lyric stages, and `bf16` is unquantized. `pack_dir` holds the packed fp4 weights: the first `nvfp4` run builds them there, and a later start loads them instead of quantizing again. A pack built by another torch, torchao or mslk is rebuilt rather than trusted. |
| `[drama_3].checkpoint`, `revision` | Drama-3 on the NVIDIA backend. The checkpoint is the official FP8 release; the engine has no quantized loader, so this backend takes no `quantize`. |
| `revision` on `[qwen_image_2_1_turbo]`, `[ltx_2_5]` and `[drama_3]` (NVIDIA) | The snapshot of the default repository that the child loads. The default is the snapshot the memory figures were measured on. Another revision, or another repository, gets no memory estimate, budget or credit. Give the full 40-character commit hash: the cache names each snapshot by its hash, so a branch or tag name never matches it, and readiness never reads ready. A local folder ignores the revision. |
| Backend engine | Every model names the engine it needs, MLX or CUDA. The studio offers only the models whose engine the host has, so one configuration file is safe to copy between the Mac and the NVIDIA machine. |
| Image backend `model_dir` / `lora_path` | Local weights or adapter path, where supported. |
| Image backend `rewrite_generate_model`, `rewrite_edit_model`, `rewrite_quantize` | Prompt rewriter for each mode, and its load-time quantization. 0, the default, keeps full precision; 2, 3, 4, 5, 6 and 8 are the widths MLX offers, and any other value stops the studio at start. The shipped `studio.toml` sets 8. On CUDA the widths are 0 and 8: 8 holds the language model and its output head in fp8 and runs them as fp8 matrix multiplies, read from a pack under `rewrite_pack_dir`. `qwen_image_2_1_turbo` reads it for both cards, and the H3-Image entries read it for the enhancer named by `rewrite_model`. |
| `[qwen_image_2_1_turbo].rewrite_pack_dir` (NVIDIA) | Where the fp8 rewriter keeps its packed cards, one folder per card. The default is `~/.cache/open-imagine/qwen21-rewriter-fp8`. A prepare builds each pack from the bf16 card and reads it back against its SHA-256. A run reads the pack, never the bf16 card, and never builds one. A pack from another revision of the card, or built by another torch, torchao or transformers, reads as out of date until a prepare rebuilds it. |
| Image backend `rewrite_seed` | A benchmark and test setting, not a product one: no shipped configuration sets it. It gives the Qwen rewriter a fixed sampler seed, so every rewrite of the same input gives the same text on one machine, card and precision. Leave it out and each Rewrite samples at random as before. The same seed on MLX and CUDA, or at another precision, gives other text. It takes a whole number from 0 to 4294967295, and any other value stops the studio at start. It never changes the image model's random seed. |
| `[minimax_h3_image].rewrite_model_dir`, `rewrite_prompt_dir` | The model's own 27B prompt enhancer, as a converted MLX pack, and its prompt templates, which default to `<pack>/prompt`. Without the pack the page does not offer Add detail for this model. The setup recipe is in [Set up models](../how-to/set-up-models.md#optional-the-models-own-prompt-enhancer). |
| Image backend `rewrite_generate_local`, `rewrite_edit_local` | A converted rewriter checkpoint on disk, such as a 4-bit MLX directory. When the directory exists it is used instead of the repo id, and its own quantization is kept. When it does not, the repo id above is downloaded and quantized at load, so a fresh machine needs no conversion. |
| `[mlx_video].cli_path`, `ffmpeg_path` | Optional Video engine executable, and the media tool. Empty `cli_path` runs the wrapper the studio ships with `uv run --script`. The prompt enhancer ignores `cli_path` and runs its own `uv` script. |
| `[mlx_video].model_ltx25`, `model_ltx23` | Video pack identifiers. |
| `[mlx_video].lora_dir`, `fetch_loras` | Effect adapter directory and opt-in download policy. |
| `[mlx_video].batch_policy` | `auto`, `enhance_only`, or `sequential`. |
| Backend `max_loras`, `[[<backend>.loras]]` | The LoRAs a model offers. See [LoRAs](#loras). |
| LTX pack plugin `pack_dir` | The folder of the pack's weights. See [LTX checkpoints](model-plugins.md#ltx-checkpoints). |
| Qwen checkpoint plugin `model_dir` | The folder of the checkpoint's weights. See [Qwen checkpoints](model-plugins.md#qwen-checkpoints). |
| `[auk].child_script` | AuK child implementation. |
| `[drama_3].child_script`, `python_path` | Drama-3 child and optional prebuilt environment. |

The studio refuses to start when the file has a key that nothing reads. The error names the key and its table, such as `unknown key quantise under [qwen_image_2_1_turbo]`. A table that no installed model reads is refused as well, such as a table under a model id from an older release, or the table of a model plugin that this machine does not have installed. A model's table takes the keys of both its builds, MLX and CUDA, so one file still copies between the two machines. A model plugin owns the keys of its own table, and the studio does not check them.

These keys from older releases now stop the start:

| Key or table | What to do |
|---|---|
| `[connect].settings_path` | Move it to the top level, above the first table. The error says so. |
| `allow_unmeasured_setups` | Remove it. |
| `[qwen21]`, `[qwen21_turbo]`, `[qwen21_turbo_cuda]`, `[flux2]`, `[flux3]`, `[krea2]`, `[ltx25]`, `[drama3]`, `[drama3_cuda]`, `[yue2]`, `[yue2_cuda]`, `[yue2_cuda_nvfp4]`, `[minimax_h3_cuda]`, `[minimax_h3_image_cuda]`, `[minimax_h3_image_cuda_nvfp4]` | Rename the table to the model's current id, as in the shipped `studio.toml` and `studio.cuda.toml`. |
| `edit_script`, `prompt_enhancer_gemma_root`, and `python_path` outside `[drama_3]` and `[yue_2]` | Remove it. `python_path` under `[yue_2]` stops the start with its own message. |

A workspace shows its model selector only when more than one model is offered.
Selecting a model does not load it. Paths relative to the configuration file resolve from that file.

The shipped `studio.toml` sets no `child_script`: each voice child runs the script next to
the code that launches it. A relative `child_script` resolves from the configuration file, so
a server that reads another checkout's configuration would run that checkout's script. If an
older copied configuration sets `child_script`, remove the override to use the built-in
default. Custom scripts outside the checkout keep their configured paths.

## LoRAs

A built-in model can offer your own LoRA files. Add one `[[<backend>.loras]]` table for
each file under the model's section. These models take them:

| Section | Engine | Modes |
|---|---|---|
| `qwen_image_2_1`, `qwen_image_2_1_turbo`, `viggle_turbo` | mflux | Generate and Edit; `modes` limits a LoRA to some of them |
| `ltx_2_5` | ltx-2-mlx | Generate and Edit, but not with an audio track |
| `ltx_2_3` | ltx-2-mlx | Generate, but not with an audio track |
| An LTX pack plugin | ltx-2-mlx | As its family, `ltx_2_5` or `ltx_2_3` |
| A Qwen checkpoint plugin | mflux | Generate and Edit; `modes` limits a LoRA to some of them |
| `flux_3_klein` | mflux, in its own script environment | Generate and Edit; `modes` limits a LoRA to some of them |
| `minimax_h3`, the [MiniMax H3](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md#loras) | Phosphene's staged H3 runner | Generate and Edit, but not beside a drive track, a reference track or a sound in `references`. Extend and Video to audio take none. The memory gate takes one LoRA per clip; `modes` limits a LoRA to some modes |
| `minimax_h3` on CUDA, for [Base and Flash](../../studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md#loras) | diffusers, with each LoRA as a hook beside the NVFP4 weights | Generate and Edit, with or without an audio track. A LoRA runs only on the transformer its file targets, so one trained for text runs is refused beside a picture, a reference clip, a sound or an edit source. Extend and Video to audio take none |

`flux_2_klein`, `krea_2` and `minimax_h3_image` take no LoRAs, and a table under any of them stops the studio at start.

```toml
[qwen_image_2_1_turbo]
max_loras = 2

[[qwen_image_2_1_turbo.loras]]
id = "warm_film"
label = "Warm film"
path = "loras/warm-film.safetensors"
strength = 0.8
recommended = [0.6, 1.0]
trigger = "warm film"
modes = ["generate"]
```

| Key | Default | Meaning |
|---|---|---|
| `id` | Required | Lowercase letters, digits and underscores. A request names the LoRA by this id. |
| `label` | Required | The name the page shows. |
| `path` | Required | The weights file. A relative path resolves from the configuration file. |
| `strength` | 1.0 | The strength a request gets when it names the LoRA without one. The page starts every slider at 0. |
| `min_strength`, `max_strength`, `strength_step` | 0, 2, 0.05 | The range the slider offers and a request may send. It must reach 0 and go above it: 0 is off. |
| `recommended` | None | `[low, high]` inside that range, shown as a suggestion. |
| `trigger` | None | Words added after the prompt when the prompt does not hold them. |
| `hint` | None | One sentence under the slider. |
| `modes` | All | The mode ids the LoRA applies to. An LTX table refuses it. |
| `credit` | None | Video only: the line the page shows beside the LoRA and each clip it made. |
| `max_loras` | 1 | On the section: how many LoRAs one run takes. |

Put the tables of an LTX model under its own section, such as `[ltx_2_5]`. A table under
`[mlx_video]` stops the studio at start.

The studio does not check the files at start, so the stub runs without them. A run refuses
a missing file by the LoRA's id, and the server log names the path. It never downloads one.
The path stays on the server: the page, the API and the operation record name the LoRA by
its id, also when an engine error names the file.

A different set of picks rebuilds the image model before the run, so an image batch takes
one set for each mode. An LTX batch takes one set for all its clips. An LTX run attaches the
LoRAs unfused, because fusing them into the 8-bit pack loses most of a small update. A Video
Edit effect stays fused, because the mode applies to the effect's own adapter too, and its
recipe was measured fused.

`flux_3_klein` fuses its LoRAs into the model that each run loads. mflux adds the update to the
full-precision weights before it quantizes them, so the 8-bit model keeps all of it.

To keep private files out of this checkout, copy `studio.toml` to a folder of your own, add
the tables there, and start with `uv run studio --config <that file>`. The relative paths of
the other settings then resolve from that folder too, so make them absolute.

## Development checks

```sh
uv run pytest
uv run prek run --all-files
```

The CPU suite enforces 100% statement and branch coverage for `studio/`.
Tests marked `live` require installed weights and a free GPU.
Use a fresh `uv run studio --stub --all-backends --port 8895` server for browser checks under `tests/e2e/`.
The server reads the files of the new page on each request. It reads the old page once at startup, so restart the stub after a change there, and between suites.

## Music

`default_music_backend = "yue_2"` and `visible_music_backends` select the independent Music
catalog. Both shipped files offer `yue_2` and `ace_music_v1_flash` in that order.
`--all-backends` offers every built-in Music model this host can run. YuE2 uses native MLX
Q8 on Apple Silicon and CUDA bf16 on NVIDIA. YuE2 NVFP4 is no longer offered.
`[yue_2]` takes `model_dir`, a separate `vae_dir`, and `transcription_cache_dir` for the
pinned transcription weights and the instrumental helpers. The worker always runs as a
uv script with its own pinned environment, so `python_path` is rejected. `engine` may be
omitted or set to `mlx-q8`; legacy engine values are rejected. The default runtime environment and weight setup are in
[Music setup](../how-to/music.md).

`[ace_music_v1_flash]` takes `model_dir` (default
`~/.cache/open-imagine/ace-music-v1-flash`), `bits`, `lm_backend`,
`gpu_memory_utilization` and `sheetsage2_dir` (default
`~/.cache/open-imagine/ace-music-sheetsage2`). MLX takes `bits` 4 (default) or 8. CUDA takes
`bits` 4, 8 (default) or 16, `lm_backend` `vllm` (default) or `transformers` with
`bits = 16`, and `gpu_memory_utilization` between 0.05 and 0.95 (default 0.35). It is shown
in the shipped Music pickers; remove `ace_music_v1_flash` from `visible_music_backends` to
hide it. Its child runs a pinned uv script environment and uses the native ACE Music folder
layout under `model_dir`. Cover and Transcribe appear when `sheetsage2_dir` holds a ready
SheetSage2 folder. The ACE request also accepts `loop_depth` 1, 2 or 3 (default 2) and
`score_semitones` or `score_octaves` when `abc` is supplied. Time estimates use the M5 Pro
measurements for MLX 4-bit and the DGX Spark measurements for CUDA INT8 vLLM; the MLX
8-bit, CUDA INT4 and CUDA BF16 builds show no estimate. Loop depth 1, 3 and retakes also
run unmeasured. The memory check covers the measured MLX 4-bit and CUDA INT8 vLLM builds. See
[Music setup](../how-to/music.md#ace-music-v1-flash-mlx-and-cuda).
Startup loads no Music weights; generation uses installed local checkpoints only.
See [Music setup](../how-to/music.md) for the default download recipe and input controls.

## Memory policy

`[memory] policy` decides what happens when another model runs. `immediate`, the default,
frees the loaded model. `boundary` keeps loaded models and frees the oldest first, and only
when the next one would take the total past `boundary_percent` of physical memory. It needs
a declared `resident_gib` per backend, and a model without one is never kept. The NVIDIA
backends declare theirs, measured on the DGX Spark: Qwen Turbo 34, MiniMax H3-Image 55,
LTX-2.5 78.6, base MiniMax H3 62.3, H3 Flash 43.8, Drama-3 45.2, AuK base 29.4, AuK Flash 30.3, YuE2 12.8. Qwen Turbo is measured at its shipped
bf16 build and needs 36 at nvfp4. H3-Image's figure is for its fp8 default; its nvfp4 path
peaks near 105 GiB and should not share the pool.

Under `boundary`, a prompt rewriter that declares its own figure stays loaded between Rewrite
presses, beside the image model. Qwen Turbo's rewriter declares 22, its load included. It is
the first model freed when a run needs room. A rewrite never frees a model to make room for
itself. When the rewriter fits neither the boundary nor the memory free on the machine, less an
8 GiB reserve, the rewrite is refused with a 503 and frees nothing. A rewriter with no measured figure frees the loaded models first, as before. Under `immediate`, a rewrite
frees the loaded models first and frees its rewriter when it ends, as before.

The Settings menu's Generation section applies to every workspace and API caller.
“Check memory before generation” is off by default. When off, Studio skips the
free-memory check, including checks against known estimates. It still refuses a request that
the calibrated machine can never hold.
Turn it on to check a measured setup against the available memory.
A setup with no measurement runs unchecked, and the run's Details sheet says so.
When enabled, admission checks the model peak plus the operating system reserve.
When the model is loaded already, the check subtracts its declared credit, a measured lower
bound on what it holds, from the peak. A model that declares no credit is charged in full,
even when it is loaded. A loaded model that the run frees before it loads counts as free
memory too.
The current measurements apply to an Apple M5 Pro with 64 GiB and a DGX Spark with 121.7 GiB.
Another host has no calibrated estimate, because a wrong figure is worse than none. A smaller
output does not create an estimate for an unmeasured workflow.

Changes take effect on the next admission check and do not stop a running operation.
Saved preferences take precedence over `require_memory_estimate` in TOML; remove
the preferences file to return to the configured default.

## Phone connection

1. Connect the computer and phone to the same local network.
2. On the computer, open Studio at its loopback address. Open **Settings → Phone → Manage phone access → Pair a phone**.
3. Scan the code in the Open Imagine phone app within two minutes.
4. Compare the fingerprint shown on both screens. Select **Allow this phone** on the computer.

Approval saves the phone's public key and starts phone access. The phone collects its
connection details over the pinned pairing connection. The temporary listener serves only
pairing requests. Stop phone access before pairing a second phone.

**Stop phone access** disconnects phones. Starting access again keeps their pairing.
Use `--connect` or set `[connect].enabled = true` to start phone access with the studio.
With no phone paired yet, the studio starts without the listener and prints where to pair one.
Approving the first phone starts the listener.
Pass `--connect=off` to disable phone access and pairing for the entire run.

Studio stores each approved public key as an empty file in `<identity_path>.phones`.
The directory belongs to the current user and has mode `0700`. The phone's name and pairing
time are in `<identity_path>.phones.json`, mode `0600`. The key files alone decide who may
connect, so a lost or damaged name file only loses the names.

To remove a phone, open **Settings → Phone → Manage phone access** on the computer and
select **Remove** next to it. Running phone access restarts without that key, so the phone
is cut off at once. A key listed in `[connect].allow` is removed in `studio.toml`, followed
by a restart.

A phone reaches the studio on its own loopback listener, `[connect].phone_port`. That
listener refuses every `/connect` route, so a paired phone cannot stop phone access, make a
new code or read the pairing code.

`pairing.log`, next to the identity, has one line for each pairing request, approval,
denial, removal and new code. A line names the phone by its name and fingerprint only.
It never holds a key, a ticket, a token or a pin.

**New code** rotates the studio address. Each enrolled phone must scan the new code.
The listener still checks its device public key. Studio stores its identity with mode `0600`.

A custom transport binary must support device authorization. The studio reports
an error when the listener cannot start.
