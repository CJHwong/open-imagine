// What only songs and sounds need: the score window, ideas, lyrics help, saving as other files, and live listening.
import {carryOn, quiet as stopCard} from './listen.js';
import {$, attempt, clock, describe, el, icon, isSound, local, src, state, toast, write} from './base.js';
import {optionsOf, valuesOf} from './models.js';
import {keep, studio} from './make.js';
import {SHEET, mashup, melodyIn, shiftVocal, timing, transpose, wordsIn} from './score.js';
import {flac, mp3} from './sound.js';
import {STYLES} from './styles.js';
import {calm} from './motion.js';
import * as store from './store.js';
import {lyricLength} from '/page/lib/lyric-limit.js';

let acts = {};
export const songActs = given => { acts = given; };
const button = (label, onclick, more = {}) => el('button', {type: 'button', className: 'ghost', onclick, ...more}, label);
const pick = (label, options, onchange) => { const select = el('select', {'aria-label': label, onchange: () => onchange(select.value)}, ...options.map(([value, text]) => el('option', {value, textContent: text}))); return select; };
function save(blob, name) {
  const link = el('a', {href: URL.createObjectURL(blob), download: name});
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}
const fileName = item => describe(item).slice(0, 40).replace(/[\\/:*?"<>|\n]/g, ' ').trim() || 'Song';
async function change(item, facts) {
  await store.put('items', {...await store.get('items', item.id), ...facts});
  Object.assign(item, facts);
  await acts.load();
}

// ---- Notes on the page, and a small instrument to hear them -----------------------------
let library;
const notation = () => library ||= import('/page/vendor/abcjs.js').then(found => found.default || found);
async function engrave(paper, abc) {
  const {renderAbc} = await notation();
  if (!paper.isConnected) return null;
  const wide = Math.max(320, Math.min(900, paper.clientWidth || 640));
  const page = el('div');   // the library turns off scrolling on the element it draws in
  paper.replaceChildren(page);
  const [tune] = renderAbc(page, abc, {responsive: 'resize', staffwidth: wide, oneSvgPerLine: true, add_classes: true, selectTypes: false, paddingright: 20, wrap: {minSpacing: 1.8, maxSpacing: 2.7, preferredMeasuresPerLine: Math.max(2, Math.round(wide / 220))}});
  if (!paper.querySelector('svg') || !tune?.lines?.length) throw new Error('These notes cannot be drawn.');
  return tune;
}
let sounding = null;
// The notation library plays chord names at half the strength of a melody, with a bass near 70 Hz that a laptop or a phone cannot sound.
const CHORD = 1.2, raised = pitch => pitch < 48 ? pitch + 12 : pitch;
export function hush() { sounding?.stop(); sounding = null; }
/** Plays the notes with a plain built-in sound. The library's own player would fetch instruments from another site.
 *  Places are counted in whole notes, so they hold at any speed. */
function sound(tune, abc, {from, speed, on, loop, told}) {
  hush();
  const audio = new AudioContext(), out = audio.createGain(), tracks = {sung: audio.createGain(), rest: audio.createGain()}, melody = melodyIn(abc), whole = 240 / timing(abc).qpm / speed, lit = new Set();
  out.gain.value = .22;
  out.connect(audio.createDynamicsCompressor()).connect(audio.destination);
  for (const [name, track] of Object.entries(tracks)) { track.gain.value = on[name] ? 1 : 0; track.connect(out); }
  const notes = notesOf(tune).map(note => ({...note, end: Math.min(note.start + note.duration, loop && note.start < loop[1] - 1e-6 ? loop[1] : Infinity)})), total = Math.max(0, ...notes.map(note => note.end));
  const firstAt = place => { const found = notes.findIndex(note => note.start >= place - 1e-6); return found < 0 ? notes.length : found; };
  const laps = [{clock: audio.currentTime + .1, place: from}];   // when each time through began, and where: a loop plays on without a gap
  let next = firstAt(from), frame;
  const mark = (note, on) => { if (note.startChar === undefined) return; for (const node of tune.getElementFromChar(note.startChar)?.abselem?.elemset || []) node.classList?.toggle('lit', on); };
  const play = note => {
    const voice = audio.createOscillator(), shape = audio.createGain(), lap = laps.at(-1), at = lap.clock + (note.start - lap.place) * whole, end = lap.clock + (note.end - lap.place) * whole;
    const chord = note.startChar === undefined;   // made from the chord names, for the bars where the instrument rests under the voice
    voice.type = 'triangle'; voice.frequency.value = 440 * 2 ** (((chord ? raised(note.pitch) : note.pitch) - 69) / 12);
    shape.gain.setValueAtTime(0, at); shape.gain.linearRampToValueAtTime(Math.min(1, note.volume / 127 * (chord ? CHORD : 1)), at + .012); shape.gain.exponentialRampToValueAtTime(chord ? .2 : .12, Math.max(at + .02, end - .02)); shape.gain.linearRampToValueAtTime(0, end + .06);
    voice.connect(shape).connect(melody && note.startChar !== undefined && melody.has(note.startChar) ? tracks.sung : tracks.rest); voice.start(at); voice.stop(end + .08);
  };
  const player = {mix(name, on) { tracks[name].gain.setTargetAtTime(on ? 1 : 0, audio.currentTime, .02); }, stop() { cancelAnimationFrame(frame); clearInterval(timer); lit.forEach(note => mark(note, false)); audio.close(); told(null); }};
  const timer = setInterval(() => {
    const until = audio.currentTime + .6;
    for (;;) {
      const lap = laps.at(-1), last = loop ? loop[1] : Infinity, note = notes[next], ends = lap.clock + (last - lap.place) * whole;
      if (note && note.start < last - 1e-6) { if (lap.clock + (note.start - lap.place) * whole >= until) return; play(note); next++; }
      else if (loop && ends < until) { laps.push({clock: ends, place: loop[0]}); next = firstAt(loop[0]); }
      else return;
    }
  }, 150);
  const draw = () => {
    const lap = laps.findLast(one => one.clock <= audio.currentTime) || laps[0], now = lap.place + Math.max(0, audio.currentTime - lap.clock) / whole;
    const off = [...lit].filter(note => now < note.start || now >= note.end);
    for (const note of off) { lit.delete(note); mark(note, false); }
    for (const note of notes) { if (note.start > now) break; if (now < note.end && !lit.has(note)) { lit.add(note); mark(note, true); } }
    if (!loop && now > total) { told(0); if (sounding === player) hush(); return; }
    told(now);
    frame = requestAnimationFrame(draw);
  };
  sounding = player;
  draw();
  return player;
}
const notesOf = tune => tune.setUpAudio({}).tracks.flat().filter(note => note.cmd === 'note').sort((a, b) => a.start - b.start);
/** Every bar as it is played: where it starts, and one thing drawn in it. */
function barsOf(tune) {
  const events = tune.setTiming(), end = events.findLast(one => one.type === 'end')?.milliseconds || 1, whole = tune.getTotalBeats() * tune.getBeatLength();
  return events.filter(one => one.measureStart && one.elements?.flat().length).map(one => ({at: one.milliseconds / end * whole, node: one.elements.flat()[0]}));
}
/** Where a bar is on the paper, from the lines that close it. */
function boxOfBar(node, paper) {
  const system = node.closest('svg'), own = node.getBoundingClientRect(), frame = paper.getBoundingClientRect(), middle = own.left + own.width / 2;
  const rects = name => [...system.querySelectorAll(name)].map(one => one.getBoundingClientRect()), lines = rects('.abcjs-bar'), staves = rects('.abcjs-staff');
  const before = lines.map(one => one.right).filter(at => at <= middle), after = lines.map(one => one.left).filter(at => at > middle);
  const left = before.length ? Math.max(...before) : own.left - 12, right = after.length ? Math.min(...after) : Math.max(...staves.map(one => one.right)), top = Math.min(...staves.map(one => one.top)) - 26, bottom = Math.max(...staves.map(one => one.bottom)) + 26;
  const x = paper.scrollLeft - frame.left - paper.clientLeft, y = paper.scrollTop - frame.top - paper.clientTop;
  return {left: left + x, top: top + y, width: right - left, height: bottom - top};
}
/** A page of notes with a player. `abc()` is read again each time, so it follows an editor. */
function sheet(abc) {
  const band = el('i', {className: 'band', hidden: true}), hint = el('i', {className: 'band hint', hidden: true}), spans = el('div', {className: 'spans'});
  const paper = el('div', {className: 'paper', role: 'region', tabIndex: 0, 'aria-label': 'Notes'}), said = el('p', {className: 'said', role: 'status'}), time = el('output');
  let tune = null, turn = 0, place = 0, total = 0, speed = 1, bars = [], here = null, moved = 0, length = 0, loop = null, drag = null;
  const on = {sung: true, rest: true};
  const edges = () => loop && [bars[loop[0]].at, bars[loop[1] + 1]?.at ?? length];
  const start = () => { const ends = edges(); if (ends && (place < ends[0] - 1e-6 || place >= ends[1] - 1e-6)) place = ends[0]; sound(tune, abc(), {from: place, speed, on, loop: ends, told}); };
  const play = el('button', {type: 'button', className: 'go', 'aria-label': 'Play the notes', onclick: () => attempt(async () => { if (sounding) hush(); else if (tune) start(); })}, icon('play'));
  const put = (mark, bar) => { mark.hidden = !bar; if (bar) for (const [side, value] of Object.entries(boxOfBar(bar.node, paper))) mark.style[side] = `${value}px`; };
  /** Shows the place: the bar on the paper, the slider and the clock. */
  const show = () => {
    const bar = place > 0 || sounding ? bars.findLast(one => one.at <= place + 1e-6) || bars[0] : null, second = 240 / timing(abc()).qpm / speed;
    if (bar !== here) { here = bar; put(band, bar); if (bar && sounding) follow(); }
    slide.value = place; slide.style.setProperty('--at', `${total ? 100 * place / total : 0}%`);
    time.textContent = `${clock(place * second)} / ${clock(total * second)}`;
  };
  const follow = () => {   // not while the person is reading somewhere else
    const top = band.offsetTop, bottom = top + band.offsetHeight;
    if (Date.now() - moved > 4000 && (top < paper.scrollTop || bottom > paper.scrollTop + paper.clientHeight)) paper.scrollTo({top: top - 12, behavior: calm() ? 'auto' : 'smooth'});
  };
  const told = now => {
    if (now !== null) place = now;
    const running = now !== null && !!sounding, looks = running ? 'pause' : 'play';
    if (play.dataset.looks !== looks) { play.dataset.looks = looks; play.replaceChildren(icon(looks)); play.setAttribute('aria-label', running ? 'Pause the notes' : 'Play the notes'); }
    show();
  };
  /** Marks the bars that repeat, one box for each line of notes, and says which they are. */
  const showLoop = () => {
    const lines = new Map();
    if (loop) for (const bar of bars.slice(loop[0], loop[1] + 1)) { const line = bar.node.closest('svg'); lines.set(line, [...lines.get(line) || [], boxOfBar(bar.node, paper)]); }
    spans.replaceChildren(...[...lines.values()].map(boxes => { const left = Math.min(...boxes.map(box => box.left)), right = Math.max(...boxes.map(box => box.left + box.width)), mark = el('i', {className: 'band span'}); Object.assign(mark.style, {left: `${left}px`, top: `${boxes[0].top}px`, width: `${right - left}px`, height: `${boxes[0].height}px`}); return mark; }));
    again.setAttribute('aria-pressed', String(!!loop));
    which.textContent = !loop ? '' : loop[0] === loop[1] ? `${loop[0] + 1}` : `${loop[0] + 1}-${loop[1] + 1}`;
    tip.hidden = !loop || loop[0] !== loop[1];
  };
  /** Sets the bars that repeat, or none, and goes on from there if it was playing. */
  const repeat = range => { loop = range; showLoop(); const ends = edges(); go(ends && (place < ends[0] || place >= ends[1]) ? ends[0] : place); };
  const go = to => { const running = !!sounding; hush(); place = Math.min(to, total); if (running) start(); else show(); };
  let held = false;
  const slide = el('input', {type: 'range', min: 0, max: 1, step: 'any', value: 0, 'aria-label': 'Position', oninput() { held ||= !!sounding; hush(); place = Number(slide.value); moved = 0; show(); follow(); }, onchange() { if (held) start(); held = false; }});
  const faster = pick('Speed', [.5, .75, 1, 1.25, 1.5, 2].map(rate => [rate, `${rate}×`]), value => { speed = Number(value); go(place); });
  faster.value = 1;
  const which = el('span', {className: 'which'}), tip = el('p', {className: 'said', role: 'status', hidden: true, textContent: 'Press another bar to repeat everything up to it.'});
  const again = button('Repeat', () => { const now = Math.max(0, bars.indexOf(here)); repeat(loop ? null : [now, now]); }, {className: 'ghost again', 'aria-pressed': 'false', title: 'Plays the same bars over and over. You can also drag across the bars.'});
  again.prepend(icon('repeat'));
  again.append(which);
  // Off, a track is silent and pale but stays readable, so a person can sing or play it over the other.
  const track = (name, label, sign) => { const it = button(label, () => { on[name] = !on[name]; it.setAttribute('aria-pressed', String(on[name])); shade(); sounding?.mix(name, on[name]); }, {'aria-pressed': 'true', title: name === 'rest' ? 'Turns the instruments and the chords on or off. In many songs the instruments rest while the voice sings, and only the chords go on.' : 'Turns this track on or off'}); it.prepend(icon(sign)); return it; };
  const tracks = el('div', {className: 'tracks', role: 'group', 'aria-label': 'Tracks', hidden: true}, track('sung', 'Vocal melody', 'voice'), track('rest', 'Accompaniment', 'music'));
  const shade = () => {
    const found = melodyIn(abc());
    tracks.hidden = !found;
    paper.classList.toggle('no-chords', !!found && !on.rest);
    for (const node of paper.querySelectorAll('[class*=abcjs-v]')) node.classList.toggle('silent', !!found && !on[node.classList.contains(`abcjs-v${found.place}`) ? 'sung' : 'rest']);
  };
  const under = event => {
    const system = event.target.closest?.('svg') || [...paper.querySelectorAll('svg')].find(one => { const box = one.getBoundingClientRect(); return event.clientY >= box.top && event.clientY < box.bottom; }), frame = paper.getBoundingClientRect(), x = event.clientX - frame.left - paper.clientLeft + paper.scrollLeft;
    return bars.find(bar => { if (bar.node.closest('svg') !== system) return false; const box = boxOfBar(bar.node, paper); return x >= box.left && x < box.left + box.width; });
  };
  // A mouse can drag across the bars to repeat. A finger scrolls there, so it uses the button and then presses the last bar.
  const drop = () => { const range = drag?.range; drag = null; if (range) repeat(range); return !!range; };
  let dragged = false;
  paper.addEventListener('pointerdown', event => { dragged = false; const bar = event.pointerType === 'mouse' && event.button === 0 && under(event); drag = bar ? {from: bars.indexOf(bar), range: null} : null; });
  paper.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse') return;
    const bar = under(event), at = bars.indexOf(bar);
    put(hint, drag?.range ? null : bar);
    if (!drag || at < 0 || (!drag.range && at === drag.from)) return;
    drag.range = [Math.min(at, drag.from), Math.max(at, drag.from)];
    loop = drag.range; showLoop();
  });
  paper.addEventListener('pointerup', () => { dragged = drop(); });
  paper.addEventListener('pointerleave', () => { put(hint, null); drop(); });
  paper.addEventListener('click', event => {
    const bar = under(event), at = bars.indexOf(bar);
    if (!bar || dragged) { dragged = false; return; }
    if (loop && (at < loop[0] || at > loop[1])) repeat([Math.min(at, loop[0]), Math.max(at, loop[1])]); else go(bar.at);
  });
  for (const kind of ['wheel', 'touchmove']) paper.addEventListener(kind, () => { moved = Date.now(); }, {passive: true});
  new ResizeObserver(() => { put(hint, null); put(band, here); showLoop(); }).observe(paper);
  const draw = async () => {
    const mine = ++turn, words = abc(), facts = timing(words);
    hush();
    said.replaceChildren(...words.trim() ? [facts.key && `Key ${facts.key}`, facts.meter && `${facts.meter} time`, `${Math.round(facts.tempo)} beats a minute`, `${facts.bars} bar${facts.bars === 1 ? '' : 's'}`].filter(Boolean).flatMap((fact, at) => [at ? ', ' : '', el('span', {textContent: fact})]) : ['No notes yet.']);   // each fact alone, so it can be translated
    try { const drawn = words.trim() ? await engrave(paper, words) : null; if (mine !== turn) return; tune = drawn; if (tune?.warnings?.length) said.append(`. ${tune.warnings.length} place${tune.warnings.length > 1 ? 's' : ''} could not be read: ${tune.warnings[0].replace(/<[^>]+>/g, '').slice(0, 120)}`); }
    catch (error) { tune = null; paper.replaceChildren(); said.textContent = error.message; }
    total = tune ? Math.max(0, ...notesOf(tune).map(note => note.start + note.duration)) : 0;
    bars = tune ? barsOf(tune) : [];
    place = 0; here = null; put(band, null); put(hint, null);
    length = tune ? tune.getTotalBeats() * tune.getBeatLength() : 0;
    loop = drag = null; showLoop();
    paper.append(spans, hint, band);
    slide.max = total || 1;
    play.disabled = slide.disabled = again.disabled = !tune;
    shade();
    told(null);
  };
  return {node: el('div', {className: 'score-page'}, el('div', {className: 'sheet-facts'}, said, tip), paper, el('div', {className: 'sheet-play', role: 'group', 'aria-label': 'Player'}, play, slide, time, el('div', {className: 'pace'}, faster, again), tracks)), draw};
}
export function drawSheet(host, item) {
  const page = sheet(() => item.score);
  host.replaceChildren(page.node);
  attempt(page.draw);
}
const LIMIT = 100000;
/** The score window: read, hear, move and edit the notes, then use them. */
export function openScore({title, abc, use, name, item}) {
  let undo = [], timer;
  const words = el('textarea', {className: 'code', spellcheck: false, value: abc, 'aria-label': 'Notes (ABC)', placeholder: 'X:1\nM:4/4\nL:1/4\nQ:1/4=90\nK:C\nCDEF|GABc|'}), page = sheet(() => words.value);
  const fresh = () => { const long = [...words.value].length > LIMIT; go.disabled = !words.value.trim() || long; if (long) toast(`A score can have ${LIMIT.toLocaleString()} characters at most.`); return page.draw(); };
  words.oninput = () => { clearTimeout(timer); timer = setTimeout(() => attempt(fresh), 350); };
  const move = act => { undo.push(words.value); words.value = act(words.value); back.disabled = false; attempt(fresh); };
  const back = button('Undo', () => { words.value = undo.pop(); back.disabled = !undo.length; attempt(fresh); }, {disabled: true});
  const go = button('Use these notes', () => { box.close(); use(words.value); }, {className: 'main'});
  const edit = button('Edit as text', () => { words.hidden = !words.hidden; edit.setAttribute('aria-pressed', String(!words.hidden)); if (!words.hidden) words.focus(); }, {'aria-pressed': String(!abc)});
  words.hidden = !!abc;
  const box = el('dialog', {className: 'window', 'aria-label': title, onclose() { hush(); clearTimeout(timer); box.remove(); }},
    el('header', {}, el('b', {textContent: title}), el('button', {type: 'button', className: 'icon', 'aria-label': 'Close', onclick: () => box.close()}, icon('x'))),
    el('div', {className: 'body'}, page.node, words),
    el('footer', {}, edit, button('Lower', () => move(one => transpose(one, -1)), {title: 'Move every note down a semitone'}), button('Higher', () => move(one => transpose(one, 1)), {title: 'Move every note up a semitone'}),
      button('Melody lower', () => move(one => shiftVocal(one, -1)), {title: 'Move the melody down an octave'}), button('Melody higher', () => move(one => shiftVocal(one, 1)), {title: 'Move the melody up an octave'}), back,
      button('Keep as a new score', () => attempt(async () => { if (words.value.trim()) { await keepScore(words.value, item); box.close(); } }), {title: 'Adds these notes to your library, to use or mash up later'}),
      button('Save notes', () => save(new Blob([words.value], {type: 'text/vnd.abc'}), `${name}.abc`)), button('Save MIDI', () => attempt(() => saveMidi(words.value, name))), use && go));
  document.body.append(box);
  box.showModal();
  attempt(fresh);
}
async function saveMidi(abc, name) { save(new Blob([].concat((await notation()).synth.getMidiFile(abc, {midiOutputType: 'binary'})), {type: 'audio/midi'}), `${name}.mid`); }
document.addEventListener('score', ({detail}) => openScore({title: 'Your own score', name: 'Score', ...detail}));

