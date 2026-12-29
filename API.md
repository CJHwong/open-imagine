# Open Imagine API

The API and page use the same controllers, model checks, model preparation, and shared model memory.

With memory checking enabled, Open Imagine requires a calibrated estimate and enough available memory.
It keeps an 8 GiB reserve for the operating system.
With memory checking disabled, Open Imagine skips the free-memory check.
Acceptance does not guarantee enough memory. Model validation and the shared operation lock still apply.
With memory checking on or off, Open Imagine refuses with `400` a request that the calibrated machine can never hold. Today only LTX-2.5 has such a figure, on the 64 GiB Apple M5 Pro with the pinned `dgrauet/ltx-2.5-mlx-q8` pack in a folder the pinned download filled (docs/how-to/set-up-models.md). A hub id in `model_ltx25` has no figure, even this pack's, because the download takes the repository's latest commit. The figure carries the measured line past the largest clip measured, so it is an estimate, not a measured peak. A generate is refused when that figure passes the machine's memory less the 8 GiB reserve, for example 1920 x 1088 at 273 frames or more. The refusal comes at submit, before a queue slot, and again when a queued request starts. Another Mac, another SoC or another pack has no figure: the request runs, `unmeasured` when the check is on.
Qwen remains at full precision. Selecting a model does not load its weights.
Official Qwen Turbo temporarily raises the MLX wired-memory budget during Generate, Edit, and batch prompt preparation, bounded by MLX’s recommended working set and 75% of physical RAM. It synchronizes outstanding work and restores the previous process limit after success, failure, or cancellation. This internal memory policy also applies to UI requests; it adds no request parameter and changes no sampling settings.

The server checks trusted Host values on every request. Explicit `--allow-origin` entries also identify trusted proxy hosts.
This check does not authenticate remote callers. Open Imagine still has no login.
Form and JSON bodies have a 64 MiB limit. Raw image imports have the same byte limit.
Reference images also have a 64-megapixel limit before pixel decoding.
Body reads have a 30-second deadline. Invalid lengths, unsupported transfer encoding, and incomplete bodies return client errors.

## Discover controls

Read `GET /api/v1/studio` before a run. It describes the selected image, video, Voice, and Music models.
Each capability record declares its supported modes and controls.
These can include sizes, limits, Looks, templates, and effects.
Read the chosen model's `templates` before drafting a request, even when you use a custom prompt.
Image and Voice publish the list on each mode. Video and Music publish it on the model.
An empty list means the model or mode offers no templates. Music uses style, lyrics and scores.
The rendered API reference is at `/api/docs`, with endpoint search and request examples.
The complete OpenAPI document remains at `/api/v1/openapi.json`.
The rendered view loads a pinned Swagger UI asset from a CDN.

| Action | Route |
|---|---|
| Read shared status and recent operations | `GET /api/v1/state` |
| Check that the studio answers, and read its host name | `GET /api/v1/health` |
| Start an asynchronous operation | `POST /api/v1/operations` |
| Read one operation | `GET /api/v1/operations/{id}` |
| Read its output | `GET /api/v1/operations/{id}/result` |
| Cancel that operation | `POST /api/v1/operations/{id}/cancel` |
| Select an image model | `POST /api/v1/images/backend` with `{"backend":"qwen_image_2_1_turbo"}` |
| Read Music controls | `GET /api/v1/music/capabilities` |
| Read another Music model without selecting it | `GET /api/v1/music/backends/{id}` |
| Select a Music model | `POST /api/v1/music/backend` with `{"backend":"yue_2"}` |
| Read Music score and metadata | `GET /api/v1/operations/{id}/metadata` |
| Select a video model | `POST /api/v1/videos/backend` with `{"backend":"minimax_h3_flash"}` |
| Release model memory | `POST /api/v1/memory/release` |
| Read rewrite progress | `GET /api/v1/rewrite/state` |
| Check an image request and estimate its time | `POST /api/v1/images/plan` |
| Check a video request and estimate its time | `POST /api/v1/videos/plan` |

Existing synchronous generate, edit, rewrite, progress, and cancel routes remain available.
A synchronous image request returns JSON with base64 PNG images. A video request returns MP4 bytes.
A video stub returns JSON metadata instead of an encoded file.

## Start and observe work

```sh
curl -sS http://localhost:8765/api/v1/operations \
  -H 'Content-Type: application/json' \
  -d '{"kind":"video","backend":"minimax_h3_flash","prompt":"A red sailboat crosses calm water. Fixed camera.","width":512,"height":288,"num_frames":73,"frame_rate":24,"seed":7}'
```

The response uses status `202` and names the operation with `id`.
Use that ID in the status, result, and cancel routes.
Image operations use `kind: "image"`. Prompt rewrites use `kind: "rewrite"` and `workspace: "image"` or `"video"`.

| Operation status | Meaning |
|---|---|
| `queued` | The request waits for the active operation. Read `queue_position`. |
| `running` | The server prepares the model or runs it. |
| `stopping` | The server has accepted cancellation and waits for the engine to stop. |
| `succeeded` | The complete output is ready. |
| `failed` | The operation failed. Read `error`. |
| `cancelled` | Cancellation ended the operation. Partial images can remain available. |

Wait for `succeeded` before treating a video as complete.
A finished video reports `width`, `height`, `num_frames`, `frame_rate` and `duration`, as delivered. Read `duration` for its length: a clip whose rate varies, such as an extended 29.97 fps source, reports `frame_rate` rounded to a whole number, and `num_frames / frame_rate` is then wrong.
The sampler can reach its last step while decoding and saving continue.
The page shows at most 99% during this interval.

One operation runs at a time, and later ones wait in a queue. See "Queue several jobs".
A stale cancellation returns `409` and cannot stop a newer operation.
A run never downloads, packs or builds a model. A run for a model that is not prepared returns
`409` with a reason that names the fix, before any queue slot is taken. See "Prepare a model".
That answer carries `"code": "model_not_ready"` and the model's id in `backend`, so a program can
prepare that model and send the same request again without reading the sentence. The page does
exactly that on a model's first run. When Open Imagine is busy, its `409` carries no `code`.
An accepted asynchronous request can fail later. Read its terminal status and error.

`GET /api/v1/state` carries `studio_revision`, a digest of its `studio` block. Send it back as
`GET /api/v1/state?studio=<revision>` and the answer leaves out `studio` while that revision is
current. A stale or missing revision returns the whole block. A poller saves most of each answer
this way, because `studio` lists every model's capabilities.

`GET /api/v1/state` carries two read-only occupancy readings.
`queue` holds `queued`, `pending_admissions`, `queued_bytes`, `max_queued` and `max_queued_bytes`.
`uploads` holds `limit_bytes`, `held_bytes` and `readers` for the request bodies being read at that moment.
The server reads request bodies against one byte budget, `[queue] max_in_flight_megabytes`.
A body that finds no room within ten seconds returns `429`, the same answer a full queue gives.
The budget bounds the read, not the body: a body as large as the whole budget is read alone.

## Queue several jobs

Send each job to `POST /api/v1/operations` as soon as it is ready. You do not need to wait for the
job before it. One job runs, and the others wait and start by themselves, in the order they arrived.
The shipped settings let 8 jobs wait behind the running one. Every caller shares this one queue,
the page included.

```sh
for scene in "A red cup on an oak table" "A blue cup on an oak table" "A green cup on an oak table"; do
  curl -sS http://localhost:8765/api/v1/operations -H 'Content-Type: application/json' \
    -d "{\"kind\":\"image\",\"backend\":\"qwen_image_2_1_turbo\",\"mode\":\"generate\",\"prompt\":\"$scene\",\"size\":\"1024x1024\"}"
done
```

On an idle studio the first answer says `running`. The next two say `queued`, with
`queue_position` 1 and 2. Position 1 is next.

**The steps**

1. Read `queue` in `GET /api/v1/state`. The free places are `max_queued` minus `queued`.
2. Send the jobs, one request each. Save each `id` and `status_url`.
3. Poll each `status_url` until its status is `succeeded`, `failed` or `cancelled`.
4. Fetch each result as its job ends. Do not wait for the last job: a public result stays for
   10 minutes at most, and newer results can push it out sooner.

**What each answer means**

| Answer | Meaning | What to do |
|---|---|---|
| `202` | Accepted. The job runs or waits. | Save the `id`. Do not send it again: a second request is a second job. |
| `429` | The queue has no place, or the waiting jobs hold too much media. This job was not accepted. | Wait until a job ends, then send this one again. |
| `409` with `"code": "model_not_ready"` | The model is not downloaded. The job took no place. | Prepare the model. See "Prepare a model". |
| `409` with no `code` | This studio has no queue (`max_queued` is 0), or it is stopping. | Wait until `busy` is `false`, then send it again. |
| `400` | The request is wrong. | Correct it. Do not repeat it unchanged. |

A `202` is not a promise. Some checks, such as the size, the frame count and the free memory, run
when the job's turn comes, and the job then ends as `failed` with the reason in `error`. A job that
fails does not stop the jobs behind it. Before you queue many clips, check one with
`POST /api/v1/videos/plan`.

**Choose between a queue and a batch**

| You have | Send |
|---|---|
| Different jobs, or different models | One operation each. They wait in the queue. |
| Up to 16 jobs of one kind on one model | One operation with `items`. It takes one place. See "Ordered batches". |
| A job that uses the result of another job | The first job alone. Send the second after the first says `succeeded`. |

The last row matters. Open Imagine reads a `result_id` when the request arrives, so a request that
names a waiting job's result gets `404`.

**Rules**

- Put the jobs of one model next to each other. A change of model can cost a new load.
- The order is fixed. No request can jump ahead. To change the order, cancel and send again.
- To remove a waiting job, call `POST /api/v1/operations/{id}/cancel`. It leaves at once, and the
  jobs behind it move up. Cancel only the jobs you started.
- A job keeps its place when you disconnect. A restart of the server drops the queue.
- `kind: "prepare"` waits in the same queue, and the jobs behind it wait for its download.
- The generate routes that wait for their result, such as `/api/v1/images/generate`, have no queue.
  They answer `409` while the studio is busy.

`[queue]` in `studio.toml` sets the limits: see [configuration](docs/reference/configuration.md).
With `max_size = 0` nothing waits, and a second job gets `409`.

## Private operations

Send `X-Studio-Private-Key` when another person or program must not see your work.
Use a random key of 32 to 512 visible ASCII characters, and send the same key on every route.

```sh
curl -sS http://localhost:8765/api/v1/operations \
  -H 'Content-Type: application/json' \
  -H "X-Studio-Private-Key: $STUDIO_PRIVATE_KEY" \
  -d '{"kind":"image","prompt":"A red teapot on a wooden table.","client_id":"job-1"}'
```

Open Imagine keeps the SHA-256 of the key, not the key.
`/api/v1/studio` reports `"private_operations": true` when the server supports this.
An image model can refuse the key. Its capabilities then report `"private_operations": false`, and a request with the key answers `400`.
No built-in model refuses it.

| What | A private operation |
|---|---|
| Prompt, settings, library | Not in the record. The record shows `""` and `{}`, and `private: true` |
| Video media record | None. The record has no `references` field, and no digest of the media |
| Batch item list | Lists each item without its prompt or settings |
| Status, result, cancel | Answer only the same key. Any other caller gets `404` |
| `/api/v1/state` | Lists the operation only for the same key. Other callers see `busy: true` |
| Result | Encrypted on disk. Repeated downloads work until deletion or expiry |
| Batch item result | Encrypted on disk. Each item supports repeated downloads |
| Expiry | One hour after completion. Downloads do not extend it |
| Server restart | Completed private results remain available with the same key |
| Disk budget | 512 MB by default, `[private] max_megabytes`. The oldest result goes first, and its caller reads "no retained result" |
| Delete | `DELETE /api/v1/operations/{id}` with the same key removes the operation and every result |
| The page | Never shows it, because the page has no key |

Private results use authenticated encryption with a separate key derived from the caller's original key.
The authentication hash cannot decrypt the result. The server keeps the encryption key only while the operation runs.
The database is `~/.local/share/open-imagine/private-results/private-results.sqlite3`, with owner-only file permissions.
Use `--private-results-dir <folder>` to select another folder. One server can own each folder.
Stub servers use isolated storage unless this option selects a folder.
Its operation records contain redacted metadata and the authentication hash. Result bodies and batch manifests are encrypted.
After a restart, interrupted operations show `failed`; completed items remain readable until expiry.
Stored errors use a generic message, so engine errors cannot put private words into disk metadata.
Every read under `/api/v1/` accepts the key, and `/api/v1/state` uses it.
A write accepts it on `POST /api/v1/operations`, the cancel route, and the private operation delete route.
Any other write, and every route outside `/api/v1/`, answers `400` when the header is present.
Shared progress and cancel routes return `404` while a private operation runs.
Use the operation's status and cancel routes with its original key.
A stop from the page still stops a private run, because one GPU serves all callers.
The page's status bar then says only that another client's operation runs. Its Cancel button calls `POST /hidden/cancel`.
That route names nothing about the run. It answers `409` when no hidden operation runs.
So a private run can end `cancelled` because a person at the page stopped it. Do not retry it in a loop.
Private disk records contain only lifecycle and routing metadata. Input settings and output facts stay out of the disk record.
Read the encrypted result with the original key for its dimensions, seed, and other output facts after a server restart.

### What a run still holds

The record keeps none of your words, but the run needs them.
These copies stay on the machine that runs Open Imagine. No HTTP answer to another caller contains them.

