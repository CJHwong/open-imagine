# Remake a finished film with real people

Read this when the producer has a finished film, drawn or in 3D, and wants the same story with real-looking people and places.
It comes from one office film of eight minutes. The sound, the order and most computer pages stayed; the scenes were filmed again.
New actors in footage of real people are something else: [source recast](source-recast.md).

## The order of work

This order would have saved most of the repairs. In the film the first test came before the cast and the room, and the producer sent it back.

| Step | Do | Show the producer |
|---|---|---|
| 1. Parts | `remake.py mark` makes a page. The producer marks what to film again | The page |
| 2. Look | One close shot and one wide shot of three seconds each, with real light | Old and new side by side |
| 3. Cast | Portraits from the front and the back, [each photographed twice](one-room-example.md#the-cast-twice) | One sheet |
| 4. Room | Floor plan, one picture of each side, room photos, shot table: [one real room](one-room.md) | The plan and the sides, before any other shot |
| 5. Film | Shot after shot from the table, without sound | One part of the film with its cuts |
| 6. Pages | `screens.py` puts them on the monitors | |
| 7. Film again as a whole | `remake.py lay`, then `remake.py check` | The film |
| 8. Sound | Only now a new voice and a new score: `narrate.py` | A short test for each wish, then the whole |

```bash
tool() { uv run -q --no-project --python 3.12 --with numpy --with pillow python "<skill-dir>/scripts/$1" "${@:2}"; }
tool remake.py mark  old.mp4 mark/ --lines heard.json --ideas ideas.json      # open mark/index.html from the disk
tool screens.py find 06-shots/desk/v001/clip.mp4 work/desk.json --at 480,380 --at 950,380
tool screens.py put  06-shots/desk/v001/clip.mp4 work/desk.json work/desk-show.json 06-shots/desk/v001/pages.mp4 --size 1920x1080
tool remake.py lay   old.mp4 07-edit/parts.json work/part.mp4 --only 18 25   # one join, in seconds
tool remake.py lay   old.mp4 07-edit/parts.json 08-exports/new.mp4
tool remake.py check old.mp4 08-exports/new.mp4 07-edit/parts.json work/joins.jpg
```

`--help` of each tool shows its files. A tool never writes over its input, and a result gets its name only when it is whole.

## Agree what stays

1. **Let the producer mark the parts.** `remake.py mark` makes a local page with the film, your own suggestions, and a note for each part. It gives back one
   text to paste. The first test had followed the agent's own list, and the producer missed scenes in it.
2. **Full-screen pages stay original.** A video model cannot write a page. Film only what stands around the screen.
3. **The sound stays**, unless the producer says otherwise. Then film every take without sound (`"include_audio": false`).
4. Name the license of the video model before the first render.

## Settle the room before the first shot

The original shows one place from many sides, and often not the same way twice. Decide the layout once and check every shot against it:
[one real room](one-room.md). **"The layout follows the film" is not a decision.** Also a plan that is written before you see the film names one, marked as an assumption:
"the lead's desk stands in the middle and faces the windows. A face shot shows the back wall, a view from the chair shows the windows". A film that is remade has one more trap: the shots that stay, such as the view of the desk, already fix which way the desk faces.

## Real pages on filmed monitors

1. Film the monitors **plain white**, without text. The white light falls on the desk and the face, so the shot looks real.
2. `screens.py` puts the page there. With a locked camera one set of four corners is enough (`--locked`). With a moving camera it follows the white area. When a head
   covers a corner in the whole shot, give the corners by hand (`--corners`).
3. Use the brightness of the white screen as the mask. A head or a hand in front of it is darker, so it stays in front.
4. Match the white. The tool takes the colour of the filmed screen. Measure one patch of the screen on both sides of a cut: a fall of red from 202 to 181 showed as a jump.
5. **Into the screen without a cut:** the first keyframe is the desk, the last keyframe is an enlarged and cleaned crop of that same picture
   with the screen large. `"into": 0` then lets the page of screen 0 grow until it fills the picture, and the next shot is that page.
6. In a project of `film.py`, `film.py shoot project.json SHOT --own CLIP` takes the finished clip as a new take, so the cut can use it.
7. Captions that lie over a filmed part are gone with the old picture. Set them again.

## Joins

- **The camera is locked and something happens at the wrong speed:** cut inside the take. The lights faded out over a second. A cut from a bright frame to
  a dark one gave the switch.
- **Out of a screen is the way in, played backwards.** Put the pages on the move first, then turn the finished clip around with `ffmpeg -vf reverse`. One take gave both.
- **A still shot can run backwards too**, so that its last frame is the first frame of the camera move that follows. Then no cut shows between them.
  This holds only where nothing moves in one direction, such as a desk with people far away.
- **An empty room can run slower.** Half speed was invisible where nothing moves.
- Look at the two frames on both sides of every cut on one sheet: `remake.py check` draws it. It finds a wrong shot at once.

## Check the export

- `remake.py check` compares the number of frames, the sound as it is stored, and about 80 pictures that had to stay. One draft of this tool made every
  untouched picture paler, because the old film was stored in full range. Only this check showed it.
- Say that you saw still frames and not the film in motion.

A new narrator: [narration](../../studio-voice/references/narration.md). New music: [score a film](../../studio-music/references/underscore-and-loops.md#score-a-film-scene-by-scene).
