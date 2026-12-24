---
name: studio-voice
description: Design, clone and edit speech with Open Imagine's Voice API, and direct spoken lines. Choose between AuK Flash, AuK Base and Drama-3, write a voice description or performance cues, clone from a clean reference, edit words, pace, pitch or emotion in a recording, check the words by ear, and deliver takes a film can use. Use for narration, voice-over, character voices, dialogue lines for a video, dubbing and translated lines, voice casting, pronunciation fixes and voice edits; also for 配音, 旁白, 語音合成, 聲音設計, 聲音複製 and 台詞.
---

# Studio Voice

Turn a spoken-word request into takes the user can hear and use. Operate the user's Open Imagine
server through its public Voice API. Discover the backend's capabilities instead of assuming a
particular checkpoint. Requires a reachable server and tools for HTTP, saving audio, and listening.

## Choose the model

The studio opens Voice on AuK Flash and shows Drama-3 beside it. AuK Base is optional and hidden.
Choose AuK Flash for speed and Drama-3 for quality. For a final spoken line, prefer Drama-3.
Read `GET /api/v1/voice/backends/{id}` before you rely on a row below.

| Job | Model | Why |
|---|---|---|
| A new voice from a description, narration, quick lines | AuK Flash (`auk_flash`) | 4 steps. On an M5 Pro a 328 character design took about 10 s. |
| Change words, pace, pitch, volume, emotion or whisper in a recording | AuK Flash, mode `edit` | Only AuK edits a recording. It keeps the speaker. |
| A clone where Flash sounds rough | AuK Base (`auk_base`) | Same modes, 32 steps, several times slower. |
| An acted line with laughs, whispers, breaths and pauses | Drama-3 (`drama_3`) | Takes inline delivery cues. 83 languages. |
| A line in a language other than Chinese or English | Drama-3 | AuK documents Chinese and English only. |

Measured times and limits are in [the Voice API notes](references/studio-voice-api.md). Each line
of dialogue for a film is one voice job. The video skill invokes this skill for every spoken line.

## Agree the brief before a pipeline

One line runs at once. State the assumptions you made in one line beside the result. Anything
more (a cast of voices, a script of several lines, several takes) starts with a brief on one
screen, and nothing renders until the producer answers it:

1. What gets made, and where it is used.
2. The model for each job, and why it fits.
3. How many generations, and the rough GPU time.
4. What must stay exact: a name, a line, a voice, a timing.
5. Up to three questions, one decision each, with concrete choices.
6. The first step: one short or small take to judge before the rest. Never offer the whole set first.

Save the brief and the producer's exact answer. Plan cheap first: a short or small draft,
a pick, then the full render. Change one thing per new take, so two takes compare. An answer to
the brief approves the brief only; later gates still apply.

## Start from capabilities

Read [the Voice API notes](references/studio-voice-api.md) before submitting work. Take `modes`,
`seconds`, the reference limits, `max_batch` and the templates from the server, not from this file.
Read the selected model's `templates` before you write a request, even for custom work.

One operation runs at a time. Asynchronous operations queue up to the configured limit and answer
`429` when full; a synchronous route returns `409` while busy. Wait or report it. Never cancel
another caller's operation to get a turn. Do not start, stop or restart the server.

A `409` that says the model is not downloaded yet is not a busy server. Read `GET /api/v1/models`,
and ask the user before you start `kind: "prepare"` for it. Drama-3 downloads about 42 GB.

## Write the request

Each model reads `text` differently:

- **AuK Design.** `text` holds only the spoken words. `voice` describes the speaker in detail: age,
  gender, tone, pace, volume and accent. A one-line description was spoken aloud as part of the
  clip in 3 of 3 seeds; a detailed one in 0 of 3.
- **AuK Clone.** One clean single-speaker reference, as WAV bytes. No transcript is needed.
- **AuK Edit.** One reference. Use an Edit template (Replace words, Speed, Pitch, Emotion, Whisper
  and others). Raw `text` is read as the instruction, not as words to say.
- **Drama-3.** Words and inline cues go in `text`. Read
  [Drama-3 speech direction](references/drama3-speech.md) before you write a cue. A clone needs
  `ref_text`, the exact words of the reference.

Language and length:

- Leave `convert` at `tw2s` for Traditional Chinese on AuK. As written, 颱風假 came back as 肥豐假.
  The conversion changes characters only, so Taiwan vocabulary stays.
- Leave `seconds` at 0 for Design and Clone. AuK fills the length it gets, so the server sizes it
  from the script. A window that is too short cuts the last word.
- Drama-3 on Chinese without a reference has measured completion failures. Send a clean reference,
  and probe with a short line first.
- Write each line's direction (what the speaker wants, to whom, how it changes) beside the words.
  A clone without a cue repeats the reference's delivery.

## Follow the operation

Submit, save the `id` and `status_url` immediately, then poll at about two seconds. Terminal
statuses are `succeeded`, `failed` and `cancelled`. Read the `error` when present. An accepted `202`
only means the request was accepted.

Save every output under `~/open-imagine-productions/<slug>-<YYYY-MM-DD>/`, unless the user names another folder. Never save it inside the Studio checkout or the shell's current folder. Keep each take in its own `vNNN/` folder there.

Save the audio and metadata promptly. Public results stay in server memory for ten minutes;
private results stay encrypted for one hour. Keep the exact request, seed, model, mode and
direction with each saved file.

## Check by ear

1. Listen to every take you deliver. Check each word against the script. For a name, compare
   sounds, not characters: speech recognition drops names on some voices.
2. Listen for spoken-out cues, dropped or repeated words, wrong tones and identity drift.
3. Compare two voices of one cast at the same level. A clone can land within a few hertz of
   another character. A Drama-3 take from a written description can move it apart.
4. Trim a held pause after generation (`POST /api/v1/audio/trim`) when it is cheaper than more
   seeds. Keep the source take beside the trimmed one.

## In a video production

Save each line in `04-sound/<ID>/vNNN/` of the studio-video folder contract, with its words,
direction, speaker version and request. Lock the voice and the line before the animatic. The video
skill owns timing, lip sync and the audio role (`reference` for timbre, `drive` for timed speech).

## Deliver

Give the user playable audio, the exact words and cues, the voice description or reference, the
model, the mode and the seed. Say which takes you heard and which you only checked on paper. Keep
failed and rejected takes visible. A finished operation is not proof that the words are right.

## Words used here

- **Design**: a new voice made from a written description.
- **Clone**: new words in the voice of a reference recording.
- **Edit**: a change to an existing recording that keeps its speaker.
- **Cue**: a delivery direction in the script, such as `[whispers]`.
