// The timeline: one picture track that lines hang from, titles above it, sounds below it.
import {facesOf, madeWith} from './uses.js';
import {tip} from '../tips.js';
import {attempt, el, icon} from './dom.js';
import {NOTES} from './notes.js';
import {strip} from '../media.js';
import {FPS, end, placed, snap} from './project.js';
import {sound} from './play.js';
import {stepping, picture, poster, titleOf, usesOf, wordsOf} from './panels.js';
import {looksIn, selectedOf} from './project.js';

// The lanes share one height, so a first title or a second sound never changes the size of the picture and the box above.
const LANES = {titles: 26, subtitles: 22, lines: 26, sound: 34}, ROOM = innerHeight > 760 ? 180 : 150, SHOTS = [62, 124], TAG = 22, SHORTEST = 6 / FPS, NEAR = 8;
const strips = new Map();
async function stripOf(project, path) {
  const media = await project.media(path);
  if (!media) return null;
  const key = `${path}:${media.stamp}`;
  if (!strips.has(key)) strips.set(key, strip(media.blob).then(createImageBitmap).catch(error => { console.warn('No filmstrip:', error.message); return null; }));
  return strips.get(key);
}
const size = (canvas, wide, tall) => { const scale = Math.min(devicePixelRatio, 8000 / Math.max(1, wide)); canvas.width = Math.max(1, Math.round(wide * scale)); canvas.height = Math.round(tall * scale); const pen = canvas.getContext('2d'); pen.scale(scale, scale); return pen; };
function drawWave(canvas, buffer, from, seconds, wide, tall, speed = 1) {
  const pen = size(canvas, wide, tall), samples = buffer.getChannelData(0), step = seconds * speed * buffer.sampleRate / wide;
  pen.fillStyle = getComputedStyle(canvas).color;
  for (let x = 0; x < wide; x += 2) {
    const start = Math.floor(from * buffer.sampleRate + x * step), stop = Math.min(samples.length, start + step * 2);
    let most = 0;
    for (let at = start; at < stop; at += 16) most = Math.max(most, Math.abs(samples[at]));
    const high = Math.max(1, most * (tall - 2));
    pen.fillRect(x, (tall - high) / 2, 1.2, high);
  }
}
export class Timeline {
  constructor(root, project, acts) {
    Object.assign(this, {root, project, acts, scale: 60, ripple: localStorage.editorRipple !== 'off', snapping: localStorage.editorSnap !== 'off'});
    this.ruler = el('canvas', {className: 'ruler'}); this.lanes = el('div', {className: 'lanes'}); this.head = el('div', {className: 'playhead'}); this.guide = el('div', {className: 'guide', hidden: true});
    this.space = el('div', {className: 'space'}, this.ruler, this.lanes, this.guide, this.head);
    this.scroll = el('div', {className: 'scroll', tabIndex: 0, 'aria-label': 'Timeline'}, this.space);
    this.names = el('div', {className: 'names'});
    root.replaceChildren(this.names, this.scroll);
    this.ruler.onpointerdown = event => { if (!event.button && !event.ctrlKey) this.scrub(event); };
    this.scroll.onpointerdown = event => { if (event.button || event.ctrlKey) return; if (event.target === this.scroll || event.target === this.space || event.target.classList.contains('lane')) { acts.select(null); this.scrub(event); } };
    this.scroll.onwheel = event => { if ((event.ctrlKey || event.metaKey) && !this.acts.watching) { event.preventDefault(); this.zoom(this.scale * Math.exp(-event.deltaY * .008), event.clientX); } };
    this.scroll.onscroll = () => this.drawRuler();
    this.resizer = new ResizeObserver(() => this.draw());
    this.resizer.observe(this.scroll);
  }
  close() { this.resizer.disconnect(); this.root.replaceChildren(); }
  time(event) { return (event.clientX - this.space.getBoundingClientRect().left) / this.scale; }
  zoom(scale, at) {
    const box = this.scroll.getBoundingClientRect(), x = at === undefined ? this.playX() - this.scroll.scrollLeft : at - box.left, held = (this.scroll.scrollLeft + x) / this.scale;
    this.scale = Math.min(480, Math.max(4, scale));
    this.draw();
    this.scroll.scrollLeft = held * this.scale - x;
    this.acts.zoomed(this.scale);
  }
  fit() { this.scale = Math.min(200, Math.max(4, (this.scroll.clientWidth - 90) / Math.max(4, this.project.length))); this.scroll.scrollLeft = 0; this.draw(); this.acts.zoomed(this.scale); }
  playX() { return (this.now || 0) * this.scale; }
  move(time, follow) {
    this.now = time;
    this.head.style.transform = `translateX(${this.playX()}px)`;
    const view = this.scroll, x = this.playX();
    if (follow && (x > view.scrollLeft + view.clientWidth - 24 || x < view.scrollLeft)) view.scrollLeft = x - 60;
  }
  scrub(event) {
    const go = one => this.acts.seek(this.near(this.time(one), [], true));
    go(event);
    this.drag(event, go);
  }
  drag(event, move, drop = () => {}) {
    const stop = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', done); removeEventListener('pointercancel', done); this.guide.hidden = true; };
    const done = one => { stop(); drop(one); };
    addEventListener('pointermove', move); addEventListener('pointerup', done); addEventListener('pointercancel', done);
  }
  /** The closest edge within reach, else the frame itself. */
  near(time, skip = [], quiet = false) {
    this.stuck = false;
    if (!this.snapping) return Math.max(0, snap(time));
    const {shots, titles, sounds} = this.project.edit;
    const edges = [0, ...quiet ? [] : [this.now], ...shots.filter(one => !skip.includes(one._key)).flatMap(one => [one.start, end(one)]), ...titles.filter(one => !skip.includes(one._key)).flatMap(one => [one.start, one.end]), ...sounds.filter(one => !skip.includes(one._key)).map(one => one.at), ...this.beats(skip)];
    const best = edges.reduce((found, edge) => Math.abs(edge - time) < Math.abs(found - time) ? edge : found, Infinity);
    const hit = Math.abs(best - time) * this.scale < NEAR;
    this.stuck = hit;
    this.guide.hidden = !hit || quiet;
    if (hit) this.guide.style.transform = `translateX(${best * this.scale}px)`;
    return Math.max(0, hit ? best : snap(time));
  }
  /** The beats of the music, as places in the film. They count while they are far enough apart to aim at. */
  beats(skip = []) {
    return this.project.edit.sounds.filter(one => !skip.includes(one._key)).flatMap(one => { const found = this.measured.get(one.path) || [], from = one.from || 0, stop = from + (one.duration ?? Infinity); return found.length > 1 && (found[1] - found[0]) * this.scale > NEAR * 2.5 ? found.filter(beat => beat >= from && beat < stop).map(beat => one.at + beat - from) : []; });
  }
  measured = new Map();
  gaps() {
    const found = [];
    let at = 0;
    for (const segment of this.project.edit.shots) { if (segment.start - at > 1.5 / FPS) found.push({start: at, duration: segment.start - at}); at = Math.max(at, end(segment)); }
    return found;
  }

