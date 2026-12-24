# studio architecture

studio is the web page and its server. The page never knows which model runs. It reads what the backend supports from a capabilities record, and it hides or disables the rest.

## Layers

Each layer imports only the layers inside it. `.importlinter` enforces this, and `uv run lint-imports` checks it.

| Layer | Directory | What it holds |
|---|---|---|
| 1. Entities | `l1_entities/` | The job, the result, the progress, the errors, the capabilities record: modes, params, Looks, templates, estimate, and the time formulas of an image request and a clip |
| 2. Use cases | `l2_use_cases/` | Run image, video, Voice, or Music jobs, plan an image or video request without a run, describe the studio, switch backends, release model memory, rewrite prompts, and read progress. `boundaries/` holds their ports. |
| 3. Interface adapters | `l3_interface_adapters/` | The form and video controllers, the HTML presenter, the JSON API, model gateways, grouped under `gateways/image`, `gateways/video`, `gateways/voice`, and `gateways/music`, in-memory stores, and the GPU thread for MLX calls |
| 4. Frameworks and drivers | `l4_frameworks_and_drivers/` | The HTTP server, generic subprocess driver, config file, platform probe, page, and `main.py`, which wires everything |

The entities and use cases import no engine: no mlx, mflux, PIL, http or subprocess. The backend adapters do not import each other; what two of them share sits next to them in `gateways/`.

Each provider names the engine it needs: `"mlx"`, `"cuda"`, or `""` when a plugin owns its runtime. Layer 4 compares that with what the host can run, from the probe in `engines.py`, and offers only the backends whose engine is present. A studio left with no Image backend is refused by name. No adapter branches on the platform. An engine that only one host has is therefore a configuration decision, not a fork in the tree: the Mac offers the MLX backends, the Spark offers the CUDA ones, and both serve the same page and API. `gateways/image/mlx/qwen_image_2_1/PORTABILITY.md` records the measured differences between the two machines. A checkpoint's sampling schedule is not an engine choice. The model's L3 provider names the schedule, and the gateway registers it with mflux when a run starts, because the stub builds every backend on machines with no mflux. The official Turbo checkpoint's sigma table lives beside the backends in `gateways/image/shared/qwen21_turbo_schedule.py`, because a backend may not import another backend.

Image, Video, Voice, and Music have separate backend catalogs and selections. Voice offers Drama-3 by default, AuK, and AuK Flash. They share one model-memory slot and one non-queueing lock. The server starts without loading weights. A model loads only when its run starts. Selecting another model releases the current one but does not load the new one. Leaving a workspace releases its model. The LTX pipelines run in a child process, which releases its weights when it exits. The MLX q8 packs run the same way through their port. A prompt rewrite takes the same lock and releases its weights when it ends.

Names follow the role. A gateway ends in `_gateway.py` and its class in `Gateway`. A use case ends in `_use_case.py` and `UseCase`. Controllers and presenters do the same. Entities and the records passed between layers have no suffix.

## Gateway implementation packages

`gateways/in_memory/` groups process-local catalogs, operation storage, references,
progress, residency, and settings. These implementations serve production and stub
instances. `gateways/stub/` groups the simulated Image, Video, Voice, Music and prompt
rewriter implementations used by the stub server. Each implementation has its own
file; package initializers do not construct gateways or load model runtimes.

## Responsibility and terminology

Each module owns one responsibility. Each public concrete gateway or registration record
has its own file. Closely related value records may share a contract module; registries
and composition modules may name multiple concrete implementations because their job is
selection and wiring. A generic policy must depend on a port or injected callable rather
than branch on model IDs. A shared runtime module implements one inference mechanism;
it does not select between unrelated models. Compatibility facades re-export names and
contain no second implementation.

Use **model** for the selectable model/weights, **backend gateway** for Studio's execution
adapter, **runtime** for its inference library/process, **plugin package** for an installed
distribution, and **registration** for the declaration its entry point exports. A checkpoint
is weights for an existing runtime; LTX's on-disk "pack" layout remains `pack_dir` in
configuration. Voice is the workspace name; Audio describes media data. Public API-v1
SDK aliases and configuration keys remain supported.

`main.py` assembles the application; `studio.py` owns its lifecycle. Each model's
`construction.py` owns its provider declaration, settings validation and backend
construction. `gateways/model_catalog/registry.py` contains the single explicit list
of built-in providers. Backend lists, rewriters and memory estimates derive from it.
The L2 `ModelProvider` record and `ModelCatalogGateway`, `ModelConfigurationGateway`
and `ProcessGateway` ports contain no SDK or driver imports.

`CompositeModelCatalogGateway` combines built-ins and installed declarations.
`gateways/model_registration/` validates SDK formats and translates declarations into
internal providers. `InstalledModelCatalog` performs lazy discovery using an injected
metadata reader. L4's `python_entry_points.py` only reads distribution metadata;
`SubprocessRunner` only runs owned processes. Resolved settings and process callables
are injected into L3 construction. `ModelServices` scopes shared runtime resources
to one Studio instance, including LTX's enhancer and its rewrite cache.

`ResourceAdmission` depends on the inner `MemoryEstimateGateway` port and an injected
host memory probe. `CatalogMemoryEstimateGateway` handles calibrated host limits,
estimator lookup and retained batch outputs. Each model owns its measured formula
and binds its own settings to it; there is no second concrete estimator registry or
model-specific argument in application assembly. The app policy defaults to off. When enabled, admission checks a measured setup
against available memory, counting a loaded model that the claim frees as free, and lets an
unmeasured setup run with `memory_check: "unmeasured"` on its operation. An estimator that
returns a figure no measured row covers wraps it in `Bounded`, from the same port; admission checks
it like a measured one and reports `memory_check: "bounded"`, so an inferred bound never reads as
measured. When disabled, admission skips the free-memory check. In both states `refuse_never_fits` asks the catalog for a provider's `ceiling` figure, an extrapolation past the measured requests, and refuses with 400 when it passes the host's memory less the reserve. The catalog answers only on the calibrated machine, and the provider only for the calibrated pack, so another host or pack gets no figure. A request without a figure reads no memory with the check off.

## Model gateway ownership

