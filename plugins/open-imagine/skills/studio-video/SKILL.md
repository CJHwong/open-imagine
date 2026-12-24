---
name: studio-video
description: Create and review video with Open Imagine. Use for consistent characters across shots, phone stories, CCTV, stop motion, multilingual animation, H3 Flash, Drama-3 dialogue, exact translated speech, speaker assignment, dubbing, lip sync, a changing background, Three.js camera rehearsals and short tests, including plan-only requests. Make one clip, a short scene in one location, a music video from performance cutaways, or a storyboard and animatic, and run a full production when the work needs it. When a shot's camera travels a named path or the frame must hide and reveal a hand, propose a blockout before the shot design. Invoke the studio-image skill for every still frame and video keyframe. Invoke the studio-voice skill for every spoken line. Use for REAV source analysis, Foyege-style scene direction, recasts, clips, scenes, shorts, storyboards, animatics and music videos; also 短片, 分鏡, 配音, 對嘴, 故事板, 動畫, 音樂錄影帶.
---

# Studio Video

For exact speech or a line assigned to the wrong actor, read [the dialogue and camera tests](references/source-recast.md). Check the words in a saved recording first. A voice sample steers timbre. On a compatible mode, use the verified recording as a timed drive. Test the difficult words with both faces visible. Listen to the returned words and watch the speaker and silent listener separately. Replacing audio alone cannot repair the wrong mouth.

For any acted scene, and for a REAV or Foyege-style source request, read [source verification and scene direction](references/source-direction.md) before drafting. Resolve a disputed cut by stepping through adjacent frames and playing the same interval at normal speed. Record the timecode and the evidence in the verified shot list. For a plan without footage, leave the result open. Label prompt examples as reconstructions unless the creator published the wording. Carry the same cast IDs through the portraits, overhead map and timed directions. Include the map’s role and illustrative timings for entrance, overlap and reveal in a moving example. Write each acting beat with the eight fields, and send one silent motion guide to every clip that shares a setup so position, camera path and timing come from one source.

For a recurring face, a change of hair or headwear, or drift after an extension, read [character continuity](references/character-continuity.md). Separate the actor’s identity, the intended change and the timed pose. Check the moving reveal against the original cast.

For a background that changes shape, read [the short motion tests](references/source-recast.md). Keep the actor, the step and the suspect edge visible through the failure. Rehearse actor motion and camera motion independently, then together. Compare the generated edges and spacing with the rigid guide frame by frame. Losing sight of the edge leaves the test inconclusive. One good short take cannot identify what caused the original defect.

