// Looking closely: zoom and pan, before against after, and a clip's frame as a picture.
import {$, attempt, clock, el, icon, local, src, state, toast} from './base.js';
import {FPS} from './cut.js';
import {frames} from './media.js';
import {get} from './store.js';

const clamp = (value, least, most) => Math.min(most, Math.max(least, value));
const view = {scale: 1, x: 0, y: 0, frame: null};
const picture = () => view.frame?.querySelector('img');
const most = () => Math.max(8, 8 * picture().naturalWidth / picture().clientWidth);
function draw() {
  const {frame} = view, box = $('show');
  const room = [Math.max(0, (frame.clientWidth * view.scale - box.clientWidth) / 2), Math.max(0, (frame.clientHeight * view.scale - box.clientHeight) / 2)];
  view.x = clamp(view.x, -room[0], room[0]);
  view.y = clamp(view.y, -room[1], room[1]);
  frame.style.transform = view.scale > 1 ? `translate(${view.x}px, ${view.y}px) scale(${view.scale})` : '';
  frame.style.setProperty('--less', 1 / view.scale);   // lines and handles keep their size on screen
  $('show').classList.toggle('zoomed', view.scale > 1);
  $('zoom-size').textContent = `${Math.round(100 * view.scale * picture().clientWidth / picture().naturalWidth)}%`;
  $('zoom-size').title = view.scale > 1 ? 'Fit it again' : 'Show its own pixels';
  $('zoom-out').disabled = view.scale <= 1;
  $('zoom-in').disabled = view.scale >= most() - .001;
}
function zoom(to, at = [0, 0]) {
  const scale = clamp(to, 1, most()), by = scale / view.scale;
  Object.assign(view, {x: at[0] - (at[0] - view.x) * by, y: at[1] - (at[1] - view.y) * by, scale});
  draw();
}
const middle = event => { const box = $('show').getBoundingClientRect(); return [event.clientX - box.left - box.width / 2, event.clientY - box.top - box.height / 2]; };
const held = new Map();
let pinch = null;
const busy = event => event.target.closest('canvas, .split');   // a brush or the divider has the pointer
$('show').addEventListener('wheel', event => { if (!view.frame?.isConnected) return; event.preventDefault(); zoom(view.scale * Math.exp(-event.deltaY * (event.ctrlKey ? .01 : .002)), middle(event)); }, {passive: false});
$('show').addEventListener('dblclick', event => { if (view.frame && !busy(event)) zoom(view.scale > 1 ? 1 : 2, middle(event)); });
$('show').addEventListener('pointerdown', event => {
  if (!view.frame || event.target.closest('#zoom') ) return;
  held.set(event.pointerId, middle(event));
  if (held.size < 2 && (busy(event) || view.scale <= 1)) return;
  if (held.size === 2) { const [a, b] = held.values(); pinch = {far: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, scale: view.scale}; }
  $('show').setPointerCapture(event.pointerId);
  event.preventDefault();
});
$('show').addEventListener('pointermove', event => {
  const before = held.get(event.pointerId);
  if (!before) return;
  const now = middle(event);
  held.set(event.pointerId, now);
  if (held.size === 2) { const [a, b] = held.values(); zoom(pinch.scale * Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.far, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); return; }
  if (busy(event) || view.scale <= 1) return;
  view.x += now[0] - before[0];
  view.y += now[1] - before[1];
  draw();
});
for (const over of ['pointerup', 'pointercancel']) addEventListener(over, event => { held.delete(event.pointerId); pinch = null; });
addEventListener('keydown', event => {   // before the page's own keys, so an arrow moves a zoomed picture and not the library
  if (!view.frame?.isConnected || event.metaKey || event.ctrlKey || event.altKey || event.target.matches('textarea, input, select, [role=slider]')) return;
  const move = {ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60]}[event.key];
  if (move && view.scale > 1) { view.x += move[0]; view.y += move[1]; draw(); }
  else if (event.key === '+' || event.key === '=') zoom(view.scale * 1.5);
  else if (event.key === '-') zoom(view.scale / 1.5);
  else if (event.key === '0') zoom(1);
  else return;
  event.preventDefault();
  event.stopImmediatePropagation();
}, true);
new ResizeObserver(() => { if (view.frame?.isConnected && picture()?.naturalWidth) draw(); }).observe($('show'));
const tools = el('div', {id: 'zoom', role: 'group', 'aria-label': 'Zoom'}, el('button', {type: 'button', className: 'icon', id: 'zoom-out', 'aria-label': 'Zoom out', onclick: () => zoom(view.scale / 1.5)}, icon('minus')),
  el('button', {type: 'button', className: 'ghost', id: 'zoom-size', onclick: () => zoom(view.scale > 1 ? 1 : picture().naturalWidth / picture().clientWidth)}), el('button', {type: 'button', className: 'icon', id: 'zoom-in', 'aria-label': 'Zoom in', onclick: () => zoom(view.scale * 1.5)}, icon('plus')));

