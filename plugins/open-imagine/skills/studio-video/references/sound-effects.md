# Sound effects

Read this for a sound without a picture: a door, a step, a slap, a drip, a motor, rain. H3 Flash makes
picture and sound together, so film one small thing in a silent room and throw the picture away. The
method comes from about 80 sound files of a finished game.

For a button, a card, dice or a jingle, use [code sounds](../../studio-music/references/code-sounds.md): no model, no file and no
limit from a model license.

For one even bed under a film scene, use `{"ambience": ...}` in [the film plan](film-plan.md) instead.

The H3 license forbids use in the United States, the EU, the UK and South Korea, and it forbids showing the
results there. A sound made here has that limit too. Say so before you make the first one for a public game
or page, and let the producer decide.

## A body: look for a recording first

An ear knows steps, breath and hands very well. For one film, two versions of bare steps made by code sounded weird to the producer. A real recording solved it.

1. **Search for a recording in the public domain** (CC0), for example on Freesound. Use it first when the result goes to a public page: it has no limit from the H3 license.
2. **Read the license on the page of each file.** One site mixes CC0, "name the author" and "not for sale". A search filter or the name of a pack is no proof.
3. **Write down** the author, the file number, the license, the address and the date, beside the sound.
4. **Match the surface and the pace**: bare feet on tiles, slow. Cut single steps with `hits`, and use different ones.
5. **Soften the first click** of a step with a compressor when it sticks out. Do not put a breath after every step.

If there is no fitting recording, film it as below where the license allows it. Code comes last for a body.
You cannot search, or have no network? Say what to search for, and do not invent a file or a license.

## Film one thing in a dead room

```json
{"kind": "video", "backend": "minimax_h3_flash", "mode": "generate",
 "width": 512, "height": 288, "num_frames": 141, "frame_rate": 24, "seed": 12,
 "prompt": "integrated_multimodal_description: [Shot 1] Live-action, realistic, a static close shot of a bare wooden table. A hand puts one thick ceramic cup down on the table, lifts it, and puts it down again, four times, with a pause of one second after each time. Then nothing moves.\n\noverall_soundscape: Recorded with one microphone very close to it, in a silent and dead room. Four loud and clear knocks of a thick ceramic cup on wood, each short. Silence between them.\n\nnon_diegetic_music: N/A"}
```

1. **The picture:** a static close shot, one thing, its material, and what happens to it. End with
   "Then nothing moves."
2. **The sound:** start with "Recorded with one microphone very close to it, in a silent and dead room."
   Then say what the microphone hears: loud or deep, dry or wet, short or long. End with "Then silence."
3. **The music:** `N/A`.

Take the length from the sound: 90 frames for one crash, 107 to 141 for a few hits, 175 for a motor, 243
for ten steps or for rain. Keep to the lengths that the server allows.

| Do | Because |
|---|---|
| Ask for four slaps or ten steps in one take, with a pause after each one | One take gives several variations of the same thing. A game or a film that plays one file twice sounds like a machine. The count is not exact: four asked, five came |
| Write "loud and clear" | "Softly" and "slowly" gave takes that were too quiet to use. With one prompt and one seed, the loud cup gave five even knocks (-11 to -14 dB) and the soft one three uneven ones (-10 to -24 dB). Make it quiet in the edit |
| Name the material on both sides: a plastic slipper on glazed tiles | The surface makes half of the sound |
| For a motor or rain: "It already runs, and it goes on without any change" | Otherwise it starts, stops or swells, and it cannot loop |
| Make one take and look at it before the next | A second prompt costs less than a rescue in the edit |

## Cut it

`scripts/sound_edit.py` reads the MP4. Do not cut from a WAV copy: a loud take loses its peaks there.

```bash
python3 scripts/sound_edit.py hits cup.mp4 cuts/ --level -16
python3 scripts/sound_edit.py loop fan.mp4 fan.wav --start 1 --seconds 4 --level -30
python3 scripts/sound_edit.py hear cuts/*.wav fan.wav
```

- **`hits`** writes one file for each blow. Each file starts on the blow itself. A hit that answers a hand
  must not wait: keep it as WAV, because an MP3 can add up to 50 ms of silence in front.
- **`loop`** fades what follows the end into the start. It also looks for the length at which a hum meets
  its own wave. Blend 0.4 to 0.5 seconds for a motor, 1 to 1.5 for rain and air. For an MP3 loop add
  `--tail 0.4`, and let the player jump back at the printed length.
- **`hear`** asks the sound classifier of macOS. You cannot hear, so this is the nearest thing to an ear. It is
  a hint and not a verdict. It has no name for every sound: a cup on wood is a "hammer" to it, and that is
  near enough. A "gunshot" is not. Ask the producer to listen.

Levels that worked in the game, as the loudest eighth of a second, weighted like an ear, in decibels below full scale:

| Sound | Level |
|---|---|
| A door that slams, a plate that breaks | -11 to -12 |
| A slap, a telephone | -14 to -16 |
| A step, a knock, a drawer, a drip | -18 to -22 |
| Rain | -24 |
| A clock, a fridge, a lamp that hums | -26 to -30 |
| The tone of an empty room | -34 |

## When a take misses

- **Listen for another use.** A take of a rub was a good step. A take of a splash was a good drip. Keep every
  raw take, with its prompt.
- **Lay two takes over each other.** A plastic clack alone sounded like wood that cracks. With the soft foot of
  another take under it, 38 ms later, it was a person who walks. Two takes of a vacuum cleaner were an
  engine and a blender. Together, and a little faster, they were a vacuum cleaner.
- **Change the speed.** Slower is larger and heavier: 0.8 for a heavy door. Faster is smaller: 1.7 for a
  switch.
- **Cut off a wrong tone.** Without everything below 330 Hz, the pat of a bare foot was no longer a knock on a
  door.
- **Make it by formula last.** No take of a swing was free of a hit, so the swing is filtered noise. Bubbles
  and the ring of a pipe also came from formulas, always on top of a real take.
- **Let many mixes compete.** Vary the speeds, the levels and the start points, and compare 60 to 190 mixes
  with `hear`. For a drawer made by formula the classifier heard a gunshot. For the best mix of real takes it
  heard a drawer (0.94).
- **Things that break can melt.** A glass bottle melted in its take. Only its last splinters were of use. A
  plate and a bowl broke well.

## Hand it over

Put three or four variations of each repeated sound in the set, and never play the same one twice in a
row. Move the pitch by a few percent each time. Keep the raw MP4, the prompt, the seed and the cut
together: the same seed can give another take on another machine.
