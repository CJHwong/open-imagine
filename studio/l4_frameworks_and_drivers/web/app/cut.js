// Cutting clips inside the browser. Every edit is a list of parts: these frames of that clip, one after another.
const library = () => import('/page/vendor/mediabunny.js');   // large, so it comes with the first clip and not with the page

export const FPS = 24;
const RATE = 48000;
const EXTEND_SOURCE = 145;   // the most frames an H3 extend reads
const CUT_LEVEL = 25;        // mean grey change of a hard cut; motion inside a shot stays near 3
const BITS = .5;             // bits per pixel per frame, so a second save shows no loss
const ROOM = .85;            // an encoder may go over the rate it is given

/** Open a clip, use it, and let it go. */
export async function withClip(blob, use) {
  const {ALL_FORMATS, BlobSource, Input, VideoSampleSink} = await library();
  if (!window.VideoDecoder) throw new Error('Open this page over HTTPS or on this machine. This browser cannot work on clips here.');
  const input = new Input({source: new BlobSource(blob), formats: ALL_FORMATS});
  try {
    const track = await input.getPrimaryVideoTrack();
    if (!track || !await track.canDecode()) throw new Error('This browser cannot read that clip.');
    const from = await track.getFirstTimestamp(), sink = new VideoSampleSink(track), seconds = await track.computeDuration() - from;
    return await use({
      width: await track.getDisplayWidth(), height: await track.getDisplayHeight(), seconds, count: Math.round(seconds * FPS),
      /** Frames by number at 24 a second. The middle of a frame's time is asked for, so rounding never lands on its neighbour. */
      async *frames(indexes) {
        const times = indexes.map(index => from + (index + .5) / FPS);
        for await (const sample of sink.samplesAtTimestamps(times)) { try { yield sample; } finally { sample?.close(); } }
      },
    });
  } finally { input.dispose(); }
}
export const range = (start, end) => Array.from({length: Math.max(0, end - start)}, (_, index) => start + index);
export async function soundOf(blob, channels = 2, rate = RATE) {
  try { return await new OfflineAudioContext(channels, 1, rate).decodeAudioData(await blob.arrayBuffer()); }
  catch { return null; }   // a clip with no sound track has nothing to decode
}
/** `fit` is 'contain' (bars), 'cover' (crop) or 'fill'. `sound` replaces the parts' own sound. */
async function compose(parts, [wide, tall], {fit = 'fill', sound, limit = Infinity} = {}) {
  const {AudioBufferSource, BufferTarget, CanvasSource, Mp4OutputFormat, Output, canEncodeAudio, canEncodeVideo} = await library();
  const size = [wide, tall].map(side => side - side % 2), canvas = new OffscreenCanvas(...size), pen = canvas.getContext('2d', {alpha: false}), total = parts.reduce((sum, part) => sum + part.end - part.start, 0);
  const heard = sound === undefined ? await Promise.all(parts.map(part => soundOf(part.blob))) : [sound], any = heard.some(Boolean), bits = Math.min(Math.max(4e6, size[0] * size[1] * FPS * BITS), limit * 8 * ROOM / (total / FPS) - (any ? 192e3 : 0));
  if (!await canEncodeVideo('avc', {width: size[0], height: size[1], bitrate: bits})) throw new Error('This browser cannot save MP4 clips. Use Chrome, Edge or Safari.');
  const output = new Output({format: new Mp4OutputFormat({fastStart: 'in-memory'}), target: new BufferTarget()}), film = new CanvasSource(canvas, {codec: 'avc', bitrate: bits, keyFrameInterval: 1});
  output.addVideoTrack(film, {frameRate: FPS});
  const track = any && new AudioBufferSource({codec: await canEncodeAudio('aac', {numberOfChannels: 2, sampleRate: RATE, bitrate: 192e3}) ? 'aac' : 'opus', bitrate: 192e3});
  if (track) output.addAudioTrack(track);
  try {
    await output.start();
    if (track) { await track.add(lay(parts, heard, total, sound !== undefined)); track.close(); }
    let at = 0;
    for (const part of parts) await withClip(part.blob, async clip => {
      for await (const sample of clip.frames(range(part.start, part.end))) {
        if (sample) paint(pen, sample, size, fit);   // past the end, the last frame holds
        await film.add(at++ / FPS, 1 / FPS);
      }
    });
    await output.finalize();
  } catch (error) { await output.cancel().catch(() => {}); throw error; }
  return new Blob([output.target.buffer], {type: 'video/mp4'});
}
function paint(pen, sample, [wide, tall], fit) {
  const {displayWidth: width, displayHeight: height} = sample, scales = [wide / width, tall / height], scale = fit === 'cover' ? Math.max(...scales) : Math.min(...scales);
  const [across, down] = fit === 'fill' ? [wide, tall] : [width * scale, height * scale];
  pen.fillRect(0, 0, wide, tall);
  sample.draw(pen, (wide - across) / 2, (tall - down) / 2, across, down);
}
/** One sound track for the whole clip: each part's own sound in its place, silence where it has none. */
function lay(parts, heard, total, whole) {
  const out = new AudioBuffer({numberOfChannels: 2, length: Math.round(total / FPS * RATE), sampleRate: RATE});
  let at = 0;
  parts.forEach((part, index) => {
    const from = whole ? null : heard[index], samples = frame => Math.round(frame / FPS * RATE);
    if (from) for (const side of [0, 1]) out.copyToChannel(from.getChannelData(Math.min(side, from.numberOfChannels - 1)).subarray(samples(part.start), samples(part.end)), side, samples(at));
    at += part.end - part.start;
  });
  if (whole) for (const side of [0, 1]) out.copyToChannel(heard[0].getChannelData(Math.min(side, heard[0].numberOfChannels - 1)).subarray(0, out.length), side);
  return out;
}
const facts = blob => withClip(blob, ({width, height, count}) => ({size: [width, height], count}));
/** `limit` is the most bytes it may take. */
export async function trim(blob, [from, to], limit) {
  const {size, count} = await facts(blob), start = Math.min(count - 1, Math.round(from * FPS));
  return compose([{blob, start, end: Math.max(start + 1, Math.min(count, Math.round(to * FPS)))}], size, {limit});
}
/** The last part of a clip, as much as an extend reads. */
export async function tail(blob, limit = Infinity) {
  const {size, count} = await facts(blob);
  return count <= EXTEND_SOURCE && blob.size <= limit ? blob : compose([{blob, start: Math.max(0, count - EXTEND_SOURCE), end: count}], size, {limit});
}
export const fit = (blob, size, frames) => compose([{blob, start: 0, end: frames}], size, {fit: 'cover'});
/** A grey clip of so many frames, for a plan that must not see the real one. */
export async function nothing(frames) {
  const {BufferTarget, CanvasSource, Mp4OutputFormat, Output} = await library();
  const canvas = new OffscreenCanvas(256, 256), output = new Output({format: new Mp4OutputFormat({fastStart: 'in-memory'}), target: new BufferTarget()}), film = new CanvasSource(canvas, {codec: 'avc', bitrate: 1e5});
  canvas.getContext('2d').fillRect(0, 0, 256, 256);
  output.addVideoTrack(film, {frameRate: FPS});
  await output.start();
  for (let at = 0; at < frames; at++) await film.add(at / FPS, 1 / FPS);
  await output.finalize();
  return new Blob([output.target.buffer], {type: 'video/mp4'});
}
export async function join(blobs, size) {
  const parts = [];
  for (const blob of blobs) parts.push({blob, start: 0, end: (await facts(blob)).count});
  return compose(parts, size, {fit: 'contain'});
}
/** The parent with frames `first` up to `resume` replaced by the start of `fresh`. The parent's sound stays whole. */
export async function splice(parent, fresh, first, resume) {
  const {size, count} = await facts(parent), parts = [{blob: parent, start: 0, end: first}, {blob: fresh, start: 0, end: resume - first}, {blob: parent, start: resume, end: count}];
  return compose(parts.filter(part => part.end > part.start), size, {sound: await soundOf(parent)});
}
export function cuts(blob) {
  return withClip(blob, async clip => {
    const [wide, tall] = [36, 64], pen = new OffscreenCanvas(wide, tall).getContext('2d', {willReadFrequently: true}), change = [];
    pen.imageSmoothingQuality = 'high';
    let last = null;
    for await (const sample of clip.frames(range(0, clip.count))) {
      if (!sample) continue;
      sample.draw(pen, 0, 0, wide, tall);
      const {data} = pen.getImageData(0, 0, wide, tall), grey = Float32Array.from({length: wide * tall}, (_, at) => .299 * data[at * 4] + .587 * data[at * 4 + 1] + .114 * data[at * 4 + 2]);
      if (last) change.push(grey.reduce((sum, level, at) => sum + Math.abs(level - last[at]), 0) / grey.length);
      last = grey;
    }
    const usual = [...change].sort((a, b) => a - b)[change.length >> 1] || 0;
    return {frames: clip.count, cuts: change.flatMap((level, index) => level > Math.max(CUT_LEVEL, 5 * usual) ? [index + 1] : [])};
  });
}
/** An H.264 header with "BT.601 matrix" written into its first parameter set, or null when it is already labelled or laid out another way. */
function labelled(header) {
  const length = header[6] << 8 | header[7], unit = header.subarray(8, 8 + length), plain = [];
  unit.forEach((byte, at) => { if (!(byte === 3 && at > 1 && !unit[at - 1] && !unit[at - 2])) plain.push(byte); });   // drop the escape bytes
  let bits = plain.map(byte => byte.toString(2).padStart(8, '0')).join(''), at = 32;
  const take = count => parseInt(bits.slice(at, at += count), 2), number = () => { let zeros = 0; while (bits[at] === '0' && zeros < 32) { zeros++; at++; } return take(zeros + 1) - 1; };
  number();
  if ([100, 110, 122, 244].includes(plain[1])) { if (number() === 3) take(1); number(); number(); take(1); if (take(1)) return null; }
  number();
  const order = number();
  if (order === 1) return null;
  if (order === 0) number();
  number(); take(1); number(); number();
  if (!take(1)) take(1);
  take(1);
  if (take(1)) for (let side = 0; side < 4; side++) number();
  if (!take(1)) return null;   // no room for a label
  if (take(1) && take(8) === 255) take(32);
  if (take(1)) take(1);
  if (bits[at] !== '0') return null;   // it has one already
  const end = bits.lastIndexOf('1'), number8 = value => value.toString(2).padStart(8, '0');
  bits = `${bits.slice(0, at)}110101${number8(1)}${number8(1)}${number8(6)}${bits.slice(at + 1, end)}1`;
  bits = bits.padEnd(Math.ceil(bits.length / 8) * 8, '0');
  const fresh = [];
  for (let from = 0; from < bits.length; from += 8) { const byte = parseInt(bits.slice(from, from + 8), 2); if (byte <= 3 && fresh.length > 1 && !fresh.at(-1) && !fresh.at(-2)) fresh.push(3); fresh.push(byte); }
  return new Uint8Array([...header.subarray(0, 6), fresh.length >> 8, fresh.length & 255, ...fresh, ...header.subarray(8 + length)]);
}
/** The server writes BT.601 colour and does not say so, and a browser then guesses BT.709. This adds the label. The picture and sound are copied as they are. */
export async function label(blob) {
  const {ALL_FORMATS, BlobSource, BufferTarget, EncodedAudioPacketSource, EncodedPacketSink, EncodedVideoPacketSource, Input, Mp4OutputFormat, Output} = await library();
  const input = new Input({source: new BlobSource(blob), formats: ALL_FORMATS});
  try {
    const film = await input.getPrimaryVideoTrack(), sound = await input.getPrimaryAudioTrack(), config = await film.getDecoderConfig();
    const description = await film.getCodec() === 'avc' && labelled(new Uint8Array(ArrayBuffer.isView(config.description) ? config.description.buffer.slice(config.description.byteOffset, config.description.byteOffset + config.description.byteLength) : config.description));
    if (!description) return blob;
    const output = new Output({format: new Mp4OutputFormat({fastStart: 'in-memory'}), target: new BufferTarget()}), copies = [[film, new EncodedVideoPacketSource(await film.getCodec()), {...config, description, colorSpace: {primaries: 'bt709', transfer: 'bt709', matrix: 'smpte170m', fullRange: false}}]];
    output.addVideoTrack(copies[0][1]);
    if (sound) { copies.push([sound, new EncodedAudioPacketSource(await sound.getCodec()), await sound.getDecoderConfig()]); output.addAudioTrack(copies[1][1]); }
    await output.start();
    await Promise.all(copies.map(async ([track, source, decoderConfig]) => { for await (const packet of new EncodedPacketSink(track).packets()) await source.add(packet, {decoderConfig}); source.close(); }));
    await output.finalize();
    return new Blob([output.target.buffer], {type: 'video/mp4'});
  } finally { input.dispose(); }
}
