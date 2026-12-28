// The one library: justified rows of everything made, with filters and nothing else.
import {fetching, lineWords, stopButton, waitingWords} from './status.js';
import {tagged} from './typed.js';
import {artOf, liveButton, handOver} from './song.js';
import {$, KINDS, KIND_ICON, attempt, clock, describe, el, icon, isSound, local, peaks as peaksOf, src, state, toast} from './base.js';

import {drawExamples, layoutExamples} from './examples/examples.js';
import {living} from './alive.js';
import {hearButton, heard} from './listen.js';
import {gliding, move} from './motion.js';
import {language, tr} from './i18n.js';
import {filtering, inOrder, kept, star, toggle} from './library.js';

let acts = {};
export const wallActs = given => { acts = given; };
export function shown() {
  return inOrder(state.items.filter(kept));
}
// Takes of one thing are one tile. The newest stands for them; the stage shows the rest.
export function stacks() {
  const found = new Map();
  for (const item of shown()) found.has(item.stack) ? found.get(item.stack).push(item) : found.set(item.stack, [item]);
  return [...found.values()];
}
const ratio = item => isSound(item) ? 1.45 : Math.min(2.4, Math.max(.5, (item.width || 1) / (item.height || 1)));
const GAP = 12, FOOT = 62;   // an example has its words under its picture
/** How far the last row stops short of the edge (0 is full) when rows are at most this high. */
function shortfall(tiles, width, target) {
  let count = 0, sum = 0;
  for (const tile of tiles) { count++; sum += tile.ratio; if ((width - GAP * (count - 1)) / sum <= target) count = sum = 0; }
  return count ? 1 - (sum * target + GAP * (count - 1)) / width : 0;
}
/** A short wall gets the row height that fills its last row best. A long one keeps its height, so nothing jumps as you make more. */
function rowHeight(tiles, width) {
  const usual = (width < 620 ? 165 : 250) * (Number(localStorage.tiles) || 1);
  if (tiles.length > 24) return usual;
  const heights = Array.from({length: 13}, (_, step) => usual * (.88 + step * .03));
  return heights.reduce((best, one) => shortfall(tiles, width, one) < shortfall(tiles, width, best) - .02 ? one : best, usual);
}
/** Gives every tile its place in rows of one width, from `top` on, and returns where the next thing can start. */
function arrange(tiles, width, foot, target, top = 0) {
  let row = [], sum = 0;
  const place = height => {
    let left = 0;
    for (const tile of row) { tile.spot = {left, top, width: tile.ratio * height, height: height + foot}; left += tile.ratio * height + GAP; }
    top += height + foot + GAP; row = []; sum = 0;
  };
  for (const tile of tiles) {
    row.push(tile); sum += tile.ratio;
    const height = (width - GAP * (row.length - 1)) / sum;
    if (height <= target) place(height);
  }
  if (row.length) { const full = (width - GAP * (row.length - 1)) / sum; place(full <= target * 1.25 ? full : target); }   // a last row that nearly fills the width fills it
  return top;
}
const put = (node, {left, top, width, height}) => Object.assign(node.style, {transform: `translate(${left}px, ${top}px)`, width: `${width}px`, height: `${height}px`});
/** Lays out the examples: every card is in the page. */
function layout(cards, root) {
  root.style.height = `${arrange(cards, root.clientWidth, FOOT, rowHeight(cards, root.clientWidth))}px`;
  for (const card of cards) put(card, card.spot);
}

