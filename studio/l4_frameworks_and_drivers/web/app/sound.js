// Sounds in the browser: cutting, joining, and saving as MP3 or FLAC. Nothing here leaves the page.
import {clock} from './base.js';
import {soundOf} from './cut.js';

/** A plain WAV as it is stored, without decoding, or null when it is another format. */
async function wavOf(blob) {
  const view = new DataView(await blob.arrayBuffer());
  if (view.byteLength < 44 || view.getUint32(0) !== 0x52494646 || view.getUint32(8) !== 0x57415645) return null;
  let format, data;
  for (let at = 12; at + 8 <= view.byteLength;) {
    const kind = view.getUint32(at), size = Math.min(view.getUint32(at + 4, true), view.byteLength - at - 8);
    if (kind === 0x666d7420) format = {code: view.getUint16(at + 8, true), channels: view.getUint16(at + 10, true), rate: view.getUint32(at + 12, true), bits: view.getUint16(at + 22, true), inner: size >= 26 ? view.getUint16(at + 32, true) : 0};
    if (kind === 0x64617461) data = {start: at + 8, size};
    at += 8 + size + size % 2;
  }
  const code = format?.code === 0xfffe ? format.inner : format?.code;
  return format && data && code === 1 && [16, 24].includes(format.bits) ? {...format, view, ...data, step: format.channels * format.bits / 8} : null;
}
function header({channels, rate, bits}, size) {
  const view = new DataView(new ArrayBuffer(44)), word = (at, text) => [...text].forEach((letter, index) => view.setUint8(at + index, letter.charCodeAt(0)));
  word(0, 'RIFF'); view.setUint32(4, 36 + size, true); word(8, 'WAVEfmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, channels, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * channels * bits / 8, true); view.setUint16(32, channels * bits / 8, true); view.setUint16(34, bits, true); word(36, 'data'); view.setUint32(40, size, true);
  return view.buffer;
}
export function writeWav(sides, rate) {
  const samples = new Int16Array(sides[0].length * sides.length);
  sides.forEach((side, channel) => { for (let at = 0; at < side.length; at++) { const level = Math.max(-1, Math.min(1, side[at])); samples[at * sides.length + channel] = Math.round(level * 32767); } });
  return new Blob([header({channels: sides.length, rate, bits: 16}, samples.byteLength), samples], {type: 'audio/wav'});
}
const opened = async (blob, rate = 48000) => { const sound = await soundOf(blob, 2, rate); if (!sound) throw new Error('This browser cannot read that sound.'); return sound; };
/** The same samples between two moments. A plain WAV is cut without decoding it. */
export async function cutSound(blob, [from, to]) {
  const wav = await wavOf(blob);
  if (wav) {
    const frames = Math.floor(wav.size / wav.step), start = Math.min(frames - 1, Math.round(from * wav.rate)), end = Math.min(frames, Math.max(start + 1, to === undefined ? frames : Math.round(to * wav.rate)));
    return new Blob([header(wav, (end - start) * wav.step), new Uint8Array(wav.view.buffer, wav.start + start * wav.step, (end - start) * wav.step)], {type: 'audio/wav'});
  }
  const sound = await opened(blob), at = seconds => Math.round(seconds * sound.sampleRate);
  return writeWav(Array.from({length: sound.numberOfChannels}, (_, side) => sound.getChannelData(side).subarray(at(from), to === undefined ? undefined : at(to))), sound.sampleRate);
}
/** A sound within a model's limit in bytes. The page keeps every sound as WAV, so a small MP3 can be over it: it goes as MP3 again. */
export async function fitSound(blob, limit) {
  if (blob.size <= limit) return blob;
  const small = await mp3(blob, {}), long = bytes => clock(bytes * 8 / (KBPS * 1000));
  if (small.size <= limit) return small;
  throw new Error(`This recording is ${long(small.size)} long, and at most ${long(limit)} fits in ${Math.floor(limit / 1024 / 1024)} MiB. Trim it, then try again.`);
}
/** A voice sample within a limit in bytes. The voice models read only WAV, so it is saved with 16 bits. */
export async function fitVoice(blob, limit) {
  if (blob.size <= limit) return blob;
  const sound = await opened(blob);
  return writeWav(Array.from({length: sound.numberOfChannels}, (_, side) => sound.getChannelData(side)), sound.sampleRate);
}
const GAP = .2;   // seconds of quiet between two sounds, as in the shipped page
export async function joinSounds(blobs) {
  const facts = await Promise.all(blobs.map(wavOf)), rate = Math.max(24000, ...facts.map(wav => wav?.rate || 48000)), sounds = [];
  for (const blob of blobs) sounds.push(await opened(blob, rate));
  const gap = Math.round(GAP * rate), sides = Math.max(...sounds.map(sound => sound.numberOfChannels)), total = sounds.reduce((sum, sound) => sum + sound.length, gap * (sounds.length - 1));
  const out = Array.from({length: sides}, () => new Float32Array(total));
  let at = 0;
  for (const sound of sounds) { out.forEach((side, index) => side.set(sound.getChannelData(Math.min(index, sound.numberOfChannels - 1)), at)); at += sound.length + gap; }
  return writeWav(out, rate);
}
/** A waveform as a picture, for the strip that picks a part. */
export async function waveStrip(peaks) {
  const canvas = new OffscreenCanvas(1200, 112), pen = canvas.getContext('2d'), top = Math.max(...peaks, .01), bars = 300, step = peaks.length / bars;
  pen.fillStyle = '#8a8a8a';
  for (let bar = 0; bar < bars; bar++) { const tall = Math.max(3, 96 * Math.max(...peaks.slice(Math.floor(bar * step), Math.floor(bar * step) + Math.max(1, Math.ceil(step)))) / top); pen.fillRect(bar * 4, 56 - tall / 2, 2.4, tall); }
  return canvas.convertToBlob({type: 'image/png'});
}

// ---- MP3, with the words of the song in its tags ------------------------------------------
// Adapted from the shipped page's lib/mp3.js. The encoder is lamejs (LGPL-3.0, web/vendor/licenses/lamejs.txt).
async function lame() {
  if (!window.lamejs) await new Promise((resolve, reject) => { const script = document.createElement('script'); script.src = '/page/vendor/lame.min.js'; script.onload = resolve; script.onerror = () => reject(new Error('The MP3 encoder could not be loaded.')); document.head.append(script); });
  return window.lamejs.Mp3Encoder;
}
const RATE = 48000, KBPS = 192;
export async function mp3(blob, tags) {
  const sound = await opened(blob, RATE), Encoder = await lame(), encoder = new Encoder(2, RATE, KBPS), parts = [], block = RATE / 10;
  const whole = [0, 1].map(side => { const from = sound.getChannelData(Math.min(side, sound.numberOfChannels - 1)); return Int16Array.from(from, level => Math.max(-1, Math.min(1, level)) * (level < 0 ? 32768 : 32767)); });
  for (let at = 0; at < sound.length; at += block) {
    const packed = encoder.encodeBuffer(...whole.map(side => side.subarray(at, at + block)));
    if (packed.length) parts.push(new Uint8Array(packed));
    if (at / block % 50 === 49) await new Promise(resolve => setTimeout(resolve));   // let the page breathe
  }
  parts.push(new Uint8Array(encoder.flush()));
  return new Blob([id3(tags), ...parts], {type: 'audio/mpeg'});
}
const plain = text => [...text].map(letter => letter.charCodeAt(0) & 255);
const wide = text => [255, 254, ...[...String(text)].join('').split('').flatMap(letter => [letter.charCodeAt(0) & 255, letter.charCodeAt(0) >> 8])];
function id3({title, comment, cover, seconds}) {
  const frame = (name, body) => [...plain(name), ...[24, 16, 8, 0].map(by => body.length >>> by & 255), 0, 0, ...body];
  const frames = [title && frame('TIT2', [1, ...wide(title)]), comment && frame('COMM', [1, ...plain('eng'), 255, 254, 0, 0, ...wide(comment)]), seconds && frame('TLEN', [0, ...plain(String(Math.round(seconds * 1000)))]),
    cover && frame('APIC', [0, ...plain(cover.type), 0, 3, 0, ...cover.bytes])].filter(Boolean).flat();
  return new Uint8Array([0x49, 0x44, 0x33, 3, 0, 0, ...[21, 14, 7, 0].map(by => frames.length >> by & 127), ...frames]);
}

// ---- FLAC, exact to the last bit -----------------------------------------------------------
const table = (top, by, size) => Array.from({length: 256}, (_, byte) => { let value = byte << size - 8; for (let turn = 0; turn < 8; turn++) value = value & top ? value << 1 ^ by : value << 1; return value & (size === 8 ? 255 : 65535); });
const CRC8 = table(0x80, 0x07, 8), CRC16 = table(0x8000, 0x8005, 16), BLOCK = 4096;
class Bits {
  constructor(room) { this.bytes = new Uint8Array(room); this.at = 0; this.held = 0; this.count = 0; }
  put(value, bits) { while (bits > 0) { const take = Math.min(bits, 8 - this.count); this.held = this.held << take | value >>> bits - take & (1 << take) - 1; this.count += take; bits -= take; if (this.count === 8) this.flush(); } }
  flush() { if (this.at === this.bytes.length) { const more = new Uint8Array(this.at * 2); more.set(this.bytes); this.bytes = more; } this.bytes[this.at++] = this.held; this.held = 0; this.count = 0; }
  end() { if (this.count) this.put(0, 8 - this.count); }
}
function channel(out, samples, bits) {
  let best = {sum: Infinity}, left = samples;
  for (let order = 0; order <= Math.min(4, samples.length - 1); order++) {   // the fixed predictors: each is the difference of the last
    if (order) left = left.map((value, at) => at ? value - left[at - 1] : 0);
    let sum = 0;
    for (let at = order; at < left.length; at++) sum += Math.abs(left[at]);
    if (sum < best.sum) best = {sum, order, left};
  }
  const {order, left: rest, sum} = best, many = Math.max(1, samples.length - order), rice = Math.min(30, Math.max(0, Math.ceil(Math.log2(Math.max(1, sum / many * 1.4)))));
  out.put(8 + order, 7); out.put(0, 1);
  for (let at = 0; at < order; at++) out.put(samples[at], bits);
  out.put(1, 2); out.put(0, 4); out.put(rice, 5);
  for (let at = order; at < rest.length; at++) {
    const folded = rest[at] < 0 ? -2 * rest[at] - 1 : 2 * rest[at];
    let high = Math.floor(folded / 2 ** rice);
    for (; high >= 24; high -= 24) out.put(0, 24);
    out.put(1, high + 1);
    if (rice) out.put(folded % 2 ** rice, rice);
  }
}
function utf8(value) { if (value < 128) return [value]; const out = []; let limit = 64; while (value >= limit) { out.unshift(128 | value % 64); value = Math.floor(value / 64); limit = limit === 64 ? 32 : limit / 2; } return [256 - limit * 2 | value, ...out]; }
export async function flac(blob) {
  let wav = await wavOf(blob);
  if (!wav) { const sound = await opened(blob); wav = await wavOf(writeWav([0, 1].map(side => sound.getChannelData(Math.min(side, sound.numberOfChannels - 1))), sound.sampleRate)); }
  const {view, start, step, channels, rate, bits} = wav, frames = Math.floor(wav.size / step), wide = bits / 8;
  const read = bits === 16 ? at => view.getInt16(at, true) : at => view.getUint8(at) | view.getUint8(at + 1) << 8 | view.getInt8(at + 2) << 16;
  const out = new Bits(wav.size + 1024);
  for (const letter of 'fLaC') out.put(letter.charCodeAt(0), 8);
  out.put(128, 8); out.put(34, 24); out.put(BLOCK, 16); out.put(BLOCK, 16); out.put(0, 24); out.put(0, 24); out.put(rate, 20); out.put(channels - 1, 3); out.put(bits - 1, 5); out.put(Math.floor(frames / 2 ** 32), 4); out.put(frames >>> 0, 32);
  for (let word = 0; word < 4; word++) out.put(0, 32);
  for (let at = 0, number = 0; at < frames; at += BLOCK, number++) {
    const size = Math.min(BLOCK, frames - at), from = out.at;
    out.put(0xfff8, 16); out.put(7, 4); out.put(0, 4); out.put(channels - 1, 4); out.put(bits === 16 ? 4 : 6, 3); out.put(0, 1);
    for (const byte of utf8(number)) out.put(byte, 8);
    out.put(size - 1, 16);
    out.put(out.bytes.subarray(from, out.at).reduce((crc, byte) => CRC8[crc ^ byte], 0), 8);
    for (let side = 0; side < channels; side++) { const samples = Array.from({length: size}, (_, index) => read(start + (at + index) * step + side * wide)); channel(out, samples, bits); }
    out.end();
    let crc = 0;
    for (let byte = from; byte < out.at; byte++) crc = (crc << 8 ^ CRC16[crc >> 8 ^ out.bytes[byte]]) & 65535;
    out.put(crc, 16);
    if (number % 100 === 99) await new Promise(resolve => setTimeout(resolve));
  }
  return new Blob([out.bytes.subarray(0, out.at)], {type: 'audio/flac'});
}
