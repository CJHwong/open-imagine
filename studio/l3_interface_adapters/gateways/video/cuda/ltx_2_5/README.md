# LTX-2.5 CUDA gateway

## Why it looks like this

The gateway uses the pinned pipeline's MP4 exporter. It preserves the exporter's codec settings and passes the original audio tensor unchanged.

For normalized video, it converts one frame at a time. This avoids the exporter's complete-clip temporary arrays. It preserves the same multiplication, rounding, and integer conversion.

For other values, it passes the original array to the exporter. This preserves its warnings and error behavior.

## Edit

The effects use pinned official IC-LoRAs and `LTX2InContextPipeline`. The editor shares
the resident generator's components. It unloads the adapter after each request, including failures.
The editor comes from the pipeline constructor, not `from_pipe`. `from_pipe` always casts the
new pipeline. A BF16 cast turned the text encoder's float32 rotary buffers into BF16, so a later
Generate with the same seed drew different pixels.
The reference uses source timestamps at the output frame rate and stays in memory.
The reference keeps a prefix of 1 + 8k frames. A short reference does not shorten the output.

Layout uses a look image before frame zero, the trained latent upsampler, and three refinement
steps. It retains the source clip and the effect adapter in both stages. Upscale 2x uses a
reference at half the output size. Custom remains unavailable: repaint and snow prompts did not
change their test clips.

On 2026-12-02, isolated Studio API runs on a DGX Spark measured the system memory below its
available-memory baseline. Times include the cold model load. Each output ran at 24 fps.

| Effect | Output | Time (s) | Peak (GiB) | Visible result |
|---|---|---:|---:|---|
| Day to night | 768 x 448 x 97 | 110.60 to 125.69 | 87.73 | Night lighting, same car and motion |
| Water simulation | 1280 x 704 x 97 | 236.30 | 91.37 | Water, reflections and splashes |
| Clean plate | 1024 x 576 x 49 | 99.36 to 125.63 | 87.21 | Removed moving passengers, kept a parked motorcycle |
| Deblur | 960 x 544 x 121 | 164.74 | 92.07 | Sharper cup, spoon and wood grain |
| Decompression | 960 x 544 x 121 | 165.97 | 90.90 | Removed blocks, changed some fine detail |
| Restore | 960 x 544 x 97 | 156.80 | 91.83 | Removed scratches and flicker, guessed color |
| Upscale 2x | 768 x 768 x 49 | 89.24 | 84.60 | Doubled dimensions, added detail |
| Layout to Render | 1920 x 1088 x 65 | 300.74 | 97.92 | Added the look to moving clay geometry |

Memory admission uses a separate bound for each measured effect and output geometry. Other
geometries remain unmeasured. A Generate after Day to night used the same child and returned daylight.

## Audio track

A supplied track is audio conditioning, not generated sound. The child encodes it to the
audio VAE's latent space and passes it to `LTX2DFRPipeline` as `audio_latents` with
`freeze_audio`, so the audio stream stays clean while the video branch cross-attends to it.
With sound enabled, the child resamples the supplied track to the output rate and trims it to
the clip. The exporter encodes that track as AAC in the MP4.

The mel front end is the official `ltx_core.model.audio_vae.AudioProcessor`: torchaudio
`MelSpectrogram` at the VAE's own settings (16 kHz, n_fft 1024, hop 160, 64 slaney bins,
power 1.0), then `log(clamp(mel, 1e-5))`, then a permute to `[batch, channels, time,
bins]`. The vocoder's own mel runs at hop 80 for bandwidth extension and is not this front
end; using it puts the conditioning at the wrong frame rate.
The centered transform needs at least 513 samples per channel after resampling to 16 kHz.
This is about 32.1 ms of audio.

