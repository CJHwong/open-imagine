# Generate music with YuE2

> The steps below name the controls of the old page, at **http://127.0.0.1:8765/old**.

Music offers two outputs: **Generate** makes a song, and **Compose** makes sheet music.
A reference recording is the source, so it turns Generate into a cover and Compose into
a transcription. Songs remain 48 kHz stereo; score-only results can be inspected, edited,
downloaded and rendered later. MLX Q8 remains the single generation engine.

Put genre, instruments, language, vocal character and tempo in Style. Put the words to
sing under `[Verse]`, `[Chorus]` and similar tags in Lyrics. Leaving Lyrics blank generates an instrumental; adding lyrics generates vocals. A seed can
repeat a request; results can still differ across engine versions and hardware.

## Install weights

Music uses native MLX Q8 on Apple Silicon and CUDA bf16 on NVIDIA. On MLX, the
score/token model uses 8-bit weights; acoustic synthesis uses BF16 conditioning and
acoustic weights, with an FP32 decoder.

The worker pins [mlx-Yue](https://github.com/vanch007/mlx-Yue) at
`c5b5a8190f78c74aa671a4caa19dae8b8e04b3d8`, including MLX 0.32.2 and mlx-lm 0.31.3.
It runs as a uv script with its own pinned environment, so it needs no separate venv.
Fetch the weights and the pinned instrumental helpers:

```sh
uv run --script studio/l3_interface_adapters/gateways/music/mlx/yue_2/yue2_mlx_child.py \
  --download \
  --model-dir "$HOME/Library/Caches/models/yue2-mlx" \
  --vae-dir "$HOME/Library/Caches/models/yue2-mlx-vae"
```

The download uses converted checkpoint revision
`5f7620e546fb3c6130a09a7e18172e3bb7aaeddb`. The generator directory contains only
its conversion manifest and the files it declares. The decoder must live outside
that directory; placing it inside invalidates the upstream integrity check.
The downloader refuses unexpected files in an existing generator directory and
keeps them intact. Choose an empty directory instead of a previous Hub checkout.

The instrumental helpers come from a directory of the upstream YuE repository, not from a
package index. The download checks each file against the pinned revision and writes the
package, its license and its sources into `transcription_cache_dir`.

`[yue_2]` in `studio.toml` takes `model_dir`, `vae_dir` and `transcription_cache_dir`. The
studio starts the worker with the same uv that runs it. An old `python_path` or
`engine = "torch"` setting is rejected. Startup and stub mode load no weights; generation
uses local checkpoints only and never downloads them. Cancellation stops the owned worker.

Token counts indicate activity during planning and semantic generation, then
acoustic synthesis reports solver steps. Neither is a whole-song percentage or ETA.

## ACE Music v1 Flash (MLX and CUDA)

ACE Music v1 Flash is a second Music model on MLX and CUDA. It offers **Generate** and
**Compose**. With a SheetSage2 folder it also offers **Cover** and **Transcribe**, which
transcribe a reference recording to an ABC score first. It takes Style, Lyrics, the seed,
an optional ABC score, steps, guidance, target and maximum length, BPM, key, time
signature, language and a plan description. Its Style and Lyrics share one limit of 4,096
characters.

Download the pinned weights into the default `model_dir` on MLX:

```sh
uv run --script studio/l3_interface_adapters/gateways/music/mlx/ace_music_v1_flash/ace_music_mlx_child.py \
  --models "$HOME/.cache/open-imagine/ace-music-v1-flash" \
  --bits 4 --backend mlx --lm-backend mlx --download
```

On CUDA, download the INT8 set for vLLM:

```sh
uv run --python 3.12 --script studio/l3_interface_adapters/gateways/music/cuda/ace_music_v1_flash/ace_music_cuda_child.py \
  --models "$HOME/.cache/open-imagine/ace-music-v1-flash" \
  --bits 8 --backend pytorch --lm-backend vllm --download
```

The download uses `ACE-Music/ACE-Music-V1-Flash` at revision
`24af681c6be59f85cca8213a898de2e0b854ea04`. It fetches `config.json`, the license files,
`dit/`, `decoder/` and the language model folder: `lm-mlx-4bit/` or `lm-mlx-8bit/` on MLX,
and `lm-int8/`, `lm-int4/` or `lm/` on CUDA. The MLX 4-bit set is about 10 GB. The CUDA INT8
set is about 9 GB. On CUDA, the INT8 vLLM build was run on the DGX Spark. `bits = 4` and
`lm_backend = "transformers"` with `bits = 16` are selectable but not measured. The model
runs in its own pinned uv script environment. DSpark drafting runs on both engines: MLX
downloads `drafter/` and loads it directly; the CUDA download also fetches `drafter/` and
prepares the reduced vLLM music drafter in `<language model>/.acemusic/drafter`, which the
child attaches automatically when present.

`[ace_music_v1_flash]` takes `model_dir`, `bits`, `lm_backend`,
`gpu_memory_utilization` and `sheetsage2_dir`. MLX takes `bits` 4 or 8. CUDA takes 4, 8 or
16, defaults to 8 and vLLM, and defaults `gpu_memory_utilization` to 0.35 so vLLM leaves
room for the audio models and other work on the card. The shipped Mac and CUDA pickers
include `ace_music_v1_flash`; remove it from `visible_music_backends` to hide it. The default
is midpoint with 16 steps and guidance 1. Guidance accepts 1 to 20, and the Advanced sampling
fields show the engine's ranges. Target and maximum length accept up to 600 seconds; blank
lets the model choose. BPM, key, time signature, language and plan description are optional.
The worker keeps the language-model-only pipeline for Compose and does not load the audio
models for a plan. A mode change closes the old pipeline, so the first request of a new mode
loads its pipeline again: on the DGX Spark this took 37 to 41 s for generate, cover and plan.

ACE Music also supports:

- **Live stream preview.** Generate, Cover and Retake emit 48 kHz stereo PCM chunks while the
  song renders. When the page's autoplay setting is on, this tab plays them through WebAudio as
  they arrive. When the song finishes, playback continues from the preview position in the
  finished song's player without a restart. Turning autoplay off stops the live stream. The
  final WAV, MP3 and FLAC bytes are unaffected by preview volume. Private operations hide their
  stream from any caller without the key.
- **Retake.** A finished audio song keeps its session in worker memory, up to the two most
  recent songs. Retake from a time point regenerates the rest with a new seed. Retake from a
  complete ABC score prefix regenerates from that score boundary. Release or restart drops
  the source session and asks for a new generation.
- **FLAC export.** The details sheet downloads a 24-bit FLAC beside WAV and MP3.
- **Score tools.** The ABC editor moves the whole score by semitones or the vocal voice by
  octaves. Two scores can be combined into a two-voice mashup preview. Same-melody remix
  loads a song's score and settings back into Generate.
- **Example prompts.** The Examples button opens the pinned 200-prompt ACE library, with
  language, family and text filters. Choosing one changes Style and Lyrics only.
- **Plan JSON.** Save the current form, download a finished song's plan, and load a saved
  plan into the form. Compose results also load their plan fields and score into Generate.
- **Loop depth.** Advanced selects 1, 2 or 3 core-layer passes. The default is 2; changing
  depth reloads the language-model pipeline. Only depth 2 has calibrated time and memory
  estimates.

Reference audio needs a SheetSage2 folder, set by `sheetsage2_dir` and defaulting to
`~/.cache/open-imagine/ace-music-sheetsage2`. The folder holds `SheetSage2/`,
`MERT-v2-FullSong/` and `.venv/` with Python 3.11 and SheetSage2's `requirements.txt`;
FFmpeg must be on `PATH`. The reference modes appear only when that folder is ready.
Reference audio is transcribed to ABC, kept in worker memory per recording and task, and
then Compose returns the score and Generate follows it as a cover. SheetSage2 and MERT-v2
weights use CC BY-NC 4.0; see [model licenses](../reference/model-licenses.md#ace-music-v1-flash).
The upstream [COVER guide](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/COVER.md)
has the full setup steps.

The engine writes per-window tensor files to a temporary run folder and keeps the plan,
score and event log in memory. Worker logs live in the child scratch folder. Studio removes
both when the run or child ends. The pinned child uses native weights and no Rust service
or library.

Lyrics use section tags such as `[Intro]`, `[Verse 1]`, `[Pre-Chorus]`, `[Chorus]`,
`[Bridge]` and `[Outro]`. Add an arrangement note after a dash, as in
`[Chorus - Full Band, Stacked Harmonies]`. A tag with no lines creates an instrumental
passage. Write each repeated chorus out; the model does not repeat one automatically. Put
backing vocals in parentheses. Leave Lyrics blank for an instrumental. The
[ACE prompting guide](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/PROMPTING.md)
has the full patterns. The Music form's section-tag buttons insert the same tags. The
model picker shows the required "ACE Music" link to `https://acemusic.ai` in its model
description. The weights use the [ACE Music v1 Flash Community License](../reference/model-licenses.md#ace-music-v1-flash).
The engine code is Apache-2.0. Style and Lyrics together are limited to 4,096 characters in
the form and the API. Time estimates use the M5 Pro measurements for MLX 4-bit and the
DGX Spark measurements for CUDA INT8 vLLM; the MLX 8-bit, CUDA INT4 and CUDA BF16 builds
show no estimate. The memory check covers the measured MLX 4-bit and CUDA INT8 vLLM builds.
Other builds, a supplied ABC score, guidance other than 1, a reference above 63 s, an
explicit target above the measured audio length, or text above 4,096 characters run
unmeasured. The full tables are in
[measured memory and time](../reference/measured-memory-and-time.md#ace-music-v1-flash-on-m5-pro-primary).

## Make a song

Start `uv run studio`, choose **Music → Generate**, enter Style and Lyrics, then choose **Generate music**. For an instrumental, leave Lyrics blank and describe the arrangement in Style.
Open **Genre** to browse 59 choices in eight families. Common styles appear first, followed by specialized styles and regional inspirations.
The section starts closed and shows your selected genre in its summary. Browse the groups directly; there is no search field.
Choose one genre. A new choice replaces the previous genre. Select the active choice again to clear it.

Open **Style presets** for Mood, Instruments, Vocals, Tempo, Production, and Language.
These six rows remain available for every genre and use the same rows and chips as Image Look.
Each row permits one preset. A new choice replaces that row’s previous choice. Select the active choice again to clear it.
Each preset adds a detailed sentence to Style. You can edit or remove it before generating.
The compact labels stay unchanged. Older drafts with preset keywords remain supported.
A note under Style names a Language preset on a song with no lyrics, and two presets that ask for opposite things, such as Plainchant and Drums. Style keeps the text as you wrote it.
Generation duration follows the composition. Planning and token generation have unknown lengths;
progress becomes determinate during acoustic synthesis. Finishing includes decoding the audio.
A model that hits a token cap fails the job instead of publishing an incomplete song as success.

Each song offers playback, WAV download, **Edit score**, generation details, and **Send to Video**.
The Music gallery shows the song count and album artwork.
A record player follows generation and playback: vinyl spins at 33⅓ RPM and the
tonearm engages while active, then rests on pause. These animations respect the
browser's reduced-motion preference.
The output remains 48 kHz stereo. Keep in this browser stores recordings and drafts locally;
turning it off removes their persistent copies. Delete removes a saved recording.
Stub recordings are explicitly labeled silent test previews and cannot be sent to Video.

The mode picker offers two outputs: **Generate** and **Compose**. Add a recording in
**Reference audio** and the same choice becomes **Cover** for Generate or **Transcribe**
for Compose; the caption under the run button names the result. The form then shows only
the fields that result reads. Generate keeps Style, Lyrics, the reference recording and the
seed, so the next song is one press. It puts the rest of Advanced back to its defaults:
planning, score, synthesis steps, guidance and variations. Cancel or a failed run puts them back.
**Advanced** holds the seed, planning, synthesis quality and variations.
Planning offers melody-and-chord planning (the default), melody planning, or direct generation.
An optional ABC score requires melody or full planning. Advanced shows the score read only.
**Edit score** opens the editor: the ABC text beside a sheet that follows it as you type.
Esc or Close returns to the form and keeps the edits. Rendering an edited score makes a new
recording; it does not preserve waveform regions. Non-instrumental rendering preserves the supplied ABC text. Instrumental rendering can move vocal melody into instrumental parts.
Direct generation is not an instrumental switch; instrumentals need melody or full planning.

Advanced offers 32 synthesis steps (standard), 16 (balanced), or 8
(fast), and style guidance from 0 to 5 with 1 as the model default. Fewer steps trade
synthesis quality for speed. Variations run serially; a supplied seed increases by
one for each result. All modes continue to share Studio’s single GPU operation slot.

## Compose, inspect and render a score

Choose **Compose** to write sheet music without producing audio. Inspect its complete
sheet music and ABC source in the same gallery as recordings. **Edit score** opens the
editor with that exact score; the details sheet holds the ABC source and its download.
The editor loads the score into Generate, so you can edit its notation, style, or lyrics,
then press Generate to render it.

Compose score supports instrumental output and serial variations. Score-only items
have ABC downloads and no audio playback or Send to Video action.

## Transcribe a reference recording

Choose **Compose** and upload or drop an audio recording of up to 32 MiB.
Use **Keep from reference** to choose vocal and instrumental melody, vocal melody only,
or melody and chords. This runs SheetSage2/MERT2 and returns a score rather than a
new song. When returned by the transcription engine, MIDI and LAB exports appear
beside the sheet music, labeled by their contents: vocal or instrumental melody,
key, beats, section structure, or chords. The score can then be edited and rendered through Create song.

The reference remains in the current draft and, when Keep is enabled, survives a
reload in this browser. It is sent only for Transcribe audio or Cover song, and its
binary content is excluded from public operation settings.

## Cover a reference song

Choose **Generate** and add reference audio. Use **Keep from reference** beside the attachment to choose the melody or harmony scope,
then provide a new style and the lyrics to sing. Leave Lyrics blank for a version
without vocals. YuE2 transcribes the source composition and generates a complete
new performance from that score. It does not clone the original singer, preserve
source waveform regions, or automatically transcribe lyrics. Transcription errors
can affect the result; inspect and edit the returned score when needed.

Audio transcription and covers need FFmpeg and separately cached SheetSage2 and MERT-v2
checkpoints. A prepare, the first run on the page or `--prepare`, runs the worker's own
`--download` and `--download-transcription` steps. To fetch them by hand instead:

```sh
uv run --script studio/l3_interface_adapters/gateways/music/mlx/yue_2/yue2_mlx_child.py \
  --download-transcription \
  --model-dir "$HOME/Library/Caches/models/yue2-mlx" \
  --vae-dir "$HOME/Library/Caches/models/yue2-mlx-vae"
```

The command writes both checkpoints to `[yue_2].transcription_cache_dir` (default
`~/Library/Caches/models/yue2-transcription`). Their absence does not prevent ordinary
song or score creation.

## Model capabilities and limits

The form exposes the stable creation, planning, transcription and cover workflows,
instrumental arrangements, supplied-score rendering, serial variations, synthesis
steps and style guidance. Experimental real-audio reconstruction/token extraction and artist LoRA adapters need
separate weights or a different precision path and are not enabled by this UI.
Native plan replay and intermediate semantic/latent tools remain runtime tools;
Create song can render any editable ABC composition without claiming exact audio replay.

## API

Read the [Music API examples](../../API.md#music-jobs) for an executable standard-library Python client.
It covers vocals, instrumentals, planning, supplied scores, references, serial batches, polling, cancellation, and downloads.
API instrumentals require `"instrumental": true`; blank lyrics alone fail validation. The browser sets this flag automatically.

Inspect `/api/v1/music/capabilities` or `/api/v1/music/backends/yue_2`, then submit:

```json
{
  "kind": "music",
  "backend": "yue_2",
  "style": "English, warm piano pop, expressive vocals, bass, light drums, 88 BPM",
  "lyrics": "[Verse]\nMorning settles on the street\nEvery window keeps a beat\n\n[Chorus]\nCarry light along the road\nLet the quiet story grow",
  "cot": "full",
  "seed": 42
}
```

POST it to `/api/v1/operations` and poll the returned `status_url`. The successful `result_url`
returns WAV. `/api/v1/operations/{id}/metadata` returns the score, seed, sample rate, duration,
effective configuration, timings and weight identities. Batches use the common `items` envelope;
finished songs survive cancellation or later failure. Each item has a WAV result and a metadata
route at `/api/v1/operations/{id}/items/{index}/metadata`. Download results promptly: public retention lasts at most ten minutes and has limits of 32 operations and 256 MiB.
Older public results can expire sooner, and restarting the server clears public history.
Private jobs use `/api/v1/operations` with `X-Studio-Private-Key` on every request, including metadata and result reads.
Private results remain encrypted for one hour after completion and survive restart. `/api/v1/music/generate` returns synchronous WAV for Generate/Cover or JSON for Plan/Transcribe.

## Why it looks like this

The native MLX engine runs in a separate pinned process and shares Studio's one
operation lock and model-memory slot. A batch loads one worker and generates
songs sequentially. Q8 applies only to autoregressive generation; acoustic
conditioning, synthesis and decoding retain their recommended precision.
The worker caches one successful transcription, keyed by the recording bytes and transcription task.
Repeated covers reuse the score and exports without loading the transcriber again.
A different recording or task replaces the entry. Releasing the worker clears it.
The cache retains no recording bytes or model. Returned metadata uses independent copies.

`metadata.transcription_cache_hit` identifies reuse. On a hit, `transcription.elapsed_seconds`
still describes the original transcription, not work performed for the current request.

Two covers of the same 30-second reference tested this change through Studio on the M5 Pro.
Both runs used seeds 42 and 43, eight synthesis steps, and the same style and lyrics.
The first cover took 24.93 seconds before and 25.94 seconds after the change.
The second took 21.88 seconds before and 12.78 seconds after, a 41.6% reduction.
Both output WAV files matched their baseline bytes exactly. These measurements cover one request pair, not all songs.

The CUDA worker also retains one successful transcription in memory.
Its key uses the decoded recording bytes and transcription task. Returned metadata uses independent copies.
A failed cache miss clears the previous entry. Releasing the child clears the cache.
CUDA adds no cache-hit field to public metadata and writes no cache to disk.

Two identical 10-second synthetic melody requests tested the CUDA cache through Studio on the DGX Spark.
The repeated request took 22.1 seconds before and 1.0 second after the change.
The runner polls once per second, so the second figure is its measurement floor.
All four response bodies matched exactly, including the 210-character composition score.
Cold requests took 46.1 and 31.1 seconds. The cache cannot explain that difference because both requests missed it.
The BF16 engine already loads generator weights lazily. Its constructor performs setup before transcription.

A cache miss on CUDA used to start a new process that loaded the transcriber, MERT and
SheetSage2, for every recording, which took about 21 seconds of each request. The child now
loads them on its first transcription and keeps them, 2.5 GiB in fp32, until it is released.
On the DGX Spark, three transcriptions in one child took 29.95, 20.50 and 20.72 seconds
before and 8.41, 1.01 and 1.09 seconds after; the first includes the 3.7-second load. The
scores matched byte for byte. Through Studio, a first transcription took 26.2 seconds with the
child's own load, and a cache miss after it took 1.55 seconds.

No generation-time estimate is shown: duration itself is generated, and a short
sample does not establish a cost fit for a full song.

The code is Apache-2.0 upstream. Model weights use CC BY-NC 4.0 plus an individual-creator
permission; company commercial use requires a separate license. Read the
[actual model terms](https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE).

## Local validation

Measured through the actual Studio operation and JSON-pipe worker on an M5 Pro
with 64 GB unified memory, macOS 26.6.2, MLX 0.32.2 and the pinned runtime above.
The request used four original English piano-pop lyric lines, full planning,
seed 42 and the standard 32 acoustic synthesis steps.

| Measurement | Result |
|---|---:|
| Generated stereo audio | 36.76 s |
| Pipeline generation | 37.59 s |
| Complete live test, including startup and integrity checks | 43.68 s |
| Score token throughput | 78.63 tokens/s |
| Semantic token throughput | 79.59 tokens/s |

The live test verified finite, non-silent 48 kHz stereo output, a score and actual
MLX Q8 configuration metadata. Browser checks verified playback, token progress,
cancellation and retaining a completed recording after cancelling another run.
The production file digests were recorded before the live measurement and
checked afterwards. These short-song figures do not establish full-song timing
or an audio quality comparison with another precision.

## Music player and artwork

Select a recording in the filmstrip or open Browse to search and sort the gallery.
Songs start as **Untitled**. Click the title to rename it; Enter saves and Escape
cancels. Names are saved with the recording and appear in the gallery.
Selecting another gallery item keeps the current song playing. Playing another song stops the previous one.
Use **Pause** in the gallery header to stop a song that plays in the background.
A **Playing** badge marks the audible song in the strip and Browse gallery.
Its bars animate during playback and stay still when reduced motion is enabled.
Leaving Music or deleting the playing song also stops playback.
Generation time shows processing duration when the operation supplies its timestamps.
Older songs and batch items omit this value when their individual timing is unavailable.

The player shows artwork, a seek bar, elapsed and remaining time, play/pause, and
**Back 5 seconds / Forward 5 seconds** controls.
**Edit score** opens the ABC editor: the text beside a live sheet. The sheet renders the
complete score, including vocal and instrumental voices and their chord symbols.
Scroll over the white sheet to read it; focus it and use arrow keys or Page Up/Page Down,
or swipe on a touchscreen. The sheet does not follow playback timing. Esc or Close keeps
the edits. If engraving is unavailable, the text stays editable and the details sheet keeps
the full ABC source.

The bar immediately above the gallery holds the style and key generation facts on
the left. On the right, the **Edit score** action, **More actions**, separator, download and remove controls match the other modes. Artwork, Send to Video and style reuse live in More actions.
Click the style caption to open the full metadata sheet. Escape
closes it and returns focus. The action bar stays visible while the preview scrolls.

Choose **More actions → Generate artwork** on a recording (or press **Alt+C**) to make and attach square artwork
from the selected song’s title, style and lyrics using the active Image model. For songs with lyrics, Studio first prepares a concrete visual concept from their imagery and emotions, then renders that concept with strict instructions forbidding words, letters, titles, logos and other visible writing. Lyrics are thematic source material, not text to typeset; section markers are removed and lyric context is limited to 6,000 characters. Instrumentals use the title/style scene template directly. The prompt follows the repo’s [studio-image prompt craft](../../plugins/open-imagine/skills/studio-image/references/prompt-craft.md). A real lyric-driven test produced the intended bird/cage metaphor without visible text; this does not guarantee every future image will follow the instruction. Concept preparation adds time before image rendering. This artwork action is separate from the **Cover song** audio workflow. Music stays
open while the cover runs. **Regenerate artwork** keeps the previous artwork until
the replacement finishes. Keeping the gallery saves both audio and artwork locally.
Abandoned requests become retryable after two minutes.

## Verify the workflows locally

The CPU suite uses `--stub` and verifies workflow switching, reference persistence,
score-only gallery entries, exact ABC reuse, artwork, metadata, and MIDI/LAB exports.
The live workflow test exercises the actual Studio operation path for composition,
score rendering, instrumentals, reference transcription, covers and cancellation.
`tests/e2e/verify_music_live.py` drives generation, playback, score editing/rendering
and cancellation through the real browser controls.

Run these live checks only with an exclusive GPU slot and your own Studio port:

```sh
STUDIO_MUSIC_LIVE_URL=http://127.0.0.1:8850 uv run pytest -m live -k yue2 --no-cov
uv run --with playwright python tests/e2e/verify_music_live.py 8850
```

Follow the repository’s shared-GPU rules before starting the real server. These are
functional checks, not full-song performance or audio-quality benchmarks.

## Read lyrics

The preview shows Style in the fixed area beside the cover by default.
Use the **Lyrics** icon button beside **Forward 5 seconds** to show the supplied words in that same area.
Use it again to return to Style. The icon stays pressed while lyrics are visible.
Long text scrolls inside the area, so the title and playback controls stay in place.

Studio receives no lyric timestamps, so lines do not follow playback or seek when selected.
Section headings separate verses and choruses. Scroll with a pointer, touch, or keyboard.
Switching views does not interrupt playback or open a modal.
The Lyrics icon is disabled for instrumentals or songs without supplied words. Score-only entries keep their Style text.