// ---- The song's own details -------------------------------------------------------------
export const artOf = item => item.art && state.items.find(one => one.id === item.art);
/** A cover that arrives while its song is open. */
export function showArt() {
  const item = state.items.find(one => one.id === (state.open?.id || state.open)), card = $('show').querySelector('.listen'), art = item && artOf(item);
  if (!card || !art) return;
  const face = card.querySelector('.art') || el('img', {className: 'art', alt: 'Cover art'});
  if (!face.isConnected) card.prepend(face);
  if (face.dataset.of !== art.id) { face.dataset.of = art.id; face.src = src('media', art); }
}
async function keepScore(abc, item) {
  await keep(new Blob([abc], {type: SHEET}), 'song', {text: item?.text || 'My score', title: item ? `${describe(item).slice(0, 80)}, new notes` : 'My score', score: abc, recipe: item?.recipe && {...item.recipe, seed: undefined}});
  await acts.load();
  toast('The score is in your library.');
}
function fromNotes(item, abc) {
  const recipe = item.recipe || {lyrics: wordsIn(abc)}, {result, ...settings} = recipe.settings || {};
  if (abc === item.score) acts.restore({...recipe, action: 'render', do: 'render', kind: 'song', settings: {...settings, abc: undefined}, text: item.recipe ? item.text : '', media: [{id: item.id}], model: recipe.action === 'transcribe' ? undefined : recipe.model, seed: undefined});
  else acts.restore({kind: 'song', action: 'song', settings: {...settings, abc}, text: item.text, lyrics: recipe.lyrics, media: [], model: recipe.action === 'transcribe' ? undefined : recipe.model});
}
const planOf = item => item.plan || {plan_version: 1, kind: 'music', style: item.text, lyrics: item.recipe?.lyrics || '', instrumental: !item.recipe?.lyrics?.trim(), seed: item.recipe?.seed, ...item.recipe?.options};
function saving(item) {
  const name = fileName(item), busy = act => async event => { const from = event.currentTarget; from.disabled = true; try { await act(); } catch (error) { toast(error.message); } finally { from.disabled = false; } };
  const whole = async () => (await store.get('items', item.id)).blob;
  const tags = async () => { const art = artOf(item), cover = art && await (await fetch(src('media', art))).blob(); return {title: describe(item).slice(0, 120), comment: item.text, seconds: item.seconds, cover: cover && {type: cover.type, bytes: new Uint8Array(await cover.arrayBuffer())}}; };
  const base = item.sheet ? [] : [button('MP3', busy(async () => save(await mp3(await whole(), await tags()), `${name}.mp3`))), button('FLAC', busy(async () => save(await flac(await whole()), `${name}.flac`)), {title: 'Smaller than the WAV, with nothing lost'})];
  const notes = item.score ? [button('Notes (ABC)', () => save(new Blob([item.score], {type: 'text/vnd.abc'}), `${name}.abc`)), button('MIDI', busy(() => saveMidi(item.score, name)))] : [];
  const files = (item.files || []).map(file => button(file.name, () => save(new Blob([Uint8Array.from(atob(file.base64), letter => letter.charCodeAt(0))], {type: file.type}), file.name)));
  return el('div', {className: 'buttons'}, ...base, ...notes, ...files, item.kind === 'song' && item.recipe ? button('Plan', () => save(new Blob([JSON.stringify(planOf(item), null, 2)], {type: 'application/json'}), `${name} plan.json`), {title: 'The words, settings and notes, to load again later'}) : null);
}
function artButton(item) {
  const model = [...state.models].sort((a, b) => b.id.includes('turbo') - a.id.includes('turbo')).find(one => one.kind === 'picture' && one.state === 'ready' && squaresOf(one).length);
  if (!model) return null;
  return button(item.art ? 'New cover art' : 'Make cover art', () => attempt(async () => {
    await local.ask({action: 'picture', do: 'art', kind: 'picture', mode: 'generate', model: model.id, text: `Cover art for ${describe(item).slice(0, 80)}`, song: item.id, options: {size: squaresOf(model)[0]}, settings: {}, media: []});
    toast('The cover is in the line. It joins the song when it is done.');
    await acts.refresh();
  }));
}
const squaresOf = model => ((model.can.modes.find(mode => mode.id === 'generate')?.params || []).find(param => param.id === 'size')?.choices || []).map(choice => choice.value).filter(value => { const [wide, tall] = value.split('x'); return wide === tall; }).sort((a, b) => Math.abs(parseInt(a) - 512) - Math.abs(parseInt(b) - 512));
/** Keep the opening and play the rest again. The model must still hold the song in memory. */
function again(item) {
  const model = state.models.find(one => one.id === item.recipe?.model);
  if (!item.session || !model?.can.retake) return null;
  const until = el('input', {type: 'range', min: 0, max: item.seconds, step: .1, value: Math.min(30, item.seconds / 2), 'aria-label': 'Keep the first seconds'}), said = el('output'), notes = el('textarea', {className: 'code', rows: 6, value: item.score || '', hidden: true, 'aria-label': 'Notes to keep'});
  const tell = () => { said.textContent = clock(until.value); until.style.setProperty('--at', `${100 * until.value / item.seconds}%`); };
  until.oninput = tell; tell();
  const by = pick('Keep by', [['time', 'Up to a moment'], ['notes', 'Up to a bar']], value => { notes.hidden = value !== 'notes'; time.hidden = value === 'notes'; hint.hidden = notes.hidden; }), time = el('div', {className: 'slide'}, until, said), hint = el('p', {className: 'hint', hidden: true, textContent: 'Delete the bars you want played again. Leave whole bars.'});
  const go = button('Play the rest again', () => attempt(async () => {
    if (by.value === 'notes' && !notes.value.trim()) throw new Error('Keep at least one bar.');
    await local.ask({...item.recipe, action: 'song', do: 'retake', kind: 'song', seed: undefined, takeOf: item.stack, options: {retake_of: item.session, ...by.value === 'notes' ? {retake_abc_prefix: notes.value} : {retake_seconds: Number(until.value)}}});
    toast('A new take is in the line.');
    await acts.refresh();
  }));
  return el('details', {className: 'inner'}, el('summary', {}, el('span', {textContent: 'Keep the opening'}), icon('caret')), ...item.score ? [by] : [], time, hint, notes, el('div', {className: 'buttons'}, go), el('p', {className: 'hint', textContent: 'Works for the last two songs this model made.'}));
}
/** Why the end of a song may be missing. The model stops at its own limit, and the song is kept. */
export const cutNote = ({cutShort, sheet}) => !cutShort ? '' : cutShort.includes('singing') ? 'This song reached the length limit of the model, so its ending may be missing.'
  : sheet ? 'These notes reached the length limit of the model, so the last part is missing.' : 'The notes behind this song reached the length limit of the model, so its last part may not follow them.';
