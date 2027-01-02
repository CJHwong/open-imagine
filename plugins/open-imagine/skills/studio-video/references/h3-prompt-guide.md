# H3 prompt guide

This guide covers MiniMax H3 and HyperFlow H3 Flash in Studio: text to video, first and last
frames, arbitrary keyframes, pictures, reference clips, audio references, a drive track, Edit,
Extend, Video to audio, Viggle Remake and LoRAs. It records the prompt syntax the runtimes read,
the labels they bind, and the fields the models expect. It does not repeat general film craft.
Follow [source-direction.md](source-direction.md), [source-recast.md](source-recast.md),
[motion-control.md](motion-control.md), [character-continuity.md](character-continuity.md),
[blockout.md](blockout.md) and [limits.md](limits.md) for direction, staging and review.

## Evidence labels

- **Official**: the MiniMax H3 model card or its two prompt writing guides.
- **Upstream**: the HyperFlow H3 Flash or Viggle Remake model card.
- **Local**: this repository's runtime code, tests or measured notes.
- **Hypothesis**: plausible, but no local run or primary source proves it.

## The short version

1. Read the plan's `reference_labels`, or the page's tray labels. They are the names the run binds.
2. A text-only or keyframe-only run uses three fields: `integrated_multimodal_description`,
   `overall_soundscape` and `non_diegetic_music`.
3. A run with pictures, clips, sounds, an edit source or Remake can use six sections:
   `subject_definitions`, `summary`, `retention_analysis`, `detailed_description`,
   `overall_soundscape` and `non_diegetic_music`. Use them when the references need tracking.
   Keep a simple request short.
4. Media establishes identity, composition, style, motion and timbre. Text establishes action,
   timing, delivery, sound design and where each reference takes effect.
5. A simple request stays simple. One short description and two sound fields are enough for one
   text clip. Do not pad a small request into a long rewrite.
