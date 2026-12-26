// What makes the page behave like an app: its own right-click menu, sheets on a phone, Back closes what is open, swipes, dragging and keys.
import {$, attempt, describe, local, src, state, toast} from './base.js';
import {b64} from './media.js';
import {closeMenu, context, menuOpen, openMenu} from './context.js';
import {save, select, star, toggle} from './library.js';
import {handOver} from './status.js';
import {close, removeOpen, toggleMark} from './stage.js';
import {stacks} from './wall.js';

const PHONE = matchMedia('(max-width: 599px)'), HOLD = 450;
const FLOATS = ['menu', 'refs', 'filter', 'kept', 'recorder', 'context'].map(id => `#${id}:popover-open`).join(', '), LISTS = `${FLOATS}, #periods:popover-open`;
const TEXT = '.blank, input:not([type=range], [type=checkbox], [type=file]), textarea, .pickable, #story p, #story dd, .failed p, #prefs p, #prefs dd, #prefs li';   // what a person may want to copy
let acts = {};
export const deskActs = given => { acts = given; };
const itemOf = node => { const id = node?.closest?.('.tile[data-id]')?.dataset.id; return id ? state.items.find(item => item.id === id) : node?.closest?.('#show') ? state.open : null; };
const stackOf = item => stacks().find(takes => takes.some(one => one.id === item.id)) || [item];

// ---- The menu of a thing: right-click, or hold it on a touch screen -----------------------------------------
async function remove(item) {
  if (state.open?.id === item.id) { await removeOpen(); return; }
  await local.remove(item.id, true);
  state.used = state.used.filter(one => one.id !== item.id);
  await acts.load();
  acts.redraw();
  toast('Removed. It is erased when you next open the page.', 'Undo', () => attempt(async () => { await local.remove(item.id, false); await acts.load(); }));
}
const appClipboard = () => window.StudioClipboard;
async function copyPicture(item) {
  const drawn = (async () => {
    const face = await createImageBitmap(await (await fetch(src('media', item))).blob()), sheet = new OffscreenCanvas(face.width, face.height);
    sheet.getContext('2d').drawImage(face, 0, 0);
    return sheet.convertToBlob({type: 'image/png'});
  })();
  if (appClipboard()) await appClipboard().write(await b64(await drawn));   // Android's WebView takes a picture, reports success and copies nothing
  else await navigator.clipboard.write([new ClipboardItem({'image/png': drawn})]);
  toast('Picture copied.');
}
function choices(item) {
  const held = state.used.some(one => one.id === item.id), clipboard = navigator.clipboard, recipe = item.recipe?.action && item.recipe;
  return [
    state.open !== item && ['Open', 'full', () => acts.show(item), 'Enter'],
    state.open !== item && [held ? 'Take it out of the box' : 'Use as a reference', held ? 'x' : 'image-in', () => acts.use(item)],
    recipe && ['Make it again', 'undo', () => acts.restore(recipe)],
    null,
    item.made && item.text && clipboard?.writeText && ['Copy words', 'text', async () => { await clipboard.writeText(item.text); toast('Words copied.'); }],
    item.kind === 'picture' && (appClipboard() || clipboard)?.write && ['Copy picture', 'image', () => copyPicture(item)],
    ['Save', 'download', () => save([item])],
    appClipboard()?.shares && ['Share', 'share', async () => { const file = await local.file(item.id); await handOver(file.blob, file.name, true); }],
    null,
    [item.starred ? 'Not a favourite' : 'Favourite', 'star', async () => { await star([item]); if (state.open?.id === item.id) { state.open = state.items.find(one => one.id === item.id); $('star').setAttribute('aria-pressed', String(!!state.open.starred)); } }],
    !state.open && ['Select', 'picked', () => { select(true); toggle(stackOf(item)); }],
    ['Remove', 'trash', () => remove(item), 'Delete'],
  ].filter(one => one !== false && one !== undefined && one !== '');
}
function openContext(item, x, y) {
  document.querySelector(FLOATS)?.hidePopover();
  openMenu(choices(item).map(one => one && {label: one[0], icon: one[1], act: () => attempt(async () => one[2]()), key: one[3], risky: one[0] === 'Remove'}), {x, y, face: item.kind === 'voice' || item.kind === 'song' ? '' : src('thumb', item), about: describe(item).slice(0, 90)});
}
addEventListener('contextmenu', event => {
  if (event.target.closest(TEXT) || event.shiftKey) return;   // text keeps the browser's menu, for copy and spelling. Shift asks for it anywhere
  event.preventDefault();
  if (event.pointerType === 'touch') return;                  // the hold below has it
  const item = !state.picked && itemOf(event.target);
  if (item) openContext(item, event.clientX, event.clientY); else closeMenu();
});

