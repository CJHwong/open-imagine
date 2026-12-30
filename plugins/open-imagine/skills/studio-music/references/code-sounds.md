# Small sounds made by code

Read this for the interface and the arcade sounds of a game or an app: a button, a card, dice, a coin, a win, a loss, a tune of a
few notes, a simple bass that follows the danger. The Web Audio API makes them while the game runs. One finished phone game has more than 40 of them and
loads no audio file at all.

| Sound | Make it with |
|---|---|
| A button, a card, dice, a stamp, a chime, a jingle of a few notes | Code, this page |
| A real door, a slap, rain, a motor that must sound real | The video model: [sound effects](../../studio-video/references/sound-effects.md). Its license has limits, your own code has none |
| Steps, breath, hands: the sounds of a body | A recording in the public domain: [look for it first](../../studio-video/references/sound-effects.md#a-body-look-for-a-recording-first). Made by code they sounded weird |
| A theme with instruments, a song | A music model: [underscore and loops](underscore-and-loops.md) |

## Two tools make almost everything

`tone` is a pitch that can slide. `hiss` is noise through a filter. Copy this:

```js
let audio, output, noise;
export function wake(context = new AudioContext()) {
  audio = context; output = audio.createGain(); output.gain.value = .5;
  output.connect(audio.createDynamicsCompressor()).connect(audio.destination);
  noise = audio.createBuffer(1, audio.sampleRate, audio.sampleRate);
  const samples = noise.getChannelData(0);
  for (let at = 0; at < samples.length; at++) samples[at] = Math.random() * 2 - 1;
}
function fade(level, start, length) {
  const gain = audio.createGain(); gain.gain.setValueAtTime(.0001, start);
  gain.gain.exponentialRampToValueAtTime(level, start + .012);
  gain.gain.exponentialRampToValueAtTime(.0001, start + length);
  gain.connect(output); return gain;
}
function tone(pitch, start, length, level, shape = 'sine', slide = pitch) {
  const wave = audio.createOscillator(); wave.type = shape;
  wave.frequency.setValueAtTime(pitch, start);
  wave.frequency.exponentialRampToValueAtTime(slide, start + length);
  wave.connect(fade(level, start, length)); wave.start(start); wave.stop(start + length + .02);
}
function hiss(start, length, level, pitch) {
  const source = audio.createBufferSource(), filter = audio.createBiquadFilter();
  source.buffer = noise; filter.type = 'bandpass'; filter.frequency.value = pitch; filter.Q.value = .8;
  source.connect(filter).connect(fade(level, start, length));
  source.start(start, Math.random() * .5); source.stop(start + length + .02);
}
export const effects = {
  // A main button is a small wooden stamp: a falling knock and a little paper.
  press: now => { tone(210, now, .1, .42, 'triangle', 105); hiss(now, .04, .22, 1500); },
  back: now => tone(784, now, .1, .2, 'triangle', 494),
  page: now => { hiss(now, .09, .26, 3600); hiss(now + .06, .1, .2, 2500); },
  // Dice: nine clacks that get softer, never evenly spaced.
  dice: now => { for (let clack = 0; clack < 9; clack++) hiss(now + clack * .065 + (clack % 3) * .012, .03, .55 - clack * .045, 3400 + (clack % 4) * 500); },
  steps: now => { for (let step = 0; step < 3; step++) hiss(now + step * .11, .06, .35, 300); },
  bell: now => { tone(1900, now, .4, .12); tone(1900, now + .13, .5, .12); },
  // Two hoots, then the wheels over the joints of the rail.
  train: now => { tone(392, now, .22, .12, 'square'); tone(392, now + .28, .4, .12, 'square'); for (let joint = 0; joint < 4; joint++) { hiss(now + .6 + joint * .22, .05, .4, 500); hiss(now + .68 + joint * .22, .05, .3, 420); } },
  won: now => [523, 659, 784, 1046].forEach((pitch, step) => tone(pitch, now + step * .08, .25, .12, 'triangle')),
  lost: now => { tone(330, now, .25, .13, 'triangle', 294); tone(247, now + .24, .5, .13, 'triangle', 196); },
};
export const play = name => effects[name](audio.currentTime + .01);
```

- **Build a sound from what happens**: the hoot, then the wheels. Two or three events in the right order say more than one long
  effect.
- **Dull is 300 to 600 Hz, paper is 2,500 to 4,000, metal is a high sine.** `triangle` is soft, `square` and `sawtooth` are toys and machines.
- **Repeat with small differences.** Equal gaps and equal levels sound like a machine gun.
- **A short tune** is a list of `[key, length]` with `440 * 2 ** ((key - 69) / 12)`. Take a melody in the public domain and check its first print.

## Rules that a player taught us

1. **Every press in a menu answers.** One handler gives the sounds: main button, choice, back, paper.
2. **A win rises and a loss falls.** A soft falling phrase after a good night was heard as losing.
3. **Nothing plays all the time.** Rain made of noise ran under one game, and the player asked where the background noise came from. Remove it, do not
   turn it down.
4. **Music means something.** It plays only while there is danger, and never behind a menu or a result page. Let one number from 0 to 1 raise the tempo, and
   add a second rhythm above 0.6. The player then hears the danger before seeing it.
5. **A sound that names an event is unique.** Never use the alarm for anything else.

## Before you hand it over

- Browsers start audio only after a touch, so call `wake` in the first press.
- Call `audio.suspend()` when the game is muted or hidden. It saves battery. Remember the mute.
- Play each sound into an `OfflineAudioContext` and check that it is not silent and stays below 1. That finds a broken one without ears.
- You did not hear them. Give the producer a page with one button for each sound.
