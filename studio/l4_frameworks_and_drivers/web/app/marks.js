// Marking areas on a picture, each with its own words, and the same rows for one instruction per picture.
// The model reads a mask of plain colours on black, at the picture's own size, and a sentence that names each colour.
import {$, el, icon, src, state, toast} from './base.js';
import {tr} from './i18n.js';
import {COLOURS, TOKEN, bare, markerOf} from './marked.js';
import {split} from './picture.js';
import {dotOf} from './typed.js';

const css = name => `rgb(${COLOURS[name]})`;
const GRID = 3, LOUPE = 108;
let marks = null, colour = 'orange', canvas = null, able = false, drawing = null;
/** The marker as the box shows it, which areas some words name, and the words as a recipe keeps them. */
const shown = name => tr(markerOf(name));
const named = text => Object.keys(COLOURS).filter(name => text.includes(shown(name)) || text.includes(markerOf(name)));
export const plain = text => Object.keys(COLOURS).reduce((words, name) => words.replaceAll(shown(name), markerOf(name)), text);
const local = text => Object.keys(COLOURS).reduce((words, name) => words.replaceAll(markerOf(name), shown(name)), text);
const changed = () => document.dispatchEvent(new Event('inputs'));
// After Make the picture closes, but its marks stay with it in the box, as the words do. Otherwise a second try would go out without them.
let held = null, takesMarks = false;
const active = () => canvas?.isConnected ? marks : held && takesMarks && !state.open && state.used.length === 1 && state.used[0].id === held.id ? held : null;
const drawn = () => Object.keys(COLOURS).filter(name => active()?.strokes.some(stroke => stroke.colour === name));
export const lift = () => canvas?.isConnected && marks.strokes.length ? {...marks, id: state.open.id, mask: state.mask, width: canvas.width, height: canvas.height} : active();
export const hold = kept => { held = kept; };
export const takeMarks = yes => { takesMarks = yes; };
/** The picture is opened again from the box: its marks are drawn on it again. */
export function putBack(item) { const kept = held; held = null; if (kept?.id === item.id) startMark(kept); }
export const anyMarks = () => drawn().length > 0;
/** Whether the picture in the box keeps marks that can be opened again. */
export const holdsMarks = () => !canvas && drawn().length > 0;

