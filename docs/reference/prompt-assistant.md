# Prompt Assistant

A video backend declares its writing guide in `prompt_profile`. Match that ID to
`GET /api/v1/prompts` → `profiles[].id`. Send it as `profile` to Enhance or Refine,
without sending the video backend ID. The writer host needs only the guide. Legacy
clients may send `target_model` instead. Each mode declares `min_images` and
`max_images` for its source pictures. A request may send none of them.

Status: opt-in, MLX and CUDA. The shipped `studio.toml` and `studio.cuda.toml` set
`visible_language_models = []`, so `uv run studio` starts with no language model offered and
no download. An operator who names a model gets the Assistant; `uv run studio --prepare`
fetches the guide and the weights that list names. A prompt route answers 503 until they are
on disk. The section [What is proven](#what-is-proven) separates what is built, what a
real-model run verified, and what is not verified.

The page offers **Enhance** and **Refine** beside the image and video prompt boxes when a
Prompt Profile covers the current target model. The answer opens as a preview: Apply writes
the draft, and nothing writes it before Apply. Refine opens a short instruction input. A
chooser names the writing model when the studio offers more than one. The page sends the
request's `profile`, `target_mode`, `duration_seconds`, `reference_labels`, and, when the
tray knows them, `image_labels`. A request whose prompt, references, plan labels, mode,
duration or target model changed while it ran is marked stale and is not applied.

On CUDA each model runs in a PEP 723 child with pinned torch, transformers and accelerate.
The child streams the answer, keeps the last text prompt's KV cache, and reports its tokens,
time and peak memory. A run child reads the local hub snapshot only; the prepare child is
the only one that downloads. The child is one more model in the shared slot, so a run of an
image or video model frees it and the next prompt reloads it.

The Prompt Assistant writes a prompt for a generation model with a separate language model. It
has two operations:

- **Enhance** writes a prompt from a loose request, the pictures that come with it, and the
  target model's official prompting guide.
- **Refine** changes an existing prompt as an instruction says. Every part that the instruction
  does not name stays word for word.

Both operations run a deterministic check that protected text survives. Every text inside
double quotes in the request must appear verbatim in the answer, and a Refine keeps each
`<d>` line of the existing prompt unless the instruction asks to replace dialogue. A
replacement cue alone is not enough: "replace the camera movement" changes the picture, and
the existing line stays protected. The instruction must also name a spoken part, such as a
line, the dialogue or the speech. The check reads tag order as well as counts: a closing tag
before its opening tag, an unclosed tag and a nested tag all count as malformed. A miss is
retried once with the same request. The studio keeps the answer with fewer protected-text or
tag problems, or with the same problems and fewer changes outside the named sections, so a
retry that is not more valid does not replace a usable first answer. A second miss keeps the
answer and adds a `warning` that names the text. The check does not decide which quotes are
spoken: a sign's words stay visible text, and the model decides where they belong.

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
| Fetch the official skill at a pinned revision and check each file's SHA-256. Do not copy it into this repository. | The skill is under the MiniMax H3 Community License. This repository is MIT and public. Pinning by digest makes the guide reproducible. | The first prepare on a new machine needs network access to `raw.githubusercontent.com`. |
| Fetch the guide and the weights only in prepare, in a child process. The request reads the verified cache. | A request must not block on a download, and a Cancel cannot kill a download on the studio's own thread. | A studio that was never prepared answers 503, and a first prepare needs network and free disk. |
| Check that quoted and protected text survives, retry once, then warn and keep the answer. | Qwen3 4B translates a quoted line in many runs, and a Refine can drop a tagged line. One retry recovers some of them; a warning names the rest without hiding the prompt. | A retry can double a request's decode time when the first answer misses. |
| Synchronous HTTP routes, no operation record. | A prompt takes seconds. The caller waits for the text. | Closing the connection cancels the request. There is no cancel route and no progress poll. The request still takes the queue's one slot and answers 409 while a queued or running operation owns it. |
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

A file without `visible_language_models` offers `qwen3_4b_instruct` and `gemma_3_12b`. The shipped
files set an empty list, so the feature stays off until an operator names a model. Two more
built-ins, `gemma_4_e4b` and `gemma_4_26b_a4b`, read text and up to 9 pictures; name them in
`visible_language_models` to offer them. `--all-backends` offers every
installed language plugin too. An installed plugin is imported only when it is visible.

## API contract

| Route | Body | Answer |
|---|---|---|
| `GET /api/v1/prompts` | none | `selected`, `models[]` (id, inputs, max_images, operations, loaded, ...), `profiles[]` (id, target_models, source, modes[]) |
| `POST /api/v1/prompts/model` | `{"model": id}` | The same document, with the new selection. The previous model is freed. |
| `POST /api/v1/prompts/enhance` | `prompt`, either `profile` or `target_model`, optional `target_mode`, `images[]`, `reference_labels`, `image_labels[]`, `generation_mode`, `model`, `duration_seconds`, `custom_instructions` | `prompt`, `note` (empty), `model`, `profile`, `target_mode`, `cold_start`, `timings`, `tokens`, `peak_memory_gib`, `max_peak_memory_gib`, `attempts[]`, `selected_attempt`, `changed_sections[]`, `diff[]`, `warning` |
| `POST /api/v1/prompts/refine` | as Enhance, plus the required `instruction`; `prompt` is the existing prompt | as Enhance. `note` holds one sentence from the model about its change. |

`warning` is empty unless a quoted text of the request, or a `<d>` line of a Refine prompt,
is missing from the answer after one retry, the answer has a mismatched `<d>` tag, a
sectioned Refine changes a section the instruction did not name, or the answer holds an
`<Audio N>` or `<Video N>` label, or a task type that needs one, with no file behind it. The
prompt is still in the answer, and the warning names the text, the tag, the section, the
label or the task type.

A request carries pictures only, never an audio or a video file. In a mode whose guide binds
such files (Ref2VA), an `<Audio N>` or `<Video N>` label comes from the request text or from
the plan's `reference_labels`. When neither names one, the assistant tells the model that no
such file is attached. An answer that still holds such a label, or a task type that needs
the file, such as `audio reuse` or `video editing`, gets the same retry and `warning`.

The Ref2VA mode also tells the model that each picture is a reference, so it writes
`reference generation` and not `keyframe completion`. A caller that sends a picture as a frame
of the target video names it a keyframe in `reference_labels`, or says so in the request text, as
a first frame, a last frame or a keyframe. With a keyframe in the plan, the rule is not said.

The H3 profile has one mode the skill does not name: `extend`, for the studio's Extend. The
engine carries the tail of the source clip and its sound into the run as history, with no
label, so the prompt describes only the new part, in the base structure. `duration_seconds` is
the length of the new part. The mode and `generation_mode: "extend"` both ask for that new
part. The mode takes at most one picture, the ending frame on the last new frame of the
extended clip. The target model receives that picture as the clip's last-frame anchor, and
the prompt gives it no `<Picture N>` label, so the mode reports `picture_labels: false`. An
answer that holds `<Picture N>`, `<Video N>` or `<Audio N>` gets the same retry and `warning`.
This is not Ref2VA's `video continuation`, which names the source `<Video 1>`. No request
picks `extend` by default: name it in `target_mode`.

**Retry cost.** `attempts` lists every inference that returned text, selected or not. Each
entry carries its own tokens, load, prefill, generate and peak memory, and its `selected`
flag. `selected_attempt` is the index of the reply that the returned prompt came from.
`timings.total_seconds` is the wall time of the whole operation, retries included.
`max_peak_memory_gib` is the largest peak over all attempts. The per-stage figures and the
top-level tokens describe the selected attempt only.

`images` is an array of base64 strings or data URLs. Without `target_mode`, the profile picks
`default_mode` (`t2va`), or `image_mode` (`ref2va`) when pictures come with the request.

`reference_labels` is the generation plan's own document, copied from
`POST /api/v1/videos/plan`: `[{"kind": "picture", "labels": ["<Picture 2>"]}, ...]`. The
prompt then uses the labels the run will read. This matters where a keyframe holds
`<Picture 1>` and the first picture is `<Picture 2>`, or where a source clip with sound takes
`<Audio 1>` and `<Video 1>` before an added track's `<Audio 2>`. Each label must be distinct.

`image_labels` names the label of each attached image, in the order of `images`, for example
`["<Picture 3>"]` when the caller attaches only `Picture 3` of a three-picture plan. It is
optional. Without it, the old contract stays: the images pair with the plan's picture labels
in order, and a request with no plan numbers pictures from 1 as before. With it, the studio
does not pair pictures and labels by position. It refuses an inconsistent explicit mapping
with `400`: a mapping label with no image, an image with no label, a repeated image label, a
label that the plan does not name, a label that names a video or an audio track rather than a
picture, and a wrong count. It does not fall back to the old order. A picture label that the
mapping leaves out is a reference whose media the writer did not receive: the writer refers
to it by its label and does not describe its contents. The same rule covers a source clip, a
reference clip and an audio track. The writer never reads or describes media that is not
attached.

`generation_mode` is the generation workflow, separate from the profile's writing grammar:
`generate`, `edit`, `extend`, `video_to_audio` or `remake`. The request text states the
grammar, such as `Writing grammar: REF2VA (...)`, and the task, such as
`Generation task: edit the source clip.` The task line is neutral: it does not add a
conditioning rule that the mode does not have. Without `generation_mode`, the writer sees the
grammar only.

A text-only model gets no pictures, in any mode. It still reads the guide of the mode that the
request names, so a Ref2VA prompt keeps its subject definitions. The request text tells the
model that the pictures are not attached, and to keep their labels and subject descriptions.

**A request can keep its pictures back.** A model that reads pictures also takes a request of a
picture mode with no `images`. The request text is the same as for a text-only model. Such a
request uses the prefix cache, so it answers faster, and the model does not see the pictures.
A request that sends pictures must send all that the mode needs: FL2VA with one picture is
refused. A request with pictures empties the prefix cache, so the next request without
pictures reads the full guide one time.

**The caller's own rules.** `custom_instructions` holds at most 2,000 characters of rules for each
prompt, such as a house style or the language of the dialogue. The studio puts them after the
guide and the rules of the operation, so the same prefix cache serves each caller. The guide's
structure, its notation and the output format come first: a rule cannot change them. In a Refine,
the rules apply only to the text that the instruction changes. The studio reads the text for
the request and does not keep it.

**Refine of a prompt with sections.** When the existing prompt has two or more named sections
(a line that starts with a field name and a colon, such as `summary:`), the model writes only the
sections that change. The studio puts them in place and keeps each other section character for
character. A prompt with fewer sections, or with one name two times, is revised as a whole. An
answer that changes no section is refused with 400.

The answer describes the merge, not the model's claim. `changed_sections` names each section
whose text the merged result changed, and `diff` gives each one's `before` and `after` text.
The `warning` names each changed section whose name the instruction does not hold. The studio
reads only section names; it does not claim that an unnamed section was semantically safe to
change. An instruction that names no section warns about each section that changed.

| Status | When |
|---|---|
| 400 | An unknown field, model, target or mode; an empty prompt; Refine without an instruction; `custom_instructions` above 2,000 characters; **pictures for a text-only model** (the message names the models that read pictures); pictures in a mode that takes none; too many pictures; pictures, but fewer than the mode needs; an `X-Studio-Private-Key` header |
| 409 | A queued or running operation owns the slot. The prompt evicts nothing and waits for no run. |
| 503 | The studio offers no language model; the guide is not prepared; the model's weights are neither prepared nor cached |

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
    U->>U: take the operation slot (409 when a queued or running operation owns it)
    U->>U: take the engine lock
    U->>P: guide(profile, mode): read SKILL.md + the mode's reference from the verified cache
    U->>R: claim(model): free the models it does not fit beside
    U->>M: load() from the prepared folder (cold start only if not resident)
    U->>M: generate(guide + rules, request, pictures)
    M-->>U: text, tokens, time to first token, decode time
    U->>U: quoted or protected text missing? retry once, then warn
    U-->>H: prompt, warning, cold_start, timings
    H-->>C: 200
```

## Measured performance

Measured on 2026-12-11 by `tests/e2e/verify_prompts.py` and a repeat probe, against a studio on
its own port, with no other GPU job on the machine. The PR body says the script was not run;
the table is the author's pre-rebase run. The closure commit did not run it on a GPU, so read
these numbers as the author's record, not as a check of the current head. Every figure needs a
free GPU and both language models; no CPU run can confirm it.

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
- **Gemma 4.** Gemma 4 has sliding-window layers too. Its two built-ins use the mlx-vlm checkpoint
  cache (`APCManager`, memory only, a checkpoint each 512 tokens, the last 4 kept), and a request
  starts from the last checkpoint inside the shared prefix. Measured on an Apple M1 Pro with 32 GB
  (2026-12-12, H3 Ref2VA Refine, about 7,400 prompt tokens): Gemma 4 E4B reads 6,656 to 7,168
  tokens from the cache, and the time to first token drops from 14.3 s to 0.7 s. Gemma 4 26B-A4B
  on an Apple M5 Pro with 64 GB (2026-12-14, H3 Ref2VA, 6,400 to 7,300 prompt tokens) reads 6,144
  to 7,168 tokens from the cache, and the time to first token drops from 4.2 s to 0.3 to 0.4 s.
  mlx-vlm keeps no checkpoint when the free memory is below its reserve; then each request reads
  the full prompt again.
- **Pictures.** One picture adds about 1.5 s (I2VA) to 3.6 s (Ref2VA, which also reads the longer
  `ref-en.txt`) to the time to first token. A request with pictures never uses the text cache.
- **Memory.** The built-ins declare `resident_gib` 4.2 (Qwen) and 9.7 (Gemma) from these peaks.


### CUDA, 2026-12-14

Measured on a DGX Spark GB10 (121 GiB unified memory) with `torch` 2.15.0 and
`transformers` 5.24.1, bf16, through the studio's own child. Qwen3 4B loaded in 56.9 to
63.2 s, read 4,400 prompt tokens in 1.57 s cold and 0.06 to 0.17 s warm, decoded at about
5.5 to 15.6 s for a 95 to 300 token answer, and peaked at 8.19 to 8.42 GiB. A warm request
cached 4,258 to 4,422 of its prompt tokens. Under the `boundary` policy the language model
stayed resident beside an image model or a short video, and the next prompt stayed warm.
All three together do not fit on this Spark: with the image model resident, the video child
ended with `CUDA_ERROR_OUT_OF_MEMORY`, and image plus video fails there without the
assistant too. Under `immediate` each media run freed the language child and the next
prompt paid a 62.6 to 65.8 s load. Gemma 3 12B is implemented but not measured: its gated
repository needs a valid Hugging Face token. [Measured memory and time](measured-memory-and-time.md#prompt-assistant-on-cuda-2026-12-14)
has the tables and the clip comparison.

The load times above are from before 2026-12-23. Until then the child sent the memory-mapped
weights straight to the GPU, the slow path on a Spark. It now copies each weight through
ordinary memory first. Each row is a fresh process, bf16, with greedy answers that match word
for word between the two loads:

| Model | Page cache | Load before (s) | Load now (s) |
| --- | --- | ---: | ---: |
| Qwen3 4B, weights only | warm | 61.5 | 1.9 |
| Qwen3 4B, weights only | cold | not measured | 3.1 |
| Gemma 4 E4B, with its processor | warm | 128.9 | 3.3 |
| Gemma 4 E4B, with its processor | cold | not measured | 5.4 |

The Gemma peak stayed at 14.8 GiB on the device. The Qwen rows ran the two load calls in a
script, the Gemma rows ran the child's own `load` and `generate`. Gemma 3 12B uses the same
load and was not run.

### Quality finding: Qwen3 4B translates dialogue

The request says `She says "Two more minutes!"`. The H3 guide says to keep spoken words verbatim
and not to translate them (`base-en.txt`, line 129). Qwen3 4B wrote `<d>[Chinese] 两分钟！</d>`
in 16 of 18 Enhance runs (the built-in and the `acme_writer` plugin, which loads the same weights).
The night-market scene seems to pull it to Chinese. Gemma 3 12B kept the English line in 2 of 2
Enhance runs. Refine on either model kept the dialogue of its input word for word.

The default stays Qwen3 4B, for speed: its warm request is about 5 seconds against about 13
for Gemma, and it reads text only. Gemma 3 12B is the dialogue-safe choice, at 2 to 3 times
the time and about 9.7 GiB resident. A live measurement decides any change to the default.

The deterministic post-check does not change the model. It retries a miss once with the same
request, so a translated line is sometimes recovered, and it adds a `warning` that names the
line when the retry also misses. The e2e check "the dialogue stays in its own words" stays
strict by default. `--allow-dialogue-translation` prints it as WARN and keeps exit status 0.
This records a real limit of the small model, not a fault of the studio.

## Model change record: Gemma 4 writers (2026-12-12)

This section records why the text-only writer moved from Qwen3 4B to Gemma 4, and what the move
did and did not solve.

### Test

| Item | Value |
| --- | --- |
| Machine | Apple M1 Pro, 32 GB unified memory, macOS 26 |
| Runtime | mlx-vlm 0.7.3, in the studio process |
| Request | H3 Ref2VA Refine, 7 seconds, text only, about 7,400 prompt tokens |
| Cases | 4 edits of one real prompt of about 2,800 characters: change a light, add timed actions and a close-up, change the pace, name the second shot |
| Runs | 1 run for each case and model in the comparison; 12 more runs of Gemma 4 E4B after the fixes |

The quality notes below come from a read of these few runs. They are observations, not rates.

### Problems found with Qwen3 4B and Gemma 3 12B

- **Whole rewrite.** A Refine wrote all 2,800 characters again for each edit. Sentences that the
  instruction did not name changed: deletions, a typographic apostrophe that became a plain one.
- **Change in the wrong part.** A change of the picture also changed the sound sections.
- **Edit history in the prompt.** The answer held words about the edit, such as "now" and
  "instead of the original", where the guide wants a description of the video.
- **Append, not replace.** The old description stayed beside the new one, and untouched parts
  (the summary, the list of shots) then disagreed with the changed part.
- **Times and shots.** "3 seconds" became `00:02`. A cut to a close-up got no `[Shot 2]` label.
- **Qwen3 4B does not obey the section rule.** With the rule "output only the sections that
  change", it still wrote the whole prompt (677 to 695 generated tokens).
- **Gemma 3 12B is slow.** It was more exact than Qwen3 4B, but a Refine took about 100 s: its
  sliding-window cache gives no prefix reuse, so each request reads the full guide.

### What changed

1. Refine rules that name each problem above (`_REFINE_CONTENT_RULES`).
2. Section-only Refine (see the API contract). Text outside the changed sections cannot change.
3. Two built-ins, `gemma_4_e4b` and `gemma_4_12b`, text only. `gemma_4_26b_a4b` replaced
   `gemma_4_12b` on 2026-12-14; see the next record.
4. The checkpoint cache for models whose cache mlx-vlm cannot trim (see Measured performance).
5. Removal of thought blocks (`<|channel>` to `<channel|>`). In 1 of 28 runs Gemma 4 E4B wrote a
   thought block after its answer, without a request for thinking, and the merged prompt grew to
   8,133 characters. The gateway now removes such a block and stops the stream when one starts
   after the answer. The 12 runs after this fix were clean.

### Speed

Total time of one Refine, same cases, section-only Refine and the new rules for each model
except Gemma 3 12B (whole rewrite, old rules):

| Model | Weights | Peak GiB | Before the cache fix | With the checkpoint cache |
| --- | --- | --- | --- | --- |
| Qwen3 4B | `mlx-community/Qwen3-4B-Instruct-2507-4bit` | 4.2 (declared) | 19 to 48 s (its own prefix cache works) | not needed |
| Gemma 3 12B | `mlx-community/gemma-3-12b-it-4bit` | 9.7 (declared) | about 100 s | not tested |
| Gemma 4 E4B | `mlx-community/gemma-4-e4b-it-4bit` | 6.18 | 21 to 41 s (prefill about 14 s) | 7 to 18 s (prefill 0.6 to 0.7 s); about 33 s for the first request after a load |
| Gemma 4 12B | `mlx-community/gemma-4-12B-it-qat-4bit` | 12.74 | 85 to 102 s (prefill about 64 s) | 23 to 40 s; about 96 s for the first request after a load |
| Qwen3.5 9B | `mlx-community/Qwen3.5-9B-4bit` | not recorded | 62 to 67 s (prefill about 39 s) | not tested |

### Results

- **Gemma 4 E4B** obeys the section rule, so the unchanged sections stay as they are. It gave the
  close-up a `[Shot 2]` label and changed the least text that the instruction did not name. Its
  answer to the first case (a small change of one detail) was the weakest of its four. It is the
  default text writer of the deployment that ran this test, for its speed.
- **Gemma 4 12B** gave the most exact revisions of the five models, at two to three times the
  time of E4B. It is no longer a built-in; see the next record.
- **Qwen3.5 9B** changed more than the instruction asked for. Its linear-attention layers have the
  same cache limit as Gemma 4. It is not a built-in.
- **Qwen3 4B and Gemma 3 12B** stay built-in. Gemma 3 12B is the only built-in that reads pictures.

### Not solved

- **Earlier requests get lost.** In the case that changes the pace, each model dropped an action
  that an earlier Refine added, and most moved the close-up to another time. The model sees the
  prompt and one instruction only. A fix needs the earlier instructions in the request.
- **Lists inside an unchanged section.** Gemma 4 does not always revise a list of shots in a
  section that it leaves out.
- **One failed run.** One Gemma 4 E4B request answered 400 after 45 s; three repeats of the same
  request passed. The cause is not known.
- **Memory for Gemma 4 12B.** mlx-vlm stored a checkpoint only with about 9 GiB free beside the
  weights. With another model resident on a 32 GB machine, each request read the full prompt.
- **Pictures on Gemma 4.** Both Gemma 4 built-ins of that date read up to 9 pictures. One
  Ref2VA case on an Apple M1 Pro with 32 GB, one run each, total time and peak memory:

  | Request | Gemma 4 E4B | Gemma 4 12B |
  | --- | --- | --- |
  | Enhance, no picture, warm cache | 4.9 s, 5.56 GiB | 36.9 s, 13.23 GiB |
  | Enhance, 1 picture | 22.4 s, 6.03 GiB | 102.0 s, 14.95 GiB |
  | Enhance, 4 pictures | 27.0 s, 6.06 GiB | 126.0 s, 15.71 GiB |
  | Enhance, 9 pictures | 31.5 s, 6.18 GiB | 179.9 s, 17.09 GiB |
  | Refine, 1 picture | 24.6 s, 6.04 GiB | 98.5 s, 15.75 GiB |
  | Refine, no picture, first after a picture | 23.6 s | 85.1 s |
  | Refine, no picture, warm cache | 9.6 s | 27.1 s |

  With the picture, both models wrote the hair, the eyes and the clothes that the picture
  shows. Without it, Gemma 4 E4B wrote no look, or a look that the picture does not have.
- **Small sample.** Four cases of one prompt. The dialogue check of the section above was not run
  on Gemma 4.

## Model change record: Gemma 4 26B-A4B replaces Gemma 4 12B (2026-12-14)

`gemma_4_26b_a4b` (`mlx-community/gemma-4-26b-a4b-it-4bit`) replaces `gemma_4_12b`. It is a
mixture-of-experts model with about 4B active parameters, so it writes faster than 12B. The
section-only Refine needs each section label, and 12B did not always write them.

### Why

On 2026-12-13, an Apple M1 Pro with 32 GB ran 8 Enhance and 1 Refine on each model, one round.
The 26B-A4B weights of that run were a community conversion, not the official pack.

| | Gemma 4 12B | Gemma 4 26B-A4B (community conversion) |
| --- | --- | --- |
| Warm Enhance, median | 25.0 s | 8.9 s |
| First request after a load | 75 s | 30 s |
| Peak memory | 13.7 GiB | 17.0 GiB |
| All three section labels, no control token | 3 of 8 | 8 of 8 |

12B left out `integrated_multimodal_description:` in 4 of 8 answers, wrote `non-diegetic_music`
in 2 and leaked `<image|>` in 2.

### Test of the official pack

| Item | Value |
| --- | --- |
| Machine | Apple M5 Pro, 64 GB unified memory, no other GPU job |
| Runtime | mlx-vlm 0.7.3, in the studio process |
| Requests | H3 Ref2VA, 6,400 to 8,800 prompt tokens, one run each |

| Request | Gemma 4 E4B | Gemma 4 26B-A4B |
| --- | --- | --- |
| Enhance, first after a load | 4.6 s, 6.03 GiB | 11.3 s, 17.42 GiB |
| Enhance, warm cache | 2.1 s, 5.93 GiB | 8.4 s, 16.74 GiB |
| Refine, warm cache | 1.8 to 3.6 s, 6.02 to 6.13 GiB | 4.3 to 7.3 s, 16.63 to 16.92 GiB |
| Enhance, 1 picture | 4.5 s, 6.02 GiB | 11.4 s, 18.37 GiB |
| Enhance, 4 pictures | 11.0 s, 6.15 GiB | 14.2 s, 19.07 GiB |
| Enhance, 9 pictures | 8.0 s, 7.79 GiB | 18.7 s, 20.06 GiB |
| Refine, 1 picture | 5.1 s, 6.04 GiB | 12.5 s, 18.89 GiB |
| Refine, no picture, first after a picture | 5.1 s | 11.4 s |

On the same machine, each model also ran a few checks once: a section-only Refine of a
three-section T2VA prompt, a Refine that replaces "Fixed camera", Enhance with caller rules,
and I2VA with the photograph of `docs/images/edit.jpg`.

- **Gemma 4 26B-A4B** changed only the named section and kept the other two character for
  character in both Refines. It replaced "Fixed camera" and kept the quoted line. It used the
  caller's light rule, and wrote `N/A` where the rule asked for `None`. It named the elevator
  and the beach in the picture.
- **Gemma 4 E4B** kept the untouched sections in the first Refine. In the camera Refine it also
  wrote the sound section again and lost the quoted line; the retry missed it too, so the answer
  carries the warning. It did not use the caller's light rule.

### Not known

- Memory on a 32 GB machine with the official pack. The peak is about 17 GiB with text and
  20 GiB with 9 pictures, so a 32 GB machine has little room for the checkpoints beside another
  model.
- Quality beyond these single runs.

## What is proven

"Real" means a real model on the machine above. "Unit" means the mocked test suite only.

| Capability | Implemented | Verified |
| --- | --- | --- |
| Discover built-in language models through `BUILTIN_PROVIDERS` | Yes | Real |
| Discover a third-party plugin (`acme_writer`, `MlxLanguageCheckpointRegistration`) through the `open_imagine.models.language` entry point, installed with `uv run --with` | Yes | Real: listed, selected, cold and warm Enhance |
| `GatewayModelRegistration` of kind `language` (own runtime) | Yes | Unit |
| Select and switch a model; the old model is freed | Yes | Real |
| Resolve the profile from the target model; infer the mode from the pictures | Yes | Real |
| Prepare the guide: fetch a pinned document in a child process, check SHA-256, cache it | Yes | Unit (fetch, digest mismatch, cached path) |
| A request reads the guide from the verified cache only, and never fetches | Yes | Unit |
| Prepare the configured language model: fetch its weights in a child process, load once, free | Yes | Unit |
| A request reads prepared weights, and a request on an unprepared model answers 503 | Yes | Unit |
| Every quoted request line appears in a `<d>` tag, with one retry and a warning | Yes | Unit (constructed Qwen and Gemma answers) |
| A tagged line stays protected unless the instruction names dialogue | Yes | Unit |
| A `<d>` tag that is out of order, unclosed or nested is retried, then warned | Yes | Unit |
| Plan labels pair each attached image through `image_labels` when supplied; without it the old order stays; an inconsistent explicit mapping is refused | Yes | Unit |
| The generation task is separate from the profile's writing grammar | Yes | Unit |
| A sectioned Refine returns `changed_sections` and a structural `diff` from the merged prompt | Yes | Unit |
| A retry reports every attempt, the selected attempt and the maximum peak memory | Yes | Unit |
| A retry that is worse does not replace a usable first answer | Yes | Unit |
| A disconnect during generation releases the operation slot | Yes | Unit |
| One `@pytest.mark.live` test loads Qwen3 4B and answers one prompt | Yes | Real, 2026-12-14 |
| `@pytest.mark.live` tests load Gemma 4 E4B and 26B-A4B: a second request reads the shared guide from the checkpoint cache, and each model reads a picture | Yes | Real, 2026-12-14 |
| Enhance, text only | Yes | Real, both models |
| Refine | Yes | Real, both models |
| Enhance with pictures on the native multimodal model (Ref2VA, I2VA) | Yes | Real, Gemma |
| Refuse pictures on a text-only model with 400 that names a model that reads them | Yes | Real |
| Refuse pictures in a mode that takes none (T2VA), even on the multimodal model | Yes | Real |
| Return the prompt, timings, tokens and peak memory through the API | Yes | Real |
| Stop a request when the caller disconnects | Yes | Real, 2026-12-14: a caller closed the connection 2.5 s into a Gemma 4 26B-A4B answer of about 8 s, and the next request did not wait for the slot |
| Cold and warm latency, prefix cache, switch time | Yes | Real, table above |
| Private key refused on every prompt route | Yes | Unit |
| A guide or model that is not prepared answers 503, and the request downloads nothing | Yes | Unit |
| Answer cut by the token budget answers 400 | Yes | Unit |
| Context overflow refused before generation | Yes | Unit |
| CUDA host: both built-ins run in a pinned bf16 child | Yes | Real on the DGX Spark; Qwen verified, Gemma blocked by its gated repository and an invalid Hugging Face token |

## Known limitations

- The page does not prepare a language model and lists none in its storage view. Run
  `uv run studio --prepare` once on a new machine. Until then the prompt routes answer 503,
  and the request downloads nothing.
- A prepare downloads the whole language repository. There is no partial-file set for these
  models, so the first prepare is the size of the repo.
- A prompt has no cancel route and no progress poll. When the connection closes, the writer
  stops at the next token, and a dialogue retry does not start. A retry already running stops
  the same way and returns no answer. The load and the prefill
  cannot be interrupted: a token is the first point that reads the stop signal. A proxy must
  close the upstream connection when the caller disconnects for this to work through that
  proxy. The synchronous request takes the operation slot, and a disconnect releases it on
  the way out, so the next request does not wait for a caller that is gone. It answers 409
  while a queued or running operation owns the slot and evicts nothing.
- The dialogue retry doubles the decode time of a request whose first answer misses.
- Pictures are decoded and normalised before the studio checks the model and the mode. A refused
  request still pays for the decode.
- A plugin's `LanguageModelGateway.is_loaded()` is called from the HTTP thread. A plugin must make
  it safe to call from any thread.
- The built-ins' `resident_gib` is in the boundary budget, because `resident_memory` sums
  every built-in provider. A plugin's `resident_gib` is not added to the generation models'
  footprints, because that sum covers built-ins only.
- No page control prepares a language model or its guide. Run `uv run studio --prepare` once
  on a new machine. The page's chooser switches only the writing model.
- One Prompt Profile (MiniMax H3). The profile registry is a built-in list; there is no entry
  point for profiles yet.
- `resident_gib` of Qwen3 4B and Gemma 3 12B is the peak of four runs, not a calibrated figure.
- The answer's structure against the guide is not validated. The dialogue check covers only
  quoted lines.
- Prefix cache gaps: no reuse for a repeated request, and none on Gemma 3 (see above).
- The CUDA Gemma 3 12B provider needs a valid Hugging Face token and accepted Gemma terms.
  Without them its prepare ends with `401` and its requests answer `503`.
- No CUDA run has measured Gemma 3 12B. Its 28 GiB boundary budget is an allowance, and its
  22.7 GiB credit is only the weights the repository holds. A Spark measurement belongs in
  `measured-memory-and-time.md` before the budget is called measured.
- Under the `immediate` memory policy a CUDA image or video run frees the language child, so
  the next prompt pays a reload and reads no cached prefix. The reload was 62 to 66 s until
  2026-12-23 and is a few seconds since. The `boundary` policy
  keeps both when they fit.
- On the Spark the language model fits beside an image model or a video model, not both.
  Image and video co-residency already fails there without the assistant, so the boundary
  policy does not make that combination safe.
- NVFP4 is not available for a CUDA language model on the Spark: the GB10 is sm121, and
  every build of the transformers NVFP4 hub kernel targets sm100 or sm120. A load with
  `NVFP4Config` fails at quantization with `no kernel image is available for execution on
  the device`, and torchao 0.18 has no inference NVFP4 path. The providers load bf16.
- A CUDA prompt has no cancel route, as on MLX. A cancel would kill the child through
  `StdioChild`, but the API exposes no route to ask for one.

## CUDA Gemma 4 E4B (2026-12-14)

The CUDA Prompt Assistant offers `gemma_4_e4b` beside Qwen3 4B and Gemma 3 12B. It loads the
official `google/gemma-4-E4B-it` repository in bf16 through transformers 5.24.1, in the same
pinned PEP 723 child as the other CUDA writers. It reads text and up to 9 pictures, uses the
model's chat template with thinking off, and removes a `<|channel>` to `<channel|>` thought
block. Its weights are one safetensors file of 15,992,595,884 bytes (14.9 GiB); the credit is
that weight total, and the 20 GiB budget is an allowance, not a measured idle peak.

On 2026-12-14 the live test loaded the real weights on the Spark. A text answer read 2,564
tokens in 0.47 s of prefill and peaked at 15.25 GiB; a picture answer named the two scenes
it was given. Gemma 4's hybrid cache has no crop, so the CUDA child drops it: a repeated
request reads the whole guide again and reports 0 cached tokens. The MLX provider keeps the
model's checkpoint cache. This is a CUDA limit, not a load fault.

| Item | Value |
| --- | --- |
| Repository | `google/gemma-4-E4B-it` |
| Revision | `4ecc2ba63bcac23ba4a767fc87025b1450f84c9c` |
| License | Apache-2.0 |
| Weights | 14.9 GiB, bf16 |
| Prepare | `HF_HUB_DISABLE_IMPLICIT_TOKEN=1 uv run studio --config studio.cuda.toml --prepare`, with `gemma_4_e4b` named in `visible_language_models` |
| Live test | `HF_HUB_DISABLE_IMPLICIT_TOKEN=1 uv run pytest -m live tests/l3_interface_adapters/gateways/language/cuda/test_live_gemma_4.py` on the Spark, with no other GPU job |

The provider wiring, child payload, image limit, truncation and failure handling are
unit-tested with a mocked engine; the text, picture and cache-gap behavior is live-tested.

## Next steps

1. Run `tests/e2e/verify_prompts.py` against the current head on a free GPU, then make one video
   from an assisted prompt. The closure commit did not run either.
2. Measure whether a lower temperature on Qwen3 4B fixes the dialogue translation without
   hurting speed. Change the default only from that measurement.
3. Prepare a language model from the page, with readiness and a Cancel, as the generation models
   do. Today only `uv run studio --prepare` prepares one.
4. Decide whether profiles become an entry point, when a second target model needs one.
