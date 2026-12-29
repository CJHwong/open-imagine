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

For a hit, a step or a machine, read [sound effects](../../studio-video/references/sound-effects.md). The
video model makes those better than a music model.
