# Prompt Assistant (POC)

Status: proof of concept. It is not production ready. The section [What is proven](#what-is-proven)
separates what is built, what a real-model run verified, and what is not verified.

The Prompt Assistant writes a prompt for a generation model with a separate language model. It
has two operations:

- **Enhance** writes a prompt from a loose request, the pictures that come with it, and the
  target model's official prompting guide.
- **Refine** changes an existing prompt as an instruction says. Every part that the instruction
  does not name stays word for word.

## Three concepts, kept apart

| Concept | What it is | Where it lives |
|---|---|---|
| Inference model | The language model that writes the prompt | `gateways/language/`, a `LanguageModelGateway` |
| Target model | The generation model that reads the prompt, such as `minimax_h3` | The request's `target_model` |
| Prompt Profile | The target model's official prompting guide, with its references | `gateways/prompt_profiles/`, a `PromptProfileGateway` |

A profile names target models and no language model. A language model knows no profile. The use
case joins them for one request. When you change the inference model, the target's rules stay
as they are.

## Architecture decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Reuse the model plugin system. A new entry point group `open_imagine.models.language` holds the existing `GatewayModelRegistration` with a new `LanguageCapabilities` record. | Discovery, lazy import, ID uniqueness, validation, stub mode and `ModelFactoryContext` already exist. A second plugin system would duplicate all of them. | `GatewayModelRegistration` now accepts four capability types. A language registration must leave `rewriter` unset. |
| Add `MlxLanguageCheckpointRegistration`, a data-only record, beside `QwenCheckpointRegistration` and `LtxCheckpointRegistration`. | Most new language models need no new engine code: a repo that mlx-vlm loads and a declaration of what the model reads. A plugin package of a few lines adds one. | The record trusts its `images` flag. The host checks at load that a model declaring images has a vision tower. |
| One runtime, mlx-vlm 0.7.3, for both execution paths. | The studio already depends on it (the Qwen rewriters). It loads native multimodal models (Gemma 3) and text-only models (Qwen3) through one `load` call, in process, on the GPU thread. | No mlx-lm, so no dependency change. A model that mlx-vlm cannot load needs a `GatewayModelRegistration` with its own runtime. |
| A language model is one more model in the shared memory slot. | The GPU is shared. A request claims the slot through the same residency as a run, so it frees the image or video engine when needed, and a later run frees it. | Under the default `immediate` policy, an Enhance after an image run reloads the language model, and the next image run reloads its engine. |
| The model stays resident after a request (`stays_resident=True`). | The load is the largest cost of a cold request. A second request is a warm start. | It holds 2 to 8 GiB until another model claims the slot. |
| Keep a prefix KV cache (mlx-vlm `PromptCacheState`) and put the guide first in the system text. | The guide is 4,000 to 6,000 tokens and the same for every request of one mode. A warm request reads only its new tokens. | mlx-vlm reuses the cache only when the new suffix is text. A request with pictures reads the whole prompt. A model whose attention window wraps cannot trim back (see measurements). |
| Each profile mode reads `SKILL.md` and the one reference that the skill's own workflow names for that mode. | It follows the skill: base modes read `base-en.txt`, Ref2VA reads `ref-en.txt`. Both references for every request would add about 6,000 tokens of rules for another mode. | A future skill revision that changes its workflow needs a new mode table. |
| Fetch the official skill at a pinned revision and check each file's SHA-256. Do not copy it into this repository. | The skill is under the MiniMax H3 Community License. This repository is MIT and public. Pinning by digest makes the guide reproducible. | The first request on a new machine needs network access to `raw.githubusercontent.com`. |
| Synchronous HTTP routes, no operation record. | A prompt takes seconds. The caller waits for the text. | No queue, no cancel route, no progress poll in this POC. |
| Refuse unsupported input before the lock. | An unknown model, an operation the model does not serve, pictures for a text-only model, a mode that takes no pictures: each costs nothing and frees no other model. | None. |

## Plugin contract

Entry point group: `open_imagine.models.language`. The name of the entry point is the model ID.
Two records are accepted.

### `MlxLanguageCheckpointRegistration` (data only, runs on the host's mlx-vlm)

```python
from studio.plugins.language import MlxLanguageCheckpointRegistration

plugin = MlxLanguageCheckpointRegistration(
    backend_id="acme_writer",
    name="Acme Writer",
    repo="mlx-community/Qwen3-4B-Instruct-2507-4bit",
    images=False,
    max_output_tokens=1536,
    sampling=(("temperature", 0.7), ("top_p", 0.8), ("top_k", 20)),
)
```

| Field | Contract |
|---|---|
| `backend_id` | Equals the entry point name. Unique across every workspace. |
| `name`, `description` | What the API lists. |
| `repo` | A Hugging Face repo or a local folder that mlx-vlm 0.7.3 loads. The plugin's section can override it with `repo`. |
| `images`, `max_images` | `images=True` only for a model with its own vision tower. `max_images > 0` exactly when `images` is true. |
| `context_tokens`, `max_output_tokens` | The context budget and the answer budget. The section can lower the answer with `max_tokens`. |
| `resident_gib` | The idle footprint, for the `boundary` memory policy. Unset: the model is never kept beside others. |
| `sampling` | mlx-vlm sampler arguments as `(name, value)` pairs. |
| `api_version` | `1`. |

### `GatewayModelRegistration` with `LanguageCapabilities` (own runtime)

`create(context)` returns a `LanguageModelGateway`:

| Method | Contract |
|---|---|
| `capabilities()` | The declared `LanguageCapabilities`, unchanged. |
| `is_loaded()` | True when the weights are resident. |
| `load()`, `release()`, `prepare()` | The `ModelLifecycleGateway` contract: idempotent, cheap to construct, loads nothing until asked. |
| `generate(system, user, images, max_tokens, should_stop)` | Returns a `LanguageReply` with the text and the token and time counts. Reads `should_stop` between tokens. |

`LanguageCapabilities` declares the model identity (`backend_id`, `name`), the supported
operations (`enhance`, `refine`), the input modalities (`text`, `image`) and `max_images`, the
runtime limits (`context_tokens`, `max_output_tokens`), and the lifecycle (`engine`,
`resident_gib`, `stays_resident`). `rewriter` must stay unset and `loras` false.

### Configuration

```toml
default_language_model = "qwen3_4b_instruct"
visible_language_models = ["qwen3_4b_instruct", "gemma_3_12b", "acme_writer"]

[gemma_3_12b]
repo = "mlx-community/gemma-3-12b-it-4bit"
max_tokens = 1536
```

A file without `visible_language_models` offers both built-ins. `--all-backends` offers every
installed language plugin too. An installed plugin is imported only when it is visible.

## API contract

| Route | Body | Answer |
|---|---|---|
| `GET /api/v1/prompts` | none | `selected`, `models[]` (id, inputs, max_images, operations, loaded, ...), `profiles[]` (id, target_models, source, modes[]) |
| `POST /api/v1/prompts/model` | `{"model": id}` | The same document, with the new selection. The previous model is freed. |
| `POST /api/v1/prompts/enhance` | `prompt`, `target_model`, optional `target_mode`, `images[]`, `model`, `duration_seconds` | `prompt`, `model`, `profile`, `target_mode`, `cold_start`, `timings`, `tokens`, `peak_memory_gib` |
| `POST /api/v1/prompts/refine` | as Enhance, plus the required `instruction`; `prompt` is the existing prompt | as Enhance |

`images` is an array of base64 strings or data URLs, labelled `<Picture 1>`, `<Picture 2>` in
order. Without `target_mode`, the profile picks `default_mode` (`t2va`), or `image_mode`
(`ref2va`) when pictures come with the request.

A text-only model gets no pictures, in any mode. It still reads the guide of the mode that the
request names, so a Ref2VA prompt keeps its subject definitions. The request text tells the
model that the pictures are not attached, and to keep their labels and subject descriptions.

| Status | When |
|---|---|
| 400 | An unknown field, model, target or mode; an empty prompt; Refine without an instruction; **pictures for a text-only model** (the message names the models that read pictures); pictures in a mode that takes none; too many pictures; too few pictures for a model that reads them; an `X-Studio-Private-Key` header |
| 409 | Another run holds the GPU |
| 503 | The studio offers no language model; the guide is not on disk and cannot be fetched |

## Execution flow

```mermaid
sequenceDiagram
    participant C as Client
    participant H as HTTP route
    participant U as AssistPromptUseCase
    participant P as PromptProfileGateway
    participant R as Residency
    participant M as LanguageModelGateway (GPU thread)
    C->>H: POST /api/v1/prompts/enhance
    H->>U: PromptAssistRequest
    U->>U: check operation, model, modality, profile, mode (no lock, no load)
    U-->>H: 400 when refused
    U->>U: take the engine lock (409 when busy)
    U->>P: guide(profile, mode): SKILL.md + the mode's reference, digest-checked
    U->>R: claim(model): free the models it does not fit beside
    U->>M: load() when not resident (cold start)
    U->>M: generate(guide + rules, request, pictures)
    M-->>U: text, tokens, time to first token, decode time
    U-->>H: prompt, cold_start, timings
    H-->>C: 200
```

## Measured performance

Measured on 2026-12-11 by `tests/e2e/verify_prompts.py` and a repeat probe, against a studio on
its own port, with no other GPU job on the machine.

| Item | Value |
| --- | --- |
| Machine | Apple M5 Pro, 64 GB unified memory, macOS 26 |
| Runtime | mlx 0.32.2, mlx-vlm 0.7.3, in the studio process |
| Text-only model | `mlx-community/Qwen3-4B-Instruct-2507-4bit`, temperature 0.7, top_p 0.8, top_k 20 |
| Multimodal model | `mlx-community/gemma-3-12b-it-4bit`, temperature 1.0, top_p 0.95, top_k 64 |
| Profile | MiniMax H3 at `199b7d0e`, SKILL.md + one reference, about 4,300 tokens of system text |
| Request | H3 T2VA, 8 seconds, one-sentence request, answer of 300 to 580 tokens |

All figures are seconds, from the studio's own `timings`. "Load" is the weight load with the files
already in the OS page cache; a first load from disk after a reboot is not measured.

| Run | Load | Time to first token | Decode | Total | Prompt tokens (cached) | Peak GiB |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen, cold Enhance | 0.78 to 0.95 | 1.44 to 2.52 | 6.4 to 7.0 | 8.7 to 12.9 | 4,414 (0) | 3.43 |
| Qwen, warm Enhance, new request | 0 | 0.07 to 0.15 | 4.2 to 6.6 | 4.4 to 6.6 | 4,399 (4,379) | 2.86 |
| Qwen, warm Enhance, same request again | 0 | 1.42 | 5.4 to 7.5 | 6.8 to 8.9 | 4,414 (0) | 4.14 |
| Qwen, warm Refine | 0 | 0.30 | 6.9 to 7.3 | 7.2 to 7.6 | 4,917 (4,258) | 3.36 |
| Gemma, cold Enhance | 1.89 to 2.22 | 4.38 to 4.63 | 8.5 to 9.7 | 14.8 to 16.6 | 4,554 (0) | 8.98 |
| Gemma, warm Enhance | 0 | 4.29 | 8.9 | 13.2 | 4,539 (0) | 9.60 |
| Gemma, Ref2VA, 1 picture | 0 | 7.87 to 7.96 | 12.6 to 16.2 | 20.6 to 24.1 | 6,618 (0) | 9.14 |
| Gemma, I2VA, 1 picture | 0 | 5.81 to 5.88 | 5.8 to 8.6 | 11.7 to 14.4 | 4,818 (0) | 8.99 |
| Gemma, warm Refine | 0 | 4.58 to 4.80 | 8.6 to 9.8 | 13.2 to 14.6 | 4,822 (0) | 8.98 |

Ranges cover two full runs of the e2e script and two runs of the repeat probe.

- **Switch.** `POST /api/v1/prompts/model` takes 0.07 to 0.13 s. It frees the old model only. The
  next request pays the load of the new one (the "cold" rows).
- **Prefix cache.** On Qwen, a new request reuses about 4,380 of 4,400 prompt tokens, and the time
  to first token drops from 1.44 s to 0.07 s. Two cases get no reuse:
  - The same request again. mlx-vlm reuses a prefix only when it is shorter than the new input.
  - Every Gemma request. Gemma 3's sliding-window attention keeps a cache that mlx-vlm cannot trim,
    so Gemma always prefills the full guide, about 4.3 s.
- **Pictures.** One picture adds about 1.5 s (I2VA) to 3.6 s (Ref2VA, which also reads the longer
  `ref-en.txt`) to the time to first token. A request with pictures never uses the text cache.
- **Memory.** The built-ins declare `resident_gib` 4.2 (Qwen) and 9.7 (Gemma) from these peaks.

### Quality finding: Qwen3 4B translates dialogue

The request says `She says "Two more minutes!"`. The H3 guide says to keep spoken words verbatim
and not to translate them (`base-en.txt`, line 129). Qwen3 4B wrote `<d>[Chinese] 两分钟！</d>`
in 16 of 18 Enhance runs (the built-in and the `acme_writer` plugin, which loads the same weights).
The night-market scene seems to pull it to Chinese. Gemma 3 12B kept the English line in 2 of 2
Enhance runs. Refine on either model kept the dialogue of its input word for word.
The e2e check "the dialogue stays in its own words" stays in the script and fails on Qwen. It
records a real limit of the small model, not a fault of the studio.

## What is proven

"Real" means a real model on the machine above. "Unit" means the mocked test suite only.

| Capability | Implemented | Verified |
| --- | --- | --- |
| Discover built-in language models through `BUILTIN_PROVIDERS` | Yes | Real |
| Discover a third-party plugin (`acme_writer`, `MlxLanguageCheckpointRegistration`) through the `open_imagine.models.language` entry point, installed with `uv run --with` | Yes | Real: listed, selected, cold and warm Enhance |
| `GatewayModelRegistration` of kind `language` (own runtime) | Yes | Unit |
| Select and switch a model; the old model is freed | Yes | Real |
| Resolve the profile from the target model; infer the mode from the pictures | Yes | Real |
| Load the pinned skill, check SHA-256, cache it | Yes | Real (cache) and unit (fetch, digest mismatch) |
| Enhance, text only | Yes | Real, both models |
| Refine | Yes | Real, both models |
| Enhance with pictures on the native multimodal model (Ref2VA, I2VA) | Yes | Real, Gemma |
| Refuse pictures on a text-only model with 400 that names a model that reads them | Yes | Real |
| Refuse pictures in a mode that takes none (T2VA), even on the multimodal model | Yes | Real |
| Return the prompt, timings, tokens and peak memory through the API | Yes | Real |
| Cold and warm latency, prefix cache, switch time | Yes | Real, table above |
| Private key refused on every prompt route | Yes | Unit |
| Guide download failure answers 503 | Yes | Unit |
| Answer cut by the token budget answers 400 | Yes | Unit |
| Context overflow refused before generation | Yes | Unit |
| Linux / non-MLX host | No | Not verified; built-ins are MLX only |

## Known limitations

- No prepare or readiness for language models: a missing model downloads inside its first load,
  on the GPU thread, where it cannot be cancelled. A shutdown does not stop it. The page's storage
  view does not list them.
- No shared operation reservation. A prompt request takes the engine lock directly, so an image or
  video job that the queue already accepted can lose the race and wait. A prompt request can also
  evict a generation model under the immediate residency policy.
- Pictures are decoded and normalised before the studio checks the model and the mode. A refused
  request still pays for the decode.
- A plugin's `LanguageModelGateway.is_loaded()` is called from the HTTP thread. A plugin must make
  it safe to call from any thread.
- The `resident_gib` of a plugin is not added to the residency footprints of the generation models.
- No cancel route and no progress poll. A request runs until its answer or its token budget.
- No page UI. The POC is the API only.
- One Prompt Profile (MiniMax H3). The profile registry is a built-in list; there is no entry
  point for profiles yet.
- `resident_gib` of the two built-ins is the peak of four runs, not a calibrated figure.
- The answer is checked only for emptiness and truncation. Its structure against the guide, and
  its dialogue against the request, are not validated.
- Prefix cache gaps: no reuse for a repeated request, and none on Gemma 3 (see above).

## Next steps

1. Pick the text-only default by dialogue fidelity, not by speed only. Try a larger text model, or
   a lower temperature on Qwen3 4B, against the dialogue check above.
2. Add a deterministic post-check: every quoted line of the request must appear in a `<d>` tag of
   the answer. Retry once or return a warning.
3. Put prompt requests into the studio's operation queue, so that they share one reservation with
   image and video jobs.
4. Move the first download into `prepare` and readiness, as the generation models do.
5. Decide whether profiles become an entry point, when a second target model needs one.
6. Add a page control for Enhance and Refine.
