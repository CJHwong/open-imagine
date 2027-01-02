---
name: studio-voice
description: Design, clone and edit speech with Open Imagine's Voice API, and direct spoken lines. Choose between AuK Flash, AuK Base and Drama-3, write a voice description or performance cues, clone from a clean reference, edit words, pace, pitch or emotion in a recording, check the words by ear, and deliver takes a film or a game can use. Use for narration, voice-over, character voices, dramatic or whispered game lines, deadpan calls, radio and telephone voices, dialogue lines for a video, dubbing and translated lines, voice casting, pronunciation fixes and voice edits; also for 配音, 旁白, 語音合成, 聲音設計, 聲音複製 and 台詞.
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

## Mandarin is Taiwanese Mandarin

Every Mandarin voice speaks Taiwanese Mandarin (台灣國語), unless the producer names another accent
in their own words. A story set elsewhere, a character's origin or simplified characters in the
script are not such an instruction: ask, or keep the default.

- **A cue alone does not give the accent on Drama-3.** With 不捲舌 in the cue, 1 of 7
  clones had the flat tongue of Taiwan. With sh, zh, ch and r spelled in the sample (是 as `si4`, 這 as `ze4`), it
  was 12 of 13. Read [a Taiwanese accent](references/taiwanese-accent.md) before you write a Mandarin sample.
- For one Mandarin line, make that sample first and clone the line from it. The line keeps its exact words.
- Write the cue in Chinese. For one film line the producer picked a take with a Chinese cue over
  takes with an English one. Name what makes the accent: 咬字放鬆, 不捲舌, 日常的台灣國語.
- Say it in every request that speaks Mandarin, in the voice description: `Taiwanese Mandarin accent
  (台灣腔國語)`. A city name alone is too weak: the producer turned down four takes that asked for a
  `Taipei Mandarin accent`.
- Write the words the way people in Taiwan say them, in Traditional characters.
- A clone keeps the accent of its reference, so the reference must be Taiwanese Mandarin too.
- A transcription cannot check an accent. `sound_edit.py tongue` measures the curled tongue and no more. Say
  that you did not hear it, and let the producer listen.

## Design a voice for a character

A character's voice comes from who they are. Look at them, read what they say, imagine the voice, and
only then write a request. Do this once per character, before their first real line, with Drama-3.

1. **Look at the cast.** Open the locked portrait at full size. Note the age, the build, the face and
   how this person holds themselves. A round face and soft chin suggest something else than a long,
   sharp one. Clothes and hair say who they are, not how they sound.
2. **Read the script.** Read every line of this person and the scenes around them. What do they want,
   what do they hide, whom do they talk to, and what are they like on an ordinary day? One mood in
   one scene, such as an angry face, is a delivery and not the voice.
3. **Imagine the voice.** Write a short voice card and show it: pitch (low, middle, high for this
   person), texture, breath, pace, how sentences end, accent, and one habit of speech. Give the reason
   from the picture or the script beside each choice. Then write two or three different ideas that
   could all be this person, not one idea with other adjectives.
4. **Write what they would say.** Compose 8 to 13 seconds in the character's own words, about the
   story (35 to 48 Chinese characters: 62 came back as 14 to 17 seconds, and a clone takes 15), in everyday speech of the place, with its particles. Ordinary spoken words carry an accent
   better than a label does. For Mandarin: 欸, 喔, 啦, 齁, 那個, 有澆水啦, 這樣.
   For Mandarin, spell sh, zh, ch and r in this sample: [a Taiwanese accent](references/taiwanese-accent.md). Leave the script's own
   lines out of it, because a clone of its own sentence only repeats the sample.
5. **Design with Drama-3.** Use `generate`, two seeds for each idea. Put the voice card in one cue in
   front of the words, in the language that the character speaks:
   `[二十七歲的台灣女生，講日常的台灣國語，咬字放鬆，不捲舌。聲音軟，有點鼻音，老實又有點心虛] 欸，你怎麼<|phoneme_start|>ze4<|phoneme_end|><|phoneme_start|>si2<|phoneme_end|>候才回來啦。那個，<|phoneme_start|>zi2<|phoneme_end|>物我都有澆<|phoneme_start|>sui3<|phoneme_end|>喔。`
   Save the takes as versions of a `voice` asset, `04-sound/<NAME>-VOICE/vNNN/`.
6. **Check what can be checked.** The saved request holds the cue. The words are right. The length is
   under the 15 seconds that a clone accepts. The pitch is possible for this person: most women speak
   between 165 and 255 Hz and most men between 85 and 155 Hz, and age and build move it.
7. **Hear them say the script.** Clone each good design with the real line, with only the delivery in
   the cue. The runner takes the sample as `"references": [{"path": "04-sound/<NAME>-VOICE/v001/take.wav"}]`
   with `"mode": "clone"`, and `ref_text` holds the sample's exact words without the cue.
8. **Let the producer cast.** Show the portrait beside the real lines, name each idea in two or three
   words, and ask which one is this person. You do not hear them, so do not call one matched.
9. **Lock it.** The chosen version becomes `selected` on the voice asset, with its `transcript`. The
   card becomes the character's `voice_description`. Every later line is a clone of that version, so
   the person sounds the same in every shot.

Do this before lip sync. A clip that follows the voice must be made again when the voice changes.

## Act a line

For a line that must carry a feeling (a game, a horror tape, a trailer, a drama), read
[acted lines](references/acted-lines.md) before you write a request. In short:

1. Rewrite the line as somebody says it, and show the change.
2. Offer two or three ways to play it, not one voice with other adjectives.
3. Put three moods into the sample itself. A calm sample gives calm lines.
4. Record **one take per sentence**, each with its own direction: what the speaker does, not a mood word.
5. Set the pauses and the level of each sentence in the edit. A shout stays louder than a whisper.

For a voice that stays serious on purpose, or that comes out of a radio, a telephone or a loudspeaker, read
[deadpan and radio](references/deadpan-and-radio.md) instead.

For a performer in front of a room, such as a stand-up comedian, do not record the final line here. H3 Flash makes the voice and the
body together: [a performer on a stage](../studio-video/references/live-performer.md).

For a narrator over a finished film, or a film that gets a second language, read
[narration](references/narration.md): the voice tests, the list of lines, the word check and the fit.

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
- Drama-3 on Chinese without a reference has measured completion failures. Set `max_tokens` near 45
  for each second you expect, so a take that never stops fails early. Real lines clone a design.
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
