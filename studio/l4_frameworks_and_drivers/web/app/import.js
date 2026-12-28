// Any common picture, clip or sound becomes something the models read: PNG, JPEG or WebP, MP4 with H.264, or WAV.
import {el} from './base.js';
import {SHEET} from './score.js';

const MAX_BYTES = 64 * 1024 * 1024, MAX_PIXELS = 64_000_000, EDGE = 2048, RATE = 48000;
const PICTURE = /\.(png|jpe?g|gif|webp|bmp|tiff?|hei[cf]|avif)$/i, CLIP = /\.(mp4|m4v|mov|webm|mkv)$/i, NOTES = /\.(abc|txt)$/i, SOUND = /\.(wav|mp3|m4a|aac|ogg|oga|opus|flac|aiff?)$/i;
export const ACCEPT = 'image/*,video/*,audio/*,.heic,.heif,.tif,.tiff,.mkv,.flac,.aif,.aiff,.ogg,.opus,.m4a,.abc,text/vnd.abc,text/plain';
const kindOf = file => NOTES.test(file.name) || file.type === SHEET ? 'notes' : PICTURE.test(file.name) ? 'picture' : SOUND.test(file.name) ? 'sound' : CLIP.test(file.name) ? 'clip'
  : {image: 'picture', video: 'clip', audio: 'sound'}[file.type.split('/')[0]];
const renamed = (blob, file, end) => new File([blob], file.name.replace(/\.\w+$/, '') + end, {type: blob.type});

/** The file as the page keeps it, or null when the person changed their mind. */
export async function prepare(file) {
  if (file.size > 400e6) throw new Error('That file is too large. Use one under 400 MB.');
  const kind = kindOf(file);
  if (kind === 'picture') return picture(file);
  if (kind === 'clip') return clip(file);
  if (kind === 'sound') return sound(file);
  if (kind === 'notes') return notes(file);
  throw new Error('This page reads pictures, clips, sounds and ABC notes. That file is something else.');
}

// ---- Pictures ---------------------------------------------------------------------------
async function open(file) {
  const direct = await createImageBitmap(file).catch(() => null);
  if (direct) return {bitmap: direct, source: file};
  // The server reads what this browser cannot, such as HEIC in Chrome. It works in memory and keeps nothing.
  const answer = await fetch('/image/normalize', {method: 'POST', headers: {'content-type': 'application/octet-stream'}, body: file});
  if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || 'Could not read that picture.');
  const source = await answer.blob();
  return {bitmap: await createImageBitmap(source), source};
}
async function picture(file) {
  if (file.size > MAX_BYTES) throw new Error('Choose a picture smaller than 64 MB.');
  const {bitmap, source} = await open(file), {width, height} = bitmap;
  if (width * height > MAX_PIXELS) throw new Error('Choose a picture with at most 64 megapixels.');
  const scale = Math.min(1, EDGE / Math.max(width, height)), size = [width, height].map(side => Math.max(1, Math.round(side * scale)));
  const choice = scale < 1 ? await askSize(file.name, [width, height], size) : 'original';
  if (!choice) return null;
  const kept = ['image/png', 'image/jpeg', 'image/webp'].includes(source.type);
  if (choice === 'original' && kept) return source === file ? file : renamed(source, file, source.type === 'image/png' ? '.png' : '.jpg');
  const [wide, tall] = choice === 'resize' ? size : [width, height], canvas = el('canvas', {width: wide, height: tall});
  canvas.getContext('2d').drawImage(bitmap, 0, 0, wide, tall);
  const type = ['image/jpeg', 'image/bmp', 'image/tiff'].includes(source.type) ? 'image/jpeg' : 'image/png';   // a JPEG would fill a clear area with black
  return renamed(await new Promise(resolve => canvas.toBlob(resolve, type, .92)), file, type === 'image/png' ? '.png' : '.jpg');
}
const size = ([wide, tall]) => `${wide} × ${tall}`;
function askSize(name, full, small) {
  return new Promise(resolve => {
    const answer = value => () => { sheet.returnValue = value; sheet.close(value); };
    const sheet = el('dialog', {className: 'sheet', 'aria-label': 'Large picture', onclose: () => { sheet.remove(); resolve(sheet.returnValue); }},
      el('b', {textContent: 'This picture is large'}), el('p', {textContent: `${name} is ${size(full)}. Up to ${EDGE} pixels is best here. The full size takes longer and needs more memory.`}),
      el('div', {className: 'buttons'}, el('button', {type: 'button', className: 'solid', autofocus: true, onclick: answer('resize')}, `Resize to ${size(small)}`), el('button', {type: 'button', className: 'ghost', onclick: answer('original')}, 'Keep full size'), el('button', {type: 'button', className: 'ghost', onclick: answer('')}, 'Cancel')));
    document.body.append(sheet);
    sheet.showModal();
  });
}

