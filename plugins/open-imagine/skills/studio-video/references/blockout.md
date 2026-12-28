# Blockout: space and motion before generation

Read this when a shot needs a named camera path, occlusion, or blocking by more than one person. A blockout is a flat-shaded 3D preview of the set and the people in it. It shows who stands where, what hides what, and when the camera arrives. Use it to check the geometry of independently made keyframes and prepare a motion reference for the video model.

## Prepare the camera guide

Use this for an original camera move as well as a recast. First decide what the reference must carry.

1. **Appearance.** Establish the face, clothing, materials and light from the brief, portraits or approved photographs.
   For live action, inspect the shot-aligned color keyframe on its own at full size. Look for cloth folding at the
   elbows, surface grain and wear, and shadows where objects touch. If the set already looks plastic, repair the
   still before filming. Keep the camera height, framing, pose and sightlines aligned with the rehearsal.
2. **Motion.** Keep the full rehearsal for review. When a rehearsal already exists, use its timing throughout.
   If the duration or frame rate is unknown, read it from the file or refer to the original beats in a plan.
   Do not invent a new frame count or retime the action to fit an example. For camera travel, make a silent grayscale copy, shrink each
   frame to 32 × 18 and enlarge it back. Preserve the original frame count, frame rate, aspect ratio and cuts.
   For a 640 × 352 guide, run the following command with a fresh output path.

   ```sh
   ffmpeg -n -i rehearsal.mp4 -an \
     -vf 'format=gray,scale=32:18:flags=area,scale=640:352:flags=bilinear,format=yuv420p' \
     -c:v libx264 -crf 12 motion.mp4
   ```

   Substitute the source dimensions for 640 × 352. For portrait footage start at 18 × 32.
3. **Check the copy.** Compare the opening, camera turns, contact, maximum occlusion, recovery and end with the
   rehearsal. At a handoff, check the object itself in the giver's fingers, at contact and in the receiver's hand.
   If the object, a small actor or the edge of a moving object disappears, increase the intermediate
   resolution until it reads, up to the full guide if needed. Preserve the original when the task needs its color,
   texture or exact source pixels. Keep any required original audio separately.
4. **Submit the checked version.** Identify figures by position and movement in a grayscale guide. Attach the
   color keyframe and portraits separately. For `film.py shoot`, prepare the chosen copy at
   `work/stage/<SHOT>/guide.mp4` before review, keeping the original under a separate name. A new `film.py stage`
   writes a fresh guide, so repeat the check after restaging. Renew approval if reviewed media changes.

In one H3 Flash test on CUDA, the opening push-in enlarged background details by 11.4% with the full guide
and 11.9% with the simplified copy. Both takes cut two frames early and looked similar in fabric and surface
detail. Check the actual cut and compare camera travel against fixed landmarks. Simplifying a guide alone
may leave the look unchanged.

## What it buys

- A route, an occlusion or a contact that words describe badly.
- A preview you can change before you spend a generation.
- One timeline for several shots, so the positions agree across the cuts.

A blockout does not guarantee a match. It moves uncertainty out of the model and into a file you can inspect and fix.

## Decide whether to build one

Build a blockout when any of these holds:

- The camera travels a named path.
- One person or a wall hides an action.
- Three or more people share the frame.
- A contact, a throw or a catch must happen at a time.
- Several shots must keep one geography.

For a simple locked shot, use a lightweight plan and rehearsal. Keep the guide out of the request if it would freeze a face or hide the action. A moving camera or changing occlusion needs a timed rehearsal. See [filming.md](filming.md) and [quick-clip.md](quick-clip.md).

## Choose the scene route before the geometry

1. **A fixed scene asset.** Generate the set plate first, then build the rough space around that image. The reverse order needs a second look image that matches the blockout exactly, and that image is another generation.
2. **No fixed asset.** Describe the space in words. Name each stair, each door, and what sits behind each door. The blockout gives a usable plan. It is not a reconstruction of a real building.