// ---- One press outside closes a menu, and does nothing else ---------------------------------------------------
let swallow = false, timer = 0, start = null;
document.addEventListener('pointerdown', event => {
  if (carried) carried.held = false;   // a second finger, or a new touch after an end that the page never got
  const open = document.querySelector(LISTS), outside = open && !open.contains(event.target), button = event.target.closest?.('button');
  swallow = !!outside && !event.target.closest?.('[popovertarget]') && (open === context && event.button === 0 || PHONE.matches || !!button?.id && button.id === $('menu').dataset.from && open === $('menu'));
  if (outside && open === context) closeMenu();
  clearTimeout(timer);
  start = null;
  const item = event.pointerType === 'touch' && event.isPrimary && !outside && !state.picked && !event.target.closest('.use, .star, button:not(.open), canvas, .split, input') && itemOf(event.target);
  if (!item) return;
  start = [event.clientX, event.clientY];
  timer = setTimeout(() => { swallow = true; navigator.vibrate?.(8); openContext(item, ...start); if (goesOut(item)) pickUp(item, start); }, HOLD);
}, true);
document.addEventListener('pointermove', event => { if (start && Math.hypot(event.clientX - start[0], event.clientY - start[1]) > 10) { clearTimeout(timer); start = null; } }, true);
for (const over of ['pointerup', 'pointercancel']) document.addEventListener(over, () => { clearTimeout(timer); if (carried) carried.held = false; }, true);
document.addEventListener('click', event => { if (swallow && event.isTrusted) { swallow = false; event.preventDefault(); event.stopPropagation(); } }, true);

// ---- Back closes what is open, one thing for each press -----------------------------------------------------------
// Every open thing has its own entry in the history. The entry says how many things are open under it, so a browser, a phone
// and the phone app can all press Back without knowing what the page shows.
history.scrollRestoration = 'manual';
const TOUCH = matchMedia('(pointer: coarse)'), body = document.body;
let depth = history.state?.layers || 0, leaving = false;
/** What is open, from the bottom to the top, each as the way to close it. */
const layers = () => [
  TOUCH.matches && state.find && (() => { $('find').value = ''; $('find').dispatchEvent(new Event('input', {bubbles: true})); $('find').blur(); }),
  state.picked && (() => select(false)),
  PHONE.matches && !body.classList.contains('fresh') && body.dataset.place === 'make' && (() => acts.go('wall')),
  state.open && close,
  state.open && !$('brush').hidden && toggleMark,
  state.open && PHONE.matches && body.classList.contains('paneled') && (() => acts.panel(false)),
  ...[...document.querySelectorAll('dialog[open]')].map(dialog => () => dialog.close()),
  ...[...document.querySelectorAll(LISTS)].map(list => () => list.hidePopover()),
].filter(Boolean);
/** Keeps the history as deep as what is open. */
function guard() {
  if (leaving) return;
  const open = layers().length;
  while (depth < open) history.pushState({layers: ++depth}, '');
  if (depth === open) return;
  leaving = true;
  history.go(open - depth);
  depth = open;
}
addEventListener('popstate', () => {
  if (leaving) { leaving = false; guard(); return; }
  depth = history.state?.layers || 0;
  for (const shut of layers().slice(depth).reverse()) shut();
  guard();
});
new MutationObserver(guard).observe(body, {subtree: true, attributes: true, attributeFilter: ['open', 'class', 'data-place', 'hidden']});
document.addEventListener('input', event => { if (event.target === $('find')) guard(); });   // on the document, so the search has its new words by then
PHONE.addEventListener('change', guard);   // a phone that unfolds shows both places, so one of them is no longer open over the other
document.addEventListener('toggle', event => { if (event.target.popover) guard(); }, true);

