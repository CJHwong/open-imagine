# Studio contract review and hardware checks, 12 December 2026

Baseline `433d8cfd` through #338. This review used the controller, synthetic assets,
browser stubs and archived measurements. The [model catalog](models.md) describes
availability. [Measured memory and time](measured-memory-and-time.md) records actual runs.

## What to compare

Use `GET /api/v1/studio` for the visible order and active model. Query
`/api/v1/{images,videos,voice,music}/backends/{id}` for the selected build's
defaults, ranges, choices and estimates. The shipped visible sets are smaller
than the built-in catalog. In particular a Mac Flash record without the
reference transformer has fewer inputs. A model id alone cannot reproduce a run.

| Image family | Generate / Edit image limit | Steps, default and range | Other distinctions |
|---|---|---|---|
| Qwen 2.1 / Turbo | 1 / 10 | 40 (1–100) / 8 fixed | Generate guidance 1 (0–10), starting strength 0.4 (0.05–1). Only Turbo warns about replay |
| Viggle Turbo | 1 / 10 | 6 fixed | Mac adapter, no guidance slider |
| FLUX.2 klein | 1 / 4 | 25 (1–50) | Mac, guidance 4 (1–10) |
| FLUX3 klein | 2 / 2 | 16 (1–50) | Mac, both modes can use two images |
| Krea 2 | 1 / unavailable | 8 fixed | Mac, starting image only |
| H3-Image | 0 / 4 | 6 fixed | MLX int8 or CUDA FP8 |