Build white walls so the silhouettes read. Model only what changes occlusion or a route: door frames, stairs, columns, counters. Leave surface texture out. Detail here costs prompt constraints later and adds nothing at this stage.

That holds for a motion guide beside a separate look image. When the 3D frame itself becomes the photo, as in `film.py photo`, dress what a wide shot sees: a plain set comes back as a doll's house. See [stage.md](stage.md#the-set).

## Choose the proxy tier

| Tier | Proxy | Use for | Limit |
|---|---|---|---|
| 1 | Capsule or snowman | Standing, waiting, a walk from A to B | No knees, hands or seated pose |
| 2 | Figure with visible limbs | A kneeling, reaching, sitting or turning pose | One pose per world time |
| 3 | Rigged figure with continuous motion | Throws, catches, fights, exact contacts | Needs a rig and keys, so use a 3D program |

The tool names the tiers `capsule` or `geometry`, `figure`, and `rigged`. It also draws a `vehicle` box. A legacy proxy value that is not one of the new names still loads as a figure, as it did before.

More detail in the blockout buys precision and demands more prompt constraints. Less detail gives the model room. The reference's stiff motion can still leak into the take, so leave normal movement to the model and build the special pose. Read [motion-control.md](motion-control.md) for the prompt side.

## Stage it on one timeline

- Save one scene file. It holds the room, the props, the characters, the cameras and the world times.
- Keep camera IDs such as `CAM1` distinct from cast IDs such as `C1`.
- Give a moving camera timed keys: start, each turn, end. The tool moves position and aim between the keys.
- Give a moving actor timed keys: start, each turn, end, facing and pose.
- Keep one timeline for the whole scene. Two clips from one scene export from the same timeline, so the positions agree.

## Rehearse in Three.js

Use an editable Three.js scene for a camera move or interacting actors. The existing layout tool below also works for simple paths. Keep set geometry rigid. Put each actor on a separate transform, attach the head and limbs to it, and animate the intended gesture independently of camera position, aim and lens. A still proxy cannot test a moving hand. A fixed-camera test can still need an actor rehearsal.

Sample by integer frame, with time equal to frame index divided by fps. Use the same pose function for the overhead view and the taking camera. Show IDs and the camera path on the overhead map only. Check start, contact, maximum occlusion, reappearance and end before rendering. For an offline viewer bundle the library locally, include its license, and make the frame function deterministic. Capture each camera frame in order in a browser with WebGL 2, encode a silent MP4 at the target rate, and verify the decoded length. Screen recording can skip frames. Save the editable scene, clean guide, overhead plan and camera timings beside the project. Send a clean guide as movement reference, keeping the approved color frame and actor portraits separate. Send the same guide to every clip that shares that setup, so placement and timing agree across cuts.

## Check the preview

Ask for the start, middle and end frames before the full move.

- A face is hidden? Name the time and ask for a camera change only.
- The face is too small? Name the target shot size.
- A figure walks through a wall? Fix the blockout, not the prompt.
- The camera jumps backwards at a cut? Compare the real out-frame and in-frame.

Never ask for "more cinematic". Name the shot size, the start, what the camera passes, and the end.

## Build it with the tool

`scripts/layout.py` reads the scene file and `project.json`. It writes:

- `map.png`: the top-down plan with cameras, actors and routes.
- `<shot>/layout.png`: the clean first frame from that shot's camera. This file goes to the image model.
- `<shot>/layout-card.png`: the same frame with a label and a legend, for a person.
- `<shot>/layout-people.png`: a mask of the proxies. Use it to compare a look frame with the layout.
- `<shot>/layout.json`: the projected box of each object and the camera state.
- With a camera path or an actor path: start, middle and end previews, a GIF, and with `--video` an MP4.
- `guide`: a deterministic frame grid, a silent MP4, start, middle, end, contact and maximum-occlusion frames, a camera preview, a staging map, optional masks and `guide.json`.