// ---- Swipes: a sheet goes down, the viewer goes to the next thing or closes ----------------------------------------
let pull = null;
document.addEventListener('touchstart', event => {
  const sheet = PHONE.matches && event.target.closest?.(FLOATS), stage = !sheet && event.target.closest?.('#show');
  pull = null;
  if (event.touches.length > 1 || event.target.closest?.('.blank, input, select, textarea, canvas, .split, #zoom, .sheet, .lyrics, svg') || !sheet && !stage || stage && $('show').classList.contains('zoomed')) return;
  pull = {x: event.touches[0].clientX, y: event.touches[0].clientY, dx: 0, dy: 0, at: Date.now(), node: sheet || stage.firstElementChild, sheet, held: !!event.target.closest?.('.sheet-head'), way: ''};
}, {passive: true});
document.addEventListener('touchmove', event => {
  if (!pull) return;
  if (event.touches.length > 1) { settle(); return; }
  pull.dx = event.touches[0].clientX - pull.x;
  pull.dy = event.touches[0].clientY - pull.y;
  if (!pull.way && Math.hypot(pull.dx, pull.dy) > 8) pull.way = Math.abs(pull.dx) > Math.abs(pull.dy) ? 'across' : 'down';
  if (!pull.way) return;
  if (pull.sheet && (pull.way === 'across' || pull.dy < 0 || pull.sheet.scrollTop > 0 && !pull.held)) { settle(); return; }
  if (event.cancelable) event.preventDefault();
  pull.node.style.translate = pull.way === 'across' ? `${pull.dx}px 0` : `0 ${Math.max(0, pull.dy)}px`;
  if (!pull.sheet && pull.way === 'down') pull.node.style.opacity = String(1 - Math.min(.6, Math.max(0, pull.dy) / 400));
}, {passive: false});
function settle() { if (pull) { pull.node.style.translate = pull.node.style.opacity = ''; pull = null; } }
document.addEventListener('touchend', () => {
  if (!pull) return;
  const {dx, dy, way, sheet, at} = pull, quick = Date.now() - at < 260, far = quick ? 36 : 90;
  settle();
  if (way === 'down' && dy > far) { if (sheet) sheet.hidePopover(); else close(); }
  if (way === 'across' && !sheet && Math.abs(dx) > far) { const button = $(dx < 0 ? 'next' : 'previous'); if (!button.disabled) { button.click(); $('show').firstElementChild?.animate([{translate: `${dx < 0 ? 60 : -60}px 0`, opacity: 0}, {translate: '0 0', opacity: 1}], {duration: 200, easing: 'cubic-bezier(.2, 0, 0, 1)'}); } }
});
document.addEventListener('touchcancel', settle);

// ---- Dragging a thing from the gallery into the box ----------------------------------------------------------------
let dragged = null;
document.addEventListener('dragstart', event => {
  if (start && goesOut(itemOf(event.target))) { event.preventDefault(); return; }   // the app carries it, below
  dragged = event.target.matches?.('.tile[data-id]') ? itemOf(event.target) : null;
  if (!dragged) { if (!event.target.closest?.(TEXT)) event.preventDefault(); return; }
  event.dataTransfer.effectAllowed = 'copy';
  event.dataTransfer.setData('text/plain', describe(dragged));
  document.body.classList.add('dragging');
});
document.addEventListener('dragend', () => { dragged = null; document.body.classList.remove('dragging'); });
addEventListener('drop', event => {
  if (!dragged) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  $('box').classList.remove('drop');
  document.body.classList.remove('dragging');
  if (event.target.closest?.('#box, #panel') && !state.used.some(one => one.id === dragged.id)) acts.use(dragged);
}, true);

