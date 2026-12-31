# One prompt for each video generation

A shot is the view between cuts. A generation can contain several shots. Resolve the
[format choice](../SKILL.md#ask-how-to-film-it) once per production. Count one request for each take,
including any retake. A request for one uninterrupted shot always has one camera path and zero cuts.

## Prepare every generation

1. **Check what fits.** Read the active server's `GET /api/v1/videos/backends/{id}` and check the
   selected mode, dimensions, fps, frame grid, duration, media combinations and reference budget.
   Validate the planned request with `POST /api/v1/videos/plan`. If the chosen format cannot fit,
   offer a shorter scene or several generations before submitting. Do not silently change the scope.
2. **Stage once.** Draw the top view with entrances, props, cast, sightlines and camera positions.
   Rehearse the action once on a single clock. Each camera starts at the world time of its cut.
   Trim adjoining views at the same frame and join them into one silent guide at output fps.
   Watch across the cuts for repeated actions, skipped handoffs and reversed screen direction.
3. **Make the look independently.** Use the studio-image skill for original stills. For live action,
   start from the cast portraits, real materials, light sources and a written description of the view.
   Keep the floor plan and 3D renders out of the still model's image inputs. Check against them afterward.
   One exception: a room whose layout has to hold through many shots. There an edit gets a real-looking picture for the look and
   the 3D frame for the places, as in [one real room](one-room.md#prepare-the-room-in-this-order).
   Make the opening before the action. For the ending, use the actor portrait and the new photographic
   setting as needed, changing the viewpoint and pose to show the intended final beat. Inspect both at
   full size for believable cloth, skin, wear, contact shadows, gaze and placement. Repair the still
   before spending a video take. For animation use the same process in the requested visual style.
   **In a room that is held by a photo for each view, the photo wins over the rest of this list.** A still view needs its photo as
   the first keyframe. A camera move needs the first and the last keyframe. A face needs the portrait and the photo of the wall behind.
   Leave out the guide, the map and the ending frame there, and film each view alone, because several views in one take moved desks and windows.
4. **Prepare motion separately.** [Simplify the rehearsal](blockout.md#prepare-the-camera-guide).
   Preserve timing and enlarge the grayscale copy back to the source size. Increase detail if hands,
   contact or small objects disappear. Map each figure by position and action. Keep the color originals.
5. **Assemble the references.** On compatible H3 generation modes, pin the opening at frame 0 and the
   intended ending at `num_frames - 1`. Send one portrait per visible actor, the top view as a separate
   picture labeled for layout only, and the single movement guide as a silent video. Confirm actual
   reference order and labels for this backend. A two-person scene normally has six inputs.
   For other modes, preserve required source media and respect their contracts. Omit an inapplicable
   reference, such as a portrait in an empty landscape or a fixed ending for an open-ended action.
   Use the plan for review if diagram input is unsupported. Never replace a required original with a proxy.
   **Compare the actual inputs side by side in shot order.** Match each recurring prop's shape, scale,
   position and holder. Check the setting and light behind each actor. Allow changes the story explains.
   If the dish changes shape in close-up, rebuild that view from the wider still.
   If a portrait risks introducing a studio backdrop, use a matching view of the actor in the scene.
   Resolve conflicts before submitting. Ask if two required originals disagree.
6. **Write one prompt.** Follow the [H3 prompt guide](h3-prompt-guide.md#several-shots-in-one-generation).
   Define identities, lighting, room, screen sides and initial prop state once. Give each view its own
   camera, framing, action and gaze, and each readable face [its small movements](source-direction.md#direct-a-face-that-says-nothing). Use one soundscape and stable speaker labels. Describe what must be
   true at the end. For a single shot omit all cut instructions.

For example, the action section of a 124-frame scene at 24 fps can read as follows.

> [Shot 1] From the street, push slowly toward the shop. Bo stands in the doorway on the right,
> looking up at the rain. Lin stays behind the bench on the left, working with her head down.
>
> [Shot 2] At 00:02.500, the camera cuts to a steady medium close-up of Lin behind the same bench.
> She looks up toward Bo offscreen right and smiles once.

Use the [generation queue](studio-api.md#generation-queue) for ready work, including independent stills.
For [one clip](quick-clip.md), send one video operation with the whole prompt and references.
Do not start a production just because the camera cuts.

## Longer films

Prefer native multi-shot generation in every part of the film. Write the action first.
Group as many consecutive, coherent views as the model can handle in one prompt.
Time the internal camera cuts from the start of that prompt. Keep one world clock for the action.
Never schedule a separate request for each angle or every few seconds.

For each proposed boundary between generations, name the reason.

1. **Story.** Break at a meaningful transition, such as a time jump to another location.
   Carry over the cast and prop state. Establish the new location with its own opening frame.
2. **Model limit.** Check the whole group's duration and references against the selected mode.
   Round the total frame count up to the next supported value. Trim any unused tail after generation.
   If the group exceeds a limit, split at the last clean beat that fits. Keep a handoff together.
   For example, five seconds across several views needs 120 frames at 24 frames per second.
   On the H3 grid of 17k + 5, request 124 frames for the group.
3. **Incompatible controls.** Isolate only the part that needs its own mode, such as a dedicated lip-sync performance.
   Resume native multi-shot generation immediately afterward.

Honor explicit continuous takes. If one cannot fit, explain the limit before changing the requested format.
Agree the budget and respect the [production review](board-production.md).

For a new multi-shot generation in a project, plan **one project shot ID** for the whole take before
review. Record the camera views and intended offsets inside its staging notes and show them all in the
review media. Prepare a single [runner job](studio-api.md#owned-production-runner) with that ID as
`shot`, its full request and references, and a fresh `06-shots/<ID>/vNNN/clip.mp4` path. Check both
existing version records and folders for a free number. On a producer's server use
`python3 <skill-dir>/scripts/live.py project.json make work/job.json`. Ordinary `film.py shoot`
submits each plan entry separately. It does not group cameras or attach the floor plan automatically.
Never borrow approval from the first shot of an existing sequence or merge separately reviewed entries
without renewed review.

## Check the result

Watch every complete take and each assembled export at normal speed with sound. Check performance,
timing and whether the action reads without the prompt. Check each readable face alone: a blank face and an overdone one are both faults. Compare faces, fabric, lighting, screen direction and props
on both sides of each cut. Compare fixed landmarks to the guide for camera travel. Locate the actual cut
frame by frame. A requested timestamp can land early or late. Save measured in/out frames, keep the
original, correct the edit if needed and verify the export against the agreed timing and any locked audio.
Keep one continuous clip in the edit when no internal trim is needed. Before the next generation,
record the accepted last frame and who holds what, where everyone stands and where they look. Start
the next scene from that state, reusing the cast and setting and checking the join in motion.

Record what you reviewed, the time of any defect and the verdict for each version.
Reject an unexplained change of prop or setting. Never carry that take into the next generation.
Fix the conflicting input or staging before a permitted retake. Keep rejected versions separate.
If you can only inspect samples or measure audio, state exactly what you checked and what remains
unassessed. Share a draft for playback review. Leave acceptance pending until someone watches and listens.