// ---- Clips ------------------------------------------------------------------------------
async function clip(file) {
  const {ALL_FORMATS, BlobSource, BufferTarget, Conversion, Input, Mp4OutputFormat, Output, canEncodeAudio} = await import('/page/vendor/mediabunny.js');
  const input = new Input({source: new BlobSource(file), formats: ALL_FORMATS});
  try {
    const film = await input.getPrimaryVideoTrack().catch(() => { throw new Error('Could not read that clip.'); }), track = await input.getPrimaryAudioTrack();
    if (!film) { if (track) return sound(file); throw new Error('There is no picture in that clip.'); }
    // A phone stores a turned clip sideways with a note to turn it. Engines miss the note, so the turn is made real.
    const fits = await film.getCodec() === 'avc' && (!track || await track.getCodec() === 'aac') && !await film.getRotation?.();
    if (fits && file.type === 'video/mp4') return file;
    if (!fits && !window.VideoDecoder) throw new Error('Open this page over HTTPS or on this machine to use this kind of clip.');
    const output = new Output({format: new Mp4OutputFormat({fastStart: 'in-memory'}), target: new BufferTarget()}), size = await film.getDisplayWidth() * await film.getDisplayHeight();
    const audio = await canEncodeAudio('aac', {numberOfChannels: 2, sampleRate: RATE, bitrate: 192e3}) ? 'aac' : 'opus';
    const job = await Conversion.init({input, output, tracks: 'primary', showWarnings: false, video: {codec: 'avc', bitrate: Math.max(4e6, size * 12), allowRotationMetadata: false}, audio: {codec: audio, bitrate: 192e3}});
    if (!job.isValid || job.discardedTracks.some(lost => lost.track === film)) throw new Error('This browser cannot read that clip. Save it as MP4 and try again.');
    await job.execute();
    return renamed(new Blob([output.target.buffer], {type: 'video/mp4'}), file, '.mp4');
  } finally { input.dispose(); }
}

