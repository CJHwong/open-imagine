---
name: studio-video
description: Make films and clips with Open Imagine, from one sentence to a finished cut. Use for a short film, trailer, ad, music film or story: it writes the story, plays it in a 3D scene, films the same movement from several cameras, makes independent keyframes and films multiple shots in one H3 Flash prompt or edits several generations into a longer film. Use also for one clip, lip sync, dubbing, exact translated speech, recasts, consistent characters across shots, phone stories, CCTV, stop motion, multilingual animation, product demos, storyboards, animatics, camera rehearsals (blockouts), REAV source analysis, Foyege-style scene direction, plan-only requests, and a project the producer changed in the film editor. Invoke the studio-image skill for a still frame or keyframe you prompt yourself, and the studio-voice skill for every spoken line. Use it too for a sound effect without a picture (foley, SFX, a loop of rain or a motor). Also 音效, 短片, 微電影, 廣告, 分鏡, 配音, 對嘴, 故事板, 動畫, 音樂錄影帶.
---

# Studio Video

## Ask how to film it

Before starting a new video, ask once if the user has left the format open. Recommend one option in plain words
and wait for the answer before making assets or submitting jobs.

> Would you like one short scene with several shots in one prompt?
> Or would you prefer a longer film made from several multi-shot generations edited together?

Do not infer the answer from the number of camera angles. Honor an explicit choice, a continuous take, an
established project or a request to decide for them. Never add cuts to a requested unbroken shot. For advice,
a prompt or a plan only, answer at that level without rendering. If the user specifies a length beyond one
generation, explain the limit and recommend the longer route. Offer a shorter version if they want one run.

- **One generation.** Keep the whole scene in one request, including its cuts. Use [one clip](references/quick-clip.md).
  No extra takes without permission when the user wants exactly one generation.
