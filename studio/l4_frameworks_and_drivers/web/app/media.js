// Reading media inside the browser: size, length, a face for the wall, a filmstrip, a waveform, single frames.
import {FPS, range, soundOf, withClip} from './cut.js';
import {SHEET, sheetFacts} from './score.js';
function canvas(width, height) { const node = document.createElement('canvas'); node.width = Math.round(width); node.height = Math.round(height); return [node, node.getContext('2d', {willReadFrequently: true})]; }
const file = (node, type, quality) => new Promise(resolve => node.toBlob(resolve, type, quality));
function peaksOf(sound) {
  const samples = sound.getChannelData(0), step = Math.round(sound.sampleRate / 20);
  return Array.from({length: Math.ceil(samples.length / step)}, (_, index) => { let most = 0; for (let at = index * step; at < Math.min(samples.length, (index + 1) * step); at++) most = Math.max(most, Math.abs(samples[at])); return Math.round(most * 1000) / 1000; });
}
function light(pen, width, height) { const data = pen.getImageData(0, 0, width, height).data; let sum = 0; for (let at = 0; at < data.length; at += 64) sum += data[at] + data[at + 1] + data[at + 2]; return sum / (data.length / 64 * 3); }
const THUMB = 640;
/** Everything the wall needs to know about a file. */
export async function read(blob, kind) {
  if (blob.type === SHEET) return sheetFacts(await blob.text());
  if (kind === 'picture') {
    const picture = await createImageBitmap(blob), scale = Math.min(1, THUMB * Math.min(3, Math.max(1, picture.width / picture.height / 2)) / picture.width)   // a very wide picture is cropped on the wall, so it keeps more pixels
      , [node, pen] = canvas(picture.width * scale, picture.height * scale);
    pen.drawImage(picture, 0, 0, node.width, node.height);
    return {width: picture.width, height: picture.height, thumb: await file(node, 'image/webp', .85)};
  }
  const sound = await soundOf(blob, 1, 24000);
  if (kind !== 'clip') { if (!sound) throw new Error('This browser cannot read that sound.'); return {seconds: sound.duration, sound: true, peaks: peaksOf(sound)}; }
  return withClip(blob, async clip => {
    const scale = Math.min(1, THUMB / clip.width), [face, pen] = canvas(clip.width * scale, clip.height * scale);
    for await (const sample of clip.frames([.1, .3, .5].map(part => Math.floor(clip.count * part)))) {   // a clip often opens on black, so take the first frame with light in it
      sample?.draw(pen, 0, 0, face.width, face.height);
      if (light(pen, face.width, face.height) > 12) break;
    }
    return {width: clip.width, height: clip.height, seconds: clip.seconds, sound: !!sound, thumb: await file(face, 'image/webp', .85)};
  });
}
export const strip = blob => withClip(blob, async clip => {
  const high = 112, wide = Math.round(high * clip.width / clip.height), count = Math.max(1, Math.ceil(clip.count / (FPS / 2))), [out, pen] = canvas(wide * count, high);
  let index = 0;
  for await (const sample of clip.frames(range(0, count).map(half => half * FPS / 2))) sample?.draw(pen, index++ * wide, 0, wide, high);
  return file(out, 'image/jpeg', .8);
});
/** Exact frames of a clip as PNG. */
export const frames = (blob, indexes) => withClip(blob, async clip => {
  const [out, pen] = canvas(clip.width, clip.height), found = [];
  for await (const sample of clip.frames(indexes)) { sample.draw(pen, 0, 0, out.width, out.height); found.push(await file(out, 'image/png')); }
  return found;
});
const PICTURES = 64 * 1024 * 1024;   // together, so the request stays under the server's 93 MB as base64
/** A picture within so many bytes: saved again at its own size first, and made smaller only when that is not enough. */
export async function shrink(blob, limit) {
  if (blob.size <= limit) return blob;
  const picture = await createImageBitmap(blob);
  for (let scale = 1; ; scale *= .8) {
    const [node, pen] = canvas(picture.width * scale, picture.height * scale);
    pen.drawImage(picture, 0, 0, node.width, node.height);
    const small = await file(node, blob.type === 'image/jpeg' ? 'image/jpeg' : 'image/webp', .95);
    if (small && small.size <= limit) return small;
  }
}
/** Pictures as base64 for one request. Only when they are too much together, the large ones are made smaller. */
export async function pictures64(blobs) {
  const over = blobs.reduce((sum, blob) => sum + blob.size, 0) > PICTURES;
  return Promise.all(blobs.map(async blob => b64(over ? await shrink(blob, PICTURES / blobs.length) : blob)));
}
export const b64 = blob => new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(',')[1]); reader.onerror = () => reject(reader.error); reader.readAsDataURL(blob); });
export const bytes = (text, type) => new Blob([Uint8Array.from(atob(text.split(',').pop()), letter => letter.charCodeAt(0))], {type});
