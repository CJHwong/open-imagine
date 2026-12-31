# The plan of a film, and the cut list

`film.py start` writes an example of the plan and of the scene. Change the example, because most keys below are in it. An example of the cut list is in
[assets/example-film/cut.json](../assets/example-film/cut.json).

| File | What it holds | Who reads it |
|---|---|---|
| `00-brief/plan.json` | Who, where, which sounds, which shots | every step of `film.py` |
| `work/stage/<scene>.py` | The 3D scene and its cameras: [stage.md](stage.md) | `film.py stage` |
| `07-edit/cut.json` | Which take, from which second, how long, with which sound | `film.py cut` |

## plan.json

**Top:** `format` (16:9, 9:16, 1:1: the stage, the photos and the takes all have this shape), `medium` ("A real photograph", or a drawing style), `look` (film, lens, grain; one sentence for the whole film).

**cast:** one entry per person, animal, robot or product.

- `is` (a Taiwanese woman of 63), `them` (her, him, it), `hair`, `wears` (what is on the head: glasses, headphones), `top`, `apron`, `bottom`, `shoes`.
  Name a colour for each garment, or the colour of the 3D figure leaks into the film. An animal, a robot or a product has `looks` instead: its shape, colours and marks.
- `back`: how it looks from behind, for a robot, a product or a coat with a print. Without it the front is told for a camera that stands behind it, and the photo gets a second front.
- `likeness`: what a photo must keep (the face, the grey curls, the round glasses and the age).
- `marks`: what makes this face no other face (a small scar in the left eyebrow). Only the portrait uses it.
- `same_as`: the same person in other clothes or at another age, as an entry of its own: `"MEI YOUNG": {"same_as": "MEI", "is": "a Taiwanese woman of 25", "hair": "long black hair"}`. What you leave
  out comes from the first entry, and the portrait starts from the first portrait. The clothes of one entry never change during the film.
  **For another age write the age as a number in both entries.** The tool then asks for the skin of that age and leaves the `marks` of the first one behind. Without that a woman of 72 stayed 72 with
  darker hair. With it she was a young woman, an old man was a boy with the same mole, and a man of 27 had the same face at 70.
- `own_photo`: the producer's own picture of a real product, a pet or a person, as a path in the production folder. It becomes the portrait, and no model draws
  it again. Take one from the front, in even light, with nothing in front of it. For a real person ask for a yes to the film first.
- `portrait_prompt` replaces the words of the portrait, for a lead that is no person: a car, a bottle.
- Different people need different ages, hair, and one strong colour each, so a viewer knows them from behind.

**places:** `is` (what it is) and `light`. Give a camera its own place when it sees less, or another side of it. The words build what they name: a camera that looks straight at a shop, in the place "a street at
night", got half a shop and half a street. "The glass front of a tiny noodle shop, seen from the pavement" gave the whole shop. The same goes for `light`: inside the shop write "one warm lamp over the counter"
and leave the blue light of the street out.