// ---- Only what is near the window is in the page, so a wall of thousands is as quick as a wall of thirty -------------
let entries = [], periods = [], drawnRange = '';
const small = matchMedia('(max-width: 760px), (pointer: coarse)');
const HEAD = 46, DAY = 864e5, capital = text => text[0].toUpperCase() + text.slice(1);
/** Today, the week before it, then month by month: the way people remember when they made something. */
function periodOf(at) {
  const day = new Date(at * 1000), midnight = new Date().setHours(0, 0, 0, 0);
  if (day >= midnight) return capital(new Intl.RelativeTimeFormat(language, {numeric: 'auto'}).format(0, 'day'));
  return day >= midnight - 6 * DAY ? tr('Past 7 days') : day.toLocaleDateString(language, {year: 'numeric', month: 'long'});
}
function divide() {
  const found = new Map();
  let name = entries.find(one => one.takes) ? '' : periodOf(Date.now() / 1000);
  for (const one of entries) { name = one.takes ? periodOf(one.takes[0].at) : name || periodOf(Date.now() / 1000); if (!found.has(name)) found.set(name, []); found.get(name).push(one); }
  periods = [...found].map(([name, tiles]) => ({name, tiles}));
}
function relay(keep, sizing) {
  const width = $('wall').clientWidth || innerWidth, scroll = $('scroll');   // a phone hides the wall while you write: it hangs ready for the way back
  const above = scroll.scrollTop - $('walls').offsetTop, held = keep && above > 0 && entries.find(one => one.spot && one.spot.top + one.spot.height / 2 > above), was = held && held.spot.top, target = rowHeight(entries, width);
  let top = 0;
  periods.forEach((period, at) => { period.top = top; top = arrange(period.tiles, width, 0, target, at ? top + HEAD : top) + (at < periods.length - 1 ? 14 : 0); });
  $('wall').style.height = `${top}px`;
  if (held) scroll.scrollTop += held.spot.top - was;   // a new width moves every row, and what you were looking at stays in sight
  hang(true, sizing);
}
/** Scrolls to a thing when it is out of sight: the way back from the viewer, also after turning through many. */
export function bring(item) {
  relay(true);   // the side panel has just gone, so the wall is wider than when it was last laid out
  const one = entries.find(({takes}) => takes?.some(take => take.id === item.id)), scroll = $('scroll');
  if (!one?.spot) return;
  const top = one.spot.top + $('walls').offsetTop, low = scroll.scrollTop + scroll.clientHeight - $('box').offsetHeight - 40;
  const middle = top + one.spot.height / 2 - scroll.scrollTop;
  if (middle < 0 || middle > scroll.clientHeight) scroll.scrollTop = top - Math.max(20, (low - scroll.scrollTop - one.spot.height) / 2);
  hang(false);
}
/** Hangs the tiles near the window. `anew` when the tiles themselves changed, not only the place in the wall. */
function hang(anew, sizing) {
  const scroll = $('scroll'), high = Math.max(scroll.clientHeight, innerHeight), more = sizing ? 60 : small.matches ? high * .7 : high;
  scrolled = scroll.scrollTop; wallTop = $('walls').offsetTop;
  const from = scrolled - wallTop - more, to = from + high + 2 * more;
  const near = entries.filter(one => one.spot && one.spot.top < to && one.spot.top + one.spot.height > from || one.node?.contains(document.activeElement) || one.job);
  const range = near.map(one => one.key).join();
  if (sizing && near.every(one => one.node?.isConnected)) { for (const one of near) if (one.spot) put(one.node, one.spot); hangHeads(from, to); return; }   // the ones out of sight follow when the window rests
  if (range === drawnRange && !anew) return;
  drawnRange = range;
  hangHeads(from, to);
  const come = anew ? near : near.filter(one => !one.node?.isConnected);   // while scrolling, only the new ones need work
  for (const one of come) { one.node ||= tile(one.takes[0]); if (one.takes) dress(one.node, one.takes); if (one.spot) put(one.node, one.spot); }
  settle(near.map(one => one.node), !anew);
  mark(come.map(one => one.node).filter(node => node.dataset.id));
  letGo(new Set(near));
}
const KEPT = 120;
/** Tiles far from the window are let go, so a long scroll does not fill the memory. They are made again on the way back. */
function letGo(near) {
  if (tiles.size <= KEPT) return;
  for (const one of entries) if (one.takes && one.node && !near.has(one)) { tiles.delete(one.takes[0].id); one.node = null; }
}
const heads = new Map();
/** The first period is named in the bar above the wall; the others have their name where they start. */
function hangHeads(from, to) {
  const near = new Set(periods.slice(1).filter(one => one.top < to && one.top > from - HEAD).map(one => one.name));
  for (const [name, node] of heads) if (!near.has(name)) { node.remove(); heads.delete(name); }
  for (const {name, top} of periods) {
    if (!near.has(name)) continue;
    if (!heads.has(name)) { heads.set(name, el('h3', {textContent: name, translate: false})); $('wall-heads').append(heads.get(name)); }
    heads.get(name).style.transform = `translateY(${top}px)`;
  }
}
function dress(node, takes) {
  const starred = takes.some(one => one.starred), button = node.querySelector('.star');
  node.classList.toggle('starred', starred);
  button.title = starred ? 'Not a favourite' : 'Favourite';
  button.setAttribute('aria-label', button.title);
  button.setAttribute('aria-pressed', String(starred));
  node.classList.toggle('chosen', !!state.picked && takes.every(one => state.picked.has(one.id)));
  node.querySelector('.takes').replaceChildren(...takes.length > 1 ? [icon('layers'), String(takes.length)] : []);
}
const LONG = 60;   // from here on a wall is long enough to need a scroll bar
let turn = 0, scrolled = 0, wallTop = 0;   // read once for each frame, before anything is written
/** The bar names the period in sight. Pressing it lists all of them, so any month is two presses away. */
function sayWhen() {
  const at = scrolled - wallTop + 60, now = periods.findLast(one => one.top <= Math.max(0, at)) || periods[0];
  if (!now) return;
  const name = $('when').querySelector('span');
  if (name.textContent !== now.name) name.textContent = now.name;
  $('mine').classList.toggle('stuck', scrolled > Math.max(4, wallTop - 52));
}
$('periods').addEventListener('beforetoggle', event => {
  if (event.newState !== 'open') return;
  const now = $('when').querySelector('span').textContent, at = $('when').getBoundingClientRect();
  $('periods').style.cssText = `left: ${at.left}px; top: ${at.bottom + 6}px`;
  $('periods').replaceChildren(...periods.map(one => el('button', {type: 'button', 'aria-current': one.name === now ? 'true' : null, onclick() { $('periods').hidePopover(); $('scroll').scrollTop = one.top ? one.top + $('walls').offsetTop - $('mine').offsetHeight : 0; }}, el('span', {textContent: one.name, translate: false}), el('small', {textContent: String(one.tiles.length)}))));
});
$('scroll').addEventListener('scroll', () => { turn ||= requestAnimationFrame(() => { turn = 0; hang(false); sayWhen(); }); }, {passive: true});
const tiles = new Map();   // kept between draws, so a filter moves tiles and reloads nothing
function tile(item) {
  if (tiles.has(item.id) && tiles.get(item.id).was === `${item.kind}${item.title}${item.art}`) return tiles.get(item.id);
  const open = el('button', {type: 'button', className: 'open', 'aria-label': `Open: ${describe(item).slice(0, 90)}`, onclick: () => state.picked ? toggle(stacks().find(takes => takes.some(one => one.id === item.id))) : acts.show(item)});
  const node = el('div', {className: `tile${isSound(item) ? ' sound' : ''}`, draggable: true, data: {id: item.id, kind: item.kind}}, open);
  node.ratio = ratio(item);
  node.was = `${item.kind}${item.title}${item.art}`;
  if (isSound(item)) drawSound(node, item);
  else { const face = el('img', {src: src('thumb', item), alt: '', draggable: false, loading: 'lazy', decoding: 'async', onload: () => face.classList.add('in')}); open.append(face); }
  node.append(el('div', {className: 'facts'}, el('span', {className: 'takes'}), item.kind !== 'picture' ? el('span', {className: 'length'}, item.sheet ? 'Score' : clock(item.seconds)) : null),
    el('button', {type: 'button', className: 'use', onclick: () => acts.use(item)}));
  node.append(el('button', {type: 'button', className: 'star', onclick: () => attempt(() => star(stacks().find(takes => takes.some(one => one.id === item.id)).slice(0, 1)))}, icon('star')), el('i', {className: 'tickmark'}, icon('check')));
  if (!isSound(item)) open.append(el('span', {className: 'caption', textContent: describe(item)}));
  if (item.kind === 'clip') living(node, () => src('media', item));
  tiles.set(item.id, node);
  return node;
}
const watcher = new IntersectionObserver(entries => entries.filter(entry => entry.isIntersecting).forEach(entry => { watcher.unobserve(entry.target); entry.target.wake(); }), {rootMargin: '300px'});
export function wave(item, bars) {
  const peaks = peaksOf(item);
  const step = peaks.length / bars, top = Math.max(...peaks, .01);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${bars * 4} 100`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('class', 'wave');
  svg.innerHTML = Array.from({length: bars}, (_, index) => {
    const height = Math.max(3, 100 * Math.max(...peaks.slice(Math.floor(index * step), Math.floor(index * step) + Math.max(1, Math.ceil(step)))) / top);
    return `<rect x="${index * 4}" y="${50 - height / 2}" width="2.2" height="${height}" rx="1"/>`;
  }).join('');
  return svg;
}
function drawSound(node, item) {
  if (artOf(item)) node.prepend(el('img', {className: 'art', src: src('thumb', artOf(item)), alt: ''}));
  const bars = () => [...node.querySelectorAll('.wave rect')];
  node.append(el('span', {className: 'says', textContent: describe(item)}));
  if (!item.sheet) node.append(hearButton(describe(item).slice(0, 60), () => src('media', item), heard(bars)));
  node.wake = () => node.append(wave(item, 52));
  watcher.observe(node);
}
const done = new Map();   // how far each job was when it was last drawn, so its bar moves on instead of jumping
const actionKind = job => job.wish.kind;
function waiting(job) {
  const failed = job.state === 'failed', {width, height, size} = job.wish.options || {};
  const [wide, tall] = size ? size.split('x').map(Number) : [width || 4, height || 3];
  const over = job.started && job.wish.about && Date.now() / 1000 - job.started > job.wish.about, progress = job.progress?.total > 0 ? `Step ${job.progress.step} of ${job.progress.total}` : '';
  const spent = job.started ? Date.now() / 1000 - job.started : 0;
  const node = el('div', {className: `tile waiting${failed ? ' failed' : ''}`, data: {kind: actionKind(job)}},
    el('b', {textContent: failed ? 'This one did not work' : progress || waitingWords(job)}), el('p', {}, ...failed ? [tr(job.error)] : tagged(job.wish.text || '', false, job.wish.kind === 'voice')),
    el('div', {className: 'job'}, failed ? null : el('span', {textContent: job.started ? `${clock(spent)}${job.wish.about && !over ? ` of about ${clock(job.wish.about)}` : ''}` : fetching(job) ? 'Only the first time' : 'Waiting'}), liveButton(job),
      el('button', {type: 'button', className: 'ghost', textContent: job.resumable ? 'Try saving again' : failed ? 'Put it back in the box' : 'Stop', data: {stop: job.id}, onclick: () => attempt(async () => {
        if (job.resumable) await local.retry(job.id);
        else if (failed) { await local.dismiss(job.id); acts.restore(job.wish); } else await local.stop(job.id);
        await acts.refresh();
      })})));
  if (failed) node.append(el('button', {type: 'button', className: 'icon clear', title: 'Clear this message', 'aria-label': 'Clear this message', onclick: () => attempt(async () => {
    await local.dismiss(job.id);
    await acts.refresh();
    toast('Cleared.', 'Put it back in the box', () => acts.restore(job.wish));   // its words were nowhere else
  })}, icon('x')));
  if (!failed && job.started && job.wish.about) {
    const now = Math.min(96, 100 * spent / job.wish.about), was = done.get(job.id) ?? 0;
    done.set(job.id, now);
    node.style.setProperty('--done', `${now}%`);
    move(node, [{'--done': `${was}%`}, {'--done': `${now}%`}], 1500, {easing: 'linear'});
  }
  node.ratio = Math.max(1.05, Math.min(2, wide / tall));
  return node;
}
// Work somebody else gave the machine: a card like the others, with its kind and how far it is, and nothing of what it says.
const theirs = el('div', {className: 'tile waiting theirs'}), OTHER = {picture: 'A picture', clip: 'A clip', voice: 'A voice', song: 'A song'};
theirs.ratio = 4 / 3;
function drawTheirs() {
  const {kind, started, step, total, queued} = state.other, share = total > 1 ? Math.min(96, 100 * step / total) : 0;
  theirs.dataset.kind = kind || 'other';
  theirs.style.setProperty('--done', `${share}%`);
  theirs.replaceChildren(el('b', {textContent: 'Another job is running'}), el('div', {className: 'what'}, icon(KIND_ICON[kind] || 'time'), el('span', {textContent: state.other.download ? 'Downloading a model' : OTHER[kind] || 'Its details are private'})),
    el('div', {className: 'job'}, started ? el('span', {textContent: clock(Math.max(0, Date.now() / 1000 - started))}) : null, step && total > 1 ? el('span', {textContent: `Step ${step} of ${total}`}) : null, queued ? el('span', {textContent: `${queued} more behind it`}) : null, stopButton()));
}
let steady = false;
document.addEventListener('other-work', () => {
  if (state.other) drawTheirs();
  if (!!state.other === document.body.classList.contains('other-shown')) return;   // only its words changed, and those are drawn
  steady = true;   // it comes and goes by itself, so what you are looking at stays in its place
  drawWall();
  steady = false;
});
/** Everything that has not started yet is one tile, so a long line never pushes the wall away. */
function line(jobs) {
  const node = el('div', {className: 'tile waiting line', data: {kind: actionKind(jobs[0])}}, el('b', {textContent: lineWords(jobs)}), el('ul', {}, ...jobs.map(job => el('li', {data: {kind: actionKind(job)}}, icon(KIND_ICON[actionKind(job)]), el('span', {}, ...tagged(job.wish.text || 'No words')),
    el('button', {type: 'button', className: 'icon', title: 'Take it out of the line', 'aria-label': 'Take it out of the line', data: {stop: job.id}, onclick: () => attempt(async () => { await local.stop(job.id); await acts.refresh(); })}, icon('x'))))));
  node.ratio = 1.4;
  return node;
}
export function mark(nodes = document.querySelectorAll('.tile[data-id]')) {
  nodes.forEach(node => {
    const at = state.used.findIndex(item => item.id === node.dataset.id), button = node.querySelector('.use');
    node.classList.toggle('used', at >= 0);
    button.replaceChildren(at >= 0 ? state.used.length > 1 ? String(at + 1) : icon('check') : icon('plus'));
    button.title = at >= 0 ? 'Take it out' : 'Use this';
    button.setAttribute('aria-label', button.title);
  });
}
/** Puts the tiles in order and leaves those already in place alone: a clip keeps playing and a tile can slide to its new spot. */
let drawnBefore = false;
function settle(nodes, scrolled) {
  const wall = $('wall'), old = [...wall.children], stay = new Set(nodes), had = new Set(old), jobs = old.some(node => node.classList.contains('waiting'));
  const gone = old.filter(node => !stay.has(node) && node.dataset.id), fresh = nodes.filter(node => !had.has(node) && (node.dataset.id || !jobs));
  if (!scrolled) for (const node of gone.slice(0, 24)) fade(node);
  for (const node of old) if (!stay.has(node)) node.remove();
  nodes.forEach((node, at) => { if (wall.children[at] !== node) wall.insertBefore(node, wall.children[at] || null); });
  if (drawnBefore && !scrolled) for (const node of fresh.slice(0, 40)) move(node, [{opacity: 0, scale: .94}, {opacity: 1, scale: 1}], 300);
  drawnBefore = true;
}
function fade(node) {
  const copy = node.cloneNode(true);
  copy.querySelectorAll('video, button:not(.open)').forEach(part => part.remove());
  delete copy.dataset.id;
  const run = move(copy, [{opacity: 1, scale: 1}, {opacity: 0, scale: .94}], 200);
  if (!run) return;
  $('leaving').append(copy);
  run.finished.then(() => copy.remove(), () => copy.remove());
}
const NONE = {picture: 'You have no pictures yet', clip: 'You have no clips yet', voice: 'You have no voices yet', song: 'You have no songs yet'};
function drawHead(count, any) {
  $('mine').hidden = !(any || $('mine').contains($('pick')) && state.items.length) || document.body.classList.contains('fresh');   // on a phone the filter is in this row, so it stays when nothing matches
  $('when').hidden = !any;
  $('mine-count').textContent = count === 1 ? '1 work' : `${count} works`;
}
function drawNothing(shown) {
  const none = !state.find && !state.starred && !state.project && !!state.items.length && !!state.kind && !state.items.some(item => item.kind === state.kind);
  $('nothing').hidden = shown || document.body.classList.contains('fresh') && !$('ideas').hidden;
  if (none) $('nothing').replaceChildren(icon(KIND_ICON[state.kind]), el('b', {textContent: NONE[state.kind]}), el('span', {textContent: $('ideas').hidden ? 'Describe one in the box to make the first.' : 'Describe one in the box, or start from an example.'}));
  else $('nothing').replaceChildren(el('b', {textContent: state.items.length ? 'Nothing here matches' : 'Nothing here yet'}), el('span', {textContent: state.items.length ? 'Clear the search and the filter, or pick All.' : 'Describe something in the box to make the first.'}));
}
export function drawWall() { gliding(drawAll); }
function drawAll() {
  const elsewhere = filtering();
  const pending = elsewhere ? [] : state.jobs.filter(job => (job.state === 'working' || job.state === 'failed') && (!state.kind || actionKind(job) === state.kind));
  const queued = pending.filter(job => job.state === 'working' && !job.started && job.doing === 'In line').reverse(), held = $('wall').querySelector('.line ul')?.scrollTop || 0;
  const jobs = [...pending.filter(job => !queued.includes(job)).map(waiting), ...queued.length ? [line(queued)] : []], groups = stacks();
  const other = state.other && !elsewhere && (jobs.length || groups.length) && (!state.kind || state.kind === state.other.kind);
  document.body.classList.toggle('other-shown', !!other);
  entries = [...other ? [{node: theirs, job: true, key: 'theirs', ratio: theirs.ratio}] : [], ...jobs.map((node, at) => ({node, job: true, key: `job${at}`, ratio: node.ratio})), ...groups.map(takes => ({takes, key: takes[0].id, ratio: ratio(takes[0])}))];
  const pressed = document.activeElement?.dataset.stop;
  divide();
  relay(steady);
  sayWhen();
  if (pressed) $('wall').querySelector(`[data-stop="${pressed}"]`)?.focus();
  if (held) $('wall').querySelector('.line ul')?.scrollTo(0, held);
  $('scroll').classList.toggle('long', groups.length > LONG);
  drawExamples(layout, pending.length);
  drawHead(groups.length, entries.length > 0);
  drawNothing(entries.length > 0);
  handOver(id => { const takes = groups.find(takes => takes.some(one => one.id === id)); return takes?.[0].id === id ? tiles.get(id) : null; });
  $('kinds').replaceChildren(...[['', 'All'], ...Object.entries(KINDS)].map(([kind, label]) => el('button', {type: 'button', data: kind ? {kind} : {}, 'aria-pressed': String(state.kind === kind), onclick() { state.kind = kind; $('scroll').scrollTop = 0; drawWall(); }}, kind ? icon(KIND_ICON[kind]) : icon('grid'), el('span', {textContent: label}))));
}
export const faceOf = item => { const takes = stacks().find(takes => takes.some(one => one.id === item.id)); return takes && tiles.get(takes[0].id); };
let sized = 0, settled = 0;
new ResizeObserver(([{contentRect}]) => {
  if (Math.round(contentRect.width) === sized || document.body.classList.contains('staged')) return;   // behind the viewer it waits: closing lays it out again
  sized = Math.round(contentRect.width);
  document.body.classList.add('sizing');   // tiles go straight to their place: one that glides there is always late
  clearTimeout(settled);
  settled = setTimeout(() => { relay(true); requestAnimationFrame(() => document.body.classList.remove('sizing')); }, 160);
  relay(true, true);
  if (document.body.classList.contains('fresh')) layoutExamples(layout);
}).observe($('wall').parentElement);
$('zoom-tiles').value = Number(localStorage.tiles) || 1;
$('zoom-tiles').oninput = event => { localStorage.tiles = event.target.value; paintZoom(); relay(true); };
function paintZoom() { const range = $('zoom-tiles'); range.style.setProperty('--at', `${100 * (range.value - range.min) / (range.max - range.min)}%`); }
paintZoom();
