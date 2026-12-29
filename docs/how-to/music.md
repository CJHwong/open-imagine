# Generate music with YuE2

Music has two outputs: a song, or only its score. In the API these are the modes `generate` and `plan`.
With a reference recording they become `cover` and `transcribe`. Songs remain 48 kHz stereo; score-only results can be inspected, edited,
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

ACE Music v1 Flash is a second Music model on MLX and CUDA. It makes songs and
scores. With a SheetSage2 folder it also makes covers and writes out recordings. Both
transcribe the recording to an ABC score first. It takes Style, Lyrics, the seed,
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
is midpoint with 16 steps and guidance 1. Guidance accepts 1 to 20, and the settings
on the page show the engine's ranges. Target and maximum length accept up to 600 seconds; blank
lets the model choose. BPM, key, time signature, language and plan description are optional.
The worker keeps the language-model-only pipeline for Compose and does not load the audio
models for a plan. A mode change closes the old pipeline, so the first request of a new mode
loads its pipeline again: on the DGX Spark this took 37 to 41 s for generate, cover and plan.

ACE Music also supports:

- **Live stream preview.** Generate, Cover and Retake emit 48 kHz stereo PCM chunks while the
  song renders. The page can play them as they arrive, and playback goes on in
  the finished song without a restart. The
  final WAV, MP3 and FLAC bytes are unaffected by preview volume. Private operations hide their
  stream from any caller without the key.
- **Retake.** A finished audio song keeps its session in worker memory, up to the two most
  recent songs. Retake from a time point regenerates the rest with a new seed. Retake from a
  complete ABC score prefix regenerates from that score boundary. Release or restart drops
  the source session and asks for a new generation.
- **FLAC export.** The page saves a song as WAV, MP3 or 24-bit FLAC.
- **Score tools.** The score window moves the whole score by semitones or the vocal voice by
  octaves. **Mash them up** combines two scores into one. **New song from its notes** plays a
  song's score in another style.
- **Example prompts.** **Ideas** opens the pinned 200-prompt ACE library, with a search and filters.
  A choice changes Style and Lyrics only, and offers your own words back.
- **Plan JSON.** Save the words, settings and notes of the box as a plan, and open that file again
  later.
- **Loop depth.** **Settings** selects 1, 2 or 3 core-layer passes. The default is 2; changing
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
has the full patterns. The page's section buttons insert the same tags. The
page shows the required "ACE Music" link to `https://acemusic.ai` beside the box. The weights use the [ACE Music v1 Flash Community License](../reference/model-licenses.md#ace-music-v1-flash).
The engine code is Apache-2.0. Style and Lyrics together are limited to 4,096 characters in
the page and the API. Time estimates use the M5 Pro measurements for MLX 4-bit and the
DGX Spark measurements for CUDA INT8 vLLM; the MLX 8-bit, CUDA INT4 and CUDA BF16 builds
show no estimate. The memory check covers the measured MLX 4-bit and CUDA INT8 vLLM builds.
Other builds, a supplied ABC score, guidance other than 1, a reference above 63 s, an
explicit target above the measured audio length, or text above 4,096 characters run
unmeasured. The full tables are in
[measured memory and time](../reference/measured-memory-and-time.md#ace-music-v1-flash-on-m5-pro-primary).

## Make a song

1. Choose **Song** above the box.
2. Describe the sound under **Style**: the genre, the instruments and the mood.
3. Write the words under **Lyrics**. Leave it empty for music without singing.
4. Press **Make**.

**Settings** holds the rest. Genre, Mood, Instruments, Vocals, Tempo, Production and Language each take one pick, and
a pick adds words about the sound. **Ideas** starts from a finished example when the model brings some.

The length follows the composition unless the model takes one. The first part of a run has no known
length, so the bar starts to move when the sound is made. A YuE2 song that reaches a token limit
is kept. Its window then says that the ending may be missing.
The result is 48 kHz stereo. The stub makes a silent test recording and says so.

**Plan first** writes the melody and chords before the sound. Music without lyrics needs a plan.
YuE2 offers 32 steps (standard), 16 or 8 (fast), and style guidance from 0 to 5 with 1 as the default.
Fewer steps trade quality for speed. Several results run one after another, and a seed you set goes up by one for each.

## Write, read and play a score

Choose **Score only** in Settings to get the notes without a recording. A score is quick to make.
Open it to see the sheet and the ABC text behind it, and change the text in the score window.
Then choose **New song from its notes** to play it in a style you describe.

You can also add a score you already have: add an `.abc` file, or a `.txt` file that holds ABC, the way you add a picture.
The file holds one tune, with its `K:` line. The page keeps it as a score and offers **New song from its notes**.
The new song is as long as the notes last, until you set another length.
If the score has words (`w:` or `W:` lines), they go into **Lyrics** as normal lines, with `[Verse]` and similar tags.
Lyrics you already wrote stay, and the page offers the words of the score instead.

A new song from an edited score is a new recording. It does not keep parts of an old one.
A song with singing keeps your ABC text as it is. Music without singing can move the vocal melody into an instrument.
**Save notes** gives the ABC text, and **Save MIDI** gives a MIDI file made from it.

## Write out the notes of a recording

Add a recording, open it and choose **Write out the notes**. The model reads up to 32 MiB of audio.
The page sends a larger recording as MP3, which holds about 23 minutes. **Trim** a longer one first.
**Notes to keep** selects the vocal and instrumental melody, the vocal melody only, or the melody and chords.
SheetSage2 and MERT2 then return a score, not a new song. The recording is sent only for this job or a cover,
and it never shows in the public settings of the job.

## Cover a reference song

Open a song or a recording and choose **Cover it**. **Notes to keep** selects what stays: the melody, or also the harmony.
Then describe the new style and write the lyrics to sing. Leave Lyrics empty for a version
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

## Play a song and give it a cover

Open a song to see its cover, its lyrics and its score. A closed song plays on until you pause it or
open another work with sound.

The score follows the engine's ABC text. It does not follow the playback. If the sheet cannot be drawn, the text stays editable.

**Make cover art** paints a square cover with the default picture model, from the title, style and lyrics.
For a song with lyrics the prompt asks for one concrete scene and forbids writing in the picture. Lyrics are the theme, not text to print.
A real test gave the intended bird and cage without visible text. This does not prove that every cover follows it.
**New cover art** makes another one, and the old cover stays until the new one is ready.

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

The page shows the words as you wrote them. The engines return no times for the lines, so the words do not follow the song.