```bash
python3 <skill-dir>/scripts/layout.py build /abs/project.json --out-dir 05-board/staging/v001 --gif --update-manifest
python3 <skill-dir>/scripts/layout.py plate /abs/project.json --shot SH01 --out /abs/05-board/staging/v001/plate.png
python3 <skill-dir>/scripts/layout.py shot  /abs/project.json --shot SH01 --out /abs/05-board/staging/v001/SH01/layout.png
python3 <skill-dir>/scripts/layout.py map   /abs/project.json --out /abs/05-board/staging/v001/map.png
python3 <skill-dir>/scripts/layout.py guide /abs/project.json --shot SH01 --out-dir /abs/SH01/guide --masks
python3 <skill-dir>/scripts/layout.py guide /abs/project.json --shot SH01 --out-dir /abs/SH01/guide --clip SH02
```

`guide` samples one frame at `index / fps`, with an exclusive end. `guide.json` records the exact frame count, fps, size, duration and ids. `--clip` selects a `scene.sequence.clips[]` entry; its camera, world time, duration, fps and offset fill any value you do not pass. `--time-offset` overrides the clip offset. The overhead map and camera preview describe the shot; the MP4 is silent by design.

The start keyframe is the shot's opening state, not the end state of an action that begins later. A requested action is not placed at frame 0 unless it is already underway. Use `contacts` to write an inspection frame at each named time; `keyframes/contact-<label>.png` is the frame nearest that time, and `guide.json` records its local `time`, `world_time` and `frame`. A contact outside the guide's `0` to `duration` window is refused, and two labels that reduce to the same file name get distinct file names.

`--frames N` sets the guide to exactly N frames, so its length becomes `N / fps`. Set the shot duration to `N / fps` to match a backend frame grid. A shorter guide does not show action after its own end, so check the action time against it. The MP4 from `build --video` uses the same `index / fps` grid and clears old frames; its `--frames` must fit the shot duration.

`plate` writes the empty set from one shot's camera. Generate the set image from that frame. If the session has no shell, write the scene file and the camera keys as a plan, and say you will draw the frames when the tools are available. The tool needs a shell; the method does not.

`--update-manifest` writes `staging.scene`, `staging.map`, `staging.cameras`, `staging.timeline` and each shot's `staging.layout`. The layout bytes join the shot approval hash, so a redrawn layout reopens that shot.

The frame count for `--video` must match the video backend's frame grid. Read the backend before you render the driving clip. The MP4 samples one frame at `index / fps`, so a `--frames` value also sets its length in seconds.

## The scene file

Coordinates are metres. X runs right, Z runs forward, Y runs up. `facing` is degrees, where 0 faces +Z and 90 faces +X. `fov` is the vertical field of view in degrees.

```json
{
  "room": {
    "floor": [[0, 0], [4.2, 0], [4.2, 3.4], [0, 3.4]],
    "walls": [
      {"id": "W1", "from": [0, 0], "to": [4.2, 0], "height": 2.6,
       "openings": [{"from": 1.8, "to": 2.7, "bottom": 0, "top": 2.1}]}
    ],
    "props": [
      {"id": "COUNTER", "box": [0.9, 1.7, 1.8, 0.6], "height": 0.92, "color": "#c9c2b6", "yaw": 0}
    ]
  },
  "characters": {
    "MAYA":  {"color": "#c8443c", "height": 1.68, "proxy": "figure"},
    "CLERK": {"color": "#3d6fbf", "height": 1.76, "proxy": "capsule"}
  },
  "timeline": {
    "T1": {
      "state": "The parcel is still on the counter",
      "actors": [
        {"id": "MAYA",  "x": 2.6, "z": 1.1, "facing": 180, "pose": "stand"},
        {"id": "CLERK", "x": 2.2, "z": 2.2, "facing": 0,   "pose": "stand"}
      ]
    }
  },
  "cameras": {
    "C1": {"position": [3.9, 1.55, 0.45], "aim": [1.1, 1.15, 1.9], "fov": 48, "label": "wide from the door"}
  }
}
```