export function songStory(item) {
  if (!isSound(item)) return {};
  if (item.kind === 'voice') return {save: saving(item)};
  const title = el('input', {type: 'text', value: item.title || '', placeholder: 'Name this song', maxLength: 120, 'aria-label': 'Name', onchange: () => attempt(() => change(item, {title: title.value.trim()}))});
  return {title, save: saving(item), uses: [el('div', {className: 'buttons'}, item.score ? button('Score', () => openScore({title: 'Score', abc: item.score, name: fileName(item), item, use: abc => fromNotes(item, abc)})) : null, item.score ? button('New song from its notes', () => fromNotes(item, item.score)) : null, artButton(item)), again(item)].filter(Boolean)};
}

/** A score that comes with words brings them along. Lyrics already in the box stay, and the person can choose. */
export function bringWords(item) {
  const words = item.score && !item.recipe && wordsIn(item.score), box = $('lyrics'), before = box.value;
  if (!words || before.trim() === words) return;
  const put = text => { box.value = text; acts.redraw(); };
  if (!before.trim()) { put(words); toast('The words of the score are in Lyrics.'); } else toast('This score has words too. Your own lyrics are kept.', 'Use its words', () => put(words));
}

// ---- The box, when it makes a song --------------------------------------------------------
export const styleRow = {id: 'styles', type: 'looks', group: 'Style', label: 'Style', rows: STYLES, standard: {}, local: true, notes: styleNotes};
const CLASHES = [['Plainchant', 'Drums'], ['Ambient', 'Driving']];   // the pairs the current page warns about
function styleNotes(picks) {
  const chosen = Object.values(picks), notes = CLASHES.filter(pair => pair.every(name => chosen.includes(name))).map(([first, second]) => `${first} and ${second} ask for opposite things. Both are kept.`);
  if (picks.Language && !document.getElementById('lyrics')?.value.trim()) notes.unshift('The language has no effect without lyrics.');
  return notes;
}
export const styleWords = values => STYLES.map(row => row.options.find(([name]) => name === values?.styles?.[row.name])?.[1]).filter(Boolean).join(' ');
export function songWish(wish, {values, model}) {
  if (wish.do === 'trimSound' || wish.do === 'joinSound') return {...wish, text: wish.do === 'trimSound' ? `Part of ${describe(state.used[0]).slice(0, 60)}` : `${state.used.length} sounds joined`};
  if (wish.kind !== 'song') return wish;
  const typed = $('text').value.trim(), extra = styleWords(values);
  if (extra) wish.style = [typed, extra].filter(Boolean).join(' ');
  if (values.result === 'score' && wish.action === 'song' && model?.can.modes.includes('plan')) Object.assign(wish, {mode: 'plan', do: 'compose'});
  return wish;
}
/** What the song still lacks, in words. */
export function songMissing({action, model}) {
  if (action?.id === 'mash') try { mashup(state.used[0].score, state.used[1].score); } catch (error) { return error.message; }
  if (action?.kind !== 'song' || !action.lyrics || !model) return '';
  const sung = [...$('lyrics').value].length, style = [...$('text').value].length, {max_style_characters: wide, max_text_characters: both} = model.can, {count: long, limit: most} = lyricLength($('lyrics').value, model.can);
  return long > most ? `The lyrics can have ${most.toLocaleString()} characters.` : style > wide ? `The style can have ${wide.toLocaleString()} characters.` : both && sung + style > both ? `Style and lyrics together can have ${both.toLocaleString()} characters.` : '';
}
const TAGS = ['Intro', 'Verse', 'Pre-Chorus', 'Chorus', 'Bridge', 'Instrumental', 'Outro'];
function section(tag) {
  const box = $('lyrics'), at = box.selectionStart ?? box.value.length, before = box.value.slice(0, at);
  box.focus();
  box.setRangeText(`${before && !before.endsWith('\n') ? '\n' : ''}[${tag}]\n`, at, at, 'end');
  acts.redraw();
}
const counted = el('span', {className: 'count'}), tags = pick('Add a section', [['', 'Add a section'], ...TAGS.map(tag => [tag, tag])], tag => { tags.value = ''; if (tag) section(tag); });
const help = el('div', {id: 'song-help', hidden: true}, counted, tags);
$('lyrics-part').firstElementChild.append(help);
$('style-part').firstElementChild.append(button('Ideas', () => attempt(ideas), {title: 'Ready songs, with a style and words'}));
$('lyrics').addEventListener('input', () => { count(); acts.redraw(true); });
let drawn = {};
const count = () => { const {count: long, limit} = lyricLength($('lyrics').value, drawn.model?.can); counted.textContent = long ? `${long.toLocaleString()} of ${limit.toLocaleString()}` : ''; };
export function drawSongHelp(now) {
  drawn = now;
  help.hidden = !now.action?.lyrics || !now.model;
  if (!help.hidden) count();
}