  // ---- Drawing ---------------------------------------------------------------------------------------------
  draw() {
    const {project} = this, {shots, titles, sounds} = project.edit, named = titles.filter(one => !one.subtitle), spokenText = titles.filter(one => one.subtitle), picked = this.acts.picked(), {watching} = this.acts;
    if (watching) this.scale = Math.max(1, this.scroll.clientWidth / Math.max(1, project.length));   // the whole film, edge to edge
    const wide = watching ? this.scroll.clientWidth : Math.max(this.scroll.clientWidth, project.length * this.scale + 240);
    this.space.style.width = `${wide}px`;
    const rows = [];
    for (const one of [...sounds].sort((a, b) => a.at - b.at)) { const stop = one.at + (one.duration ?? this.known.get(one.path) ?? 5); let row = rows.findIndex(free => free <= one.at + 1e-3); if (row < 0) row = rows.push(0) - 1; rows[row] = stop; one._row = row; }
    const depth = rows.length, spoken = placed(project, one => this.known.get(one.audio) || Math.max(.8, (one.line || '').length * .06));
    const name = (glyph, words, tall) => el('div', {style: `height:${tall}px`}, icon(glyph), el('span', {}, words));
    const block = (one, kind, start, duration, ...inside) => { const node = el('div', {className: `block ${kind}`, data: {type: kind, key: one._key}, role: 'button', tabIndex: -1, style: `left:${start * this.scale}px;width:${Math.max(3, duration * this.scale - 1)}px`}, ...inside); node.classList.toggle('picked', picked?.key === one._key && picked?.type === kind); return node; };
    const taken = (named.length ? LANES.titles : 0) + (spokenText.length ? LANES.subtitles : 0) + (spoken.length ? LANES.lines : 0) + depth * LANES.sound;
    this.pictureHigh = Math.max(SHOTS[0], Math.min(SHOTS[1], ROOM - taken));
    if (watching) this.pictureHigh = 96;
    this.lanes.style.minHeight = watching ? 0 : `${ROOM}px`;
    this.names.replaceChildren(...[el('div', {className: 'corner'}), named.length ? name('title', 'Titles', LANES.titles) : null, spokenText.length ? name('text', 'Subtitles', LANES.subtitles) : null, name('film-next', 'Shots', this.pictureHigh), spoken.length ? name('voice', 'Lines', LANES.lines) : null, ...Array.from({length: rows.length}, (_, index) => index ? el('div', {style: `height:${LANES.sound}px`}) : name('music', 'Sound', LANES.sound))].filter(Boolean));
    const handles = () => watching ? [] : [el('i', {className: 'edge left'}), el('i', {className: 'edge right'})];

    const textLane = (list, tall) => el('div', {className: 'lane', style: `height:${tall}px`}, ...list.map(one => { const node = block(one, 'title', one.start, one.end - one.start, el('span', {translate: false}, one.text?.replace(/\n/g, ' ') || (one.image ? one.image.split('/').pop().replace(/\.\w+$/, '').replace(/_/g, ' ') : 'Title')), ...handles()); node.onpointerdown = event => this.dragTitle(event, one, node); return node; }));

    const pictureLane = el('div', {className: 'lane', style: `height:${this.pictureHigh}px`}, ...this.gaps().map(gap => { const node = el('button', {type: 'button', className: 'gap', note: 'gap', data: {type: 'gap', start: gap.start, duration: gap.duration}, style: `left:${gap.start * this.scale}px;width:${gap.duration * this.scale - 1}px`, 'aria-label': `Empty, ${gap.duration.toFixed(1)} seconds`}, icon('plus'), gap.duration * this.scale > 150 ? el('span', {}, 'Write a shot here') : null); node.classList.toggle('picked', picked?.type === 'gap' && Math.abs(picked.start - gap.start) < .02); node.onpointerdown = event => { event.stopPropagation(); if (event.button || event.ctrlKey) return; this.acts.select({type: 'gap', ...gap}); this.acts.seek(gap.start); }; return node; }),
      ...shots.map(one => this.shotBlock(one, block, handles)), watching ? '' : this.addButton());

    const lineLane = el('div', {className: 'lane', style: `height:${LANES.lines}px`});
    for (const {segment, line, start, duration} of spoken) {
      const node = block({_key: `${segment._key}:${line.at}`}, 'line', start, duration, el('span', {translate: !line.line}, line.line || 'Empty line'));
      Object.assign(node.dataset, {key: segment._key, shot: segment.id, at: line.at});
      if (line.audio && !this.known.has(line.audio)) sound(project, line.audio).then(buffer => buffer && this.learn(line.audio, buffer.duration));
      node.classList.toggle('silent', !line.audio); tip(node, {name: line.audio ? 'Spoken line' : 'Not recorded yet', words: line.line, text: 'It moves with its shot. Drag it to change when it is said.'});
      node.classList.toggle('picked', picked?.type === 'line' && picked.shot === segment.id && picked.at === line.at);
      node.onpointerdown = event => this.dragLine(event, segment, line, node);
      lineLane.append(node);
    }
    const soundLanes = Array.from({length: depth}, () => el('div', {className: 'lane', style: `height:${LANES.sound}px`}));
    for (const one of sounds) {
      const long = one.duration ?? this.known.get(one.path) ?? 5, node = block(one, 'sound', one.at, long, el('canvas'), el('span', {translate: false}, one.label || titleOf(one.path)), ...handles());
      node.onpointerdown = event => this.dragSound(event, one, node, long);
      soundLanes[one._row].append(node);
      sound(project, one.path).then(buffer => { if (!buffer) return node.classList.add('missing'); this.learn(one.path, buffer.duration); if (!this.measured.has(one.path)) this.measured.set(one.path, buffer.duration > 8 ? this.acts.beats(buffer) : []); if (!node.isConnected) return; drawWave(node.querySelector('canvas'), buffer, one.from || 0, long, node.clientWidth, LANES.sound - 4); this.drawBeats(node.querySelector('canvas'), one); });
    }
    if (watching) this.lanes.replaceChildren(this.pinLane(), pictureLane); else this.lanes.replaceChildren(...named.length ? [textLane(named, LANES.titles)] : [], ...spokenText.length ? [textLane(spokenText, LANES.subtitles)] : [], pictureLane, ...spoken.length ? [lineLane] : [], ...soundLanes);
    this.move(this.now || 0);
    this.drawRuler();
  }
  drawBeats(canvas, one) {
    const pen = canvas.getContext('2d'), ratio = canvas.width / canvas.clientWidth || 1;
    pen.save(); pen.setTransform(ratio, 0, 0, ratio, 0, 0); pen.fillStyle = getComputedStyle(canvas).color; pen.globalAlpha = 1;
    for (const beat of this.beats().filter(beat => beat >= one.at)) pen.fillRect(Math.round((beat - one.at) * this.scale), canvas.clientHeight - 5, 1.5, 5);
    pen.restore();
  }
  known = new Map();   // the lengths of sounds, learned when they are decoded
  learn(path, seconds) { if (Math.abs((this.known.get(path) || 0) - seconds) > .01) { this.known.set(path, seconds); clearTimeout(this.again); this.again = setTimeout(() => this.draw(), 30); } }
  pinLane() {
    const {partner} = this.project, spots = partner.notes().slice(0, 40).map(note => { const segment = this.project.edit.shots.find(one => one.id === note.on), at = segment && segment.start + ((note.clip_second ?? segment.clip_in ?? 0) - (segment.clip_in || 0)) / (segment.speed || 1); return segment && {note, at: Math.max(segment.start, Math.min(at, end(segment)))}; }).filter(Boolean);
    return el('div', {className: 'lane pins'}, ...spots.reverse().map(({note, at}) => { const pin = el('button', {type: 'button', className: 'pin', style: `left:${Math.max(14, Math.min(this.space.clientWidth - 14, at * this.scale))}px`, data: note.answer ? {done: ''} : {}, 'aria-label': note.answer ? 'A note your agent answered' : 'A note for your agent', onpointerdown: event => event.stopPropagation(), onclick: () => this.acts.goTo(note)}, icon(note.answer ? 'check' : 'pen')); tip(pin, {name: note.answer ? 'Answered' : 'Your note', words: note.text}); return pin; }));
  }
  addButton() { return el('button', {type: 'button', className: 'add', style: `left:${Math.max(0, ...this.project.edit.shots.map(end)) * this.scale + 6}px`, note: 'add', 'aria-label': 'Add an empty shot at the end', onpointerdown: event => event.stopPropagation(), onclick: () => this.acts.addShot()}, icon('plus')); }
  shotBlock(one, block, handles) {
    const {project} = this, shot = project.shot(one.id), version = project.versionOf(one), job = this.acts.jobFor(one), wide = Math.max(3, one.duration * this.scale - 1);
    const fresh = shot?.versions?.some(take => take.video && project.isNew(shot, take));
    const words = wordsOf(shot, version), says = words || (one.clip ? one.id : 'Write this shot'), faces = one.clip ? facesOf(madeWith(project, version, () => this.acts.usesRead())) : shot ? usesOf(shot).flatMap(id => looksIn(shot.production_plan?.looks, project.asset(id)).map(one => poster(one.version))).filter(Boolean) : [];   // a clip shows what it was made with, a plan shows what it is tied to
    const saying = job => job.state === 'failed' ? 'Did not work' : job.progress?.total ? `${job.doing}, ${job.progress.step} of ${job.progress.total}` : job.doing, doing = job && saying(job);
    const label = el('div', {className: 'tag'}, el('b', {translate: !!(one.clip && doing) || !words}, one.clip ? doing || says : says), !one.clip && doing ? el('em', {}, doing) : null, fresh ? el('u', {title: 'A new take is waiting'}, 'New take') : null, version?.review_status === 'approved' ? el('u', {className: 'good', title: 'Approved'}, icon('check')) : null);
    for (const path of faces.slice(0, Math.max(0, Math.floor((wide - 110) / 34)))) label.append(picture(path));   // the words come first
    const node = block(one, 'shot', one.start, one.duration, one.clip ? el('canvas', {className: 'film'}) : null, one.clip ? el('canvas', {className: 'wave'}) : null, label, ...handles());
    node.dataset.id = one.id; tip(node, {...one.clip ? NOTES.shot : NOTES.written, words}); if (job) stepping(node, job, label.querySelector(one.clip ? 'b' : 'em'), saying);
    node.ondragover = event => { if (event.dataTransfer.types.includes('text/asset')) { event.preventDefault(); node.classList.add('over'); } }; node.ondragleave = () => node.classList.remove('over'); node.ondrop = event => { event.preventDefault(); node.classList.remove('over'); const asset = event.dataTransfer.getData('text/asset'); if (asset) attempt(() => this.acts.drop(one, asset)); };
    node.classList.toggle('vacant', !one.clip); node.classList.toggle('busy', job?.state === 'working');
    node.onpointerdown = event => this.dragShot(event, one, node);
    const part = this.acts.part();
    if (part && part.key === one._key) node.append(this.partBand(one, part));
    if (one.clip) this.fill(node, one, wide);
    else if (shot?.start_picture) { node.classList.add('drawn'); node.prepend(picture(shot.start_picture)); }
    return node;
  }
  async fill(node, one, wide) {
    const [picture, buffer] = await Promise.all([stripOf(this.project, one.clip), sound(this.project, one.clip)]);
    if (!node.isConnected) return;
    if (!picture) { node.classList.add('missing'); node.querySelector('.tag').append(el('u', {className: 'warn'}, 'File missing')); }
    const film = node.querySelector('.film'), tall = this.pictureHigh - 4 - TAG - (buffer ? 18 : 0), speed = one.speed || 1;
    film.style.height = `${tall}px`;
    if (picture) {
      const pen = size(film, wide, tall), media = await this.project.media(one.clip), tile = media.tile ||= await this.tileOf(media), step = tall * tile / 112;   // the strip is 112 high, a picture each half second
      for (let x = 0; x < wide; x += step) { const index = Math.min(Math.floor(picture.width / tile) - 1, Math.max(0, Math.floor(((one.clip_in || 0) + x / this.scale * speed) * 2))); pen.drawImage(picture, index * tile, 0, tile, 112, x, 0, step, tall); }
    }
    if (buffer) drawWave(node.querySelector('.wave'), buffer, one.clip_in || 0, one.duration, wide, 16, speed); else node.querySelector('.wave').remove();
  }
  async tileOf(media) { const {wide, tall} = await this.project.facts(media.path); return Math.round(112 * wide / tall); }
  drawRuler() {
    const wide = this.scroll.clientWidth, left = this.scroll.scrollLeft;
    if (!wide) return;
    this.ruler.style.transform = `translateX(${left}px)`; this.ruler.style.width = `${wide}px`;
    const pen = size(this.ruler, wide, 24), steps = [1 / FPS, 5 / FPS, 1, 2, 5, 10, 30, 60], step = steps.find(one => one * this.scale >= 64) || 120, minor = step / (step < .5 ? 1 : 5), style = getComputedStyle(this.ruler);
    pen.font = '500 12px Archivo, system-ui'; pen.textBaseline = 'middle';
    for (let index = Math.floor(left / this.scale / minor); index * minor * this.scale < left + wide; index++) {
      const time = index * minor, x = Math.round(time * this.scale - left) + .5, main = Math.abs(time / step - Math.round(time / step)) < 1e-6;
      pen.fillStyle = style.borderColor; pen.fillRect(x, main ? 6 : 18, 1, 24);
      if (main && x < wide - 44) { pen.fillStyle = style.color; pen.fillText(timecode(time, step < .5), x + 5, 11); }
    }
  }

