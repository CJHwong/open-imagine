// One note at a time, beside the thing it explains. Mouse: rest on it. Keyboard: move to it. Touch: hold it, or press its "i".
const el = (tag, props = {}, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children.filter(Boolean)); return node; };

const notes = new WeakMap(), REST = 380, HOLD = 450;
const card = el('div', {id: 'tip', popover: 'manual'});
card.setAttribute('role', 'tooltip');
document.body.append(card);
let shown = null, over = null, timer = 0, left = 0, held = false, pressed = null;   // after a press, nothing shows until the mouse moves on

/** Explains a node: {name, text, words (sent to the model as they are), usual}. */
export function tip(node, note) { if (note.text || note.words) { notes.set(node, note); node.dataset.tip = ''; } return node; }
const target = event => event.target.closest?.('[data-tip], [title]');
function noteOf(node) {
  if (notes.has(node)) return notes.get(node);
  const text = node.title;
  if (!text) return node.dataset.title && {text: node.dataset.title};
  node.dataset.title = text;   // the browser's own tooltip must not come up as well
  node.removeAttribute('title');
  return {text};
}
function show(node) {
  const note = noteOf(node);
  if (!note || !node.isConnected) return;
  if (shown && shown !== node) release();
  shown = node;
  card.replaceChildren(...[note.name && el('b', {textContent: note.name}), note.text && el('p', {textContent: note.text}), note.words && el('q', {textContent: note.words, translate: false}), note.usual && el('small', {textContent: note.usual})].filter(Boolean));
  if (!card.matches(':popover-open')) try { card.showPopover(); } catch (error) { if (error.name !== 'InvalidStateError') throw error; release(); return; }   // a menu is just opening: its own words come first
  if (!node.hasAttribute('aria-describedby')) node.setAttribute('aria-describedby', 'tip');
  place(node);
}
/** Right above the thing, so the eye does not travel. */
function place(node) {
  const row = node.getBoundingClientRect(), name = node.matches('.row, summary') && node.querySelector('label, .name, span'), at = name ? name.getBoundingClientRect() : row, box = {width: card.offsetWidth, height: card.offsetHeight};   // its full size, even while it still grows into place
  const above = row.top - box.height - 10 >= 8;
  const within = (value, size, room) => Math.max(8, Math.min(value, room - size - 8)), inside = (value, size) => Math.max(18, Math.min(value, size - 18)), middle = name ? at.left + Math.min(at.width, 60) / 2 : at.left + at.width / 2;
  const x = within(name ? at.left - 14 : middle - box.width / 2, box.width, innerWidth);
  const y = above ? row.top - box.height - 10 : Math.min(row.bottom + 10, innerHeight - box.height - 8);
  card.style.cssText = `left:${x}px;top:${y}px;--x:${inside(middle - x, box.width)}px;--y:${inside(row.top + row.height / 2 - y, box.height)}px`;
  card.dataset.side = above ? 'top' : 'bottom';
}
function release() {
  if (!shown) return;
  if (shown.dataset.title && !shown.title) { shown.title = shown.dataset.title; delete shown.dataset.title; }
  if (shown.getAttribute('aria-describedby') === 'tip') shown.removeAttribute('aria-describedby');
  shown = null;
}
export function hush() {
  clearTimeout(timer);
  if (!shown) return;
  left = Date.now();
  release();
  card.hidePopover();
}
document.addEventListener('pointerover', event => {
  if (event.pointerType !== 'mouse') return;
  const node = target(event);
  over = node;
  if (node && node === shown) return;
  hush();
  if (pressed) return;
  if (node) { noteOf(node); timer = setTimeout(() => show(node), Date.now() - left < 300 ? 60 : REST); node.addEventListener('pointerleave', () => { if (shown !== node && node.dataset.title) { node.title = node.dataset.title; delete node.dataset.title; } }, {once: true}); }
});
document.documentElement.addEventListener('pointerleave', event => { if (event.pointerType === 'mouse') { hush(); over = null; } });
document.addEventListener('focusin', event => { const node = target(event); if (node && event.target.matches(':focus-visible') && !event.target.matches('textarea, input:not([type=range])')) { hush(); show(node); } });
document.addEventListener('focusout', hush);
document.addEventListener('scroll', event => { if (event.target === card) return; hush(); if (over) timer = setTimeout(() => { if (over?.matches(':hover')) show(over); }, REST); }, {capture: true, passive: true});
document.addEventListener('keydown', event => { if (event.key === 'Escape') hush(); }, true);
document.addEventListener('pointermove', event => {
  if (!pressed || Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) < 6) return;
  pressed = null;
  over = target(event);
  if (over) { const node = over; timer = setTimeout(() => { if (over === node && node.matches(':hover')) show(node); }, REST); }
}, {passive: true});
document.addEventListener('pointerdown', event => {
  held = false;
  pressed = event.pointerType === 'mouse' ? [event.clientX, event.clientY] : null;
  const why = event.target.closest?.('.why');
  if (!why) { hush(); over = null; }
  if (event.pointerType === 'mouse' || why) return;
  const node = target(event);
  if (node) timer = setTimeout(() => { held = true; show(node); }, HOLD);
}, true);
for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => clearTimeout(timer), true);
document.addEventListener('click', event => {
  if (held) { held = false; event.preventDefault(); event.stopPropagation(); return; }   // a hold reads about a thing, it does not press it
  const why = event.target.closest?.('.why'), node = why?.closest('[data-tip]');
  if (!node) return;
  event.preventDefault();
  if (shown === node && event.pointerType !== 'mouse') hush(); else show(node);
}, true);