// ---- Ideas: ready songs to start from, and plans saved earlier -------------------------------
let examples;
const tidy = text => text.replace(/\*\*/g, '').replace(/^\s*Musical Direction:\s*/i, '').trim();   // some come with marks of a document around them
const TONGUE = code => { try { return code.length < 4 ? new Intl.DisplayNames(undefined, {type: 'language'}).of(code) : code[0].toUpperCase() + code.slice(1); } catch { return code; } };
async function ideas() {
  // All of them come at once and are searched here, so what you look for stays in the page.
  if (state.models.some(model => model.can.prompt_examples)) examples ??= await (await studio('music/examples', {open: true})).json();
  const {examples: list = [], languages = [], families = []} = examples || {}, found = el('div', {className: 'ideas'}), said = el('p', {className: 'said', role: 'status'});
  const find = el('input', {type: 'search', placeholder: 'Search', 'aria-label': 'Search ideas', oninput: () => draw()}), tongue = pick('Language', [['', 'Any language'], ...languages.map(code => [code, TONGUE(code)])], () => draw()), family = pick('Kind of music', [['', 'Any kind'], ...families.map(name => [name, name])], () => draw());
  const draw = () => {
    const words = find.value.trim().toLowerCase(), shown = list.filter(one => (!tongue.value || one.language === tongue.value) && (!family.value || one.family === family.value) && (!words || `${one.style} ${one.caption} ${one.lyrics}`.toLowerCase().includes(words)));
    said.textContent = `${shown.length} of ${list.length}`;
    found.replaceChildren(...shown.map(one => el('button', {type: 'button', onclick() { box.close(); $('text').value = tidy(one.caption); $('lyrics').value = one.lyrics || ''; acts.redraw(); write($('text')); }}, el('b', {textContent: one.style}), el('small', {textContent: TONGUE(one.language)}), el('span', {textContent: tidy(one.caption)}))));
  };
  const file = el('input', {type: 'file', accept: 'application/json,.json', hidden: true, onchange: () => attempt(async () => { await loadPlan(file.files[0]); box.close(); })});
  const box = el('dialog', {className: 'window', 'aria-label': 'Ideas for a song', onclose: () => box.remove()},
    el('header', {}, el('b', {textContent: 'Ideas for a song'}), el('button', {type: 'button', className: 'icon', 'aria-label': 'Close', onclick: () => box.close()}, icon('x'))),
    el('div', {className: 'body'}, ...list.length ? [el('div', {className: 'filters'}, find, tongue, family), said, found] : [el('p', {className: 'said', textContent: 'The models here come with no ideas. You can still open a plan.'})]),
    el('footer', {}, file, button('Open a plan', () => file.click()), button('Save this as a plan', savePlan)));
  document.body.append(box);
  box.showModal();
  draw();
}
function savePlan() {
  const {controls, values} = drawn, lyrics = $('lyrics').value;
  save(new Blob([JSON.stringify({plan_version: 1, kind: 'music', mode: values.result === 'score' ? 'plan' : 'generate', style: [$('text').value.trim(), styleWords(values)].filter(Boolean).join(' '), lyrics, instrumental: !lyrics.trim(), ...values.seed !== undefined && {seed: values.seed}, ...optionsOf(controls, values)}, null, 2)], {type: 'application/json'}), 'Song plan.json');
}
const FIELDS = ['steps', 'cfg_scale', 'cot', 'duration', 'max_duration', 'bpm', 'keyscale', 'timesignature', 'language', 'plan_caption', 'loop_depth', 'score_semitones', 'score_octaves'];
async function loadPlan(file) {
  let plan;
  try { plan = JSON.parse(await file.text()); } catch { throw new Error('That file is not a song plan.'); }
  if (plan?.kind !== 'music') throw new Error('That file is not a song plan.');
  const settings = Object.fromEntries([...FIELDS.map(name => [name, name === 'timesignature' && plan[name] ? String(plan[name]) : plan[name]]), ...Object.entries(plan.sampling || {}).map(([name, value]) => [`sampling.${name}`, value]), ['abc', plan.abc || plan.score], ['result', plan.mode === 'plan' && !plan.score ? 'score' : undefined]].filter(([, value]) => value !== undefined && value !== null && value !== '' && value !== 0));
  acts.restore({kind: 'song', action: 'song', text: plan.style || '', lyrics: plan.instrumental ? '' : plan.lyrics || '', settings, seed: plan.seed ?? undefined, media: []});
  toast('The plan is in the box.');
}