const swatches = el('div', {className: 'swatches', role: 'group', 'aria-label': 'Colour of the area'}, ...Object.keys(COLOURS).map(name => {
  const one = el('button', {type: 'button', title: `Mark a ${name} area`, 'aria-label': `Mark a ${name} area`, data: {colour: name}, onclick: () => { colour = name; face(); }});
  one.style.setProperty('--ink-of', css(name));
  return one;
}));
const clear = el('button', {type: 'button', className: 'ghost', onclick: () => { Object.assign(marks, {strokes: []}); done(); }}, icon('trash'), 'Clear');
const loupe = el('canvas', {id: 'loupe', width: LOUPE, height: LOUPE, hidden: true, 'aria-hidden': 'true'});
$('brush').prepend(swatches);
$('brush').append(clear);
document.body.append(loupe);
function face() {
  swatches.querySelectorAll('button').forEach(one => one.setAttribute('aria-pressed', String(one.dataset.colour === colour)));
  $('brush-undo').disabled = clear.disabled = !marks?.strokes.length;
}
function paint(pen, strokes) {
  Object.assign(pen, {lineCap: 'round', lineJoin: 'round'});
  for (const {width, points, colour: name} of strokes) {
    Object.assign(pen, {lineWidth: width, strokeStyle: css(name)});
    pen.beginPath();
    points.forEach(([x, y]) => pen.lineTo(x, y));
    pen.lineTo(points.at(-1)[0] + .1, points.at(-1)[1]);
    pen.stroke();
  }
}
const all = () => drawing ? [...marks.strokes, drawing] : marks.strokes;
function redraw() { const pen = canvas.getContext('2d'); pen.clearRect(0, 0, canvas.width, canvas.height); paint(pen, all()); }
/** The spot under the brush, larger, so a small thing can be traced without the pointer over it. */
function magnify(event, [x, y]) {
  const pen = loupe.getContext('2d'), box = canvas.getBoundingClientRect(), scale = GRID * box.width / canvas.width, half = LOUPE / 2 / scale;
  pen.fillStyle = '#000';
  pen.fillRect(0, 0, LOUPE, LOUPE);
  pen.save();
  pen.scale(scale, scale);
  pen.translate(half - x, half - y);
  pen.drawImage($('show').querySelector('.frame > img'), 0, 0, canvas.width, canvas.height);
  pen.globalAlpha = .55;
  paint(pen, all());
  pen.restore();
  pen.strokeStyle = '#fff';
  pen.strokeRect(LOUPE / 2 - 4, LOUPE / 2 - 4, 8, 8);
  loupe.hidden = false;
  loupe.style.left = `${event.clientX + 24 + LOUPE > innerWidth ? event.clientX - 24 - LOUPE : event.clientX + 24}px`;
  loupe.style.top = `${Math.max(8, event.clientY - 24 - LOUPE)}px`;
}
function done() {
  const before = drawn.last || [], now = drawn();
  // One area needs no marker: the words are about it. From the second on, each area stands in the words by its marker.
  let text = $('text').value;
  for (const name of before) if (!now.includes(name)) text = text.replaceAll(shown(name), '').trim();
  if (now.length > 1) {
    if (text.trim() && !named(text).length && !text.includes(TOKEN)) text = `${shown(before[0] || now[0])} ${text.trim()}`;
    for (const name of now) if (!named(text).includes(name)) text = `${text.trim()}${text.trim() ? '\n' : ''}${shown(name)} `;
  }
  if (text !== $('text').value) $('text').value = text;
  drawn.last = now;
  redraw();
  state.mask = marks.strokes.length ? solid({strokes: marks.strokes, width: canvas.width, height: canvas.height}) : null;
  face();
  changed();
}
function solid({strokes, width, height}) {
  const flat = el('canvas', {width, height}), pen = flat.getContext('2d');
  paint(pen, strokes);
  const image = pen.getImageData(0, 0, flat.width, flat.height), {data} = image, inks = Object.values(COLOURS);
  for (let at = 0; at < data.length; at += 4) {
    const near = data[at + 3] < 128 ? [0, 0, 0] : inks.reduce((best, ink) => off(ink, data, at) < off(best, data, at) ? ink : best);
    [data[at], data[at + 1], data[at + 2]] = near;
    data[at + 3] = 255;
  }
  pen.putImageData(image, 0, 0);
  return flat.toDataURL('image/png');
}
const off = (ink, data, at) => ink.reduce((sum, level, side) => sum + (level - data[at + side]) ** 2, 0);

export function canMark(on) {
  able = on;
  $('mark').hidden = !on;
  if (!on && !$('brush').hidden) stopMark();
}
export function stopMark() {
  canvas?.remove();
  canvas = marks = drawing = null;
  drawn.last = [];
  $('brush').hidden = loupe.hidden = true;
  $('mark').setAttribute('aria-pressed', 'false');
  state.mask = null;
  split();
}
export function toggleMark() { if (canvas) { stopMark(); changed(); } else startMark(); }
function startMark(saved) {
  const picture = $('show').querySelector('.frame > img');
  if (!picture.naturalWidth) { picture.addEventListener('load', () => startMark(saved), {once: true}); return; }
  canvas = el('canvas', {width: picture.naturalWidth, height: picture.naturalHeight});
  marks = {strokes: saved?.strokes || []};
  split(false);
  const spot = event => { const box = canvas.getBoundingClientRect(); return [(event.clientX - box.left) * canvas.width / box.width, (event.clientY - box.top) * canvas.height / box.height]; };
  canvas.onpointerdown = event => {
    if (!event.isPrimary) { drawing = null; loupe.hidden = true; redraw(); return; }   // a second finger zooms
    canvas.setPointerCapture(event.pointerId);
    drawing = {colour, width: canvas.width * $('brush-size').value / 100, points: [spot(event)]};
    redraw();
    magnify(event, spot(event));
  };
  canvas.onpointermove = event => { if (!drawing || !event.isPrimary) return; drawing.points.push(spot(event)); redraw(); magnify(event, spot(event)); };
  canvas.onpointerup = canvas.onpointercancel = () => { loupe.hidden = true; if (!drawing) return; marks.strokes.push(drawing); drawing = null; done(); };
  $('brush-undo').onclick = () => { marks.strokes.pop(); done(); };
  picture.after(canvas);
  $('brush').hidden = false;
  $('mark').setAttribute('aria-pressed', 'true');
  drawn.last = drawn();
  if (marks.strokes.length) done(); else face();
}

