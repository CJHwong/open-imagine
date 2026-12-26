// Playing the timeline and saving it. Both use the same list of sounds and the same title drawing, so the export is what you heard and saw.
import {likeClips} from './label.js';
import {soundOf, withClip} from '../cut.js';
import {FPS, end, linesOf, placed} from './project.js';
import {filterOf, joinOf, paint, strengthAt, tintOf, transformOf} from './finish.js';

const RATE = 48000, PEAK = .87;   // -1.2 dB, so the true peak stays under the delivery limit of -1
const heard = new Map();
/** The decoded sound of a project file, or null when it has none. */
export async function sound(project, path) {
  const media = await project.media(path);
  if (!media) return null;
  const key = `${path}:${media.stamp}`;
  if (!heard.has(key)) heard.set(key, soundOf(media.blob));
  return heard.get(key);
}
/** Every sound in the film: where it starts, which part of the file plays, and how loud. */
export function voices(project) {
  const list = [];
  for (const segment of project.edit.shots) {
    const from = segment.clip_in || 0, speed = segment.speed || 1;
    if (!segment.clip) continue;
    const {shots} = project.edit, join = joinOf(shots, segment), next = shots[shots.indexOf(segment) + 1], over = next && joinOf(shots, next)?.before === segment ? joinOf(shots, next).seconds : 0;
    list.push({path: segment.clip, at: segment.start, from, length: segment.duration + over, speed, gain: segment.gain ?? 1, fade_in: join?.seconds, fade_out: over || segment.fade_out});
  }
  for (const {line, start, from} of placed(project, () => 60)) if (line.audio && !line.in_clip) list.push({path: line.audio, at: start, from, length: Infinity, speed: 1, gain: line.gain ?? 1});
  for (const one of project.edit.sounds) list.push({path: one.path, at: one.at, from: one.from || 0, length: one.duration ?? Infinity, speed: 1, gain: one.gain ?? 1, fade_in: one.fade_in, fade_out: one.fade_out, dips: one.dips});
  return list;
}
const CLICK = .008, DIP = .3, INTO = .25, AFTER = .4;   // a cut without a click; how far music goes down under speech, and how fast
/** When someone speaks: the recorded lines of the shots, and every voice that is placed like a sound. */
async function speech(project) {
  const long = new Map(), length = async path => (await sound(project, path))?.duration || 0;
  for (const {audio} of project.edit.shots.flatMap(segment => linesOf(project.shot(segment.id)))) if (audio && !long.has(audio)) long.set(audio, await length(audio));
  const lines = placed(project, line => long.get(line.audio) || 0).filter(({line}) => line.audio).map(({start, duration}) => [start, start + duration]);
  const voiced = project.edit.sounds.filter(one => one.speech).map(async one => [one.at, one.at + Math.min(one.duration ?? Infinity, await length(one.path) - (one.from || 0))]);
  return [...lines, ...await Promise.all(voiced)];
}
/** The level of one sound at a moment of the film, and the moments where it bends. */
function levels({at, gain, fade_in, fade_out, dips}, length, talk) {
  const rise = Math.max(CLICK, fade_in || 0), fall = Math.max(CLICK, fade_out || 0), stop = at + length, share = value => Math.max(0, Math.min(1, value)), under = dips ? talk : [];
  const bends = [at, at + rise, stop - fall, stop, ...under.flatMap(([from, to]) => [from - INTO, from, to, to + AFTER])].filter(time => time >= at && time <= stop).sort((one, two) => one - two);
  const dip = time => under.reduce((level, [from, to]) => Math.min(level, 1 - (1 - DIP) * share(Math.min((time - from + INTO) / INTO, (to + AFTER - time) / AFTER))), 1);
  return {bends, at: time => gain * share((time - at) / rise) * share((stop - time) / fall) * dip(time)};
}
/** Set every sound going from `time`, on a live context or an offline one. */
async function schedule(project, context, into, time, zero) {
  const talk = await speech(project);
  const ready = await Promise.all(voices(project).map(async voice => [voice, await sound(project, voice.path)])), going = [];
  for (const [voice, buffer] of ready) {
    if (!buffer || !voice.gain) continue;
    const skip = Math.max(0, time - voice.at), from = voice.from + skip * voice.speed, length = Math.min(voice.length - skip, (buffer.duration - from) / voice.speed, project.length - Math.max(time, voice.at));
    if (length <= 0) continue;
    const source = context.createBufferSource(), level = context.createGain();
    Object.assign(source, {buffer}); source.playbackRate.value = voice.speed;
    source.connect(level).connect(into);
    const begins = Math.max(time, voice.at), bend = levels(voice, begins + length - voice.at, talk);
    going.push(() => {
      const film = zero() - time;
      level.gain.setValueAtTime(bend.at(begins), film + begins);
      for (const moment of bend.bends) if (moment > begins) level.gain.linearRampToValueAtTime(bend.at(moment), film + moment);
      source.start(film + begins, from, length * voice.speed);
    }, source);
  }
  going.filter(one => typeof one === 'function').forEach(start => start());
  return going.filter(one => typeof one !== 'function');
}
// ---- Titles --------------------------------------------------------------------------------------------
const SIZES = {small: .045, medium: .075, large: .12}, PLACES = {top: .16, middle: .5, bottom: .9};
/** How far down the frame a title stands. In a tall frame a phone app writes its own words over the lowest fifth. */
const levelOf = (place, wide, tall) => tall * (place === 'bottom' && tall > wide ? .76 : PLACES[place]);
/** `still`: the film stands, so a title shows whole, also at its first moment, where it only begins to appear. */
export async function drawTitles(project, pen, time, wide, tall, still) {
  for (const title of project.edit.titles.filter(one => one.start <= time && time < one.end)) {
    if (title.image) { const media = project.files.get(title.image) || await project.media(title.image); if (media) { media.picture ??= await createImageBitmap(media.blob); pen.drawImage(media.picture, 0, 0, wide, tall); } continue; }
    const high = SIZES[title.size || 'medium'] * Math.min(wide, tall) * 1.2, lines = ((still && project.typing?.key === title._key ? project.typing.text : title.text) || '').split('\n'), fade = still ? 1 : Math.min(1, (time - title.start) / .25 + .04, (title.end - time) / .25);
    pen.save();
    pen.globalAlpha = Math.max(0, fade);
    pen.font = `600 ${high}px system-ui, -apple-system, "Segoe UI", sans-serif`;
    pen.textAlign = 'center'; pen.textBaseline = 'middle'; pen.fillStyle = '#fff'; pen.shadowColor = '#000000a0'; pen.shadowBlur = high * .3;
    lines.forEach((line, index) => pen.fillText(line, wide / 2, levelOf(title.place || 'middle', wide, tall) + (index - (lines.length - 1) / 2) * high * 1.2, wide * .92));
    pen.restore();
  }
}
// ---- The player ------------------------------------------------------------------------------------------
/** Until a shot is filmed, its first picture stands in for it, so the film can be watched from the start. */
export const stillOf = (project, segment) => segment.clip ? '' : project.shot(segment.id)?.start_picture || '';
export class Player {
  constructor(project, screen, moved) {
    Object.assign(this, {project, screen, moved, time: 0, playing: false, films: new Map()});
    this.over = Object.assign(document.createElement('canvas'), {className: 'titles'});
    screen.append(this.over);
    new ResizeObserver(() => { if (!this.playing) this.titles(); }).observe(screen);
    this.context = new AudioContext({sampleRate: RATE});
    this.master = this.context.createGain();
    this.master.connect(this.context.destination);
  }
  at(time) { return this.project.edit.shots.find(segment => segment.start <= time + 1e-4 && time + 1e-4 < end(segment)); }
  async film(segment) {
    let held = this.films.get(segment._key);
    if (held && this.playing && held.media.path === (segment.clip || stillOf(this.project, segment))) return held.node;   // no disk on every frame
    const path = segment.clip || stillOf(this.project, segment), media = path && await this.project.media(path);
    if (!media) return null;
    if (held?.media !== media) {
      held?.box.remove();
      const node = segment.clip ? Object.assign(document.createElement('video'), {muted: true, playsInline: true, preload: 'auto', src: media.url}) : Object.assign(document.createElement('img'), {src: media.url, alt: ''});
      const box = Object.assign(document.createElement('div'), {className: 'layer'}), tint = document.createElement('i');
      box.append(node, tint);
      this.screen.prepend(box);
      held = {media, node, box, tint};
      this.films.set(segment._key, held);
      if (segment.clip) node.currentTime = (segment.clip_in || 0) + .5 / FPS;
    }
    return held.node;
  }
  tidy(near) { for (const [key, held] of this.films) if (!near.includes(key)) { if (held.node.pause) { held.node.pause(); held.node.removeAttribute('src'); held.node.load(); } held.box.remove(); this.films.delete(key); } }
  /** Show the frame at the playhead. While it plays, a clip runs by itself and is only nudged when it drifts. */
  async draw() {
    const turn = this.turn = (this.turn || 0) + 1, shots = this.project.edit.shots, segment = this.at(this.time), index = shots.indexOf(segment), next = segment ? shots[index + 1] : shots.find(one => one.start > this.time), join = segment && joinOf(shots, segment), before = join?.before && this.time - segment.start < join.seconds ? join.before : null, seen = one => one?.clip || one && stillOf(this.project, one), close = [segment, before, next].filter(seen);
    await Promise.all(close.map(one => this.film(one)));
    if (turn !== this.turn) return;
    this.tidy(close.map(one => one._key));
    const on = [segment, before].filter(one => one && this.films.has(one._key));
    for (const [key, held] of this.films) { const shown = on.some(one => one._key === key); held.box.classList.toggle('on', shown); if (!shown) held.node.pause?.(); }
    on.forEach(one => this.show(one, one === before));
    this.screen.classList.toggle('empty', !on.length);
    await this.titles();
  }
  /** Dress one clip as its shot is finished, and keep it at its frame. `under` is the shot a dissolve comes out of. */
  show(segment, under) {
    const {node: mine, box, tint} = this.films.get(segment._key), {shots} = this.project.edit, share = Math.min(1, (this.time - segment.start) / segment.duration);
    box.style.zIndex = under ? 0 : 1;
    box.style.opacity = under ? 1 : strengthAt(shots, segment, this.time);
    mine.style.filter = filterOf(segment.look); mine.style.transform = transformOf(segment.framing, share); tint.style.background = tintOf(segment.look);
    if (segment.clip) {
      const speed = segment.speed || 1, want = (segment.clip_in || 0) + (this.time - segment.start) * speed + .5 / FPS;
      if (this.playing) {
        mine.playbackRate = speed;
        if (mine.paused) { if (Math.abs(mine.currentTime - want) > .06) mine.currentTime = want; mine.play().catch(error => { if (error.name !== 'AbortError') console.warn(error); }); }
        else if (Math.abs(mine.currentTime - want) > .12) mine.currentTime = want;
      } else { mine.pause(); if (Math.abs(mine.currentTime - want) > .001) mine.currentTime = want; }
    }
  }
  async titles() {
    const {clientWidth: wide, clientHeight: tall} = this.over;
    if (!wide) return;
    const scale = devicePixelRatio;
    if (this.over.width !== Math.round(wide * scale)) this.over.width = Math.round(wide * scale);
    if (this.over.height !== Math.round(tall * scale)) this.over.height = Math.round(tall * scale);
    const pen = this.over.getContext('2d');
    pen.clearRect(0, 0, this.over.width, this.over.height);
    await drawTitles(this.project, pen, this.time, this.over.width, this.over.height, !this.playing);
  }
  seek(time) {
    this.time = Math.max(0, Math.min(Math.round(time * FPS) / FPS, this.project.length));
    this.moved(this.time);
    if (this.playing) return this.restart();
    return this.draw();
  }
  async play() {
    if (this.playing || !this.project.length) return;
    if (this.time >= this.project.length - 1 / FPS) this.time = 0;
    this.playing = true;
    await this.context.resume();
    await this.restart();
    const tick = () => {
      if (!this.playing) return;
      if (this.zero !== null) {
        this.time = Math.max(this.began, this.began + this.context.currentTime - this.zero - (this.context.outputLatency || 0));
        if (this.time >= this.project.length) { this.time = this.project.length; this.pause(); return; }
        this.moved(this.time);
        this.draw();
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    this.moved(this.time);
  }
  async restart() {
    this.hush();
    const turn = this.starting = (this.starting || 0) + 1, began = this.time;
    this.zero = null;
    let zero;
    const going = await schedule(this.project, this.context, this.master, began, () => zero ??= this.context.currentTime + .06);
    if (turn !== this.starting || !this.playing) { going.forEach(source => source.stop()); return; }
    Object.assign(this, {going, began, zero: zero ?? this.context.currentTime + .06});
  }
  hush() { (this.going || []).forEach(source => source.stop()); this.going = []; }
  /** One stretch of the film, and stop there. */
  pause() { this.playing = false; this.hush(); this.time = Math.min(this.project.length, Math.round(this.time * FPS) / FPS); this.moved(this.time); return this.draw(); }
  close() { this.playing = false; this.hush(); this.tidy([]); this.over.remove(); this.context.close(); }
}
// ---- Export -----------------------------------------------------------------------------------------------
/** The whole film as one MP4. `said` hears the share that is done and may throw to stop it. */
export async function render(project, [wide, tall], said) {
  const {AudioBufferSource, BufferTarget, CanvasSource, Mp4OutputFormat, Output, canEncodeAudio} = await import('/page/vendor/mediabunny.js');   // only an export needs it
  const empty = project.edit.shots.find(segment => !segment.clip);
  if (empty) throw new Error(`${empty.id} is still empty. Make it or delete it, then export.`);
  const total = Math.round(project.length * FPS);
  if (!total) throw new Error('The timeline is empty.');
  const canvas = new OffscreenCanvas(wide, tall), pen = canvas.getContext('2d', {alpha: false}), layer = new OffscreenCanvas(wide, tall), brush = layer.getContext('2d', {alpha: false}), {shots} = project.edit, bits = Math.max(6e6, wide * tall * FPS * .4);
  const mix = new OfflineAudioContext(2, Math.ceil(total / FPS * RATE), RATE);
  await schedule(project, mix, mix.destination, 0, () => 0);
  const mixed = await mix.startRendering(), loud = [0, 1].reduce((most, side) => mixed.getChannelData(side).reduce((peak, level) => Math.max(peak, Math.abs(level)), most), 0);
  if (loud > PEAK) for (const side of [0, 1]) { const data = mixed.getChannelData(side); for (let at = 0; at < data.length; at++) data[at] *= PEAK / loud; }
  const output = new Output({format: new Mp4OutputFormat({fastStart: 'in-memory'}), target: new BufferTarget()}), film = new CanvasSource(canvas, {codec: 'avc', bitrate: bits, keyFrameInterval: 1,
    onEncodedPacket(_, meta) { if (meta?.decoderConfig) meta.decoderConfig = likeClips(meta.decoderConfig); }});
  const track = new AudioBufferSource({codec: await canEncodeAudio('aac', {numberOfChannels: 2, sampleRate: RATE, bitrate: 256e3}) ? 'aac' : 'opus', bitrate: 256e3});
  output.addVideoTrack(film, {frameRate: FPS}); output.addAudioTrack(track);
  try {
    await output.start();
    await track.add(mixed); track.close();
    let at = 0;
    const dress = (sample, segment, time) => paint(brush, segment, Math.min(1, (time - segment.start) / segment.duration), [wide, tall], [sample.displayWidth, sample.displayHeight], (into, ...box) => sample.draw(into, ...box));
    const put = async (sample, segment, under) => {
      pen.globalAlpha = 1; pen.fillStyle = '#000'; pen.fillRect(0, 0, wide, tall);
      if (under) { pen.drawImage(under, 0, 0); under.close(); }
      if (sample) { dress(sample, segment, at / FPS); pen.globalAlpha = strengthAt(shots, segment, at / FPS); pen.drawImage(layer, 0, 0); pen.globalAlpha = 1; }
      await drawTitles(project, pen, at / FPS, wide, tall);
      await film.add(at++ / FPS, 1 / FPS);
      if (at % 12 === 0) said(at / total);
    };
    let tail = [];   // the pictures of the shot before that a dissolve still shows
    for (const segment of shots) {
      const start = Math.round(segment.start * FPS), stop = Math.round(end(segment) * FPS), from = (segment.clip_in || 0) * FPS, speed = segment.speed || 1;
      while (at < start) await put(null);
      const media = await project.media(segment.clip, true);
      if (!media) throw new Error(`${segment.clip} is missing from the folder.`);
      const next = shots[shots.indexOf(segment) + 1], join = next && joinOf(shots, next), over = join?.before ? Math.round(join.seconds * FPS) : 0, under = tail;
      tail = [];
      await withClip(media.blob, async clip => {
        let index = 0;
        for await (const sample of clip.frames(Array.from({length: stop - at + over}, (_, step) => Math.min(clip.count - 1, Math.round(from + step * speed))))) {
          if (at < stop) await put(sample, segment, under[index]);
          else { dress(sample, segment, (stop + tail.length) / FPS); tail.push(await createImageBitmap(layer)); }
          index++;
        }
      });
    }
    while (at < total) await put(null);
    await output.finalize();
  } catch (error) { await output.cancel().catch(() => {}); throw error; }
  return new Blob([output.target.buffer], {type: 'video/mp4'});
}