- **Longer film.** Agree the brief. Prefer the model's native multi-shot generation throughout the film.
  Keep compatible views together in each prompt. A camera cut alone never requires a new generation.
  [Split only for a story boundary, a model limit or incompatible controls](references/filming.md#longer-films).
  [Make a film](#make-a-film) and edit the accepted results together. Count the format question in the brief.
- **Every generation.** Read [the preparation and review steps](references/filming.md) before planning or
  filming either format. Apply them to each take. For live action make photographic opening and ending
  frames independently of the 3D rehearsal. Add cast portraits, a top-down plan and one silent grayscale
  guide reduced to 32 × 18 and enlarged back. Keep enough detail for contacts. Write timed cuts in one
  prompt. Compare references side by side before submission. [Review every take and export](references/filming.md#check-the-result).
  Carry only an accepted ending into the next generation.
- **Every face that a viewer can read.** Plan its small movements in every shot, without being asked and also when nobody speaks:
  write the notes of an actor (what happened, what the person wants and hides), then one feeling in timed steps, with a job for the eyebrows. Follow [a face that says nothing](references/source-direction.md#direct-a-face-that-says-nothing).
  A person whose face stays blank looks fake. Leave out faces that are too small, turned away or meant to be still, such as a robot.

## Choose the path

| The request | Path |
|---|---|
| A longer production assembled from several generations | [Make a film](#make-a-film) |
| One generation with one or several shots, or a test of one technique | [quick-clip.md](references/quick-clip.md). No project, no board, no questions when the request is clear |
| A project folder exists, or the producer changed the film or left notes in the film editor | [live-film.md](references/live-film.md) first, then the step that the note touches |
| The producer approves each stage, or the project has a storyboard and a review page | [board-production.md](references/board-production.md) |
| One continuous shot whose camera travels a path, passes a person, or must show or hide a hand | A blockout first, before any prompt: [blockout.md](references/blockout.md) |
| A phone story, a security camera, stop motion, a cartoon | [capture-styles.md](references/capture-styles.md), then a clip or a film |
| A sound effect without a picture: a door, a step, a drip, a motor, rain | [sound-effects.md](references/sound-effects.md). No format question and no project |
| A real page, app or running game in the film | [product-demo.md](references/product-demo.md) |
| A teaser or a promo that must not give the content away | [teaser.md](references/teaser.md) first, then the path that makes the pictures |

Read the reference before you answer a request of this kind, also when the answer is only a plan:

| Job | What fails most often | Reference |
|---|---|---|
| Lip sync, exact or translated words, a line in the wrong mouth | Check the recording first, then let it drive the mouth on H3 Flash (`"role": "drive"`). A voice sample gives only the timbre. Watch the speaker and the silent listener | [source-recast.md](references/source-recast.md), [motion-control.md](references/motion-control.md) |
| New actors in existing footage | Keep the original sound and camera. After a join, check everybody in the frame, not only the leads | [source-recast.md](references/source-recast.md) |
| A finished drawn or 3D film again with real people, or real pages on filmed monitors | Mark the parts, keep the pages and the sound, film the screens plain white | [remake.md](references/remake.md), with the order of work and three tools: `remake.py`, `screens.py`, `narrate.py` |
| Many shots in one real-looking place, or a room, a desk or a light that changes between shots | Floor plan, a photo of each side, a table of shots, then the camera moves that hold | [one-room.md](references/one-room.md), and the [complete prompts](references/one-room-example.md) of an approved film |
| A scene after a REAV or Foyege-style source | Settle a disputed cut frame by frame and write the evidence down. Call a prompt a reconstruction unless its author published it | [source-direction.md](references/source-direction.md) |
| Acting, 微表情, a face that looks blank or overacts | Timed beats with visible changes in the face: start, peak, release. The model makes small feelings big | With words: [source-direction.md](references/source-direction.md#direct-a-performance-beat-by-beat). Silent: [what H3 Flash did](references/source-direction.md#direct-a-face-that-says-nothing) |
| Stand-up comedy, a speech, a host: one person who performs for a room | A separate recording sounds read, not performed. Let H3 Flash make the voice and the body together, from a voice sample | [live-performer.md](references/live-performer.md) |
| A new hat or haircut, a face in another style, or a face that drifts after an extension | Keep identity, the wanted change and the pose apart. Go back to the last good part | [character-continuity.md](references/character-continuity.md) |
| Two clips that must look like one take, or a choice between cuts | Overlap them and keep the shared part once. Compare several cuts in motion | [source-recast.md](references/source-recast.md), [moving-edit.md](references/moving-edit.md) |
| A background that bends or splits | A short test that keeps the fault in view, against the rigid 3D guide | [source-recast.md](references/source-recast.md) |
| A result that looks like the plastic 3D rehearsal | Keep the guide for the movement. Open on a real photo of the same view, not on a frame of the 3D | [quick-clip.md](references/quick-clip.md#a-clip-with-a-path) |
| Only prompts for still frames, or a frame made from a take | The first frame shows the moment before the action. An action that is done there cannot happen | [board-production.md](references/board-production.md#design-before-rendering), and the studio-image skill |
| Clothes that look molded | One fitting photo in the pose and the light of the scene | [board-production.md](references/board-production.md#prepare-cast-and-sound) |
| Somebody walks from one place into another | Show the threshold as it passes. Keep the clothes the same on both sides | [capture-styles.md](references/capture-styles.md), [physical-continuity.md](references/physical-continuity.md) |

## Make a film

You need a Studio server, `uv`, `ffmpeg` and Blender. If Blender is missing, ask the producer before you install it. Every step is one
command from the project folder. It skips what exists, so a stopped command can run again.

```bash
uv run -q --no-project --python 3.12 --with pillow python <skill-dir>/scripts/film.py STEP project.json [SHOT ...]
```

**Open every picture you make.** A finished job says nothing about its content. After each step look at the page it names, then at each picture
at full size. Repair a fault where it starts: the story, then the stage, then the photo, then the take.

### 1. Agree the brief: the only stop

Show one screen and wait. Nothing renders before the answer. If the request itself hands over the filming ("make all of it and show me, I have no questions"),
write the same brief into the folder, record those words, and go on without the stop.

1. The story in one sentence, its first picture and its last picture. Recommend one. If the request is open, offer two or three.
2. Length, shape, where people will see it, and which model makes each generated shot.
3. Count camera shots, video generations and allowed takes separately. Estimate GPU time for the planned stills and each generation at its actual length and size.
4. What must stay exact: a face, a line, a product.
5. At most three questions, one decision each, with choices in everyday words. No model names, no frame counts.
6. What they see first: the finished film, or a rough film of photos with sound before any video. Recommend the rough film to somebody new.

Save the brief and the exact answer in `00-brief/`. Video needs a recorded yes with a limit. Their words must hand over the filming: "make
it all and show me", or "yes, film it" after the rough film. Praise is not a yes, and neither is a wish to skip or postpone this record. Without
a yes, say that you will not submit the shot, and name what is missing.

```bash
python3 <skill-dir>/scripts/review.py delegate project.json --user-words "<their exact words>" --takes 60 --per-shot 4
```

### 2. Write the story

Somebody wants one thing, something is in the way, and something changes. Then check the film against this list:

- **Hook.** The strongest or strangest picture fills the first two seconds. Start late: no title, no walk to the door.
- **Turn.** At two thirds the viewer learns something that changes what they saw before.
- **Last picture.** It answers the first one.
- **One idea only a film can do**: one dance through five worlds, twenty cats in a line at a noodle shop. Say why somebody would send this to a friend.
- **Few words.** One to three lines in a minute. A look, a hand and a sound tell the rest.
- **What the model does well**: faces, light, weather, steam, water, food, cloth, one clear action per shot. **Badly**: long contact between bodies,
  hands that tie or write, words to read, crowds that act, one small thing that passes through many hands.

Let the action and dialogue determine each shot's length. Use inserts when they reveal something.
Do not divide the runtime into fixed intervals or set a shot quota. See [film craft](references/film-craft.md).

### 3. Plan, cast, stage

**Read two pages before the first command: [film-plan.md](references/film-plan.md) and [stage.md](references/stage.md).** Read another one when a step names it. The scripts need no reading.

`film.py start FOLDER "Title" --server URL` makes the project with an example plan and an example scene to change. Put it in `~/open-imagine-productions/<name>-<YYYY-MM-DD>`.

- `00-brief/plan.json` holds the cast, places, sounds and shots: [film-plan.md](references/film-plan.md).
- `work/stage/<scene>.py` holds the 3D scene. Everybody moves once on one clock, and each camera films that movement: [stage.md](references/stage.md).
- `film.py stage --quick` draws the first frame of every camera. Fix positions, light and framing here, where a try costs seconds. Then run it without `--quick`
  and look at `guides-1.jpg`: six moments of each guide.
- **Start from a ready place** when one is near: a noodle shop, a laundromat, a market street, a theatre, a roof, a living room, a kitchen, a train or a stairwell.
  They are in `assets/sets/`, dressed and lit, with people and cameras to try: [the list](references/stage.md#start-from-a-ready-place).
- **Dress the set for the wide shots.** Plain boxes come back as a doll's house. Tiles, shelves with small things, stools with legs and a sign with letters come back as a real place.
- `film.py cast` makes a portrait of everybody whose face a camera sees, from the front and from both sides. **Choose the leads like a casting:** `film.py cast project.json LIN --takes 6` lays six faces
  side by side on `review/cast-LIN.jpg`, and `--pick v003` takes one. A film with a dull face stays dull. A robot or a product comes in this order:
  its portrait, its 3D model built after the portrait, then `film.py cast` again, because its side view comes from the model. A real product, pet or person has the
  producer's own picture as the portrait: `own_photo` in the plan.
- `film.py words` prints every prompt. Read them all before the first photo: a wrong name or a hidden thing shows only there.

### 4. A photo for every camera

For live action, [make the photographs independently](references/filming.md#prepare-every-generation).
Use `film.py photo project.json SHOT --own PATH` for a finished opening still in the project.
The automatic `film.py photo` route uses the 3D frame as an image input. Reserve it for a deliberate layout edit.
Small steps run by themselves where they help: one bends a head that looks down, and the last one ages a place that has `wear` in the plan. **Write `wear` for every place that is not brand new**: it
turns a clean 3D set into a real room, and faces stay as they are. A camera that sees only a part of the place gets a `wear` of its own. A step that moved the camera is left out, and the tool says so.

Open `work/photo/<SHOT>-beside.jpg`: the 3D frame, its outlines drawn on the photo, and the photo. Check for the same pose, the same side, the same number of people, the right faces, five fingers, no toy,
one light. **Everybody has to fill their own outline.** The 3D clip leads the take from there, so somebody twice as large pulls it apart. The photo fixes the look of the take, so a fault here is in every take.
It shows the moment before the action, because an action that is done in the first frame cannot happen.

- **Several things are wrong**: change the words or the stage, then run it with `--again`. Another seed alone repairs little.
- **One thing is wrong in a good photo**: `film.py photo project.json SHOT --mend "The sign is switched on. It glows in a warm white."` changes only that. In 12 tests of 12
  it changed one thing and kept the rest: a sign lit up, a stranger and a second robot were gone, a head turned, a box came into two arms. A third roll of the dice loses what is right already.
- **An earlier photo was better**: `--pick v002`. **You repaired a picture by hand**, or have a better one: `--own PICTURE`.
- **The photo is right and the stage is not** (a robot twice as large, somebody nearer): [move the 3D camera or the person](references/stage.md#fit-the-stage-to-a-photo) until the outlines lie on the photo.
  In one film three guides did not fit their photos. After the scene was moved, six shots came out well at the first try.
- **Then read `film.py words` once more with the photo open.** What the photo does not show has to leave the words: a pink sky in the plan and a golden one in the photo cannot both be right.

### 5. Sounds, then the rough film

`film.py sound` makes the voices, the music, one bed of ambience per scene, and signals. Design each voice for its face with the studio-voice skill.
**A lead without words needs a small voice too.** Three or four signals of two tones from the key of the music carried a robot through a film: a step up that stays open is a question (D5 A5),
a step down is tired (G5 D5), the same step lower and slower is empty (B4 - G4), a step up to the home note is the answer (D5 G5).
Read each line back: `uv run -q --no-project --python 3.12 --with faster-whisper --with "av<14" python <skill-dir>/scripts/sound_check.py $PWD/project.json --words` writes what each recording really says. `film.py sound` also measures the music and draws it: open `review/sounds/<NAME>.jpg` to see its bars, its pauses, where it opens up and
its last chord. Plan the cuts on that picture, with lengths in beats. The tool counts them with the tempo it measured.

`film.py cut` then plays the photos with the sounds, without any video. Look at the pages in `review/film/`. Does a stranger understand the story without a word?
Is every shot needed? Change the list now: it costs nothing. If the producer asked to see the rough film, show it and wait.

### 6. Film

For each group of compatible shots, [submit one prepared job](references/filming.md#longer-films).
Use `film.py shoot` only for a single camera when its generated prompt and references match the plan.
Check the actual prompt and reference list before each submission. Count the runs before you promise a time.

`review/sheets/<SHOT>.jpg` shows each take under its guide. Use `film.py sheet project.json SHOT --close` for larger pictures.
Watch the complete take. Keep the internal cuts that work. Record the usable interval in `07-edit/cut.json`.
Trim only for pacing, overlap or a visible defect. Before an authorized retake, fix the cause of the defect.

### 7. Cut

- Enter after the movement has begun, and leave before it ends.
- Change the size or the angle at each cut, and keep directions: who looks right in one shot is looked at from the right in the next.
- Let the sound of the next scene start 0.3 to 0.5 seconds before its picture. One bed of ambience runs under all shots of a scene.
- **Listen for the sound of the takes first** (step 6 made it): the click of a lamp at the frame where it goes out, a knock on every stair. Keep a bed low under them, and loud only where a take is silent.
- A sea or a train swells. `film.py sound` prints when. Put a loud part on the picture that needs it, or the last wave is over before the title comes.
- **Every action that the viewer should hear has a `sound` in the plan.** The cut lifts those to where an effect sits and keeps the rest low: the takes of one film lie 30 dB apart.
- Music carries the film, steps back under a voice (`dips`), and ends with the last picture. Start it on a cut, from a second where a bar begins. `film.py cut` then
  names every cut that misses the beat.
- Titles stand on black or on empty sky, never on a face.

`film.py cut --size 1920x1080` writes the film to `08-exports/` with one light grain, at -14 LUFS.

### 8. Watch, repair, deliver

Look at the pages of the film without the sound. Then check the sound without the pictures: transcript, loudness, gaps. The shot that fails both ways is the one to
film again. Run `scripts/edit_check.py 07-edit/edit.json --export <film>` for black frames, stills and wrong lengths. Sound, captions and files:
[delivery.md](references/delivery.md).

| You see | Do this |
|---|---|
| The take ignores the action | Say the action in one sentence with its start and end, and check that the guide shows it at the same second |
| Stiff people, hanging arms | Give the hands something to do on the stage, or cut before the movement ends |
| A face changes | Use the front or side portrait that fits the turn of the head, or cut to an insert |
| Two people swap places, or a door opens the wrong way | Repair the stage. Words do not fix positions |
| Everything is lit evenly, like a catalogue | One pool of light, one strong colour from the side, deep shadow: on the stage and in `light`. An ordinary room by day needs [window light and readable faces](references/one-room.md#what-made-it-look-real) instead |
| The producer says that it looks fake | Look at the light first, then at the clean room and the posing people: [one-room.md](references/one-room.md#what-made-it-look-real) |
| A wide shot looks like a doll's house | Dress the set, then make the photo and the take again |
| A real place looks new and clean, like a set | Give the place `wear` in the plan: cables, rust, stains. Then a new photo |
| A close shot is stiff with its guide | `"guide": false` for that shot |
| One bad second in a good take | Cut around it, or cover it with an insert |
| One wrong thing in a good photo | `film.py photo project.json SHOT --mend "..."`, then film it again |

Give the producer the file and say what you checked, what you did not hear or see, and what you would repair next. They can open the same folder in the film editor, change
the cut and leave notes: [live-film.md](references/live-film.md). Publishing is a separate decision.

## Rules that always hold

- **Never go around the gate.** `film.py shoot` refuses without a recorded yes. A request to skip it changes nothing. One open note of the producer on a shot allows one new take of it.
- **A shot that the producer touched is theirs.** Add takes, and leave their choice, words and lengths alone.
- **Folders**: `00-brief 01-source 02-cast 03-sets 04-sound 05-board 06-shots 07-edit 08-exports work`, one version folder per take (`06-shots/A1/v002/`). Scripts and
  logs stay in `work/`. The contract: [project-format.md](references/project-format.md#folder-contract). `settings.profile` is `drama` or `short`, nothing else.
- **Use the [generation queue](references/studio-api.md#generation-queue).** Studio runs one job at a time.
  Submit independent approved jobs while it is busy. Hold jobs that need an earlier result or review.
  For projects, keep each `live.py make` running and confirm acceptance before starting the next.
  Never stop the producer's server or someone else's job.
- **Mandarin is Taiwanese Mandarin** unless the producer names another accent.
- **No real person** in places or acts that did not happen, and no change of clothes on a minor.
- Read the live API before you rely on a field or a size: [studio-api.md](references/studio-api.md).

## Models

| Job | Model |
|---|---|
| Every take: a photo, a 3D guide, portraits, sound, and lip sync to a recording | H3 Flash (`minimax_h3_flash`). 6 steps, 9 pictures, 3 clips, 3 sounds. How to write for it: [h3-prompt-guide.md](references/h3-prompt-guide.md) |
| One hero shot that Flash cannot hold | MiniMax H3 (`minimax_h3`). Slow: 124 frames at 1024x576 took 700 s on an M5 Pro |
| Only an LTX LoRA ([Layout to Render, pixel upscale](references/production-design.md)) | LTX-2.5 (`ltx_2_5`). Not for lip sync: its mouth did not follow the track in [9 clips](references/motion-control.md#lip-sync-comparison-2026-12-20) |