- `wear`: what the years did to it: "loose black cables hang along the wall, the tiles are chipped, rust runs down from the screws". The picture model leaves a 3D set as clean as it was
  built, whatever the photo words say. With `wear` a last step ages every photo of that place, wide or close, and keeps everybody and everything where they are. In seven close shots the faces stayed
  the same, also at half the height of the frame, and plain tiles became a real old shop. **It is the largest step from "3D set" to "film", so write it for every place that is not brand new.**
  Name 6 to 10 things that people leave behind: chipped corners, cables, a wall fan, a calendar with curled paper, stained cloths, bottles with labels. Name things, not new colours: "faded
  stripes" turned a red awning grey. The tool names a place without `wear`. For a new place write `"wear": ""`.
  A result with rough skin and dirty walls has [a seed that was used before](../../studio-image/references/editing.md#never-reuse-a-seed-of-the-picture).
  A thing it adds stands in another place in each shot. What a viewer would miss, such as a large fan, belongs on the 3D stage.
- **A camera that sees only a part of the place needs a `wear` of its own**, in the shot. Words about a floor or a pipe outside the frame make the picture step back until they are in it: that happened
  in 2 of 17 photos, and the same two kept their camera with words about their own frame. The tool measures the camera after each small step. It leaves a step out that moved it, and says so.

**scenes:** one per 3D scene file, with the same name: `place` and `sound` (what one hears there).

**sounds:** the name is the key.

| Entry | Makes |
|---|---|
| `{"say": "...", "how": "a woman of 63, warm, low, Taiwanese Mandarin"}` | A voice from its description. Make one sample of 6 to 12 seconds per speaker |
| `{"say": "拿去用，不用還。", "how": "lightly", "like": "LIN-VOICE"}` | A line in the voice of that sample |
| `{"music": "...", "seconds": 40, "bpm": 96, "keyscale": "G major", "timesignature": "3"}` | A score. Add `lyrics` for a song. `"first": 2` starts its bars one beat later |
| `{"ambience": "steady rain on a window", "seconds": 40}` | One even bed for a whole scene: the sound of a small clip. It is no take and needs no yes. The tool says when a bed comes in waves (a sea: one every 6 s, 16 dB apart) |
| `{"signal": "D5 A5"}` | The voice of somebody without words: a robot, a lift, a doorbell. Notes with a space between them, `-` is a pause. This computer makes it in a second |

**shots:** in the order of the film. For a single view the name is the name of the camera in the scene file.
For a [multi-shot generation](filming.md#longer-films), use one entry for the full duration and one take
owner. Keep its camera schedule alongside the plan. Render each camera's guide separately and join the
planned intervals for the job. An entry per camera would submit separate generations with `film.py shoot`.

- `scene`, `seconds` (its length in the film; the take is at least half a second longer, `clip_seconds` asks for more), `why` (what the viewer understands now that they did not before). The video model reads
  `why` too, so write one plain sentence and no notes to yourself.
- `photo`: the first frame, in words. Only what this camera sees at that moment. Say what each hand holds. Say how many strangers there are, each with a colour: "exactly five people: one in blue, one in red ...".
  Without a number a sixth one came, in black. `{LIN}` stands for who she is; in an insert it also brings
  her hair and her clothes above the waist, so they stay the same.
- `action`: what happens after it, with `{LIN}` for names. One action, its weight, and how the face changes: [one or two small changes with a time](source-direction.md#direct-a-face-that-says-nothing), also for somebody who only reads or listens. Write what happens, never what must not happen: the video model
  has no negative prompt, and "does not look at the camera" still names a look at the camera. Times help for two beats in one shot: "From 0.0 to 1.2 seconds she listens. From 1.2 to 2.6
  seconds her mouth slowly opens into a smile."
- `say`: `{"who": "LIN", "line": "...", "how": "...", "voice": "L1", "at": 0.5}`. The mouth then follows the recording. Chinese, Japanese, Korean and English are known by
  their letters; name any other `language`. Somebody who speaks from outside the picture needs a `voice`: no mouth moves, and the cut plays the recording.
- `place`, `light`, `wear`: only when this shot differs from its scene. `"wear": ""` ages nothing here.
- `sound`: the exact noise of this action, because the take makes its own sound and the cut plays it: "coins fall into a metal slot, one by one, then a click". **Write it for every shot where the viewer
  should hear something, before you film it.** The cut lifts only the sounds that stand here. Words that you add after the take lift its hiss.
- **An insert** has `"stage": false`, its own `photo` and `camera`: hands, a button, food, an animal close up. `"who": []` means nobody; with a name in it, the photo and the
  take get the portrait. Inserts hide every join, need no 3D and work at the first try. Plan one for each scene.
- `"guide": false` films without the 3D clip, when the clip makes a close face stiff or cannot show the change: toes that curl, a light that changes its colour.
- `"portraits": false` films without the portraits. With `"guide": false` too, the take goes on from the photo alone. That kept a still robot, seen from behind before the sea, exactly as it was.
  A thing (`looks`) that shows only its back all the time goes without its portrait by itself: with it, the white back of a robot became its black front in 4 frames.
- `photo_from`: the pictures an unstaged photo starts from: names of shots, names of people, or the path of a picture. The words of `photo` call them Image 1, Image 2 and so on.
  A photo from another shot keeps the room, the light and the person: the same chair, one evening later.

**Read the prompts before the GPU does:** `film.py words project.json` prints the photo prompt and the film prompt of every shot, as the models get them.
Look for a name that belongs to nobody in the frame, a thing the camera does not see, and a sentence that can mean two things.

**What the producer changed in the film editor stays.** A changed line or length wins over the plan, and `film.py` names it. Write it into the plan too, because the next photo
and the next take read the plan.

## cut.json

`film.py cut` writes a first list from the plan. After that the list is yours, and the film editor shows every change.

```json
{"clip_gain": "auto",
 "shots": [
   {"shot": "A1", "take": "v002", "from": 0.3, "seconds": 2.6},
   {"shot": "A2", "from": 0.4, "beats": 3, "bpm": 96},
   {"shot": "A4", "from": 0.2, "seconds": 3.4, "gain": 0.5, "subtitle": "Take it. Keep it.", "join": {"kind": "dissolve", "seconds": 0.5}},
   {"black": 1.8, "title": {"text": "The Umbrella", "at": 0.2, "seconds": 1.4}}],
 "sounds": [
   {"sound": "RAIN", "at": 0, "until": "A5+0.6", "gain": "auto", "fade_out": 1},
   {"sound": "MUSIC", "at": "A2-0.5", "gain": "auto", "dips": true}]}
```

- `from` is the second of the take where the shot begins. The best part of a take is seldom its start.
- When a shot needs more seconds than its take has, its last picture stands still, and `film.py cut` says so. Start earlier, make it shorter, or give it a `speed` under 1.
- `beats` makes a shot as long as so many beats of the first score in the list. The tool knows its real tempo: 97.8 where the plan asked for 96, which is half a second after half a minute.
  `bpm` sets another tempo from that shot on.
- **Start the music on a cut and on a bar**: `{"sound": "MUSIC", "at": "A2", "from": 1.68}`, where 1.68 is the start of bar 1 on its picture. Then every length in beats ends on a beat.
- `at` and `until` name a shot with an offset, so a new length moves the sound with it. `dips` lowers a sound while somebody speaks. That counts the lines of the shots and every entry with `"speech": true`:
  a voice from off screen that you place like a sound. The first list has that mark on every sound with `say`.
- **Let the tool set the levels.** The video model makes one meow at -12 dB and the next tap at -50. In two films a click, a coin, three taps of a shoe and the pouring broth were in the takes, and nobody could
  hear them. With `"clip_gain": "auto"` the tool measures each take. A sound that the shot asks for in `sound` comes up to where an effect usually sits, and a line in the mouth sits above it.
  The rest of a take stays as low as ambience, because a take can hiss, or say a word that nobody wrote. `"gain": "auto"` does the same for a voice, music and ambience in `sounds`.
- With `"clip_gain": "auto"` the `gain` of a shot multiplies the measured level: 0.3 for a soft breath in a quiet room, 2 for a shock, 0 for silence. With a number in `clip_gain` it replaces it.
- More keys for a shot: `speed`, `look` (light, contrast, colour, warmth: -1 to 1), `framing` (zoom, x, y), `fade_out`, `title`.
- **Half of a take needs another light** (a lamp goes out in the middle, and the rest is black)? Put the shot into the list twice, one after the other. The second one starts `from` the
  frame of the change and has a `look` of its own: `{"light": 1, "contrast": -0.12}`. Nobody sees the join, and the names in `sounds` still mean both parts together.
- `film.py cut` measures the finished film. If its picture or its sound is longer or shorter than the list, it writes no film and says so.
- `film.py cut --size 1920x1080` writes the film with light grain, at -14 LUFS. `cut.py card` draws a title card, and the cut shows it with
  `"title": {"image": "07-edit/title.png", "at": 0.3, "seconds": 1.7}`. Keep titles off the faces.

## Music and cuts

`film.py sound` measures every score that has a `bpm` and draws it on `review/sounds/<NAME>.jpg`: low notes at the bottom, a line on every beat, a number on every bar. Read it like a map,
because you cannot hear it. A dark gap is a pause. More height and colour is where it opens up. A phrase that comes back looks the same. When the phrases begin on another
line than the numbers, set `first` in the plan and run `film.py sound project.json MUSIC` again: it draws the picture anew and makes no new music.

- Make the music a few seconds longer than the film, in two takes, and choose with the picture.
- Cut to the music that exists, not to the music you asked for. Put the quiet bars under the waiting, and the first new place on the bar where it blooms.
- A pause in the music is a gift. Put the look or the surprise in it.
- One piece of music from start to end. A second piece feels like an interruption, unless the story starts again.
- For a dance, start each shot just before the strong step, so that the step lands on the beat after the cut.
- **The music is too long?** Take whole phrases out: two entries of the same sound, the second one `from` a bar that looks like the one where the first one ends. Four or eight bars, joined on a cut.
- If the take stops in the middle of a phrase, end on an earlier bar and fade it.
- The words of a voice sample can be the first line of the film. Write something this person would say about this story, not a test sentence.