6. H3 has no negative prompt. Write what happens, not what must not happen.
7. Prefer [several shots in one generation](#several-shots-in-one-generation) for each compatible group, including in longer films.
   A cut must add new information. [Official]
8. In every shot, say where each person and animal is, on which side of a door, a table or a window,
   and where the camera stands. The model picks a side when the words do not.

## Local names

The test suite reads these lines. They are the names this checkout uses.

```text
local_modes: edit, extend, generate, video_to_audio
local_reference_kinds: audio, keyframe, picture, source, video
local_audio_roles: drive, reference
local_labels: <Audio N>, <Picture N>, <Video N>
base_fields: integrated_multimodal_description, overall_soundscape, non_diegetic_music
reference_fields: subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, non_diegetic_music
```

`generate`, `edit`, `extend` and `video_to_audio` are the mode IDs in both capability records.
The reference kinds are the ones H3 declares. A track has one of two roles, `drive` or
`reference`. [Local]

Studio does not parse a prompt schema. It sends the prompt as text. It adds only four things:
the edit summary sentence, a keyframe alignment sentence, LoRA trigger words, and the media
labels the model reads. [Local]

The media labels that bind to a file are `<Picture N>`, `<Video N>` and `<Audio N>`.
`<Subject N>` is an official full-reference convention. Studio does not bind it to a file.
[Official] [Local]

### Local limits

The test suite reads these lines too. They are the limits the capability records declare.

```text
local_max_keyframes: 3
local_max_pictures: 9
local_max_clips: 3
local_max_sounds: 3
local_max_references: 12
local_picture_edge: 512
local_clip_edge: 288
local_min_clip_frames: 22
local_generate_frames_mlx: 73-175
local_generate_frames_cuda: 73-345
local_extend_new_frames_mlx: 73-175
local_extend_new_frames_cuda: 73-328
local_extend_source_frames: 145
local_v2a_source_frames_mlx: 124
local_v2a_source_frames_cuda: 345
local_reference_clip_max_frames_mlx: none
local_reference_clip_max_frames_cuda: 345
local_edit_source_frames_mlx: 22-175
local_edit_source_frames_cuda: 22-345
local_keyframes_numbered_beside_pictures_mlx: true
local_keyframes_numbered_beside_pictures_cuda: false
local_frame_durations: 73=3.04, 124=5.17, 175=7.29, 243=10.12, 345=14.38
```

| Limit | MLX | CUDA |
|---|---|---|
| Generate frames | 73 to 175 | 73 to 345 |
| Extend new frames | 73 to 175 | 73 to 328 |
| Extend source | 145 frames, 6.04 s | 145 frames, 6.04 s |
| Video-to-audio source | 124 frames, 5.17 s | 345 frames, 14.38 s |
| Reference clip | 22 frames minimum, no maximum | 22 to 345 frames |
| Edit source | 22 to 175 frames | 22 to 345 frames |
| Keyframes | 3 | 3 |
| Pictures | 9 | 9 |
| Clips | 3 | 3 |
| Sounds | 3 | 3 |
| References together | 12 | 12 |
| Picture edge | 512 | 512 |
| Clip edge | 288 | 288 |
| 4:1 check | gateway checks | gateway does not check |
| Keyframes numbered beside pictures | yes | no |

The CUDA Extend cap is 328 new frames because its longest clip is 345 and the source's last frame
takes one clip length, 17 frames. [Local] The duration column uses the runtime's `:.2f`
formatting. That formatting rounds half to even, so 243 frames reads 10.12 seconds. [Local]

## Base versus Flash

The prompt syntax is the same. The differences are the schedule, the limits and the reliability.

| Property | MiniMax H3 Base | HyperFlow H3 Flash |
|---|---|---|
| Denoise | 8 steps, or 4 with Fast mode | 6 steps, no Fast mode [Local] [Upstream] |
| Model size | Full H3 | Pruned, under half the size [Upstream] |
| Prompt format | Official base or full-reference format | Same syntax [Upstream] |
| Pictures, clips, sounds | Pictures alone use the base transformer on MLX. Listed media use the reference transformer. On CUDA, pictures run `ref2va`. [Local] | MLX needs the picture pack for pictures and listed media. CUDA takes them on its Flash transformers. [Local] |
| Remake LoRA | Supported on Base [Local] [Upstream] | Refused [Local] [Upstream] |
| Ordinary LoRA | Supported | Accepted. Quality varies: MLX has no Flash result, and CUDA Flash distorted one community LoRA at one seed of two. [Local] |
| Generate rows | 21,438 on MLX; 16,858 on CUDA [Local] | 14,430 on MLX; 16,858 on CUDA [Local] |
| Output length | 73 to 175 frames on MLX; 73 to 345 on CUDA [Local] | Same as Base on its platform [Local] |
| Sound level | Native | Native. A CUDA text-only clip is lifted 6.8 dB to match Base [Local] |

Flash follows the base model's prompt behaviour, languages and failure modes. [Upstream] Its
six steps change detail and motion, not the prompt grammar. The Flash card asks for one prompt
that names the subject, action, setting, camera movement and sound. It asks you to name inputs
in prompt order as `<Picture i>`, `<Video i>` and `<Audio i>`. [Upstream]

### LoRA notes

- Studio appends each picked LoRA's trigger once when the prompt lacks it. Do not add it again.
  [Local]
- The memory gate takes one LoRA per clip. [Local]
- On MLX, a clip with any audio track, drive or reference, or a listed sound, takes no LoRA. On
  CUDA, a LoRA runs beside a drive or a reference track. [Local]
- A LoRA that declares `fl2va`, such as Viggle Remake, runs Edit only, on Base, with 1 to 4
  painted frames. CUDA refuses other pictures, clips and sounds. On MLX, set `pictures = false`
  in the table. The MLX runtime does not refuse plain pictures, so a table without that flag can
  send them after the painted frames. [Local]

## Reference roles and label semantics

| Local kind | What it provides | Label | Limits and behaviour |
|---|---|---|---|
| Keyframe | Pins composition and pose on one frame | `<Picture N>` when numbered | Up to 3. A still at frame 0 is the first frame; the last frame pins the end; a middle still pins that frame. Strength is fixed at 1.0. [Local] |
| Picture | Who or what to show, on no frame | `<Picture N>` | Up to 9. Read at 512 pixels on its short edge. The MLX gateway checks 4:1; the CUDA gateway does not. [Local] |
| Reference clip | Motion, camera, cut rhythm or temporal structure | `<Video N>`, plus `<Audio N>` before it when its sound rides | Up to 3, at least 22 frames. Read at 288 pixels on its short edge and cut to the output length. The MLX gateway checks 4:1; the CUDA gateway does not. [Local] |
| Audio reference | A voice, sound or music to follow | `<Audio N>` | Up to 3. Needs a picture or a clip beside it. The model writes a new soundtrack. [Local] |
| Source | The clip to edit, extend or score | Edit: `<Video 1>`; Extend and Video to audio: no label | Edit remakes it. Extend continues it. Video to audio scores it. [Local] |
| Drive | The soundtrack the clip follows and returns | No label | Read from `start_seconds`, padded with silence. It becomes the clip's sound. [Local] |

A reference clip with its own sound takes `<Audio j>` before its `<Video k>`. An edit source
with sound also takes `<Audio 1>` before `<Video 1>`. If the source has no sound, every later
`<Audio n>` moves down by one. The plan's labels account for this. [Local]

## Reference ordering

The request order decides the packing. The prose order does not. These are the orders the
label builders produce. [Local]

```text
Generate, MLX:
  keyframes <Picture 1..n> | pictures <Picture n+1..> |
  clip sound <Audio j>, clip <Video k> | sounds <Audio j> |
  reference track <Audio n> | drive (no label)

Generate, CUDA:
  keyframes only, with no pictures, clips or sounds:
    keyframes <Picture 1..n> | drive (no label)
  keyframes with any picture, clip or sound:
    keyframes (no label) | pictures <Picture 1..> |
    clip sound <Audio j>, clip <Video k> | sounds <Audio j> |
    reference track <Audio n> | drive (no label)

Edit:
  MLX:  source sound <Audio 1>? | source <Video 1> | keyframes <Picture 1..n> |
        pictures | clips and sounds
  CUDA: source sound <Audio 1>? | source <Video 1> | pictures | one clip | one sound

Remake:
  source <Video 1> | painted frames <Picture 1..n>
  The source sound is the drive and takes no label.

Extend and Video to audio:
  the source has no label
```

The CUDA exception is important. A plain picture, clip or sound removes the keyframe numbers.
The keyframes ride the video rows and the vision tower never sees them. They take no
`<Picture N>` label there, and the pictures start at `<Picture 1>`. Write the prompt about the
listed media only. [Local]

A mixed request keeps each kind in its own count. Generate takes up to 9 pictures, 3 clips, 3
sounds and 12 references together. The mode's row budget can refuse a mix before those counts.
Base allows 21,438 rows on MLX and 16,858 on CUDA. Flash allows 14,430 on MLX and 16,858 on
CUDA. Read the plan's refusal and reduce the mix. [Local]

## subject_definitions and detailed_description

The full-reference format has six sections in this order. [Official]

| Section | Job |
|---|---|
| `subject_definitions` | Defines each tracked reference label and what it provides |
| `summary` | A short paragraph with a bracketed task type, such as `[reference generation]` or `[video editing + audio reuse]` |
| `retention_analysis` | One line per label, with a preservation marker |
| `detailed_description` | The shot-by-shot timeline, with labels where they take effect |
| `overall_soundscape` | Ambience and physical sound across the clip |
| `non_diegetic_music` | Audience-only music |

The four official label types are `<Subject N>`, `<Picture N>`, `<Video N>` and `<Audio N>`.
`<Subject N>` is reusable visible content: a person, object, place, costume, style, pose or
action. `<Picture N>` is a concrete frame or storyboard anchor. `<Video N>` is a whole-video
relationship: edit source, continuation or temporal structure. `<Audio N>` is a copied or
referenced signal. [Official]

Keep one meaning per label in every section. When an image only defines a character, costume,
scene or style, cite it inside the subject line instead of giving it a separate picture line.
[Official] When a reference subject speaks, write `<Subject N> (S1)`. When a subject provides
only timbre, write `<Audio N>` and bind it to the speaker's ID. [Official]

The visible retention markers are `fully_preserved`, `partially_preserved`,
`attribute_transfer` and `weak_reference`. The audio markers are `fully_copy`,
`partially_copy`, `reference` and `weak_reference`. [Official]

`detailed_description` is the main body. Establish the style in one or two sentences before
`[Shot 1]`, then describe each shot in playback order. Name the reference label at its first
clear appearance and say what it provides there. Give every shot its composition, positions, light,
actions, camera and sound. [Official] Write all sections in English. Only speech and visible text
keep their own language. [Official] The guide's 350 to 500 word range
is guidance for a generation rewrite, not a local limit. A simple clip does not need that
length.

Studio does not run H3-Context-IR, the hosted rewriter. It sends your text to the model.
[Official] [Local] Writing the six sections yourself is a reasonable attempt to give the model
the structure it was trained on. [Hypothesis] The Viggle Remake card says the six-section prompt
is required for Remake. [Upstream]

For a single text clip, or a single keyframe with no other references, use the three base
fields. Do not force six sections into a simple request.

## Shot and time language

- `[Shot 1]` opens the sequence and takes no timestamp.
- Later shots use `[Shot N] At MM:SS.mmm, ...`, with strictly increasing times inside the clip.
- Use `the camera cuts to`, `the shot cuts to`, `the shot transitions to`, `the shot changes to`
  or `the shot switches to` for an ordinary cut. A cut must add new information about subject,
  space, state, viewpoint or time. If only distance or a small angle changes, use camera motion.
  [Official]
- Use a dissolve, a fade or a wipe only when the producer asks for one. [Official]
- The final shot number and the clip duration must agree. The local alignment sentence uses
  `[Shot N]` to name the final shot. [Local]

Frame counts are on the `17n+5` grid at 24 fps. [Local]

| Frames | Seconds | Platform |
|---:|---:|---|
| 73 | 3.04 | MLX and CUDA |
| 124 | 5.17 | MLX and CUDA |
| 175 | 7.29 | MLX and CUDA |
| 243 | 10.12 | CUDA |
| 345 | 14.38 | CUDA |

MLX Generate stops at 175 frames. CUDA Generate stops at 345. Extend adds new frames after its
source. Edit makes the length you choose. Check the selected mode in the plan rather than
carrying one platform's limit to the other. [Local]

Official H3 supports 4 to 15 seconds. This checkout also accepts a 3 second clip. [Official]
[Local]

## Dialogue language syntax

Use `<d>[Language] ...</d>` for speech and lyrics. Put the language tag and the exact words
inside the tag. Preserve the user's words and punctuation. Do not translate or paraphrase them.
[Official]

```text
The young woman with a quiet, breathy voice (S1) says: <d>[English] I get off at the next station.</d>
The two children (S1,S2) shout together, <d>[English] Wait for us!</d>
```

- Speaker IDs are stable: `(S1)`, `(S2)`, `(S1,S2)` for simultaneous speakers. A character who
  never vocalizes gets no ID. [Official]
- A new speaker needs an age, a gender, a pitch, a timbre, a rate or an accent, and whether they are
  on or off screen. [Official]
- For Mandarin, write `Taiwanese Mandarin accent` in the voice description, unless the producer names another accent.
- Put the voice description, ID, action and delivery outside `<d>`. Put only the language tag
  and the spoken content inside. [Official]
- For voiceover, use the exact phrase `says in an off-screen voiceover`, then state that the
  on-screen character's lips stay closed. [Official]
- Use `<scenetrans>` in both parts of a line that crosses a cut, and `<cutoff>` when the end of the clip cuts a
  line. State that the audio continues across the cut. [Official]
- Put visible on-screen text in English double quotation marks and preserve it verbatim. The
  official example keeps the Chinese sign text inside the quotes. [Official]

Generated speech may omit or change words. A local recast test lost a count and changed a year.
[Local] For exact words, supply a drive track or a reference recording and listen to the result.
Do not promise exact dialogue from text alone.

H3 Flash can fill a silent part with speech, and it can read an actor's note aloud. [Local] See
[keep extra words out](live-performer.md#keep-extra-words-out).

When a drive track already carries the line, direct the delivery and the visible mouth. Do not
repeat the words in `<d>` as well. Local caption tests found repeated words drawn into the
picture when a voice track was attached. [Local] A negative instruction such as "no subtitles"
did not reliably stop that.

## Soundscape, music and silence

`overall_soundscape` uses 1 to 4 sentences on ambience, physical action sound and non-verbal
human sound. Do not repeat dialogue, singing or diegetic music there. Use `N/A` only for
explicit total silence. [Official]

`non_diegetic_music` uses 1 to 3 sentences on instrumentation, tempo, rhythm and dynamics. Do
not use abstract mood words. Use `N/A` when there is no audience-only music. [Official]

Native output is 24 fps with 32 kHz stereo sound. [Official] Generate makes picture and sound
together. A silent Generate run skips the sound decode and writes an MP4 with no audio stream.
Edit, Extend and Video to audio cannot be silent. [Local]

A drive track becomes the clip's sound. A reference track steers the generated sound but is not
copied. The model writes a new soundtrack around it. [Local] For a silent Generate run, do not
add a drive. For a scored clip, put diegetic sound in the shot, ambience in
`overall_soundscape`, and audience-only music in `non_diegetic_music`.

## Camera and motion

Write camera motion as a natural sentence inside the shot. Use a motion type, an amplitude and
a speed when they matter. Omit medium amplitude and normal speed. [Official]

| Part | Terms |
|---|---|
| Type | Zoom In, Zoom Out, Push In, Pull Out, Pan Left, Pan Right, Truck Left, Truck Right, Tilt Up, Tilt Down, Pedestal Up, Pedestal Down, Arc Shot, Tracking Shot, Static Shot, Shake Slightly, Shake Strongly, POV, Roll Clockwise, Roll Counterclockwise |
| Amplitude | with small amplitude, with large amplitude |
| Speed | at slow speed, at fast speed |

```text
The camera pushes in with small amplitude at slow speed toward the folded letter in her hands.
The camera pans right with large amplitude at fast speed, revealing the open doorway.
The camera holds a static shot as the runner exits the frame.
```

A keyframe pins a state. It does not set velocity. [Local] A reference clip can carry motion and
camera behaviour, but it is a reference, not a strength-controlled transfer. [Local] Text that
asks for a named camera path still needs a blockout or a motion guide when the path is the hard
part. Read
[motion-control.md](motion-control.md) for onset and drift, and [blockout.md](blockout.md) for a
camera path.

## Alignment

The official keyframe lines are exact. [Official]

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot N) aligns with the S.SS-second mark of the target video.

How the reference pictures align with the target video — <Picture 1> (from [Shot N]) aligns with the S.SS-second mark of the target video.
```

`N` is the actual final shot. `S.SS` is the clip duration with two decimals. The line must be the
first line, followed by one blank line. [Official]

The local runtimes extend this rule to a keyframe on any frame. Their generated line uses the
first shot for a first frame and the final shot for every later anchor. [Local]

```text
How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot 1) aligns with the 3.04-second mark of the target video.
```

- MLX adds the line for every run except a first frame alone and Remake. Remake passes
  `--keyframe-alignment off`. [Local]
- CUDA adds the line only when a middle keyframe exists, with no pictures and no listed media.
  It leaves a first frame, a last frame, or a first and last frame as written. [Local]
- Both platforms keep a prompt that already starts with `For the target video` or
  `How the reference pictures`. Do not write the line twice. [Local]
- A keyframe pins a frame of the clip being made. On an edit, it does not align with the same
  frame of the source. [Local]
- A first and last frame is the FL2VA case. The official guide favors one shot between them.
  Use a cut only when you ask for one, and land the last frame at the end of the final shot.
  [Official]

## Required, optional, useful and ignored

| Status | Item |
|---|---|
| Expected by the official format | A text-only or keyframe-only run uses `integrated_multimodal_description`, `overall_soundscape` and `non_diegetic_music`. A full-reference run uses the six sections. Dialogue sits inside `<d>[Language] ...</d>`, and a keyframe mode uses the official alignment line. [Official] [Upstream] |
| Required for a usable result | A prompt that names the action and the sound. For Edit, the change and what stays. For Extend, what happens next. For Video to audio, the sound. [Local] |
| Added by the runtime | The edit summary sentence, the keyframe alignment sentence, LoRA trigger words, and the media labels. Do not duplicate them. [Local] |
| Optional | A style sentence, shot timestamps, amplitude and speed, voice descriptors |
| Useful | The role of each reference at first use, the point where it takes effect, one continuous action, the held end state, a contradiction check |
| Ignored | A negative prompt or avoid text. H3 runs no guidance and the model card says not to use a negative prompt. [Official] [Local] |
| Ignored | Keyframe strength. H3 fixes it at 1.0. [Local] |
| Ignored | The section headers as a local schema. Studio sends them as text and does not validate them. [Local] |
| Ignored | `<Subject N>` as a binding. Studio binds only `<Picture N>`, `<Video N>` and `<Audio N>`. [Local] |
| Unreliable | "No on-screen text", "no subtitles", or a request to avoid a visual detail. Local tests found these did not prevent drawn captions. [Local] |
| Redundant | A LoRA trigger word. Studio appends each picked trigger once when the prompt lacks it. [Local] |
| Ineffective | Reordering the prose to change packing. The request order sets the packing. [Local] |
| Invalid | A contact sheet or collage as several references. It is one picture. [Local] |

## Prompt construction principles

Media establishes what text cannot. Identity, wardrobe, a face, a room, a style, a motion path
and a voice timbre are better shown than described. Text establishes what happens, when it
happens, how it sounds, how a line is delivered, and how each reference is used.

- Start with the fewest references that resolve the uncertainty. One reference, one job.
- At first use, say what the reference provides and where it takes effect: `The shot begins
  from <Picture 1>`, `Use <Video 1> for the camera path`, `The voice timbre follows <Audio 1>`.
- Do not re-describe a static reference at length. Describe the change away from it.
- Prefer observable and audible detail. A style word is a shortcut, not a substitute for the
  composition, light, action and sound.
- Write what the camera sees. Internal cast IDs and project IDs mean nothing to the model.
- Preserve exact words in `<d>` and exact on-screen text in quotes.
- Keep one timeline. Do not mix a plot summary with shot directions.
- Keep the request simple when the request is simple. One action, one place, one line of sound
  design often works better than a long rewrite.

## Contradiction checks

1. Do the prompt labels match the plan's `reference_labels`? Fix the prompt, not the plan.
2. Does the final shot time fit the frame count? At 24 fps, 124 frames is 5.17 seconds.
3. Does the mode take the media you sent? Flash without its picture pack offers no Generate
   pictures, clips or sounds, and its Edit needs the pack at run. CUDA Edit takes no keyframes.
   Extend and Video to audio take no pictures, track, LoRA or Fast mode. [Local]
4. Does every audio reference have a picture or a clip beside it? [Local]
5. Is a drive track being asked to make a silent clip? A drive is sound. [Local]
6. Is the source at least as long as the edit it makes? [Local]
7. Does Remake have a source sound when you expect a soundtrack? A silent source gives a silent
   result. [Local] [Upstream]
8. Does Remake carry pictures, clips or sounds? CUDA refuses them. On MLX, check that the table
   sets `pictures = false`; the runtime does not refuse plain pictures. [Local]
9. Is Remake or a transformer LoRA running on Flash? It requires Base. [Local]
10. Does the prompt describe one continuous take while the text also asks for a cut? Choose one.
    With several shots, do the door, the props and each person keep their side in every shot?
11. Does the prompt call the camera locked while describing a travel? Choose one.
12. Does the prompt ask for exact words without a drive or reference recording? Add one or
    accept an approximate performance.
13. Do the keyframes or pictures contradict the described state? A picture of a blue cube
    vanished between keyframes that did not show it. Remove the conflict or add a frame. [Local]
14. Does a reference clip ask for its sound when the clip has none? The run refuses it. [Local]
15. On CUDA with listed media, are you writing a `<Picture N>` label for a keyframe? That run
    gives keyframes no label. [Local]

## Examples

These are prompt constructions, not recorded results. No example below has a saved take in this
repository.

### One clip, text only

124 frames, 5.17 seconds, sound on.

```text
integrated_multimodal_description: [Shot 1] Live-action, cinematic, a medium-wide shot frames a baker opening the shutters of a small street bakery before sunrise. The camera pushes in with small amplitude at slow speed as she sets a fresh loaf on the wooden counter.

