# One clip

A clip is one shot of a few seconds. Do not create a project, a storyboard or a board.

## Direct the clip

When the producer has specified enough, ask no questions and proceed. Otherwise ask at most two questions that change what the viewer will see or hear, and give a recommendation with each. A routine request for one clip needs no separate “go”. Keep the reply short. Leave out project setup, take budgets and technical options unless they matter to the decision.

- **Action and viewpoint.** What the person or object does, and where the camera stands. One action reads better than three.
- **Shape and length.** Keep the requested shape and duration. If undecided, recommend vertical 9:16 for a phone or horizontal 16:9 for a film insert, subject to the backend’s supported sizes.

Carry every other choice as a proposal and start. Do not ask the producer to choose model names, frame counts or sampler settings.

## A clip with a path

For camera travel, a pass behind a person or revealing a hidden hand, propose [a blockout](blockout.md) before shot design. Animate the camera and stand-ins at the action’s scale. Inspect the opening, contact or maximum occlusion, and recovery. Use the silent rehearsal for motion. For live action, make a photographic opening frame that matches the layout before pinning it to frame zero. A raw proxy pinned there can carry its appearance through the shot. Keep this a single clip within the same attempt limit.

## Discover before you write

Read `GET /api/v1/videos/backends/{id}`. Use its modes, shapes, frame grid, reference format and audio support. Do not invent a field. Keep frames on the backend's grid, and use its frame rate.

## Build the request

- **Prompt.** Subject, one action, camera and sound in two or three sentences. Describe how the action changes over the clip.
- **Acting.** If the clip turns on a feeling, write each timed beat with the eight fields in [source direction](source-direction.md#direct-a-performance-beat-by-beat). Give each facial movement a start, peak and release in plain words. In a close shot, name pore-level skin detail. Propose a 3 to 5 second test of the turn before the full render.
- **Reference.** Use a picture for [who the actor is](character-continuity.md) when the mode supports it. A frame at `frame_index: 0` fixes the opening composition. Pin it only when the actual pose, clothes and setting belong there. A later index guides a later moment. A video keyframe is `{"name", "image", "frame_index", "strength"}`; `image` takes the PNG bytes as base64. A motion clip on a compatible H3 mode uses `kind: video` and `data`. For multiple inputs see [source recasting](source-recast.md). A still-image job uses `png_base64`.
- **Audio.** When recasting, keep the original track unless a change was requested. For exact new speech, prefer an auditioned Drama-3 recording. When supplied, send `{"name", "data"}` with the actual bytes. Check the selected mode’s audio contract. For H3, choose `role: "drive"` for timed speech if supported, or `role: "reference"` for timbre. Check raw audio and mouth movement separately. Read [the audio route](motion-control.md#the-audio-route-that-passed-2026-11-04) before you promise sync, and watch the clip.
- **Seed.** A null seed draws one. Record the seed you sent, or the clip cannot be repeated.

Read [studio-api.md](studio-api.md) for the current request fields and [motion-control.md](motion-control.md) for camera and motion wording.

## Run and keep

Submit one operation with `kind: "video"` and wait for `succeeded`. Download before retention expires: a public result lasts about ten minutes, and a restart clears it.

Save the clip as a descriptive `.mp4` in `~/open-imagine-productions/<slug>-<YYYY-MM-DD>/`, unless the user names another folder. One clip needs no stage folders. Write `clip.json` beside it with the exact request, seed, backend and model, operation ID, enhanced prompt, references and what you inspected. Keep base64 out of the file.

## Inspect the actual clip

Watch it at normal speed with sound.

- The requested action happens, and it happens once.
- The camera does what you asked: fixed, or one move held steady.
- No drawn text unless the clip needs it. When a voice track is present, the model sometimes draws the words into the picture. Take frames from the clip with `ffmpeg` and look at them. `edit_check.py` gives the same reading for a one-clip edit manifest.
- When speech is visible, watch the mouth. A moving mouth is not proof of sync.
- Compare a returning face to the original portrait at the first clear view, during the turn and at the finish. Check the requested action and the new look separately.

Retake only for an observed defect, within three takes. A different seed is not a repair for a staging fault.

## Stop at one clip

When the request grows to two shots, a story or a recurring character, stop and switch to a scene or a production. A clip does not become a film by adding takes.