// ---- Before and after ---------------------------------------------------------------------
const compare = el('button', {type: 'button', className: 'ghost', id: 'compare', hidden: true, onclick() { localStorage.compare = localStorage.compare === 'on' ? 'off' : 'on'; split(); }}, icon('compare'), 'Compare');
$('mark').before(compare);
const beforeOf = item => {
  const first = item.recipe?.media?.[0];
  return item.kind === 'picture' && ['change', 'variation'].includes(item.recipe?.action) && state.items.find(one => one.id === first?.id && one.kind === 'picture');
};
/** The divider. It gives way while an area is being marked, because both want the pointer. */
export function split(allowed = true) {
  const before = state.open && beforeOf(state.open), on = allowed && !!before && localStorage.compare === 'on';
  compare.hidden = !before || !allowed;
  compare.setAttribute('aria-pressed', String(on));
  view.frame?.querySelectorAll('.before, .split, .tag').forEach(node => node.remove());
  if (!on) return;
  const range = el('input', {type: 'range', min: 0, max: 100, step: .1, value: 50, 'aria-label': 'Show more of before or after'}), handle = el('div', {className: 'split'}, el('i', {}, icon('grip')), range);
  const move = () => view.frame.style.setProperty('--split', `${range.value}%`), drag = event => { const box = view.frame.getBoundingClientRect(); range.value = 100 * (event.clientX - box.left) / box.width; move(); };
  range.oninput = move;
  range.onpointerdown = event => { event.preventDefault(); range.focus({preventScroll: true}); range.setPointerCapture(event.pointerId); drag(event); };
  range.onpointermove = event => { if (range.hasPointerCapture(event.pointerId)) drag(event); };
  view.frame.append(el('img', {className: 'before', src: src('media', before), alt: 'Before'}), el('span', {className: 'tag left', textContent: 'Before'}), el('span', {className: 'tag right', textContent: 'After'}), handle);
  move();
}

// ---- A frame of a clip ----------------------------------------------------------------------
const grab = el('button', {type: 'button', className: 'icon', id: 'grab', title: 'Keep this frame as a picture', 'aria-label': 'Keep this frame as a picture', hidden: true}, icon('image-in'));
$('mute').before(grab);
grab.onclick = () => attempt(async () => {
  const item = state.open, film = $('show').querySelector('video');
  film.pause();
  grab.disabled = true;
  try {
    const last = Math.max(0, Math.round(item.seconds * FPS) - 1), at = Math.min(last, Math.floor(film.currentTime * FPS + .01)), [still] = await frames((await get('items', item.id)).blob, [at]);
    const id = await local.upload(new File([still], `Frame at ${clock(at / FPS)} and ${at % FPS}.png`, {type: 'image/png'}));
    document.dispatchEvent(new CustomEvent('kept', {detail: id}));
    toast('The frame is in your library.', 'Open it', () => document.dispatchEvent(new CustomEvent('open', {detail: id})));
  } finally { grab.disabled = false; }
});
/** Called each time the stage shows something. */
export function dress(item) {
  held.clear();
  Object.assign(view, {scale: 1, x: 0, y: 0, frame: item.kind === 'picture' ? $('show').querySelector('.frame') : null});
  $('show').classList.remove('zoomed');
  grab.hidden = item.kind !== 'clip';
  split();
  if (!view.frame) { tools.remove(); return; }
  $('show').append(tools);
  const shown = picture(), ready = () => { if (view.frame?.contains(shown)) draw(); };
  if (shown.complete) ready(); else shown.onload = ready;
}