For video see [H3](models.md#h3) and [LTX](models.md#ltx). LTX Generate accepts
eight keyframes and a track. The capability default is 121 frames, while a
selected size or preset can change the initial form. For Voice, [Drama and AuK](models.md#voice)
differ in transcript handling and duration. YuE2 uses full planning and 32 synthesis
steps by default. Only its applicable scoring or synthesis parameters travel
with each workflow. Cover and Transcribe require a recording.

- **Selection and retention.** #309 and #316 ordered models and aligned forms.
  #312 carries compatible inputs across switches. Incompatible media remains
  marked until removed. #327 keeps prompt, seed, references and applicable Looks
  after a run and resets one-run tuning and LoRAs. Keep controls persistence,
  not the ability to continue editing in the current tab. A failed or cancelled
  run restores inputs. Reset removes them. See `verify_switch_inputs`,
  `verify_keep_after_run`, `verify_draft_lifecycle` and `verify_music_workflows`.
- **H3 labels.** The tray inserts the plan's labels. The request preserves
  reference order. The controller's `_labels` uses `numbers_keyframes`. MLX
  `references.presentation` emits keyframe vision blocks before the listed
  media. CUDA `splice_keyframes` places timed stills in the target when listed
  media is present. Thus the same literal token can name different inputs.
  Persisting owners lets the form update a known label after a reorder or
  switch. Removed and ambiguous owners remain flagged. Pasted prompts from
  another host have no owner history. Always plan those on the destination.
  No conditioning or sampler layout changed.
- **Seeds.** The #338 check is a conservative UI precaution. A backend id
  does not encode the generator, checkpoint revision, precision, tensor shape
  or draw order. It is enough to scope a reversible warning on a single host.
  There is no validated seed blacklist. See the [noise swap](../../studio/l3_interface_adapters/gateways/image/cuda/qwen_image_2_1_turbo/PROMPT_EVALUATION.md#starting-noise-explains-the-seed-7-difference).
  Keep exact decimal seeds in client code. Use strings when a JSON client
  cannot preserve integers above 2^53.
- **Timing and results.** Keep preparation, sampler steps, decode and mux
  distinct. #336 separated Music stage counts from total progress. Unknown
  token counts remain indeterminate. Wait for terminal success before fetching.
  Report backend, preset, actual size and frames, seed and elapsed time from
  the result, even after a model change. Preserve ordered batch item ids.
  A missing pack requires preparation, a rejected input needs correction and
  a busy engine may be retried. Never retry by silently dropping a reference.

## Backlog decisions

| Area | Status and evidence |
|---|---|
| AuK Base | Implemented and measured on both hosts. Design, Clone and Edit are available when enabled. CUDA Base limits a reference to 64.5 s, Flash to 120 s. The 16.2 GiB integrated resident budget and 14.7 GiB release credit are distinct. No new pack needed |
| Layout 1280 × 704 × 65 | Spark verified in the staged loader comparison (warm 74.89 s, matching digest). Office still unverified above 49 frames at that size. The historical request missing `mode` ran Generate and cannot count |
| Adapter cache and upsampler | Skip retention. #176 reduced transfer cost. The staged upsampler move takes under 0.3 s warm. Holding 0.95 GB and tracking invalidation across switches has no demonstrated payoff |
| Offloading | Integrated-device paths already exist in AuK and YuE2. Moving weights to host RAM on GB10 still consumes the shared pool. Keep discrete-device and MLX policies separate. No general cache or offload change |
| Presets and Music prompt compilation | Shared style phrases, legacy recognition, clashes and instrumental language warnings already exist in `music-studio.js`. Preserve custom prose. Repaired Unicode limits, score validation, count estimates and seed overflow. No evidence for another rewriting stage |
| H3 | Mixed Generate is measured within limits. MLX mixed Edit has a measured example (512 × 288 × 124, 6,560 listed rows). CUDA extra Edit clip plus sound and Flash adapter quality still need targeted checks. No 2K regeneration or Context-IR contract |
| Storage and preparation | Implemented. Shared ownership, optional runtimes and protected paths are covered by the disposable storage check. A run cannot install arbitrary missing assets. The browser can prepare managed assets before retrying. Manual packs still require setup |

## Next campaign

Use the approved idle machine, one job at a time on a separate Studio port.
Check port 8765 and the process list first. Record revision, served source digest,
model revisions, configured reference edge, memory policy and starting free memory.
Keep admission enabled. Stop on competing work, missing assets, refusal, unexpected
fallback, decode failure, rising idle memory across repeats or a drop into the
reserved memory margin. Do not increase limits or bypass a refusal.

### CPU preparation

From the repository root, choose a new work directory. The builder uses ffmpeg,
Pillow, the existing asset manifest and both real controller entry points. It
does not contact Studio. Copy the same assets, hashes and matrix to both hosts.

```sh
work=/tmp/h3-boundaries-01
uv run python -m scripts.measure.h3_boundaries "$work"
uv run python scripts/measure/run_matrix.py --work "$work" --machine cuda --list-cases
```

### Why these boundaries

At the default 288 clip edge, admission for listed references counts a clip
at the target duration and widest canvas when only bytes are available.
The engine trims to the shorter duration on the 17n+5 grid (minimum 22 frames).
Each 5n+2 latent frames costs one row per 32 × 32 cell. At 288 the square,
16:9 and 950:288 fixtures use 81, 144 and 154 cells. Pictures use short edge
512 and rounded dimensions. A square costs 256, an unknown 4:1 picture 1,024.
A sound, including a clip's requested sound, costs twice the ceiling of
40 times the capped seconds. A drive track, timed stills and the edit source
have separate accounting.

Three silent 175-frame clips cost 14,784 rows with a 107-frame target,
17,094 at 124 and 24,024 at 175. The latter two are CPU refusal controls.
Even three known 16:9 canvases at 175 would need 22,464 rows. Do not submit
them on production. For a separately approved capacity study, start with
the 124-frame case on an isolated experimental build, then 175 only after
clean recovery. Compare one change at a time against the 107-frame result.

The 16,858-row CUDA Generate limit comes from one 345-frame clip with sound
(15,708 + 1,150). It is separate from peak admission. The latter includes
target video and audio, vision tokens, keyframes, media and a measured minimum
for resident weights. Its calibration includes decode and mux pressure. The
largest measured Base media point was 108,908 total rows, charged 107.4 GiB.
An unpriced case is not evidence of spare capacity. See
[the CUDA measurements](measured-memory-and-time.md#h3-cuda-with-references-and-its-source-modes).

### Hardware execution (executed 2026-12-13)

These runs were executed on the Spark on 2026-12-13: six Flash cases in
`evidence/p24/REPORT.md` at `1b7c5260` and six Base cases in
`evidence/r2-spark/REPORT.md` at `94dc27c2`. The plan below stays as the
reproduction recipe.

Start the prepared checkout with both H3 variants visible. Use
`uv run studio --config studio.cuda.toml --all-backends --port 8899` on Spark
and omit the config argument on Office. Do not run a blanket prepare.
Select one case per invocation and inspect its result before continuing.

```sh
uv run python scripts/measure/run_matrix.py --machine cuda --work "$work" \
  --base http://127.0.0.1:8899 --only h3/flash/control --strict --deadline 3600
```

On GB10 run Flash first, then Base only for the informative pairs. Use
`h3/flash/` or `h3/base/` plus the suffix below. Seed 42, native schedules,
24 fps, 512 × 288 × 73 unless specified. Log active time, stage spans,
MemAvailable at start, floor and end, idle recovery, result digest, frame
count and streams. Inspect first, middle and final frames. CPU figures below
use known decoded facts and the current estimates. They are not measurements.

| Priority and suffix | Inputs and question | Packed rows and estimated GiB (Base / Flash) |
|---|---|---|
| 1 control | One landscape test pattern. Confirm decode and warm the model | 7,156 and 72.3 / 50.5 |
| 2 mixed12 | Landscape, portrait, wide clips, six square pictures and three tones. Verify 12 labels and decode | 18,696 and 92.8 / 71.5 |
| 3 edit | Silent source, square clip, tone, blue still. Confirm Video 1/2 and Audio 1, decode and inspect motion | Use the Edit admission result |
| 4 recover | Same control without releasing the model. Compare idle baseline, output and warm latency | Same as control |
| 5 long | 175-frame output, landscape and wide clips. Listed cost 16,016, near the cap | 25,952 and 72.4 / 55.0 |
| 6 large | 1280 × 704 × 175 and one long clip. Isolate target and decoder pressure | 54,984 and 86.9 / 71.0 |

Run `--only h3/labels` on both machines with the corresponding `--machine`.
This Base case has two timed stills and a blue picture. Expect Picture 3 on
MLX and Picture 1 on CUDA. Check endpoint colors and blue midframes. Stop
on a plan mismatch. A weak color response is inconclusive about mapping.
Synthetic media tests exercise capacity, not aesthetic quality.

### Other targeted checks

- **Light if warm, Qwen Turbo on Spark.** Generate one public 768-square street
  at seed 7, eight steps and guidance 1. Edit that exact PNG unchanged at seeds
  7 and 1. Record PNG hashes, RGB error, Laplacian and HSV ratios by the linked
  method. Expect less edge growth with fresh noise. If still uncertain, generate
  at seed 1 and cross the seeds in reverse. Then chain two fresh edits (42, 123)
  from the better result to test drift. Stop after the pair if both are degraded.
  Report this as a fixture result, never a global bad-seed rate.
- **Heavy, Flash LoRA.** On each prepared host use one locally installed,
  eligible Generate adapter, recording id, digest, applied and skipped layers.
  Use a red kite over grass, 512 × 288 × 73, six steps, seed 7, off → 0.5 → off.
  Check visible change, subject and motion retention, repeat baseline and peak.
  Stop on unsupported layers, blank frames or residual adapter effects. Repeat
  at seed 42 only for an ambiguous result. Exclude FL2VA Remake.
- **Heavy, Office Layout.** Only on hardware admitting the request, LTX-2.5
  Q8, explicit Edit and Layout to Render, 1280 × 704 × 65, 24 fps, seed 7.
  Use a 65-frame layout with a tone and a styled first frame at index 0.
  Verify adapter identity, two stages (8 + 3), render geometry and track
  duration. Compare with 49 frames. Stop on admission refusal or memory pressure.
- **Light only after a runtime change, AuK Base.** Use an installed warm model,
  32 steps, guidance 2, seed 7 and a four-second public WAV. Clone “The harbour
  is quiet.” and edit its delivery. Check duration, transcript, cancellation
  and idle recovery. Skip if unchanged. No capacity sweep is justified.