YuE2 uses one pinned native MLX Q8 worker. The composition root wires it into
Music's shared model boundary, and result metadata records the engine and
precision. Q8 applies to autoregressive generation; acoustic synthesis remains BF16.
The former PyTorch Music worker and engine fallback are removed.

ACE Music v1 Flash is a second Music backend on MLX and CUDA. Its pinned children run the
ACE Python pipeline directly, with no Rust service or library. A Session subclass keeps
committed audio and events in memory, and per-window tensor files live in the child scratch
folder until the run ends. Compose builds an LM-only pipeline; Generate starts the language
model, DiT and decoder. On CUDA the child uses PyTorch audio with vLLM or BF16 Transformers
for the language model, with a configurable GPU share. Result metadata records the engine
and precision. Its weight license carries attribution and service terms; see
[model licenses](../docs/reference/model-licenses.md).

Every generation model has one concrete gateway in its own media/model package:

```text
gateways/
  image/mlx/{qwen_image_2_1,qwen_image_2_1_turbo,viggle_turbo,flux_2_klein,flux_3_klein,krea_2,minimax_h3_image}/
  image/cuda/{qwen_image_2_1_turbo,minimax_h3_image}/
  image/qwen_checkpoint/
  video/mlx/{ltx_2_3,ltx_2_5,minimax_h3}/
  video/cuda/{ltx_2_5,minimax_h3}/
  video/ltx_checkpoint/
  voice/mlx/{auk_base,auk_flash,drama_3}/
  voice/cuda/{auk_base,auk_flash,drama_3}/
  music/mlx/yue_2/
  music/mlx/ace_music_v1_flash/
  music/cuda/yue_2/
  music/cuda/ace_music_v1_flash/
```

Each package implements its media boundary. AuK and AuK Flash have separate gateways;
LTX-2.3 and LTX-2.5 do too. A gateway fixes its model identity rather than selecting
between models at runtime. `video/ltx_checkpoint` and `image/qwen_checkpoint` are the exceptions: each
takes its identity from the plugin record that names the weights. Existing public backend IDs remain stable.
Shared engine helpers live in `image/qwen_runtime`, `image/shared`, `video/shared`,
`video/ltx_runtime`, and `voice/auk_runtime`. These packages are implementation helpers, not additional
model gateways. `.importlinter` forbids imports between the concrete model packages, `video/ltx_checkpoint` and
`image/qwen_checkpoint`.
Each L3 model provider constructs its gateway using resolved settings and injected host services.
LTX command construction, batching and memory profiles, sampler progress interpretation,
and engine child scripts live in `video/ltx_runtime`. Gemma instructions, enhancement,
image handling and the Rewrite cache live in `video/gemma3`. Neither imports layer 4.
`SubprocessRunner` in layer 4 owns only process I/O, environment scoping, timeouts and
termination; the composition root injects its callable into the adapters. Model-specific
failure messages and interpretation stay in `video/shared`. A separate import contract
prevents framework drivers from reaching model gateways outside the composition root.
Tests mirror the same media/model paths. Add a new model as a new package, including
when it shares an engine or publisher with an existing model.

## Names that look alike

| Name | What it is |
|---|---|
| `studio/plugins/` | The public toolkit that a model plugin imports. Other packages depend on this path, so it does not move |
| Model plugin | A Python package, installed beside the studio, that adds models to the server |
| `examples/sample_models/` | A model plugin to copy. Its models draw on the CPU and hold no weights |
| `plugins/open-imagine/` | The agent skills for Claude Code and Codex. They add no model |
| `gateways/<workspace>/<platform>/<model>/` | One built-in model |
| `gateways/**/*_runtime/` and `shared/` | An engine or code that several models use. Not a model |

## External model plugins

Installed entry points under `open_imagine.models.image`, `.video`, and `.voice` extend
workspace catalogs without changing the source tree. `model_registration/installed_model_catalog.py` reads metadata and
imports only visible registrations. The public `studio.plugins` SDK exposes versioned immutable
registration/context records and media-specific inner gateway/job/capability types. Discovery
and concrete factory validation belong in L3; core use cases never inspect packages.
Plugin IDs are globally unique because all media share one residency map. Stub mode uses
capability records without calling plugin engine factories. Native built-in factories and IDs
remain unchanged. Plugin-only configurations own their runtime platform requirements.
The optional built-in H3 model keeps its pinned staged engine in a separate environment.
It uses the generic driver's binary input/output pipes and owned process session, so private
prompts and media need no scratch files. The H3 adapter replaces the engine's disk metrics writer
with an in-memory recorder and publishes only numerical progress and phase metrics. It hands
the engine its keyframes and audio track from memory, under paths that do not exist on disk.
Video rewriters now follow their selected catalog, just as Image rewriters do; a plugin with
no rewriter never inherits LTX's enhancer. See [the contract](../docs/reference/model-plugins.md).
An LTX pack and a Qwen checkpoint are the exceptions to both rules, because each runs on a
built-in engine.

LoRA configuration and weight loading are separate contracts. The shared
`parse_lora_tables(settings, backend_id, policy=...)` reads one resolved mapping;
it cannot inspect another runtime's section. Each provider explicitly chooses a
`LoraTablePolicy` for mode scoping and supported host options. A model can narrow
that schema or own a different reader. There is no workspace-based policy switch.
The parser validates table structure only. File format, tensor names, shapes,
target modules, and actual weight compatibility belong to the model runtime.
A syntactically valid table does not promise that its weights will load. The
external SDK's `loras=True` explicitly opts into Studio's common video table schema;
plugins with other formats own their configuration rather than opting into it.

A LoRA is declared by id in layer 1 (`l1_entities/lora.py`), on an image `ModeSpec` or on
`VideoCapabilities`. The entity checks the picks of a request and supplies `with_triggers`. The
image use case adds the trigger words to the job; a video gateway adds them after its own
prompt enhancement. A result reports the prompt the request sent. Only
the gateway maps an id to a file, so no path reaches the page, the API or an operation record.
A built-in gateway keeps that map in `gateways/lora_files.py`. Its L3 provider reads it from
the backend's `[[<id>.loras]]` tables (`gateways/model_configuration/lora_table.py`), and a run
refuses a file that is not on disk instead of fetching it. A video `ModelPlugin` that declares
`loras` gets the same tables: `ModelBackendFactory` reads them, offers them on the plugin's record,
and hands the factory the record and a map from each id to its file.

