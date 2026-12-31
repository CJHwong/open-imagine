# Underscore and loops

Read this for music under something else: a game level, a menu, a tense scene, a background loop.

## Write the style

ACE Music v1 Flash made five game themes from styles like these, with `instrumental: true`, blank lyrics, `cot: "full"`
and 16 steps, one seed for all. Each style has six parts in this order:

1. The use and the mood: "Dark ambient horror underscore".
2. The tempo as a number: "60 bpm".
3. Two or three named instruments, and what each one plays: "detuned music box playing a simple nostalgic
   lullaby melody, deep sub drone, distant bowed erhu harmonics".
4. The texture: "tape hiss and wobble", "soft breath of tape hiss".
5. How full it is, and what is absent: "sparse, lonely, no drums" or "no melody".
6. "cinematic, instrumental".

| Use | Style |
|---|---|
| A place that is wrong | `Dark ambient horror underscore, slow, 60 bpm, detuned music box playing a simple nostalgic lullaby melody, deep sub drone, distant bowed erhu harmonics, tape hiss and wobble, sparse, lonely, unsettling, no drums, cinematic, instrumental` |
| Something small and sad | `Tiny broken music box alone playing a slow tender lullaby, 56 bpm, a few notes missing, soft breath of tape hiss, one low distant cello note underneath, intimate, sad, innocent, very sparse, no drums, instrumental` |
| A chase | `Tense horror chase underscore, 118 bpm, fast scratching col legno strings, low pulsing heartbeat drum, rising erhu tremolo, dry wooden ticking, urgent, breathless, no melody, cinematic, instrumental` |
| Curious and light | `Whimsical nature documentary orchestral score, 96 bpm, pizzicato strings, bassoon and clarinet playing a sneaky curious melody, light marimba, gentle french horn swells, warm, playful, dignified, instrumental` |

- **Name the one thing that is broken**: detuned, a few notes missing, a wobble. A mood word alone gives stock
  music.
- **Leave room.** Voices and effects play on top, so ask for "sparse" and name few instruments.

## Close the loop

A song has a start and an end. A loop has none. Take a part from the middle, after the intro has gone:

```bash
python3 ../studio-video/scripts/sound_edit.py loop theme.wav theme-loop.wav --start 12 --seconds 48 --blend 1.5 --tail 0.4 --stereo
```

- Choose a length of whole bars: `bars * beats per bar * 60 / bpm`. At 60 bpm, 12 bars of 4 beats are 48
  seconds.
- What follows the end fades into the start for 1.5 seconds. Leave at least that much music behind the cut.
- `--tail 0.4` repeats the start after the end. An MP3 adds silence at its edges, so let the player jump
  from the printed length back to 0, inside the file.
- Set the level in the player against the voice, not alone.
- Play the seam three times before you deliver it, or say that nobody has heard it.

## Score a film scene by scene

One piece under a whole film tires the viewer. In a documentary of eight minutes the producer asked for music that reflects the scene, and
approved this way:

1. **List the scenes by what they feel like**, with start and end: dawn, a full inbox, waiting on hold, a problem solved, lunch, dusk.
2. **One piece for each feeling**: 11 parts with 10 changes in eight minutes. Write the feeling into the style: "waiting for an answer", "relief, modest,
   not triumphant". Ask for a `duration` 10 to 20 seconds longer than the scene.
3. **Related keys** (A minor, C major, A major) and related tempos (120, 100, 72), so that one piece can run into the next.
4. **Change on the scene change.** The old piece fades out while the new one fades in, over 3 to 5 seconds, with even power (sine and cosine).
5. **Leave some silence.** A few seconds without music before good news, and a hard stop when the lights go out, said more than another piece.

**Let a tool build it.** [`narrate.py mix`](../../studio-video/scripts/narrate.py) takes one entry for each scene, makes the crossfades, lowers the music under a voice
and prints the level of the music alone around each change. `narrate.py part piece.wav 45` finds the 45 seconds of a piece that have no rest at their edges.

**Check each change after the mix, also in a plan.** Write the time of every change into the plan, with this check beside it: the level from 3 seconds before to
7 seconds after. "Listen for a rest at the crossfade" is too little. A slow piano piece has rests, and a
rest at the change sounds like a hole: one fell to -45 dB and came back with one loud note at -19. Look for another part of the same piece without a rest at
its edges, and press loud notes down a little (`acompressor`, ratio 3).

**Level under a voice.** With the voice near -17 dB, music at -33 was not noticed and music at -24 was too loud. About -29, with 6 dB less while somebody
speaks, was approved. Tell the producer the times of all changes, so that they can jump to them.

A jump in a test that skips part of the film is a fault of the test. Say so before the producer hears it.

## Music for a trailer

A trailer needs the start at full speed and cuts on the beat. This request to ACE Music v1 Flash carried an approved 44-second game
trailer at the first take:

```json
{"kind": "music", "backend": "ace_music_v1_flash", "instrumental": true, "lyrics": "", "duration": 45, "bpm": 144,
 "keyscale": "D minor", "timesignature": "4",
 "style": "Instrumental comedy heist chase for a cartoon trailer: walking upright bass and tight brushed drums, twangy surf guitar, short brass stabs, bongos, starts at once at full speed, very rhythmic, playful and sneaky, ends with one short hard stop."}
```

- **Say how it starts and how it ends.** A trailer has no time for an intro.
- **Measure the tempo, do not trust the request.** 144 was asked and 140.01 came back. Plan the cuts in bars of the measured tempo:
  `4 * 60 / 140.01` is 1.714 seconds. The first bar began at 0.18 seconds.
- **Use the parts, not the whole.** The trailer used bars 1 to 4, then 9 to 20, and a riff from bar 23 under the title. A joint on a bar line, with a fade of
  0.01 to 0.03 seconds, holds together.
- **Take the music away for one joke.** The trailer went silent under one small tune from the street, and came back with the chase.
- The take peaked at +1.9 dB. Lower it before you mix, and put the limiter on the whole mix at -14 LUFS.

For a hit, a step or a machine, read [sound effects](../../studio-video/references/sound-effects.md). The
video model makes those better than a music model.