// ---- The markers of the areas, and rows of words for a run over many pictures ----------------
const chips = el('div', {id: 'areas', hidden: true, role: 'group', 'aria-label': 'Marked areas'});
/** Swaps the strokes of the picture in hand: the open one, or the closed one that keeps its marks. */
function setStrokes(strokes) {
  if (canvas) { marks.strokes = strokes; done(); return; }
  held = {...held, strokes, mask: strokes.length ? solid({...held, strokes}) : null};
  changed();
}
/** Takes one area away: its paint, and in the words its tag. A line that is only about this area goes too, or it would be read as being about the others. */
function dropArea(name) {
  const {strokes} = active(), text = $('text').value, others = drawn().some(one => one !== name);
  const about = line => named(line).length === 1 && named(line)[0] === name;
  const kept = text.split('\n').filter(line => !(others && about(line))).join('\n');
  $('text').value = plain(kept).replaceAll(markerOf(name), '').replace(/ {2,}/g, ' ').trim();
  $('text').value = local($('text').value);
  setStrokes(strokes.filter(stroke => stroke.colour !== name));
  const back = canvas || held, picture = state.used[0]?.id;
  toast('The area is removed.', 'Undo', () => {
    if ((canvas || held) !== back && state.used[0]?.id !== picture) return;   // another picture is in the box by now
    if (!canvas && !held) return;
    setStrokes(strokes);
    $('text').value = text;
    changed();
  });
}
let insert = () => {};
export const insertWith = given => { insert = given; };
const rows = el('div', {id: 'rows', hidden: true});
$('typed').before(rows);
/** The areas stand beside the picture they are on. */
export const placeAreas = () => { if (!chips.hidden) $('using').append(chips); else chips.remove(); };
const own = {};   // one instruction for each picture of a "One by one" run
const eachOf = now => now.values.each && now.action?.id === 'change' && state.used.length > 1;
function row(key, mark, label, words, write) {
  const box = el('textarea', {rows: 1, value: words, id: `row-${key}`, placeholder: label, 'aria-label': label, oninput() { write(box.value); grow(box); document.dispatchEvent(new Event('inputs-quiet')); }});
  return el('div', {className: 'words-row'}, mark, box);
}
const grow = box => { box.style.height = 'auto'; box.style.height = `${box.scrollHeight}px`; };
export function drawRows(now) {
  wantMark(now);
  if (held && !state.used.some(item => item.id === held.id)) held = null;   // the picture was taken out of the box
  const areas = drawn(), each = eachOf(now), wanted = each ? `each ${state.used.map(item => item.id)}` : '';
  chips.hidden = !areas.length;
  placeAreas();
  if (chips.dataset.of !== `${areas}`) {
    chips.dataset.of = `${areas}`;
    chips.replaceChildren(...areas.map(name => el('span', {className: 'area', data: {colour: name}},
      el('button', {type: 'button', className: 'put', title: 'Put this area in your words', onclick: () => insert(shown(name))}, dotOf(name), el('span', {textContent: markerOf(name).slice(1, -1)})),
      el('button', {type: 'button', className: 'drop', title: 'Remove this area', 'aria-label': `Remove the ${name} area`, onclick: () => dropArea(name)}, icon('x')))));
  }
  rows.hidden = !wanted;
  if (wanted && !$('text').disabled) $('text').placeholder = 'For every picture, or leave empty';
  else if (areas.length && !$('text').disabled) $('text').placeholder = 'Say what changes there';
  if (rows.dataset.wanted === wanted) return;   // never rebuilt under the caret
  rows.dataset.wanted = wanted;
  rows.replaceChildren(...each ? state.used.map(item => row(item.id, el('img', {className: 'shot', src: src('thumb', item), alt: ''}), 'What changes in this one', own[item.id] || '', words => { own[item.id] = words; })) : []);
  rows.querySelectorAll('textarea').forEach(grow);
}
const looksOf = ({controls, values}) => { const control = controls.find(one => one.type === 'looks'), picks = values.looks || {}; return control ? control.rows.flatMap(line => line.options.filter(([name]) => picks[line.name] === name)) : []; };
/** An area whose marker stands on a line of its own, with nothing said about it. */
const alone = words => { const line = plain(words).split('\n').find(one => named(one).length && !named(one).reduce((rest, name) => rest.replaceAll(markerOf(name), ''), one).trim()); return line && named(line)[0]; };
/** What is still missing in the rows or the marks. Undefined leaves the question to the box. */
export function rowsMissing(now) {
  const words = $('text').value, areas = drawn();
  if (words.includes(TOKEN) || looksOf(now).some(([, text]) => text.includes(TOKEN))) return areas.length ? '' : able ? 'Mark the area in the picture.' : 'Open one picture to mark the area.';
  const said = named(words), lost = said.find(name => !areas.includes(name)), silent = said.length && (areas.find(name => !said.includes(name)) || alone(words));
  if (lost) return able || active() ? `Mark the ${lost} area in the picture.` : 'Open one picture to mark the area.';
  if (silent) return `Say what changes in the ${silent} area.`;
  if (eachOf(now) && state.used.every(item => (own[item.id] || '').trim())) return '';
  return undefined;
}
export const wordsFor = (item, words) => [words, (own[item.id] || '').trim()].filter(Boolean).join(' ');
/** A token in the words or a Look wants a mark, so the brush is put in the hand, once. */
let offeredBrush = false;
function wantMark(now) {
  const wants = $('text').value.includes(TOKEN) || looksOf(now).some(([, text]) => text.includes(TOKEN));
  if (wants && !offeredBrush && able && !canvas) startMark();
  offeredBrush = wants && (offeredBrush || able);
}
/** The marks as part of a wish. The Looks join the sentence here, because one of them may name the area. */
export function markWish(now, wish) {
  const areas = drawn();
  if (!areas.length) return {};
  const typed = $('text').value.trim(), lead = plain(typed), whole = !named(typed).length && !lead.includes(TOKEN), looks = looksOf(now), inline = !looks.some(([, , avoid]) => avoid?.length), {looks: _, ...options} = wish.options;
  return {mask: canvas ? state.mask : active().mask, options: inline ? options : wish.options, text: typed.replaceAll(TOKEN, 'the marked area'),
    marking: {lead: whole ? '' : lead, looks: inline ? looks.map(([, text]) => text).join(' ') : '', areas: areas.map(name => ({name, ...whole && {words: lead}})), strokes: active().strokes}};
}
/** "Make it again" on a marked change: the picture opens with its marks and their words. */
export function remark(recipe) {
  const {strokes, areas, lead} = recipe.marking, said = areas.filter(area => area.words), same = said.every(area => area.words === said[0].words);
  startMark({strokes: structuredClone(strokes)});
  $('text').value = local([lead, ...said.length ? same ? [said[0].words] : said.map(area => `${markerOf(area.name)} ${area.words}`) : []].filter(Boolean).join('\n'));   // an older recipe has words for each area
  changed();
}