A video plugin can export an `LtxPack` record in place of a `ModelPlugin`, to run a pack on the
studio's own LTX engine. The record is data only, so the SDK imports no adapter. The composition
root builds the model as it builds the base packs, with their runner, enhancer and LoRA tables,
behind the gateway `video/ltx_checkpoint`. The internal name is checkpoint; the upstream
weights layout and compatible `pack_dir` setting retain the word pack. A run checks the pack's folder before the engine starts, and
`gateways/hidden_paths.py` rewords an error that quotes the folder or a LoRA file.

An image plugin can export a `QwenCheckpoint` record in the same way, to run a Qwen-Image-2.1
checkpoint on the studio's own mflux engine. The composition root builds the two engines that
`qwen_image_2_1` drives, with the base model's config, the record's schedule and the plugin's LoRA
tables, behind the gateway `image/qwen_checkpoint`. The two ComfyUI schedules that a record can
name live in `image/shared/qwen_schedules.py`, beside the other Qwen schedules.

## Prompt Assistant (POC)

The Prompt Assistant keeps three concepts apart: the inference model (a `LanguageModelGateway`
under `gateways/language/`), the target model (the request's `target_model`), and the Prompt
Profile (a `PromptProfileGateway` under `gateways/prompt_profiles/`). `AssistPromptUseCase`
joins them per request and owns the Enhance and Refine rules in `prompt_assistant_instructions.py`.
A language model is one more runtime in the shared residency and takes the engine lock, so a run
frees it and it frees a run's engine. Built-in language models are providers of kind `language`;
installed ones come from the `open_imagine.models.language` entry point group, as a
`GatewayModelRegistration` or a data-only `MlxLanguageCheckpointRegistration`. `language/mlx_vlm_runtime`
is the shared runtime, and `language/mlx_checkpoint` takes its identity from the plugin record. The
MiniMax H3 profile is fetched at a pinned revision and checked by digest; it is not vendored. See
[the reference](../docs/reference/prompt-assistant.md).

## Boundaries and composition

The responsibility split follows the [Clean Architecture examples](https://github.com/CJHwong/py-clean-architecture-examples)
and their [dependency rule](https://github.com/CJHwong/py-clean-architecture-examples/blob/main/doc/principles.md).
Dependencies point inward; application policy uses ports, and the composition root supplies concrete adapters.

- `PrepareBatchUseCase` owns batch envelope policy: item limits, inherited defaults, one model and
  one result per item. The HTTP adapter does not define a second batch limit.
- `PlanImageUseCase` and `PlanVideoUseCase` run the checks of a run and return its settings and its
  time. They read the capabilities of the named model through the catalog port only. They take no
  lock, switch no model and record no operation, so they answer while a run holds the GPU.
- `CompleteOperationUseCase` owns the common success/failure path. Its only dependency is the
  `OperationGateway` port. It accepts and returns plain operation records, retaining the prepared result
  and recording failures before propagating them. Transport serialization happens in the adapter.
- `InMemoryOperationGateway` implements atomic reservations, continuation ownership, cancellation,
  and bounded result storage. Its locks and retention bookkeeping stay outside the use cases.
  It stores a result-retention flag, not HTTP routes. `OperationMissing` is an inner error;
  the HTTP driver translates it to a 404.
- `JsonApi` adapts the public JSON and legacy form entry points to the same controllers. It receives
  its operation store, completion use case, and batch use case; it constructs none of them.
  `api/request_mapper.py` converts transport values. `presenters/json_presenter.py` builds response
  documents, including operation URLs, without importing controllers or storage implementations.
- `main.py` is the composition root for every workspace. It builds the concrete operation store
  once and supplies that same instance to the JSON adapter and completion use case. The shared
  progress adapters observe cancellation from that same operation state.

`.importlinter` enforces the four layers and adapter isolation. API adapters cannot import concrete
storage or model gateways. Controllers, presenters and gateways cannot import the API adapter.
A change to an endpoint's route or JSON shape should not require a change to a model gateway or use case.

## One request

The server speaks HTTP/1.1 and keeps the connection, so one TCP connection carries the whole page. A phone reaches the studio through a pipe that pays a fresh handshake for every connection, and a page that opened one per file and per poll crawled: one page load measured 66 new connections before this, and 5 after.

The body is read before the form is parsed. The read has two limits: an idle timeout for a client that stops sending, and a deadline that follows the body's size at the slowest supported rate, bounded at five minutes. A fixed deadline refused a legitimate clip from a slow link while accepting it from a fast one. The size cap is enforced first, so a deadline never admits more bytes than the cap allows.

1. The HTTP server hands the form to `FormController`.
2. The controller turns it into a `RunImageRequest` and calls `RunImageUseCase`.
3. The use case checks the form against the selected image backend's `ModeSpec` and claims the shared model-memory slot.
4. The use case calls `ImageBackendGateway.run`, which loads only the engine needed for that mode.
5. The gateway runs the engine on the GPU thread and returns PNG bytes.
6. The use case returns a response record. The HTTP server hands it to `HtmlPresenter`, which writes the HTML fragment.

## One video request

1. The page sends a unique request ID, the selected video backend, prompt, output settings, and still references with target frames as JSON to `/video/operations`. The studio answers `202` at once and keeps the run as an operation. The page polls its status and fetches the clip when it is done, and a poll that fails is tried again. A phone that sleeps or a pipe that drops a connection does not lose the run. A run for a model that another tab replaced fails with a reason; the studio does not switch back to it. `/video/generate`, which holds the request open for the whole run, stays for other callers.
2. `VideoController` reads that backend's `VideoCapabilities`, checks the request, and decodes stills to PNG bytes. The page sends a still as the file's own bytes when it needs no resize, and a resized photo as JPEG, so a phone photo does not grow three to ten times on the way.
3. `RunVideoUseCase` takes the shared lock and claims the shared model-memory slot.
4. The selected `VideoBackendGateway` runs the model. `Ltx25BackendGateway` or `Ltx23BackendGateway` calls its injected MLX runner.
5. The MLX runner resolves the selected model pack, writes conditioning inputs to a temporary folder, and starts the pinned pipeline child. A cancel request terminates that owned child process.
6. The page puts MP4 output in the video gallery. When **Keep in this browser** is on, IndexedDB stores the MP4, thumbnail, and generation details. The stub returns settings only and creates no fake video bytes.

The model selector follows the active workspace. Each workspace keeps its own selected backend and capabilities. Video settings come from `VideoCapabilities`, so a backend declares its supported shapes and default, frame limits and step, duration presets and default, frame rate, seed range, reference limit, and reference strength range and step. The Video source panel lives beside its prompt in the right sidebar. It keeps imported clips separate from image keyframes. The Video gallery holds generated output only. A frame from an imported or generated clip can move to Image or become a Video keyframe. The source clip itself is not a video-conditioning input. Outside a mode that locks the frame, such as Layout to Render, the page gives each new keyframe its own frame, because a model such as MiniMax H3 refuses two keyframes on one frame. A keyframe that arrives without a frame goes to the first frame, then the last frame, then the middle of the widest gap. A keyframe that names a taken frame, such as a captured frame, takes the nearest free frame. A shorter duration moves a keyframe past the end to the last frame. A keyframe in its way steps back one frame, so the keyframes keep their order. Keyframes that a locked mode or an older draft put on one frame stay there.

The image-count control expands multiple results into explicit items and submits one asynchronous prepared batch through `/image/operations`, the UI identity wrapper around the same operation API. Per-reference edits cycle references and their own instructions in item order, with one exact decimal seed sequence. The server emits the batch item limit; the count menu limits results per reference so the total fits the same API envelope. Shared polling imports completed items incrementally, including in the submitting tab and after reload. The originating tab decorates results with its Look and reference comparison metadata; precision is retained on the operation for reloads. Cancellation or a failed submission restores consumed inputs. Single-image forms retain their existing htmx transport. Explicit API batches use the same batch use case and one reservation. Image progress is a poll of `/progress`. Video progress is a poll of the run's own operation status. Every tab also polls `/api/v1/state` from startup and follows API or other-tab operations. During a run that poll sends the `studio_revision` it holds, and the answer leaves out the `studio` block while that revision is current. The page and its modules carry an `ETag` and `Cache-Control: no-cache`, so a reload checks each file and an unchanged one answers `304` with no body. The page cancels a video run through the shared operation route, as it does in the other three workspaces. The legacy `/video/cancel` route stays for callers that know the render's request ID, and it stops only that matching run. The shared operation route cancels by operation ID. The MLX runner combines sampler steps across stages into one count. It ignores weight-loading counters. The page keeps progress below 100% until the clip is ready. After denoising, it shows Finishing the clip while decoding and saving continue. A video cancel terminates the LTX child and releases the shared lock after it exits. The timeline keeps source clips and reference keyframes. A rewrite is one request of its own, and its phase is a poll of `/rewrite/state`: the page offers a cancel only while the model is writing, because a stop cannot land during the load.

Video Edit recipes may declare an empty LoRA filename for Custom. The controller still
requires a clip and prompt, validates the model's normal geometry, and carries an explicit
edit job. The runner starts a small owned child using the native conditioning pipeline with
an empty LoRA list; it never resolves the LoRA directory or downloads effect weights.
This base-model conditioning path is experimental pending real source-fidelity checks.

## One Voice request

1. The Voice component sends a script or edit instruction to `/voice/operations` with its browser identities.
2. Public clients use `/api/v1/operations` with `kind: "voice"` and the same validated payload.
3. `VoiceController` checks the selected Voice model capabilities and converts reference WAV bytes into a `SpeechJob`.
4. `RunVoiceUseCase` takes the shared lock, checks the selected backend, and claims its model-memory slot.
5. The selected Voice gateway uses one resident child with its pinned environment and weights.
6. AuK batches prepare a neutral sample per shared voice and clone it for matching items. Drama-3 keeps its model and explicit reference conditioning resident.
7. Each completed item enters the operation manifest immediately. Cancellation keeps completed items.
8. The page generates one continuous clip and clears its own submitted draft after success. Explicit API items support independent clips.

Voice uses `voice_capabilities.py` and `VoiceBackendGateway`. Its records do not import Image or Video adapters.
A resident Voice child exits after a model switch, memory release, or another workspace claims the model slot.
Voice capabilities declare a model-specific default mode, reference sample rate and duration limit. Required text parameters include Drama-3 reference transcripts. Templates explicitly target the spoken text or the AuK voice description. The page reconciles unsupported modes and stale template settings when a model changes.
Drama-3 decodes its codec incrementally and joins all audio at native rate. It rejects capped generation and missing internal text chunks; unknown generation length stays indeterminate in the shared progress state.
The Voice capabilities declare the download policy (a prepare downloads; a run never does) and pinned weight identity.

## Engine reuse in batches

Image batches hold the engine lock for all items. Official Qwen Turbo prepares unique prompt embeddings before denoising releases the encoder.
Eligible MLX video batches encode prompts together and free Gemma. The runner keeps sizes at or below 768×768 sequential and chooses cleanup or decoder-offload profiles by geometry, clip length, and measured memory budget. Only one clip is sampled at a time; the item count does not multiply activation memory. Validated item-start events reset each clip’s timeout while initial loading remains bounded.
Unsupported video settings use sequential calls within the same operation. The eligibility check stays beside the video runner.
LTX-2.5 declares optional Fast mode in its capabilities. The controller validates a boolean on
each job and one shared choice per batch. The runner passes float16 or default float32 computation
to each render child's environment without mutating the parent. Fast mode enables residency only
for the measured enhanced homogeneous 768×768×121 text-only batch on at least 64 GiB; conditioned
jobs retain their existing profiles. The page persists the local choice and temporarily shows an
observed operation's choice while controls are locked, then restores the local choice.
Voice batches retain the selected engine. AuK reuses a neutral designed voice; Drama-3 reuses encoded reference audio and prompt-prefix caches. Every workspace still runs only one GPU job at a time.
See the measured comparisons in the README before extending an optimization to another engine or output shape.

H3-Image on CUDA and YuE2 on CUDA build a quantized pack on the first start and reuse it. The pack is assembled in a folder beside the one in use and swapped in when it is whole, so an interrupted build leaves the previous pack or none, never half of one. The manifest names the model, the quantizer versions and the snapshot the model resolves to, so a moving repository under the same name does not reuse the old weights. A manifest that cannot be parsed, or a pack whose weights file is missing, is rebuilt once.

## Add a backend

1. Add a self-contained package under `gateways/<workspace>/<platform>/<full_model_name>/`
   with its gateway, capabilities, `construction.py` provider, settings rules and measured
   memory estimate. The provider id is the full model name and is the same on MLX and CUDA;
   the host picks its build. Reuse an explicitly named family runtime where appropriate.
   Keep construction lazy.
2. Add the provider to `BUILTIN_PROVIDERS`; backend selection, rewriters and calibrated
   memory registration derive from this one list. `host_providers()` keeps the builds this
   host can run and drops the other engine's builds. Do not add a separate model-ID switch.
3. Inject host services through the inward settings/process contracts. Keep filesystem
   configuration reads, metadata I/O and process drivers in L4.
4. Put model wording in its own or an explicit family prompt catalog. Generic helpers
   only select/compose supplied data. Write verdicts to the model's `PROMPT_EVALUATION.md`
   and link them from `gateways/PROMPTS.md`.
5. Add the package to `backends-independent` and mirrored tests under `tests/`. Follow
   AGENTS.md's backend flow for measurements, negative import proofs, full coverage,
   real Studio runs, independent review, documentation and cleanup.
6. Update `studio.toml`, the models table, weight setup and licenses. Optional models
   remain opt-in through the visible list or `--all-backends`. Examples demonstrate
   the external SDK on CPU; supported integrations belong in Studio.

## The page

`web/app/` is the page, served from the root. It is plain modules with no bundler, and it shares the API and
`web/vendor/` with the old page, and nothing else. [The page](../docs/explanation/page.md) records its rules.

The rest of this section describes the old page, which stands at `/old` for a while and then goes away.

`web/page.html` holds the layout and workspace wiring. The other page logic lives in modules under `web/lib/` and `web/components/`,
which the static route serves. `web/PAGE-REFACTOR.md` (which goes away with the old page) is the design for taking it apart into Lit components, light DOM, with no bundler. Read it before you change how the page is built. It also lists the ids, roles and attributes that the e2e checks pin, and those must not move: `tests/e2e/verify_ui.py` is the executable version of that contract.

A model switch reloads the page. `web/lib/switch-carry.js` holds the inputs the next model
shares across that reload, and the next page reads them once. Each workspace names what it
shares: the prompt, the seed, the references, the mode, the shape and the video length.
A refused switch deletes its record. Steps, guidance, the
negative, Looks, effects, LoRAs and Voice engine settings stay in each model's own draft. With
Keep on, the record waits in the drafts database. With Keep off, it waits in the tab's
sessionStorage, never in storage that outlives the tab. An input the next model cannot take
stays visible, holds the run where it would change the request, and gets one notice per switch.
A page never drops it in silence and never submits a subset.

The shared header guide is owned by `web/components/studio-guide.js`, independently of any
preview renderer. Its overlay lives in the shared workspace grid, so preview redraws cannot
remove it or hide it inside the Image stage. The page supplies the current workspace and model;
Voice help distinguishes Drama-3 from AuK. Workspace or model changes close stale guidance.
The guide retains the existing toggle, sheet, keyboard and focus contracts and links to `/api/docs`.

The gallery browser has one card element, `web/components/gallery-card.js`, in all four
workspaces; the owner still draws the thumbnail, because a still, a waveform, a cover and a
staff are different pictures. The page also carries a gallery file: `web/lib/gallery-bundle.js`
writes every stored item and its media as a ZIP. `gallery.json` holds the records and `media/`
holds each file as it was stored. Each entry is a header plus the media Blob itself, with a CRC
per file, so no media passes through a JavaScript string and nothing is compressed twice. A
browser caps one string near a few hundred megabytes, and the older base64 JSON failed there.
The archive turns to ZIP64 when a file or the directory reaches 4 GB or the entries reach 65535.
The classic end record uses 0xFFFF and 0xFFFFFFFF as ZIP64 markers, so a real count of 65535 in
that field reads as a marker. The writer emits ZIP64 at that boundary. The 10,000 import cap makes
the entry boundary unreachable through Studio Import, but external ZIP readers use it.
Version 1 (one JSON object) and version 2 (line-delimited JSON) bundles still load. Export and
Import live in one place, the Media menu: Export writes the whole gallery, Import restores one.
The shelves keep their own downloads, because a download gives files: Download all saves each file
in the shelf, and Download selected saves the checked files. A download leaves as one files-only ZIP
with its descriptive sidecar, and Import refuses it; only Export gives an archive another browser can
restore. Export writes one archive when the gallery fits the import limits. A larger gallery leaves as
numbered complete archives, each with its own manifest, so Import reads every one on its own and
one refusal never hides another. A single item never splits across archives, because Import drops
an item whose referenced file is missing. A media file above the 2 GiB import limit refuses the
export with a message that names the remedy, instead of writing a backup Import cannot read.
A download URL is released when the document unloads, never on a timer: the page has no event
that says a download finished, and a timer races the archive size. Older exports are not evicted
when a new export starts. A started download survives a revoke in current browsers, but a download
queued behind a permission prompt may not have read its URL yet, and the page cannot tell the two
apart. Every URL therefore lives until `pagehide`, and the browser frees them on navigation. The
app's bridge probe runs only when the bridge exists, so a desktop download reaches the browser
without first reading the whole archive through `fetch`; the bridge URL is revoked when the
transfer ends. The browser gives no event when it blocks a download, so the export toast says a
download started and names the remedy; it never says the export finished. A browser may prompt
for, or block, the second and later automatic downloads from one Export press, and the check
simulates the block by making the click produce no download.
Export reports its packing as a progress toast with the same bar and percent as a run. Image and Video import through
`web/lib/store.js`, Voice through `addTake`, and Music through `saveMusicSong`; each store keeps
its own tombstones and cutoff. An imported item whose referenced file is missing is dropped and
counted as skipped, not silently lost. For a split backup, the page records each fully imported
part under its export identity in local storage, so the import toast names the parts still missing
instead of asking the user to remember them.

Import validates ZIP offsets, safe integer sizes, duplicate paths, decoded sizes, and CRC32 checksums.
It bounds decompression while reading and counts repeated references before decoding.
A cache prevents repeated inflation of the same entry.
The limits are documented in [Work with media](../docs/how-to/work-with-media.md).
The stage uses text nodes for imported model labels.

## Copy and locales

UI copy lives in `web/i18n/<code>.json`, one file per locale. The file name is the locale
code and `_label` is the language's own name, so adding a language is adding a file. The
server negotiates the table (a `?lang`, then the `studio-locale` cookie, then
`Accept-Language`, then English) and inlines the chosen one, so the first paint needs no
request. Markup carries `data-i18n` keys and is swept before paint; components call `t()`
from `web/lib/i18n.js`, which re-exports the helpers the page's classic script defines.
A non-English page also receives the English table, so a key no translator has reached
yet falls back to real copy.

Picking Automatic in the menu drops the cookie, so a browser's own language decides again.

Server catalogue labels resolve by stable id (`label.mode.<id>`, `label.adapter.<id>`,
`label.param.<id>` for a voice model's declared controls, `label.loading.<backend>.note`) or,
for templates and Looks, by the catalogue's English name; the English the server sent is
the fallback, so a new backend needs no translation to work. Templates additionally carry
`TemplateTranslation` records for localized prompt bodies, placeholder labels, and Voice
field labels, defaults and choice labels. Each integration or runtime family owns that data;
`gateways/template_translations.py` attaches it while preserving canonical template names,
field keys and engine tags. The page selects the UI locale; API clients use `template_locale`,
with English fallback. Video reference requirements use `min_references`, never prompt-word
matching. Model names, filenames and routes keep their stable spelling. `tests/l3_interface_adapters/presenters/test_locale.py`
holds the key parity and the page-key coverage; `tests/e2e/verify_locale.py` drives the
picker, the cookie and `?lang`.

## Tests

- The tree under `tests/` mirrors the tree under `studio/`. The module `studio/a/b/c.py` is tested by `tests/a/b/c/test_c.py`. A shared helper lives in `tests/support/` and mirrors no module. `tests/e2e/` holds the browser checks and mirrors nothing.
- Every statement and every branch in `studio/` runs under `uv run pytest`, and that run fails when either number drops. A new module needs its mirrored test file, or the gate stops the commit.
- Mock the engines. Every engine is imported inside the function that needs it, so `tests/support/heavy.py` puts a stub in `sys.modules` and the real import never runs. No unit test loads a model, reads the weights, or touches the GPU.
- `prek install` once per clone. Each commit then runs ruff, ty, import-linter and a secret scan, and checks the message against Conventional Commits.
- `uv run pytest` runs the unit and gateway tests. They need no model.
- `uv run pytest -m live` loads real weights.
- `tests/e2e/` holds browser checks. Each script names how to run it in its first lines. `verify_capabilities.py` needs no GPU. `verify_page.py`, `verify_batch.py` and `verify_backends.py` run real models against a running server. `verify_storage.py` checks the images the browser keeps, and the stub is enough for it. `verify_ui.py` checks the controls: the mode, the size chips, the Look rows, the Advanced panel, a run, a cancel, and the rewrite. It binds to roles, accessible names and the ids the page publishes, never to a decorative class, so a change to how the page is drawn does not move it.

## Shared operations

The JSON adapter records operations for browser and API requests. One reservation covers a complete Image, Video, or Voice batch, or one rewrite.
The HTTP driver creates a worker thread only for the optional asynchronous route. Existing synchronous routes keep their response formats.
`[queue] max_size` gives asynchronous operations a FIFO waiting list. A queued operation reports its position, and its memory admission runs when its turn comes. A full queue answers `429`. Zero disables the queue and restores the single-slot refusal.
The slot goes to the oldest waiting operation. A request that arrives while the previous one is handing the slot over lines up behind the queue, so it cannot take the turn the head was waiting for. Model control takes the same test: a model switch, release or asset deletion waits while a queue is non-empty, because deleting weights the head is about to load would fail a run the studio already accepted.
A queued operation runs the model the studio recorded when it accepted the request. Another operation that switches the workspace model while this one waits changes neither the run nor the recorded model.
Shutdown closes admission before it stops the run in flight: new requests are refused, queued ones are cancelled, and their waiters end. Without that, the finishing run's wake would hand the slot to the queue while models and storage are being released.
A request is reserved before its worker thread exists. When that thread cannot start, the operation ends as failed and answers `503`, so the slot does not stay taken.
The operation store retains bounded metadata and results. It keeps completed items after cancellation or failure. Active batches expose their manifest and completed item URLs.
A browser batch carries its operation ID in each continuation. A 30-second lease applies only between requests.
An active engine call never expires through that lease. API batches need no continuation requests.
The page polls shared state, imports results with stable identities, and preserves unsent prompts during model changes.
Browser libraries and presentation preferences stay in IndexedDB and local storage. See [API.md](../API.md) for the public contract.

The UI clips overlong Drama-3 reference picks to the first fifteen seconds at the native reference rate. It clears copied transcripts after an actual trim and retries normalization against changed capabilities before committing a pending decode. References restored while globally locked are reconciled on unlock. API clients trim explicitly, so the reference transcript can match the chosen excerpt.

An LTX Generate request enables the engine's separate Gemma-3 prompt-enhancement pass unless it sends `enhance: false`; the page always sends true. Text generation uses the native CLI flag; image-conditioned generation uses a Studio child to forward `args.images[0].path` into Gemma’s vision tower through `mlx-vlm`. Audio-conditioned generation calls the same enhancement helper before the a2v pipeline, because the pinned audio parser lacks that flag. This pass finishes and frees its model before video loading. Video Rewrite now uses the same native Gemma 3 strategies through `video/gemma3/Gemma3PromptRewriterGateway`, injected separately from the Image rewriter. A bounded, session-local Gemma adapter cache remembers 128 exact enhanced outputs and the first reference PNG digest (or no reference). A subsequent single or batched Generate with the same prompt and first reference image skips duplicate enhancement; changed text or conditioning triggers enhancement again. Edit adapter prompts are unchanged. Studio’s image-aware driver retains the engine’s native I2V instructions and sampling settings, but uses `mlx-vlm` to read the first attached reference. Later keyframes remain generator inputs. Eligible Generate batches run enhancement in one separate child before the video child. Auto keeps per-item execution for the measured enhanced two-item 1920×1088, 17-frame, 24-fps text regression; the guard does not extend to another item count, duration or conditioning mode. It groups prompts by checkpoint and text/image strategy, holds only one enhancement model at a time, and frees each group before loading the next. It preserves each item’s seed and native enhancement strategy, writes effective prompts and resolved random seeds back to a temporary manifest, then exits. Video encoding therefore sees enhanced prompts, without a second enhancement pass, and the enhancer process cannot hold accelerator allocations while video loads. The existing geometry/memory planner selects video reuse; otherwise the video child renders sequentially with cleanup between clips. Mixed Edit batches retain per-item execution. The whole enhancement phase has one hour to finish; validated render-start events reset the per-clip timeout. Cancellation stops the currently owned child and keeps clips already published.

On CUDA, LTX-2.5's enhancer is the checkpoint's own Gemma 4 E2B, a component of the video pipeline, so it stays resident in the video child. `video/cuda/ltx_2_5/Ltx25CudaRewriter` sends Rewrite to that child as one more request, and the backend and the rewriter share the child through the studio's `ModelServices`. The rewriter names that backend through `PromptRewriterGateway.resident_in`, so the rewrite use case claims the video model instead of freeing every model, and frees it as a failed run would when the rewrite fails or is cancelled. A rewriter that runs as a model of its own returns None and keeps the old order. The backend remembers the 128 latest prompts the enhancer wrote, with the first keyframe's digest, and sends `enhance: false` for one of them, as the Gemma 3 cache does on MLX.

Inactive workspace controls are disabled fieldsets. Hidden Voice or Video numeric constraints therefore cannot prevent native Image form submission. Voice validates supported numeric limits in its own Generate reason before submitting; Drama-3 remains at a 2048 default and a supported range of 64–2048.

Startup uses the same model-list policy for Image, Video, and Voice. The shipping configuration offers one default per workspace; `--all-backends` passes each registry as its workspace visibility override. Optional models are constructed lazily and still require installed weights before use. Custom visible lists can expose a subset.

Drama-3 bounds its active-generation wired-memory limit by MLX’s recommended working set and 75% of physical RAM. It synchronizes and restores the previous process limit on success or failure; idle models remain reclaimable. Cancellation terminates the child. Sampling and precision are unchanged.

The shared operation bar is the sole global status readout for Image, Video, Voice, and Rewrite. It occupies an explicit grid row below the header and remains visible on mobile. It separates phase, model/item, elapsed time, and cancellation. Unknown totals remain indeterminate; active percentages stay below 100%. The Image preview reads aggregate operation counters independently of the legacy per-image poll used to learn timing. Per-operation display progress never decreases, including item transitions and temporary missing counters.

The composition root injects the bounded active-memory scope into the official Qwen Turbo gateway. The scope covers Generate, Edit, and batch prompt preparation, synchronizes outstanding MLX work, and restores the prior wired limit in nested cleanup even if synchronization fails. Other Image backends keep their existing memory policy. Both Image Cancel controls arm the native input-restoration lifecycle for the submitted draft. Shared-bar cancellation always targets the displayed operation ID; draft matching prevents a stale snapshot or an API request from restoring a different native draft.


Local experiment evidence and research notes live outside the checkout. The repository
keeps product setup, API documentation and measured conclusions, rather than raw reports.
The `reports/` and `research_notes/` ignore rules prevent accidental reintroduction.


Layout to Render declares adapter-specific image bounds separately from Edit's normal zero-image mode.
The controller validates one first-frame look image and the browser uses the same declared bounds.
Its dedicated MLX child preserves virtual reference time -1, uses ancestral sampling and reapplies
conditioning in both stages. It loads the LTX-2.5 v1_0 spatial upscaler explicitly and refuses missing
weights/config; the pinned IC-LoRA loader otherwise looks for v1_1 and silently keeps random weights.
Existing single-stage effects retain their sampling paths. The external engine checkout is not patched.

## Music

Music owns separate `MusicJob`, `MusicResult`, `MusicCapabilities`, catalog and gateway ports,
controller and run/switch use cases. Its model packages live under `gateways/music/<id>` and
are independent of speech model packages. `gateways/stdio_child.py` is the shared JSON
pipe process helper, used by both media. Music shares the operation reservation, non-queueing
engine lock and model residency map. All model IDs, including Music, are globally reserved.
The current plugin SDK still extends Image, Video and Voice only.

`StdioChild` allows 30 minutes for startup and 60 minutes for each request by default.
Its constructor accepts positive finite deadlines for an engine that needs different bounds.
A timeout kills and reaps only the process group that the child owns.
Every request ends its cancellation watcher, including failed exchanges and failed cancellation callbacks.
Studio closes its GPU worker after releasing models and rewriters.
In-process model cancellation still depends on engine cooperation.

YuE2 runs in an isolated pinned child, uses local generator and decoder weights, and preserves
48 kHz stereo. Music operations retain audio separately from score/configuration metadata.
Ordered batches run sequentially and retain each completed result. Browser storage uses one
record per song, so tabs do not replace each other's whole galleries. No speech script splitting
or mono-reference normalization is applied. The Music workspace and its controls are separate
from Voice; keyboard submission uses the active workspace.

ACE Music v1 Flash adds live PCM stream events between its child and the server, an in-memory
NDJSON stream buffer for active Music operations, FLAC export in memory, a versioned plan
document, the pinned example prompt library, ABC score transforms and score-level mashup, and
bounded in-memory completed-session retention for time and score-prefix retakes. The child
accepts request-scoped event lines before its terminal reply; `StdioChild` delivers those events
to the caller and keeps them out of failure text. Stream chunks, retained retake sessions and
stream buffers stay in memory. A private stream and every new Music export route use the same
viewer check as the result route. Loop depth is set per request and reloads the language-model
pipeline when it changes.

A song downloads as a tagged MP3 in the tab. `web/lib/mp3.js` decodes the WAV through Web Audio,
resamples to 48 kHz stereo, encodes with lamejs from the CDN, and writes ID3v2.3 frames for the
title, genre, artist, year, style and length. The genre comes from the style preset stored with
the song; a style with no preset gets no genre. If the encoder cannot load, the WAV is saved and
the page says so. The score preview engraves at the pane's width up to a 900 px staff, so the
paper keeps the page's width and the notes stay a readable size; the page is as tall as its
notation and scrolls only when the score is longer than the pane. A width change re-engraves it.

### Private result storage

`InMemoryOperationGateway` keeps public results in memory for ten minutes after completion.
The count and byte limits never evict the newest finished public result, so a caller that just watched a run succeed can still fetch it; age still ends it. A record that kept no result does not count as newest, so a cancelled waiting request cannot evict the run it was waiting behind.
It delegates private media to `EncryptedResultGateway`, which stores authenticated ciphertext in a local SQLite database.
The composition root supplies the private storage folder. An exclusive file lock prevents concurrent recovery or deletion.
The `--private-results-dir` option selects another folder. Stub servers and tests use isolated storage by default.
A separate key derives from the original caller key for each operation. The authentication hash cannot decrypt results.
Only active operations retain derived keys in memory. The server stores no encryption keys on disk.
Redacted metadata permits operation discovery after restart. Private errors use generic text in the disk record.
Private downloads remain readable until explicit deletion or one hour after completion.
The HTTP server checks expiry once per minute during its idle loop, using a monotonic deadline.
The standard HTTP loop still wakes every half second. Requests check expiry before returning retained data.
Startup also removes expired private results.

Shared browser polling uses one timer after each completed request.
Visible idle tabs poll every five seconds. A busy server or local run selects a 350-millisecond delay.
Changes to local run controls trigger a status refresh before the server reports the new operation.
Hidden tabs cancel the timer and refresh immediately when visible.
The worker and model lifecycle keep their existing behavior.

## App-wide memory settings

`StudioSettingsGateway` holds the shared memory policy. `ResourceAdmission` reads
it on each request; `JsonApi` reads and updates the same instance. The production
JSON driver persists only preferences through an atomic replacement; embedded
and stub instances use an isolated in-memory gateway. The page has no independent
policy in local storage. `require_memory_estimate` defaults to false. Disabling it
skips the free-memory check, including checks against known estimates. It does not skip the
refusal of a request the calibrated machine can never hold.

The `[memory]` table selects the model release policy. `immediate`, the default, frees
the previous model when another one runs or when the page leaves its workspace.
`boundary` keeps loaded models in load order and frees the oldest first, and only when
the next model's `resident_gib` would take the total past `boundary_percent` of physical
memory. A provider declares `resident_gib` from its weight size; a model without one is
never kept. The boundary covers retention only: `ResourceAdmission` still checks each
run's peak against free memory and keeps its 8 GiB system reserve. For a model that is
loaded already, admission subtracts its `resident_gib` from the peak, because free
memory excludes a loaded model and the measured peak counts it again; the run pays
only for what it allocates on top of the weights it holds. With the memory check on, a run
that does not fit may release another loaded model for its own peak, expendable components
first and then the oldest; it measures the headroom again after each release and stops
once the budgets of the models still loaded could not cover the shortfall. One model can
return nothing while the next holds enough, so a release that returns nothing ends the
loop only when a loaded model without a budget leaves no bound. With the check off, it frees only
expendable components. A declared budget is an upper bound, so admission uses it only to
decide whether a release could help: a run is admitted by the measured headroom after the
releases, never by a budget. A loaded model with no budget leaves that bound unknown,
so admission tries its release rather than refusing the run, unless the run needs more
than the machine holds. A request for a loaded model pays its full peak when the model
declares no credit, so it can be refused for the weights it holds. Then, and only when no
other model is left to release and the model's budget above its credit could cover the
shortfall, admission releases that model too and the run loads it cold. A run that fits
warm keeps it, and a run that could not fit even cold is refused with it still loaded.
The budget is an upper bound: an 8-bit Qwen Turbo returns about 7.5 GiB against its
27.94 GiB budget, so a release can still end in a refusal on the measured headroom. That
costs one reload of the model the next run loads anyway, and the other models released
before it stay released. `ReleaseModelUseCase`
takes the conditional path for a workspace leave and the unconditional one for
`POST /api/v1/memory/release` and asset removal. `/api/v1/studio` reports the policy,
the boundary, and the resident model IDs.

`l4_frameworks_and_drivers/connect.py` owns the phone transport. `ConnectTransport` is
the port; `DumbpipeTransport` runs the bundled `openimagine-pipe` binary with an
owner-only identity file. The binary is precompiled, one build per platform, and lives
in `l4_frameworks_and_drivers/bin` under a name that names the platform;
`connect.dumbpipe_path` overrides it. The ticket is a
bearer credential, so the server logs neither it nor the identity. The terminal prints
the pairing QR on automatic start. Settings can start or stop the listener during a run,
and New code rotates the identity only while the listener runs. A preflight failure stops the studio on automatic start,
so it cannot stay on in a broken state. A Tailcat adapter can implement the same port
without moving the app.

The desktop's pairing controls are limited to the loopback operator while phone access
is stopped. `enrollment.py` opens a short-lived TLS listener on the local network.
The phone pins its certificate from the QR code. Only the first claim gets a receipt.
Approval binds the scanned device key to the listener and records the public key beside
the host identity. The phone presents its receipt to fetch its existing-format connection
details. The pairing listener never forwards studio traffic.

### Download ownership and cleanup

Each built-in provider declares its model assets in its own `storage_assets.py`, exposed
through `ModelProvider.storage_assets`; declarations do not load engines. Dedicated
cache roots outside the shared model/engine directories are declared through the
provider's `storage_roots`, so L4 wiring never names a concrete model. The L3 model
catalog collects these declarations and protects configured installed-plugin checkpoint
paths. The plugin API currently has no removable-asset ownership contract.

A provider whose run starts a PEP 723 script declares it through
`ModelProvider.environments`, with the Python its run passes to uv. Readiness asks uv, offline
and without building, whether that environment would run as it is. Storage never lists an
environment, because uv keys it on the script's path and several models can share one.

L2 inspection/removal use cases enforce shared ownership, runtime opt-in, preview revision
and idle engine residency. The L4 storage gateway performs generic filesystem/cache I/O:
managed-root checks, configured LoRA/private-result protection, symlink and overlap protection, inventory fingerprints and Hugging
Face reference-aware deletion. It contains no concrete model IDs. Runtime and weight
ownership stays with each integration. The page's Settings modal presents browser
preferences separately from app-wide generation policy and server storage.
