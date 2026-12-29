// The stage: one thing, large, with its takes and the story of how it was made.
import {listed} from './i18n.js';
import {$, KIND_ICON, attempt, clock, describe, el, icon, isSound, local, span, src, state, toast} from './base.js';
import {WORDS} from './models.js';
import {putBack, stopMark} from './marks.js';
import {playOn, quiet, takeBack} from './listen.js';
import {boxOf, calm, fly, land, move, stillOf, unfold} from './motion.js';
import {dress} from './picture.js';
import {bring, faceOf, stacks, wave} from './wall.js';
import {artOf, cutNote, drawSheet, hush, offCard, songStory} from './song.js';
import {lyrics, sungOf} from './sung.js';
import {tagged} from './typed.js';

let acts = {};
export const stageActs = given => { acts = given; };
export function show(given) {
  const item = state.items.find(one => one.id === given.id) || given;   // a tile can hold the copy from before it was starred
  land();
  const first = !state.open, node = first && faceOf(item), tile = node && {node, box: boxOf(node), face: stillOf(node.querySelector('video.in')) || stillOf(node.querySelector('.open img'))}, before = !first && stacks();
  const going = takeBack(item.id) || (state.open?.id === item.id && isSound(item) && playing && !playing.paused ? playing : null);
  quiet();
  state.open = item;
  const again = state.used.length === 1 && state.used[0].id === item.id;
  state.used = [item];
  state.pinned = state.mask = null;
  const groups = stacks(), at = groups.findIndex(takes => takes.some(one => one.id === item.id)), takes = groups[at] || [item];
  stopMark();
  hush();
  playing = null;
  $('player').hidden = item.kind === 'picture';
  $('player').dataset.kind = item.kind;
  drawTakes(takes, item);
  drawMedia(item, going);
  dress(item);
  drawStory(item, takes);
  $('where').textContent = describe(item);
  $('save').href = src('media', item);
  $('save').download = `${describe(item).slice(0, 40).trim()}.${item.name.split('.').pop()}`;
  $('remove').hidden = !item.made;
  $('star').setAttribute('aria-pressed', String(!!item.starred));
  for (const [id, step] of [['previous', -1], ['next', 1]]) {
    $(id).disabled = !groups[at + step];
    $(id).onclick = () => show(groups[at + step][0]);
  }
  if (first) $('scroll').style.width = `${$('scroll').offsetWidth}px`;   // the gallery keeps its width behind the viewer, so the panel slides over it and cuts nothing off
  $('stage').hidden = false;
  document.body.classList.add('staged');
  acts.redraw();
  enter(item, tile, before);
  if (again) putBack(item);
}
function drawTakes(takes, item) {
  $('takes').hidden = takes.length < 2;
  $('takes').replaceChildren(...takes.map((one, index) => el('button', {type: 'button', data: {kind: one.kind}, 'aria-pressed': String(one.id === item.id), 'aria-label': `Take ${takes.length - index}`, title: `Take ${takes.length - index}`, onclick: () => show(one)},
    isSound(one) ? String(takes.length - index) : el('img', {src: src('thumb', one), alt: '', loading: 'lazy'}))));
}
/** The frame has its final size before the file is read, so a thing can grow straight into it. */
function framed({kind, width, height}, media) {
  const frame = el('div', {className: 'frame'}, media);
  if (!width || !height) return frame;
  frame.classList.add('sized');
  frame.style.setProperty('--ratio', width / height);
  frame.style.setProperty('--wide', kind === 'clip' ? '100cqw' : `${width}px`);   // a picture is never blown up past its own size
  return frame;
}
/** `going` is the player of a sound that already plays: it moves in here and plays on. */
function drawMedia(item, going) {
  if (item.kind === 'picture') { $('show').replaceChildren(framed(item, el('img', {src: src('media', item), alt: describe(item)}))); return; }
  if (item.kind === 'clip') {
    const film = el('video', {src: src('media', item), loop: true, playsInline: true, onclick: () => playKey(' ')});
    $('show').replaceChildren(framed(item, film));
    if (item.sound && /Firefox/.test(navigator.userAgent)) film.after(soundBeside(film));
    drive(film, item);
    if (localStorage.autoplay !== 'off') attempt(() => film.play());
    return;
  }
  if (item.sheet) { $('player').hidden = true; drawSheet($('show'), item); return; }
  const player = going || el('audio', {src: src('media', item), autoplay: localStorage.autoplay !== 'off'}), card = el('div', {className: 'listen', data: {kind: item.kind}}, el('p', {textContent: describe(item)}), player);
  $('show').replaceChildren(card);
  if (artOf(item)) card.prepend(el('img', {className: 'art', src: src('media', artOf(item)), alt: 'Cover art'}));
  drive(player, item);
  if (going) player.dispatchEvent(new Event('play'));   // it starts no more, and the speed is set at a start
  const words = sungOf(item) && lyrics(item);
  if (words) {   // the words are the page: the slider below already shows how far it is
    card.classList.add('sings');
    card.querySelector('p').replaceWith(words);
    return;
  }
  const drawn = wave(item, 180), bars = [...drawn.children];
  player.before(drawn);
  player.moved = () => bars.forEach((bar, index) => bar.classList.toggle('played', index / bars.length < player.currentTime / item.seconds));
  drawn.onclick = event => { const box = drawn.getBoundingClientRect(); player.currentTime = item.seconds * (event.clientX - box.left) / box.width; };
}
// ---- The player: one for clips and sounds, with a frame count ----
const FPS = 24;
const code = (seconds, film) => film ? `${clock(seconds)}:${String(Math.floor(seconds % 1 * FPS + .01)).padStart(2, '0')}` : clock(seconds);
let playing = null;
const silent = () => $('mute').getAttribute('aria-pressed') === 'true';
const mute = (player, off) => { (player.beside || player).muted = off; };
/** Firefox can hold a film with sound still for 15 s, at the start and after every jump. A silent film and a bare sound never wait, so there the sound plays beside the picture and is kept in step. */
function soundBeside(film) {
  const sound = el('audio', {src: film.src, preload: 'auto'});
  let lead = 0, fixed = 0;   // lead: how long the sound takes to answer a jump
  const match = () => { fixed = performance.now(); sound.currentTime = Math.max(0, Math.min(film.duration || 0, film.currentTime + lead)); };
  const start = () => { if (film.paused) return; match(); sound.playbackRate = film.playbackRate; sound.play().catch(error => { if (error.name !== 'AbortError') console.warn('No sound:', error.message); }); };
  film.muted = true;
  film.beside = sound;
  for (const name of ['playing', 'seeked', 'ratechange']) film.addEventListener(name, start);
  for (const name of ['pause', 'waiting', 'emptied']) film.addEventListener(name, () => sound.pause());
  film.addEventListener('timeupdate', () => {
    const late = film.currentTime - sound.currentTime;
    if (film.paused || sound.paused || Math.abs(late) < .06 || performance.now() - fixed < 500) return;
    if (Math.abs(late) < .6) lead = Math.max(-.6, Math.min(.6, lead + late));
    match();
  });
  return sound;
}
function drive(player, item) {
  playing = player;
  const film = item.kind === 'clip';
  $('scrub').max = item.seconds;
  $('mute').hidden = !item.sound && film;
  $('full').hidden = !film;
  const draw = () => {
    if (playing !== player) return;
    if (document.activeElement !== $('scrub') || !player.paused) $('scrub').value = player.currentTime;
    $('scrub').style.setProperty('--at', `${100 * player.currentTime / item.seconds}%`);
    $('time').replaceChildren(el('b', {textContent: code(player.currentTime, film)}), ` / ${code(item.seconds, film)}`);
    player.moved?.();
    requestAnimationFrame(draw);
  };
  const face = () => { $('play').replaceChildren(icon(player.paused ? 'play' : 'pause')); $('play').setAttribute('aria-label', player.paused ? 'Play' : 'Pause'); };
  player.onplay = player.onpause = face;
  mute(player, silent());
  face();
  draw();
}
export function playKey(key) {
  if (!playing) return;
  if (key === ' ') { if (playing.paused) attempt(() => playing.play()); else playing.pause(); return; }
  playing.pause();
  playing.currentTime = Math.max(0, playing.currentTime + (key === '.' ? 1 : -1) / FPS);
}
$('play').onclick = () => playKey(' ');
$('scrub').oninput = () => { playing.currentTime = Number($('scrub').value); };
$('full').onclick = () => attempt(() => playing.requestFullscreen());
$('mute').onclick = () => { const off = !silent(); $('mute').setAttribute('aria-pressed', String(off)); $('mute').replaceChildren(icon(off ? 'muted' : 'loud')); mute(playing, off); };
function drawStory(item, takes) {
  const recipe = item.recipe || {}, model = state.models.find(one => one.id === recipe.model);
  const facts = [
    ['Kind', {picture: 'Picture', clip: 'Clip', voice: 'Voice', song: 'Song'}[item.kind]], item.width && ['Size', `${item.width} × ${item.height}`], item.kind !== 'picture' && ['Length', clock(item.seconds)],
    item.kind === 'clip' && ['Sound', item.sound ? 'Yes' : 'None'], (model || recipe.model) && ['Model', model?.name || recipe.model], recipe.seed && ['Seed', String(recipe.seed)],
    ['Made', new Date(item.at * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'})], takes.length > 1 && ['Takes', String(takes.length)],
  ].filter(Boolean);
  facts.push(...settingsOf(item));
  const from = (recipe.media || []).map(one => state.items.find(entry => entry.id === one.id)).filter(Boolean);
  const asked = !!(recipe.model || recipe.action), {title, uses, save} = songStory(item), sung = sungOf(item);
  $('story').replaceChildren(...[
    cutNote(item) && el('p', {className: 'hint', role: 'note', textContent: cutNote(item)}),
    item.text && asked && chapter('What you asked for', 'text', title, item.text !== item.title && longText(item.text, item.kind === 'voice'), el('div', {className: 'buttons'}, el('button', {type: 'button', className: 'ghost', onclick: () => acts.restore(recipe.action ? recipe : {kind: item.kind, text: item.text, seed: recipe.seed})}, 'Make it again'),
      ...navigator.clipboard ? [el('button', {type: 'button', className: 'ghost', onclick: () => attempt(async () => { await navigator.clipboard.writeText(item.text); toast('Words copied.'); })}, 'Copy words')] : [], ...recipe.seed ? [el('button', {type: 'button', className: 'ghost', title: `Seed ${recipe.seed}`, onclick: () => acts.seed(recipe.seed)}, 'Use this seed')] : [])),
    !asked && chapter('Name', 'text', title || longText(describe(item))),
    from.length && chapter('Made from', 'layers', el('div', {className: 'from'}, ...from.map(one => el('button', {type: 'button', data: {kind: one.kind}, title: describe(one), onclick: () => show(one)}, isSound(one) ? icon(KIND_ICON[one.kind]) : el('img', {src: src('thumb', one), alt: describe(one)}))))),
    uses && chapter('Score and cover', 'score', ...uses),
    save && chapter('Save as', 'download', save),
    chapter(asked ? 'How it was made' : 'About this file', 'info', !asked && isSound(item) && !item.sheet && sorter(item), el('dl', {}, ...facts.flatMap(([name, value]) => [el('dt', {textContent: name}), el('dd', {textContent: value})]))),
    sung && chapter('Lyrics as written', 'music', el('p', {className: 'sung', textContent: sung})),
  ].filter(Boolean));
}
/** Nobody but a person can tell for sure whether a file is music, so this says it in one press. */
const sorter = item => el('div', {className: 'buttons'}, el('button', {type: 'button', id: 'sort-sound', className: 'ghost', onclick: () => attempt(async () => {
  await local.edit(item.id, {kind: item.kind === 'song' ? 'voice' : 'song', sorted: true});
  await acts.load();
  show(state.items.find(one => one.id === item.id));
})}, item.kind === 'song' ? 'This is a voice' : 'This is a song'));
/** One titled card. It stays open or folded for the next thing you look at. */
const folds = JSON.parse(localStorage.storyFolds || '{"Lyrics as written": false}');
function chapter(name, sign, ...parts) {
  const box = el('details', {open: folds[name] ?? true, ontoggle() { folds[name] = box.open; localStorage.storyFolds = JSON.stringify(folds); }}, el('summary', {}, el('i', {className: 'gist'}, icon(sign)), el('span', {textContent: name}), icon('caret')), ...parts.filter(Boolean));
  return box;
}
function longText(text, cues) {
  const words = el('p', {}, ...tagged(text, false, cues));
  if ([...text].length < 200) return words;
  words.className = 'short';
  const more = el('button', {type: 'button', className: 'ghost more', onclick() { const short = words.classList.toggle('short'); more.textContent = short ? 'Show all' : 'Show less'; }}, 'Show all');
  return el('div', {}, words, more);
}
/** Every setting it was made with, named as the panel names them. */
function settingsOf(item) {
  const {options = {}, settings = {}} = item.recipe || {}, SKIP = new Set(['width', 'height', 'size', 'frame_rate', 'num_frames', 'looks', 'loras', 'template_values', 'template', 'sampling', 'abc']);
  const told = value => value === true ? 'On' : value === false ? 'Off' : typeof value === 'object' ? JSON.stringify(value) : String(value), name = id => WORDS[id]?.[0] || (id[0].toUpperCase() + id.slice(1)).replace(/_/g, ' ');
  return [...Object.entries({...options, ...options.sampling}).filter(([id, value]) => !SKIP.has(id) && value !== '' && value !== null).map(([id, value]) => [name(id), told(value)]),
    ...Object.values(settings.looks || {}).length && [['Look', listed(Object.values(settings.looks))]] || [], ...(options.loras || []).map(lora => ['LoRA', `${lora.id} at ${lora.strength}`]),
    ...(item.loraSkips || []).map(skip => ['Only partly applied', `${skip.id}: ${skip.skipped} of ${skip.total} layers were left out${skip.blocks?.length ? ` (blocks ${skip.blocks.join(', ')})` : ''}`]),
    ...item.took ? [['Took', span(item.took)]] : [], ...item.memory ? [['Memory check', {bounded: 'Fits', exceeded: 'Over the limit', unmeasured: 'Not measured'}[item.memory] || item.memory]] : []];
}
/** The picture opens out of its tile. From one thing to the next it comes in from the side you went to. */
async function enter(item, tile, before) {
  if (calm()) return;
  const face = $('show').firstElementChild;
  if (before) {
    const at = one => before.findIndex(takes => takes.some(other => other.id === one)), way = Math.sign(at(item.id) - at(enter.last));
    enter.last = item.id;
    move(face, [{opacity: 0, transform: `translateX(${way * 28}px)`}, {opacity: 1, transform: 'none'}], 240);
    return;
  }
  enter.last = item.id;
  await null;   // the panel beside it opens in the same press, and only then is the place known
  if (!face.isConnected || state.open?.id !== item.id) return;
  move($('stage'), [{opacity: 0}, {opacity: 1}], 260);
  if (!tile?.box.width) { move(face, [{opacity: 0, scale: .96}, {opacity: 1, scale: 1}], 260); return; }
  const media = face.querySelector('.frame :is(img, video)') || face.querySelector('img, video');
  if (isSound(item) || !tile.face || !media) {
    const card = tile.node.cloneNode(true), whole = boxOf(face);
    tile.node.style.opacity = 0;
    $('show').style.overflow = 'visible';
    unfold(card, face, tile.box, whole, {after() { tile.node.style.opacity = $('show').style.overflow = ''; }});
    return;
  }
  face.style.opacity = tile.node.style.opacity = 0;   // the thing itself is on its way, so it is in neither place
  const ready = item.kind === 'clip' ? new Promise(done => { if (media.readyState > 1) done(); else media.addEventListener('loadeddata', done, {once: true}); }) : media.decode().catch(() => {});
  fly(tile.face, tile.box, boxOf(media), {after() {
    tile.node.style.opacity = '';
    return Promise.race([ready, new Promise(done => setTimeout(done, 700))]).then(() => { face.style.opacity = ''; });
  }});
}
function leaveTo(item, from, face, page) {
  const tile = faceOf(item);
  if (calm() || !from?.width || !tile?.isConnected) return;
  const to = boxOf(tile);
  if (to.top + to.height < 0 || to.top > innerHeight) return;
  face ||= !isSound(item) && stillOf(tile.querySelector('.open img'));   // a film between two frames has none to give
  if (!face) {
    const card = tile.cloneNode(true);
    tile.style.opacity = 0;
    unfold(card, page, to, from, {closing: true, after() { tile.style.opacity = ''; }});
    return;
  }
  tile.style.opacity = 0;   // not hidden: a hidden tile cannot take the focus back
  fly(face, from, to, {round: [4, 8], after: () => { tile.style.opacity = ''; }});
}
/** The viewer's own ground stays a moment and fades, so the gallery comes back behind the picture and not all at once. */
function veil() {
  if (calm()) return;
  const ground = el('i', {className: 'veil'});
  $('stage').after(ground);
  move(ground, [{opacity: 1}, {opacity: 0}], 260).finished.finally(() => ground.remove());
}
/** What scrolls on a page, as it stands. Off the stage a list is as long as its text, so long lyrics would hang out of the page as it folds. */
const listsIn = page => [...page.querySelectorAll('*')].filter(node => node.scrollHeight > node.clientHeight && getComputedStyle(node).overflowY === 'auto').map(node => ({node, height: `${node.offsetHeight}px`, top: node.scrollTop}));
export function close() {
  if (!state.open) return;
  const last = state.open, air = land(), media = $('show').querySelector('.frame :is(img, video)'), whole = media || $('show').firstElementChild, from = air || whole && boxOf(whole), face = !isSound(last) && stillOf(media), page = isSound(last) && !air && whole;
  const size = page && getComputedStyle(page), held = size && {width: size.width, height: size.height}, lists = page ? listsIn(page) : [];
  state.open = state.mask = null;
  state.used = state.used.filter(item => item.id !== last.id);
  $('stage').hidden = true;
  const going = isSound(last) && playing && !playing.paused && !playing.ended ? playing : null;
  if (going) { document.body.append(going); going.onplay = going.onpause = going.moved = null; }   // moved in one step it plays on; taken out of the page it would stop
  playing = null;
  $('show').replaceChildren();
  document.body.classList.add('sizing');   // the wall takes its place at once: a tile that still glides cannot be landed on
  document.body.classList.remove('staged');
  $('scroll').style.width = '';
  veil();
  acts.redraw();
  bring(last);
  if (going) playOn(last.id, faceOf(last)?.querySelector('.hear'), going, offCard);
  if (page) { page.querySelectorAll('audio').forEach(one => one.remove()); Object.assign(page.style, held); }
  leaveTo(last, from, face, page);
  for (const {node, height, top} of lists) { Object.assign(node.style, {height, overflow: 'hidden'}); node.scrollTop = top; }
  faceOf(last)?.querySelector('.open').focus({preventScroll: true});
  requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.remove('sizing')));
}
export async function removeOpen() {
  const item = state.open;
  await local.remove(item.id, true);
  close();
  await acts.load();
  toast('Removed. It is erased when you next open the page.', 'Undo', () => attempt(async () => { await local.remove(item.id, false); await acts.load(); }));
}
export {canMark, toggleMark} from './marks.js';
// A phone that is turned or unfolded while something is open: the gallery behind must not keep the old width.
addEventListener('resize', () => { if ($('scroll').style.width) $('scroll').style.width = `${$('main').offsetWidth}px`; });