overall_soundscape: A metal shutter scrapes upward over a quiet street. A tray settles on wood and the doorbell rings once.

non_diegetic_music: N/A
```

### Several shots in one generation

Prepare [one generation](filming.md) with a shared room, light, cast and soundscape. Inspect continuity at every cut.

1. Check the live backend and mode for the frame grid and limits. For example, H3 Flash on CUDA has offered 345 frames (14.38 seconds), MLX 175
   (7.29 seconds). [Group views by action and mode limits](filming.md#longer-films). There is no fixed shot count.
2. Write the fixed facts once, before `[Shot 1]`: the side of the door, the side of the counter,
   and the side of any threshold that the camera stays on.
3. In each shot, name who is where, which way they face, and what is behind them. The official guide
   asks for positions per shot. It gives no rule for screen direction across a cut, so the repeated
   sides are this guide's own advice.
4. Give each reference its label at first use, then the same label in every later shot.
5. Put each cut on a time inside the clip. Leave a spoken line at least its own length.
6. If a shot fails, first check whether an edit can save it. Replacing that span between its first
   and last frame ([FL2V](#action-between-two-frames)) requires another authorized generation.

345 frames, 14.38 seconds, four shots, three pictures.

```text
detailed_description:
Live-action, cinematic, realistic night, warm lamp light inside, cold blue rain outside. The camera stays inside the shop in every shot. The glass sliding door is always at the left of the picture, the counter always at the right.
[Shot 1] A wide static shot of the shop from <Picture 3>. The old cook from <Picture 1> stands behind the counter at the right and wipes it. At the left the cat from <Picture 2> sits outside in the rain, behind the closed glass door, and looks in. The cook lifts his head and looks left to the door.
[Shot 2] At 00:03.500, the camera cuts to a low close shot from the shop floor toward the closed glass door. The wet cat sits outside behind the glass, faces the camera and meows once.
[Shot 3] At 00:05.800, the shot cuts to a medium shot from inside at knee height. The door at the left now stands open. The cook kneels inside, right of the doorway, turned left toward the cat, and sets a white bowl on the floor just inside the door. The old man (S1), low, slightly hoarse, gentle, Taiwanese Mandarin accent, says softly: <d>[Chinese] 今天只剩一碗，給你吧。</d>
[Shot 4] At 00:10.800, the shot cuts to a low medium shot from inside. In front at the left the cat eats from the same white bowl near the open door. Behind it at the right the cook sits on a wooden stool before the counter and watches the cat.