A timeline state may list `props`, the prop ids that exist at that world time. Omit the list to show every prop. Use the list for a prop that arrives, leaves or changes: the parcel is absent before the courier brings it.

A prop is a box at `[x, z, width, depth]`, with `height` from its `base` (default 0) and an optional `yaw` in degrees. A wall takes `from`, `to`, `height`, `thickness` and `openings`. An opening takes `from`, `to`, `bottom` and `top`, measured along the wall and up from the floor.

A camera path takes timed keys in seconds from the shot's first frame. It may also move the aim.

```json
{"position": [3.9, 1.55, 0.45], "aim": [1.1, 1.15, 1.9], "fov": 48,
 "path": [
   {"t": 0.0, "position": [3.9, 1.55, 0.45], "aim": [1.1, 1.15, 1.9]},
   {"t": 2.5, "position": [2.8, 1.5, 1.2],   "aim": [1.4, 1.2, 2.2]},
   {"t": 5.0, "position": [1.9, 1.45, 1.9],  "aim": [2.4, 1.15, 2.4]}
 ]}
```

An actor path takes the same keys, plus `facing` and `pose`. The pose switches at the nearer key. Blending is not interpolated.

```json
{"id": "MAYA", "x": 2.6, "z": 1.1, "facing": 180, "pose": "walk",
 "path": [
   {"t": 0.0, "x": 2.6, "z": 1.1, "facing": 180, "pose": "walk"},
   {"t": 3.0, "x": 1.4, "z": 2.4, "facing": 200, "pose": "walk"}
 ]}
```

The tool ships these poses: `stand`, `walk`, `run`, `jump`, `land`, `sit`, `kneel`, `reach`, `point`. Add or override a joint with `joints` on the actor, or write a complete named pose under `poses`. A named pose needs every joint that the figure draws: head, neck, hip, both shoulders, elbows and wrists, both hips, knees and ankles. A joint is `[x, y, z]` in the character's frame, scaled by `height`, with Y up and Z forward.

## Primitives and one sequence

A camera or actor can use `primitives` instead of a timed `path`. Primitives take precedence over a path and apply in list order. Each primitive has `start` and `end` in seconds (or `t: [start, end]`), an optional `ease` (`linear`, `ease_in`, `ease_out`, `ease_in_out`, `hold`), and its own fields.

Camera moves:

- `fixed`.
- `pan` or `tilt` with `degrees`.
- `dolly` with `distance`, positive toward the aim.
- `truck` with `distance`.
- `pedestal` with `height`.
- `crane` with `height` and optional `arc` and `center`.
- `orbit` or `arc` with `degrees` and optional `center`.
- `tracking` with `target`, and optional `from` and `offset`.
- `push_in` with `distance` and optional `zoom`; `pull_back` with `distance`.
- `handheld` with `amplitude`, `frequency` and `seed`.
- `combined` with `moves`, a nested camera move list.

The tool keeps a lens at least 0.05 m from its aim, so a full push-in cannot create a zero-length view direction. Tracking follows the actor only inside its window and holds the end state. Handheld shakes only inside its window.

Actor moves: `walk`, `run`, `crossing`, `passing`, `drive`, `turn`, `stop`, `sit`, `stand`, `kneel`, `reach`, `point`, `grasp`, `release`, `push`, `pull`, `throw`, `catch`, `jump`, `land`, `rig`, `occlude`, `reveal`. A move reads `from`, `to`, `distance`, `object`, `height`, `pose` or `degrees` as its type needs. `grasp`, `release` and `throw` also accept a single `at` time. `rig` blends two named poses with `from`, `to` and its window.

Prop moves: `move`, `scroll`, `throw`, `jump`, `turn`, `occlude`, `reveal`. A prop can also take a timed `path` with `x`, `z`, `base` and `yaw` keys; `x` and `z` are required.