// ---- Hold a picture and move the finger: it leaves for another app -------------------------------------------------------
// The WebView's own drag carries only words, so the phone app starts one that carries the file. It can end in the box too.
let carried = null;
const goesOut = item => item?.kind === 'picture' && !!appClipboard()?.drag;
function pickUp(item, from) {
  const ready = local.file(item.id).then(async ({blob, name}) => { await appClipboard().offer(await b64(blob), name); return true; }).catch(error => { console.warn('The picture stays here:', error.message); return false; });
  carried = {item, from, ready, held: true};
}
document.addEventListener('touchmove', event => {
  if (!carried?.held) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  const {clientX, clientY} = event.touches[0];
  if (Math.hypot(clientX - carried.from[0], clientY - carried.from[1]) > 16) takeOut(carried);
}, {passive: false, capture: true});
async function takeOut(leaving) {
  if (leaving.gone) return;
  leaving.gone = true;
  swallow = false;   // no click follows a finger that moved
  settle();
  closeMenu();
  if (!await leaving.ready || !leaving.held) return;   // the finger let go while the file was on its way
  dragged = leaving.item;
  document.body.classList.add('dragging');
  try { await appClipboard().drag(); }
  finally {
    document.body.classList.remove('dragging');
    setTimeout(() => { if (dragged === leaving.item) dragged = null; }, 500);   // the drop in the box and this answer come by two roads
  }
}

// ---- Keys and clicks a desktop expects -------------------------------------------------------------------------------
let anchor = null;
document.addEventListener('click', event => {   // Command or Shift picks several, without going into Select first
  const open = event.target.closest?.('#wall .open'), item = open && itemOf(open);
  if (!item) return;
  if (!(event.metaKey || event.ctrlKey || event.shiftKey)) { anchor = item.id; return; }
  event.preventDefault();
  event.stopPropagation();
  const groups = stacks(), find = id => groups.findIndex(takes => takes.some(one => one.id === id)), here = find(item.id), from = find(anchor);
  if (!state.picked) select(true);
  if (event.shiftKey && from >= 0) for (const takes of groups.slice(Math.min(from, here), Math.max(from, here) + 1)) { if (!takes.every(one => state.picked.has(one.id))) toggle(takes); }
  else toggle(groups[here]);
  anchor = item.id;
}, true);
function nextTile(key, now) {
  const list = [...document.querySelectorAll('#wall .tile[data-id] .open, #ideas .open')], at = list.indexOf(now);
  if (at < 0) return list[0];
  if (key === 'ArrowLeft' || key === 'ArrowRight') return list[at + (key === 'ArrowRight' ? 1 : -1)];
  const box = now.getBoundingClientRect(), middle = box.left + box.width / 2, down = key === 'ArrowDown';
  const spots = list.map(node => ({node, box: node.getBoundingClientRect()})).filter(one => down ? one.box.top > box.bottom - 4 : one.box.bottom < box.top + 4);
  const row = spots.length && (down ? Math.min(...spots.map(one => one.box.top)) : Math.max(...spots.map(one => one.box.top)));
  const off = one => Math.max(one.box.left - middle, middle - one.box.right, 0);
  return spots.filter(one => Math.abs(one.box.top - row) < 4).sort((a, b) => off(a) - off(b))[0]?.node;
}
addEventListener('keydown', event => {
  if (menuOpen() && event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); closeMenu(); return; }
  if (document.querySelector('dialog[open]') || document.querySelector(FLOATS)) return;
  if ((event.metaKey || event.ctrlKey) && event.key === 'f' && !state.open && !document.body.classList.contains('fresh')) { event.preventDefault(); acts.go('wall'); $('find').focus(); $('find').select(); return; }
  const now = document.activeElement, tile = now?.closest?.('#wall .open, #ideas .open');
  if (state.open || event.metaKey || event.ctrlKey || event.altKey || !tile && now !== document.body) return;
  if (event.key.startsWith('Arrow')) { const to = nextTile(event.key, tile); if (to) { event.preventDefault(); to.focus(); to.scrollIntoView({block: 'nearest'}); } }
  if (tile && !state.picked && ['Delete', 'Backspace'].includes(event.key)) { const item = itemOf(tile), next = nextTile('ArrowRight', tile) || nextTile('ArrowLeft', tile), id = next?.closest('.tile')?.dataset.id; if (item) { event.preventDefault(); attempt(async () => { await remove(item); if (id) document.querySelector(`#wall .tile[data-id="${id}"] .open`)?.focus(); }); } }
}, true);

// ---- Its own window ------------------------------------------------------------------------------------------------------
let offer = null;
addEventListener('beforeinstallprompt', event => { event.preventDefault(); offer = event; });
addEventListener('appinstalled', () => { offer = null; });
/** A press that installs the page as an app, when this browser can. */
export const installer = () => offer && (async () => { const now = offer; offer = null; await now.prompt(); });
