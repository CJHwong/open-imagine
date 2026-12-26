# Work on one film with the producer

The producer can open the project folder in the film editor while you work. You both change the same
files. The editor shows your progress as it happens, and it writes down what the producer does. This
page says where you look, what you write, and what you leave alone.

`<live>` below means `python3 <skill-dir>/scripts/live.py /abs/project.json`.

## The files between you

| File | Written by | Holds |
|---|---|---|
| `activity/editor.jsonl` | the editor only | what the producer did, and their notes to you |
| `activity/agent.jsonl` | `live.py` only | what you do, your answers, and how far you have read |
| `<output>.run/progress.json` | the job that makes the take | the state and step of one running job |
| `07-edit/edit.json` | both | the cut: which take plays, where, and how long |
| `project.json` | both | shots, words, cast, takes and reviews |

Never write `activity/editor.jsonl`. Never edit `project.json` by hand while the editor may be open:
use `review.py` or `live.py`, or `review.update()` in a script. They read the file again before each
save and carry `last_write` along, so neither side loses a change.

## Catch up

```bash
<live> catch-up          # what changed since you last looked, and the open notes
<live> catch-up --peek   # the same, without marking it as read
```

Run it at three moments:

1. When you start or resume work on the project.
2. Before each job. `make` and the production runner refuse a job for a shot the producer touched since your last catch-up.
3. Before you say that you are done.

The answer lists `notes` (open, each with an `id`), `changes`, and `producers_shots`. `changes` holds the newest change of each kind for each shot, and
`times` says how often it changed. The full record is in `activity/editor.jsonl`. Read the
notes first. A note names its shot and take. `film_second` and `clip_second` say which moment the producer
was looking at, so open that frame before you decide what the note means. The words win over the
time: a note about the end of a shot can carry second 0.

## A touched shot belongs to the producer

Once the producer trims, moves, rewrites, reviews or picks a take of a shot, that shot is theirs.

- You may add takes to it.
- You do not change which take the film plays, its words, its length or its place.
- An open note on the shot is a request. Do what it asks, and only that. "One more take" asks for a
  take, so leave the one in the film. An empty shot has none, so put the take there. Only "use it" or "put it in" asks you to change the film.

`<live> use SH02 v003` puts a take in the film. It refuses a shot of the producer unless
`--answers <note-id>` names an open note that asks for it.

A shot with `added_by: "editor"` was written by the producer in the editor. It needs no layout card or
storyboard frame, and the board checks leave it out. Its words in `purpose` are the producer's.

`production_plan.positions` says where everyone is when a shot starts. Before a take of any shot,
the producer's own shots too, check that the prompt says who stands on which side of a door, a table
or a window, where the camera stands, and that this agrees with the shots before and after it. If
the words leave it open, take it from those shots, put it in the prompt, and say so in your answer.
With two or more figures, or people on both sides of a door, make the opening frame first and look at it.

## Show what you do

```bash
<live> doing "Checking the light in the orchard" --on SH02
<live> make work/slower.json --answers k3f9a2
<live> follow <operation-id> --out 06-shots/SH02/v003/clip.mp4 --on SH02
<live> done "The slower take is ready"
```

- `doing` is one plain sentence about work that takes a while: a frame, a sound check, reading the notes.
  Write what the producer would recognise, not a command name. `done` closes it.
- `make` sends one job and reports its steps into the folder. The take appears in the editor at once,
  with its progress, and fills in when the file lands.
- `follow` does the same for an operation that you already sent.
- The production runner reports in the same way, with no extra step.

### One more take, from start to end

```bash
<live> catch-up
<live> again SH02 v001 --out work/SH02-slower.json   # the job of v001, aimed at the next take folder
# change request.prompt and notes in that file; keep what the producer did not mention
<live> make work/SH02-slower.json --answers k3f9a2 --server http://127.0.0.1:8765
```

`again` reads takes of the editor and of agents. The file it writes looks like this:

```json
{
  "name": "SH02 v002, again from v001",
  "shot": "SH02",
  "out": "06-shots/SH02/v002/clip.mp4",
  "notes": "He turns more slowly. All else as in v001.",
  "request": {"kind": "video", "backend": "minimax_h3_flash", "mode": "generate", "seed": 7,
              "width": 1280, "height": 704, "frame_rate": 24, "num_frames": 107, "prompt": "..."},
  "references": [
    {"kind": "keyframe", "frame_index": 0, "strength": 1, "path": "05-board/SH02/v001/frame.png"},
    {"kind": "picture", "path": "02-cast/MINA/v001/portrait.png"}],
  "audio": {"role": "drive", "path": "06-shots/SH02/v001/clip.mp4.run/line.wav"}
}
```

Leave `audio` out of a shot without a spoken line. `--server` can stay out when `settings.api_base`
names the server; the editor writes it with its first job. Without either, ask the producer which server to use.
[The API page](studio-api.md) has every field.

A take with `render_status: "planned"` and no media is a job that somebody stopped. Leave it alone.

## Answer a note

Look at the take first, at full size, and beside the take it follows:

- the change that the note asks for, and at which second it happens
- the face, hands, clothes and props, and anything that left the picture
- the camera move, and the sound level
- the last frame of the shot before it and the first frame of the shot after it

```bash
<live> answer k3f9a2 "He is slower now, and his face stays still." --take v003
```

Say what changed in words the producer can check by watching. Write "shot 2", not `SH02`: the producer
sees numbers, not IDs. If you did not do it, say why. The
answer appears under the note. An answered note no longer allows a job or a change.

## Notes and the video gate

A note on a shot is the producer's own request for that shot. It allows one new take of that shot
without a new board approval, and it does not touch the approval of the film. It covers no other shot.
Limits the producer set for attempts still hold.

A take marked as approved in the editor is one good take. It does not approve the storyboard. For the
storyboard you still need the producer's own words, recorded with `review.py approve`.

## What the cut holds

`07-edit/edit.json` holds `shots`, `titles`, `sounds` and `subtitles`. The editor plays and exports
these fields. Keep fields that you do not know. Times are seconds; `start` and `end` are film time.

| Where | Field | Meaning |
|---|---|---|
| shot | `join: {"kind": "dissolve", "seconds": 0.5}` | how it comes in: `dissolve` out of the shot before it, or `black`. No field means a cut. |
| shot | `fade_out: 1` | its last second goes to black |
| shot | `framing: {"zoom": 1, "end_zoom": 1.08, "x": 0, "y": 0}` | a slow push in, 1 to 2. `x` and `y` are -1 to 1 and choose the part to keep. |
| shot | `look: {"light": 0.1, "contrast": 0, "colour": 0, "warmth": -0.1}` | -1 to 1, 0 is plain. Use it to match neighbours, not to rescue a wrong take. |
| shot, sound, spoken line | `gain` | volume as a factor: 1 is as recorded, 0.5 is 6 dB quieter, 0 is off. The editor shows it in dB. |
| sound | `fade_in`, `fade_out` | seconds |
| sound | `dips: true` | gets quieter while a recorded line is spoken, and returns after it |
| subtitle | `{"text": "Good morning.", "start": 2, "end": 3.5}` | drawn into the export, in its own lane |

In `project.json`, `shot.start_picture` is the picture the clip begins on. The editor shows it until
the shot is filmed, so a film can be watched as stills first. `settings.film_size` is `{"width": 1280, "height": 704}`.
