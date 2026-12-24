# Gemma 4 E4B on the CUDA Prompt Assistant

This page records an open check. Delete it when the live run is done and its result stands in
[Prompt Assistant](prompt-assistant.md).

Status: provider and unit tests are implemented. The live run is not done. The Spark GPU was
busy, so no model was loaded.

## What was built

- `studio/l3_interface_adapters/gateways/language/cuda/gemma_4_e4b.py` adds the built-in
  `gemma_4_e4b` CUDA provider. It loads `google/gemma-4-E4B-it` in bf16 through transformers
  5.24.1 on CUDA, in the existing pinned PEP 723 child.
- `language_cuda_child.py` gains `--thoughts`: the chat template takes `enable_thinking=False`,
  and a `<|channel>` to `<channel|>` thought block is removed from the answer.
- The registry lists the CUDA provider, so `visible_language_models = ["gemma_4_e4b"]` offers it
  on a Linux host. The API and the page are unchanged.

## Weights

| Item | Value |
| --- | --- |
| Repository | `google/gemma-4-E4B-it` |
| Revision | `4ecc2ba63bcac23ba4a767fc87025b1450f84c9c` |
| License | Apache-2.0 |
| Precision | bf16 |
| Weight total | 15,992,595,884 bytes, 14.89 GiB (one safetensors file, no index) |
| Credit | `RESIDENT_CREDIT_GIB = 14.9`, the weight total only |
| Budget | `RESIDENT_GIB = 20.0`, an allowance, not a measured idle peak |

The download runs on the Spark with the stored token disabled:

```sh
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 ~/open-imagine-cuda-final/.venv/bin/python -I ~/round4/fetch_gemma4_e4b.py
```

`fetch_gemma4_e4b.py` only calls `snapshot_download(repo_id="google/gemma-4-E4B-it")`. It
imports no torch and loads no model. The same files arrive through the studio's prepare path,
`uv run studio --config studio.cuda.toml --prepare`, once the new provider is in the tree.

### File list and hashes

The Hub's file list, with the SHA-256 of each file in the Spark cache. The eight small files
are complete. The weight file was still downloading, so its SHA-256 is the Hub's LFS value;
the local file must be checked against it once the download finishes.

| File | Bytes | SHA-256 |
| --- | --- | --- |
| `.gitattributes` | 1,570 | `34448b82c17d60fec9b65b1f093c115ddbaadc04beb1b0140b6bfed2e012a930` |
| `README.md` | 27,956 | `b21e4f69614ccd77baa2f3797d05311040dee07b989cb9f0d25111aa4b605b2c` |
| `chat_template.jinja` | 18,569 | `0a2c8073c878ab1da004bee933a998606537bbb62016310352c7285c3f01c5b5` |
| `config.json` | 5,145 | `33b10c02df3c2e8536cf323d29d53262aaa2f4d11dbe19bc729373fbe90295d4` |
| `generation_config.json` | 208 | `d4226bbe3117d2d253ba4609720ba82c6c4ce4627a9a6ae05387c78983ac03de` |
| `model.safetensors` | 15,992,595,884 | `cfbd3d2f1cd71bd471c37fe2bf8546d5028d41e5736f64e1ca6c6b8893125503` (Hub LFS value) |
| `processor_config.json` | 1,689 | `32bdf45d2ad4cc29a0822ddd157a182de76644f0419a6228d151495256e9813c` |
| `tokenizer.json` | 32,156,428 | `91d9cf86906f78e197021fda88214d448e5c120665d0243a8e776e046986c6bc` |
| `tokenizer_config.json` | 3,082 | `9f4fec4b1dc6ecddf8f4a92e9caea5971c0e67d81309f3f9066a2bee8c362633` |

Download state at the last check (2026-12-14 21:34 Spark time): 12,091,161,454 of
15,992,595,884 bytes. The fetch process (pid 1471953) was still running but had stopped
writing at 21:30:53. Resume the same command after the process ends or is stopped, then check
the weight file's SHA-256 against the Hub value above. The studio prepare path uses the same
`snapshot_download` call.

## The live run

Run it only when the Spark GPU is free and no other model is loaded. One GPU job at a time.

```sh
cd /home/kalahi/<worktree>
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 uv run pytest -m live -s \
  tests/l3_interface_adapters/gateways/language/cuda/test_live_gemma_4.py
```

Expected checks:

1. The prepare child builds the pinned environment, loads the bf16 weights, prints `ready`, then
   frees them. The first request reloads them.
2. The first text request reports `cached_prompt_tokens == 0`.
3. The second text request with the same guide reports `cached_prompt_tokens > 0`.
4. Neither answer holds `<|channel>` or `<channel|>`, and neither is truncated.
5. The picture request on `docs/images/edit.jpg` names the elevator and the beach.

The test skips on a host without `nvidia-smi`.

## Remaining unverified

- No live text or picture answer exists yet on CUDA. The model's quality, speed and idle memory
  on the Spark are unmeasured.
- A thought block after the answer is removed from the text, as on MLX. Unlike the MLX gateway,
  the CUDA child does not stop the generation early, so such a block still costs decode time.
- The prefix-cache reuse is unit-tested only. The live test's check `cached_prompt_tokens > 0`
  is the proof, and Gemma 4's hybrid sliding cache is the risk.
- The 20.0 GiB budget is an allowance. Replace it with a measured idle figure after the live run.
- The 26B-A4B pack is not downloaded. It is the next step, after E4B works.