overall_soundscape: Steady rain runs through all four shots without a gap.

non_diegetic_music: N/A
```

### Camera move

73 frames, 3.04 seconds. Write the move in the shot, not as a label list.

```text
integrated_multimodal_description: [Shot 1] Live-action, cinematic, a wide shot frames a courier waiting at a bus stop. The camera arcs right with large amplitude at slow speed around him, keeping his face centered as the shelter roof crosses the top of the frame. He stays still and looks down the street.

overall_soundscape: Light traffic passes. The shelter panel ticks in the wind.

non_diegetic_music: N/A
```

### Action between two frames

124 frames, 5.17 seconds. Write the official line once if you want it in the prompt.

```text
How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot 1) aligns with the 5.17-second mark of the target video.

integrated_multimodal_description: [Shot 1] Live-action, cinematic, a close shot begins in the pose, framing and clothing of Picture 1, with the woman's hand closed around the umbrella handle. The camera pulls out with small amplitude at slow speed as she raises the umbrella, presses the runner up and opens the canopy. Water rolls from the fabric. She settles into the pose, spacing and composition of Picture 2 at the end of the shot.

overall_soundscape: Rain falls on the pavement. The runner clicks and the canopy snaps open.

non_diegetic_music: N/A
```

### Character replacement with Edit

Use Edit when the camera and timing may change. Use Remake when the source performance and
identity must follow closely. [Local]

```text
The target video is an edited version of <Video 1>. Replace the man in the grey jacket with the woman in <Picture 1>. Keep the camera path, the room, the other people and the timing unchanged. Her face, hair and clothing follow <Picture 1>, and she keeps the same gestures.
```

The runtime adds that first sentence when it is absent. If the source has sound, the plan names
it `<Audio 1>` and the source `<Video 1>`. The model writes a new soundtrack from the source's
sound, so this is not a guaranteed copy. [Local]

### Character replacement with Remake

Remake reads one to four painted frames as `<Picture N>` and the source as `<Video 1>`. The
Viggle card says the six-section prompt is required. [Upstream] The MLX table must set
`pictures = false`. CUDA refuses other pictures, clips and sounds. [Local]

```text
subject_definitions:
<Video 1> is the source performance and camera path.
<Picture 1> is the painted frame at 0.00 seconds, showing the woman in a red coat.
<Picture 2> is the painted frame at 3.04 seconds, showing the same woman turned to the window.