// ---- Hearing a song while it is made ----------------------------------------------------------
let live = null;
const stopper = button('Stop listening', () => { quiet(); stopCard(); }, {id: 'stop-live', hidden: true});   // the sound may outlast the job
document.body.append(stopper);
/** A sound that plays on without a card in the page gets its own way to stop. */
export const offCard = gone => { stopper.hidden = !gone; };
function quiet() { live?.end.abort(); live?.audio.close(); live = null; stopper.hidden = true; }
/** How far the live sound is, in seconds. What is still to be heard has not been heard. */
const reached = mine => live === mine ? mine.heard - Math.max(0, mine.next - mine.audio.currentTime) : null;
/** The song is finished and has its card: the card goes on from where the ear is. When it cannot, the live sound plays to its end. */
export async function handOver(cardOf) {
  const mine = live;
  if (!mine?.heard || mine.handing) return;
  const hear = cardOf(mine.job)?.querySelector('.hear');
  if (!hear?.isConnected) return;
  mine.handing = true;
  try { if (await carryOn(hear, () => reached(mine), offCard) && live === mine) quiet(); }
  catch (error) { console.warn('The song plays on without its card:', error?.message); }
}
async function listen(job) {
  quiet();
  stopCard();
  const mine = live = {job: job.id, end: new AbortController(), audio: new AudioContext(), next: 0, heard: 0};
  let held = '';
  stopper.hidden = false;
  try {
    const {body} = await studio(`operations/${job.operation}/stream`, {signal: mine.end.signal}), reader = body.pipeThrough(new TextDecoderStream()).getReader();
    for (let {done, value} = await reader.read(); !done; {done, value} = await reader.read()) {
      const lines = (held + value).split('\n');
      held = lines.pop();
      for (const chunk of lines.filter(Boolean).map(line => JSON.parse(line)).filter(chunk => chunk.type === 'audio')) {
        const samples = new Int16Array(Uint8Array.from(atob(chunk.pcm), letter => letter.charCodeAt(0)).buffer), part = mine.audio.createBuffer(2, samples.length / 2, chunk.sample_rate), node = mine.audio.createBufferSource();
        for (const side of [0, 1]) part.getChannelData(side).forEach((_, at, to) => { to[at] = samples[at * 2 + side] / 32768; });
        node.buffer = part; node.connect(mine.audio.destination);
        mine.next = Math.max(mine.audio.currentTime + .05, mine.next);
        node.start(mine.next); mine.next += part.duration; mine.heard += part.duration;
      }
    }
  } catch (error) { if (error.name !== 'AbortError' && !(mine.heard && state.items.some(item => item.id === mine.job))) toast(error.message.startsWith('The server no longer') ? 'The song is already finished.' : `Cannot listen: ${error.message}`); if (live === mine && !mine.heard) quiet(); }
  if (live === mine) setTimeout(() => { if (live === mine) quiet(); }, Math.max(0, mine.next - mine.audio.currentTime) * 1000 + 300);
}
export function liveButton(job) {
  if (job.wish?.kind !== 'song' || job.wish.mode === 'plan' || !job.started || !job.operation || job.state !== 'working') return null;
  const model = state.models.find(one => one.id === job.wish.model);   // none while the list loads, or when the model has gone
  if (!model?.can?.streaming) return null;
  const on = live?.job === job.id;
  return button(on ? 'Stop listening' : 'Listen', event => { event.stopPropagation(); if (on) quiet(); else attempt(() => listen(job)); acts.refresh(); });
}