  // ---- Dragging ---------------------------------------------------------------------------------------------
  hold(event, type, one, node, extra = {}) {
    event.stopPropagation();
    if (event.button || event.ctrlKey) return null;   // that press opens the menu
    if (!node.classList.contains('picked')) { const {when, ...facts} = extra; this.acts.select({type, key: one._key, ...facts}); const {from: first, to: last} = when || {from: one.start, to: one.end ?? end(one)}; if (type !== 'sound' && !(this.now >= first && this.now < last)) this.acts.seek(this.near(this.time(event), [], true)); }   // what you take in hand is what you see
    return {from: this.time(event), x: event.clientX, side: event.target.classList.contains('left') ? 'left' : event.target.classList.contains('right') ? 'right' : '', id: `drag-${performance.now()}`, before: this.project.cutNow()};
  }
  /** Follow a drag. Each step starts again from the cut as it was, and Undo takes the whole drag back. */
  follow(event, held, step) {
    if (!held) return;
    let moved = false;
    this.drag(event, one => {
      if (!moved && Math.abs(one.clientX - held.x) < 4) return;
      moved = true;
      const cut = structuredClone(held.before);
      step(cut, this.time(one) - held.from, one);
      cut.shots.sort((a, b) => a.start - b.start);
      Object.assign(this.project.edit, cut);
      this.draw();
    }, () => { if (moved) this.project.settle(held.before); this.acts.drawn(); });
  }
  dragShot(event, one, node) {
    if (this.acts.watching) { if (event.button || event.ctrlKey) return; event.stopPropagation(); return this.scrub(event); }
    const held = this.hold(event, 'shot', one, node), room = this.acts.room(one);
    if (!held) return;
    // With Option the cuts stay and the clip slides under them, so another moment of it plays.
    if (!held.side && event.altKey && one.clip) return this.follow(event, held, (cut, delta) => { const mine = cut.shots.find(shot => shot._key === one._key), start = held.before.shots.find(shot => shot._key === one._key), speed = one.speed || 1; mine.clip_in = snap(Math.max(0, Math.min((start.clip_in || 0) - delta * speed, room - one.duration * speed))); });
    if (!held.side) return this.follow(event, held, (cut, delta) => { const mine = cut.shots.find(shot => shot._key === one._key), want = one.start + delta, right = this.near(want + one.duration, [one._key]) - one.duration, tail = this.stuck, left = this.near(want, [one._key]); place(cut, mine, Math.max(0, this.stuck || !tail ? left : right), this.ripple); });
    const speed = one.speed || 1;
    this.follow(event, held, (cut, delta) => {
      const mine = cut.shots.find(shot => shot._key === one._key), index = cut.shots.indexOf(mine), before = cut.shots[index - 1], after = cut.shots[index + 1], start = held.before.shots.find(shot => shot._key === one._key);
      if (held.side === 'right') {
        const most = one.clip ? (room - (start.clip_in || 0)) / speed : Infinity;
        let long = this.near(end(start) + delta, [one._key]) - start.start;
        long = Math.max(SHORTEST, Math.min(long, most, this.ripple || !after ? Infinity : after.start - start.start));
        mine.duration = snap(long);
        if (this.ripple) shift(cut, end(start), mine.duration - start.duration, one._key);
      } else {
        let by = this.near(start.start + delta, [one._key]) - start.start;
        by = Math.max(-(start.clip_in || 0) / speed, Math.min(by, start.duration - SHORTEST));
        if (!this.ripple) by = Math.max(by, (before ? end(before) : 0) - start.start);
        by = snap(by);
        if (one.clip) mine.clip_in = (start.clip_in || 0) + by * speed;
        mine.duration = start.duration - by;
        if (this.ripple) shift(cut, end(start), -by, one._key); else mine.start = start.start + by;
      }
    });
  }
  dragTitle(event, one, node) {
    this.follow(event, this.hold(event, 'title', one, node), (cut, delta) => {
      const mine = cut.titles.find(title => title._key === one._key), side = event.target.classList.contains('left') ? 'left' : event.target.classList.contains('right') ? 'right' : '', long = one.end - one.start;
      if (side === 'left') mine.start = Math.min(one.end - SHORTEST, this.near(one.start + delta, [one._key]));
      else if (side === 'right') mine.end = Math.max(one.start + SHORTEST, this.near(one.end + delta, [one._key]));
      else { mine.start = this.near(one.start + delta, [one._key]); mine.end = mine.start + long; }
    });
  }
  dragSound(event, one, node, long) {
    const held = this.hold(event, 'sound', one, node), whole = this.known.get(one.path) || long, {at, from = 0} = one;
    this.follow(event, held, (cut, delta) => {
      const mine = cut.sounds.find(sound => sound._key === one._key);
      if (held.side === 'left') { const by = Math.max(-from, Math.min(this.near(at + delta, [one._key]) - at, long - SHORTEST)); Object.assign(mine, {at: at + by, from: from + by, duration: long - by}); }
      else if (held.side === 'right') mine.duration = Math.max(SHORTEST, Math.min(whole - from, this.near(at + long + delta, [one._key]) - at));
      else mine.at = this.near(at + delta, [one._key]);
    });
  }
  /** A line moves inside its clip. It never leaves it. */
  dragLine(event, segment, line, node) {
    const held = this.hold(event, 'line', {_key: ''}, node, {shot: segment.id, at: line.at, segment: segment._key, when: {from: segment.start, to: end(segment)}});
    if (!held) return;
    const speed = segment.speed || 1, first = line.at || 0;
    let at = first;
    this.drag(event, one => {
      if (Math.abs(one.clientX - held.x) < 4) return;
      at = Math.max(segment.clip_in || 0, Math.min((segment.clip_in || 0) + segment.duration * speed - .2, snap(first + (this.time(one) - held.from) * speed)));
      node.style.left = `${(segment.start + (at - (segment.clip_in || 0)) / speed) * this.scale}px`;
    }, () => { if (at !== first) this.acts.moveLine(segment.id, first, at); });
  }
  partBand(one, part) {
    const speed = one.speed || 1, x = second => (second - (one.clip_in || 0)) / speed * this.scale, band = el('div', {className: 'part'}, el('i', {className: 'edge left'}), el('i', {className: 'edge right'}));
    const lay = () => { band.style.left = `${x(part.from)}px`; band.style.width = `${x(part.to) - x(part.from)}px`; };
    lay();
    band.onpointerdown = event => {
      event.stopPropagation();
      const {from, to} = part, begin = this.time(event), side = event.target.classList.contains('left') ? 'from' : event.target.classList.contains('right') ? 'to' : '', low = one.clip_in || 0, high = low + one.duration * speed;
      this.drag(event, move => {
        const by = (this.time(move) - begin) * speed;
        if (side === 'from') part.from = snap(Math.max(low, Math.min(from + by, to - .5)));
        else if (side === 'to') part.to = snap(Math.min(high, Math.max(to + by, from + .5)));
        else { part.from = snap(Math.max(low, Math.min(from + by, high - (to - from)))); part.to = part.from + to - from; }
        lay();
        this.acts.partMoved(part, side === 'to' ? part.to : part.from, one);
      });
    };
    return band;
  }
}
export const timecode = (time, frames = true) => { const all = Math.round(time * FPS), pad = value => String(value).padStart(2, '0'); return `${pad(Math.floor(all / FPS / 60))}:${pad(Math.floor(all / FPS) % 60)}${frames ? `:${pad(all % FPS)}` : ''}`; };
/** Later shots and the titles over them move together. Music stays where it is. */
export function shift(cut, from, by, skip) {
  for (const shot of cut.shots) if (shot._key !== skip && shot.start >= from - 1e-3) shot.start = Math.max(0, shot.start + by);
  for (const title of cut.titles) if (title.start >= from - 1e-3) { title.start = Math.max(0, title.start + by); title.end += by; }
}
/** Put a shot at a time. In a free spot it stays there. Onto another shot, it goes to the nearer side and the rest make room. */
export function place(cut, mine, start, ripple) {
  const old = mine.start, long = mine.duration, others = cut.shots.filter(shot => shot !== mine), lead = start > old ? start + long : start;   // the edge that leads the drag decides which side it lands on
  const free = !others.some(shot => shot.start < start + long - 1e-3 && end(shot) > start + 1e-3);
  const next = others.find(shot => shot.start + shot.duration / 2 > lead), before = others.slice(0, next ? others.indexOf(next) : undefined).at(-1);
  if (ripple) for (const shot of others) if (shot.start > old) shot.start -= long;   // its old place closes
  const floor = before ? end(before) : 0;
  if (free) { mine.start = snap(ripple ? next ? Math.max(floor, start - (start > old ? long : 0)) : floor : start); return; }
  mine.start = snap(ripple ? floor : Math.max(floor, next ? Math.min(start, next.start - long) : start));
  if (!next) return;
  const push = ripple ? long : Math.max(0, end(mine) - next.start);
  for (const shot of others.slice(others.indexOf(next))) shot.start = snap(shot.start + push);
}