summary:
[video editing + reference generation] The target video is an edited version of <Video 1> in which the woman replaces the original performer.

retention_analysis:
<Video 1> (camera path and timing): fully_preserved - the camera move and timing follow the source.
<Picture 1> ([Shot 1] first frame): fully_preserved - the opening pose, coat and face follow the painted frame.
<Picture 2> ([Shot 1] frame at 3.04 seconds): fully_preserved - the turn and window placement follow the painted frame.

detailed_description:
The target video is a cinematic handheld shot in the same room and light as <Video 1>.
[Shot 1] The shot begins from <Picture 1>. The woman stands at the window, then turns her head toward the room as the camera holds its path. The turn and final placement follow <Picture 2>.

overall_soundscape: Indoor room tone continues. Fabric moves as she turns.

non_diegetic_music: N/A
```

Remake holds the source's own sound. A silent source makes a silent clip. [Local] [Upstream]

### Dialogue

73 frames, 3.04 seconds, one close single.

```text
integrated_multimodal_description: [Shot 1] Live-action, cinematic, a close single of a young woman in a blue cardigan beside a rain-covered train window. She keeps her seat position. The quiet, breathy young woman (S1) says: <d>[English] I get off at the next station.</d> Her lips close after the line.

overall_soundscape: Train wheels run under a low ventilation hum. Rain ticks on the glass.