| Copy | How long it lasts |
|---|---|
| Prompt and inputs in the engine's memory | Until the run ends |
| Scratch files in the system temp folder, from FLUX3, Qwen edit, LTX video, MiniMax H3 on CUDA, voice, Music reference transcription, ACE Music and the video prompt enhancer | Until the run ends. A crash or `kill -9` can leave them. MiniMax H3 on CUDA writes a drive track into the scratch MP4 it encodes, as the clip's sound. ACE Music keeps per-window latent and audio arrays in its run folder and worker logs in its child scratch folder; its events, options and committed audio stay in memory |
| The prompt on the command line of an LTX video child | Until the clip is done. The process list shows it |
| The duration, frame rate, frame count, size and crop of the source clip and of each reference clip, on the command line of an MLX H3 ffmpeg child. The length of the clip being made, plus 1 s, on the command line of the ffprobe child that reads each audio reference | Until the run ends. The process list shows them |
| Music reference transcription score and exports in worker memory | Until another reference/task replaces them or the worker unloads |
| ACE Music live stream PCM chunks in server memory | Until the operation is deleted or expires |
| ACE Music completed retake sessions in worker memory, up to two | Until the worker loads another session, releases, or exits |
| The encoding of each prompt in the Qwen engines' `prompt_cache`, with the prompt text as its key | Until the model unloads |
| The last lines an engine child wrote on stderr or stdout during the run, kept in server memory for a failure message. An engine library can log prompt text there | Until the next run on that child begins. A failure message holds only lines the child wrote during that run |

The key keeps your work from other callers.
It does not keep your work from a person who can read the memory, disk or process list of this machine.

The optional built-in MiniMax H3 backend on MLX (`minimax_h3`) transfers prompts, keyframes, pictures, audio tracks, source clips and MP4 results through memory pipes.
It writes no plaintext prompt, metrics or media files and uses no persistent prompt cache.
MiniMax H3-Image on MLX (`minimax_h3_image`) sends the prompt, the references, the tensors between its four stage children and the PNG result through memory pipes.
Its prompt enhancer reads the references from memory. Neither writes a file.
MiniMax H3 on CUDA (`minimax_h3`) and HyperFlow H3 Flash on CUDA (`minimax_h3_flash`) keep the prompt, the stills, the pictures, the reference clips, the audio references, the track and the source clip in memory. They write the finished MP4 to a scratch file while they encode it.
A cancel kills the engine child, and the studio then removes the child's scratch folder with that file in it.
Both take reference clips, audio references and source clips in a private operation.
Its results follow the same private ownership and encrypted retention rules as other Video results.

## Prompt aids and reference inputs

Send `looks` as a mapping from each offered row name to one option label.
The API appends the corresponding text after the prompt. Image Looks also apply their declared avoid text.

Send `template` as an offered template name.
Send `template_values` as a mapping from blank names to replacement text.
A template marks each blank as `{{name}}`, so `{{subject}}` uses `{"subject":"a blue teapot"}`.
Square brackets in a template are the model's own words and are sent as written. The one exception
is the page's region token `[the region you marked]`, which a client fills under the key
`the region you marked`.
Unknown options and missing replacements fail explicitly.

`template_locale` selects the template language and defaults to `en`. Built-in templates also offer
`zh-TW`; an unavailable language falls back to English. Capability records publish `translations`
with localized names, hints, text, placeholder labels, and Voice field labels/defaults/choice labels.
Keep the canonical `template` name, `template_values` keys, and choice values from the base record
when requesting another language. Engine control tags remain unchanged.
Video templates declare `min_references` when they require reference images.

An image edit accepts `references` as base64 strings or objects with `png_base64` or `image`.
Data URLs also work. With `each_reference: true`, `per_reference_prompts` accepts one instruction per reference.
The master prompt leads each instruction. Looks come last.
API `count` names the total output count. Repeat reference instructions in order when that count exceeds the reference count.
A region edit appends the prepared mask as the final reference and sets `mask: true`.
Use the same numbered-image references in the prompt that the model capabilities support.

A video accepts image keyframes, pictures, an audio track, or an effect clip as declared by its mode.
Every mode publishes a `references` list in its capability record: each kind, its count, its allowed frames and its strength range.
A kind with `max_seconds` or `min_seconds` takes a clip or track within those lengths. The length is the one the model takes: the frame count after the clip is resampled to the model's rate, divided by that rate. It is not the container's duration: a container can read 0.92 s and hold 21 frames at 24 fps, which is 0.875 s. Outside the lengths the run is refused by the kind's name, with the limit in at most two decimals, for example "This mode takes a reference clip of at least 0.92 s. Use a longer clip."
A mode whose list names no keyframe kind takes no keyframes, and refuses one with "This mode takes no keyframes. Remove them."
A request may send both visual kinds in one array:
`references: [{"kind":"keyframe","name":"first.png","image":"<base64>","frame_index":0,"strength":1},{"kind":"picture","name":"cast.png","image":"<base64>"}]`.
The older `pictures` field and a keyframe without `kind` still work. The audio track and the effect clip keep their own fields.
Keyframes use `references: [{"name":"first.png","image":"<base64>","frame_index":0,"strength":1}]`.
Pictures use `pictures: [{"name":"cast.png","image":"<base64>"}]`. A picture shows who or what is in the clip, on no frame of its own.
The prompt names each picture as `<Picture n>`, in the order sent. MiniMax H3 on MLX numbers its keyframes first, so with one keyframe the first picture is `<Picture 2>`.
Read the mode's `max_pictures` and `pictures_with_keyframes`. MiniMax H3 on CUDA and HyperFlow H3 Flash on CUDA take up to 9 pictures beside up to 3 keyframes. There the keyframes take no number, so the first picture is `<Picture 1>`. HyperFlow H3 Flash on MLX takes pictures only when its optional picture pack is installed: it then reports `max_pictures: 9`, and `0` without the pack.
On a mode with `reference_audio`, the track is a reference too: it needs a picture, and the prompt names it as `<Audio 1>`.
A track sent without a `role` takes the mode's `default_audio_role`: `reference` on MiniMax H3 and HyperFlow H3 Flash, on MLX and on CUDA. HyperFlow H3 Flash on MLX without its picture pack takes no audio reference, so there it is `drive`. A LoRA that takes no pictures makes it `drive` too, because a reference needs a picture. A track sent without a `role` and with no picture or clip therefore gets `400` on both machines, from MiniMax H3 and from HyperFlow H3 Flash: "This video model needs a picture with an audio track. Add a picture of who or what to show." Send `"role": "drive"` to keep the track as the clip's own sound. On a mode with `audio_role_required`, such as an MLX edit, which takes no drive, a track without a `role` gets the `400` it got before the mode took a track: "An edit changes a clip. Audio is a Generate input." A plan with `has_audio: true` and no `audio_role` gets "This video model takes no audio track." Send `"role": "reference"`, or `audio_role: "reference"` in a plan. The order of the mode's `references` does not decide it.
Read the mode's `clips_with_keyframes` as you read `pictures_with_keyframes`: when it is false, a request with reference clips and keyframes gets `400`.
MiniMax H3 on CUDA and HyperFlow H3 Flash on CUDA take keyframes beside reference clips and audio references. Each keyframe keeps its frame and takes no label, so the prompt names only the listed media.
A track beside keyframes needs a picture or a reference clip as well. Without one, MiniMax H3 on CUDA answers `400`: "MiniMax H3 on CUDA does not take keyframes with an audio reference and no picture. Add a picture of who or what to show, or send the track with role drive."
MiniMax H3 on MLX answers `400` for the same request, and for an audio reference with no picture or clip at all: "H3 reads an audio reference beside a picture or a reference clip, and a keyframe is neither. Add a picture or a clip, or send the track with \"role\": \"drive\"."
On a mode with `keyframes_at_ends`, a keyframe goes on the first or the last frame only.
Audio uses `audio: {"name":"voice.wav","data":"<base64>"}`.
An effect edit uses `kind: "video"`, `mode: "edit"`, `adapter`, `adapter_strength`, and `clip`.
The clip uses `{"name":"source.mp4","data":"<base64>"}`.
A request without `mode` that sends `adapter` or `clip` answers `400`: send `"mode": "edit"` with them.
Read available adapter IDs and geometry from the selected video capabilities.

Browser tools prepare media inputs: region masks, trimmed clips, and captured frames.
The API accepts those prepared inputs. Theme and Keep preferences remain in the browser.

## Reuse a result as video media

A video run can name an earlier result in place of the bytes of a medium.
Send `{"result_id": "<operation id>"}` with no `name`, `data` or `image`. The other fields of the entry stay.
An entry that names a result takes only the keys in its example below, and `item`. Any other key gets `400`.

| Where | Example | The result must hold |
|---|---|---|
| `source` | `{"result_id": "op-1"}` | A video |
| `references`, kind `video` | `{"kind": "video", "result_id": "op-1", "with_sound": true}` | A video |
| `references`, kind `picture` | `{"kind": "picture", "result_id": "op-2"}` | An image |
| `references`, a keyframe | `{"result_id": "op-2", "frame_index": 0, "strength": 1.0}` | An image |
| `references`, kind `audio` | `{"kind": "audio", "result_id": "op-3"}` | A voice or music track |
| `pictures` | `[{"result_id": "op-2"}]` | An image |
| `audio` | `{"result_id": "op-3", "role": "drive", "start_seconds": 1.5}` | A voice or music track |

A result that holds several media, such as a batch or a chain of images, needs `item`, from 1.
`{"result_id": "op-4", "item": 2}` reads the second one.

Open Imagine reads the result when the request arrives, with the key of that request.
1. A private result answers only the key that owns it.
2. Any other caller gets `404`, "The operation expired or does not exist.", byte for byte the answer for an id that never existed.
3. An expired result also gets that `404`.
4. A result of the wrong kind gets `400`, for example "A reference clip names a video result. That result holds no video clip."

Limits, checked before the run is reserved:
1. One body, or one batch item, names at most 24 results. Open Imagine counts them before it reads one.
2. Each result is at most 64 MB.
3. The results of one body, or one batch item, add up to at most 64 MB. A result named twice counts
   once. Open Imagine reads each result once per body, however many entries or items name it.
4. On a mode that lists media or takes a source, the run then checks every medium against the model's `max_media_megabytes`, as for uploaded bytes.

A public video operation then carries `references`: one entry for each medium the run reads.
It holds no bytes, no file names and no paths. A run with no media has no `references` field.
A private operation never has one. A batch item carries its own `references` in the batch manifest.

```json
"references": [
  {"field": "pictures", "position": 0, "kind": "picture", "origin": "upload"},
  {"field": "references", "position": 0, "kind": "keyframe", "frame_index": 0, "strength": 1.0,
   "origin": "result", "id": "op-2"},
  {"field": "references", "position": 1, "kind": "video", "with_sound": true, "origin": "result", "id": "op-1"},
  {"field": "audio", "kind": "audio", "role": "drive", "start_seconds": 1.5, "origin": "result", "id": "op-3"},
  {"field": "source", "kind": "source", "origin": "result", "id": "op-1", "item": 2}
]
```

| Field | Meaning |
|---|---|
| `field`, `position` | Where the medium was in the request: the field, and its index in that field's array |
| `kind` | `picture`, `keyframe`, `video`, `audio`, `source`, or `clip` for an effect edit's clip |
| `origin` | `result` when the request named a result, `upload` when it carried the bytes |
| `id` | The `result_id`, for a medium from a result. An upload has no `id`: the record keeps nothing that identifies its bytes |
| `item` | The `item` the request named, when it named one |
| `frame_index`, `strength` | A keyframe's place and strength, as sent |
| `with_sound` | Whether a reference clip brings its own sound |
| `role`, `start_seconds` | The track's role, filled with the mode's default when the request named none, and its start as sent |

The operation's `model` and `mode` fields name the model and the mode. Read the record from `GET /api/v1/operations/{id}` or `GET /api/v1/state`.

## Tabs and retained results

Every visible tab reads shared server status from startup.
Visible tabs poll every five seconds while idle and every 350 milliseconds during generation.
Hidden tabs stop shared polling and refresh immediately when visible.
The server continues running jobs after a tab becomes hidden.
Tabs show API operations, matching cancellation, failures, and completed results.
An API rewrite fills a prompt box that is empty and on screen. Otherwise it appears separately until you choose Use prompt, so it does not replace an unfinished draft.
Model selection also reaches other tabs without replacing their prompt text.

Browser results enter tabs within the same browser library. API results are available across libraries.
All libraries observe the shared operation status.
Removing a browser result suppresses automatic reimport without deleting the retained server result.
Clear all also suppresses completed historical results. Outputs that complete afterward remain available.
Each image includes `completed_at`, the Unix time when that image completed.
Native video responses include the same completion time in `X-Studio-Completed`.
The browser uses completion times to reject old results whose responses arrive after Clear all.

Public results remain in server memory for up to 10 minutes after completion.
Retention also has limits of 32 operations and 256 MiB, including metadata.
Older results can expire sooner when either limit fills. Missing results return `404`.
A server restart clears public operation history. Private results remain encrypted on disk for one hour. The existing Keep setting controls browser storage independently.
The server checks expiry during requests and once per minute in the background.
Requests reject expired results immediately. Background deletion can follow expiry by about one minute while the server runs.
Startup removes expired private results.

For Qwen Turbo Edit, `avoid_reference_seed` describes a browser precaution. The page
keeps a gallery reference's seed and model id in its draft. A random draw skips
collisions with the applicable reference for each output. An explicit seed still
runs, with a warning when it matches. Direct API calls keep their normal seed
semantics. Omit the seed for a random draw or set one for reproducibility. The API
does not infer a seed from uploaded pixels.

A browser Image batch submits ordered items to the same prepared batch use case as this API. One reservation covers preparation and every image; completed items appear incrementally and survive reload or cancellation. Per-reference UI edits expand into one-reference items with their own prompts and consecutive seeds. Single-image form requests retain their compatibility transport.
Prepared UI and asynchronous API batches run entirely on the server, including after their tab closes.
Only legacy compatibility batches that wait for a client continuation cancel after a 30-second continuation timeout.
Completed images remain available.

## Choose a useful request

The rendered reference offers named examples in each request editor.
Select an example before you press **Try it out**.
Schema placeholders such as `string` do not describe a useful prompt.