Measured on the DGX Spark on 2026-11-30, seed 7250, a 1280 x 704, 121-frame clip with a
keyframe and 5.04 s of speech: 147.7 s for the distilled eight-step run, load excluded. The
supplied track returns at envelope correlation 0.901 at zero offset. With the same seed,
keyframe and prompt but no track, the mouth holds one expression through the line; with the
track it opens and closes with the speech and closes at the pause onset.

The child compiles the transformer's repeated block once it is on the GPU
(`compile_repeated_blocks`, static shapes). Each new size or frame count compiles again on its
first run, and later runs at that shape reuse it.

## Speed experiments, 2026-11-19

All on a DGX Spark through the Studio operations API, seed 7, BF16, 24 fps, without prompt
enhancement unless the row says so.

| Request | Eager | Compiled |
|---|---:|---:|
| 768 × 768, 97 frames, warm | 70.8 s | 53.0 s |
| 768 × 768, 97 frames, first run (load included) | 119.6 s | 111.3 s |
| 1280 × 704, 97 frames, first run at that size | 110.0 s | 89.7 s |
| 384 × 384, 25 frames, first run at that size | 7.6 s | 12.1 s |
| 384 × 384, 25 frames, repeat | 7.55 s | 6.57 s |

The compile wins from the second run at a shape, and on the first run of any clip long
enough to hide the compile. A short first clip pays about 5 s for it. The compiled frames
match the eager ones in scene and quality: the mean absolute pixel difference was 4.8 and 6.3
of 255 at 1 s and 3 s. A compiled child also ran two keyframes (53.4 s), a run with prompt
enhancement, and a cancel, which stopped the run at step 3. A cancel stops the child, so the
compiled block goes with it: the next run, 384 × 384 at 25 frames, took 56.3 s with the reload
and the compile.

These did not win, and are not used. They were measured on the child directly, not through the API:

- fp8 and NVFP4 transformer weights. At 768 × 768 and 97 frames BF16 took 70.8 s, NVFP4
  W4A4 70.9 s, and fp8 W8A8 108.5 s, because quantizing each activation cost more than the
  narrower multiply saved. The transformer is compute-bound here, so narrower weights save
  memory (NVFP4 peaked 25 GiB lower) and no time.
- Attention backends. The transformer's 60.4 s became 61.2 s on cuDNN and 69.5 s on the
  memory-efficient kernel.

## Prompt enhancer, 2026-11-20

The checkpoint's enhancer is `google/gemma-4-E2B-it`, the `prompt_enhancer` component, 9.5 GiB in bf16. It stays resident in the video child, so Rewrite is a request to that child and loads no second model. Its chat template keeps thinking off, and the raw answer starts with the prompt.

The decode was measured alone on a DGX Spark, with the pipeline's own instructions, padding and greedy settings, on three prompts after a warm-up:

| Enhancer | Tokens/s | Memory | First call |
|---|---:|---:|---:|
| bf16, eager | 27.7 | 9.52 GiB | |
| NVFP4 W4A4, eager | 23.8 | 7.03 GiB | |
| bf16, static cache | 33.7 | 9.65 GiB | 40.7 s |
| NVFP4 W4A4, static cache | 60.0 | 7.14 GiB | 27.9 s |

The child takes the last row. NVFP4 alone is slower, because each step quantizes its activations; the static cache lets the decode step compile, and the narrower multiply then wins. The NVFP4 rewrites kept every element of each prompt and ran a little shorter, 117 to 168 tokens against 141 to 207. The first call pays the compile once per child.

Through the Studio API, at 384 × 384 and 25 frames:

| Request | Time |
|---|---:|
| First rewrite, the video model loading with it | 56.2 s |
| Later rewrites | 2.5 to 3.0 s |
| Clip of a prompt the enhancer wrote, so the pass is skipped | 6.5 s |
| Clip of a raw prompt, enhanced inside the call | 9.1 s |

One child served every request: a rewrite claims the video model and frees nothing.

## Stage experiment, 2026-11-15

