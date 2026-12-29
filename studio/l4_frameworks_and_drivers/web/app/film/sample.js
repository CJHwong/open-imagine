// What a spoken line copies from a recording of a voice: which part of it, and the words said there.
import {cutSound} from '../sound.js';

const LEAST = 3;   // seconds; less gives a model too little of a voice
const cloneOf = model => (model.can.modes || []).find(mode => mode.id === 'clone');
/** Some models read the recording's own words beside it, and refuse to start without them. */
export const readsWords = model => !!cloneOf(model)?.params?.some(one => one.id === 'ref_text');
const mostOf = model => model.can.max_reference_seconds || Infinity;
const said = seconds => Number(seconds.toFixed(1));

/** The part a person can set, or null when every model takes the whole recording. Until they set one, it is the start. */
export function partOfSample(version, seconds, models) {
  const longest = Math.floor(Math.min(...models.map(mostOf)));
  if (!(seconds > longest)) return null;
  const kept = version.reference_part, length = Math.min(longest, Math.max(LEAST, kept?.seconds || longest));
  return {from: Math.min(kept?.from || 0, seconds - length), seconds: length, transcript: kept?.transcript || '', least: LEAST, longest, last: seconds - length};
}
/** Another part has other words, so the old ones go. */
export const movePart = (version, {from, seconds}) => { version.reference_part = {from: said(from), seconds: said(seconds), transcript: ''}; };
export function writeWords(version, part, transcript) {
  if (part) version.reference_part = {from: said(part.from), seconds: said(part.seconds), transcript}; else version.transcript = transcript;
}
export const wordsOfSample = (version, part) => (part ? part.transcript : version.transcript) || '';

const cut = async (item, part) => ({name: 'sample.wav', blob: await cutSound(item.blob, part)});
/** The part a person set, for a model that only takes the sound of the voice. */
export const partOnly = async ({reference_part: part}, item) => part ? cut(item, [part.from, part.from + part.seconds]) : item;
/** The sound and the words one model gets. It says what is missing before anything is sent. */
export async function sampleFor(model, version, item, seconds) {
  const most = mostOf(model), part = version.reference_part, words = (part || version).transcript?.trim() || '';
  const [from, long] = part ? [part.from, part.seconds] : [0, seconds];
  if (long > most) {
    if (part || readsWords(model)) throw new Error(`${model.name} hears at most ${said(most)} s of a voice. Open the voice on the left and pick a part in its settings.`);
    return {item: await cut(item, [0, most - .001]), cut: true, words: ''};   // a sample less, so rounding never goes over
  }
  if (readsWords(model) && !words) throw new Error(`${model.name} needs the words said in the voice it copies. Open the voice on the left and write them in its settings.`);
  const plain = /wav/.test(item.blob.type);   // the voice models read only WAV, so an MP3 is written out as one
  return part || !plain ? {item: await cut(item, [from, Math.min(from + long, from + most - .001)]), cut: true, words} : {item, words};
}
