# Local Studio API

Discover `GET /api/docs` and its OpenAPI link, then `GET /api/v1/studio` and `/api/v1/state`. Inspect the actual backend with `/api/v1/{images|videos|voice}/backends/{id}`. Modes and installed models can differ by server; a documentation example is not proof that its model is available.

Prefer asynchronous operations when offered. Only one generation operation owns this Studio's model memory. Asynchronous operations queue up to the configured limit and answer `429` when full; synchronous routes are not queued and return `409` while busy. Ordered batches are useful, but choose batch size according to the preview/review stage. Save exact requests separately, including the real supplied references. Inspect the current operation schema and result types rather than assuming image JSON, binary WAV, and binary MP4 use the same parser.

An acceptance response may have a null `result_url`. Refresh the operation and use its latest non-null URL. A finished sampler may still be decoding or saving. Fetch completed batch items as they become available and after cancellation/failure; preserve them locally. Server results expire and a restart clears them.

## Owned production runner

`scripts/production_runner.py` owns a server on its own port inside an exclusive
GPU slot. It never borrows an existing server. Point it at the Studio checkout with
`--repo`, or set `STUDIO_REPO`; without either, it uses the current directory when that
holds `studio.toml`. A queue is a list of single-result
jobs with `name`, `request`, `out`, `allowance_seconds`, and optional
`references: [{path, ...API reference fields}]`. All media paths are project-local.
Discovery starts no model job. The normal slot limit is thirty minutes.

The runner checks `execution_constraints.gpu_allowed` and `generation_hold` in
the project before taking a token or starting a server. `gpu_allowed: false`
permits CPU preparation only; both `run` and owned-server `discover` refuse.
The direct job helper checks the same instruction. CPU export registration
remains available. Only a new producer instruction can lift the restriction.

```bash
uv run python <skill-dir>/scripts/production_runner.py /abs/project.json discover
uv run python <skill-dir>/scripts/production_runner.py /abs/project.json run queues/images.json --minutes 15
uv run python <skill-dir>/scripts/production_runner.py /abs/project.json export 05-board/animatic.mp4 --label "Timed storyboard" --kind animatic
```

For one job without a queue file, or an operation you already sent, `scripts/live.py` has `make` and
`follow`. Both report their steps into the folder ([live film](live-film.md)). The runner registers
each take in `project.json` when it starts, so do not add the version yourself.

Each attempt keeps its request, reference snapshots, client ID, accepted operation,
terminal status and completion hash beside its output. An uncertain POST or partial
download is preserved for recovery, never submitted again automatically. A new
attempt needs a new output path. Valid completed media is checked before resuming.
The export command registers the named file first and rebuilds the shared page;
it does not reconstruct shots or alter their approval hashes.

Video jobs additionally name `shot`. A job that answers the producer's note (`"answers": "<note id>"`)
skips the two rules below, the matching entry and the attempt limits, and gets one take of that shot; see
[live-film.md](live-film.md#notes-and-the-video-gate). For every other video job, the request and reference specifications
must exactly match one of that shot's `staging.submission_specs` entries (or its
single `staging.submission_spec`). These fields are covered by the existing shot
approval hash. List intended seed choices before review. Each entry has the shape
`{request: {...}, references: [{path, frame_index: 0, strength: 1}]}`. The runner
checks the real gate immediately before each POST, including direct helper calls.
It requires `settings.video_attempt_limit` and `settings.video_attempts_per_shot`;
uncertain submitted requests count toward the ceiling. Inline media and multi-result
batches are refused. For video, put the files beside `request` in the reviewed job spec. Use a separate `audio` object for a track. List pictures, video and keyframes in the intended order. A compatible CUDA Flash example uses these fields alongside the shot request.

```json
{
  "references": [
    {"kind": "video", "path": "guide.mp4", "with_sound": false},
    {"kind": "picture", "path": "C1.png"},
    {"kind": "keyframe", "path": "join.png", "frame_index": 0, "strength": 1}
  ],
  "audio": {"path": "lines.wav", "role": "drive"}
}
```

Include the paths and reviewed file hashes in the shot’s staging record. The runner snapshots bytes and verifies the inputs before submission. Check limits and reference labels on the actual server. The API name for a video reference’s payload is `data`, while a picture or keyframe uses `image`. A separate track uses `audio.data`. The runner supports a reference clip on Generate, not source-based editing.

Video frame counts can follow a grid such as `frames % 8 == 1`; conform the edit to the intended duration. Some backends rewrite prompts even when asked not to, so save the enhanced prompt with the take.

For LTX prompt writing, consult the [official guide](https://ltx.io/blog/ltx-2-5-prompt-guide) and the [LTX-2.5 agent prompt skill](https://github.com/benjiyaya/LTX-2.5-Agent-Prompt-Skill) when relevant. Single-shot I2V should emphasize motion after the supplied first frame, one dominant action, concrete physical cues, camera behavior, and sound. Exact UI lettering and captions belong in post when spelling matters. Do not copy upstream training/ComfyUI flags into the Studio request or assume features such as duration prediction, adapters, or upscalers are exposed locally.

For endpoint/intermediate-frame references and motion-onset defects, read [motion-control.md](motion-control.md). A saved OpenAPI snapshot described `references[].frame_index` and `strength`; verify current backend semantics and accepted indices before execution. Multi-image identity references, timed keyframes and driving-video adapters serve different purposes. Do not infer one from another or assume a documented ComfyUI feature is exposed locally.

## Request fields that differ between media

A video keyframe uses `{"name", "image", "frame_index", "strength"}`. `image` takes the PNG bytes as base64. An image reference takes `png_base64` instead. Do not swap the two: the video parser rejects `png_base64` with "Could not read that video reference image". `frame_index` is zero-based. `strength` follows the capability record's range; H3 keyframes declare exactly 1.0.

On a server that you own, `POST /api/v1/memory/release` between jobs. On a server that the producer
uses too, leave it: it would unload their model. The server refuses a media request when it has no safe memory estimate. [limits.md](limits.md#the-servers-memory-gate) lists the measured sizes for a 64 GiB machine.