// ---- Sounds -----------------------------------------------------------------------------
export async function sound(file) {
  const bytes = await file.arrayBuffer(), word = at => bytes.byteLength > at + 4 ? new DataView(bytes).getUint32(at) : 0;
  if (word(0) === 0x52494646 && word(8) === 0x57415645) return file.type === 'audio/wav' ? file : new File([bytes], file.name.replace(/\.\w+$/, '') + '.wav', {type: 'audio/wav'});
  const heard = word(0) === 0x464f524d ? aiff(bytes) : await new OfflineAudioContext(1, 1, RATE).decodeAudioData(bytes).catch(() => null);
  if (!heard) throw new Error('This browser cannot read that sound. Save it as MP3 or WAV and try again.');
  return renamed(wav(heard), file, '.wav');
}
/** Uncompressed AIFF, which only Safari decodes on its own. */
function aiff(bytes) {
  const view = new DataView(bytes), found = {};
  for (let at = 12; at + 8 <= bytes.byteLength; at += 8 + view.getUint32(at + 4) + view.getUint32(at + 4) % 2) found[String.fromCharCode(...new Uint8Array(bytes, at, 4))] = at + 8;
  const head = found.COMM, data = found.SSND;
  if (!head || !data) return null;
  const channels = view.getInt16(head), frames = view.getUint32(head + 2), deep = view.getInt16(head + 6), rate = 2 ** (view.getUint16(head + 8) - 16383 - 31) * view.getUint32(head + 10);
  const kind = view.getUint32(4 + 4) === 0x41494643 ? String.fromCharCode(...new Uint8Array(bytes, head + 18, 4)) : 'NONE', little = kind === 'sowt', wide = deep / 8, start = data + 8 + view.getUint32(data);
  if (!['NONE', 'sowt', 'twos', 'fl32', 'FL32'].includes(kind) || ![1, 2, 3, 4].includes(wide)) return null;
  const read = at => /^fl32$/i.test(kind) ? view.getFloat32(at) : wide === 1 ? view.getInt8(at) / 128 : wide === 2 ? view.getInt16(at, little) / 32768 : wide === 4 ? view.getInt32(at, little) / 2 ** 31
    : (little ? view.getInt8(at + 2) << 16 | view.getUint8(at + 1) << 8 | view.getUint8(at) : view.getInt8(at) << 16 | view.getUint8(at + 1) << 8 | view.getUint8(at + 2)) / 2 ** 23;
  const out = new AudioBuffer({numberOfChannels: channels, length: frames, sampleRate: rate});
  for (let side = 0; side < channels; side++) { const line = out.getChannelData(side); for (let at = 0; at < frames; at++) line[at] = read(start + (at * channels + side) * wide); }
  return out;
}
export function wav(heard) {
  const sides = Math.min(2, heard.numberOfChannels), lines = Array.from({length: sides}, (_, side) => heard.getChannelData(side)), view = new DataView(new ArrayBuffer(44 + heard.length * sides * 2));
  const word = (at, text) => [...text].forEach((letter, index) => view.setUint8(at + index, letter.charCodeAt(0)));
  word(0, 'RIFF'); word(8, 'WAVEfmt '); word(36, 'data');
  for (const [at, value] of [[4, view.byteLength - 8], [16, 16], [24, heard.sampleRate], [28, heard.sampleRate * sides * 2], [40, heard.length * sides * 2]]) view.setUint32(at, value, true);
  for (const [at, value] of [[20, 1], [22, sides], [32, sides * 2], [34, 16]]) view.setUint16(at, value, true);
  for (let at = 0; at < heard.length; at++) for (let side = 0; side < sides; side++) view.setInt16(44 + (at * sides + side) * 2, Math.max(-1, Math.min(1, lines[side][at])) * 32767, true);
  return new Blob([view.buffer], {type: 'audio/wav'});
}

// ---- Notes ------------------------------------------------------------------------------
/** One tune in ABC, a way to type music as text. A tune starts at its X: line, and its notes start after its K: line. */
async function notes(file) {
  const abc = (await file.text()).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').trim(), tunes = (abc.match(/^X:/gm) || []).length;
  if (!/^K:.*\n(?=[\s\S]*[A-Ga-gz])/m.test(abc)) throw new Error('There are no ABC notes in that file.');
  if (tunes > 1) throw new Error(`That file holds ${tunes} tunes. Save one of them as its own file, then add that.`);
  return renamed(new Blob([abc], {type: SHEET}), file, '.abc');
}

// ---- Paste, where there is no keyboard --------------------------------------------------
export async function pasted() {
  const found = [];
  if (window.StudioClipboard) for (const {base64, name, mime} of await window.StudioClipboard.read()) found.push(new File([Uint8Array.from(atob(base64), letter => letter.charCodeAt(0))], name, {type: mime}));   // the phone app reads it for the page
  else for (const one of await navigator.clipboard.read()) for (const type of one.types.filter(type => /^(image|video|audio)\//.test(type))) found.push(new File([await one.getType(type)], `Pasted.${type.split('/')[1]}`, {type}));
  if (!found.length) throw new Error('There is no picture, clip or sound on the clipboard.');
  return found;
}
