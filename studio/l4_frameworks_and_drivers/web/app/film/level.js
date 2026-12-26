// How loud one sound plays. The fader is in decibels, because the clips a model makes can be 30 dB apart.
import * as ui from './parts/parts.js';
import {sound} from './play.js';

const SILENT = -42, MOST = 30, WINDOW = .1;
/** Where the loud moments of each kind sit in a finished film. Speech is on top, music is under it. */
const USUAL = {clip: -20, voice: -15, music: -21};
/** The highest peak of each kind. One tap or drip in a quiet clip stays well under the voice. */
const PEAK = {clip: .35, voice: .7, music: .7};
const toDecibels = gain => gain > 0 ? 20 * Math.log10(gain) : SILENT;
const toGain = level => level <= SILENT ? 0 : 10 ** (level / 20);
const named = level => level <= SILENT ? 'Off' : `${Math.round(level) > 0 ? '+' : Math.round(level) < 0 ? '−' : ''}${Math.abs(Math.round(level))} dB`;

/** The gain that brings the loud moments of one part of a sound to where they usually sit, or null when it is silent. */
export function levelFor(buffer, kind, from = 0, seconds = Infinity) {
  const data = buffer.getChannelData(0), hop = Math.round(buffer.sampleRate * WINDOW), stop = Math.min(data.length, Math.round((from + seconds) * buffer.sampleRate)), loud = [];
  let peak = 0;
  for (let at = Math.round(from * buffer.sampleRate); at + hop <= stop; at += hop) {
    let sum = 0;
    for (let index = at; index < at + hop; index++) { sum += data[index] ** 2; peak = Math.max(peak, Math.abs(data[index])); }
    loud.push(Math.sqrt(sum / hop));
  }
  loud.sort((one, two) => two - one);
  const top = loud[Math.floor(loud.length * (kind === 'clip' ? .02 : .2))];   // a clip is judged by its one tap, a song by its body
  if (!top || toDecibels(top) < -75) return null;
  return Math.min(toGain(USUAL[kind]) / top, toGain(MOST), PEAK[kind] / peak);
}
/** The fader. `change` keeps a new gain. */
export function levelRow({gain = 1, change}) {
  return ui.slider({label: 'Volume', note: 'volume', value: Math.max(SILENT, Math.min(MOST, toDecibels(gain))), from: SILENT, to: MOST, shows: named, does: value => change(toGain(value))});
}
/** The button that listens and sets the fader. */
export function levelButton({path, kind, from, seconds, change}) {
  const listen = async () => {
    const buffer = await sound(app.project, path), fresh = buffer && levelFor(buffer, kind, from, seconds);
    if (!fresh) throw new Error('This one has no sound to set.');
    await change(Number(fresh.toFixed(3)));
  };
  return ui.button({label: 'Set the volume for me', icon: 'voice', note: 'setlevel', does: listen});
}
let app;
export const levels = given => { app = given; };
/** The part of a clip that a shot plays, in the words of `levelRow`. */
export const partOf = segment => ({gain: segment.gain, path: segment.clip, kind: 'clip', from: segment.clip_in || 0, seconds: segment.duration * (segment.speed || 1)});