A held prop follows the actor's hand when the actor sets `held` to the prop id. It keeps its own `yaw`, so set the yaw for the pose you want.

### Timing and composition

- A primitive changes nothing before its `start`. A walk later in the list does not put the actor into a walk pose in the opening frame, and a later `push` or `pull` does not attach its object early.
- A primitive after its `end` keeps its end state. Add a later `stop`, `stand`, `sit` or `kneel` to return.
- Moves apply in list order at the current time. A later move does not reset an earlier one before its own start. Two jumps, or two `rig` blends, run one after the other instead of cancelling.
- An action that finishes early holds its end state. It does not have to reach the final frame. Use `contacts` to name the frame where the action lands.
- A `reveal` does not hide anything before its start. Set `visible: false` on the actor or prop to start hidden; its `reveal` shows it from that move's start.
- A released or thrown prop with no `path` and no `primitives` stays where the hand let it go. Give the prop its own `move`, `throw` or `path` to show a fall or an arc.
- A timeline state must not repeat an actor id. Two people need two character ids, which may share one colour.

```json
"cameras": {
  "C1": {"position": [3.9, 1.55, 0.45], "aim": [1.1, 1.15, 1.9], "fov": 48,
         "primitives": [
           {"type": "push_in", "start": 0.0, "end": 4.0, "distance": 1.2, "ease": "ease_in_out"},
           {"type": "handheld", "start": 0.0, "end": 4.0, "seed": "SH01", "amplitude": 0.015}
         ]}
}
```

`sequence` puts clips on one world timeline. `start` is the clip's position. `offset` delays the sampled animation inside the guide and can express overlaps. `audio_offset` is the audio's world start. `audio_offset(clip_start, audio_start, fps)` in `layout.py` returns the audio time at the clip's first frame and its frame index, so a clip that starts later than its audio begins that far into the sound. The helpers also compute overlap and the final duration.

```json
"sequence": {
  "fps": 24,
  "duration": 10.0,
  "audio_offset": 0.0,
  "clips": [
    {"id": "SH01", "start": 0.0, "duration": 5.0, "camera": "C1", "world_time": "T1", "offset": 0.0},
    {"id": "SH02", "start": 4.5, "duration": 5.0, "camera": "C2", "world_time": "T2", "offset": 0.5}
  ]
}
```

A clip must name an existing camera and world time, and its id must be unique. A repeated prop id, a prop path key without `x` or `z`, an unknown primitive type and an unknown easing are scene errors. An unknown proxy is not an error; it loads as a figure for older scene files.

## Prompt the shot from the blockout

Write four layers, in this order.

1. **State the blockout's role and remove its materials.** "The flat figures are proxies. Replace them with the two named people. Keep the camera move, the room and the timing. Do not keep the flat colours." Without this line, clay or flat colour can survive into the take.
2. **Bind the assets.** "A is the woman in the grey coat, Image 1. B is the man in the dark jacket, Image 2. The white counter is the counter in Image 3." Keep the same names and the same positions in every shot. Do not re-describe the room for each camera.
3. **Add what the blockout does not show.** Give the posture and the force: "His arms bend naturally; the gun and forearm take the recoil together." A concrete noun the training data knows, such as "a courier" or "a zombie", carries implied motion. Add the visible action anyway.
4. **At the timecode, write what the current frame shows.** Name who faces whom, the gaze target, the contact and the change. A path the blockout already shows needs one short clause. Do not restate the whole room at each second. Do not quote dialogue. Describe the delivery and let the soundtrack carry the words.

Read [visual-language.md](visual-language.md) and [motion-control.md](motion-control.md) for the constraints around these layers. A blockout does not relax them.

## What it cannot prove

- Identity, skin, cloth or light quality.
- The final performance. The video model still chooses the motion between the keys.
- Lip sync.
- Whether the producer likes the picture.

Watch the generated clip against the driving layout, then in the assembled cut. A clean blockout is not a clean take.