The experiment uses the Studio operations API on a DGX Spark. It uses `diffusers==0.43.0`, BF16 weights, seed 7, 97 frames, and 24 frames per second. Prompt enhancement and audio remain enabled.

The public prompt is: "A red toy train moves across a wooden table. Fixed camera, warm daylight."

Each size runs twice in one resident child. The first request loads the model in 36.00 seconds, excluding Python and dependency imports.

| Measured stage | 768 × 768, second request | 1280 × 704, second request |
|---|---:|---:|
| Prompt enhancement | 5.168 s | 4.942 s |
| Text encoding | 0.639 s | 0.625 s |
| Conditioning | 1.122 s | 1.109 s |
| Denoising | 60.148 s | 94.476 s |
| Video decoding | 3.031 s | 4.579 s |
| Video postprocessing | 2.721 s | 5.065 s |
| Audio decoding | 0.013 s | 0.010 s |
| Vocoder | 0.177 s | 0.233 s |
| Original MP4 encoding | 2.131 s | 8.500 s |
| Child JSON output | 0.006 s | 0.007 s |
| Peak Torch allocation | 80.86 GiB | 83.82 GiB |
| Encoded MP4 size | 832,908 bytes | 1,080,914 bytes |

Stage boundaries synchronize the GPU. Nested stages can overlap in the measurements. Do not add these rows or treat them as normal request latency.

The experiment also writes public frame fixtures after encoding. Those writes take 2.73 and 4.23 seconds in the second requests. They are separate from the encoding stage and do not occur in the product.

The child output timing includes JSON serialization and its stdout write. It excludes parent decoding, HTTP delivery, and download.

Both requests at each size produce identical MP4 bytes. Source digests match before and after all four requests. This small diagnostic sample identifies costs; it does not establish a general speed improvement.

## Encoding experiment, 2026-11-15

The CPU comparison uses public frame fixtures from the first request at each size. Each fixture contains 97 normalized `float32` frames. The value range is [0, 1]. Both paths produce the same rounded `uint8` values in [0, 255].

Each encoding starts a separate Python process. Each size has three repetitions per path, with the order alternating between repetitions. The GPU remains idle during the comparison.

The timer starts after imports and fixture loading. It includes the iterator's complete-array range check, MP4 encoding, and reading the encoded bytes. Peak resident memory covers the complete process, including imports and loaded fixtures.

| Fixture | Original median | Iterator median | Original peak memory | Iterator peak memory |
|---|---:|---:|---:|---:|
| 768 × 768 | 1.332 s | 1.116 s | 2.810 GiB | 1.503 GiB |
| 1280 × 704 | 3.952 s | 1.347 s | 3.876 GiB | 1.902 GiB |

The table reports median encoding time and maximum peak resident memory across three repetitions. It does not measure complete Studio request latency.

For each fixture, all six MP4 outputs match byte for byte. Decoded video frames and audio samples also match exactly. Fixture and source hashes match before and after all 12 encodings. The iterator retains the pinned exporter's codec settings.

The saved audio fixtures use `float32`, with 192,480 stereo samples at 48,000 Hz. The profiler converts the original audio tensor to `float32` before saving it. This can change the exporter's integer conversion, which uses the input tensor's dtype.

Both CPU paths use the same saved audio. Their decoded video matches the original Studio clips, but their decoded audio differs. This comparison proves parity between the two CPU paths. The production change passes the original audio tensor unchanged.

## Product validation

Two uninstrumented Studio operations repeat the public fixture at both sizes. Each MP4 matches the original Studio output byte for byte, including audio. These checks establish output parity, without a complete-request speed claim.

The final helper also passes empty arrays unchanged to the exporter. The existing CUDA live test passes with the final source. It generates a 384 × 384 clip with 25 frames. Source digests match before and after that test.

An independent review checks the implementation and measurements. In an isolated copy, restoring complete-clip conversion makes both allocation tests fail. The restored implementation passes all 27 focused tests.