non_diegetic_music: N/A
```

For exact words, attach the recording as a drive track and direct the delivery. Do not rely on
text alone. [Local]

### Motion transfer from a reference clip

The plan names the clip `<Video 1>`. If its sound rides, the sound takes `<Audio 1>` when no
earlier audio exists, and the clip takes `<Video 1>`.

```text
Use <Video 1> for the camera path and the ball's rolling motion. Replace the ball with a red rubber ball. The camera keeps the same move over the same wooden table, and the red ball follows the same curve and settles at the same mark.
```

A local run at a 288 pixel short edge followed one 73 frame reference clip within 2 pixels.
[Local] Treat that as one measured case, not a guarantee.

### Long take

175 frames, 7.29 seconds. One shot, no cuts.

```text
integrated_multimodal_description: [Shot 1] Live-action, cinematic, one continuous tracking shot follows a woman from a kitchen counter to a far door. The camera trucks left with small amplitude at slow speed and keeps her at frame right. She sets down a cup, crosses the room and opens the door. No cut. The same room, light and clothing continue throughout.

overall_soundscape: A cup clicks on the counter. Footsteps cross the floor. The door handle turns.

non_diegetic_music: N/A
```

For more than one window, use Extend. The Extend prompt describes only what happens next. The
source has no `<Video N>` label. The new frames continue the source's own sound. [Local]

```text
Continue from the last moment. The camera keeps tracking left as she crosses the kitchen and opens the far door. The room tone continues and her footsteps stay on the same floor.
```

Read [source-recast.md](source-recast.md) before a moving join.

## Read next

- [source-direction.md](source-direction.md) for a verified source breakdown and scene direction.
- [source-recast.md](source-recast.md) for recasts, audio roles, and moving joins.
- [motion-control.md](motion-control.md) for motion onset, drift and the audio routes.
- [character-continuity.md](character-continuity.md) for identity across takes.
- [blockout.md](blockout.md) for a camera path or occlusion.
- [limits.md](limits.md) for the production envelope.
- [capture-styles.md](capture-styles.md) for phone, CCTV and animation styles.

## Sources

- [MiniMax H3 model card](https://huggingface.co/MiniMaxAI/MiniMax-H3)
- [Base prompt writing guide, T2VA / I2VA / FL2VA / L2VA](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/references/base-en.txt)
- [Full-reference prompt writing guide, Ref2VA](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/references/ref-en.txt)
- [H3 prompt writing skill](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/SKILL.md)
- [HyperFlow H3 Flash model card](https://huggingface.co/VideoRebirthAI/hyperflow-h3-flash)
- [Viggle Remake model card](https://huggingface.co/Viggle/Viggle-Remake)