Keep `clip.json` beside a standalone clip and `project.json` at the root of a production. A production uses the numbered [folder contract](references/project-format.md#folder-contract): one version folder per take, scripts and logs in `work/`, deliverables alone in `08-exports/`. In a project made under the contract, run `review.py tree` before you show a board and before delivery. Use model guides for prompting and the discovered API for executable settings.

Use Python 3.11 or later with Pillow for media tools (the project’s `uv run python` works). Generation needs a reachable Studio server. Use `ffmpeg`/`ffprobe` for the checks. The owned runner also needs the Studio checkout: pass `--repo` or set `STUDIO_REPO`.

## Choose the model

Default to H3 Flash for most generations. Use MiniMax H3, the base model, for the highest quality.
Use LTX-2.5 only for what it alone does. LTX-2.3 is hidden. Read `GET /api/v1/videos/backends/{id}` before you rely on a row below.

| Job | Model | Why |
|---|---|---|
| Most clips: actors from pictures, a motion guide, sound in one pass, and lip sync to a locked voice track (send it as `audio` with `"role": "drive"`) | H3 Flash (`minimax_h3_flash`) | 6 steps. Takes 9 pictures, 3 clips, 3 sounds. On an M5 Pro 512x288 with 73 frames took 59 s; on a Spark 1280x704 with 124 frames took 262 s. |
| Highest quality: a hero or final take, a take Flash cannot hold, the Remake LoRA, or Fast mode | MiniMax H3 (`minimax_h3`) | The 33B base. Slower: 1024x576 with 124 frames took 700 s on an M5 Pro. |
| Only an LTX LoRA ([Layout to Render, pixel upscale](references/production-design.md)) | LTX-2.5 (`ltx_2_5`) | Not for lip sync: in a [9-clip comparison](references/motion-control.md#lip-sync-comparison-2026-12-20) its mouth did not follow the track, and H3 Flash did. Length is no reason either: H3 takes 345 frames (14.4 s), LTX-2.5 361 (15 s). |
| One continuous shot on the previous engine | LTX-2.3 (`ltx_2_3`) | Mac only, generate only. Use it only when asked. |

Read [the H3 prompt guide](references/h3-prompt-guide.md) for H3 and Flash, and
[motion control](references/motion-control.md) for the LTX-2.5 audio route. Measure the time of
the first take; these rows are single runs.

## Choose the path

- **One clip or an independent experiment.** Follow [quick-clip.md](references/quick-clip.md). Use the supplied duration, format and action. Recommend a camera and sound in plain language. Make a clear request without asking again. If Studio is unavailable, or your tools cannot reach it, give a concrete shot plan and state what remains unrendered. Do not hand the render to a helper agent. Skip the production steps below. For a named camera path, passing a person, or a hidden hand, propose a [blockout](references/blockout.md) first. Build that timed 3D preview yourself before designing the shot.
- **Unproven technique.** Test the shortest interval that shows setup, difficult action and recovery. Keep the actor and obstacle visible. Respect the producer’s budget and scope. For an authorized uninterrupted series, share each result as it finishes and keep independent jobs moving in sequence. Stop dependent work if its premise fails. A pilot never expands into a film automatically.
- **One shot of an existing production.** Use its board. If asked to defer the gate, say explicitly that you will not submit the shot. Praise or a general go-ahead cannot approve a board. Explain what is missing even if project files are unavailable. After the checks pass, show the current version, record the producer’s own approval of that version and run the shot gate before submission.
- **Short scene.** For two to five shots in one place, build one approved empty set plate and derive each frame from it. Use the production process below.
- **Music video.** Cut performance fragments and inserts to the song. Continuous geography is optional. For a storyboard or animatic, deliver the board with stills and timing without rendering video.
- **Product demo.** For a launch film, a feature tour or a README animation that shows a real page, follow [product-demo.md](references/product-demo.md). Ask where the film will be shown and check the license of each model before the first render. Some licenses forbid the display of results in some countries.
- **Full production or revision.** Read [limits.md](references/limits.md) for a new production. For a revision, reopen the manifest and repair the smallest affected set. Research and skill work alone start no production.

## Match the recording to the request

A phone story, security feed and animated short need different direction. Establish who holds the camera, what can move and where the sound comes from. For realistic footage, separate the motion guide from a matching photographic opening frame. Read [capture styles](references/capture-styles.md) for phone, CCTV, animation or regional settings. Ground the place in observed details and the requested language. Do not assume that a country determines an accent, personality or visual style.

## Three rules for a production

1. **One staging map.** Before storyboard frames, save one top-down map of positions, reachable props and camera setups, plus a world-time timeline. Every shot cites a camera and a world time from it. Draw the map and each shot’s projected layout with `scripts/layout.py` or an editable Three.js scene, as [blockout.md](references/blockout.md) shows.
2. **Blind reviewers decide readiness.** The maker never grades its own work. Fresh subagents run the cast check, the blind board review and the sound check in [board-review.md](references/board-review.md), and their verdicts are recorded. A board reaches the producer only when `review.py ready` passes. A reviewer reads frames and cannot see the contradiction between two places, so the maker still inspects every image and every join.
3. **Video waits for the producer's recorded approval.** In a production, run `review.py gate` before every video submission, tests and low-resolution demos included. If it exits non-zero, do not submit. A single clip has no board: [quick-clip.md](references/quick-clip.md) gives the rule that replaces it.

```bash
python3 <skill-dir>/scripts/review.py ready   /abs/project.json                 # board, cast and sound checks current?
python3 <skill-dir>/scripts/review.py verdict /abs/project.json /abs/verdict.json
python3 <skill-dir>/scripts/review.py check   /abs/project.json cast  /abs/cast-verdict.json
python3 <skill-dir>/scripts/review.py check   /abs/project.json sound /abs/sound-verdict.json
python3 <skill-dir>/scripts/review.py approve /abs/project.json --user-words "<producer's exact words>"
python3 <skill-dir>/scripts/review.py gate    /abs/project.json --shots SH03 SH04
```

After the cast, sound and board checks pass, show the versioned board. Record the producer’s own words explicitly approving that version before running the shot gate. General praise, directions to continue and a request to defer the gate cannot replace that approval. Reuse a valid recorded approval. A change to cast or sound reopens its check. Timing, frames, submitted media and staging affect shot approval. A changed shared map reopens all shots.

## Agree the brief before a pipeline

One clip runs at once. State the assumptions you made in one line beside the result. Anything
more (a scene, a film, a music video, several takes) starts with a brief on one screen, and nothing renders until the producer answers it:

1. What gets made, and where it is used.
2. The model for each job, and why it fits.
3. How many generations, and the rough GPU time.
4. What must stay exact: a face, a line of dialogue, a product, a timing.
5. Up to three questions, one decision each, with concrete choices.
6. The first step: one short or small take to judge before the rest. Never offer the whole set first.

Save the brief and the producer's exact answer in `00-brief/`. Plan cheap first: a short or small draft,
a pick, then the full render. Change one thing per new take, so two takes compare. An answer to
the brief approves the brief only; later gates still apply.

## Begin with the producer

For a new story make one recommendation in everyday language. Ask at most three questions per round, one decision per question, with concrete choices. Settle audience, feeling, premise, format, constraints and success before promising a film. If direction is open, offer two or three treatments with trade-offs. Reuse decisions already supplied. Save the brief, separating the producer’s choices from proposals, including twists or endings. For a continuing project discuss only changed or open decisions.

Inventory existing people, places, voices and takes. Agree limits on cast, locations, shots and attempts. Count the planned beats against them. Identify difficult actions and suggest alternatives. Choose the visual treatment and sound to match that brief. Before creating or revising production media read [connected-production.md](references/connected-production.md). It defines the beat record. Check the cause, staging, viewpoint, reference, performance and edit in order. Repair the earliest failure and its dependents.

## Establish or resume a project

Before creating assets, identify a unique project ID, an absolute project root and its manifest. Reopen that manifest to continue. A new story gets a separate project. Revisions stay in the same project as new versions. Read [project-format.md](references/project-format.md) for the manifest contract.

Keep all inputs, actor cards, references, requests, operation records, takes, exports and feedback inside the root. Resolve paths from the root, also in background jobs. Return pending results to their originating project after a project switch. Cross-project reuse needs a local immutable import with source and content hash.

Record duration, aspect ratio, the delivery platform, shot-length limit, language, API endpoint, preview and actor-card resolutions, exclusions and review preferences as project settings. Prefer 720p-class frames for detail review. A small preview can test staging and timing. Record the endpoint and model per asset when image, voice and video jobs use separate machines. `settings.profile` picks the format. `drama` is the default, including projects without this field. `short` means vertical video up to 60 seconds. For `short`, read [creator-formats.md](references/creator-formats.md) and check the plan with `review.py beats`. If `~/.config/studio-video/preferences.md` exists, read it for the producer's standing choices. The older `~/.config/studio-film/preferences.md` still applies when the new file is absent. Newer instructions win. Resume from saved jobs and media instead of regenerating finished work.

## Design before rendering

Before you write or revise any still prompt or video keyframe, invoke the installed `studio-image` skill. Use its main guide and the selected image backend's model notes before drafting the frame. In this checkout, read [its main guide](../studio-image/SKILL.md). Use it to direct each frame's composition, viewpoint, depth, focus, light and visual treatment for the intended video mood. For film frames, follow its [film-still use case](../studio-image/references/use-cases.md#games-and-film), [prompt craft](../studio-image/references/prompt-craft.md), [shot design](../studio-image/references/shot-design.md), [photography guidance](../studio-image/references/photography-genres.md) and [cinematic styles](../studio-image/references/style-library.md#cinematic-styles). For frame edits, read its [editing guidance](../studio-image/references/editing.md). For animation or illustration, follow the matching image-skill route. `studio-video` directs story, staging, continuity, keyframe timing and motion. `studio-image` directs how each still looks and how to prompt or edit it. Keep the selected backend and project format. Treat a style result as evidence only for the model that made it. If the sibling link is unavailable, locate the installed skill named `studio-image` and invoke the installed skill by that name before making frames. Keep image-prompt rules in that skill instead of copying them here.

For recasts, long moving takes and H3 joins, read [the tested recast workflow](references/source-recast.md).

For a new or rejected visual treatment, establish the story and staging, then develop one complete scene within the agreed image budget, as in [production-design.md](references/production-design.md#establish-the-visual-treatment). Record the camera, depth, light sources, shadow detail, palette and materials. Inspect the actual image at full size and get the producer's choice before expanding that treatment into the board. An existing accepted treatment can be reused. Keep the actor master for identity; its neutral pose and studio lighting do not define the scene. Label a concept that has not yet matched the cast honestly.

Visual acceptance and continuity are separate judgments. A cast or board check, `review.py ready`, or a passing code test does not establish that the producer likes the pictures. A chosen look does not approve video. Explicit limits on generation or GPU use still apply to look tests and to API discovery that would start a model server.

The lead agent personally inspects every new native image, including rejects, and each selected crop at delivery scale before building on it. On resume, inspect the selected images used by the active work. Save observations as described in [maker inspection](references/board-review.md#maker-inspection). Contact sheets and delegated reviews do not replace this duty; it supplements the independent readiness checks.

1. Develop the story with [film-craft.md](references/film-craft.md): objective, obstacle, stakes, consequential response and ending, then a timed action-and-sound script. Write each performance beat with the eight fields and observable facial phases in [source direction](references/source-direction.md#direct-a-performance-beat-by-beat).
2. Stage it. Save the staging map and the world-time timeline. Send one silent motion guide from the approved scene to every clip that shares a setup, as [source direction](references/source-direction.md#test-positions-with-one-motion-reference) describes, and test 3 to 5 seconds before the full render. For travel, contact or changing physical state, use [physical-continuity.md](references/physical-continuity.md).
3. Give each shot a layout card derived from the map: camera, lens class, world time, what the background shows at that moment, the one thing that moves, the camera state (locked by default), how visible a mouth is (hidden, small or close) and the state the shot ends in. `review.py lint` names every card that lacks one of these. Use [visual-language.md](references/visual-language.md). Never derive an insert or reverse view from an isolated attractive image. Every character stays at their timeline position in every shot: draw each keyframe's layout from the map, as in [production-design.md](references/production-design.md), rather than placing people with words. Before generating adjacent frames, state [what each cut claims](references/connected-production.md#state-what-each-cut-claims) about place, direction and time.
4. Save a storyboard with actual frames, stable shot IDs, purposes, durations, action, sound, dialogue, pinned reference versions, layout cards and intended prompts. A shot list without frames is a plan, not a storyboard. In one location, derive every frame by image edit from one approved empty set plate; a fresh text prompt is a new place, as [limits.md](references/limits.md) records. Run the frame check on each frame as it lands, and retake a failed frame before you build on it. A requested action inside a shot is that shot's end state: start from the raw selected out-frame and use the action frame as the last keyframe, or name the action in the shot prompt. An action edited into the opening frame reads as done at the cut.
5. Lock the voice and key sounds, then cut a timed animatic: each frame held for its slot against that audio. Total duration and the longest shot must fit the settings. A changed line later reopens every shot that holds it. Run the sound check.
6. Run the blind board review. Repair failures and review again until it passes.
7. When `review.py ready` passes, present the board and the animatic to the producer, with the list of each line to play. Record the approval with `review.py approve`. A board that is not ready goes to the producer only as an explicit progress report that names its open failures. If the producer approves it after reading those failures, record the approval with `review.py approve --waive-review`. The waiver names the failed review and its fail count, and it covers only that review: a later review or a changed shot closes the gate again.

Choose direct generation, Layout to Render, composites or draft-to-final finishing with [production-design.md](references/production-design.md). Build a blockout first when the camera travels a named path, a wall or a person hides an action, three or more people share the frame, or a contact must land at a time. Read [blockout.md](references/blockout.md) for the proxy tiers, the scene file, the motion primitives and the prompt layers. Generate the silent motion guide from that scene with `scripts/layout.py guide`; pass `--clip` and `--time-offset` to select a sequence clip. For fixed-camera precision or hesitant motion starts, read [motion-control.md](references/motion-control.md).

## Cuts and continuity

- For new coverage, change angle or background deliberately. Preserve a fixed viewpoint when the recording style requires it.
- Prefer one generation per continuous action. For a continuation from a settled pose, use the last good frame and trim the duplicate. If the actor has drifted, go back to the last credible appearance and [restore the original cast](references/character-continuity.md#recover-a-drifting-continuation). For a moving join with compatible timed keyframes, [overlap the recordings and guides](references/source-recast.md) and keep the shared interval once.
- Describe held frames, deliberate animation holds and generated motion accurately.
- Add exact lettering and time displays in post. Check for accidental generated text.

Use [join.py and the comparison controls](references/moving-edit.md) to rank cuts inside a known overlap, retain one continuous soundtrack and compare versions at the same frame. Always inspect the suggested join for identity, object shape, speech and motion.

## Prepare cast and sound

Pin a canonical actor master, the verified views the coverage needs, and wardrobe, hair and setting references. Keep identity separate from expression and scene lighting. Generate the actor's expression set once from the locked master, and reference the nearest approved expression in each shot. Freeze the costume for the film unless the story changes it, and give each actor one strong costume or graphic feature that reads when the face is small. Each character's selected version lists `angles_needed`, the angles the shots show that character from, and `reference_views` that cover them, plus a close-up of the hands and any accessory whose side matters. When the model will not turn a figure to a needed angle, mirror a view of the other side and correct the flipped accessory with a marked edit. Generated angles are candidates until compared with the master. Run the cast check before the first storyboard frame. Never use a tiled sheet as a single-person opening frame. Derive small generation references from high-resolution masters. A new card cannot repair existing footage.

For live-action wardrobe, make a single photographic fitting first. Show the approved face and the garment together in the actual scene pose and light. Inspect the face, folds and reflections before building the turnaround. A seated wool jacket compresses at the elbow and rolls at the lapel. A bias-cut satin dress gathers against the chair and catches broad highlights along the folds. Inspect the garment at the shot’s framing and compare the face with the actor master. If the producer selects the fabric alone, use a garment crop alongside the actor master. Carry the selected garment’s cut, seams, fastenings and material through every view.

Preserve original audio by default when recasting without a requested dialogue change. For exact new lines or translation, make each line with the studio-voice skill, and prefer [Drama-3](../studio-voice/references/drama3-speech.md) unless the producer chooses another source. Save the approved sample, exact transcript, per-line delivery direction and actual recording. Listen for dates, names and omissions before using it. Map visible, offscreen and device speech separately. Discover the selected mode’s track roles. Check both mouths and the actual returned line in a short pilot. For singing and visible dialogue see [motion-control.md](references/motion-control.md#prove-visible-singing-before-expansion).

## Generate and retain

Read [studio-api.md](references/studio-api.md) and discover current modes, shapes, frame counts and reference formats. For H3 prompt structure, reference labels and mode limits, read [the H3 prompt guide](references/h3-prompt-guide.md). Render one clip at a time. When the producer asks for a batch, group the jobs by loaded model, because switching is costly. Keep a warm model for consecutive compatible shots. If switching models needs headroom on an owned idle server, use `POST /api/v1/memory/release`. On a 64 GiB machine a resident image model leaves the next reference request without headroom. A continuation waits for the selected take and uses its rendered frame or frames as anchors.

Save exact requests before submission. Download partial and terminal media before server retention expires. Each take gets immutable media, request and provenance: backend, model, settings, seed, actual inputs and versions, audio, operation ID and enhanced prompt when available. Keep base64 out of the manifest and review page.

Expect a low yield. Practitioners keep a few seconds from each clip and a small share of all clips. Agree a take budget per shot with the producer, generate within it, and select across takes. Drop each selected take into its animatic slot and check duration, opening action and ending action before you make the next dependent shot. Trim inside the slot; never stretch the locked audio.

After approval, test a small proof of the hardest physical relationship and its join across a cut before you scale up. If an essential action fails, change staging, references or technique. "More cinematic" retries are not a recovery. Stop repeated deterministic retries. Never restart the user's server or change its app to recover rendering without authorization. Label crops, held frames, composites and animatics honestly.

## Review and revise

Rebuild the board when assets, versions, selections, blockers or exports change. After you assemble a cut, register it in `exports` first: the Edit tab plays the first export listed.

```bash
python3 <skill-dir>/scripts/review.py build /abs/project.json
```

Always use the shared `assets/review.html` template. Read [review-interface.md](references/review-interface.md) before you change the UI. Improve the shared template instead of making a bespoke page.

Before anyone watches a cut, run `scripts/edit_check.py 07-edit/edit.json --export <film> --text --expect-text <shots meant to show text>`. It fails a clip that does not cover its slot, black frames, a still run over a second, text the video model drew into the picture, overlapping subtitles, and an export of the wrong length, without audio or peaking above -1 dBTP. It measures each clip's last half second for the end-state hold. The text reader also reads round objects (a phone lens, a shirt button) and hands as text. Look at the frame. If it shows no drawn text, pass that reading with `--accept-text SHOT:TEXT`. Retake what it fails, then watch. Watch the assembled edit at normal speed with sound for story, performance and rhythm. Compare identity at similar face scale. Watch critical physical actions in full, and watch the moving interval around each cut. Muted playback diagnoses visible motion. Audio-only listening diagnoses source, perspective and timing. Record take, time range, observed defect and a result: pass for demo, revise, reject or unassessed. Never accept a known essential failure to finish. Fix the smallest affected set, and keep old takes and feedback.

Record producer feedback in their own words beside your reading of it. Paraphrase alone loses the evidence the next revision needs:

```bash
python3 <skill-dir>/scripts/review.py note /abs/project.json --user-words "<exact words>" --interpretation "<what you will change>"
python3 <skill-dir>/scripts/review.py feedback /abs/project.json /abs/feedback.json
python3 <skill-dir>/scripts/review.py plan /abs/project.json --changed ACTOR-LOOK
```

`feedback` imports browser drafts and rejects a different project, revision or base selection. `plan` previews dependency impact and submits no jobs.

## Deliver

Give direct review and playable file links. Distinguish a plan, board, motion test and assembled edit. Say what you measured, heard, inspected and left unassessed. Keep each final with its request and provenance. Read [delivery](references/delivery.md) for audio, captions and file checks. Publishing is a separate action.