For image or video templates, send the template name and its named values.
Do not copy the template text into `prompt`.
Use the exact field names, including capitalization.
This request uses the measured camera template:

```json
{
  "kind": "video",
  "backend": "ltx_2_5",
  "template": "Slow push-in",
  "template_values": {
    "Subject": "A blue ceramic teapot",
    "surface": "a wooden table",
    "Foreground object": "A red cup",
    "background object": "a green plant",
    "subject name": "the teapot",
    "light": "Soft daylight enters through a window",
    "sound": "quiet room tone"
  },
  "width": 384,
  "height": 384,
  "num_frames": 121,
  "frame_rate": 24,
  "seed": 7,
  "enhance": true
}
```

For a video effect, read the adapter record before you build the request.
Its prompt, strength, geometry, and frame count form one recipe.
A deblur trigger cannot replace a scene instruction for another effect.
Use the named `deblur` or `day_to_night` example for specialized effects.
For a freeform Video Edit without a task LoRA, choose `adapter: "custom"` and supply your
own prompt and clip. No LoRA file or download is needed. Custom declares zero geometry in
discovery because it fixes no size or length of its own. Open Imagine does not take the size from
the clip, so send `width`, `height` and `num_frames` yourself. Choose a size nearest the input
clip within the model's `min_dimension` to `max_dimension` on its `dimension_step` grid, and
snap the length to the frame grid. Today only LTX models offer adapters: LTX-2.5 on the Mac
and on CUDA, and an LTX-2.5 pack with Edit. Each takes at least 256 on each side, so a smaller clip
needs a larger output. On CUDA the child scales the clip to cover the requested size, crops the
center and cuts the clip at `num_frames`; a clip under 9 frames at the output rate fails. On the
Mac, for LTX-2.5 and for a pack, the runner hands the clip to the engine as it is.
The `custom_no_lora` example includes the complete payload.
Custom is experimental; source fidelity and edit adherence are not yet validated on the real model.

## Encode actual media

Angle-bracket values in examples require replacement. They are not valid encoded media.
The small PNG in image examples tests transport. It does not provide a useful scene.
Image references accept data URLs. Video keyframes, video clips, audio tracks, and Voice references require bare base64.

Use Python to encode file bytes without shell line wrapping:

```python
import base64
import json
from pathlib import Path

reference = base64.b64encode(Path("speaker.wav").read_bytes()).decode("ascii")
request = {
    "kind": "voice",
    "backend": "auk_flash",
    "mode": "clone",
    "text": "Please bring my blue bag to the front desk.",
    "reference": {"name": "speaker.wav", "wav_base64": reference},
    "seconds": 0,
    "convert": "off",
    "seed": 7,
}
Path("request.json").write_text(json.dumps(request))
```

Submit the generated file:

```sh
curl -sS http://localhost:8765/api/v1/operations \
  -H 'Content-Type: application/json' \
  --data-binary @request.json
```

Use the same encoding step for a video keyframe's `image` or a clip's `data`.
A Voice reference must contain WAV bytes. Renaming an MP3 file does not convert it.

## Prepare a model

A prepare fetches managed weights and builds the required packs and engine environments.
Some models need [manual setup](docs/how-to/set-up-models.md) first. A run never does that, so each model is prepared once, by a person or a
program. One prepare covers everything that model's selection needs: Generate, Edit and its
prompt rewriter. That includes each script engine's environment, the LTX enhancer's Gemma on
the Mac, the LTX Edit adapters and the Layout to Render upsampler on CUDA, and the YuE2
transcription models, and `missing` names any of them that is not on disk.

uv keeps each engine environment beside its script's path, and each engine script pins exact
versions. So a new install directory, or a header that changed, leaves the model `missing`
with `Engine (not built)` or uv's own reason, until a prepare builds it. A deploy into a new
directory therefore shows every script engine as `missing` until someone prepares it.

`GET /api/v1/models` lists each offered model and loads nothing:

```json
{"models": [{"id": "qwen_image_2_1_turbo", "workspace": "image", "name": "Qwen-Image-2.1-Turbo",
  "state": "missing", "bytes": 0, "missing": ["Weights"]}]}
```

`state` is `ready`, `missing` or `preparing`. `bytes` counts the declared downloads already on
disk, and it grows while a prepare downloads. The server knows no total before the download.
A model that is not ready carries `setup` when a prepare does not fetch its weights, such as
MiniMax H3 on the Mac. It is the sentence that says how to install it. A prepare still builds
the engine of such a model.
A model with a prompt rewriter of its own carries `rewrite_modes`, the modes it rewrites. Without
the field, a `rewrite` operation on that model is refused.
A `preparing` model carries the `operation` id of its prepare. A model is ready when every
file it declares is on disk, however it got there: no prepare is needed for files that are
already in place. A cached hub snapshot with a link to a removed file, or one that lacks a
file the provider declares, reads `missing`. For MiniMax H3-Image on CUDA that
includes the pack, a
directory with a `pack.json`, and the pack must also hold what its engine declares: the
format, the model, the quantizer and its recipe, the hub revision in `refs/main`, and the exact
package versions the engine's script installs. A pack that differs reads `missing`, with a
label that names the first field that differs, such as `"Pack out of date (versions.torch is
2.14.1+cu130, this build needs 2.15.0+cu132)"`. A run never rebuilds a pack. A run that still
finds its pack unusable fails with `409` and asks for a prepare, and the model reads `missing`
(with `"Pack for this build"`) until a prepare succeeds. That mark lives in memory only.

Start a prepare as an operation:

```json
{"kind": "prepare", "workspace": "image", "backend": "qwen_image_2_1_turbo"}
```

Without `workspace`, the prepare takes the workspace that offers the model. It waits in the
same queue as a run and holds the GPU while it runs. Its `progress.stage` is
`engine`, then `rewriter`. Its result is `{"backend", "state", "bytes"}`. The cancel route
stops it within about a second, inside a download too: it kills every process the prepare
started. A prepare that was cancelled or failed leaves the model `missing` (with
`"Download not finished"`) until a prepare succeeds, because a stopped download can leave every
file the check looks for. That mark lives in memory only. A part-finished download resumes from
what the Hugging Face cache kept. A prepare carries no words of the caller, so it
refuses `X-Studio-Private-Key`. `uv run studio --prepare` prepares every configured model the
same way.

## Voice jobs

Read `GET /api/v1/voice/capabilities` for the active Voice model modes, settings, and templates.
Its `loading` record names the weight repository, pinned revision, and `policy: "download_on_prepare"`.
The model loads lazily, and only after a prepare has downloaded it. See "Prepare a model".
A synchronous `POST /api/v1/voice/generate` returns WAV bytes.
An asynchronous request uses `kind: "voice"` and the same fields.
Clone and edit require one WAV reference. Design requires `voice`.
References must stay within the published duration and byte limits.

Describe a designed voice in detail:

```json
{
  "kind": "voice",
  "backend": "auk_flash",
  "mode": "design",
  "text": "The next train leaves from platform three. Please keep your ticket ready.",
  "voice": "A woman in her thirties reads a public announcement. Her voice sounds calm, clear, and warm. She speaks at a steady pace and medium volume, with a neutral American accent.",
  "seconds": 0,
  "convert": "off",
  "seed": 7
}
```

A short voice description can become spoken content. Use age, tone, pace, volume, and accent.
`seconds: 0` chooses duration from the text for clone or design.
For edit, zero keeps the reference duration. Structured templates can apply their declared duration rule.
`convert: "tw2s"` converts Traditional Chinese characters before synthesis. It preserves Taiwan vocabulary.
Use `"off"` when the source text must stay unchanged.

Voice Design offers six templates: Voice profile, Conversation, Narration, Commanding delivery, Dramatic character, and Emotional delivery.
Each template supplies four editable voice attributes. Omitted attributes use the declared defaults.
Explicit blank attributes fail validation. The spoken `text` remains separate.
A custom Design request supplies `voice` instead of a template. There is no default voice description.
Multiple sentences in one `text` form one continuous clip. Explicit `items` produce separate clips.

```json
{
  "backend": "auk_flash",
  "mode": "design",
  "template": "Narration",
  "template_values": {
    "speaker": "documentary narrator",
    "subject": "an everyday discovery",
    "pace": "measured, unhurried",
    "tone": "warm and thoughtful"
  },
  "text": "The river flows past the quiet village. The first light reaches the bridge.",
  "seconds": 4,
  "convert": "off",
  "seed": 7
}
```

For a batch, set `kind: "voice"` and place each script and template in `items`.
Shared settings apply to each item. Each item can override its template and attribute values.

```json
{
  "kind": "voice",
  "backend": "auk_flash",
  "mode": "design",
  "seconds": 4,
  "convert": "off",
  "seed": 7,
  "items": [
    {"text": "The river flows past the village.", "template": "Narration"},
    {
      "text": "I am glad you made it home.",
      "template": "Conversation",
      "template_values": {"emotion": "warmth and gentle concern"}
    }
  ]
}
```

Designs can produce different speakers. Clone one saved WAV when the script needs a consistent speaker.

