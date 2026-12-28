# A production with a board

Use this process when the producer approves each stage before the next one, when a project already has a storyboard and a
review page, or when several people review. It is slower than [the film steps](../SKILL.md#make-a-film) and it records every
decision. Both work in the same project folder. The stage, the photos, the sounds and the cut of `film.py` serve this process
too: its photos are the board, and `film.py stage` draws the guides.

## Three rules for a production

Resolve the [format choice](../SKILL.md#ask-how-to-film-it) before building a new board. Follow
[the generation workflow](filming.md) for every take. For a multi-shot take, review all its views,
cut times and references together under the same project shot ID.

1. **One staging map.** Before storyboard frames, save one top-down map of positions, reachable props and camera setups, plus a world-time timeline. Every shot cites a camera and a world time from it. Draw the map and each shot’s projected layout with `scripts/layout.py` or an editable Three.js scene, as [blockout.md](blockout.md) shows.
2. **Blind reviewers decide readiness.** The maker never grades its own work. Fresh subagents run the cast check, the blind board review and the sound check in [board-review.md](board-review.md), and their verdicts are recorded. A board reaches the producer only when `review.py ready` passes. A reviewer reads frames and cannot see the contradiction between two places, so the maker still inspects every image and every join.
3. **Video waits for the producer's recorded approval.** In a production, run `review.py gate` before every video submission, tests and low-resolution demos included. If it exits non-zero, do not submit. One exception: the producer's open note on a shot, left in the film editor, allows one new take of that shot ([live-film.md](live-film.md#notes-and-the-video-gate)). A single clip has no board: [quick-clip.md](quick-clip.md) gives the rule that replaces it.

```bash
python3 <skill-dir>/scripts/review.py ready   /abs/project.json                 # board, cast and sound checks current?
python3 <skill-dir>/scripts/review.py verdict /abs/project.json /abs/verdict.json
python3 <skill-dir>/scripts/review.py check   /abs/project.json cast  /abs/cast-verdict.json
python3 <skill-dir>/scripts/review.py check   /abs/project.json sound /abs/sound-verdict.json
python3 <skill-dir>/scripts/review.py approve /abs/project.json --user-words "<producer's exact words>"
python3 <skill-dir>/scripts/review.py gate    /abs/project.json --shots SH03 SH04
```

After the cast, sound and board checks pass, show the versioned board. Record the producer’s own words explicitly approving that version before running the shot gate. General praise, directions to continue and a request to defer the gate cannot replace that approval. Reuse a valid recorded approval. A change to cast or sound reopens its check. Timing, frames, submitted media and staging affect shot approval. A changed shared map reopens all shots.

## Begin with the producer

For a new story make one recommendation in everyday language. Ask at most three questions per round, one decision per question, with concrete choices. Settle audience, feeling, premise, format, constraints and success before promising a film. If direction is open, offer two or three treatments with trade-offs. Reuse decisions already supplied. Save the brief, separating the producer’s choices from proposals, including twists or endings. For a continuing project discuss only changed or open decisions.

Inventory existing people, places, voices and takes. Agree limits on cast, locations, shots and attempts. Count the planned beats against them. Identify difficult actions and suggest alternatives. Choose the visual treatment and sound to match that brief. Before creating or revising production media read [connected-production.md](connected-production.md). It defines the beat record. Check the cause, staging, viewpoint, reference, performance and edit in order. Repair the earliest failure and its dependents.

## Establish or resume a project

Before creating assets, identify a unique project ID, an absolute project root and its manifest. Reopen that manifest to continue. A new story gets a separate project. Revisions stay in the same project as new versions. Read [project-format.md](project-format.md) for the manifest contract.

Keep all inputs, actor cards, references, requests, operation records, takes, exports and feedback inside the root. Resolve paths from the root, also in background jobs. Return pending results to their originating project after a project switch. Cross-project reuse needs a local immutable import with source and content hash.

Record duration, aspect ratio, the delivery platform, shot-length limit, language, API endpoint, preview and actor-card resolutions, exclusions and review preferences as project settings. Prefer 720p-class frames for detail review. A small preview can test staging and timing. Record the endpoint and model per asset when image, voice and video jobs use separate machines. `settings.profile` picks the format. `drama` is the default, including projects without this field. `short` means vertical video up to 60 seconds. For `short`, read [creator-formats.md](creator-formats.md) and check the plan with `review.py beats`. If `~/.config/studio-video/preferences.md` exists, read it for the producer's standing choices. The older `~/.config/studio-film/preferences.md` still applies when the new file is absent. Newer instructions win. Resume from saved jobs and media instead of regenerating finished work.

### Share the project with the producer

The producer can open the same folder in the film editor and change the film while you work. Read [live-film.md](live-film.md) when you resume a project, or when `activity/` exists.

1. Run `live.py catch-up` when you resume, before each job, and before you say that you are done. It lists the producer's changes and open notes.
2. A shot that the producer touched is theirs. Add takes to it, but do not change its chosen take, words, length or place unless an open note asks for that.
3. Say what you do with `live.py doing`, and make takes with `live.py make` or the production runner. The editor shows both as they happen.
4. Answer each note with `live.py answer` when its work is done.

```bash
python3 <skill-dir>/scripts/live.py /abs/project.json catch-up
```

## Design before rendering

Before you write or revise any still prompt or video keyframe, invoke the installed `studio-image` skill. Use its main guide and the selected image backend's model notes before drafting the frame. In this checkout, read [its main guide](../../studio-image/SKILL.md). Use it to direct each frame's composition, viewpoint, depth, focus, light and visual treatment for the intended video mood. For film frames, follow its [film-still use case](../../studio-image/references/use-cases.md#games-and-film), [prompt craft](../../studio-image/references/prompt-craft.md), [shot design](../../studio-image/references/shot-design.md), [photography guidance](../../studio-image/references/photography-genres.md) and [cinematic styles](../../studio-image/references/style-library.md#cinematic-styles). For frame edits, read its [editing guidance](../../studio-image/references/editing.md). For animation or illustration, follow the matching image-skill route. `studio-video` directs story, staging, continuity, keyframe timing and motion. `studio-image` directs how each still looks and how to prompt or edit it. Keep the selected backend and project format. Treat a style result as evidence only for the model that made it. If the sibling link is unavailable, locate the installed skill named `studio-image` and invoke the installed skill by that name before making frames. Keep image-prompt rules in that skill instead of copying them here.

For recasts, long moving takes and H3 joins, read [the tested recast workflow](source-recast.md).

For a new or rejected visual treatment, establish the story and staging, then develop one complete scene within the agreed image budget, as in [production-design.md](production-design.md#establish-the-visual-treatment). Record the camera, depth, light sources, shadow detail, palette and materials. Inspect the actual image at full size and get the producer's choice before expanding that treatment into the board. An existing accepted treatment can be reused. Keep the actor master for identity; its neutral pose and studio lighting do not define the scene. Label a concept that has not yet matched the cast honestly.

Visual acceptance and continuity are separate judgments. A cast or board check, `review.py ready`, or a passing code test does not establish that the producer likes the pictures. A chosen look does not approve video. Explicit limits on generation or GPU use still apply to look tests and to API discovery that would start a model server.

The lead agent personally inspects every new native image, including rejects, and each selected crop at delivery scale before building on it. On resume, inspect the selected images used by the active work. Save observations as described in [maker inspection](board-review.md#maker-inspection). Contact sheets and delegated reviews do not replace this duty; it supplements the independent readiness checks.

1. Develop the story with [film-craft.md](film-craft.md): objective, obstacle, stakes, consequential response and ending, then a timed action-and-sound script. Write each performance beat with the eight fields and observable facial phases in [source direction](source-direction.md#direct-a-performance-beat-by-beat).
2. Stage it. Save the staging map and the world-time timeline. Send one silent motion guide from the approved scene to every clip that shares a setup, as [source direction](source-direction.md#test-positions-with-one-motion-reference) describes, and test 3 to 5 seconds before the full render. For travel, contact or changing physical state, use [physical-continuity.md](physical-continuity.md).
3. Give each shot a layout card derived from the map: camera, lens class, world time, what the background shows at that moment, the one thing that moves, the camera state (locked by default), how visible a mouth is (hidden, small or close) and the state the shot ends in. `review.py lint` names every card that lacks one of these. Use [visual-language.md](visual-language.md). Never derive an insert or reverse view from an isolated attractive image. Every character stays at their timeline position in every shot: draw each keyframe's layout from the map, as in [production-design.md](production-design.md), rather than placing people with words. Before generating adjacent frames, state [what each cut claims](connected-production.md#state-what-each-cut-claims) about place, direction and time.
4. Save a storyboard with actual frames, stable shot IDs, purposes, durations, action, sound, dialogue, pinned reference versions, layout cards and intended prompts. A shot list without frames is a plan, not a storyboard. In one location, derive every frame by image edit from one approved empty set plate; a fresh text prompt is a new place, as [limits.md](limits.md) records. Run the frame check on each frame as it lands, and retake a failed frame before you build on it. A requested action inside a shot is that shot's end state: start from the raw selected out-frame and use the action frame as the last keyframe, or name the action in the shot prompt. An action edited into the opening frame reads as done at the cut.
5. Lock the voice and key sounds, then cut a timed animatic: each frame held for its slot against that audio. Total duration and the longest shot must fit the settings. A changed line later reopens every shot that holds it. Run the sound check.
6. Run the blind board review. Repair failures and review again until it passes.
7. When `review.py ready` passes, present the board and the animatic to the producer, with the list of each line to play. Record the approval with `review.py approve`. A board that is not ready goes to the producer only as an explicit progress report that names its open failures. If the producer approves it after reading those failures, record the approval with `review.py approve --waive-review`. The waiver names the failed review and its fail count, and it covers only that review: a later review or a changed shot closes the gate again.

Choose direct generation, Layout to Render, composites or draft-to-final finishing with [production-design.md](production-design.md). Build a blockout first when the camera travels a named path, a wall or a person hides an action, three or more people share the frame, or a contact must land at a time. Read [blockout.md](blockout.md) for the proxy tiers, the scene file, the motion primitives and the prompt layers. Generate the silent motion guide from that scene with `scripts/layout.py guide`; pass `--clip` and `--time-offset` to select a sequence clip. For fixed-camera precision or hesitant motion starts, read [motion-control.md](motion-control.md).

## Cuts and continuity

- For new coverage, change angle or background deliberately. Preserve a fixed viewpoint when the recording style requires it.
- [Group compatible views](filming.md#longer-films) in one native multi-shot generation throughout the film.
  For a continuation from a settled pose, use the last good frame and trim the duplicate.
  If the actor drifts, return to the last credible appearance and [restore the original cast](character-continuity.md#recover-a-drifting-continuation).
  For a moving join with compatible timed keyframes, [overlap the recordings and guides](source-recast.md) and keep the shared interval once.
- Describe held frames, deliberate animation holds and generated motion accurately.
- Add exact lettering and time displays in post. Check for accidental generated text.

Use [join.py and the comparison controls](moving-edit.md) to rank cuts inside a known overlap, retain one continuous soundtrack and compare versions at the same frame. Always inspect the suggested join for identity, object shape, speech and motion.

## Prepare cast and sound

Pin a canonical actor master, the verified views the coverage needs, and wardrobe, hair and setting references. Keep identity separate from expression and scene lighting. Generate the actor's expression set once from the locked master, and reference the nearest approved expression in each shot. Freeze the costume for the film unless the story changes it, and give each actor one strong costume or graphic feature that reads when the face is small. Each character's selected version lists `angles_needed`, the angles the shots show that character from, and `reference_views` that cover them, plus a close-up of the hands and any accessory whose side matters. When the model will not turn a figure to a needed angle, mirror a view of the other side and correct the flipped accessory with a marked edit. Generated angles are candidates until compared with the master. Run the cast check before the first storyboard frame. Never use a tiled sheet as a single-person opening frame. Derive small generation references from high-resolution masters. A new card cannot repair existing footage.

For live-action wardrobe, make a single photographic fitting first. Show the approved face and the garment together in the actual scene pose and light. Inspect the face, folds and reflections before building the turnaround. A seated wool jacket compresses at the elbow and rolls at the lapel. A bias-cut satin dress gathers against the chair and catches broad highlights along the folds. Inspect the garment at the shot’s framing and compare the face with the actor master. If the producer selects the fabric alone, use a garment crop alongside the actor master. Carry the selected garment’s cut, seams, fastenings and material through every view.

Preserve original audio by default when recasting without a requested dialogue change. For exact new lines or translation, make each line with the studio-voice skill, and prefer [Drama-3](../../studio-voice/references/drama3-speech.md) unless the producer chooses another source. Design each speaker's voice first, from the locked portrait and the script, as [Design a voice for a character](../../studio-voice/SKILL.md#design-a-voice-for-a-character) describes. Get the producer's pick before any lip-synced clip. Mandarin is [Taiwanese Mandarin](../../studio-voice/SKILL.md#mandarin-is-taiwanese-mandarin) unless the producer names another accent, also for speech that the video model makes itself. Save the approved sample, exact transcript, per-line delivery direction and actual recording. Listen for dates, names and omissions before using it. Map visible, offscreen and device speech separately. Discover the selected mode’s track roles. Check both mouths and the actual returned line in a short pilot. For singing and visible dialogue see [motion-control.md](motion-control.md#prove-visible-singing-before-expansion).

## Generate and retain

Read [studio-api.md](studio-api.md) and discover current modes, shapes, frame counts and reference formats. For H3 prompt structure, reference labels and mode limits, read [the H3 prompt guide](h3-prompt-guide.md). Render one clip at a time. When the producer asks for a batch, group the jobs by loaded model, because switching is costly. Keep a warm model for consecutive compatible shots. If switching models needs headroom on an owned idle server, use `POST /api/v1/memory/release`. On a 64 GiB machine a resident image model leaves the next reference request without headroom. A continuation waits for the selected take and uses its rendered frame or frames as anchors.

Save exact requests before submission. Download partial and terminal media before server retention expires. Each take gets immutable media, request and provenance: backend, model, settings, seed, actual inputs and versions, audio, operation ID and enhanced prompt when available. Keep base64 out of the manifest and review page.

Agree a take budget for each generation with the producer. Count all its camera views as one request.
Keep the complete take when its internal cuts work. Check its duration, opening and ending against the animatic.
Resolve problems before the next dependent generation. Never stretch locked audio.

After approval, test a small proof of the hardest physical relationship and its join across a cut before you scale up. If an essential action fails, change staging, references or technique. "More cinematic" retries are not a recovery. Stop repeated deterministic retries. Never restart the user's server or change its app to recover rendering without authorization. Label crops, held frames, composites and animatics honestly.

## Review and revise

Rebuild the board when assets, versions, selections, blockers or exports change. After you assemble a cut, register it in `exports` first: the Edit tab plays the first export listed.

```bash
python3 <skill-dir>/scripts/review.py build /abs/project.json
```

Always use the shared `assets/review.html` template. Read [review-interface.md](review-interface.md) before you change the UI. Improve the shared template instead of making a bespoke page.

Before anyone watches a cut, run `scripts/edit_check.py 07-edit/edit.json --export <film> --text --expect-text <shots meant to show text>`. It fails a clip that does not cover its slot, black frames, a still run over a second, text the video model drew into the picture, overlapping subtitles, and an export of the wrong length, without audio or peaking above -1 dBTP. It measures each clip's last half second for the end-state hold. The text reader also reads round objects (a phone lens, a shirt button) and hands as text. Look at the frame. If it shows no drawn text, pass that reading with `--accept-text SHOT:TEXT`. Retake what it fails, then watch. Watch the assembled edit at normal speed with sound for story, performance and rhythm. Compare identity at similar face scale. Watch critical physical actions in full, and watch the moving interval around each cut. Muted playback diagnoses visible motion. Audio-only listening diagnoses source, perspective and timing. Record take, time range, observed defect and a result: pass for demo, revise, reject or unassessed. Never accept a known essential failure to finish. Fix the smallest affected set, and keep old takes and feedback.

Record producer feedback in their own words beside your reading of it. Paraphrase alone loses the evidence the next revision needs:

```bash
python3 <skill-dir>/scripts/review.py note /abs/project.json --user-words "<exact words>" --interpretation "<what you will change>"
python3 <skill-dir>/scripts/review.py feedback /abs/project.json /abs/feedback.json
python3 <skill-dir>/scripts/review.py plan /abs/project.json --changed ACTOR-LOOK
```

`feedback` imports browser drafts and rejects a different project, revision or base selection. `plan` previews dependency impact and submits no jobs.
