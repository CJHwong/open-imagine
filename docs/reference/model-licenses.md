# Model licenses


The weights keep their own licenses. Qwen-Image-2.1 is under the Qwen Research License, which allows research use only, and Viggle's adapter for it is under the same license. FLUX.2 klein-base-9B is under the FLUX Non-Commercial License. Check them before you use any output commercially.

The page shows a short form of every license under Settings, Licenses. That list and the credit
beside Make come from one file, `studio/l4_frameworks_and_drivers/web/app/licenses.js`. A new model
needs an entry there. This page holds the details.

| Model | Credit it asks for | Where |
|---|---|---|
| ACE Music v1 Flash | [ACE Music](https://acemusic.ai) | Beside Make for songs, under Licenses, and in the README |
| Drama-3 | [Built with Fish Audio](https://fish.audio) | Under Licenses, and in the README |
| MiniMax H3 and H3 Flash | Powered by MiniMax H3 (encouraged) | Under Licenses |
| MiniMax H3-Image | Powered by MiniMax-H3-Image (encouraged) | Under Licenses |

AuK's own code, diffusion weights, and audio decoder use the [MIT license](https://github.com/Tencent-Hunyuan/AuK/blob/main/LICENSE).
The bundled Thinker derives from Qwen2.5-Omni-3B and carries the Qwen Research license.
The [distributed weight card](https://huggingface.co/smcleod/AuK-MLX-8bit) declares the combined license as `mit-plus-qwen-research`.
The complete Voice stack therefore retains that research license restriction. Do not treat it as entirely MIT-licensed.
The CUDA build loads `tencent/AuK-Flash` and `Qwen/Qwen2.5-Omni-3B` directly, so the same Qwen
Research restriction applies to its stack.

Drama-3 weights use the [Fish Audio Community License 1.0](https://huggingface.co/mlx-community/fish-audio-drama-3-8bit/blob/fedc7cc92bab5a180709cbaae6208d10b390bb97/LICENSE). Its community commercial eligibility and hosted-service terms differ from the MLX Audio code license.


LTX-2.5 and its Layout to Render adapter carry the
[LTX-2.x Community License](https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render#license).
The third-party MLX port's code license does not replace the model-weight terms.

Krea 2 Turbo weights carry the [Krea 2 Community License](https://cdn.jsdelivr.net/gh/krea-ai/krea-2@db3984fbc6e13b34c0064990fc2d95ac64d00058/assets/hf_samples/LICENSE.pdf).
The eight-bit mflux copy keeps those terms.

FLUX3 Image Klein weights carry the [FLUX Kommunity License](https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/337337621b8526e120f2275d250242f4a6bedd75/LICENSE.md).
The Restore photo LoRA for FLUX3 carries the same
[FLUX Kommunity License](https://huggingface.co/ausboss/FLUX-3-Image-Klein-Restore-LoRA/blob/be1d0a1c5edf6655d0c370d531a8157815bb5469/LICENSE.md),
with no terms of its own. Black Forest Labs did not make it.

MiniMax H3-Image weights carry the [MiniMax-H3-Image Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/492fd8c4eca666f1085f57e30738c1e0d86b3439/LICENSE).
It does not permit use in the United States, the European Union, the United Kingdom or South Korea.
A hosted service, or annual revenue above 1 million USD, needs written permission from MiniMax.
The eight-bit Comfy-Org copy keeps those terms. The h3-image-mlx engine code is Apache-2.0, and its license does not replace the weight terms.

MiniMax H3 weights use the [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/42ed227ee7df40d41602854ae760620d6eb651fe/LICENSE).
Its applicable territory excludes the EU, UK, South Korea and US. The built-in integration's MIT
license and the runner's Apache-2.0 license do not replace the model terms.
HyperFlow H3 Flash weights are a derivative of H3 and carry the same model terms.
Section V.4 of the H3 and the H3-Image license also forbids the display of outputs outside the
applicable territory. This repository is public, so the excluded countries can see it. By the
owner's decision on 2026-12-24, three H3 Flash clips ship as examples on the page: `boat.mp4`,
`noodles.mp4` and `potter.mp4`. Do not add another clip or picture that either model made without
a new decision.

## ACE Music v1 Flash

The ACE Music engine code is Apache-2.0. Its weights use the
[ACE Music v1 Flash Community License Agreement](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE).
Commercial use is permitted with conditions. Annual revenue above USD 500,000 must be
reported within 30 days, and a separate written license is needed after 90 days. Offering
the model as a service whose main purpose is generating music or audio needs a separate
written license at any revenue level.

Any product made available to others must show "ACE Music" linked to `https://acemusic.ai`
in the interface where users create or play music, or in a persistent header, footer or
sidebar, and on the main project page. Redistribution of the weights or a containing product
needs the license text, a NOTICE file and notices for modified files. Outputs may not train
or improve other AI models. The Acceptable Use Policy applies. The language model base
derives from Qwen3.5-2B-Base under Apache-2.0. TimeDomain claims no rights in outputs.
The optional SheetSage2 and MERT-v2-FullSong transcription weights use CC BY-NC 4.0, the
same terms noted for YuE2 transcription below.

Studio bundles `studio/l1_entities/ace_examples.json` from the
pinned `acemusic` 0.3.2 package at commit `9ceb015365da1b90dbeaab9e64f8e75ca6db1e83`.
That library and the transpose and vocal-octave score tools ported from
`acemusic.cover.transpose` are Apache-2.0. The mashup combiner is a Studio addition.

## Prompt Assistant language models

Qwen3-4B-Instruct-2507 weights carry the [Apache-2.0 license](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/blob/main/LICENSE).
The studio loads the four-bit MLX conversion at `mlx-community/Qwen3-4B-Instruct-2507-4bit`, or
the bf16 release at `Qwen/Qwen3-4B-Instruct-2507` on CUDA. Both keep the same terms.

Gemma 3 weights carry the [Gemma Terms of Use](https://ai.google.dev/gemma/terms), not an
open-source license. Use and redistribution follow those terms, including the prohibited-use
policy and the commercial restrictions. The studio loads the four-bit MLX conversion at
`mlx-community/gemma-3-12b-it-4bit`, or the bf16 release at `google/gemma-3-12b-it` on CUDA.
Both keep the same terms. The CUDA repository is gated, so its prepare needs an accepted
license and a valid Hugging Face token. The studio's MIT license does not replace the model
terms.

Gemma 4 E4B IT and Gemma 4 26B-A4B IT weights carry the Apache-2.0 license, with Google's
[Gemma 4 license notes](https://ai.google.dev/gemma/docs/gemma_4_license). The studio loads the
four-bit MLX conversions at `mlx-community/gemma-4-e4b-it-4bit` and
`mlx-community/gemma-4-26b-a4b-it-4bit`.

Qwen3 4B and Gemma 3 12B run on MLX and on CUDA; the Gemma 4 models run on MLX. The Prompt
Assistant is an opt-in proof of concept, and the studio loads no language model until
`uv run studio --prepare` fetches one.

## YuE2

YuE2 code is Apache-2.0. Its model weights use CC BY-NC 4.0 plus additional permission
for individual creators to monetize generated outputs. Company commercial use requires
separate licensing. Weight redistribution has its own attribution requirements.
[Upstream model terms](https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE).


SheetSage2 and MERT2 transcription weights separately use CC BY-NC 4.0. Their pinned
licenses do not include YuE2’s additional individual-creator permission. The setup utility
retains these licenses alongside the checkpoints:
[SheetSage2 license](https://huggingface.co/m-a-p/SheetSage2/blob/eab522a8168e8b8b8c4856bf8609cd86198f01fe/LICENSE),
[MERT2 license](https://huggingface.co/m-a-p/MERT-v2-FullSong/blob/d8ba1c745e733b3908ce6ad16ebeb17ac7600a42/LICENSE).