The Design structures adapt the [official cookbook](https://github.com/Tencent-Hunyuan/AuK/blob/9481474f107ee4d8dec959b3aed05b0627cebbf8/docs/COOKBOOK.md#12-instruct-tts)
and [official demo descriptions](https://github.com/Tencent-Hunyuan/AuK/blob/9481474f107ee4d8dec959b3aed05b0627cebbf8/src/auk/infer/infer_gradio.py#L25).
These sources describe the structures. They do not prove this application's output quality.

Voice edit templates use `{field}` placeholders and declare their fields separately.
Send the exact template name and its values. The server compiles the instruction.
The Speed template divides the decoded reference duration by its speed value when `seconds` is zero or absent.
An explicit positive `seconds` value overrides that rule.

```json
{
  "backend": "auk_flash",
  "mode": "edit",
  "template": "Speed",
  "template_values": {"speed": "1.5"},
  "reference": {"name": "speaker.wav", "wav_base64": "<replace with base64 of your WAV>"},
  "seconds": 0,
  "convert": "off"
}
```

Use the declared field names, types, choices, and limits.
Offered defaults apply to omitted numeric and choice fields. Supply required text fields.
Unknown names, unknown fields, and invalid values return `400`.
Raw `text` stays available. Raw speed instructions need explicit `seconds` to change the output duration.
For example, the Enhance template compiles this instruction:

```text
Preserve all speakers, remove noise and reverberation, and output clean speech of the same length.
```

The Voice page generates one continuous clip by default.
The UI generates one continuous clip. Use explicit API items for independent clips.
Each batch press submits the next 16 pending sentences, or the remaining count when smaller.
The next press reuses the first designed voice for the same description and character conversion.
The public API still accepts at most 16 items per operation.

## An agent's request procedure

1. Read the current model capabilities and shared status.
2. Choose the exact backend and mode that support the requested inputs.
3. Read the selected model's templates, even for a custom request.
4. Check parameter limits, reference limits, frame grids and offered prompt aids. Use a template if it fits the request.
5. For effects, use the adapter's recipe instead of a generic edit prompt.
6. Encode actual media bytes and replace every media placeholder.
7. Submit an asynchronous operation and save its returned status URL. Submit other independent jobs too: they wait in the queue.
8. Poll each URL until its status becomes terminal.
9. Fetch retained outputs, including completed partial outputs after failure or cancellation.
10. Save the outputs before retention expires.

A queued response creates a waiting operation with `queue_position`. Poll it until it runs.
Never interpret an engine's 100% sampler progress as a completed operation.

## Ordered batches

Send `items` to run distinct jobs under one operation.
The batch uses one backend and one media kind: `image`, `video`, `voice`, or `music`.
Top-level fields supply defaults. Each item can override its prompt, seed, settings, or media.
Each item produces one output. Set `count` to one and keep `each_reference` false.
A batch accepts 1 to 16 items and runs them in order.
A Voice or Music batch also takes at most the model's advertised `max_batch`. A longer batch fails
before its first item, and its `error` names the limit, such as
"A Voice batch takes at most 16 takes."

For image variations of one prompt, the existing `count` field remains simpler.
For distinct scenes, use the named `image_storyboard` or `video_shots` examples.

This Voice batch shares one reference across two segments.
Replace the placeholder with actual WAV bytes:

```json
{
  "kind": "voice",
  "backend": "auk_flash",
  "mode": "clone",
  "reference": {
    "name": "narrator.wav",
    "wav_base64": "<replace with base64 of your WAV>"
  },
  "seconds": 0,
  "convert": "off",
  "seed": 7,
  "items": [
    {"text": "First, place the blue cup on the table."},
    {"text": "Next, pour the tea slowly and serve.", "seed": 8}
  ]
}
```

For a new narrator, use a detailed shared `voice` description and `mode: "design"`.
The batch designs each distinct voice description and character conversion setting once.
Later design segments with matching settings clone that voice.
This keeps the speaker consistent across the batch.
For later operations, save the first WAV and supply it as a clone reference.

Read `batch_index` and `batch_total` from shared operation status.
For music, `progress.step` and `progress.total` describe the current stage of the
current song. A positive step with zero total counts generated tokens. A new stage
can reset the counter. Use the operation status to detect completion.
The retained result is a manifest with `items`, `completed`, and `batch_total`.
You can read that manifest while the batch runs. Fetch each available item without waiting for later items.
A running single job still returns `409` from its result route.
Each completed item names its own `result_url`. Item indices start at one.
Its `prompt` contains the text sent to the engine after template and Look composition.
For Voice, this is the validated requested text or compiled edit instruction. It is never a transcript.
Its `settings` preserve the requested fields, including the original template and Look selections.
An item result returns image JSON, MP4, or WAV according to its kind.
Fetch completed items after cancellation or failure. A later failure does not discard earlier outputs.

## Inspect another model

The backend lists in `/api/v1/studio` name available model IDs.
Read an inactive model's capabilities without changing shared selection:

```text
GET /api/v1/images/backends/{id}
GET /api/v1/videos/backends/{id}
```

These routes do not load weights or switch the active model.
Use them to compare supported modes, prompt aids, effect recipes, and parameter limits.
Then submit the chosen `backend` in the generation request.

## Plan a request

Send the body of a run to `POST /api/v1/images/plan`, `POST /api/v1/videos/plan`, `POST /api/v1/voice/plan` or `POST /api/v1/music/plan`.
One route serves every mode of its workspace, so add `"mode": "edit"` to the body of an edit.
The server runs the same checks as the run, but it does not run the model.
It does not switch the active model, take the GPU, or record an operation.
It answers while another run holds the GPU.

```sh
curl -sS http://localhost:8765/api/v1/images/plan \
  -H 'Content-Type: application/json' \
  -d '{"backend":"qwen_image_2_1_turbo","mode":"edit","reference_sizes":[[1536,1024]],"count":2}'
```

```json
{
  "backend": "qwen_image_2_1_turbo",
  "mode": "edit",
  "count": 2,
  "effective_options": {"resolution": "match", "steps": 8, "cfg": 1.0, "negative": ""},
  "estimate": {
    "basis": "constants",
    "steps": 8,
    "width": 1536,
    "height": 1024,
    "reference_count": 1,
    "per_item_seconds": 70.3,
    "setup_seconds": 0.0,
    "total_seconds": 140.7,
    "excludes": ["weight download", "model load", "queue wait"],
    "stages": [{"name": "fixed", "seconds": 43.8}, {"name": "steps", "seconds": 96.9}],
    "load_seconds": null,
    "resident": false,
    "with_load_seconds": null,
    "may_add": []
  }
}
```

`effective_options` names each setting by its `id`. Qwen-Image-2.1-Turbo Edit on CUDA takes `cfg`, the same as on the Mac.
It still reads `guidance`, its earlier name, for older callers: when a request sends `guidance` and no `cfg`, the value counts as `cfg`, and a value below 1 counts as 1.
Below 1 the engine ran no true CFG, so such a request makes the same image as before. When a request sends both, `cfg` wins.
A blank `cfg` counts as no `cfg`. An error about the value names `cfg`, not `guidance`: `guidance: "strong"` gets `400` with "cfg must be a number".
A setting's `former_id` in the capability record names such an earlier name.

A request that the run refuses gets the same `400` error from the plan.
A model that Open Imagine does not offer also gets `400`.
An image plan for more than 16 images gets `400`, because a JSON run stops at 16.
A plan route refuses `X-Studio-Private-Key` with `400`, the same as every route except `POST /api/v1/operations`.

A video plan can describe a medium instead of sending it.
An entry of `references` or `pictures`, or the `audio` track, with no `image` and no `data` is a described medium.
The plan counts it by its kind and checks the facts it declares. The run never takes one: it reads the medium itself.

| Field | Check |
|---|---|
| `kind` | As in a run: `keyframe` (the default), `picture`, `video` or `audio` |
| `seconds` | A number at or above 0. A clip or an audio reference is checked against its kind's `min_seconds` and `max_seconds` |
| `width`, `height` | Whole numbers at or above 0 |
| `bytes` | A whole number at or above 0, counted against `max_media_megabytes` |
| `with_sound`, `has_audio` | Booleans. `with_sound: true` with `has_audio: false` gets `400` |
| `frame_index`, `strength` | A keyframe's place and strength, checked as in a run |
| `result_id` | An earlier result. The plan holds no key, so it counts the result and does not read it |

```json
{"references": [
  {"kind": "picture", "width": 512, "height": 512, "bytes": 81234},
  {"kind": "video", "seconds": 4.5, "width": 512, "height": 288, "with_sound": true, "has_audio": true,
   "bytes": 2400000},
  {"kind": "audio", "result_id": "op-3", "seconds": 3}
]}
```

On a mode that sets `lists_media` or takes a source, the plan and the run check one media budget.
The budget is the model's `max_media_megabytes`, 64 MB on every shipped model.
They add the bytes of every medium sent: `references`, `pictures`, `audio` and `source`.
The plan also adds the `bytes` of each described medium. A plan cannot read a `result_id`, so it counts no bytes for one.
A run that carries a reference clip, an audio reference or a source also checks its stills as decoded, because a still can grow when it is decoded.
Any other mode, such as LTX Generate or an effect edit with its `clip`, has no media budget. The body cap is its only bound.
The JSON body itself is at most 93 MB: 64 MB of media is 85.3 MB of base64, and the body keeps 8 MB for the rest.

| Field | Meaning |
|---|---|
| `count` | The images, clips or sounds that the request makes. One result for each reference multiplies it. |
| `effective_options` | Every setting of the mode, with each default filled in. Send it back to the run as it is. |
| `estimate.basis` | `constants`, `provisional`, or `unavailable`. |
| `estimate.total_seconds` | The time of the whole request, or `null` when the basis is `unavailable`. |
| `estimate.excludes` | The time that the figure does not hold. |
| `estimate.stages` | `total_seconds` in named parts. See "Stages". |
| `estimate.load_seconds` | The model's measured cold load, or `null` when no run measured it. |
| `estimate.resident` | Whether Open Imagine holds the model now, as `GET /api/v1/state` lists it under `studio.memory.resident`. |
| `estimate.with_load_seconds` | The time with the model load. See "Load". |
| `reference_labels` | Video only. The prompt's name for each reference, in the order the model reads them. See below. |
| `notes` | Video only, and only when the plan assumed what it could not read: a source's sound for its labels, or a picture's size for the reference budget. See below. |
| `reference_rows` | Video only. The packed rows the plan's listed references take, against the mode's cap: `{"basis": "computed", "used": 6560, "limit": 21438}`. A mode without a cap reports `{"basis": "unavailable", "used": null, "limit": null}`. See "Reference rows". |
| `estimate.may_add` | Costs that a first run may add, such as a compile for a new shape. No figure holds them. |

### Stages

The stages add up to `total_seconds` exactly.
The fixed cost comes first: one `fixed` stage, or the parts that the model declares, such as a text encode.
The last stage grows with the request: `steps` for an image, `generation` for a clip, a voice clip or a song.
An image pays its fixed cost once for each image or once for the request, as the model says.
A clip that runs the prompt enhancer shows it as a `prompt pass` stage when the model declares its parts.

Each figure is rounded, so the server distributes the rounding:

1. The fixed stages split the rounded fixed figure that the estimate reports, such as `setup_seconds` of a clip. Each part is scaled to it and rounded to 0.1 s. The largest part takes what is left.
2. The last stage is `total_seconds` less the fixed figure.

A clip's total is rounded to 10 s, so its parts can differ from the declared parts by up to 5 s.

### Load

`with_load_seconds` is:

1. `total_seconds` when the model is resident.
2. `total_seconds` when the figure already holds the load. A clip's fixed cost holds its loads, so `excludes` does not name `model load`.
3. `total_seconds` plus `load_seconds` when the model is not resident and the load is measured. Then `model load` leaves `excludes`.
4. `null` when the model is not resident and no run measured its load. A figure without the load would be too low.

A plan does not load the model to find out. It reads the list that the state route reports.

A plan needs no prompt and no media.
For an image, send `reference_sizes` as `[width, height]` pairs in place of `references`.
For a video, send `reference_count` in place of `references`, which the plan checks as the run checks the keyframes: a Remake LoRA that needs at least one keyframe gets `400`, "This run needs at least 1 keyframe.", with none. Send `picture_count` in place of `pictures` and `has_audio` in place of `audio`. `has_audio` belongs to a plan only: a run that sends it gets `400`, "has_audio only plans a run; send audio". Beside `has_audio: true`, `audio_role` (`"drive"` or `"reference"`) stands in for the role inside `audio`. Without it the track keeps the role it has on that model, the mode's `default_audio_role`. A plan prices a track in that role. A track in the other role gets no seconds and names "Track role" in `excludes`, unless the model's estimate sets `drive_adds_no_time`. Then a drive is priced as the clip without a track. If the estimate sets `track_adds_no_time`, a track of either role is priced as the clip without a track, pictures included.
An edit plan needs no clip.
An extend or video-to-audio plan needs no clip either. Without one it names "Source clip" in `excludes` and gives no seconds, because the run takes the source's size. To price it, send `source_width`, `source_height` and `source_frames`, read off the clip: its pixels and its frames at the model's `frame_rate`. Send all three. The plan checks them as the run checks the clip: a source too long, or too small once fitted on the model's canvas, gets `400`. It prices the source on that canvas. These three fields belong to a plan only: a run that sends one gets `400`, "source_width only plans a run; send the source".
A plan may also send a source without its bytes: `{"name": "take.mp4"}`, or `{"result_id": "op-1"}`. It plans as a described picture does.
1. If the body sends `source_width`, `source_height` and `source_frames`, the plan prices the source at that size.
2. If it does not, the memory figure takes the largest canvas, the time leaves the source out, and `notes` says so.
3. A run refuses a source without bytes or a `result_id`: "Could not read that source clip."

A mode with `max_reference_rows` caps the packed rows its references take together: its clips, its pictures, its sounds, and a track in the `reference` role. The role decides, not the field: a reference track sent as `audio` is a sound the model reads, so it counts. The budget is not the whole conditioning. The source clip of an edit, the keyframes and a `drive` track keep their own limits, and the memory estimate charges them, so the budget leaves them out. A drive track fills the clip's own audio rows and adds none. A run or a plan past it gets `400`, "These references take 9000 rows, and this model takes at most 8000. Remove a reference, or use a shorter or smaller one." The plan reports the rows it counted in `reference_rows`, from the same arithmetic it checks, and raises no limit.

- A clip is cut to the clip's length and to 17n + 5 frames, then read on its own ratio at `clip_edge`, within 1.75 times the square of that edge. Each latent frame (5n + 2 of them) takes one row per 32-pixel cell.
- A picture keeps its shape, `picture_edge` on its short side, and takes one row per 32-pixel cell.
- A sound, or a clip's sound, is cut to the clip's length and takes `sound_rows_per_second` rows a second.

A run reads each picture's size off the picture. It holds a clip, a sound and a reference track as bytes, so it counts each at the clip's full length, a clip on the widest canvas any ratio rounds to (154 cells at 288). A plan and a run apply the same budget rule to what they hold. A plan entry describes a medium, and a run entry names it: a run names an earlier result with `result_id`, and `item`, only, and refuses a declared size beside them, "A picture that names a result takes no height, width.":

- A picture sent with its `image`, in `pictures` or in `references`, counts at that image's size.
- A picture entry sent without its `image`, such as one that names an earlier result, counts at the `width` and `height` it declares. A plan judges what the request declares, as it does a source's size. The run reads the bytes and refuses a picture past the limit, so a wrong size can only make the plan hopeful, never let a run through. A declared size past 64 megapixels gets `400`, "Choose an image with at most 64 megapixels.", as the image itself would.
- A picture of `picture_count`, and a picture entry with neither its `image` nor a `width` and `height`, counts at the most a picture takes, a 4:1 picture. The plan then says so in `notes`.
- A clip, a sound and a reference track, sent or stood in for by `has_audio` in the `reference` role, count as the run counts them, at the clip's full length.

A video plan lists `reference_labels`, one entry per reference, as `{"kind", "labels"}`. A prompt names a reference by its label. Each kind counts on its own: `<Picture n>`, `<Video n>`, `<Audio n>`. The order is the model's order:

1. The source clip, as `<Video 1>`, only when the mode sets `source_label`. A reference clip of `references` then starts at `<Video 2>`. The mode's `source_sound_label` says when the source's sound takes `<Audio 1>` before it:
   - `never`: the source has no audio label.
   - `always`: the runtime hands the model the source's sound track, silent or not, so the source is `<Audio 1>` and `<Video 1>`.
   - `when_present`: the source takes `<Audio 1>` only when the clip carries sound. Send `source_has_audio`, read off the clip, to plan the labels the run will use. Without it the plan assumes the sound and says so in `notes`. `source_has_audio` belongs to a plan only: a run that sends it gets `400`, and a mode without a source gets `400`.
2. Keyframes, as `<Picture n>`, when the mode sets `numbered_keyframes`, or when a picked LoRA sets `keyframes_as_pictures`. A mode that also sets `numbered_keyframes_beside_pictures: false` numbers its keyframes only in a run with no listed media. Beside a picture, a reference clip or an audio reference, its keyframes take no label, and only the listed media is named.
3. The pictures of the `pictures` field, or `picture_count` of them.
4. Each picture, reference clip and audio reference of `references`, in the order sent. A clip sent with `with_sound: true` takes two labels: an `<Audio n>` for its sound, then its `<Video n>`. A video kind whose `with_sound` is false takes its clips without their sound, and refuses `with_sound: true` with `400`, naming the clip.
5. A reference track, kind `track`, as the next `<Audio n>`. A drive track has no label.

On H3 Generate with two keyframes and one listed picture, MLX names the listed
picture `<Picture 3>`. CUDA names it `<Picture 1>` and splices both keyframes into
the target at their own times. Moving a prompt between hosts requires replanning
and matching labels by input, even with the same backend id. The page moves labels
when it knows their owners and flags ambiguous or removed labels for review.

For example, a picture, a clip with sound, an audio reference and a reference track are `<Picture 1>`, `<Audio 1>` and `<Video 1>`, `<Audio 2>`, and `<Audio 3>`.

A LoRA that sets `keyframes_as_pictures`, such as MiniMax H3's Remake, shows each keyframe to the prompt as a picture right after the source, in frame order. Its runtime hands the source over without its sound. So a Remake edit with two painted frames is `<Video 1>`, `<Picture 1>`, `<Picture 2>`.

An image figure is the figure that the page shows under the run button for a fresh tab.
It uses the same constants and the same formula.

A video figure is `provisional`. It comes from a fit to recorded runs on one machine.
Expect an error of about 10 to 40%. The fit counts these parts of a clip:

- The latent tokens of the clip, from its size and frame count.
- The steps of the two stages, and the decode.
- The prompt enhancer, unless the request sends `enhance: false`.
- Each LoRA, at about 10 seconds.
- The guided path for an audio track, and for a keyframe on a pack of the `ltx23` family. This path costs about 2.5 times more.
- On MiniMax H3 on CUDA, about 3.8 thousand tokens a step for each picture, when the clip has no track. On HyperFlow H3 Flash on CUDA, about 7.0 thousand, with or without a track.
- For an edit, a fit over the tokens of the output, times the effect's own `cost_factor`. An edit never costs less than the model loads.

The figure counts Fast mode at the default speed and adds `Fast mode speedup` to `excludes`.
No run measured the time that Fast mode saves.
If a video has pictures and the time estimate has no cost for them, the plan adds
`Pictures` to `excludes`. This applies to a HyperFlow H3 Flash Generate on MLX. A Flash edit prices its pictures.
A plan with a reference clip or an audio reference gives no seconds: its `basis` is `unavailable`,
and `excludes` names "Reference clips" or "Audio references". No time estimate has a cost for them yet.
The constants are in the `estimate` field of each video model's capabilities.

A voice or music figure is the figure that the voice or music form shows beside its run button.
A voice plan needs the run's whole body, with its reference when the mode needs one, because the plan makes the run's own checks.
A voice figure reads the length of speech in `estimate.audio_seconds`: the mode's `seconds`, or the length that the script produces.
A mode whose `seconds` of 0 sizes the clip from the script declares `speech_rate` in its capability
`estimate`: `han_per_second`, `words_per_second` and `minimum_seconds`. The length is the Han
characters over the first rate plus the English words over the second, and at least the minimum.
AuK's Design and Clone declare it, so their plans and the form price an automatic length. AuK's Edit
does not: its 0 keeps the reference's length.
A song figure grows with the lyrics only. The engine picks the song's length.
`effective_options` holds the settings of the voice mode, such as `voice` and `ref_text`, or the settings of the song.
It leaves out the script, the style, the lyrics, the score, the media and a drawn seed.
A voice or music plan finds its model as the run does, so it also answers for a registered model that the picker hides.

```json
{
  "backend": "drama_3",
  "mode": "generate",
  "count": 1,
  "effective_options": {"temperature": 0.7, "top_p": 0.7, "top_k": 30, "max_tokens": 2048},
  "estimate": {
    "basis": "constants",
    "reference_count": 0,
    "audio_seconds": 3.2,
    "per_item_seconds": 4.5,
    "setup_seconds": 0.3,
    "total_seconds": 4.8,
    "excludes": ["weight download", "model load", "queue wait"],
    "stages": [{"name": "fixed", "seconds": 0.3}, {"name": "generation", "seconds": 4.5}],
    "load_seconds": null,
    "resident": false,
    "with_load_seconds": null,
    "may_add": []
  }
}
```

## Cut an audio selection

`POST /api/v1/audio/trim` cuts a WAV recording without a model or generation operation.
It also runs while Open Imagine generates another result.

```json
{
  "audio": {"name": "speaker.wav", "data": "<bare base64 of your WAV>"},
  "start_seconds": 0.25,
  "end_seconds": 1.25
}
```

The response is `audio/wav`. It preserves the sample rate, channel count, sample width, and selected PCM bytes.
`X-Studio-Duration` gives the exact output duration after sample rounding.
The rendered reference includes a complete named example with real WAV bytes.

Inputs must use uncompressed PCM with 1 to 4 bytes per sample.
The limits are 32 MiB decoded and 120 seconds.
Both bounds must be finite numbers within the source duration.
The end must follow the start. The selection must include at least one sample frame.
The server uses `round(seconds * sample_rate)` for each boundary.
Invalid requests return status `400` with the existing JSON error shape.

## Select a Voice model

The shipped Mac config opens Voice on `auk_flash` (AuK Flash on MLX); the shipped NVIDIA config
opens on `auk_flash` (AuK Flash on CUDA). Drama-3 (`drama_3`) stays available. Base AuK
(`auk_base` on MLX, `auk_base` on CUDA) is optional. Flash uses 4 steps. AuK uses 32 steps
and the upstream guidance setting. The AuK variants share their modes and templates.
Drama-3 declares Generate and Clone; all of them support ordered batches.

```json
{"backend": "auk_base"}
```

Send that payload to `POST /api/v1/voice/backend`.
Selection releases the previous model but loads no weights.
`GET /api/v1/voice/backends/auk_base` reads capabilities without selecting or loading it.
Shared state reports the selected model across tabs.

A generation request can set `"backend": "auk_base"` directly.
The server selects that model before the run, and each result records the actual model.
One batch uses one model. A request cannot switch models between its items.
A model switch returns `409` while an operation is active.
The first AuK run downloads about 1.75 GB beyond the shared Flash files, if those files are cached.

AuK Flash on CUDA (`auk_flash`) takes the same modes, fields and templates on an NVIDIA
GPU. Its first run downloads about 18 GB: `tencent/AuK-Flash` and the `Qwen/Qwen2.5-Omni-3B`
encoder at pinned revisions. It returns 24 kHz mono, takes four steps with guidance off, holds
about 21.5 GiB of device memory, and a 4 s run moves the machine by about 30.3 GiB. Choose it
by name; AuK Flash is the shipped default.

AuK on CUDA (`auk_base`) runs the base release on the same stack. It returns 24 kHz mono,
takes 32 steps with guidance 2, holds 29.4 GiB of machine memory, and a warm 4 s request took
28.5 s for Design, 12.0 s for Clone and 11.6 s for Edit. Its first run downloads about 18 GB
on a fresh machine, or about 6.3 GB when the shared encoder is cached.


## Drama-3 speech

Read `GET /api/v1/voice/backends/drama_3` without loading the model. Its default mode is `generate`; AuK defaults to `design`. Omitting backend uses the active Voice model. Send an explicit backend for a reproducible request.

```json
{
  "kind": "voice",
  "backend": "drama_3",
  "mode": "generate",
  "text": "[whispers] Keep your voice down. Someone is listening.",
  "temperature": 0.7,
  "top_p": 0.7,
  "top_k": 30,
  "max_tokens": 2048,
  "seed": 7
}
```

Use `POST /api/v1/operations` for asynchronous work, or `POST /api/v1/voice/generate` without `kind` for a synchronous WAV response. Drama-3 returns 44.1 kHz audio and chooses duration from the script. Its Templates target `text`, not `voice`. The selected engine does not expose Design, Edit, a target duration, or a generation-speed option.

Clone adds `"mode": "clone"`, `reference: {"wav_base64": "<actual WAV bytes>"}`, and `ref_text` containing the exact spoken reference words. References must be at most 15 seconds and 32 MiB. The adapter resamples API WAV inputs to native rate. A trimmed reference needs a corrected transcript. New scripts never become implicit references for later batch items.

A batch supplies `items: [{"text": "First line."}, {"text": "Second line."}]` under shared `kind`, `backend`, and optional reference/sampling settings. Up to 16 independent clips run in order with resident weights and cached reference conditioning. This preserves the same warm-engine advantage as consecutive single API calls; it is not parallel tensor batching.

Progress has an unknown total while Drama-3 generates. Do not derive completion from `max_tokens`: it is a safety cap per internal text chunk, and reaching it fails the operation. The server also rejects an entirely missing audio chunk. Short English synthesis, inline cues and cloning passed the initial checks. Unconditioned Chinese now completes on both engines but mispronounces: transcribing the same request, 帶傘 came back as 呆散 and 可能 as 河冷 on CUDA, and as 帶死 and 想和能回 on MLX. A clone with a reference transcript read that sentence correctly on both. For Chinese, send a reference. A longer repeated English script still reaches the cap; treat that as a measured limitation.

Drama-3 internally splits long scripts into 180-byte chunks and joins them into one continuous WAV. This is independent of the explicit API batch items and does not create extra gallery entries.

Drama-3 uses the pinned eight-bit MLX checkpoint. The UI automatically keeps the first 15 seconds of longer Clone references, including gallery selections and references carried over from AuK. Trimming clears a copied full-recording transcript: enter the exact words in the retained excerpt. API callers use `/api/v1/audio/trim` before submitting a reference longer than the model limit. Script and prompt fields expand while focused.

LTX Generate applies the pipeline's Gemma-3 prompt enhancer before video encoding by default, also for audio-conditioned generation. LTX-2.5 still uses its Gemma-4 tower for text encoding. Send `"enhance": false` to skip this pass, for a prompt that must reach the engine word for word. The page always enhances, and Edit never does. The Video Rewrite endpoint/button uses the same native Gemma-3 enhancer, independently of the selected Image model. With references, it reads the first attached image through Gemma’s vision tower using LTX’s native I2V instructions. Later references remain video keyframes and are not passed to the enhancer. Audio is used by the video generator, not read by the enhancer. The server remembers up to 128 exact Rewrite outputs and the first reference image’s SHA-256 identity (or text-only conditioning) for its lifetime. Generate with unchanged output and the same first reference image skips duplicate enhancement; changed text (including appended Looks) or a different first reference image enhances again. This applies equally to UI, direct API calls and explicit batches. Restarting the server clears this cache. Edit adapters retain their supplied prompt unchanged. Eligible Generate batches group enhancement by checkpoint and text/image strategy, loading each group once and freeing it before the next; they release the enhancement process before rendering. Item and render order stay unchanged. Auto retains per-item generation for measured regressions, including the enhanced LTX-2.5 two-item 1920×1088, 17-frame, 24-fps text case. Eligible LTX-2.5 text batches reuse the video pipeline within its measured geometry/memory limits. Other Generate batches render clips sequentially after shared enhancement. Mixed Edit batches retain per-item execution. One operation reserves the engine throughout both phases; enhancement is preparation, not a completed result.

On the CUDA host, LTX-2.5 (`ltx_2_5`) enhances with the checkpoint's own Gemma 4 E2B instead, inside the resident video process. Video Rewrite asks the same process, so a rewrite claims the LTX-2.5 model rather than freeing it, and the first rewrite loads that model when it is not loaded yet. It reads the first reference with the I2V instructions, as above. The server remembers the 128 latest Rewrite outputs as SHA-256 digests of the text and the first reference image, never the text itself, and a Generate of one of them skips the pass.

Each endpoint description now explains when to choose it, required discovery, how to use its output, and recovery choices. Start with `/api/v1/studio`, inspect a candidate's capabilities without switching models, then submit an operation and poll its status URL. Named template and adapter recipes are preferred when they match the task.

## Voice model contract and validation

Choose backend explicitly, then use only its discovered modes and parameters.

| Contract | Drama-3 (drama_3) | AuK (auk_base) / AuK Flash (auk_flash) |
|---|---|---|
| Modes / default | generate, clone / generate | design, clone, edit / design |
| No-reference speech | text with optional inline direction | text plus voice or a Design template |
| Clone | text, reference, exact ref_text | text and reference; no transcript required |
| Controls | temperature, top_p, top_k, max_tokens | seconds, convert; voice for Design |
| Reference / native WAV rate | at most 15 seconds / 44.1 kHz | at most 120 seconds / 24 kHz |
| Duration / progress | script-driven / indeterminate during synthesis | seconds=0 selects automatically / sampler steps |

Drama sampling defaults match the pinned MLX Audio implementation: temperature=0.7, top_p=0.7
and top_k=30. Open Imagine sets max_tokens=2048 per internal chunk, increased from the engine default of
1024 to allow more completion headroom. It remains a ceiling, not a target length; looping output may
run longer before failing. These are implementation and product defaults, not a Fish Audio
recommendation established as best for every task. See the [pinned MLX source](https://github.com/Blaizzy/mlx-audio/blob/2209e6d76c18d0a24f7ff64d35b4176258acd909/mlx_audio/tts/models/fish_drama3/drama3.py).
AuK uses the upstream 32-step setting; Flash uses its fixed 4-step path. See the
[AuK inference implementation](https://github.com/Tencent-Hunyuan/AuK/blob/9481474f107ee4d8dec959b3aed05b0627cebbf8/src/auk/infer/infer_gradio.py)
and [official Flash setup](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COMFYUI.md).
These settings have real-run coverage but have not been proven optimal by a systematic quality sweep.
Adapter chunking, voice-description wording and Chinese character conversion have targeted experimental
evidence; this does not establish universally best model settings.

Both use one model per ordered batch, at most 16 items, and the same operation/result/cancel contract.
The API checks supported modes, required inputs, declared parameter values, templates, seeds and decoded WAV limits.
Unknown top-level fields and parameters not declared by the selected mode are currently ignored, not rejected.
For example, seconds does not set Drama duration and temperature does not tune AuK. Do not rely on ignored fields.
Unknown template fields do reject the request. A supplied reference is rejected in modes that accept none.
Send backend and mode explicitly for schema validation: an omitted backend depends on server state and cannot
be fully checked by a static schema. Batch items inherit defaults; validate each merged item as a VoiceRequest.
Synchronous invalid requests return 400. Async 202 only acknowledges acceptance; inspect terminal status/error
for validation failures in the worker. API references over the model limit must be trimmed explicitly;
UI trimming is not applied to API payloads.

## Official Voice prompting references

Read the primary model guide first, then discover the selected Open Imagine model/mode.
For Drama put spoken words and inline directions in text. For AuK Design put only spoken words in text and
speaker attributes in voice, or select an offered template. For AuK Edit put the change instruction in text
and supply reference.wav_base64. Never paste upstream ChatML, CLI commands, or hosted request envelopes into text.

The guides describe upstream systems too. Open Imagine does not expose Fish hosted voice IDs/reference_id arrays,
multi-reference speaker casting, previous_takes/continuation editing, streaming responses, pronunciation
dictionary management, or an AuK Prompt Enhancer flag. Additional fields are ignored rather than enabling them.
Delivery/phoneme markup stays in the script passed to the local engine, but every upstream tag/language has
not been tested on the pinned MLX checkpoint. Language-switch markup is experimental upstream; local
unconditioned Chinese has measured completion failures. Prefer short probes and a clean reference where needed.
Upstream reference lengths, normalization controls, duration budgets and serving speeds do not override
Open Imagine discovery. Links were checked 2026-10-22; current upstream pages may evolve beyond our pinned engines.

| Model | Reference | Scope and use |
|---|---|---|
| drama_3 | [Drama-3 direction guide](https://docs.fish.audio/features/text-to-speech/drama-3) | primary: Delivery, sounds, pauses, word-scoped tags, language changes and phonemes. |
| drama_3 | [Drama-3 model examples](https://huggingface.co/fishaudio/drama-3#example-usage) | upstream examples: Point cues and continuation editing; Open Imagine does not expose continuation history. |
| drama_3 | [English pronunciation](https://docs.fish.audio/developer-guide/core-features/fine-grained-control/english) | upstream syntax: CMU Arpabet notation; test the desired pronunciation on the pinned MLX model. |
| drama_3 | [Chinese pronunciation](https://docs.fish.audio/developer-guide/core-features/fine-grained-control/chinese) | upstream syntax: Tone-number pinyin; local unconditioned Chinese has measured completion limitations. |
| drama_3 | [Japanese pronunciation](https://docs.fish.audio/developer-guide/core-features/fine-grained-control/japanese) | upstream syntax: Romaji and pitch notation; not independently certified by Studio. |
| drama_3 | [Recording a clone reference](https://docs.fish.audio/developer-guide/best-practices/voice-cloning) | shared recording advice: Recording quality; its hosted recording lengths do not override Open Imagine's 15-second limit. |
| drama_3 | [Emotion vocabulary](https://docs.fish.audio/developer-guide/core-features/emotions) | S2 background: Additional cue ideas. This page describes S2 and legacy S1; prefer the Drama-3 guide for syntax. |
| drama_3 | [Fine control background](https://docs.fish.audio/developer-guide/core-features/fine-grained-control) | mixed-version background: Pronunciation and older control forms; avoid copying legacy parenthesis syntax into Drama scripts. |
| drama_3 | [Fish documentation index](https://docs.fish.audio/llms.txt) | publisher index: Discover current canonical documentation; hosted API fields are not Open Imagine fields. |
| drama_3 | [Open-weight inference](https://speech.fish.audio/inference/#drama-3) | upstream runtime: Reference/transcript examples for the official runtime; Open Imagine uses a separate MLX adapter. |
| drama_3 | [Drama-3 serving cookbook](https://sgl-project.github.io/sglang-omni/cookbook/fishaudio_drama3.html) | model-card-linked integration: More request examples; reference limits, streaming and performance are specific to that runtime. |
| drama_3 | [Drama-3 vLLM recipe](https://recipes.vllm.ai/fishaudio/drama-3) | model-card-linked integration: Alternative serving examples, not parameters accepted by this Studio. |
| auk, auk_base | [AuK instruction cookbook](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md) | primary: Bilingual instructions across generation, editing, restoration and separation. |
| auk, auk_base | [AuK cloning and voice design](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md#1-speech-generation) | task instructions: Map the target script to text and the designed speaker to voice; Open Imagine builds the model instruction. |
| auk, auk_base | [AuK word and lyric edits](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md#2-content-editing) | task instructions: Edit instructions; upstream lyric recipes have input requirements and are not all locally validated. |
| auk, auk_base | [AuK acoustic edits](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md#3-acoustic-editing) | task instructions: Pitch, speed and volume instructions for Edit. |
| auk, auk_base | [AuK expressive edits](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md#4-paralinguistic-editing) | task instructions: Emotion, timbre, accent, nonverbal sounds and whisper conversion. |
| auk, auk_base | [AuK restoration and isolation](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md#5-enhancement--separation) | task instructions: Cleanup and source-isolation recipes; use an offered Edit template when available. |
| auk, auk_base | [AuK demo prompts](https://github.com/Tencent-Hunyuan/AuK/blob/main/src/auk/infer/infer_gradio.py) | publisher examples: Concrete English/Chinese instructions paired with example source audio and durations. |
| auk, auk_base | [AuK Prompt Enhancer](https://github.com/Tencent-Hunyuan/AuK#prompt-enhancer) | upstream tooling: Optional upstream instruction preparation; Open Imagine does not expose this CLI tool or a PE request flag. |
| auk, auk_base | [AuK ComfyUI notes](https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COMFYUI.md) | upstream integration: Duration and Flash examples; ComfyUI's shared 30-second budget is not Open Imagine's duration contract. |
| auk, auk_base | [AuK authors' audio demos](https://auk-project.github.io/) | authors' demonstrations: Listen to task examples; the site is maintained by the paper authors. |
| auk_base | [AuK model card](https://huggingface.co/tencent/AuK) | publisher model card: Base-model context and links; use Open Imagine's pinned MLX settings rather than copying inference flags. |
| auk | [AuK Flash model card](https://huggingface.co/tencent/AuK-Flash) | publisher model card: Distilled variant context; Open Imagine fixes the Flash sampler to four steps. |

## Official Image prompting references

For Qwen-Image-2.1 start with the [publisher model card](https://huggingface.co/Qwen/Qwen-Image-2.1),
[2.1 release examples](https://qwen.ai/blog?id=qwen-image-2.1), and
[official repository](https://github.com/QwenLM/Qwen-Image). These provide generation, editing,
text-rendering and transparency examples; they are not a separate comprehensive 2.1 prompt manual.
Describe the desired image concretely. In Edit, identify what changes and what should remain consistent;
when supplying multiple references, explain each image's role. For lettering, specify the exact words
and their placement. Use the model card's transparency wording only if the discovered local output path
supports the required alpha behavior; a prompt alone is not an output-format guarantee.

These sources describe the full upstream model. Open Imagine's selected backend capabilities determine reference
counts, dimensions, alpha output and available controls. Turbo is a separate accelerated checkpoint:
do not copy the full-model step count into Turbo requests. Use discovered defaults and named API examples.
Prompt examples are guidance, not proof that every upstream task works on the pinned MLX engine.
References checked 2026-10-22.

## Official Video prompting references

Start with Lightricks' [prompting guide](https://docs.ltx.io/api-documentation/implementation-guides/prompting-guide)
for shot framing, visible action, characters, camera movement, lighting and audio. Describe action in time,
make camera movement relative to the subject explicit, and put spoken dialogue in quotation marks.
For one take use a flowing present-tense description; match the amount of action to the requested length.
The guide's multi-shot section is explicitly about LTX-2.5. Use a continuous shot for uninterrupted camera
movement or dialogue in one framing.

| Reference | Scope and use |
|---|---|
| [LTX-2.5 model card](https://huggingface.co/Lightricks/LTX-2.5) | Version-specific upstream assets and examples. |
| [Text-to-Video](https://docs.ltx.io/open-source-model/usage-guides/text-to-video) | LTX-2.5 workflow and prompting examples. |
| [Image-to-Video](https://docs.ltx.io/open-source-model/usage-guides/image-to-video) | LTX-2.5 motion from an opening image; upstream first/last-frame controls are not automatically Open Imagine controls. |
| [Audio-to-Video](https://docs.ltx.io/open-source-model/usage-guides/audio-to-video) | LTX-2.5 supplied-audio conditioning; describe compatible visible action rather than contradictory dialogue. |
| [Workflow and asset compatibility](https://docs.ltx.io/open-source-model/reference/workflow-asset-compatibility) | Check 2.3 versus 2.5 compatibility before choosing an adapter. |
| [Publisher documentation index](https://docs.ltx.io/llms.txt) | Discover current guides and task-specific adapter instructions. |

The publisher covers hosted services, ComfyUI and native PyTorch. Open Imagine uses pinned MLX pipelines:
its discovered modes, adapters, reference formats, frame counts and size limits are the API contract.
Hosted retake/extend/reframe, duration prediction, HDR and other upstream workflows are not enabled by
adding their fields to an Open Imagine payload. Multi-shot prose does not create an API batch or guarantee cuts
on the pinned checkpoint. Open Imagine enhances LTX Generate prompts by default, including 2.3 and 2.5;
send enhance=false to keep a prompt word for word. The page always enhances. Rewrite remains
a separate API operation. References checked 2026-10-22.

## Video size

A video's `width` and `height` can have any ratio. Send the ratio of your picture to keep its
shape. The model's `shapes` are the sizes that the page offers. They do not limit the API.

A size must obey three rules:

- Each side is in the range from `min_dimension` to `max_dimension`.
- Each side is a multiple of `dimension_step`.
- The size has no more pixels than the largest size in `shapes`.

On MiniMax H3, for example, 640 x 480 keeps a 4:3 picture. The largest shape is 1280 x 704, so
1024 x 768 is also valid, but 1280 x 960 is too large. An effect with its own size keeps that
size. An adapter that doubles its reference accepts twice any size that obeys the rules, up to the
pixels of the largest shape that stays in range when it doubles.

A mode that reads a source clip keeps the source's size and rate, and refuses `width`, `height`
and `frame_rate`. A mode that sets `sized_source` is the exception: it makes the clip the request
names, so send `width`, `height`, `num_frames` and `frame_rate` by the rules above, as for a
generate run. MiniMax H3's Edit on CUDA sets it. The source goes on the short side of that size.

## Video Fast mode

LTX-2.5 offers optional Fast mode through `fast_mode: true`. Check the backend's `fast_mode`
capability before using it. It uses reduced transformer compute precision with the same q8
weights and sampling steps. Generated details and motion may differ even at the same seed;
speed varies by output size and conditioning. It is separate from Rewrite and prompt enhancement.

MiniMax H3, an optional plugin, also offers `fast_mode: true`, and it works another way. It runs
half the denoise steps on the same weights. It was measured up to 1024 x 576 at 124 frames with
one keyframe. A larger clip runs too, and it can repeat a subject or break the motion: the result
is for the person to judge. A backend like this sends `fast_mode_note` in its capabilities, a sentence that says what
its Fast mode does. The page shows that sentence in place of its own. An empty `fast_mode_note`
means the LTX-2.5 path.

MiniMax H3 on CUDA (`minimax_h3`) runs 4 steps in Fast mode instead of 8, as on the Mac,
at any size. It takes up to three stills on any frame. An `audio` track with no `role` is a
reference: it needs a picture or a reference clip, and it steers the sound the model generates,
as a voice or a sound to follow. The clip is not timed to it and does not carry it. A track with
`"role": "drive"` needs neither: the clip follows it and keeps it as its sound.
An extend on either H3 backend on CUDA takes a source of up to 145 frames at 24 fps, adds at most
328 frames, and takes one keyframe, on the last new frame.
HyperFlow H3 Flash on CUDA (`minimax_h3_flash`) takes the same inputs in six steps and has no
Fast mode: it refuses `fast_mode: true`.

```json
{
  "kind": "video",
  "backend": "ltx_2_5",
  "prompt": "A blue ceramic teapot on an oak table. Steam rises. Soft daylight, quiet room tone.",
  "width": 384,
  "height": 384,
  "num_frames": 49,
  "frame_rate": 24,
  "seed": 7,
  "fast_mode": true
}
```

POST this to `/api/v1/operations`, or omit `kind` for `/api/v1/videos/generate`.
The same field applies to image/audio-conditioned Generate and `/api/v1/videos/edit`; supply
that mode's normal references, audio, or clip/adapter fields. Omit it or send false to restore
default rendering on the next request, without restarting Studio. It must be a JSON boolean.
A model without Fast mode rejects true. A video batch sets it once at the top level; items cannot override it.
Operation `settings.fast_mode` records an explicitly submitted value. The UI names the option
Fast mode and records it with the result. Watching another client's operation temporarily shows
its setting while preserving the observer's own setting for the next render.

## Video audio track

A Generate run renders audio with the clip. Send `include_audio: false` to write a silent MP4 and
skip the audio decode and mux. The model still generates the audio latents, so the picture does not
change. Check the mode's `can_skip_audio` capability before using it. The model's own
`can_skip_audio` says that some mode can.

```json
{"kind": "video", "prompt": "A kite over the sea.", "width": 768, "height": 448,
 "num_frames": 121, "frame_rate": 24, "seed": 7, "include_audio": false}
```

Default true; it must be a JSON boolean. Only a mode whose `can_skip_audio` is true takes false: a
mode that reads a clip, an Edit, Extend or Video to audio, keeps its sound, and the refusal reads
"This mode keeps its sound. Turn the sound on." A model that can never leave its sound out
shows no switch, so it reads "This video model always makes its sound. Send include_audio true,
or leave it out." A run that takes audio, a track or an audio
reference, keeps its sound too, so the pair is refused. A backend that sends
`audio_track_note` in its capabilities treats the track another way, and the note says how; the
page shows it under the switch. MiniMax H3 on CUDA reads a reference track as a voice or a sound to
follow and returns the sound it generated, not timed to the track; a drive track it keeps. A batch
may set it per item.
The UI names the option Audio track and offers it in Advanced on a Generate run.

## LoRAs

A model that offers LoRAs lists them in `/api/v1/studio`. For an image model they are on each
mode, as `loras` and `max_loras`. For a video model they are on its capabilities, beside
`loras_with_audio`. The page calls them add-ons, and shows each as a slider in Advanced, where
0 is off. Send the picks as `loras`, a list of `{id, strength}` objects:

```json
{
  "kind": "image",
  "backend": "example_image",
  "prompt": "A pear on a table",
  "loras": [{"id": "example_warm", "strength": 0.8}]
}
```

A pick without `strength` gets the LoRA's own `strength`. A pick at strength 0 is off: Open Imagine
checks it, then leaves it out, so it does not count toward `max_loras`. Open Imagine refuses an
unknown id, a repeated id, a strength outside the LoRA's range, and more picks than
`max_loras`. The model gets each LoRA's `trigger` words after the prompt, unless the prompt
holds them already. The result records the prompt that you sent, without them. An empty list,
or no field, means no LoRA.

A video LoRA lists `modes`, the mode ids it runs in; an empty list means every mode. A pick in
another mode gets `400`, "LoRA {id} runs only in {modes}.", and the page offers the LoRA only in
its modes. A LoRA's `credit` is the line its author asks a result to carry. The page shows it
beside the LoRA and beside each clip the LoRA made.

A LoRA can change what its modes take. `keyframes` is `[fewest, most]` keyframes it adds, in place
of the mode's own; in a mode that keeps its source's length they are pinned on the source's
timeline, and the model's gateway refuses one outside the decoded source. A mode with
`takes_loras: false` offers no LoRA and refuses a pick. `pictures: false` takes the mode's plain
pictures away, with its reference clips, and its audio references on a mode with no drive. A run that picks such a LoRA is checked against the mode with those changes.

The result records the LoRAs that ran, each at the strength it got: `loras` on each image and
each batch item, and the `X-Studio-Loras` header, a JSON list, on a video's MP4.

A finished video also reports `lora_skips`: each LoRA the run applied only in part, as
`{"id", "skipped", "total", "blocks"}`. A distilled model can remove whole transformer blocks,
and an adapter trained on the full model has layers there that never run. `skipped` counts
only those layers, `total` counts all of the adapter's layers, and `blocks` lists the removed
blocks they belong to. Both counts are layers as that engine loads them, so do not compare
them across platforms. A LoRA with nothing skipped has no entry. A layer that fails for any
other reason refuses the run: "LoRA {id} has parts this model cannot take ({n} of {m}). No clip
was made."

Every item of a video batch must pick the same LoRAs. Set `loras` once at the top level. A
video mode with `loras_with_audio: false` refuses LoRAs on a request that sends `audio`, or a sound in
`references`, in any role. The plan refuses them the same way. A mode takes the
model's `loras_with_audio` unless it declares its own.

## Prompt Assistant (POC)

`GET /api/v1/prompts` lists the language models and the Prompt Profiles. `POST /api/v1/prompts/enhance`
and `POST /api/v1/prompts/refine` answer with the prompt in the response. `POST /api/v1/prompts/model`
selects the default language model. A text-only model answers 400 to a request with `images`; the
studio never drops them. Both take `custom_instructions`, the caller's own rules for each prompt.
Send `reference_labels` from a video plan, and optional `image_labels` to name each attached image
when the plan order does not fit the images. `generation_mode` states the generation workflow apart
from the profile's writing grammar. The answer carries `warning`, empty unless a quoted request line is
missing from the answer's `<d>` tags after one retry, a tag is mismatched, a sectioned Refine
changed a section the instruction did not name, or the answer holds an `<Audio N>` or `<Video N>`
label, or a task type that needs one, that neither the request text nor the plan names. The H3
profile's `extend` mode writes the new part of the studio's Extend: it takes at most one picture,
the ending frame on the last new frame, with no `<Picture N>` label. A sectioned Refine also
answers `changed_sections` and a structural `diff`. `attempts`, `selected_attempt` and
`max_peak_memory_gib` report the cost of a retry. The request answers 409 while a queued or running
operation owns the slot, and 503 until the
guide and the weights are on disk. `uv run studio --prepare` fetches both. The routes refuse
`X-Studio-Private-Key`. A run holds no plaintext copy beyond the request: the prompt cache of a warm
model holds the last request in memory until the model is freed.
See [docs/reference/prompt-assistant.md](docs/reference/prompt-assistant.md).

## Installed model plugins

A model plugin is a Python package that adds models. The agent skills in `plugins/open-imagine` are something else.

Installed and enabled model plugins appear in `/api/v1/studio` with their own capabilities.
Their IDs work with the existing Image, Video, Voice and batch operation endpoints. Always read
the selected model's modes, parameters, sizes and limits; built-in model recipes do not apply
implicitly to plugins. A plugin without its own rewriter has no Rewrite capability.
See [adding a model](docs/how-to/add-a-model-plugin.md) and [the plugin contract](docs/reference/model-plugins.md).


## Layout to Render

Use `POST /api/v1/videos/edit` with `adapter: "layout-to-render"`, or submit the same
payload through `/api/v1/operations` with `kind: "video", mode: "edit"`.
The layout MP4 in `clip` supplies camera, framing and motion. Exactly one image in `references`
must depict its first frame with the desired materials and lighting (`frame_index: 0`, recommended
`strength: 1`). Open Imagine maps that image to virtual position -1 and reapplies both references in
both stages. Other shipped Edit adapters accept no image references.
Describe the finished shot in one or two sentences; avoid describing the clay/blockout source.
Use 24 fps, supported dimensions divisible by 64 and 8k+1 frames. The official known-good size
is 1920×1088. Install the Layout-To-Render adapter and the LTX-2.5 pack's v1_0 spatial upscaler;
missing upscaler files fail clearly.
On the Mac, the result carries the source clip's first audio track, padded with silence or cut to
the result's length, and a source with no audio track gives a result with no audio track. The Mac reads the source's first frames at the source's own
rate, so a source that is not at 24 fps drifts against its track. CUDA keeps the source's first
audio track the same way. It reads the source's frames on the result's timeline, so a source at
another frame rate does not drift; a source whose audio starts later than its video still does.
The rendered docs contain a complete example with explicit base64 placeholders.
[Official guide](https://docs.ltx.io/open-source-model/vfx-post-production/layout-to-render) ·
[Model card](https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Layout-To-Render).

## Music jobs

Music uses `kind: "music"` in the shared operations API. Read `/api/v1/studio` for available models.
Read `/api/v1/music/capabilities` for the selected model or `/api/v1/music/backends/yue_2` without changing selection.
Install the [Music runtime and weights](docs/how-to/music.md#install-weights) before a real run.

| Mode | Required inputs | Result |
|---|---|---|
| `generate` | Style and lyrics, or Style with `instrumental: true` | 48 kHz stereo WAV |
| `plan` | Same inputs as Generate; `cot: full` or `melody` | JSON score without audio |
| `transcribe` | `reference_audio` | JSON score and transcription metadata |
| `cover` | `reference_audio`, Style, and lyrics or `instrumental: true` | New performance as stereo WAV |
| `retake` | ACE only: `retake_of`, new seed, and either `retake_seconds` or `retake_abc_prefix` | New version after the cut time or score prefix |

ACE Music declares `streaming: true`, `retake: true`, `loop_depths: [1, 2, 3]`,
`default_loop_depth: 2`, `score_tools: true` and `prompt_examples: true` in its
capabilities. ACE accepts `loop_depth` (1, 2 or 3), `score_semitones` (-12 to 12) with
`score_octaves` (-2 to 2) when `abc` is supplied, and the retake fields. Other Music models
refuse these fields.

For API instrumentals, explicitly send `"instrumental": true`. Blank lyrics alone fail validation.
The browser sets this flag for you when its Lyrics field is blank.

For example, this request returns `400` with `lyrics must contain 1 to 20000 characters`:

```json
{"kind": "music", "style": "Warm acoustic piano.", "lyrics": ""}
```

Add the explicit flag to generate an instrumental:

```json
{"kind": "music", "style": "Warm acoustic piano.", "lyrics": "", "instrumental": true}
```

Supply sectioned lyrics for vocals. Transcription does not require Style or lyrics and does not transcribe sung words into Lyrics.
Send full descriptions in `style`; the browser's Genre and Style preset chips expand text before submission.

Use `abc` with `mode: generate` to render a supplied score. `cot` must be `full` or `melody`.
Non-instrumental rendering preserves the supplied ABC text. Instrumental rendering can transform the score to move vocal melody into instrumental parts.
Reference modes reject a simultaneous `abc` value. Encode actual audio bytes as bare base64 in `reference_audio`; use `reference_name` for the filename.
The decoded limit is 32 MiB. Uploaded reference bytes stay out of public operation and item settings.

`steps` accepts 8, 16, or 32. YuE2 defaults to 32 steps and takes `cfg_scale` from 0 through 5;
ACE defaults to 16 steps and takes `cfg_scale` from 1 through 20. Both default `cfg_scale` to 1.
Read `default_steps` and `cfg_scale_range` from the capabilities.
On YuE2, duration follows the generated composition and there is no fixed-duration request field.
A model that publishes `duration_range` (ACE) accepts `duration` and `max_duration` in seconds within
it, and a model with `plan_controls: true` also accepts `bpm`, `keyscale`, `timesignature`,
`language` and `plan_caption`.
Instrumentals and score planning require `cot: full`, or `melody` on a model that lists it (YuE2). A token-cap failure does not produce a successful incomplete song.

`sampling` overrides the engine's own sampling for both the score planning stage and the
synthesis stage. Omit it, or omit a field inside it, to keep that stage's own default.

| Field | Range | What it does |
|---|---|---|
| `temperature` | 0 to 5 | Variation between runs |
| `top_p` | 0.01 to 1 | Probability mass kept at each step |
| `top_k` | 1 to 1000, integer | Candidate tokens kept at each step |
| `repetition_penalty` | 0.01 to 10 | Higher repeats less |
| `penalty_window` | 1 to 100, integer | How far back the penalty looks |
| `max_tokens` | 1 to 16000, integer | The most tokens one stage may write |

```json
{"kind": "music", "style": "Warm acoustic piano.", "lyrics": "[Verse]\nQuiet road",
 "sampling": {"temperature": 0.8, "repetition_penalty": 1.3, "max_tokens": 4096}}
```

The same values reach both stages. `max_tokens` is a safety limit, not a target length: a song
that reaches it is kept, and its ending may be missing. `metadata.cut_short` then names the stage that
stopped: `score`, `singing` or both. The field is absent when the run finished. The page's Advanced section
carries the same six fields, and a blank field keeps the engine default.

### ACE Music live stream, FLAC, plan, examples and score tools

- `GET /api/v1/operations/{id}/stream` returns NDJSON for a single Music operation. Each
  audio line is `{"type":"audio","start":N,"end":N,"sample_rate":48000,"format":"s16le","pcm":BASE64}`.
  The final line is `{"type":"end","status":STATUS,"error":""}`. Use `?after=N` to skip the
  first N buffered lines. The private-key rule is the same as the result route: a private
  stream answers only its owner and returns `404` otherwise. Chunks stay in server memory.
- `GET /api/v1/operations/{id}/flac` converts a retained Music WAV result to 24-bit FLAC in
  memory and returns `audio/flac`. It follows the same private ownership rule.
- `GET /api/v1/operations/{id}/plan` returns the versioned Music plan JSON, including the
  request inputs and the returned score and length when present.
- `GET /api/v1/music/examples` returns the pinned 200-prompt ACE example library. Optional
  filters are `language`, `family`, `style`, `query` and `source`. The response holds
  `examples`, `count`, `total`, `languages` and `families`. Unknown filters return `400`.
- `POST /api/v1/music/score/transform` accepts `abc` with optional `score_semitones` and
  `score_octaves` and returns `{"abc": ...}`.
- `POST /api/v1/music/score/mashup` accepts `melody_abc` and `accompaniment_abc` and returns
  `{"abc": ...}`. Both scores need matching `K:`, `M:`, `L:` and `Q:` headers. This combines
  scores; it does not separate audio stems.

A retake needs a completed audio session that is still warm in the worker. The worker keeps
the two most recent completed sessions in memory. Releasing or restarting the child drops
them, and a retake then returns `400` with `music.retake_source` or an input refusal that
asks for a new generation. Score-prefix retakes require a complete bar prefix of the original
score. `loop_depth` changes reload the language-model pipeline. Time and memory estimates
cover the measured ACE builds at depth 2; depth 1, 3 and retakes run unmeasured.

### Runnable Python client

Save this standard-library example as `music_api.py`. It submits one operation, polls its own ID, and saves retained results under `music-api-output`.
The `cancel` command starts a vocal request and immediately cancels that same ID. It never cancels another client's operation.
The `batch` command runs two items serially with shared defaults and explicit item overrides.
Set `STUDIO_PRIVATE_KEY` to a random key for private jobs. The client sends it on submissions, polling, cancellation, and downloads.
Music audio, scores, metadata, and batch results follow the [private operations](#private-operations) contract.
Keep the same key for repeated downloads or recovery after restart. Other callers receive `404`, including on metadata routes.
Server-side private storage is encrypted. This example saves your authorized downloads as plaintext files on the client machine.
Choose a protected output folder, or keep downloaded bytes in memory if you need no plaintext files.

```python
import base64
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = os.environ.get("STUDIO_URL", "http://127.0.0.1:8765").rstrip("/")
LYRICS = "[Verse]\nMorning light crosses the floor\nFootsteps gather at the door\n\n[Chorus]\nCarry this song into the day\nLet the bright notes lead the way"
STYLE = (
    "Use a pop arrangement with a steady pulse and a clear melodic hook. Feature acoustic piano and warm lead vocals."
)


def request(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {} if body is None else {"Content-Type": "application/json"}
    private_key = os.environ.get("STUDIO_PRIVATE_KEY")
    if private_key:
        headers["X-Studio-Private-Key"] = private_key
    with urlopen(Request(BASE + path, data=body, headers=headers), timeout=60) as response:
        return response.read(), response.headers.get_content_type()


def read_json(path, payload=None):
    body, _ = request(path, payload)
    return json.loads(body) if body else None


def build_payload(choice, filename=None):
    common = {"kind": "music", "backend": "yue_2", "cot": "full", "steps": 32, "cfg_scale": 1, "seed": 42}
    vocal = {**common, "mode": "generate", "style": STYLE, "lyrics": LYRICS, "instrumental": False}
    instrumental = {
        **vocal,
        "style": "Warm acoustic piano with a clear melody and gentle rhythmic accents.",
        "lyrics": "",
        "instrumental": True,
    }
    examples = {
        "vocal": vocal,
        "instrumental": instrumental,
        "plan": {**instrumental, "mode": "plan"},
        "batch": {
            **vocal,
            "items": [{"seed": 42}, {"seed": 43, "lyrics": "", "instrumental": True, "style": instrumental["style"]}],
        },
        "cancel": vocal,
    }
    if choice in examples:
        return examples[choice]
    if choice not in {"render", "transcribe", "cover"} or not filename:
        raise SystemExit("Choose vocal, instrumental, plan, batch, cancel, or render/transcribe/cover FILE")
    source = Path(filename)
    if choice == "render":
        return {**instrumental, "abc": source.read_text(encoding="utf-8")}
    reference = {
        "reference_audio": base64.b64encode(source.read_bytes()).decode("ascii"),
        "reference_name": source.name,
    }
    return {**(vocal if choice == "cover" else common), **reference, "mode": choice, "transcription_task": "full"}


def poll(operation):
    while True:
        current = read_json(operation["status_url"])
        if current["status"] not in {"queued", "running", "stopping"}:
            return current
        time.sleep(1)


def download(result_url, folder):
    folder.mkdir(parents=True, exist_ok=True)
    body, media_type = request(result_url)
    suffix = ".wav" if media_type == "audio/wav" else ".json"
    (folder / ("result" + suffix)).write_bytes(body)
    document = json.loads(body) if suffix == ".json" else {}
    if "items" in document:
        for item in document["items"]:
            download(item["result_url"], folder / str(item["index"]))
        return
    details = read_json(result_url.removesuffix("/result") + "/metadata")
    (folder / "metadata.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
    (folder / "score.abc").write_text(details["score"], encoding="utf-8")


def main():
    choice = sys.argv[1] if len(sys.argv) > 1 else "vocal"
    payload = build_payload(choice, sys.argv[2] if len(sys.argv) > 2 else None)
    capabilities = read_json("/api/v1/music/backends/yue_2")
    print("Music modes:", capabilities["modes"])
    operation = read_json("/api/v1/operations", payload)
    folder = Path("music-api-output") / operation["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "receipt.json").write_text(json.dumps(operation, indent=2), encoding="utf-8")
    print("Operation:", operation["id"], flush=True)
    if choice == "cancel":
        try:
            request(operation["status_url"] + "/cancel", {})
        except HTTPError as error:
            if error.code != 409:
                raise
            print("The operation finished before cancellation was accepted.")
    current = poll(operation)
    (folder / "status.json").write_text(json.dumps(current, indent=2), encoding="utf-8")
    if current.get("result_url"):
        download(current["result_url"], folder)
    print(current["status"], folder)
    if current["status"] == "failed":
        raise SystemExit(str(current.get("error", "Music operation failed")))


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(f"HTTP {error.code}: {error.read().decode('utf-8', errors='replace')}")
    except URLError as error:
        raise SystemExit(str(error.reason))
```

Run one command at a time. Set `STUDIO_URL` when your server uses another address.
For `render`, replace `<operation-id>` below with the ID printed by your successful `plan` command.
For reference modes, supply an actual recording instead of an encoded placeholder.

```sh
python3 music_api.py vocal
python3 music_api.py instrumental
python3 music_api.py plan
python3 music_api.py render "music-api-output/<operation-id>/score.abc"
python3 music_api.py transcribe reference.wav
python3 music_api.py cover reference.wav
python3 music_api.py batch
python3 music_api.py cancel
```

The example renders supplied scores as instrumentals. For a vocal score, use `instrumental: false` and provide its matching lyrics.
The example uses `transcription_task: full`. Choose the scope that matches what you want to keep from the reference:

| `transcription_task` | Musical scope |
|---|---|
| `full` | Melody and chords |
| `melody-full` | Vocal and instrumental melody |
| `melody-vocal` | Vocal melody only |

One request makes one result. For variations, submit `items` with explicit seeds; the advertised maximum is 16 items.
The batch result is a manifest, even after failure or cancellation. Download each completed item's `result_url`; indices start at one.
Item metadata uses `/api/v1/operations/{id}/items/{index}/metadata`. A batch has no single Music metadata result.
The client saves JSON scores, WAV audio, metadata, and ABC files. Metadata also retains available MIDI/LAB artifacts as base64.

### Completion, timing, and retention

A `202` response acknowledges the operation; it does not mean generation succeeded. Poll until `succeeded`, `failed`, or `cancelled`.
A running single result returns `409`. A batch manifest exposes completed items while later items run.
The client downloads partial batch results before reporting a terminal failure.

Invalid requests return `400`; a busy synchronous route or stale cancellation returns `409`.
A full asynchronous queue returns `429`. Missing Music support returns `503`.
Engine failures appear in the operation's `error` field. Poll a queued operation instead of retrying it.
A refusal with a stable code also sets `error_code`, such as `setting.range` or `music.reference_missing`, and `error_values`, such as the setting and its limits. Every JSON error body carries the same two fields beside `error` when the refusal has a code, whatever its status: `400`, `404`, `409`, `429` or `503`. `POST /rewrite` answers `200` with `error`, and it carries them too. Both fields are absent when the refusal has no code, and absent from a private operation's record that Open Imagine reads back from disk, whose `error` is the generic sentence. The `409` for a model that is not prepared is the exception: it sends `code`, not `error_code`, as "Prepare a model" describes. A Music refusal adds `workspace` with the value `music` to `error_values`, so a page names the setting by the Music form's word. A value past a voice model's noted maximum adds `note`, the model's limit note in English, such as where a longer call fits, and `note_key`, its stable key: the backend and the setting, such as `auk_base.seconds`. Match on `note_key`, not on the words of `note`. Match on `error_code`, not on the words of `error`; `error` keeps the English sentence.
Public results expire after at most ten minutes. The 32-operation and 256 MiB limits can evict them sooner, including metadata.
Restarting the server clears public history. Private results remain encrypted for one hour after completion and survive restart.
Expired or deleted results return `404`. Save downloads promptly; browser Keep is separate.

Use `finished_at - started_at` from the operation for total processing time; `seconds` describes output audio duration.
For batches, those operation timestamps cover the whole batch. Do not report them as each item's generation time.
Nested engine timings describe individual phases and can overlap with other recorded timing scopes.
`metadata.transcription_cache_hit` marks reuse of a reference transcription.
On a cache hit, `metadata.transcription.elapsed_seconds` describes the original transcription, not work performed for the current request.
The worker retains one successful transcription for the same audio bytes and transcription task. Releasing the worker clears that cache.

The synchronous `POST /api/v1/music/generate` accepts the same single-job fields and returns WAV or JSON according to mode.
Prefer asynchronous operations for polling, cancellation, retained metadata, and serial batches.

A successful synchronous response includes its ID in `X-Studio-Operation`.
Use that ID with `/api/v1/operations/{id}/metadata` to fetch the score and generation details.
The synchronous endpoint rejects `X-Studio-Private-Key`; use asynchronous operations for private Music jobs.
After saving `music_api.py` above, run this public header example beside it with `STUDIO_PRIVATE_KEY` unset:

```python
import json
from pathlib import Path
from urllib.request import Request, urlopen
from music_api import BASE, build_payload, read_json
import os

if os.environ.get("STUDIO_PRIVATE_KEY"):
    raise SystemExit("Use the asynchronous client for private Music jobs.")
payload = json.dumps(build_payload("instrumental")).encode("utf-8")
request = Request(BASE + "/api/v1/music/generate", data=payload, headers={"Content-Type": "application/json"})
with urlopen(request, timeout=3600) as response:
    operation_id = response.headers["X-Studio-Operation"]
    Path("synchronous.wav").write_bytes(response.read())
metadata = read_json(f"/api/v1/operations/{operation_id}/metadata")
Path("synchronous-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
```

## App-wide settings

`GET /api/v1/settings` returns `{"require_memory_estimate": false}` by default.
The same object is included as `settings` in `GET /api/v1/studio`.

`POST /api/v1/settings` accepts exactly one boolean:

```json
{"require_memory_estimate": false}
```

This changes the policy for all workspaces and callers and persists it across
restarts. The UI exposes it in Settings → Generation. Stub servers keep the setting
only for their session. Unknown keys and non-boolean values return 400; these
routes refuse `X-Studio-Private-Key`. The file holds no operation data.

With `true`, Open Imagine checks a measured setup against the memory available when the run
starts, and refuses it with 503 if it does not fit. The check counts the memory of a model
that the run unloads first as free. The operation carries `memory_check` with one of three values:

- `"measured"`: measured rows cover the request. Open Imagine checks it.
- `"bounded"`: the figure is a bound inferred from other setups, not a measured peak, such as a
  variant never run in this combination or a build that borrows a larger build's figure. Open Imagine
  checks it like a measured one.
- `"unmeasured"`: no figure exists. The request runs unchecked.

On MiniMax H3 and HyperFlow H3 Flash on MLX, a Generate with a reference clip or an audio reference
is `unmeasured`: no row covers one yet.

On CUDA, MiniMax H3 and HyperFlow H3 Flash count all three supported keyframes in the Generate estimate.
Three keyframes give a `bounded` estimate when the request fits the model's estimate range.
Requests beyond the media line remain `unmeasured`.

On MiniMax H3 and HyperFlow H3 Flash on CUDA, measured rows cover a Generate with reference clips
and sounds up to 108,908 packed rows: a 1280 × 704 clip of 345 frames from a 14.40 s reference
clip with its sound. There the figure is 107.4 GiB on MiniMax H3 and 88.6 GiB on HyperFlow H3
Flash. An Edit has measured rows up to 47,932: a 1280 × 704 clip of
124 frames from a 124-frame source with nine pictures. An Edit reads at least what the same
request reads as a Generate without its source, except that a Generate figure that is only a bound
never replaces a measured Edit row. An Extend has them up to 96,250: 328 new
frames at 1280 × 704. Video to audio has them up to 104,974 on MiniMax H3, a 345-frame 1152 × 896
source, and up to 91,790 on HyperFlow H3 Flash, a 345-frame 1280 × 704 source. Video to audio from a source
of unknown size counts as the largest one, so it reads 97.2 GiB on MiniMax H3 and is `unmeasured` on HyperFlow H3 Flash. A
larger request, and an Edit with a LoRA, is `unmeasured`. Before a video run starts, Open
Imagine reads the size, length and sound of each clip, sound and source from its bytes, and checks
the memory again with them, for each batch item too. A size, length or sound fact that the request
sent does not count at that check.

In a batch, the items with a figure decide the check. One unmeasured item marks the batch
`unmeasured`; otherwise one bounded item marks it `bounded`. With `false`,
Open Imagine skips the free-memory check and the operation has no `memory_check`. The refusal of a
request the calibrated machine can never hold still applies, as described at the top. A policy change
does not cancel operations already admitted.

### Model release policy

`GET /api/v1/studio` includes `memory` with `policy`, `boundary_gib`, and the IDs of
the resident models. The `[memory]` table in `studio.toml` sets the policy at startup:

```toml
[memory]
policy = "boundary"
boundary_percent = 84
```

`immediate` is the default. It frees the loaded model when another model runs, or
when the page leaves its workspace. `boundary` keeps loaded models and frees the
oldest first, and only when the next model's resident footprint would take the total
past `boundary_percent` of physical memory. A model with no measured footprint is
never kept. The boundary controls retention. When memory checks are enabled,
Open Imagine checks a run's peak against free memory with the 8 GiB system reserve.

Under `boundary`, an image rewriter with a measured footprint stays loaded between rewrites. It
appears in `resident` as `<backend>:rewriter`, for example `qwen_image_2_1_turbo:rewriter`, and
is the first model freed when a run needs room. A rewrite never frees a model for itself: when
the rewriter fits neither the boundary nor the memory free on the machine less the 8 GiB
reserve, `POST /api/v1/images/rewrite` and a `rewrite` operation answer `503` and free nothing.
This check runs whether or not memory checks are enabled.
A rewriter with no measured footprint cannot be checked, so its rewrite frees the loaded models
first, as under `immediate`.

`POST /api/v1/memory/release` frees every model under either policy. The page's
workspace switch follows the policy. **Settings → Memory** lists the loaded models by
name and has a Release button that calls this route; during a run the route answers `409`
and the button says to wait for the run to end.

## Model storage and cleanup

In the page, **Settings → Model storage** uses these routes. The model files and the memory
policy are shared by everyone who uses the server.

`GET /api/v1/model-storage` lists provider-declared installed assets, including optional
models hidden from the model picker. It returns `available`, an inventory `revision`,
`models` (`id`, `name`, `workspace`) and `assets` (`id`, `label`, `location`, `kind`,
`source`, `bytes`, owning `models`, and a `blocked` reason). Location is a cache repository
ID or a local basename. Stub servers return `available: false` without reading real caches.

`POST /api/v1/model-storage/plan` accepts model IDs and an optional runtime choice:

```json
{"models": ["qwen_image_2_1_turbo"], "include_runtime": false}
```

The response has `remove`, `retain`, reclaimable `bytes` and `revision`. Retained assets
include a `reason`: shared with an unselected model, runtime not selected, externally
managed, or overlapping another declared path. Review this before deleting anything.

`POST /api/v1/model-storage/remove` accepts the same selection plus the preview's
`revision`. It returns removed asset IDs and reclaimed bytes. Changed files invalidate
the preview (`400`); active operations or model loading block deletion (`409`). Open Imagine
releases resident engines before removal. No route accepts filesystem paths.

Cleanup covers explicitly declared built-in weights and selected dedicated runtimes.
Hugging Face repositories are removed through its cache API, retaining blobs referenced
by other revisions. Repositories used outside Open Imagine cannot be detected; other apps may
need to download those files again. A model whose files are removed needs a prepare again
before it runs. Shared built-in assets require selecting every owning
model. Configured installed-plugin checkpoints are protected. Unmanaged paths, symlinked
roots and overlapping declarations require manual management. Root cache folders are never
removed. Generated results, browser galleries, configured user LoRAs, shared UV environments,
and prompt-rewriter downloads are outside this cleanup scope. A declared weights folder
containing a configured user LoRA or the private-result directory is protected as a whole. A later run can download
missing weights again; configuration and model visibility are unchanged.

All three endpoints refuse `X-Studio-Private-Key`. They do not inspect operation contents.
