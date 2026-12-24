# Model plugin contract — API version 1

Open Imagine discovers installed distributions using Python's
[entry-point specification](https://packaging.python.org/en/latest/specifications/entry-points/).
It does not scan arbitrary folders or modify its own source. Discovery reads metadata;
only explicitly visible plugins are imported. `--all-backends` makes all installed models visible.

| Workspace | Entry point group | Public types | Gateway |
|---|---|---|---|
| Image | `open_imagine.models.image` | `studio.plugins.image` | `ImageBackendGateway` |
| Video | `open_imagine.models.video` | `studio.plugins.video` | `VideoBackendGateway` |
| Voice | `open_imagine.models.voice` | `studio.plugins.voice` | `VoiceBackendGateway` |
| Language (POC) | `open_imagine.models.language` | `studio.plugins.language` | `LanguageModelGateway` |

Each entry point resolves to `studio.plugins.GatewayModelRegistration`. A video model that runs an LTX pack
on the studio's own engine resolves to a `studio.plugins.video.LtxCheckpointRegistration` instead. See
[LTX checkpoints](#ltx-checkpoints). An image model that runs a Qwen-Image-2.1 checkpoint on the studio's
own engine resolves to a `studio.plugins.image.QwenCheckpointRegistration`. See
[Qwen checkpoints](#qwen-checkpoints). The `GatewayModelRegistration` frozen record has:

| Field | Contract |
|---|---|
| `capabilities` | The corresponding media capability record; `backend_id` equals the entry point name. |
| `create(context)` | A cheap factory returning that media's gateway with exactly the declared capabilities. With `loras`, the gateway returns `context.capabilities` instead. |
| `rewriter(context)` | Optional Image/Video `PromptRewriterGateway` factory. Omit to hide Rewrite. |
| `api_version` | `1`. Unsupported versions fail at startup with the plugin's name. |
| `loras` | `True` to offer the LoRA tables of the plugin's section. Video only. See [LoRA tables](#lora-tables). |

Wrong media types, missing dependencies of a visible plugin, conflicting IDs, invalid factories,
and changed capability records produce named startup errors. Hidden plugin code is not imported.
Stub mode imports the declaration but calls neither its gateway nor rewriter factory.
A declaration must therefore import no model engine or load any weights.

A language model writes prompts for the Prompt Assistant. It exports a `GatewayModelRegistration`
with `LanguageCapabilities`, or a data-only `studio.plugins.language.MlxLanguageCheckpointRegistration`
that runs on the studio's mlx-vlm runtime. See [Prompt Assistant](prompt-assistant.md#model-plugin-contract).

## Terms and compatibility

A **plugin package** is an installed Python distribution. It may export several
**model registrations**, one per selectable model. A **backend gateway** implements
Studio's execution contract; a **runtime** is the library or owned process that
performs inference. A **checkpoint** is a set of weights used by an existing runtime.
A registration is data and factories, never an already loaded model.

`GatewayModelRegistration` supplies a backend factory. `QwenCheckpointRegistration`
and `LtxCheckpointRegistration` describe weights for a host-provided runtime.
`ModelFactoryContext` supplies immutable settings and the cancellable process driver.
`ModelRegistration` is the union of the three registration records.

API version 1 remains supported. `ModelPlugin`, `PluginContext`, `QwenCheckpoint`
and `LtxPack` remain identity aliases of the canonical records, and
`studio.plugins.audio` re-exports `studio.plugins.voice`. The legacy
`open_imagine.models.audio` group is still discovered as Voice. Register an ID
under one group only: declaring the same ID in both groups is a duplicate error.
The `plugins/open-imagine` directory holds the agent skills for Claude Code and Codex. They
add no model to the server and do not use this contract. Integrations maintained in this
repository ship as built-ins. The package under `examples/sample_models/` contains
CPU demonstrations only; checkpoint declarations below illustrate the SDK without
registering additional real models from the examples package.

## Gateway lifecycle

Implement `capabilities`, `run`, `release`, and Image/Voice `load`. Constructors, factories and
`capabilities()` must be lightweight. `load()` is idempotent. `run()` may lazily call it.
`release()` returns all owned model memory and tolerates repeated calls. A released gateway
must be able to load again. Never start a second independent GPU worker or operation queue.

Image methods execute on Studio's model thread. Video and Voice use their existing execution
paths; an adapter that requires thread affinity must confine its own engine calls. Studio
reserves the common operation lock and releases the previous model's residency before a run.

Report actual `(step, total)` through Image/Voice progress callbacks, and `(step, total, seed)`
for Video. Do not invent progress during loading or save. Observe cancellation at step boundaries
and raise `studio.plugins.<media>.Cancelled`. Owned subprocesses must terminate on cancellation;
`context.run_process` provides that behavior. Map expected engine failures to `InvalidJob` or
another public Studio error with a useful message, without publishing partial output as success.

Batch policy remains in Studio. Image/Voice can override `prepare_batch` to share preparation.
Video can override `run_batch` for engine reuse or use its ordered sequential fallback. Preserve
item order, per-item seeds, cancellation and completion callbacks. Respect the advertised batch limit.

## Inputs and outputs

| Media | Input | Output |
|---|---|---|
| Image | `ImageJob`, options, PNG reference bytes | `ImageResult` with encoded PNG bytes, dimensions, seed and steps |
| Video | `VideoJob`, geometry/timing, image/audio/clip conditioning | `VideoResult` with encoded MP4 bytes and actual output settings |
| Voice | `SpeechJob`, options, mono WAV references | `SpeechResult` with encoded WAV bytes, seconds, sample rate, seed and steps |

Use each media's existing mode and parameter contract. Plugin version 1 adds models to the
current workspaces; it does not inject arbitrary HTML, add a fourth media type, or invent new
operation schemas. Video exposes its current geometry, timing, seed and conditioning controls;
engine-specific fixed values can come from plugin configuration. Image and Voice options are
validated against the selected model's declared parameter specs. Existing form controls apply
where supported; additional custom UI widgets require host support.

The HTTP API remains unchanged. Select the installed backend ID in ordinary requests,
inspect `/api/v1/studio` first, and use `/api/v1/operations` for batches and shared status.
A missing rewriter is model-specific. A video `GatewayModelRegistration` never inherits LTX's Gemma rewriter.
An LTX pack does, because it runs on the LTX engine. A Qwen checkpoint takes the Qwen rewriters
when its section names them.
Automatic native enhancement inside generation is the model gateway's responsibility.
`job.enhance` is false when a Generate request sends `enhance: false`, and for every Edit. Then
leave the prompt as it is.

## Fast mode

A video model can offer Fast mode. Set `fast_mode=True` on its `VideoCapabilities`, and read
`job.fast_mode` in `run`. The page's note under the switch describes the LTX-2.5 float16 path.
If your Fast mode works another way, also set `fast_mode_note` to one sentence that says what
it changes. The page and the guide then show that sentence. The page translates it under the
label key `label.fastmode.<backend_id>`, and shows the English when no translation exists.

## LoRAs

A model can offer LoRAs. Declare them on the capability record: an image mode declares
`loras` and `max_loras` on its `ModeSpec`, and a video model declares them on its
`VideoCapabilities`. Each entry is a `studio.plugins.<media>.Lora`.

| Field | Contract |
|---|---|
| `id` | Lowercase letters, digits and underscores. Requests name the LoRA by this id. |
| `label` | The name the page shows. |
| `strength` | The strength an API request gets when it names the LoRA without one. The page starts every slider at 0. |
| `min_strength`, `max_strength`, `strength_step` | The range that the host accepts and the slider offers. It must reach 0 and go above it: 0 is off. |
| `recommended` | Optional `(low, high)` inside that range. The page shows it as a suggestion. |
| `trigger` | Optional words that the LoRA was trained on. |
| `hint` | Optional sentence under the slider. |

A declaration names no file. The gateway maps each id to its own weights, so a path never
reaches the page, the API or the operation record. Keep the files in the plugin's
configuration, and resolve them in `load` or `run`. A `loras` list of tables in the plugin's
section gets the same rule as the built-in models: the host resolves each entry's `path` from
the configuration file, and `context.settings` holds the absolute path.

### LoRA tables

`loras=True` opts into Studio's common table schema; it is not a universal LoRA
weight format. The host parses configuration and publishes choices. Your runtime
must validate and load compatible tensors and report unsupported formats clearly.
For a different schema, omit this opt-in and read your own resolved settings.

A video model can leave its list of LoRAs to the person who runs it. Declare `loras=True` on
the `GatewayModelRegistration`, and declare no LoRAs on the capability record. The host then reads the
`[[<backend_id>.loras]]` tables of the plugin's section, with the rules of a built-in video
model in [the configuration reference](configuration.md#loras). It offers them on the record,
also in stub mode. The factory gets two more fields in its context:

| Field | Contract |
|---|---|
| `context.capabilities` | The declared record with the LoRAs of the tables and their `max_loras`. The gateway returns it from `capabilities()`, or the studio stops at start. |
| `context.lora_paths` | A read-only map from each LoRA id to the absolute path of its file. |

A plugin without `loras` gets `None` and an empty map. The host does not read its tables and
leaves them in `context.settings`.

The host does not check that a file is on disk, so the stub starts without the files. The
gateway checks the file at the run, and refuses a missing file by its id, not by its path.

The host checks each request before the run. It refuses an unknown id, a repeated id, a
strength outside the LoRA's range, and more picks than `max_loras`. The job then carries the
picks as `job.loras`, a tuple of `LoraUse(id, strength)`, in the order of the request.

The trigger words go after the prompt, unless the prompt holds them already. Who adds them
depends on the media:

| Media | Who adds the trigger words |
|---|---|
| Image | The host. `job.prompt` holds them. Do not add them again. |
| Video | The gateway, with `studio.plugins.video.with_triggers`, after its own prompt enhancement. |

Video differs because a video gateway enhances the prompt itself, and an exact Rewrite output
must still match. Either way, the result records the prompt the request sent.

An image batch takes one LoRA set for each mode, because an engine builds its model with one
set. The host refuses a batch whose items in one mode pick different LoRAs.

Two more rules apply to video only:

- A video model applies one LoRA set to a whole batch, because a batch may keep one loaded
  pipeline. The host refuses a batch whose items pick different LoRAs.
- Set `loras_with_audio=True` only if the engine applies LoRAs to an audio-conditioned clip.
  If it is false, the host refuses LoRAs with an audio track, and the page holds the picks.
  A `VideoMode` can set its own `loras_with_audio`; without it, the mode takes the model's.
- A mode that declares a drive track and an audio reference names `default_audio_role`, the
  role of a track sent without one. Without it, the record fails to build.

The example package declares neutral LoRAs that shift the color of its output, so a pick has
a visible result without a trained model.

## LTX checkpoints

A video plugin can run an LTX pack on the studio's own engine, and bring no engine of its own.
A pack is a folder of weights in the layout of `dgrauet/ltx-2.5-mlx-q8`, such as a finetune.
The entry point exports a `studio.plugins.video.LtxCheckpointRegistration` record in place of a `GatewayModelRegistration`:

```python
from studio.plugins.video import LtxCheckpointRegistration

plugin = LtxCheckpointRegistration(backend_id="acme_pack", name="Acme pack", family="ltx25")
```

| Field | Contract |
|---|---|
| `backend_id` | Equals the entry point name, as for a `GatewayModelRegistration`. |
| `name`, `description` | What the page shows. A blank description gets one from the family. |
| `family` | `ltx25` or `ltx23`, the base model of the weights. It sets the keyframe path, and whether `edit` and `fast_mode` are allowed. Both families have the same sizes and frame rules. |
| `precision` | The label for the precision of the weights, `int8` by default. It does not change how the engine loads the pack. |
| `edit` | Offers the LTX-2.5 effects. Only an `ltx25` pack can set it. |
| `audio` | Lets Generate take an audio track. |
| `fast_mode` | Offers the LTX-2.5 float16 path. Only an `ltx25` pack can set it. |
| `api_version` | `1`, as for a `GatewayModelRegistration`. |

The host checks the record when the plugin loads. A text field that is not text, or a switch
that is not `True` or `False`, stops the studio at start with the plugin's name.

The host builds the model as it builds `ltx_2_5` and `ltx_2_3`. The model uses the same
runner, prompt enhancement, Rewrite and LoRA tables. Its settings go in its own section, and the
engine settings, such as `cli_path`, stay under `[mlx_video]`:

```toml
[acme_pack]
pack_dir = "~/models/acme-pack"

[[acme_pack.loras]]
id = "acme_motion"
label = "Motion"
path = "~/models/loras/acme-motion.safetensors"
```

A pack differs from the base packs in these ways:

| Item | Rule |
|---|---|
| Looks and templates | A pack offers none. They were sampled on the base packs only. |
| `edit`, `audio`, `fast_mode` | Off by default. Turn one on after you try it on the pack. |
| Missing folder | A run refuses it before the engine starts, and names the pack by its id. Without the check, the engine stops with an error about a Hugging Face repo id. |
| Folder name | The server log names the path. The page, the API and an engine error that quotes the folder name the pack by its id. |
| Batch reuse | The reuse profiles, and the one shape that the base pack runs clip by clip, were measured on `dgrauet/ltx-2.5-mlx-q8` only. A pack takes neither. With `batch_policy = "auto"`, an enhanced pack batch shares one enhancement pass, then renders its clips one by one in one process. |
| Platform | A visible pack needs MLX, as the built-in models do. |

The studio does not check `pack_dir` at start, so `--all-backends` and the stub work without it.
A run names the setting when it is missing.

## Qwen checkpoints

An image plugin can run a Qwen-Image-2.1 checkpoint on the studio's own engine, and bring no
engine of its own. A checkpoint is a folder of weights in the mflux layout, such as a finetune
whose transformer replaces the base one. The entry point exports a
`studio.plugins.image.QwenCheckpointRegistration` record in place of a `GatewayModelRegistration`:

```python
from studio.plugins.image import QwenCheckpointRegistration

plugin = QwenCheckpointRegistration(
    backend_id="acme_qwen",
    name="Acme Qwen",
    scheduler="linear_quadratic",
    generate_sampler="euler_ancestral",
    steps=(12, 8, 40),
)
```

| Field | Contract |
|---|---|
| `backend_id` | Equals the entry point name, as for a `GatewayModelRegistration`. |
| `name`, `description` | What the page shows. A blank description gets a default one. |
| `scheduler` | `linear`, mflux's own sigmas with the base model's shift, or `linear_quadratic`, ComfyUI's sigmas with no shift. `linear` by default. |
| `generate_sampler` | `euler`, or `euler_ancestral`, ComfyUI's rectified-flow Euler ancestral. Ancestral needs `linear_quadratic`. An edit always samples Euler on the same sigmas, because the edit engine has no other loop. |
| `steps` | `(default, minimum, maximum)`, for both modes. `(40, 1, 100)` by default. An edit never goes below 2 steps, because mflux refuses an edit of one. |
| `generate_size` | The default Generate size, one of the Qwen sizes, such as `"1024x1536"`. An edit matches its reference. |
| `max_edit_references` | 1 to 10. 10 by default. |
| `api_version` | `1`, as for a `GatewayModelRegistration`. |

The host checks the field types when the plugin loads, and the values when it builds the model.
A wrong one stops the studio at start with the plugin's name.

The host builds the model with the two engines that `qwen_image_2_1` drives, and gives it the base
model's config. Its settings go in its own section. The section takes `quantize`, the LoRA
tables, and the two Rewrite models as the built-in Qwen sections do:

```toml
[acme_qwen]
model_dir = "~/models/acme-qwen"
quantize = 8
rewrite_generate_model = "Qwen/Qwen-Image-2.1-PE-T2I"
rewrite_edit_model = "Qwen/Qwen-Image-2.1-PE-I2I"

[[acme_qwen.loras]]
id = "acme_detail"
label = "Detail"
path = "~/models/loras/acme-detail.safetensors"
modes = ["edit"]
```

A checkpoint differs from the built-in Qwen models in these ways:

| Item | Rule |
|---|---|
| Guidance | Fixed at 1. The form offers no guidance or negative prompt. |
| Generate reference | Offered on both schedules, with Strength. On `linear_quadratic` it keeps little of the reference. That schedule holds its sigmas near 1 for half the run, so the default strength of 0.4 starts at sigma 0.98, almost pure noise. On `linear` at 1024 x 1024, 0.4 starts at 0.77. |
| Looks, templates, region marking | A checkpoint offers none. They were sampled on the built-in models only. |
| Estimate | None. A cost fit is measured on the checkpoint's own weights, so the page shows no time. |
| Folder | It holds `transformer`, `vae` and `text_encoder` weights, `processor/tokenizer.json` and `text_encoder/model.safetensors.index.json`. An edit also needs `config.json` in each of the three weight folders, and `processor/preprocessor_config.json`. A text-to-image export does not write them, so its folder can generate but not edit. A part can be a link to the base snapshot. The host never writes into the folder. |
| Missing folder or part | A run refuses it before the engine loads, and names the parts. Without the check, a blank path would load the base model and give an image with no error. |
| Folder name | The server log names the path. The page, the API and an engine error that quotes the folder name the checkpoint by its id. |
| Platform | A visible checkpoint needs MLX, as the built-in models do. |

With the base model's own folder and the `linear` schedule, a checkpoint draws what `qwen_image_2_1`
draws. The studio does not check `model_dir` at start, so `--all-backends` and the stub work
without it.

## Process context

`ModelFactoryContext.settings` contains a copy of that model's `studio.toml` section, with paths
resolved using the same rules as built-ins. The plugin owns the keys of its section: the studio
refuses an unknown key in a built-in model's table, but it checks no key in a plugin's table. A
plugin that wants a misspelled key refused checks its own settings in its factory. `ModelFactoryContext.run_process` takes a command list,
optional `cancelled` and stderr `consume` callbacks, and keyword arguments including
`timeout_seconds`, `environment`, and required `failure_message` (a callable accepting `(return_code, recent_lines)` and returning an error message).
It returns no value; use temporary files for binary output, as the example Video gateway does.
The host owns process termination, not engine-specific output parsing.

For an engine that keeps private inputs and results in memory, pass `input_bytes` and
`consume_output` instead. The driver writes input and drains binary stdout concurrently,
while `consume` continues to receive stderr. Both options are optional. Set
`terminate_group=True` to start an owned process session and stop its group on cancellation,
timeout or a consumer error. The built-in H3 integration uses this path, so its prompt and media need no files.

An Image model whose engine must read its inputs from files sets `private_operations=False` in its
`Capabilities`. The API then refuses a request that sends `X-Studio-Private-Key` for that model.

## Compatibility and installation

API version 1 identifies this contract independently of the plugin package's version. Install
plugins into the environment running Studio, for example with `uv run --with <package> studio`.
Restart after installing or updating. Existing built-in IDs, configuration and default model
visibility remain unchanged. Plugin-only configurations do not inherit the built-ins' MLX platform gate;
a plugin owns its engine/platform checks at runtime. An LTX pack and a Qwen checkpoint are the
exceptions: they run on the built-in engines, so they take the gate. This does not remove the host package's own installation
requirements.