// ---- The player: five seconds back or on, and its speed. The part picker: hear only that part ----
const heard = () => $('show').querySelector('video, audio');
const jump = by => { const player = heard(); if (player) player.currentTime = Math.max(0, Math.min(player.duration || 0, player.currentTime + by)); };
const speed = pick('Speed', [.5, .75, 1, 1.25, 1.5, 2].map(rate => [rate, `${rate}×`]), rate => { const player = heard(); if (player) player.playbackRate = Number(rate); });
speed.value = 1; speed.id = 'speed';
$('play').before(el('button', {type: 'button', className: 'jump', title: 'Back 5 seconds', 'aria-label': 'Back 5 seconds', onclick: () => jump(-5)}, '−5'));
$('play').after(el('button', {type: 'button', className: 'jump', title: 'On 5 seconds', 'aria-label': 'On 5 seconds', onclick: () => jump(5)}, '+5'));
$('mute').before(speed);
$('show').addEventListener('play', event => { event.target.playbackRate = Number(speed.value); if (live) quiet(); }, true);
const part = button('Hear it', () => attempt(async () => {
  const player = heard(), [from, to] = ['from', 'to'].map(name => Number($(name).value));
  if (!player) return;
  const stop = () => { if (player.currentTime >= to || player.currentTime < from - .3) { if (player.currentTime >= to) player.pause(); player.removeEventListener('timeupdate', stop); } };
  player.currentTime = from;
  player.addEventListener('timeupdate', stop);
  await player.play();
}), {id: 'hear', title: 'Play only this part'});
$('span').after(part);
// The part of the song box that is not a word or a button is still its field.
for (const id of ['style-part', 'lyrics-part']) $(id).addEventListener('click', event => { if (!event.target.closest('button, select, textarea, label, input')) $(id).querySelector('textarea').focus(); });
