# Open Imagine Voice API

Use live discovery as the contract. The examples below show transport and workflow. Choose
the actual backend, modes and limits from the running server.

## Discover without changing selection

| Route | Read for |
|---|---|
| `/api/v1/state` | The one active operation across all media modes |
| `/api/v1/studio` | The active Voice backend, the listed backends and `private_operations` |
| `/api/v1/voice/capabilities` | The selected Voice backend's modes, settings, templates and limits |
| `/api/v1/voice/backends/{id}` | A listed backend's contract, without selecting or loading it |
| `/api/v1/openapi.json` | Request schemas and named examples |

A listed backend is not proof that its weights are installed. `POST /api/v1/voice/backend` with
`{"backend": "auk_base"}` changes the model for every caller and answers `409` during a run.
Ask the user first. Send `backend` in each request instead, so the request reproduces.

## The models

| | AuK Flash (`auk_flash`) | AuK Base (`auk_base`) | Drama-3 (`drama_3`) |
|---|---|---|---|
| Modes | design (default), clone, edit | design (default), clone, edit | generate (default), clone |
| Output | 24 kHz mono | 24 kHz mono | 44.1 kHz |
| Length | `seconds` 0 to 120; 0 sizes it from the script | Same; at most 60 on CUDA | Follows the script |
| Reference | One WAV, up to 120 s | One WAV; at most 64.5 s on CUDA | One WAV, at most 15 s and 32 MiB, plus `ref_text` |
| Measured | M5 Pro: 328 character design 10.0 s, clone 8.7 s. CUDA: a 4 s design 3.3 s | CUDA: a 4 s design 28.5 s, clone 12.0 s | M5 Pro: 7 words 4.0 s, 83 words 39.3 s |
| Download | About 18 GB on CUDA | About 1.75 GB more on MLX | About 42 GB; peak memory about 41 GiB |

AuK speaks about 5.3 Han characters or 2.7 English words per second, and never less than 1.5 s.
The Mac splits a long script into calls of 12 s, CUDA into calls of 25 s. Drama-3 splits a script
into 180 byte chunks and joins them into one WAV. A Drama-3 script of 200 words or more fails at its
token limit, and one 10 word run also failed at the cap. `max_tokens` is a safety cap per chunk,
and reaching it fails the operation. Keep Drama-3 scripts short and retry a failed seed once.

## Submit

Send `POST /api/v1/operations` with `kind: "voice"` for asynchronous work. `POST
/api/v1/voice/generate` without `kind` returns WAV bytes and answers `409` while busy. A reference
is `{"name": "speaker.wav", "wav_base64": "<bare base64 of the WAV>"}`. Do not send a path or a URL.

AuK design:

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

AuK clone sends `"mode": "clone"`, the new `text` and one `reference`. AuK edit sends a template
with its values. The server compiles the instruction:

```json
{
  "kind": "voice",
  "backend": "auk_flash",
  "mode": "edit",
  "template": "Speed",
  "template_values": {"speed": "1.5"},
  "reference": {"name": "speaker.wav", "wav_base64": "<bare base64 of the WAV>"},
  "seconds": 0,
  "convert": "off"
}
```

Drama-3:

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

A Drama-3 clone adds `"mode": "clone"`, the `reference` and `ref_text`, the exact words the
reference speaks. A trimmed reference needs a corrected `ref_text`.

Unknown template names, unknown fields and invalid values return `400`. Send the declared field
names, types, choices and limits.

## Batches

Put up to `max_batch` scripts (16 today) in `items`. Shared settings apply to each item, and an
item can override its template and values. In a design batch, each distinct voice description
is designed once and later items clone it. Across operations, reuse a saved WAV as the clone
reference, so one character keeps one voice.

## Plan before a run

`POST /api/v1/voice/plan` takes the whole run body, with its reference, and answers the checks
and a time estimate without generating. `estimate.audio_seconds` is the speech length,
`estimate.total_seconds` the run time without download, load or queue. Put the total in the brief.

## Trim

`POST /api/v1/audio/trim` cuts a WAV without a model: `{"audio": {"name", "data"},
"start_seconds", "end_seconds"}`, at most 32 MiB and 120 s. It runs while another operation runs.
Trim a reference that is over a model's limit yourself; the server does not.

## Follow the operation

Assign a unique `client_id` per submission and keep the exact request. Save the returned `id`
and `status_url`. Poll at about two seconds. Terminal statuses are `succeeded`, `failed` and
`cancelled`; `running` and `stopping` are not finished. An accepted `202` only means accepted.

When a take lands, listen to it and check each word against the script before you use it. Write
this step into any plan you give the user.

If a POST times out, read `/api/v1/state` and look for your `client_id` before you submit again.
Cancel only your own operation, with `POST /api/v1/operations/{id}/cancel`.

## Private work

Check `private_operations: true` in `/api/v1/studio` before submitting private work. Send a
random `X-Studio-Private-Key` of 32 to 512 visible ASCII characters on the operation and on
every follow-up: status, result, metadata, cancel and delete. Private results stay encrypted
for one hour after completion and survive a restart. Without the key they answer `404`.
Never print the key or put it in a URL. Downloaded private files become plaintext on the
client machine, so choose the folder deliberately.

## Errors

- `400`: the body names the field and the reason. Fix the request; do not retry it unchanged.
- `404` or `410`: a missing, finished or expired operation or result.
- `409`: the server is busy, the model is not downloaded, or a result is not ready.
- `429`: the queue is full, and this job was not accepted. Send it again after a job ends.
- `503`: the backend or the JSON API is unavailable.
